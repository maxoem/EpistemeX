"""Execute run evaluations through Suite 15 scorers."""

from __future__ import annotations

from pathlib import Path

from episteme_contracts.domain import (
    TheoryNet,
)
from episteme_contracts.evaluation import (
    EvaluationSliceResult,
    GraphAlignment,
)

from episteme_studio.adapters.evaluation.worker_benchmarks import _load_benchmark_bundle
from episteme_studio.adapters.evaluation.worker_reports import (
    _map_slices_to_detail,
    _persist_evaluation_report,
)
from episteme_studio.adapters.evaluation.worker_retrieval import (
    evaluate_baseline,
    evaluate_retrieval,
)
from episteme_studio.adapters.evaluation.worker_targets import (
    _coerce_theory_net,
    _extract_kg_from_target,
    _load_run_evaluation_target,
)
from episteme_studio.domain.evaluation import (
    EvaluationReportDetail,
)
from episteme_studio.ports.evaluation import (
    BenchmarkCatalogPort,
)
from episteme_studio.ports.read import EvaluationArtifactPort

_MODEL_CLASS_DISPLAY: tuple[tuple[str, str], ...] = (
    ("potential_models", "M_p"),
    ("actual_models", "M"),
    ("partial_potential_models", "M_{pp}"),
    ("constraints", "GC"),
    ("paradigms", "I_0"),
    ("theory_elements", "T"),
)


def _build_structuralist_summary_markdown(
    subsumption_slice: EvaluationSliceResult,
    poset_slice: EvaluationSliceResult,
) -> str:
    """Format structuralist subsumption and poset Markdown consumed by Studio parsers."""
    sub_metrics = {m.name: m.value for m in subsumption_slice.metrics}
    pos_metrics = {m.name: m.value for m in poset_slice.metrics}
    comp = sub_metrics.get("component_completeness", 0.0)
    aor = sub_metrics.get("aor", 0.0)
    pfs = sub_metrics.get("pfs", 0.0)
    edge_fid = sub_metrics.get("edge_fidelity", 0.0)

    ref_counts = subsumption_slice.metadata.get("component_counts_ref", {})
    pred_counts = subsumption_slice.metadata.get("component_counts_pred", {})
    matches = subsumption_slice.metadata.get("component_matches", {})

    lines = [
        "## Formal Structuralist Evaluation",
        f"- **Model Component Completeness (MCC):** {comp:.4f}",
        f"- **Axiomatic Omission Rate (AOR):** {aor:.4f}",
        f"- **Property Fidelity Score (PFS):** {pfs:.4f}",
        f"- **Edge Fidelity:** {edge_fid:.4f}",
        "",
        "### Model Class Decomposition Breakdown",
        "| Model Class | Symbol | Reference | Predicted | Matched | Completeness |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for c_name, sym in _MODEL_CLASS_DISPLAY:
        ref_c = int(ref_counts.get(c_name, 0))
        pred_c = int(pred_counts.get(c_name, 0))
        match_c = int(matches.get(c_name, 0))
        pct = sub_metrics.get(f"completeness_{c_name}", 1.0) * 100.0
        lines.append(
            f"| `{c_name}` | ${sym}$ | {ref_c} | {pred_c} | {match_c} | {pct:.1f}% |"
        )

    pos_meta = poset_slice.metadata
    root_elem = pos_meta.get("root_element") or pos_meta.get("gold_root_id") or ""
    pred_edges = int(pos_meta.get("num_predicted_edges", 0))
    ref_edges = int(pos_meta.get("num_reference_edges", 0))
    lines.extend(
        [
            "",
            "### Specialization Poset Evaluation",
            f"- **DAG Acyclicity:** {bool(pos_metrics.get('is_dag', 0.0) >= 1.0)}",
            f"- **Root Conformity:** {bool(pos_metrics.get('root_conformity', 0.0) >= 1.0)}",
            f"- **Poset F1:** {pos_metrics.get('poset_f1', 0.0):.4f}",
            f"- **Edges:** Predicted = {pred_edges}, Reference = {ref_edges}",
        ]
    )
    if root_elem:
        lines.append(f"- **Root:** `{root_elem}`")
    return "\n".join(lines)


async def evaluate_run(
    benchmarks: BenchmarkCatalogPort,
    eval_data_dir: Path,
    reports_dir: Path,
    run_id: str,
    reader: EvaluationArtifactPort,
    gold_standard_path: str | Path | None = None,
    benchmark_id: str | None = None,
    queries_path: str | Path | None = None,
    strategy: str | None = None,
    baseline: str | None = None,
    min_mcc: float = 1.0,
    min_pfs: float = 0.8,
    sim_threshold: float = 0.50,
    persist: bool = True,
    llm_model: str | None = None,
    embedding_model: str | None = None,
) -> EvaluationReportDetail:
    """Evaluate a completed pipeline run against a gold standard in-memory.

    Parameters
    ----------
    run_id : str
        Identifier of target run to evaluate.
    reader : EvaluationArtifactPort
        Studio artifact reader to load run intermediate outputs.
    gold_standard_path : str or Path, optional
        Path to gold benchmark annotations.
    benchmark_id : str, optional
        Identifier of registered benchmark if path omitted.
    queries_path : str or Path, optional
        Path to competency retrieval queries YAML.
    strategy : str, optional
        Evaluation strategy override ('structuralist', 'extraction', etc.).
    baseline : str, optional
        Comparative baseline to evaluate alongside ('naive_kg', 'text_rag').
    min_mcc : float, default 1.0
        Minimum Model Component Completeness threshold.
    min_pfs : float, default 0.8
        Minimum Property Fidelity Score threshold.
    sim_threshold : float, default 0.50
        Soft alignment cosine threshold.
    persist : bool, default True
        Whether to write report JSON & MD to reports_dir.

    Returns
    -------
    EvaluationReportDetail
        Synthesized evaluation report.
    """

    from episteme_eval.alignment.structuralist_aligner import (
        OptimalStructuralistAligner,
    )
    from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
    from episteme_eval.benchmarks.structuralist import load_structuralist_benchmark
    from episteme_eval.evaluators.knowledge_graph import (
        GraphEditRateScorer,
        StrictExactTripleEvaluator,
        TokenOverlapTripleScorer,
    )
    from episteme_eval.evaluators.theory_net import (
        SpecializationPosetEvaluator,
        StructuralistSubsumptionEvaluator,
    )
    from episteme_eval.hydration.views import (
        SnapshotKnowledgeGraphView,
        SnapshotTheoryNetView,
    )

    # 1. Resolve gold benchmark path and competency queries
    target_gold = gold_standard_path
    target_queries = queries_path

    if not target_gold and benchmark_id:
        for bm in benchmarks.discover_benchmarks():
            if bm.id == benchmark_id:
                target_gold = bm.gold_standard_path
                target_queries = target_queries or bm.queries_path
                break

    if not target_gold:
        # Fallback to default STNB pilot
        target_gold = str(eval_data_dir / "stnb_cpm_pilot.jsonld")
        if not target_queries:
            q_cand = eval_data_dir / "stnb_cpm_queries.yaml"
            if q_cand.is_file():
                target_queries = str(q_cand)

    target_gold_path = Path(target_gold)
    if not target_gold_path.is_file():
        raise FileNotFoundError(f"Gold standard benchmark not found at: {target_gold}")

    # 2. Extract run representation
    predicted_target = _load_run_evaluation_target(run_id, reader)

    # 3. Evaluate via sovereign episteme-eval aligners & evaluators
    normalized_strategy = (strategy or "").strip().lower()
    is_structuralist = (
        normalized_strategy in ("", "structuralist", "theorynet")
        or target_gold_path.suffix.lower() == ".jsonld"
    )
    slices: list[EvaluationSliceResult] = []
    alignment: GraphAlignment | None = None
    summary_md = ""
    pred_net_for_retrieval: TheoryNet | None = None

    if is_structuralist and target_gold_path.suffix.lower() == ".jsonld":
        gold_bundle = load_structuralist_benchmark(
            target_gold_path,
            regime="oracle_span",
        )
        gold_view = gold_bundle.to_theory_net_view()
        pred_net = _coerce_theory_net(predicted_target)
        pred_net_for_retrieval = pred_net
        pred_view = SnapshotTheoryNetView(
            theory_net=pred_net,
            schema=gold_bundle.schema_config,
        )
        aligner = OptimalStructuralistAligner(
            schema=gold_bundle.schema_config,
            sim_threshold=sim_threshold,
        )
        alignment = await aligner.align(
            pred_view, gold_view, run_id=run_id, dataset_id=str(target_gold_path)
        )

        sub_eval = StructuralistSubsumptionEvaluator(
            schema=gold_bundle.schema_config,
            aligner=aligner,
            min_component_completeness=min_mcc,
            min_pfs=min_pfs,
        )
        poset_eval = SpecializationPosetEvaluator(
            schema=gold_bundle.schema_config,
            aligner=aligner,
        )
        sub_slice = await sub_eval.evaluate(pred_view, gold_view, alignment=alignment)
        poset_slice = await poset_eval.evaluate(
            pred_view, gold_view, alignment=alignment
        )
        slices.extend([sub_slice, poset_slice])
        summary_md = _build_structuralist_summary_markdown(sub_slice, poset_slice)
    else:
        gold_bundle = _load_benchmark_bundle(
            target_gold_path,
            dataset_type=normalized_strategy or None,
        )
        pred_entities, pred_triples = _extract_kg_from_target(predicted_target)
        pred_kg = SnapshotKnowledgeGraphView(
            entities=pred_entities,
            local_triples=[t for t in pred_triples if t.scope != "global"],
            global_triples=[t for t in pred_triples if t.scope == "global"],
        )
        gold_kg = gold_bundle.to_knowledge_graph_view()
        eval_schema = gold_bundle.schema_config
        kg_aligner = OptimalBipartiteTripleAligner(schema=eval_schema)
        alignment = await kg_aligner.align(
            pred_kg, gold_kg, run_id=run_id, dataset_id=str(target_gold_path)
        )
        exact_eval = StrictExactTripleEvaluator(schema=eval_schema)
        tok_eval = TokenOverlapTripleScorer(schema=eval_schema)
        ger_eval = GraphEditRateScorer(schema=eval_schema, aligner=kg_aligner)
        slices.extend(
            [
                await exact_eval.evaluate(pred_kg, gold_kg, alignment=alignment),
                await tok_eval.evaluate(pred_kg, gold_kg, alignment=alignment),
                await ger_eval.evaluate(pred_kg, gold_kg, alignment=alignment),
            ]
        )
        summary_md = f"## Knowledge Graph Evaluation (`{run_id}`)"

    retrieval_detail, ret_slice = await evaluate_retrieval(
        target_queries, pred_net_for_retrieval, alignment
    )
    comparative_deltas, baseline_summary_md = await evaluate_baseline(
        baseline,
        run_id,
        slices,
        ret_slice,
        gold_bundle,
        predicted_target,
        target_queries,
    )

    # Preserve retrieval as a canonical slice as well as in the Studio summary.
    if ret_slice is not None:
        slices.append(ret_slice)

    full_md = summary_md + baseline_summary_md
    detail = _map_slices_to_detail(
        evaluation_id=f"eval_{run_id}",
        run_id=run_id,
        dataset_ref=str(target_gold_path),
        dataset_type="structuralist" if is_structuralist else "gold",
        slices=slices,
        summary_markdown=full_md,
        retrieval_detail=retrieval_detail,
        comparative_deltas=comparative_deltas,
        alignment=alignment,
    )

    # 7. Persist if requested
    if persist:
        _persist_evaluation_report(reports_dir, detail, full_md)

    return detail
