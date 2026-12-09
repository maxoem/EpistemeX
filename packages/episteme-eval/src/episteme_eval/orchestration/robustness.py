"""Pre-Stage-1 input perturbation operators and end-to-end robustness runner.

Replaces tautological post-hoc output mutation (``RDF = 0.0``) with seeded,
:class:`~episteme_contracts.fingerprint.Fingerprintable` pre-Stage-1 raw text
perturbation across configurable intensity sweeps, direction-aware
``RDF(eta)`` with zero-baseline guards, and Area Under the Perturbation Curve
(``AUPC``).
"""

from __future__ import annotations

import hashlib
import itertools
import random
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from episteme_contracts.domain import L1Chunk
from episteme_contracts.evaluation import EvaluationDomain, EvaluationReport
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.hydration.loader import RunSnapshotLoader
from episteme_eval.orchestration.ablation import RunnablePipeline
from episteme_eval.orchestration.suite_builder import EvaluationSuite

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


@runtime_checkable
class InputPerturbator(Fingerprintable, Protocol):
    """Protocol for seeded, pre-Stage-1 raw text/chunk perturbation operators."""

    name: str
    truth_preserving: bool

    def perturb_text(self, text: str, *, intensity: float, seed: int) -> str:
        """Perturb raw document text at ``intensity`` in ``[0.0, 1.0]``."""
        ...

    def perturb_chunk(self, chunk: L1Chunk, *, intensity: float, seed: int) -> L1Chunk:
        """Return a new :class:`L1Chunk` with perturbed text and content hash."""
        ...


def _validate_intensity(intensity: float) -> float:
    """Validate perturbation intensity lies in ``[0.0, 1.0]``."""
    val = float(intensity)
    if not (0.0 <= val <= 1.0):
        raise ValueError(
            f"Perturbation intensity must be in [0.0, 1.0], got {intensity}"
        )
    return val


def _chunk_with_perturbed_text(chunk: L1Chunk, new_text: str) -> L1Chunk:
    """Return a copy of ``chunk`` with updated text, token count, and SHA-256 metadata."""
    new_hash = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
    updated_meta = dict(chunk.metadata)
    updated_meta["perturbed_text_sha256"] = new_hash
    return chunk.model_copy(
        update={
            "text": new_text,
            "token_count": len(new_text.split()),
            "metadata": updated_meta,
        }
    )


class TypoNoisePerturbator:
    """Seeded character-level typo noise (swap/drop/substitute) on raw text."""

    truth_preserving: bool = True

    def __init__(self, *, name: str = "typo_noise") -> None:
        """Initialize the typo noise perturbator."""
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable perturbator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "truth_preserving": self.truth_preserving,
        }

    def perturb_text(self, text: str, *, intensity: float, seed: int) -> str:
        """Inject deterministic character-level typos proportional to ``intensity``."""
        eta = _validate_intensity(intensity)
        if eta == 0.0 or not text:
            return text
        rng = random.Random(seed)
        chars = list(text)
        eligible = [i for i, ch in enumerate(chars) if ch.isalnum()]
        if not eligible:
            return text
        n_edits = max(1, round(len(eligible) * eta))
        chosen = sorted(rng.sample(eligible, min(n_edits, len(eligible))), reverse=True)
        alphabet = "abcdefghijklmnopqrstuvwxyz"
        for idx in chosen:
            op = rng.randrange(3)
            if op == 0 and idx + 1 < len(chars) and chars[idx + 1].isalnum():
                chars[idx], chars[idx + 1] = chars[idx + 1], chars[idx]
            elif op == 1:
                chars[idx] = rng.choice(alphabet)
            elif len(chars) > 1:
                del chars[idx]
        return "".join(chars)

    def perturb_chunk(self, chunk: L1Chunk, *, intensity: float, seed: int) -> L1Chunk:
        """Return a perturbed copy of ``chunk``."""
        return _chunk_with_perturbed_text(
            chunk, self.perturb_text(chunk.text, intensity=intensity, seed=seed)
        )


class SentenceShufflePerturbator:
    """Seeded local sentence-order permutation preserving sentence contents."""

    truth_preserving: bool = True

    def __init__(self, *, name: str = "sentence_shuffle") -> None:
        """Initialize the sentence-order perturbator."""
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable perturbator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "truth_preserving": self.truth_preserving,
        }

    def perturb_text(self, text: str, *, intensity: float, seed: int) -> str:
        """Permute a fraction ``intensity`` of sentences (guaranteed non-identity when >=2)."""
        eta = _validate_intensity(intensity)
        if eta == 0.0 or not text:
            return text
        sentences = [s for s in _SENTENCE_SPLIT_RE.split(text.strip()) if s]
        if len(sentences) < 2:
            return text
        rng = random.Random(seed)
        k = max(2, min(len(sentences), round(len(sentences) * eta)))
        indices = sorted(rng.sample(range(len(sentences)), k))
        permuted = [sentences[i] for i in indices]
        # Guarantee non-identity ordering (e.g. when k == 2, swap the pair directly).
        for _ in range(8):
            rng.shuffle(permuted)
            if permuted != [sentences[i] for i in indices]:
                break
        if permuted == [sentences[i] for i in indices]:
            permuted = permuted[1:] + permuted[:1]
        out = list(sentences)
        for idx, val in zip(indices, permuted, strict=True):
            out[idx] = val
        return " ".join(out)

    def perturb_chunk(self, chunk: L1Chunk, *, intensity: float, seed: int) -> L1Chunk:
        """Return a perturbed copy of ``chunk``."""
        return _chunk_with_perturbed_text(
            chunk, self.perturb_text(chunk.text, intensity=intensity, seed=seed)
        )


class CuratedSurfaceEquivalencePerturbator:
    """Truth-preserving surface alias / abbreviation substitution perturbator.

    Substitutes only explicitly curated domain-verified surface equivalences
    (e.g., ``"Newton's Second Law"`` <-> ``"N2L"``) rather than generic
    synonyms that alter technical meaning (e.g., *Verstand* vs. *Vernunft*).

    Parameters
    ----------
    equivalences : Mapping of str to Sequence of str
        Curated truth-preserving surface alias table mapping canonical surface
        forms to equivalent surface variants.
    case_sensitive : bool, default False
        Whether surface matching is case-sensitive.
    name : str, default "curated_surface_equivalence"
        Perturbator identifier.
    """

    truth_preserving: bool = True

    def __init__(
        self,
        equivalences: Mapping[str, Sequence[str]],
        *,
        case_sensitive: bool = False,
        name: str = "curated_surface_equivalence",
    ) -> None:
        """Initialize the curated surface-equivalence perturbator."""
        if not equivalences:
            raise ValueError(
                "CuratedSurfaceEquivalencePerturbator requires a non-empty curated "
                "equivalences mapping."
            )
        self.equivalences: dict[str, tuple[str, ...]] = {
            str(k): tuple(str(v) for v in vals if str(v))
            for k, vals in equivalences.items()
        }
        self.case_sensitive = bool(case_sensitive)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable perturbator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "truth_preserving": self.truth_preserving,
            "case_sensitive": self.case_sensitive,
            "equivalences": {k: list(v) for k, v in sorted(self.equivalences.items())},
        }

    def perturb_text(self, text: str, *, intensity: float, seed: int) -> str:
        """Substitute curated surface aliases up to fraction ``intensity`` of hits."""
        eta = _validate_intensity(intensity)
        if eta == 0.0 or not text:
            return text
        flags = 0 if self.case_sensitive else re.IGNORECASE
        matches: list[tuple[int, int, str]] = []
        rng = random.Random(seed)
        for canonical, aliases in sorted(self.equivalences.items()):
            if not aliases:
                continue
            pat = re.compile(rf"\b{re.escape(canonical)}\b", flags=flags)
            for m in pat.finditer(text):
                matches.append((m.start(), m.end(), rng.choice(aliases)))
        if not matches:
            return text
        matches.sort(key=lambda item: item[0])
        n_apply = max(1, round(len(matches) * eta))
        selected = sorted(
            rng.sample(matches, min(n_apply, len(matches))), key=lambda x: x[0]
        )
        out_parts: list[str] = []
        cursor = 0
        for start, end, replacement in selected:
            if start < cursor:
                continue
            out_parts.append(text[cursor:start])
            out_parts.append(replacement)
            cursor = end
        out_parts.append(text[cursor:])
        return "".join(out_parts)

    def perturb_chunk(self, chunk: L1Chunk, *, intensity: float, seed: int) -> L1Chunk:
        """Return a perturbed copy of ``chunk``."""
        return _chunk_with_perturbed_text(
            chunk, self.perturb_text(chunk.text, intensity=intensity, seed=seed)
        )


class UnverifiedLexicalShiftProbe:
    """Explicit non-truth-preserving lexical-shift stress probe (``truth_preserving=False``).

    Isolated from truth-preserving terminology perturbation so semantic term
    substitutions are never conflated with invariant surface noise.
    """

    truth_preserving: bool = False

    def __init__(
        self,
        substitutions: Mapping[str, str],
        *,
        name: str = "unverified_lexical_shift_probe",
    ) -> None:
        """Initialize the lexical-shift stress probe."""
        self.substitutions: dict[str, str] = {
            str(k): str(v) for k, v in substitutions.items()
        }
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable probe fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "truth_preserving": self.truth_preserving,
            "substitutions": dict(sorted(self.substitutions.items())),
        }

    def perturb_text(self, text: str, *, intensity: float, seed: int) -> str:
        """Apply unverified lexical substitutions as a semantic-shift stress test."""
        eta = _validate_intensity(intensity)
        if eta == 0.0 or not text or not self.substitutions:
            return text
        rng = random.Random(seed)
        matches: list[tuple[int, int, str]] = []
        for src, tgt in sorted(self.substitutions.items()):
            for m in re.finditer(rf"\b{re.escape(src)}\b", text, flags=re.IGNORECASE):
                matches.append((m.start(), m.end(), tgt))
        if not matches:
            return text
        n_apply = max(1, round(len(matches) * eta))
        chosen = sorted(
            rng.sample(matches, min(n_apply, len(matches))), key=lambda x: x[0]
        )
        parts: list[str] = []
        cursor = 0
        for start, end, repl in chosen:
            if start < cursor:
                continue
            parts.append(text[cursor:start])
            parts.append(repl)
            cursor = end
        parts.append(text[cursor:])
        return "".join(parts)

    def perturb_chunk(self, chunk: L1Chunk, *, intensity: float, seed: int) -> L1Chunk:
        """Return a perturbed copy of ``chunk``."""
        return _chunk_with_perturbed_text(
            chunk, self.perturb_text(chunk.text, intensity=intensity, seed=seed)
        )


class DistractorProsePerturbator:
    """Injects neutral off-topic distractor sentences to stress haystack robustness."""

    truth_preserving: bool = True

    _DEFAULT_DISTRACTORS: tuple[str, ...] = (
        "Archival pagination metadata indicates folio numbering was revised in later printings.",
        "Editorial notes summarize bibliographic cataloging conventions across library collections.",
        "Typographical spacing in the margin commentary follows standard nineteenth-century practice.",
    )

    def __init__(
        self,
        *,
        distractors: Sequence[str] | None = None,
        name: str = "distractor_prose",
    ) -> None:
        """Initialize the distractor prose perturbator."""
        self.distractors: tuple[str, ...] = tuple(
            distractors if distractors is not None else self._DEFAULT_DISTRACTORS
        )
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable perturbator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "truth_preserving": self.truth_preserving,
            "distractors": list(self.distractors),
        }

    def perturb_text(self, text: str, *, intensity: float, seed: int) -> str:
        """Insert distractor sentences into ``text`` proportional to ``intensity``."""
        eta = _validate_intensity(intensity)
        if eta == 0.0 or not text or not self.distractors:
            return text
        sentences = [s for s in _SENTENCE_SPLIT_RE.split(text.strip()) if s]
        n_insert = max(1, round(max(1, len(sentences)) * eta))
        rng = random.Random(seed)
        out = list(sentences)
        for _ in range(n_insert):
            pos = rng.randint(0, len(out))
            out.insert(pos, rng.choice(self.distractors))
        return " ".join(out)

    def perturb_chunk(self, chunk: L1Chunk, *, intensity: float, seed: int) -> L1Chunk:
        """Return a perturbed copy of ``chunk``."""
        return _chunk_with_perturbed_text(
            chunk, self.perturb_text(chunk.text, intensity=intensity, seed=seed)
        )


class RDFPoint(BaseModel):
    """Single intensity point capturing direction-aware ``RDF(eta)`` and raw delta."""

    model_config = ConfigDict(frozen=True)

    metric_name: str
    domain: EvaluationDomain
    intensity: float
    higher_is_better: bool = True
    clean_value: float
    perturbed_value: float
    rdf: float | None = None
    raw_delta: float
    guard_reason: str | None = None


class RobustnessIntensityRun(BaseModel):
    """Evaluated end-to-end pipeline run at one perturbation intensity ``eta``."""

    model_config = ConfigDict(frozen=True)

    intensity: float
    run_id: str
    source_fingerprint: str | None = None
    text_mutated: bool = False
    fingerprint_changed_from_clean: bool = False
    report: EvaluationReport
    rdf_points: tuple[RDFPoint, ...] = ()


class RobustnessSweepReport(BaseModel):
    """Complete pre-Stage-1 perturbation sweep report with ``RDF(eta)`` and ``AUPC``."""

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    perturbator_name: str
    perturbator_fingerprint: str
    truth_preserving: bool
    seed: int
    intensities: tuple[float, ...]
    clean_run_id: str
    clean_source_fingerprint: str | None = None
    runs: tuple[RobustnessIntensityRun, ...] = ()
    aupc_by_metric: dict[str, float] = Field(default_factory=dict)
    all_perturbed_fingerprints_distinct: bool = True


def compute_rdf(
    *,
    metric_name: str,
    domain: EvaluationDomain,
    intensity: float,
    clean_value: float,
    perturbed_value: float,
    higher_is_better: bool = True,
    epsilon: float = 1e-12,
) -> RDFPoint:
    """Compute direction-aware Robustness Degradation Factor with zero-baseline guards.

    For ``higher_is_better=True``, computes ``1 - M(eta) / M(0)`` and emits
    ``rdf=None`` with ``guard_reason="undefined_zero_baseline"`` when
    ``|M(0)| <= epsilon``. For ``higher_is_better=False`` error metrics
    (e.g., ``SER``, ``ECE``), computes ``(M(eta) - M(0)) / (1 - M(0))`` and
    guards ``1 - M(0) <= epsilon``.
    """
    raw_delta = float(perturbed_value) - float(clean_value)
    if higher_is_better:
        if abs(clean_value) <= epsilon:
            return RDFPoint(
                metric_name=metric_name,
                domain=domain,
                intensity=float(intensity),
                higher_is_better=True,
                clean_value=float(clean_value),
                perturbed_value=float(perturbed_value),
                rdf=None,
                raw_delta=round(raw_delta, 6),
                guard_reason="undefined_zero_baseline",
            )
        rdf_val = 1.0 - (float(perturbed_value) / float(clean_value))
        return RDFPoint(
            metric_name=metric_name,
            domain=domain,
            intensity=float(intensity),
            higher_is_better=True,
            clean_value=float(clean_value),
            perturbed_value=float(perturbed_value),
            rdf=round(rdf_val, 6),
            raw_delta=round(raw_delta, 6),
        )

    denom = 1.0 - float(clean_value)
    if abs(denom) <= epsilon:
        return RDFPoint(
            metric_name=metric_name,
            domain=domain,
            intensity=float(intensity),
            higher_is_better=False,
            clean_value=float(clean_value),
            perturbed_value=float(perturbed_value),
            rdf=None,
            raw_delta=round(raw_delta, 6),
            guard_reason="undefined_unit_baseline",
        )
    rdf_val = (float(perturbed_value) - float(clean_value)) / denom
    return RDFPoint(
        metric_name=metric_name,
        domain=domain,
        intensity=float(intensity),
        higher_is_better=False,
        clean_value=float(clean_value),
        perturbed_value=float(perturbed_value),
        rdf=round(rdf_val, 6),
        raw_delta=round(raw_delta, 6),
    )


def compute_aupc(
    intensities: Sequence[float],
    values: Sequence[float],
    *,
    normalize: bool = True,
) -> float:
    """Compute Area Under the Perturbation Curve via the trapezoidal rule."""
    if len(intensities) != len(values):
        raise ValueError("intensities and values must have equal length.")
    if len(intensities) < 2:
        return float(values[0]) if values else 0.0
    pairs = sorted(zip(intensities, values, strict=True), key=lambda p: p[0])
    area = 0.0
    for (x0, y0), (x1, y1) in itertools.pairwise(pairs):
        area += 0.5 * (float(y0) + float(y1)) * (float(x1) - float(x0))
    span = float(pairs[-1][0]) - float(pairs[0][0])
    if normalize and span > 0.0:
        area /= span
    return round(area, 6)


class EndToEndRobustnessRunner:
    """Pre-Stage-1 end-to-end robustness sweep runner over raw pipeline inputs.

    Perturbs raw source files on disk (or ``L1Chunk`` inputs) **before Stage 1**,
    re-executes the pipeline end-to-end, verifies distinct ``source_fingerprint``s
    in ``RunManifest``, and computes direction-aware ``RDF(eta)`` and ``AUPC``.

    Parameters
    ----------
    snapshot_loader : RunSnapshotLoader
        Port-injected run snapshot loader.
    suite : EvaluationSuite
        Configured observable evaluation suite.
    """

    def __init__(
        self,
        *,
        snapshot_loader: RunSnapshotLoader,
        suite: EvaluationSuite,
    ) -> None:
        """Initialize the pre-Stage-1 end-to-end robustness runner."""
        self.snapshot_loader = snapshot_loader
        self.suite = suite

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable runner fingerprint."""
        return {
            "class": type(self).__name__,
            "suite_components": self.suite.component_fingerprints(),
        }

    @staticmethod
    def perturb_chunks(
        chunks: Sequence[L1Chunk],
        *,
        perturbator: InputPerturbator,
        intensity: float,
        seed: int = 42,
    ) -> list[L1Chunk]:
        """Perturb a sequence of ``L1Chunk`` instances prior to Stage 1."""
        return [
            perturbator.perturb_chunk(chunk, intensity=intensity, seed=seed + idx)
            for idx, chunk in enumerate(chunks)
        ]

    @staticmethod
    def _write_perturbed_input(
        pipeline_input: PipelineInput,
        *,
        work_dir: Path,
        perturbator: InputPerturbator,
        intensity: float,
        seed: int,
    ) -> tuple[PipelineInput, bool]:
        """Write perturbed copies of ``pipeline_input.source_paths`` before Stage 1."""
        eta_dir = work_dir / f"eta_{intensity:.4f}_seed_{seed}"
        eta_dir.mkdir(parents=True, exist_ok=True)
        new_paths: list[str] = []
        any_text_mutated = False

        for idx, raw_path in enumerate(pipeline_input.source_paths):
            src = Path(raw_path)
            if not src.exists():
                raise FileNotFoundError(
                    f"Source input file '{src}' does not exist for pre-Stage-1 perturbation."
                )
            original_text = src.read_text(encoding="utf-8")
            perturbed_text = (
                original_text
                if intensity == 0.0
                else perturbator.perturb_text(
                    original_text, intensity=intensity, seed=seed + idx
                )
            )
            if perturbed_text != original_text:
                any_text_mutated = True
            dest = eta_dir / f"{idx:03d}_{src.name}"
            dest.write_text(perturbed_text, encoding="utf-8")
            new_paths.append(str(dest))

        perturbed_input = pipeline_input.model_copy(update={"source_paths": new_paths})
        return perturbed_input, any_text_mutated

    async def run_sweep(
        self,
        *,
        pipeline_input: PipelineInput,
        pipeline_factory: Callable[[], RunnablePipeline],
        perturbator: InputPerturbator,
        references: Mapping[EvaluationDomain, Any],
        dataset_id: str,
        work_dir: str | Path,
        intensities: Sequence[float] = (0.0, 0.05, 0.10, 0.20),
        seed: int = 42,
        run_prefix: str = "robust",
    ) -> RobustnessSweepReport:
        """Execute an end-to-end pre-Stage-1 perturbation sweep across ``intensities``."""
        norm_intensities = tuple(
            sorted({_validate_intensity(eta) for eta in intensities})
        )
        if 0.0 not in norm_intensities:
            norm_intensities = (0.0, *norm_intensities)

        root_work = Path(work_dir)
        root_work.mkdir(parents=True, exist_ok=True)
        pert_fp = stable_fingerprint(perturbator.fingerprint())

        clean_metrics: dict[tuple[EvaluationDomain, str], tuple[float, bool]] = {}
        clean_run_id = ""
        clean_source_fp: str | None = None
        clean_content_fps: tuple[str, ...] = ()
        intensity_runs: list[RobustnessIntensityRun] = []
        all_distinct = True
        series_by_metric: dict[str, list[tuple[float, float]]] = {}

        for eta in norm_intensities:
            run_id = f"{run_prefix}-{perturbator.name}-eta-{round(eta * 1000):04d}"
            perturbed_input, text_mutated = self._write_perturbed_input(
                pipeline_input,
                work_dir=root_work,
                perturbator=perturbator,
                intensity=eta,
                seed=seed,
            )
            pipe = pipeline_factory()
            exec_res = await pipe.run(perturbed_input, run_id=run_id)
            src_fp = exec_res.manifest.source_fingerprint
            doc_fps = exec_res.manifest.document_fingerprints
            content_fps = (
                tuple(sorted(doc_fps.values()))
                if doc_fps
                else ((src_fp,) if src_fp is not None else ())
            )

            snapshot = await self.snapshot_loader.load_snapshot(
                run_id, execution_result=exec_res
            )
            report = await self.suite.evaluate_snapshot(
                snapshot,
                references=references,
                dataset_id=dataset_id,
                evaluation_id=f"eval-{run_id}",
            )

            if eta == 0.0:
                clean_run_id = run_id
                clean_source_fp = src_fp
                clean_content_fps = content_fps
                for sl in report.slices:
                    for m in sl.metrics:
                        clean_metrics.setdefault(
                            (m.domain, m.name),
                            (float(m.value), m.higher_is_better),
                        )

            fp_changed = bool(clean_content_fps and content_fps) and (
                content_fps != clean_content_fps
            )
            if eta > 0.0 and text_mutated and not fp_changed:
                all_distinct = False
                raise AssertionError(
                    f"Pre-Stage-1 perturbation at eta={eta} mutated raw input text "
                    "but RunManifest content fingerprints did not change from clean run."
                )

            rdf_points: list[RDFPoint] = []
            seen_metrics_in_run: set[tuple[EvaluationDomain, str]] = set()
            for sl in report.slices:
                for m in sl.metrics:
                    key = (m.domain, m.name)
                    if key in seen_metrics_in_run:
                        continue
                    seen_metrics_in_run.add(key)
                    label = f"{m.domain.value}.{m.name}"
                    series_by_metric.setdefault(label, []).append((eta, float(m.value)))
                    if key in clean_metrics:
                        clean_val, hib = clean_metrics[key]
                        rdf_points.append(
                            compute_rdf(
                                metric_name=m.name,
                                domain=m.domain,
                                intensity=eta,
                                clean_value=clean_val,
                                perturbed_value=float(m.value),
                                higher_is_better=hib,
                            )
                        )

            intensity_runs.append(
                RobustnessIntensityRun(
                    intensity=eta,
                    run_id=run_id,
                    source_fingerprint=src_fp,
                    text_mutated=text_mutated,
                    fingerprint_changed_from_clean=fp_changed,
                    report=report,
                    rdf_points=tuple(rdf_points),
                )
            )

        aupc_by_metric = {
            label: compute_aupc(
                [p[0] for p in pts],
                [p[1] for p in pts],
                normalize=True,
            )
            for label, pts in sorted(series_by_metric.items())
        }

        return RobustnessSweepReport(
            dataset_id=dataset_id,
            perturbator_name=perturbator.name,
            perturbator_fingerprint=pert_fp,
            truth_preserving=perturbator.truth_preserving,
            seed=seed,
            intensities=norm_intensities,
            clean_run_id=clean_run_id,
            clean_source_fingerprint=clean_source_fp,
            runs=tuple(intensity_runs),
            aupc_by_metric=aupc_by_metric,
            all_perturbed_fingerprints_distinct=all_distinct,
        )


__all__ = [
    "CuratedSurfaceEquivalencePerturbator",
    "DistractorProsePerturbator",
    "EndToEndRobustnessRunner",
    "InputPerturbator",
    "RDFPoint",
    "RobustnessIntensityRun",
    "RobustnessSweepReport",
    "SentenceShufflePerturbator",
    "TypoNoisePerturbator",
    "UnverifiedLexicalShiftProbe",
    "compute_aupc",
    "compute_rdf",
]
