"""Discover and register local benchmark and manifest files."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

from episteme_studio.domain.evaluation import (
    BenchmarkDescriptor,
    BenchmarkPreviewResponse,
    BenchmarkValidationResult,
    RegisterBenchmarkRequest,
)
from episteme_studio.security import resolve_safe_child, validate_safe_identifier

logger = logging.getLogger(__name__)


from episteme_studio.adapters.evaluation.benchmark_metadata import (
    enrich_benchmark_descriptor,
)
from episteme_studio.adapters.evaluation.benchmark_preview import get_benchmark_preview
from episteme_studio.adapters.evaluation.benchmark_validation import validate_benchmark


def _resolve_workspace_root() -> Path:
    """Resolve the monorepo workspace root containing ``datasets/``."""
    curr = Path(__file__).resolve()
    for parent in curr.parents:
        if (parent / "datasets").is_dir():
            return parent
    return Path.cwd()


_WORKSPACE_ROOT = _resolve_workspace_root()
_DEFAULT_EVAL_DATA_DIR = _WORKSPACE_ROOT / "datasets"
_DEFAULT_EVAL_MANIFESTS_DIR = _WORKSPACE_ROOT / "datasets" / "manifests"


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
            Path(manifests_dir) if manifests_dir else _DEFAULT_EVAL_MANIFESTS_DIR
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
                gold_standard_path=str(cpm_gold),
                queries_path=str(cpm_queries)
                if cpm_queries and cpm_queries.is_file()
                else None,
                available=bool(cpm_queries and cpm_queries.is_file()),
            ),
        ]

        # Also check for SciERC extraction benchmark
        scierc_cand = _find_candidate_file("scierc_test.json") or _find_candidate_file(
            "test.json"
        )
        if scierc_cand and scierc_cand.is_file():
            benchmarks.append(
                BenchmarkDescriptor(
                    id="scierc_scientific_ie",
                    name="SciERC Scientific Information Extraction",
                    description="Multi-task scientific information extraction benchmark from AI paper abstracts.",
                    task_type="extraction",
                    gold_standard_path=str(scierc_cand),
                    available=True,
                    domain="Computer Science / NLP",
                    level=1,
                    license="CC-BY-4.0",
                )
            )

        # Scan for any additional .jsonld or .json gold files across data dirs
        registered_ids = {b.id for b in benchmarks}
        search_dirs = [
            self.eval_data_dir,
            _WORKSPACE_ROOT / "datasets",
            Path.cwd() / "datasets",
        ]
        for s_dir in search_dirs:
            if s_dir.is_dir():
                for p in sorted(s_dir.glob("*.jsonld")):
                    if p.stem not in registered_ids:
                        registered_ids.add(p.stem)
                        benchmarks.append(
                            BenchmarkDescriptor(
                                id=p.stem,
                                name=f"Benchmark: {p.stem}",
                                description=f"Auto-discovered gold benchmark from {p.name}",
                                task_type="structuralist",
                                gold_standard_path=str(p),
                                available=True,
                            )
                        )

        return [enrich_benchmark_descriptor(b) for b in benchmarks]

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

        for p in sorted(self.manifests_dir.glob("*.yaml")):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                manifests.append(
                    {
                        "id": p.stem,
                        "path": str(p),
                        "run_id": data.get("run_id", p.stem),
                        "dataset_type": data.get("corpus", {}).get(
                            "dataset_type", "unknown"
                        ),
                        "strategy": data.get("strategy")
                        or data.get("corpus", {}).get("strategy"),
                        "gold_path": data.get("corpus", {}).get("gold_standard_path"),
                    }
                )
            except Exception as e:  # noqa: BLE001 baseline
                logger.debug("Failed to inspect manifest %s: %s", p, e)

        return manifests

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
        gold_file = resolve_safe_child(self.eval_data_dir, f"{safe_id}.jsonld")

        # Determine if string is raw JSON or path
        content = request.gold_standard_jsonld
        if Path(content).is_file():
            content = Path(content).read_text(encoding="utf-8")

        with open(gold_file, "w", encoding="utf-8") as f:
            f.write(content)

        queries_file: Path | None = None
        if request.queries_yaml:
            queries_file = resolve_safe_child(
                self.eval_data_dir, f"{safe_id}_queries.yaml"
            )
            q_content = request.queries_yaml
            if Path(q_content).is_file():
                q_content = Path(q_content).read_text(encoding="utf-8")
            with open(queries_file, "w", encoding="utf-8") as f:
                f.write(q_content)

        return BenchmarkDescriptor(
            id=request.id,
            name=request.name,
            description=request.description,
            task_type=request.task_type,
            gold_standard_path=str(gold_file),
            queries_path=str(queries_file) if queries_file else None,
            available=True,
        )

    def get_benchmark_preview(
        self, benchmark_id: str, limit: int = 50
    ) -> BenchmarkPreviewResponse:
        """Load a bounded preview of the selected benchmark."""
        return get_benchmark_preview(self.discover_benchmarks(), benchmark_id, limit)

    def validate_benchmark(self, raw_content: str) -> BenchmarkValidationResult:
        """Validate the supported benchmark dataset formats."""
        return validate_benchmark(raw_content)
