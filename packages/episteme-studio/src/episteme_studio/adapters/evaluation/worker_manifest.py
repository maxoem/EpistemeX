"""Execute evaluations from benchmark manifests."""

from __future__ import annotations

from pathlib import Path

import yaml

from episteme_studio.adapters.evaluation.benchmark_catalog import _WORKSPACE_ROOT
from episteme_studio.adapters.evaluation.worker_benchmarks import _load_benchmark_bundle
from episteme_studio.adapters.evaluation.worker_reports import (
    _map_slices_to_detail,
    _persist_evaluation_report,
)
from episteme_studio.adapters.evaluation.worker_scoring import evaluate_run
from episteme_studio.domain.evaluation import (
    EvaluationReportDetail,
)
from episteme_studio.ports.evaluation import (
    BenchmarkCatalogPort,
)
from episteme_studio.ports.read import EvaluationArtifactPort


async def evaluate_manifest(
    benchmarks: BenchmarkCatalogPort,
    eval_data_dir: Path,
    reports_dir: Path,
    manifest_path: str | Path,
    baseline: str | None = None,
    build_graph: bool = False,
    reader: EvaluationArtifactPort | None = None,
) -> EvaluationReportDetail:
    """Execute a manifest-driven evaluation run and return domain detail.

    Parameters
    ----------
    manifest_path : str or Path
        Path to YAML manifest file.
    baseline : str, optional
        Offline baseline override (``'naive_kg'``).
    build_graph : bool, default False
        Whether to trigger live pipeline generation prior to scoring.
        Requires a configured ``ModelPorts`` worker and raises
        :class:`NotImplementedError` in offline adapter mode.
    reader : EvaluationArtifactPort or None, optional
        Artifact reader used to hydrate persisted predictions for the
        manifest's ``run_id``.

    Returns
    -------
    EvaluationReportDetail
        Parsed domain report detail.

    Raises
    ------
    NotImplementedError
        If ``build_graph=True`` is requested without a configured pipeline worker.
    FileNotFoundError
        If the manifest or its referenced gold standard file does not exist.
    ValueError
        If neither a persisted run (via ``reader``) nor a supported offline
        ``baseline`` is provided to generate predictions.
    """

    from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
    from episteme_eval.baselines.tier0_floors import HeuristicClauseTripleFloor
    from episteme_eval.evaluators.knowledge_graph import (
        GraphEditRateScorer,
        StrictExactTripleEvaluator,
        TokenOverlapTripleScorer,
    )

    if build_graph:
        raise NotImplementedError(
            "evaluate_manifest(build_graph=True) requires a configured "
            "ModelPorts pipeline worker; run the pipeline first or pass "
            "build_graph=False with a persisted run."
        )
    path = Path(manifest_path)
    if not path.is_file():
        raise FileNotFoundError(f"Manifest not found: {path}")

    manifest_data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    run_id = str(manifest_data.get("run_id") or path.stem)
    corpus = manifest_data.get("corpus") or {}
    dataset_type = str(corpus.get("dataset_type") or "structuralist")
    raw_gold = str(corpus.get("gold_standard_path") or "")
    limit = corpus.get("limit")

    if not raw_gold:
        raise ValueError(
            f"Manifest {path} is missing required 'corpus.gold_standard_path'."
        )

    gold_candidates = [
        Path(raw_gold),
        path.parent / raw_gold,
        _WORKSPACE_ROOT / raw_gold,
        eval_data_dir / Path(raw_gold).name,
    ]
    target_gold_path = next(
        (cand for cand in gold_candidates if cand.is_file()),
        None,
    )
    if target_gold_path is None:
        raise FileNotFoundError(
            f"Gold standard benchmark not found for manifest {path}: {raw_gold}"
        )

    if reader is not None and reader.list_envelopes(run_id):
        return await evaluate_run(
            benchmarks,
            eval_data_dir,
            reports_dir,
            run_id=run_id,
            reader=reader,
            gold_standard_path=str(target_gold_path),
            strategy=dataset_type,
            baseline=baseline,
            persist=True,
        )

    if baseline and baseline.strip().lower() == "naive_kg":
        gold_bundle = _load_benchmark_bundle(
            target_gold_path,
            dataset_type=dataset_type,
            limit=int(limit) if limit is not None else None,
        )
        floor = HeuristicClauseTripleFloor(schema=gold_bundle.schema_config)
        floor_res = floor.extract_chunks(
            gold_bundle.chunks,
            documents=gold_bundle.documents,
            run_id=f"baseline_naive_kg_{run_id}",
        )
        floor_kg = floor_res.snapshot.knowledge_graph
        gold_kg = gold_bundle.to_knowledge_graph_view()
        eval_schema = gold_bundle.schema_config
        kg_aligner = OptimalBipartiteTripleAligner(schema=eval_schema)
        kg_alignment = await kg_aligner.align(
            floor_kg, gold_kg, run_id=run_id, dataset_id=str(target_gold_path)
        )
        slices = [
            await StrictExactTripleEvaluator(schema=eval_schema).evaluate(
                floor_kg, gold_kg, alignment=kg_alignment
            ),
            await TokenOverlapTripleScorer(schema=eval_schema).evaluate(
                floor_kg, gold_kg, alignment=kg_alignment
            ),
            await GraphEditRateScorer(schema=eval_schema, aligner=kg_aligner).evaluate(
                floor_kg, gold_kg, alignment=kg_alignment
            ),
        ]
        summary_md = f"## Manifest Baseline Evaluation (`{run_id}`, `naive_kg`)"
        detail = _map_slices_to_detail(
            evaluation_id=f"eval_{run_id}",
            run_id=run_id,
            dataset_ref=str(target_gold_path),
            dataset_type=dataset_type,
            slices=slices,
            summary_markdown=summary_md,
            alignment=kg_alignment,
        )
        _persist_evaluation_report(reports_dir, detail, summary_md)
        return detail

    raise ValueError(
        f"No persisted artifacts found for manifest run_id '{run_id}' and no "
        "supported offline baseline ('naive_kg') was requested."
    )
