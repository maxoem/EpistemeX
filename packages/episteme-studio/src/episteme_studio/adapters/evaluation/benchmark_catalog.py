"""Discover and register local benchmark and manifest files."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

from episteme_studio.adapters.evaluation.benchmark_arguments import argument_format
from episteme_studio.adapters.evaluation.benchmark_formats import (
    DECLARED_BENCHMARKS,
    PAIRED_BENCHMARKS,
    benchmark_format,
    parse_benchmark,
)
from episteme_studio.adapters.evaluation.benchmark_metadata import (
    enrich_benchmark_descriptor,
)
from episteme_studio.adapters.evaluation.benchmark_preview import get_benchmark_preview
from episteme_studio.adapters.evaluation.benchmark_validation import validate_benchmark
from episteme_studio.domain.evaluation import (
    BenchmarkDescriptor,
    BenchmarkPreviewResponse,
    BenchmarkSplitResource,
    BenchmarkValidationResult,
    RegisterBenchmarkRequest,
)
from episteme_studio.security import resolve_safe_child, validate_safe_identifier

logger = logging.getLogger(__name__)


def _resolve_workspace_root() -> Path:
    """Resolve the monorepo workspace root containing ``datasets/``."""
    curr = Path(__file__).resolve()
    for parent in curr.parents:
        if (parent / "datasets").is_dir():
            return parent
    return Path.cwd()


_WORKSPACE_ROOT = _resolve_workspace_root()
_DEFAULT_EVAL_DATA_DIR = _WORKSPACE_ROOT / "datasets"


class BenchmarkCatalogReader:
    """Discover, preview, and validate file-backed benchmarks and manifests."""

    def __init__(
        self,
        eval_data_dir: Path | str | None = None,
        manifests_dir: Path | str | None = None,
    ) -> None:
        """Bind the benchmark and manifest directories."""
        self.eval_data_dir = (
            Path(eval_data_dir) if eval_data_dir else _DEFAULT_EVAL_DATA_DIR
        )
        self.manifests_dir = (
            Path(manifests_dir) if manifests_dir else self.eval_data_dir / "manifests"
        )

    def discover_benchmarks(self) -> list[BenchmarkDescriptor]:
        """Discover registered gold-standard benchmarks available on filesystem.

        Returns
        -------
        list of BenchmarkDescriptor
            Available benchmark descriptors.
        """

        def _find_candidate_file(name: str) -> Path | None:
            cands = [
                self.eval_data_dir / name,
                _WORKSPACE_ROOT / "datasets" / name,
                Path("datasets") / name,
                Path.cwd() / "datasets" / name,
            ]
            for c in cands:
                if c.is_file():
                    return c
            return None

        cpm_gold = _find_candidate_file("stnb_cpm_pilot.jsonld") or (
            self.eval_data_dir / "stnb_cpm_pilot.jsonld"
        )
        cpm_queries = _find_candidate_file("stnb_cpm_queries.yaml")
        fc_gold = _find_candidate_file("stnb_festinger_carlsmith_1959.jsonld") or (
            self.eval_data_dir / "stnb_festinger_carlsmith_1959.jsonld"
        )
        fc_queries = _find_candidate_file("stnb_festinger_carlsmith_queries.yaml")
        cd_gold = _find_candidate_file("stnb_cognitive_dissonance.jsonld") or (
            self.eval_data_dir / "stnb_cognitive_dissonance.jsonld"
        )

        benchmarks: list[BenchmarkDescriptor] = [
            BenchmarkDescriptor(
                id="stnb_festinger_carlsmith_1959",
                name="STNB Festinger & Carlsmith (1959) Cognitive Dissonance",
                description=(
                    "Formal structuralist reconstruction of Festinger & Carlsmith (1959) "
                    "Forced Compliance experiment with exact character-span grounding, "
                    "ratio axioms, and Janis-King alternative rehearsal dialectics."
                ),
                task_type="structuralist",
                tier="tier3_stnb",
                gold_standard_path=str(fc_gold),
                queries_path=str(fc_queries)
                if fc_queries and fc_queries.is_file()
                else None,
                available=fc_gold.is_file(),
            ),
            BenchmarkDescriptor(
                id="stnb_cognitive_dissonance",
                name="STNB Cognitive Dissonance Theory-Net (General)",
                description=(
                    "Comprehensive structuralist reconstruction of Festinger's cognitive "
                    "dissonance theory across multiple empirical domains, actual models, "
                    "and constraints."
                ),
                task_type="structuralist",
                tier="tier3_stnb",
                gold_standard_path=str(cd_gold),
                available=cd_gold.is_file(),
            ),
            BenchmarkDescriptor(
                id="stnb_cpm_pilot",
                name="STNB Classical Particle Mechanics (CPM Pilot)",
                description=(
                    "Formal structuralist reconstruction of Newton's Principia (1687) "
                    "following Balzer et al. (1987). Verifies Bourbaki model decomposition, "
                    "axiom coverage, and specialization posets."
                ),
                task_type="structuralist",
                tier="tier3_stnb",
                gold_standard_path=str(cpm_gold),
                queries_path=str(cpm_queries)
                if cpm_queries and cpm_queries.is_file()
                else None,
                available=cpm_gold.is_file(),
            ),
            BenchmarkDescriptor(
                id="stnb_competency_queries",
                name="Principia Downstream Competency Suite",
                description=(
                    "Batch information retrieval competency query testbed evaluating "
                    "downstream utility via MRR, Hits@k, and nDCG."
                ),
                task_type="retrieval",
                tier="tier3_stnb",
                gold_standard_path=str(cpm_gold),
                queries_path=str(cpm_queries)
                if cpm_queries and cpm_queries.is_file()
                else None,
                available=bool(cpm_gold.is_file() and cpm_queries),
            ),
        ]

        manifests = self.discover_manifests()
        declared_scierc = [
            Path(row["resolved_gold_path"])
            for row in manifests
            if row["dataset_type"] == "scierc" and row["resolved_gold_path"]
        ]
        scierc_path = (
            next(iter(declared_scierc), None)
            or _find_candidate_file("scierc/test.json")
            or _find_candidate_file("scierc_test.json")
            or _find_candidate_file("test.json")
            or self.eval_data_dir / "scierc" / "test.json"
        )
        benchmarks.append(
            BenchmarkDescriptor(
                id="scierc_scientific_ie",
                name="SciERC Scientific Information Extraction",
                description="Multi-task scientific information extraction benchmark from AI paper abstracts.",
                task_type="extraction",
                tier="tier1_external",
                gold_standard_path=str(scierc_path),
                available=scierc_path.is_file(),
            )
        )

        # Scan for any additional .jsonld or .json gold files across data dirs
        registered_ids = {b.id for b in benchmarks}
        search_dirs = [
            self.eval_data_dir,
            _WORKSPACE_ROOT / "datasets",
            Path.cwd() / "datasets",
        ]
        for directory in search_dirs:
            for pattern, task_type, tier in (
                ("*.jsonld", "structuralist", "tier3_stnb"),
                ("*.graphqa.json", "graph_qa", "tier2_graph_qa"),
            ):
                for path in sorted(directory.glob(pattern)):
                    benchmark_id = path.name.removesuffix(pattern[1:])
                    if benchmark_id in registered_ids or not path.is_file():
                        continue
                    registered_ids.add(benchmark_id)
                    queries = path.with_name(f"{benchmark_id}_queries.yaml")
                    benchmarks.append(
                        BenchmarkDescriptor(
                            id=benchmark_id,
                            name=f"Benchmark: {benchmark_id}",
                            description=f"Auto-discovered gold benchmark from {path.name}",
                            task_type=task_type,
                            dataset_type="graph_qa"
                            if task_type == "graph_qa"
                            else None,
                            tier=tier
                            if task_type == "graph_qa"
                            or benchmark_id.startswith("stnb_")
                            else None,
                            gold_standard_path=str(path),
                            queries_path=str(queries)
                            if task_type == "structuralist" and queries.is_file()
                            else None,
                        )
                    )

        results = [enrich_benchmark_descriptor(b) for b in benchmarks]
        for manifest in manifests:
            is_declared = manifest["dataset_type"] in DECLARED_BENCHMARKS or (
                manifest["dataset_type"] == "scierc" and manifest["id"] != "eval_scierc"
            )
            if is_declared and manifest["id"] not in registered_ids:
                results.append(self._declared_benchmark(manifest))
                registered_ids.add(manifest["id"])
        return results

    @staticmethod
    def _declared_benchmark(manifest: dict[str, Any]) -> BenchmarkDescriptor:
        """Describe an explicitly declared gold resource and any required companion."""
        dataset_type = manifest["dataset_type"]
        name, companion, task_type = DECLARED_BENCHMARKS.get(
            dataset_type, (manifest["id"], None, "extraction")
        )
        splits: dict[str, BenchmarkSplitResource] = {}
        for key, value in (
            ("gold", manifest["resolved_gold_path"]),
            (companion, manifest.get("resolved_companion_path")),
        ):
            if key is None or not value:
                continue
            path = Path(value)
            try:
                size_bytes = path.stat().st_size
            except OSError as error:
                logger.debug("Failed to inspect catalog resource %s: %s", path, error)
                continue
            splits[key] = BenchmarkSplitResource(
                name=key,
                path=value,
                format=path.suffix.lstrip(".").lower() or "json",
                size_bytes=size_bytes,
            )
        return BenchmarkDescriptor(
            id=manifest["id"],
            name=name,
            description=f"{name} gold annotations declared in {manifest['id']}.",
            task_type=task_type,
            dataset_type=dataset_type,
            tier="tier1_external",
            gold_standard_path=manifest["resolved_gold_path"] or "",
            available="gold" in splits and (companion is None or companion in splits),
            level=1,
            splits=splits,
        )

    def discover_manifests(self) -> list[dict[str, Any]]:
        """Discover existing evaluation YAML manifests.

        Returns
        -------
        list of dict of str to Any
            Manifest descriptors with id, path, run_id, and task_type.
        """
        manifests: list[dict[str, Any]] = []
        if not self.manifests_dir.is_dir():
            return manifests

        for path in sorted(self.manifests_dir.iterdir()):
            if path.suffix not in {".yaml", ".yml"}:
                continue
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not isinstance(
                    data.get("corpus"), dict
                ):
                    raise TypeError(
                        "Expected a manifest mapping with a corpus section."
                    )
                corpus = data["corpus"]
                gold_path = corpus.get("gold_standard_path")
                resolved = self._resolve_manifest_resource(path, gold_path)
                dataset_type = corpus.get("dataset_type") or "structuralist"
                if not isinstance(dataset_type, str):
                    raise TypeError("Expected corpus.dataset_type to be a string.")
                row = {
                    "id": path.stem,
                    "path": str(path),
                    "run_id": data.get("run_id") or path.stem,
                    "dataset_type": dataset_type,
                    "strategy": data.get("strategy") or corpus.get("strategy"),
                    "gold_path": gold_path,
                    "resolved_gold_path": str(resolved) if resolved else None,
                    "gold_available": resolved is not None,
                }
                if dataset_type in PAIRED_BENCHMARKS:
                    _, companion, _ = PAIRED_BENCHMARKS[dataset_type]
                    companion_path = corpus.get(f"{companion}_path")
                    resource = self._resolve_manifest_resource(path, companion_path)
                    row.update(
                        companion_path=companion_path,
                        resolved_companion_path=str(resource) if resource else None,
                        companion_available=resource is not None,
                    )
                manifests.append(row)
            except (OSError, TypeError, ValueError, yaml.YAMLError) as error:
                logger.debug("Failed to inspect manifest %s: %s", path, error)
        return manifests

    def _resolve_manifest_resource(self, manifest: Path, raw_path: Any) -> Path | None:
        """Resolve a manifest resource within the configured benchmark directory."""
        if not isinstance(raw_path, str) or not raw_path or "\x00" in raw_path:
            return None
        path = Path(raw_path)
        root = self.eval_data_dir.resolve()
        for candidate in (manifest.parent / path, root.parent / path, root / path):
            resolved = candidate.resolve()
            if resolved.is_relative_to(root) and resolved.is_file():
                return resolved
        return None

    def register_benchmark(
        self, request: RegisterBenchmarkRequest
    ) -> BenchmarkDescriptor:
        """Register a new gold-standard benchmark in the filesystem catalog.

        Parameters
        ----------
        request : RegisterBenchmarkRequest
            Benchmark metadata and raw contents.

        Returns
        -------
        BenchmarkDescriptor
            Registered benchmark descriptor.
        """
        self.eval_data_dir.mkdir(parents=True, exist_ok=True)
        safe_id = validate_safe_identifier(request.id, "benchmark_id")

        content = _read_inline_or_path(request.gold_standard_jsonld)
        detected_kind = _detect_benchmark_kind(content)
        dataset_type = request.dataset_type or detected_kind
        ext = _resolve_benchmark_extension(
            request.file_format, detected_kind, request.task_type, content
        )
        gold_file = resolve_safe_child(self.eval_data_dir, f"{safe_id}.{ext}")
        gold_file.write_text(content, encoding="utf-8")

        queries_file: Path | None = None
        if request.queries_yaml:
            queries_file = resolve_safe_child(
                self.eval_data_dir, f"{safe_id}_queries.yaml"
            )
            q_content = _read_inline_or_path(request.queries_yaml)
            queries_file.write_text(q_content, encoding="utf-8")

        if dataset_type in DECLARED_BENCHMARKS or dataset_type == "scierc":
            self.manifests_dir.mkdir(parents=True, exist_ok=True)
            manifest_file = resolve_safe_child(self.manifests_dir, f"{safe_id}.yaml")
            manifest_payload = {
                "run_id": f"{safe_id}_eval",
                "corpus": {
                    "dataset_type": dataset_type,
                    "gold_standard_path": gold_file.name,
                },
            }
            manifest_file.write_text(
                yaml.safe_dump(manifest_payload, sort_keys=False), encoding="utf-8"
            )

        tier = (
            "tier2_graph_qa"
            if ext == "graphqa.json" or request.task_type == "graph_qa"
            else "tier3_stnb"
            if ext == "jsonld"
            else "tier1_external"
        )

        return BenchmarkDescriptor(
            id=request.id,
            name=request.name,
            description=request.description,
            task_type=request.task_type,
            dataset_type=dataset_type,
            tier=tier,
            gold_standard_path=str(gold_file),
            queries_path=str(queries_file) if queries_file else None,
            available=True,
        )

    def get_benchmark_preview(
        self, benchmark_id: str, limit: int = 50
    ) -> BenchmarkPreviewResponse:
        """Load a bounded preview of the selected benchmark."""
        return get_benchmark_preview(self.discover_benchmarks(), benchmark_id, limit)

    def validate_benchmark(
        self, raw_content: str, companion_content: str | None = None
    ) -> BenchmarkValidationResult:
        """Validate the supported benchmark dataset formats."""
        return validate_benchmark(raw_content, companion_content)


_ALLOWED_EXTENSIONS = frozenset(
    {"jsonld", "graphqa.json", "json", "jsonl", "yaml", "yml", "xml"}
)


def _read_inline_or_path(value: str) -> str:
    """Return raw content from inline text or a local filesystem path."""
    if len(value) < 1024 and "\n" not in value:
        candidate = Path(value)
        try:
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        except OSError:
            pass
    return value


def _detect_benchmark_kind(raw_content: str) -> str | None:
    """Best-effort format detection for a registered benchmark payload."""
    arg_kind = argument_format(raw_content)
    if arg_kind is not None:
        return arg_kind
    try:
        parsed = parse_benchmark(raw_content)
    except (ValueError, yaml.YAMLError):
        return None
    return benchmark_format(parsed)


def _resolve_benchmark_extension(
    file_format: str | None,
    detected_kind: str | None,
    task_type: str,
    raw_content: str,
) -> str:
    """Determine a safe filename extension for the registered benchmark."""
    if file_format:
        normalized = file_format.strip().lstrip(".").lower()
        if normalized in _ALLOWED_EXTENSIONS:
            return normalized
        raise ValueError(f"Unsupported benchmark file format: {file_format!r}")

    if detected_kind == "graph_qa" or task_type == "graph_qa":
        return "graphqa.json"
    if detected_kind == "stnb" or task_type == "structuralist":
        return "jsonld"
    if detected_kind == "arg_microtexts":
        return "xml"
    if detected_kind == "retrieval":
        return "yaml"
    if detected_kind in ("scierc", "scifact") and "\n" in raw_content.strip():
        return "jsonl"
    return "json"
