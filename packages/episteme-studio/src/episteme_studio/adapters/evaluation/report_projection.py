"""Translate persisted evaluation JSON and Markdown to Studio views."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationReport,
)

from episteme_studio.domain.evaluation import (
    ComparativeMetricDelta,
    EvaluationLevelResult,
    EvaluationMetricValue,
    EvaluationOutcome,
    EvaluationReportDetail,
    EvaluationReportSummary,
    ModelDecompositionEntry,
    PolarityConcordanceDetail,
    PosetEvaluationDetail,
    RetrievalEvaluationDetail,
)

logger = logging.getLogger(__name__)


_METRIC_DOMAIN_HINTS: dict[str, EvaluationDomain] = {
    "component_completeness": EvaluationDomain.THEORY_NET,
    "mcc": EvaluationDomain.THEORY_NET,
    "aor": EvaluationDomain.THEORY_NET,
    "pfs": EvaluationDomain.THEORY_NET,
    "edge_fidelity": EvaluationDomain.THEORY_NET,
    "poset_f1": EvaluationDomain.THEORY_NET,
    "is_dag": EvaluationDomain.THEORY_NET,
    "t_f1": EvaluationDomain.KNOWLEDGE_GRAPH,
    "g_f1": EvaluationDomain.KNOWLEDGE_GRAPH,
    "continuous_token_overlap_f1": EvaluationDomain.KNOWLEDGE_GRAPH,
    "token_overlap_f1_50": EvaluationDomain.KNOWLEDGE_GRAPH,
    "ser": EvaluationDomain.KNOWLEDGE_GRAPH,
    "spurious_error_rate": EvaluationDomain.KNOWLEDGE_GRAPH,
    "omission_rate": EvaluationDomain.KNOWLEDGE_GRAPH,
    "empty_prediction_rate": EvaluationDomain.KNOWLEDGE_GRAPH,
    "directionality_inversion_rate": EvaluationDomain.KNOWLEDGE_GRAPH,
    "polarity_accuracy": EvaluationDomain.KNOWLEDGE_GRAPH,
    "polarity_conflict_rate": EvaluationDomain.KNOWLEDGE_GRAPH,
    "mrr": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "ndcg": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "ndcg_at_10": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "hit_rate_at_1": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "hit_rate_at_3": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "hit_rate_at_10": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "hits_at_1": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "hits_at_3": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "hits_at_10": EvaluationDomain.EXTRINSIC_RETRIEVAL,
    "ag_iou": EvaluationDomain.SPAN_GROUNDING,
    "ece": EvaluationDomain.VERIFICATION_CASCADE,
    "mce": EvaluationDomain.VERIFICATION_CASCADE,
    "brier_score": EvaluationDomain.VERIFICATION_CASCADE,
}


def _infer_metric_domain(
    metric_name: str,
    report: EvaluationReportDetail | None = None,
) -> EvaluationDomain:
    """Resolve the canonical ``EvaluationDomain`` for a metric name.

    Parameters
    ----------
    metric_name : str
        Metric identifier.
    report : EvaluationReportDetail or None, optional
        Optional report whose ``results_by_level`` provides stage context.

    Returns
    -------
    EvaluationDomain
        Canonical epistemic evaluation domain for commensurability checks.
    """
    normalized = metric_name.strip().lower()
    if normalized in _METRIC_DOMAIN_HINTS:
        return _METRIC_DOMAIN_HINTS[normalized]
    if report is not None:
        for level, level_results in report.results_by_level.items():
            for res in level_results:
                if any(m.name.lower() == normalized for m in res.metrics):
                    lvl = level.strip().lower()
                    if lvl in ("knowledge_graph", "l2", "kg"):
                        return EvaluationDomain.KNOWLEDGE_GRAPH
                    if lvl in ("extrinsic_retrieval", "retrieval"):
                        return EvaluationDomain.EXTRINSIC_RETRIEVAL
                    if lvl in ("argument_hypergraph", "argumentation"):
                        return EvaluationDomain.ARGUMENT_HYPERGRAPH
                    if lvl in ("span_grounding", "grounding"):
                        return EvaluationDomain.SPAN_GROUNDING
                    if lvl in ("verification_cascade", "calibration"):
                        return EvaluationDomain.VERIFICATION_CASCADE
    return EvaluationDomain.THEORY_NET


def map_json_to_summary(data: dict[str, Any], path: Path) -> EvaluationReportSummary:
    """Map raw JSON report file to lightweight EvaluationReportSummary."""
    if "provenance" in data and "dataset_id" in data:
        report = EvaluationReport.model_validate(data)
        return EvaluationReportSummary(
            evaluation_id=report.evaluation_id,
            run_ids=[report.provenance.run_id],
            dataset_ref=report.dataset_id,
            outcome=EvaluationOutcome(report.outcome),
            created_at=report.created_at,
            key_metrics={
                metric.name: metric.value
                for result in report.slices
                for metric in result.metrics
            },
            has_markdown=path.with_suffix(".md").is_file() or bool(report.summary),
        )
    evaluation_id = data.get("evaluation_id", path.stem.replace("report_", ""))
    run_ids = data.get("run_ids", [])
    dataset_ref = data.get("dataset_ref")
    dataset_type = str(data.get("dataset_type", "gold"))

    key_metrics: dict[str, float] = {}
    if "key_metrics" in data and isinstance(data["key_metrics"], dict):
        for mk, mv in data["key_metrics"].items():
            try:
                key_metrics[str(mk)] = float(mv)
            except (ValueError, TypeError):
                continue

    all_outcomes: list[str] = []

    res_by_lvl = data.get("results_by_level", {})
    for res_list in res_by_lvl.values():
        if isinstance(res_list, list):
            for r in res_list:
                if isinstance(r, dict):
                    all_outcomes.append(str(r.get("outcome", "inconclusive")).lower())
                    for m in r.get("metrics", []):
                        if isinstance(m, dict) and "name" in m and "value" in m:
                            key_metrics[m["name"]] = float(m["value"])

    overall = EvaluationOutcome.INCONCLUSIVE
    if all_outcomes:
        overall = (
            EvaluationOutcome.PASS
            if all(o in ("pass", "warning") for o in all_outcomes)
            else EvaluationOutcome.FAIL
        )
    elif "outcome" in data:
        try:
            overall = EvaluationOutcome(str(data["outcome"]).lower())
        except Exception:  # noqa: BLE001 baseline
            overall = EvaluationOutcome.INCONCLUSIVE

    created_str = data.get("created_at")
    try:
        created_at = (
            datetime.fromisoformat(created_str)
            if created_str
            else datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        )
    except Exception:  # noqa: BLE001 baseline
        created_at = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)

    has_baseline = "baseline" in res_by_lvl or bool(data.get("pairwise_comparisons"))
    return EvaluationReportSummary(
        evaluation_id=evaluation_id,
        run_ids=run_ids,
        dataset_ref=dataset_ref,
        dataset_type=dataset_type,
        outcome=overall,
        created_at=created_at,
        key_metrics=key_metrics,
        has_markdown=path.with_suffix(".md").is_file() or bool(data.get("summary")),
        has_baseline=has_baseline,
    )


def map_json_to_detail(
    data: dict[str, Any], path: Path, md_content: str = ""
) -> EvaluationReportDetail:
    """Map raw JSON report file to comprehensive EvaluationReportDetail."""
    full_md = md_content or data.get("summary_markdown") or data.get("summary", "")
    if data.get("contract_report") is not None:
        return EvaluationReportDetail.model_validate(
            {**data, "summary_markdown": full_md}
        )

    summary_model = map_json_to_summary(data, path)
    if "provenance" in data and "dataset_id" in data:
        report = EvaluationReport.model_validate(data)
        results: dict[str, list[EvaluationLevelResult]] = {}
        for result in report.slices:
            results.setdefault(result.domain.value, []).append(
                EvaluationLevelResult(
                    run_id=report.provenance.run_id,
                    level=result.domain.value,
                    dataset_ref=report.dataset_id,
                    outcome=EvaluationOutcome(report.outcome),
                    metrics=[
                        EvaluationMetricValue.model_validate(metric.model_dump())
                        for metric in result.metrics
                    ],
                    notes=result.notes,
                    evaluated_at=report.created_at,
                )
            )
        return EvaluationReportDetail(
            **summary_model.model_dump(),
            contract_report=report,
            results_by_level=results,
            summary_markdown=full_md,
        )

    results_by_lvl: dict[str, list[EvaluationLevelResult]] = {}
    for lvl, r_list in data.get("results_by_level", {}).items():
        lvl_results: list[EvaluationLevelResult] = []
        if isinstance(r_list, list):
            for r in r_list:
                if isinstance(r, dict):
                    m_vals = [
                        EvaluationMetricValue(
                            name=m.get("name", "unknown"),
                            value=float(m.get("value", 0.0)),
                            unit=m.get("unit", ""),
                            threshold=m.get("threshold"),
                            passes_threshold=m.get("passes_threshold"),
                        )
                        for m in r.get("metrics", [])
                        if isinstance(m, dict)
                    ]
                    lvl_results.append(
                        EvaluationLevelResult(
                            run_id=r.get(
                                "run_id",
                                summary_model.run_ids[0]
                                if summary_model.run_ids
                                else "unknown",
                            ),
                            level=str(r.get("evaluation_level", lvl)),
                            phase_name=r.get("phase_name"),
                            dataset_ref=r.get("dataset_ref"),
                            outcome=EvaluationOutcome(
                                r.get("outcome", "inconclusive").lower()
                            ),
                            metrics=m_vals,
                            notes=r.get("notes", {}),
                            evaluated_at=summary_model.created_at,
                        )
                    )
        results_by_lvl[str(lvl)] = lvl_results

    model_decomp: list[ModelDecompositionEntry] = []
    for d in data.get("model_decomposition", []):
        if isinstance(d, dict):
            model_decomp.append(ModelDecompositionEntry(**d))
        elif isinstance(d, ModelDecompositionEntry):
            model_decomp.append(d)
    if not model_decomp:
        model_decomp = parse_model_decomposition_table(full_md)

    poset = parse_poset_detail(full_md, summary_model.key_metrics)
    retrieval = parse_retrieval_detail(full_md, summary_model.key_metrics)
    polarity = parse_polarity_detail(summary_model.key_metrics)

    comparative_deltas: list[ComparativeMetricDelta] = []
    for c in data.get("pairwise_comparisons", []):
        if isinstance(c, dict):
            comparative_deltas.append(
                ComparativeMetricDelta(
                    metric_name=c.get("metric_name", "unknown"),
                    value_baseline=float(
                        c.get(
                            "value_baseline",
                            c.get("baseline_value", c.get("value_a", 0.0)),
                        )
                    ),
                    value_pipeline=float(
                        c.get(
                            "value_pipeline",
                            c.get("candidate_value", c.get("value_b", 0.0)),
                        )
                    ),
                    delta=float(c.get("delta", 0.0)),
                    favorable=c.get("favorable"),
                    winner=c.get("winner", "Tie"),
                    domain=c.get("domain"),
                    ci=c.get("ci"),
                    p_value=c.get("p_value"),
                    adjusted_p_value=c.get("adjusted_p_value"),
                    effect_size=c.get("effect_size"),
                    commensurable_domain=c.get("commensurable_domain"),
                    low_power=c.get("low_power"),
                )
            )

    omitted_components = data.get("omitted_components", [])
    violations = data.get("violations", [])

    return EvaluationReportDetail(
        **summary_model.model_dump(),
        contract_report=data.get("contract_report"),
        results_by_level=results_by_lvl,
        model_decomposition=model_decomp,
        poset_detail=poset,
        polarity_detail=polarity,
        retrieval_detail=retrieval,
        comparative_deltas=comparative_deltas,
        summary_markdown=full_md,
        omitted_components=omitted_components,
        violations=violations,
    )


def parse_model_decomposition_table(markdown: str) -> list[ModelDecompositionEntry]:
    """Extract Model Class Decomposition Breakdown table from report markdown."""
    entries: list[ModelDecompositionEntry] = []
    if not markdown:
        return entries

    lines = markdown.splitlines()
    in_table = False
    for line in lines:
        if "Model Class Decomposition Breakdown" in line:
            in_table = True
            continue
        if in_table:
            if line.startswith("#"):
                break
            if line.startswith("| `") and "|" in line:
                parts = [p.strip() for p in line.strip("|").split("|")]
                if len(parts) >= 6:
                    try:
                        c_name = parts[0].strip("`")
                        symbol = parts[1].strip("$")
                        ref_c = int(parts[2])
                        pred_c = int(parts[3])
                        match_c = int(parts[4])
                        comp_str = parts[5].replace("%", "").strip()
                        comp = float(comp_str) / 100.0 if comp_str else 0.0

                        entries.append(
                            ModelDecompositionEntry(
                                class_name=c_name,
                                symbol=symbol,
                                reference_count=ref_c,
                                predicted_count=pred_c,
                                matched_count=match_c,
                                completeness=comp,
                            )
                        )
                    except (ValueError, IndexError):
                        pass
    return entries


def parse_poset_detail(
    markdown: str, metrics: dict[str, float]
) -> PosetEvaluationDetail | None:
    """Extract poset hierarchy metrics from report markdown and metrics map."""
    if (
        "poset_f1" not in metrics
        and "is_dag" not in metrics
        and "Specialization Poset" not in markdown
    ):
        return None

    is_dag = bool(metrics.get("is_dag", 1.0 > 0))  # noqa: PLR0133 baseline
    root_conf = bool(metrics.get("root_conformity", 0.0 > 0))  # noqa: PLR0133 baseline
    tr_f1 = metrics.get("poset_f1", 0.0)
    reach_f1 = metrics.get("poset_reachability_f1", 0.0)

    # Regex search for root element
    m_root = re.search(r"Root:\s*`([^`]+)`", markdown)
    root_elem = m_root.group(1) if m_root else None

    # Regex search for edge counts
    m_edges = re.search(r"Predicted\s*=\s*(\d+),\s*Reference\s*=\s*(\d+)", markdown)
    pred_edges = int(m_edges.group(1)) if m_edges else 0
    ref_edges = int(m_edges.group(2)) if m_edges else 0

    return PosetEvaluationDetail(
        is_dag=is_dag,
        root_element=root_elem,
        root_conformity=root_conf,
        transitive_reduction_f1=tr_f1,
        reachability_f1=reach_f1,
        predicted_edge_count=pred_edges,
        reference_edge_count=ref_edges,
    )


def parse_polarity_detail(
    metrics: dict[str, float],
) -> PolarityConcordanceDetail | None:
    """Extract polarity accuracy and conflict rate from metrics map."""
    if "polarity_accuracy" not in metrics and "polarity_conflict_rate" not in metrics:
        return None

    return PolarityConcordanceDetail(
        polarity_accuracy=metrics.get("polarity_accuracy", 1.0),
        polarity_conflict_rate=metrics.get("polarity_conflict_rate", 0.0),
    )


def parse_retrieval_detail(
    markdown: str, metrics: dict[str, float]
) -> RetrievalEvaluationDetail | None:
    """Extract Information Retrieval ranking metrics."""
    if "mrr" not in metrics and "Hits@1" not in markdown and "MRR" not in markdown:
        return None

    mrr = metrics.get("mrr", 0.0)
    h1 = metrics.get("hits@1", 0.0)
    h3 = metrics.get("hits@3", 0.0)
    h10 = metrics.get("hits@10", 0.0)
    ndcg = metrics.get("ndcg", 0.0)

    # Fallback to regex on markdown
    if mrr == 0.0:
        m_mrr = re.search(r"- \*\*MRR:\*\*\s*([\d\.]+)", markdown)
        if m_mrr:
            mrr = float(m_mrr.group(1))
    if h1 == 0.0:
        m_h1 = re.search(r"- \*\*Hits@1:\*\*\s*([\d\.]+)", markdown)
        if m_h1:
            h1 = float(m_h1.group(1))

    return RetrievalEvaluationDetail(
        mrr=mrr,
        hits_at_1=h1,
        hits_at_3=h3,
        hits_at_10=h10,
        ndcg=ndcg,
    )
