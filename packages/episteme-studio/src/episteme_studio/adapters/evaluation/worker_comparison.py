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
    EvaluationReportDetail,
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


def _report_metrics(report: EvaluationReportDetail | None) -> dict[str, MetricValue]:
    """Read canonical metric contracts or interpret a summary-only report."""
    if report is None:
        return {}
    if report.contract_report is not None:
        metrics: dict[str, MetricValue] = {}
        for result in report.contract_report.slices:
            for metric in result.metrics:
                metrics.setdefault(metric.name, metric)
        return metrics
    return {
        name: MetricValue(
            name=name,
            domain=_infer_metric_domain(name, report),
            value=value,
            higher_is_better=name.lower() not in _LOWER_IS_BETTER_METRICS,
        )
        for name, value in report.key_metrics.items()
    }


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

    from episteme_eval.orchestration.comparison import (
        ComparisonCommensurabilityError,
        EvaluationComparator,
    )

    rep_a = reports.get_report(run_id_a)
    rep_b = reports.get_report(run_id_b)

    metrics_a = _report_metrics(rep_a)
    metrics_b = _report_metrics(rep_b)

    comparator = EvaluationComparator()
    deltas: list[ComparativeMetricDelta] = []
    commensurability_errors: list[str] = []
    for metric_name in sorted(metrics_a.keys() & metrics_b.keys()):
        try:
            cmp_res = comparator.compare_metrics(
                metrics_a[metric_name], metrics_b[metric_name]
            )
        except ComparisonCommensurabilityError as exc:
            commensurability_errors.append(str(exc))
            continue

        if cmp_res.winner == "candidate":
            winner = run_id_b
            favorable: bool | None = True
        elif cmp_res.winner == "baseline":
            winner = run_id_a
            favorable = False
        elif cmp_res.winner == "tie":
            winner = "Tie"
            favorable = None
        else:
            winner = cmp_res.winner
            favorable = None

        deltas.append(
            ComparativeMetricDelta(
                metric_name=metric_name,
                value_baseline=cmp_res.baseline_value,
                value_pipeline=cmp_res.candidate_value,
                delta=round(cmp_res.delta, 6),
                favorable=favorable,
                winner=winner,
                domain=cmp_res.domain,
                ci=cmp_res.ci,
                p_value=cmp_res.p_value,
                adjusted_p_value=cmp_res.adjusted_p_value,
                effect_size=cmp_res.effect_size,
                commensurable_domain=cmp_res.commensurable_domain,
                low_power=cmp_res.low_power,
            )
        )

    if not deltas and commensurability_errors:
        raise ComparisonCommensurabilityError("; ".join(commensurability_errors))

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
