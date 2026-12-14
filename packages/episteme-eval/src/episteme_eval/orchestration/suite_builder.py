"""Composition-root ``EvaluationSuiteBuilder`` and ``EvaluationSuite``.

Wires :class:`RunSnapshotLoader`, :class:`JsonRunManifestReader`,
:class:`JsonArtifactReader`, :class:`GraphAlignmentCache`, and
:func:`ensure_observable_evaluator` at the outer application boundary.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationReport,
    EvaluationSliceResult,
    GraphAlignment,
)
from episteme_contracts.events import EvaluationCompleted, EvaluationStarted
from episteme_contracts.events_bus import (
    EventEmitter,
    get_event_emitter,
    use_event_emitter,
)
from episteme_contracts.fingerprint import (
    Fingerprintable,
    find_components,
    is_json_serializable,
    stable_fingerprint,
)
from episteme_contracts.protocols.evaluation import (
    ContextRetriever,
    Evaluator,
    GraphAligner,
    UnsupervisedEvaluator,
)
from episteme_contracts.protocols.models import EmbeddingModel
from episteme_contracts.runs import ExecutionResult
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from pydantic import BaseModel

from episteme_eval.alignment.cache import GraphAlignmentCache
from episteme_eval.hydration.loader import RunSnapshotLoader
from episteme_eval.hydration.readers import JsonArtifactReader, JsonRunManifestReader
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.observability.decorators import (
    ObservableAlignerDecorator,
    ObservableEvaluatorDecorator,
    ObservableRetrieverDecorator,
    ensure_observable_aligner,
    ensure_observable_evaluator,
    use_evaluation_context,
)


@runtime_checkable
class _ContentFingerprintable(Protocol):
    """Protocol for role views exposing deterministic ``content_fingerprint()`` hashes."""

    def content_fingerprint(self) -> str:
        """Return deterministic SHA-256 content hash."""
        ...


@runtime_checkable
class _CurationAwareAligner(Protocol):
    """Protocol for aligners supporting an optional :class:`EpistemicCurationLedger`."""

    curation_ledger: EpistemicCurationLedger | None


def _compute_reference_fingerprint(references: Mapping[EvaluationDomain, Any]) -> str:
    """Compute deterministic content fingerprint across reference gold structures."""
    serializable: dict[str, Any] = {}
    for domain, ref in sorted(references.items(), key=lambda item: item[0].value):
        if isinstance(ref, _ContentFingerprintable):
            serializable[domain.value] = ref.content_fingerprint()
        elif isinstance(ref, Fingerprintable):
            serializable[domain.value] = stable_fingerprint(ref.fingerprint())
        elif isinstance(ref, BaseModel):
            serializable[domain.value] = ref.model_dump(mode="json")
        elif is_json_serializable(ref):
            serializable[domain.value] = ref
        elif is_dataclass(ref) and not isinstance(ref, type):
            serializable[domain.value] = asdict(ref)
        else:
            raise TypeError(
                f"Reference for domain '{domain.value}' ({type(ref).__name__}) must "
                "implement content_fingerprint(), Fingerprintable, BaseModel, "
                "dataclass, or JSON-serializable data."
            )
    return stable_fingerprint(serializable)


class EvaluationSuite:
    """Executable evaluation suite binding observable aligners, evaluators, and loaders.

    Parameters
    ----------
    snapshot_loader : RunSnapshotLoader or None, optional
        Port-injected run snapshot loader for ``evaluate_run()``.
    aligners : Mapping of EvaluationDomain to ObservableAlignerDecorator, optional
        Domain-indexed observable graph aligners.
    evaluators : Sequence of ObservableEvaluatorDecorator, optional
        Ordered observable domain evaluators.
    retrievers : Sequence of ObservableRetrieverDecorator, optional
        Ordered observable context retrievers.
    alignment_cache : GraphAlignmentCache or None, optional
        Optional alignment disk cache shared with aligners.
    event_emitter : EventEmitter or None, optional
        Optional event emitter bound during suite execution.
    curation_ledger : EpistemicCurationLedger or None, optional
        Optional HITL curation ledger enforced across suite aligners.
    alignment_domains : Mapping of str to EvaluationDomain or None, optional
        Optional per-evaluator override mapping evaluator name to the
        ``EvaluationDomain`` alignment supplied to ``evaluate()``.
    """

    def __init__(
        self,
        *,
        snapshot_loader: RunSnapshotLoader | None = None,
        aligners: Mapping[EvaluationDomain, ObservableAlignerDecorator] | None = None,
        evaluators: Sequence[ObservableEvaluatorDecorator] = (),
        retrievers: Sequence[ObservableRetrieverDecorator] = (),
        alignment_cache: GraphAlignmentCache | None = None,
        event_emitter: EventEmitter | None = None,
        curation_ledger: EpistemicCurationLedger | None = None,
        alignment_domains: Mapping[str, EvaluationDomain] | None = None,
    ) -> None:
        """Initialize the executable evaluation suite."""
        self.snapshot_loader = snapshot_loader
        self.aligners: dict[EvaluationDomain, ObservableAlignerDecorator] = dict(
            aligners or {}
        )
        self.evaluators: tuple[ObservableEvaluatorDecorator, ...] = tuple(evaluators)
        self.retrievers: tuple[ObservableRetrieverDecorator, ...] = tuple(retrievers)
        self.alignment_cache = alignment_cache
        self.event_emitter = event_emitter
        self.curation_ledger = curation_ledger
        self.alignment_domains: dict[str, EvaluationDomain] = dict(
            alignment_domains or {}
        )

    def component_fingerprints(self) -> dict[str, str]:
        """Collect deterministic SHA-256 fingerprints across all suite components.

        Includes all registered evaluators, aligners, retrievers, and nested
        :class:`Fingerprintable` collaborators discovered via :func:`find_components`.

        Returns
        -------
        dict of str to str
            Sorted mapping from component key/path to SHA-256 hex digest.
        """
        fps: dict[str, str] = {}

        def _register(prefix: str, obj: Any) -> None:
            """Register ``obj`` and all recursively discovered sub-components."""
            if isinstance(obj, Fingerprintable):
                fps[prefix] = stable_fingerprint(obj.fingerprint())
            for sub_path, sub_obj in sorted(find_components(obj).items()):
                if isinstance(sub_obj, Fingerprintable):
                    fps[f"{prefix}.{sub_path}"] = stable_fingerprint(
                        sub_obj.fingerprint()
                    )

        for domain, aligner in sorted(
            self.aligners.items(), key=lambda item: item[0].value
        ):
            _register(f"aligner.{domain.value}.{type(aligner.inner).__name__}", aligner)
        for ev in self.evaluators:
            _register(f"evaluator.{ev.name}", ev)
        for idx, ret in enumerate(self.retrievers):
            _register(f"retriever.{idx}.{type(ret.inner).__name__}", ret)

        return dict(sorted(fps.items()))

    async def evaluate_snapshot(
        self,
        snapshot: RunSnapshot,
        *,
        references: Mapping[EvaluationDomain, Any] | None = None,
        dataset_id: str = "unknown_dataset",
        evaluation_id: str | None = None,
        curation_ledger: EpistemicCurationLedger | None = None,
    ) -> EvaluationReport:
        """Evaluate an immutable :class:`RunSnapshot` across all registered slices.

        Parameters
        ----------
        snapshot : RunSnapshot
            Hydrated run or external prediction snapshot.
        references : Mapping of EvaluationDomain to Any or None, optional
            Gold reference views/graphs keyed by :class:`EvaluationDomain`.
        dataset_id : str, default "unknown_dataset"
            Evaluated dataset or benchmark identifier.
        evaluation_id : str or None, optional
            Explicit evaluation run identifier; generated deterministically if omitted.
        curation_ledger : EpistemicCurationLedger or None, optional
            Optional HITL ledger recorded into :class:`ProvenanceBinding`.

        Returns
        -------
        EvaluationReport
            Immutable report bound to run provenance, evaluator fingerprints, and cost.
        """
        refs = dict(references or {})
        resolved_eval_id = evaluation_id or f"eval-{snapshot.run_id}-{uuid4().hex[:8]}"
        evaluator_fps = self.component_fingerprints()

        if (
            curation_ledger is not None
            and self.curation_ledger is not None
            and curation_ledger != self.curation_ledger
        ):
            raise ValueError(
                "evaluate_snapshot() received a curation_ledger that conflicts with "
                "the suite's configured curation_ledger."
            )
        effective_ledger = (
            curation_ledger if curation_ledger is not None else self.curation_ledger
        )
        if effective_ledger is not None:
            for domain, aligner in self.aligners.items():
                if domain not in refs:
                    continue
                inner = aligner.inner
                if (
                    isinstance(inner, _CurationAwareAligner)
                    and inner.curation_ledger != effective_ledger
                ):
                    raise ValueError(
                        f"Aligner for domain '{domain.value}' does not carry the "
                        "active curation_ledger; register it via "
                        "EvaluationSuiteBuilder.with_curation_ledger() or on the aligner."
                    )

        scheduled_domains = sorted(
            {ev.domain.value for ev in self.evaluators}
            | {dom.value for dom in self.aligners if dom in refs}
        )
        evaluator_names = [ev.name for ev in self.evaluators]

        emitter_ctx = (
            use_event_emitter(self.event_emitter)
            if self.event_emitter is not None
            else nullcontext(get_event_emitter())
        )

        with (
            emitter_ctx as emitter,
            use_evaluation_context(resolved_eval_id, snapshot.run_id),
        ):
            t0 = time.perf_counter()
            emitter.emit(
                EvaluationStarted(
                    evaluation_id=resolved_eval_id,
                    run_id=snapshot.run_id,
                    dataset_id=dataset_id,
                    domains=scheduled_domains,
                    evaluator_names=evaluator_names,
                )
            )

            alignments_by_domain: dict[EvaluationDomain, GraphAlignment] = {}
            for domain, aligner in self.aligners.items():
                if domain not in refs:
                    continue
                pred_view = snapshot.view_for_domain(domain)
                alignments_by_domain[domain] = await aligner.align(
                    pred_view,
                    refs[domain],
                    run_id=snapshot.run_id,
                    dataset_id=dataset_id,
                )

            def _resolve_alignment(
                ev: ObservableEvaluatorDecorator,
            ) -> GraphAlignment | None:
                """Resolve explicit, domain-matched, or cross-domain fallback alignment."""
                explicit = self.alignment_domains.get(ev.name)
                if explicit is not None:
                    return alignments_by_domain.get(explicit)
                direct = alignments_by_domain.get(ev.domain)
                if direct is not None:
                    return direct
                if ev.domain in {
                    EvaluationDomain.SPAN_GROUNDING,
                    EvaluationDomain.EXTRINSIC_RETRIEVAL,
                }:
                    for fallback_dom in (
                        EvaluationDomain.ARGUMENT_HYPERGRAPH,
                        EvaluationDomain.KNOWLEDGE_GRAPH,
                        EvaluationDomain.THEORY_NET,
                    ):
                        if fallback_dom in alignments_by_domain:
                            return alignments_by_domain[fallback_dom]
                return None

            slices: list[EvaluationSliceResult] = []
            for ev in self.evaluators:
                pred_view = snapshot.view_for_domain(ev.domain)
                if ev.is_unsupervised:
                    slices.append(ev.evaluate_unsupervised(pred_view))
                elif ev.domain in refs:
                    slices.append(
                        await ev.evaluate(
                            pred_view,
                            refs[ev.domain],
                            alignment=_resolve_alignment(ev),
                        )
                    )
                elif ev.supports_unsupervised:
                    slices.append(ev.evaluate_unsupervised(pred_view))
                else:
                    raise ValueError(
                        f"Evaluator '{ev.name}' ({ev.domain.value}) requires a gold "
                        "reference in 'references'."
                    )

            total_duration = time.perf_counter() - t0
            all_metrics = [m for sl in slices for m in sl.metrics]
            thresholded = [m for m in all_metrics if m.passes_threshold is not None]
            has_only_empty_slices = bool(slices) and all(
                any(b.bucket == "empty_cascade_slice" for b in sl.error_buckets)
                for sl in slices
            )
            if any(m.passes_threshold is False for m in thresholded):
                outcome: str = "fail"
            elif has_only_empty_slices:
                outcome = "inconclusive"
            elif thresholded or slices:
                outcome = "pass"
            else:
                outcome = "inconclusive"

            aligned_ledger_fps = {
                al.curation_ledger_fingerprint
                for al in alignments_by_domain.values()
                if al.curation_ledger_fingerprint is not None
            }
            if effective_ledger is not None:
                ledger_fp: str | None = stable_fingerprint(
                    effective_ledger.model_dump(mode="json")
                )
            elif len(aligned_ledger_fps) == 1:
                ledger_fp = next(iter(aligned_ledger_fps))
            elif len(aligned_ledger_fps) > 1:
                ledger_fp = stable_fingerprint(sorted(aligned_ledger_fps))
            else:
                ledger_fp = snapshot.provenance.curation_ledger_fingerprint
            dataset_fp = (
                _compute_reference_fingerprint(refs)
                if refs
                else snapshot.provenance.dataset_fingerprint
            )

            provenance = snapshot.provenance.model_copy(
                update={
                    "curation_ledger_fingerprint": ledger_fp,
                    "dataset_fingerprint": dataset_fp,
                    "evaluator_fingerprints": evaluator_fps,
                }
            )

            flat_metrics = {
                f"{sl.domain.value}.{m.name}": float(m.value)
                for sl in slices
                for m in sl.metrics
            }
            emitter.emit(
                EvaluationCompleted(
                    evaluation_id=resolved_eval_id,
                    run_id=snapshot.run_id,
                    metrics=flat_metrics,
                    outcome=outcome,
                    dataset_id=dataset_id,
                    domain=(
                        slices[0].domain.value
                        if len({sl.domain for sl in slices}) == 1
                        else None
                    ),
                    duration_seconds=round(total_duration, 6),
                    authoritative=provenance.authoritative,
                    evaluator_fingerprints=evaluator_fps,
                )
            )

            return EvaluationReport(
                evaluation_id=resolved_eval_id,
                dataset_id=dataset_id,
                provenance=provenance,
                cost_profile=snapshot.cost_profile,
                slices=tuple(slices),
                alignments=tuple(alignments_by_domain.values()),
                outcome=outcome,  # type: ignore[arg-type]
                summary=(
                    f"Evaluated {len(slices)} slice(s) over run '{snapshot.run_id}' "
                    f"(outcome={outcome}, authoritative={provenance.authoritative})."
                ),
            )

    async def evaluate_run(
        self,
        run_id: str,
        *,
        references: Mapping[EvaluationDomain, Any] | None = None,
        dataset_id: str = "unknown_dataset",
        evaluation_id: str | None = None,
        execution_result: ExecutionResult | None = None,
        curation_ledger: EpistemicCurationLedger | None = None,
    ) -> EvaluationReport:
        """Load ``run_id`` via ``snapshot_loader`` and run :meth:`evaluate_snapshot`."""
        if self.snapshot_loader is None:
            raise RuntimeError(
                "EvaluationSuite.evaluate_run() requires a configured RunSnapshotLoader."
            )
        snapshot = await self.snapshot_loader.load_snapshot(
            run_id, execution_result=execution_result
        )
        return await self.evaluate_snapshot(
            snapshot,
            references=references,
            dataset_id=dataset_id,
            evaluation_id=evaluation_id,
            curation_ledger=curation_ledger,
        )


class EvaluationSuiteBuilder:
    """Composition-root builder wiring readers, loader, cache, and observable evaluators."""

    def __init__(self) -> None:
        """Initialize an empty evaluation suite builder."""
        self._snapshot_loader: RunSnapshotLoader | None = None
        self._aligners: dict[EvaluationDomain, GraphAligner[Any, Any]] = {}
        self._evaluators: list[Evaluator[Any, Any] | UnsupervisedEvaluator[Any]] = []
        self._retrievers: list[ContextRetriever] = []
        self._alignment_cache: GraphAlignmentCache | None = None
        self._event_emitter: EventEmitter | None = None
        self._curation_ledger: EpistemicCurationLedger | None = None
        self._alignment_domains: dict[str, EvaluationDomain] = {}

    @classmethod
    def from_json_dirs(
        cls,
        *,
        runs_dir: str | Path,
        artifacts_dir: str | Path,
        reports_dir: str | Path | None = None,
        embedding_model: EmbeddingModel | None = None,
        schema: SchemaConfig | None = None,
        event_emitter: EventEmitter | None = None,
    ) -> EvaluationSuiteBuilder:
        """Create a builder wired to disk JSON readers at the outer composition root.

        Parameters
        ----------
        runs_dir : str or Path
            Directory containing ``{run_id}.json`` run manifests.
        artifacts_dir : str or Path
            Root directory containing ``{run_id}/{artifact_id}.json`` envelopes.
        reports_dir : str or Path or None, optional
            Optional reports directory enabling :class:`GraphAlignmentCache`.
        embedding_model : EmbeddingModel or None, optional
            Optional embedding model bound to :class:`InMemoryEmbeddingGraphReader`.
        schema : SchemaConfig or None, optional
            Optional active schema; defaults to ``DEFAULT_SCHEMA``.
        event_emitter : EventEmitter or None, optional
            Optional context-bound event emitter for lifecycle telemetry.

        Returns
        -------
        EvaluationSuiteBuilder
            Configured builder ready for aligner/evaluator registration.
        """
        manifest_reader = JsonRunManifestReader(runs_dir)
        artifact_reader = JsonArtifactReader(artifacts_dir)
        loader = RunSnapshotLoader(
            manifest_reader=manifest_reader,
            artifact_reader=artifact_reader,
            embedding_model=embedding_model,
            schema=schema or DEFAULT_SCHEMA,
        )
        builder = cls().with_snapshot_loader(loader)
        if reports_dir is not None:
            builder.with_alignment_cache(reports_dir)
        if event_emitter is not None:
            builder.with_event_emitter(event_emitter)
        return builder

    def with_snapshot_loader(self, loader: RunSnapshotLoader) -> EvaluationSuiteBuilder:
        """Register the port-injected :class:`RunSnapshotLoader`."""
        self._snapshot_loader = loader
        return self

    def with_alignment_cache(
        self, reports_dir_or_cache: str | Path | GraphAlignmentCache
    ) -> EvaluationSuiteBuilder:
        """Attach a :class:`GraphAlignmentCache` rooted at ``reports_dir_or_cache``."""
        self._alignment_cache = (
            reports_dir_or_cache
            if isinstance(reports_dir_or_cache, GraphAlignmentCache)
            else GraphAlignmentCache(reports_dir_or_cache)
        )
        return self

    def with_event_emitter(self, emitter: EventEmitter) -> EvaluationSuiteBuilder:
        """Bind an :class:`EventEmitter` for evaluation lifecycle events."""
        self._event_emitter = emitter
        return self

    def with_curation_ledger(
        self, ledger: EpistemicCurationLedger
    ) -> EvaluationSuiteBuilder:
        """Bind an :class:`EpistemicCurationLedger` propagated to suite aligners."""
        self._curation_ledger = ledger
        return self

    def with_aligner(self, aligner: GraphAligner[Any, Any]) -> EvaluationSuiteBuilder:
        """Register a :class:`GraphAligner` keyed by ``aligner.domain``."""
        self._aligners[aligner.domain] = aligner
        return self

    def with_evaluator(
        self,
        evaluator: Evaluator[Any, Any] | UnsupervisedEvaluator[Any],
        *,
        alignment_domain: EvaluationDomain | None = None,
    ) -> EvaluationSuiteBuilder:
        """Register a reference-based or unsupervised evaluator."""
        self._evaluators.append(evaluator)
        if alignment_domain is not None:
            self._alignment_domains[evaluator.name] = alignment_domain
        return self

    def with_retriever(self, retriever: ContextRetriever) -> EvaluationSuiteBuilder:
        """Register a :class:`ContextRetriever` for fingerprint tracking and logging."""
        self._retrievers.append(retriever)
        return self

    def build(self) -> EvaluationSuite:
        """Decorate all components via ``ensure_observable_evaluator()`` and build suite."""
        wrapped_aligners: dict[EvaluationDomain, ObservableAlignerDecorator] = {}
        for domain, aligner in self._aligners.items():
            if self._curation_ledger is not None:
                target_aligner: Any = (
                    aligner.inner
                    if isinstance(aligner, ObservableAlignerDecorator)
                    else aligner
                )
                if isinstance(target_aligner, _CurationAwareAligner):
                    if target_aligner.curation_ledger is None:
                        target_aligner.curation_ledger = self._curation_ledger
                    elif target_aligner.curation_ledger != self._curation_ledger:
                        raise ValueError(
                            f"Aligner for domain '{domain.value}' has a conflicting "
                            "curation_ledger relative to with_curation_ledger()."
                        )
            wrapped_aligners[domain] = ensure_observable_aligner(
                aligner, cache=self._alignment_cache
            )

        wrapped_evaluators: list[ObservableEvaluatorDecorator] = []
        for ev in self._evaluators:
            wrapped = ensure_observable_evaluator(ev)
            assert isinstance(wrapped, ObservableEvaluatorDecorator)
            wrapped_evaluators.append(wrapped)

        wrapped_retrievers: list[ObservableRetrieverDecorator] = []
        for ret in self._retrievers:
            wrapped = ensure_observable_evaluator(ret)
            assert isinstance(wrapped, ObservableRetrieverDecorator)
            wrapped_retrievers.append(wrapped)

        return EvaluationSuite(
            snapshot_loader=self._snapshot_loader,
            aligners=wrapped_aligners,
            evaluators=wrapped_evaluators,
            retrievers=wrapped_retrievers,
            alignment_cache=self._alignment_cache,
            event_emitter=self._event_emitter,
            curation_ledger=self._curation_ledger,
            alignment_domains=self._alignment_domains,
        )


__all__ = [
    "EvaluationSuite",
    "EvaluationSuiteBuilder",
]
