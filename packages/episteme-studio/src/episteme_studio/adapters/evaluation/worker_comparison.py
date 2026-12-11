"""Compare evaluated metrics through the Suite 15 comparator."""

from __future__ import annotations

from collections.abc import Sequence

from episteme_contracts.evaluation import (
    MetricValue,
)

from episteme_studio.adapters.evaluation.report_projection import (
    _infer_metric_domain,
)
from episteme_studio.domain.evaluation import (
    ComparativeEvaluationResponse,
    ComparativeMetricDelta,
)
from episteme_studio.ports.evaluation import (
    EvaluationReadPort,
)

_LOWER_IS_BETTER_METRICS: frozenset[str] = frozenset(
    {
        "aor",
        "ece",
        "mce",
        "ace",
        "brier_score",
        "ser",
        "omission_rate",
        "hallucination_rate",
        "polarity_conflict_rate",
        "rdf",
        "latency_s",
        "token_cost",
        "empty_prediction_rate",
        "schema_parse_failure_rate",
        "directionality_inversion_rate",
    }
)


def _format_comparison_markdown(
    deltas: Sequence[ComparativeMetricDelta],
    *,
    title: str,
    name_a: str,
    name_b: str,
) -> str:
    """Render a GFM Markdown summary table for pairwise metric comparisons."""
    lines = [
        f"### {title}",
        "",
        f"| Metric | {name_a} | {name_b} | Delta | Winner |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for d in deltas:
        lines.append(
            f"| `{d.metric_name}` | {d.value_baseline:.4f} | "
            f"{d.value_pipeline:.4f} | {d.delta:+.4f} | `{d.winner}` |"
        )
    return "\n".join(lines)


def compare_runs(
    reports: EvaluationReadPort,
    run_id_a: str,
    run_id_b: str,
    axis: str = "method",
) -> ComparativeEvaluationResponse:
    """Compare two runs by looking up their evaluated reports.

    Parameters
    ----------
    run_id_a : str
        First run identifier.
    run_id_b : str
        Second run identifier.
    axis : str, default 'method'
        Comparison axis.

    Returns
    -------
    ComparativeEvaluationResponse
        Pairwise deltas and formatted summary table.
    """

    from episteme_eval.orchestration.comparison import EvaluationComparator

    rep_a = reports.get_report(run_id_a)
    rep_b = reports.get_report(run_id_b)

    metrics_a = rep_a.key_metrics if rep_a else {}
    metrics_b = rep_b.key_metrics if rep_b else {}

    comparator = EvaluationComparator()
    deltas: list[ComparativeMetricDelta] = []
    for metric_name in sorted(metrics_a.keys() & metrics_b.keys()):
        domain_a = _infer_metric_domain(metric_name, rep_a)
        domain_b = _infer_metric_domain(metric_name, rep_b)
        if domain_a != domain_b:
            continue
        higher = metric_name.lower() not in _LOWER_IS_BETTER_METRICS
        mv_a = MetricValue(
            name=metric_name,
            domain=domain_a,
            value=float(metrics_a[metric_name]),
            higher_is_better=higher,
        )
        mv_b = MetricValue(
            name=metric_name,
            domain=domain_b,
            value=float(metrics_b[metric_name]),
            higher_is_better=higher,
        )
        cmp_res = comparator.compare_metrics(mv_a, mv_b)
        winner = (
            run_id_b
            if cmp_res.winner == "candidate"
            else (run_id_a if cmp_res.winner == "baseline" else "Tie")
        )
        deltas.append(
            ComparativeMetricDelta(
                metric_name=metric_name,
                value_baseline=cmp_res.baseline_value,
                value_pipeline=cmp_res.candidate_value,
                delta=round(cmp_res.delta, 6),
                favorable=(cmp_res.winner == "candidate")
                if cmp_res.winner != "tie"
                else None,
                winner=winner,
            )
        )

    summary_md = _format_comparison_markdown(
        deltas,
        title=f"Comparative Run Analysis ({run_id_a} vs {run_id_b})",
        name_a=run_id_a,
        name_b=run_id_b,
    )

    return ComparativeEvaluationResponse(
        comparison_id=f"comp_{run_id_a}_vs_{run_id_b}",
        run_id_a=run_id_a,
        run_id_b=run_id_b,
        axis=axis,
        dataset_ref=rep_a.dataset_ref
        if rep_a
        else (rep_b.dataset_ref if rep_b else None),
        deltas=deltas,
        summary_markdown=summary_md,
    )
