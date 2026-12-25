"""Multi-benchmark publication report aggregator emitting JSON and Markdown (ISSUE-181).

Aggregates persisted evaluation artifacts across Phase 1 (KG), Phase 2
(Argument Graph, End-to-End + Oracle-ADU), and Phase 3 (Theory-Net / STNB):

- :class:`~episteme_eval.orchestration.benchmark_runner.PerDocumentBenchmarkReport`
- :class:`~episteme_contracts.ablation.OracleVsCompoundedResult`
- :class:`~episteme_eval.orchestration.transfer.CrossSchemaTransferReport`
- :class:`~episteme_eval.orchestration.benchmark_runner.PromptArchitectureAblationReport`
- Isolated :class:`SupervisedReferenceRow` upper-bound citations

Enforces academic guardrails:
- Every row prominently displays ``benchmark_id``, ``system_id``,
  ``prompt_regime``, ``episteme_prompt_fp``, and ``baseline_prompt_fp``.
- Pairs exact metrics (``T-F1``, ``G-BS`` / ``GM-GBS``, ``micro-F1``) with
  calibrated ``Soft F1``, ``SER``, ``OR``, ``directionality_inversion_rate``,
  ``empty_prediction_rate``, and ``schema_parse_failure_rate``.
- Integrates :class:`~episteme_eval.statistics.pareto.ParetoEfficiencyEvaluator`
  cost/latency/frontier rankings, 95% document-cluster bootstrap CIs (with
  ``low_power`` flags when ``N < 20``), and Yeh (2000) randomization +
  Holm-Bonferroni-adjusted p-values.
- Isolates ``regime="supervised_upper_bound"`` references strictly in a
  separate table and rejects any conflation inside same-regime tables.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from episteme_contracts.ablation import AblationArtifact, OracleVsCompoundedResult
from episteme_contracts.evaluation import EvaluationDomain, MetricValue, PromptRegime
from episteme_contracts.fingerprint import stable_fingerprint
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.orchestration.benchmark_runner import (
    PerDocumentBenchmarkReport,
    PerDocumentSystemSummary,
    PromptArchitectureAblationReport,
    _ensure_stats_models_rebuilt,
)
from episteme_eval.orchestration.protocol import enforce_low_power_case_study_guardrail
from episteme_eval.orchestration.transfer import CrossSchemaTransferReport

if TYPE_CHECKING:
    from episteme_eval.statistics.pareto import (
        ParetoEfficiencyEvaluator,
        ParetoFrontierReport,
    )

ReportArtifact = (
    PerDocumentBenchmarkReport
    | OracleVsCompoundedResult
    | CrossSchemaTransferReport
    | PromptArchitectureAblationReport
)


class AggregatedMetricCell(BaseModel):
    """Scalar metric with optional 95% document-cluster bootstrap CI metadata."""

    model_config = ConfigDict(frozen=True)

    value: float
    ci_lower: float | None = None
    ci_upper: float | None = None
    low_power: bool = False
    sample_size: int = 0


class AggregatedSystemRow(BaseModel):
    """Single provenance-tagged system row in an aggregated publication report."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    dataset_id: str
    phase: str = "unspecified"
    execution_regime: str = "end_to_end"
    system_id: str
    label: str
    kind: str
    is_baseline: bool = False
    comparator_regime: Literal["same_regime", "supervised_upper_bound"] = "same_regime"
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    primary_metric_name: str | None = None
    primary_metric: AggregatedMetricCell | None = None
    t_f1: AggregatedMetricCell | None = None
    g_f1: AggregatedMetricCell | None = None
    g_bs: AggregatedMetricCell | None = None
    gm_gbs: AggregatedMetricCell | None = None
    micro_f1: AggregatedMetricCell | None = None
    soft_f1: AggregatedMetricCell | None = None
    ser: AggregatedMetricCell | None = None
    omission_rate: AggregatedMetricCell | None = None
    directionality_inversion_rate: AggregatedMetricCell | None = None
    metrics: dict[str, AggregatedMetricCell] = Field(default_factory=dict)
    empty_prediction_rate: float = 0.0
    schema_parse_failure_rate: float = 0.0
    estimated_total_cost_usd: float = 0.0
    estimated_billed_cost_usd: float = 0.0
    wall_clock_seconds: float = 0.0
    is_pareto_optimal: bool | None = None
    pareto_front_rank: int | None = None
    pareto_hypervolume_2d: float | None = None
    document_count: int = 0
    low_power: bool = False
    low_power_note: str | None = None
    vs_baseline_system_id: str | None = None
    primary_delta: float | None = None
    primary_p_value: float | None = None
    primary_adjusted_p_value: float | None = None
    primary_winner: str | None = None


class AggregatedComparisonRow(BaseModel):
    """Paired statistical comparison row (Yeh 2000 + Holm-Bonferroni)."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    dataset_id: str
    execution_regime: str = "end_to_end"
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    baseline_system_id: str
    candidate_system_id: str
    metric_name: str
    domain: EvaluationDomain
    baseline_value: float
    candidate_value: float
    delta: float
    ci_lower: float | None = None
    ci_upper: float | None = None
    p_value: float | None = None
    adjusted_p_value: float | None = None
    effect_size: float | None = None
    low_power: bool = False
    winner: str = "inconclusive (n.s.)"


class AggregatedOracleVsCompoundedRow(BaseModel):
    """Dual-regime Argument Mining propagation-loss row (Oracle-ADU vs. End-to-End)."""

    model_config = ConfigDict(frozen=True)

    study_id: str
    dataset_id: str
    stage_key: str
    oracle_run_id: str
    compounded_run_id: str
    prompt_regime: str = "unspecified"
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    metric_name: str
    oracle_score: float | None = None
    compounded_score: float | None = None
    propagation_loss: float
    oracle_cost_usd: float | None = None
    compounded_cost_usd: float | None = None
    oracle_latency_s: float | None = None
    compounded_latency_s: float | None = None


class AggregatedTransferRow(BaseModel):
    """Zero-tuning cross-schema / OOD transfer retention row."""

    model_config = ConfigDict(frozen=True)

    source_dataset_id: str
    target_dataset_id: str
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    prompts_frozen_verified: bool
    thresholds_frozen_verified: bool
    primary_metric_name: str
    source_primary_score: float
    target_primary_score: float
    transfer_retention_ratio: float | None = None
    retention_guard_reason: str | None = None
    empty_prediction_rate_delta: float = 0.0
    schema_parse_failure_rate_delta: float = 0.0


class AggregatedPromptAblationRow(BaseModel):
    """Single cell of a 2x2 ``System × PromptRegime`` lift-decomposition summary."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    dataset_id: str
    cell_id: str
    system_family: str
    system_id: str
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    primary_metric_name: str | None = None
    primary_metric_value: float | None = None
    empty_prediction_rate: float = 0.0
    schema_parse_failure_rate: float = 0.0
    estimated_total_cost_usd: float = 0.0
    wall_clock_seconds: float = 0.0
    prompt_lift_tier1: float | None = None
    prompt_lift_episteme: float | None = None
    architecture_lift_zero_tuning: float | None = None
    architecture_lift_dev_adapted: float | None = None
    interaction_effect: float | None = None
    total_lift: float | None = None


class SupervisedReferenceRow(BaseModel):
    """External supervised upper-bound reference isolated from same-regime winners."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    dataset_id: str
    system_id: str
    label: str
    regime: Literal["supervised_upper_bound"] = "supervised_upper_bound"
    citation: str
    granularity: str | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    notes: str | None = None


def _fmt_fp(fp: str | None, width: int | None) -> str:
    """Format a SHA-256 fingerprint cell for Markdown tables."""
    if not fp:
        return "N/A"
    if width is not None and width > 0:
        return f"`{fp[:width]}`"
    return f"`{fp}`"


def _fmt_cell(cell: AggregatedMetricCell | None, *, include_ci: bool = False) -> str:
    """Format an optional metric cell (with optional 95% CI and low-power marker)."""
    if cell is None:
        return "N/A"
    base = f"{cell.value:.4f}"
    if include_ci and cell.ci_lower is not None and cell.ci_upper is not None:
        lp = " (LP)" if cell.low_power else ""
        return f"{base} [{cell.ci_lower:.4f}, {cell.ci_upper:.4f}]{lp}"
    return base


def _fmt_float(value: float | None, digits: int = 4) -> str:
    """Format an optional floating-point value or ``'N/A'``."""
    if value is None:
        return "N/A"
    return f"{value:.{digits}f}"


def _fmt_p(value: float | None) -> str:
    """Format a p-value concisely preserving small significance magnitudes."""
    if value is None:
        return "N/A"
    if value < 1e-4:
        return f"{value:.2e}"
    return f"{value:.4f}"


def render_aggregated_benchmark_markdown(
    report: AggregatedBenchmarkReport,
    *,
    fingerprint_width: int | None = 12,
) -> str:
    """Render an :class:`AggregatedBenchmarkReport` as publication-ready Markdown.

    Parameters
    ----------
    report : AggregatedBenchmarkReport
        Aggregated multi-benchmark JSON report.
    fingerprint_width : int or None, default 12
        Prefix width for SHA-256 prompt fingerprints; ``None`` or ``<= 0``
        prints full 64-character digests.

    Returns
    -------
    str
        GitHub-Flavored Markdown report containing same-regime metrics,
        paired statistical comparisons, dual-regime AM propagation loss,
        cross-schema transfer, 2x2 prompt ablations, and isolated supervised
        upper-bound references.
    """
    eff_width = (
        fingerprint_width if (fingerprint_width and fingerprint_width > 0) else None
    )
    lines: list[str] = [
        "# Episteme Multi-Benchmark Evaluation Report (ISSUE-181)",
        "",
        f"- **Report Fingerprint:** `{report.report_fingerprint}`",
        f"- **Low-Power Threshold:** `N < {report.low_power_threshold}` clusters",
        f"- **Same-Regime System Rows:** {len(report.system_rows)}",
        f"- **Paired Statistical Comparisons:** {len(report.comparisons)}",
        f"- **Supervised Upper-Bound References (isolated):** {len(report.supervised_references)}",
    ]
    if report.guardrail_notes:
        lines.extend(["", "## Academic Guardrails & Notices", ""])
        for note in report.guardrail_notes:
            lines.append(f"- {note}")

    if report.system_rows:
        lines.extend(
            [
                "",
                "## Same-Regime Benchmark Results",
                "",
                (
                    "Every row explicitly records `benchmark_id`, `system_id`, "
                    "`prompt_regime`, `episteme_prompt_fp`, and `baseline_prompt_fp`. "
                    "`(LP)` denotes `low_power=True` (`N < 20`)."
                ),
                "",
            ]
        )
        headers = [
            "benchmark_id",
            "system_id",
            "exec_regime",
            "prompt_regime",
            "episteme_prompt_fp",
            "baseline_prompt_fp",
            "T-F1",
            "G-BS",
            "GM-GBS",
            "micro-F1 (95% CI)",
            "Soft F1 (95% CI)",
            "SER",
            "OR",
            "dir_inv",
            "empty_rate",
            "parse_fail",
            "cost_usd",
            "latency_s",
            "pareto",
            "N",
            "low_power",
            "p (Yeh)",
            "p_adj (Holm)",
            "winner",
        ]
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
        for row in report.system_rows:
            if row.is_pareto_optimal is True:
                pareto_cell = f"★ (r{row.pareto_front_rank or 1})"
            elif row.pareto_front_rank is not None:
                pareto_cell = f"r{row.pareto_front_rank}"
            else:
                pareto_cell = "N/A"
            cells = [
                row.benchmark_id,
                row.system_id,
                row.execution_regime,
                row.prompt_regime,
                _fmt_fp(row.episteme_prompt_fp, eff_width),
                _fmt_fp(row.baseline_prompt_fp, eff_width),
                _fmt_cell(row.t_f1),
                _fmt_cell(row.g_bs),
                _fmt_cell(row.gm_gbs),
                _fmt_cell(row.micro_f1, include_ci=True),
                _fmt_cell(row.soft_f1, include_ci=True),
                _fmt_cell(row.ser),
                _fmt_cell(row.omission_rate),
                _fmt_cell(row.directionality_inversion_rate),
                f"{row.empty_prediction_rate:.4f}",
                f"{row.schema_parse_failure_rate:.4f}",
                f"{row.estimated_total_cost_usd:.6f}",
                f"{row.wall_clock_seconds:.4f}",
                pareto_cell,
                str(row.document_count),
                "true" if row.low_power else "false",
                _fmt_p(row.primary_p_value),
                _fmt_p(row.primary_adjusted_p_value),
                row.primary_winner or ("baseline" if row.is_baseline else "N/A"),
            ]
            lines.append("| " + " | ".join(cells) + " |")

    if report.comparisons:
        lines.extend(
            [
                "",
                "## Paired Statistical Comparisons (Yeh 2000 + Holm-Bonferroni)",
                "",
            ]
        )
        cmp_headers = [
            "benchmark_id",
            "exec_regime",
            "prompt_regime",
            "episteme_prompt_fp",
            "baseline_prompt_fp",
            "baseline",
            "candidate",
            "metric",
            "delta (95% CI)",
            "p (Yeh)",
            "p_adj (Holm)",
            "low_power",
            "winner",
        ]
        lines.append("| " + " | ".join(cmp_headers) + " |")
        lines.append("| " + " | ".join("---" for _ in cmp_headers) + " |")
        for cmp in report.comparisons:
            if cmp.ci_lower is not None and cmp.ci_upper is not None:
                delta_str = (
                    f"{cmp.delta:+.4f} [{cmp.ci_lower:+.4f}, {cmp.ci_upper:+.4f}]"
                )
            else:
                delta_str = f"{cmp.delta:+.4f}"
            lines.append(
                "| "
                + " | ".join(
                    [
                        cmp.benchmark_id,
                        cmp.execution_regime,
                        cmp.prompt_regime,
                        _fmt_fp(cmp.episteme_prompt_fp, eff_width),
                        _fmt_fp(cmp.baseline_prompt_fp, eff_width),
                        cmp.baseline_system_id,
                        cmp.candidate_system_id,
                        cmp.metric_name,
                        delta_str,
                        _fmt_p(cmp.p_value),
                        _fmt_p(cmp.adjusted_p_value),
                        "true" if cmp.low_power else "false",
                        cmp.winner,
                    ]
                )
                + " |"
            )

    if report.oracle_vs_compounded_rows:
        lines.extend(
            [
                "",
                "## Argument Mining Dual-Regime Propagation Loss (Oracle-ADU vs. End-to-End)",
                "",
            ]
        )
        ovc_headers = [
            "study_id",
            "dataset_id",
            "stage_key",
            "prompt_regime",
            "episteme_prompt_fp",
            "baseline_prompt_fp",
            "metric",
            "oracle_score",
            "compounded_score",
            "propagation_loss",
            "oracle_cost_usd",
            "compounded_cost_usd",
        ]
        lines.append("| " + " | ".join(ovc_headers) + " |")
        lines.append("| " + " | ".join("---" for _ in ovc_headers) + " |")
        for ovc in report.oracle_vs_compounded_rows:
            lines.append(
                "| "
                + " | ".join(
                    [
                        ovc.study_id,
                        ovc.dataset_id,
                        ovc.stage_key,
                        ovc.prompt_regime,
                        _fmt_fp(ovc.episteme_prompt_fp, eff_width),
                        _fmt_fp(ovc.baseline_prompt_fp, eff_width),
                        ovc.metric_name,
                        _fmt_float(ovc.oracle_score),
                        _fmt_float(ovc.compounded_score),
                        f"{ovc.propagation_loss:+.4f}",
                        _fmt_float(ovc.oracle_cost_usd, 6),
                        _fmt_float(ovc.compounded_cost_usd, 6),
                    ]
                )
                + " |"
            )

    if report.transfer_rows:
        lines.extend(
            [
                "",
                "## Zero-Tuning Cross-Schema Transfer Retention",
                "",
            ]
        )
        tr_headers = [
            "source_dataset",
            "target_dataset",
            "prompt_regime",
            "episteme_prompt_fp",
            "baseline_prompt_fp",
            "prompts_frozen",
            "thresholds_frozen",
            "metric",
            "source_score",
            "target_score",
            "retention_ratio",
            "empty_delta",
            "parse_fail_delta",
        ]
        lines.append("| " + " | ".join(tr_headers) + " |")
        lines.append("| " + " | ".join("---" for _ in tr_headers) + " |")
        for tr in report.transfer_rows:
            lines.append(
                "| "
                + " | ".join(
                    [
                        tr.source_dataset_id,
                        tr.target_dataset_id,
                        tr.prompt_regime,
                        _fmt_fp(tr.episteme_prompt_fp, eff_width),
                        _fmt_fp(tr.baseline_prompt_fp, eff_width),
                        "true" if tr.prompts_frozen_verified else "false",
                        "true" if tr.thresholds_frozen_verified else "false",
                        tr.primary_metric_name,
                        f"{tr.source_primary_score:.4f}",
                        f"{tr.target_primary_score:.4f}",
                        _fmt_float(tr.transfer_retention_ratio),
                        f"{tr.empty_prediction_rate_delta:+.4f}",
                        f"{tr.schema_parse_failure_rate_delta:+.4f}",
                    ]
                )
                + " |"
            )

    if report.prompt_ablation_rows:
        lines.extend(
            [
                "",
                "## 2x2 Prompt-vs-Architecture Ablation Summary",
                "",
            ]
        )
        ab_headers = [
            "benchmark_id",
            "cell_id",
            "system_id",
            "prompt_regime",
            "episteme_prompt_fp",
            "baseline_prompt_fp",
            "primary_metric",
            "score",
            "prompt_lift_t1",
            "prompt_lift_ep",
            "arch_lift_zt",
            "arch_lift_da",
            "interaction",
            "total_lift",
        ]
        lines.append("| " + " | ".join(ab_headers) + " |")
        lines.append("| " + " | ".join("---" for _ in ab_headers) + " |")
        for ab in report.prompt_ablation_rows:
            lines.append(
                "| "
                + " | ".join(
                    [
                        ab.benchmark_id,
                        ab.cell_id,
                        ab.system_id,
                        ab.prompt_regime,
                        _fmt_fp(ab.episteme_prompt_fp, eff_width),
                        _fmt_fp(ab.baseline_prompt_fp, eff_width),
                        ab.primary_metric_name or "primary_score",
                        _fmt_float(ab.primary_metric_value),
                        _fmt_float(ab.prompt_lift_tier1),
                        _fmt_float(ab.prompt_lift_episteme),
                        _fmt_float(ab.architecture_lift_zero_tuning),
                        _fmt_float(ab.architecture_lift_dev_adapted),
                        _fmt_float(ab.interaction_effect),
                        _fmt_float(ab.total_lift),
                    ]
                )
                + " |"
            )

    if report.supervised_references:
        lines.extend(
            [
                "",
                "## Supervised Upper-Bound References (Non-Comparable Regime)",
                "",
                (
                    "> **Guardrail:** The systems below are fine-tuned supervised "
                    'references tagged `regime="supervised_upper_bound"`. They are '
                    "reported strictly for upper-bound context and are excluded from "
                    "all same-regime statistical winner tables."
                ),
                "",
            ]
        )
        sup_headers = [
            "benchmark_id",
            "system_id",
            "label",
            "regime",
            "granularity",
            "citation",
            "metrics",
        ]
        lines.append("| " + " | ".join(sup_headers) + " |")
        lines.append("| " + " | ".join("---" for _ in sup_headers) + " |")
        for sup in report.supervised_references:
            metrics_str = ", ".join(
                f"{k}={v:.4f}" for k, v in sorted(sup.metrics.items())
            )
            lines.append(
                "| "
                + " | ".join(
                    [
                        sup.benchmark_id,
                        sup.system_id,
                        sup.label,
                        sup.regime,
                        sup.granularity or "N/A",
                        sup.citation,
                        metrics_str or "N/A",
                    ]
                )
                + " |"
            )

    return "\n".join(lines) + "\n"


class AggregatedBenchmarkReport(BaseModel):
    """Serializable multi-benchmark publication report (JSON + Markdown)."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    report_fingerprint: str
    low_power_threshold: int = 20
    system_rows: tuple[AggregatedSystemRow, ...] = ()
    comparisons: tuple[AggregatedComparisonRow, ...] = ()
    oracle_vs_compounded_rows: tuple[AggregatedOracleVsCompoundedRow, ...] = ()
    transfer_rows: tuple[AggregatedTransferRow, ...] = ()
    prompt_ablation_rows: tuple[AggregatedPromptAblationRow, ...] = ()
    supervised_references: tuple[SupervisedReferenceRow, ...] = ()
    guardrail_notes: tuple[str, ...] = ()

    def to_markdown(self, *, fingerprint_width: int | None = 12) -> str:
        """Render this aggregated report as publication-ready Markdown."""
        return render_aggregated_benchmark_markdown(
            self, fingerprint_width=fingerprint_width
        )


def _metric_to_cell(metric: MetricValue | None) -> AggregatedMetricCell | None:
    """Convert an optional :class:`MetricValue` to :class:`AggregatedMetricCell`."""
    if metric is None:
        return None
    return AggregatedMetricCell(
        value=round(float(metric.value), 6),
        ci_lower=round(float(metric.ci.lower), 6) if metric.ci is not None else None,
        ci_upper=round(float(metric.ci.upper), 6) if metric.ci is not None else None,
        low_power=bool(
            metric.low_power or (metric.ci.low_power if metric.ci else False)
        ),
        sample_size=int(metric.sample_size),
    )


def _pick_metric_cell(
    summary: PerDocumentSystemSummary,
    candidates: Sequence[str],
) -> AggregatedMetricCell | None:
    """Return the first matching aggregated metric cell from ``candidates``."""
    for name in candidates:
        found = summary.metric_by_name(name)
        if found is not None:
            return _metric_to_cell(found)
    return None


def _ensure_pareto_frontier(
    report: PerDocumentBenchmarkReport,
    evaluator: ParetoEfficiencyEvaluator,
) -> ParetoFrontierReport | None:
    """Return existing ``report.pareto_frontier`` or compute one over its primary metric."""
    from episteme_eval.statistics.pareto import ParetoRunPoint

    if report.pareto_frontier is not None:
        return report.pareto_frontier
    summaries = list(report.systems.values())
    if not summaries:
        return None
    common: set[tuple[EvaluationDomain, str]] | None = None
    for s in summaries:
        keys = {(m.domain, m.name) for m in s.aggregated_metrics}
        common = keys if common is None else (common & keys)
    if not common:
        return None
    target_key: tuple[EvaluationDomain, str] | None = None
    for preferred in ("edge_micro_f1", "t_f1", "node_micro_f1", "g_f1"):
        matches = sorted(
            (k for k in common if k[1] == preferred), key=lambda k: k[0].value
        )
        if matches:
            target_key = matches[0]
            break
    if target_key is None:
        target_key = min(common, key=lambda k: (k[0].value, k[1]))
    dom, name = target_key
    points: list[ParetoRunPoint] = []
    for s in summaries:
        mv = s.metric_by_name(name, domain=dom)
        if mv is None:
            continue
        points.append(
            ParetoRunPoint(
                run_id=s.system_id,
                label=s.label,
                primary_metric_name=mv.name,
                primary_score=float(mv.value),
                higher_is_better=mv.higher_is_better,
                estimated_cost_usd=s.cost_profile.estimated_total_cost_usd,
                wall_clock_seconds=s.cost_profile.wall_clock_seconds,
                peak_memory_mb=s.cost_profile.peak_memory_mb,
            )
        )
    if not points:
        return None
    return evaluator.evaluate_points(points, domain=dom)


def _infer_phase_label(report: PerDocumentBenchmarkReport) -> str:
    """Infer execution phase label from dataset/benchmark identifiers."""
    ds = report.dataset_id.lower()
    if ds in {"redocred", "text2kgbench", "kelm_sub", "scierc"}:
        return "phase1_kg"
    if ds in {"arg_microtexts", "abstrct", "scifact"}:
        return "phase2_argument_graph"
    if ds in {"qasper", "musique", "stnb"} or "stnb" in report.benchmark_id.lower():
        return "phase3_theorynet"
    return "unspecified"


def _infer_exec_regime(report: PerDocumentBenchmarkReport) -> str:
    """Infer execution regime label (``end_to_end`` vs. ``oracle_adu``)."""
    bid = report.benchmark_id.lower()
    if "oracle" in bid:
        return "oracle_adu"
    return "end_to_end"


class BenchmarkReportAggregator:
    """Aggregates multi-benchmark evaluation artifacts into JSON and Markdown.

    Parameters
    ----------
    low_power_threshold : int, default 20
        Minimum document cluster count required before declaring statistical
        winners rather than ``"inconclusive (low_power)"``.
    """

    def __init__(self, *, low_power_threshold: int = 20) -> None:
        """Initialize the multi-benchmark report aggregator."""
        from episteme_eval.statistics.pareto import ParetoEfficiencyEvaluator

        self.low_power_threshold = int(low_power_threshold)
        self.pareto_evaluator = ParetoEfficiencyEvaluator()

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable aggregator fingerprint."""
        return {
            "class": type(self).__name__,
            "low_power_threshold": self.low_power_threshold,
            "pareto_evaluator": self.pareto_evaluator.fingerprint(),
        }

    def aggregate(
        self,
        *,
        per_document_reports: Sequence[PerDocumentBenchmarkReport] = (),
        oracle_vs_compounded_results: Sequence[OracleVsCompoundedResult] = (),
        transfer_reports: Sequence[CrossSchemaTransferReport] = (),
        prompt_ablation_reports: Sequence[PromptArchitectureAblationReport] = (),
        supervised_references: Sequence[SupervisedReferenceRow] = (),
        execution_regimes_by_benchmark: Mapping[str, str] | None = None,
        phases_by_benchmark: Mapping[str, str] | None = None,
    ) -> AggregatedBenchmarkReport:
        """Aggregate heterogeneous benchmark reports with academic guardrails.

        Parameters
        ----------
        per_document_reports : Sequence of PerDocumentBenchmarkReport, optional
            Completed per-document benchmark runs.
        oracle_vs_compounded_results : Sequence of OracleVsCompoundedResult, optional
            Paired Oracle-ADU vs. End-to-End argument mining propagation reports.
        transfer_reports : Sequence of CrossSchemaTransferReport, optional
            Frozen-prompt cross-schema / OOD transfer retention reports.
        prompt_ablation_reports : Sequence of PromptArchitectureAblationReport, optional
            2x2 ``{Tier-1, Episteme} × {zero_tuning, dev_adapted}`` reports.
        supervised_references : Sequence of SupervisedReferenceRow, optional
            External supervised span-tagger references isolated strictly in a
            separate non-comparable table.
        execution_regimes_by_benchmark : Mapping of str to str or None, optional
            Optional explicit ``benchmark_id -> execution_regime`` overrides.
        phases_by_benchmark : Mapping of str to str or None, optional
            Optional explicit ``benchmark_id -> phase`` overrides.

        Returns
        -------
        AggregatedBenchmarkReport
            Immutable aggregated report ready for JSON and Markdown output.

        Raises
        ------
        ValueError
            If a supervised upper-bound reference is conflated into any
            same-regime ``PerDocumentBenchmarkReport``.
        """
        _ensure_stats_models_rebuilt()
        from episteme_eval.statistics.bootstrap import holm_bonferroni

        sup_ids_by_bench: dict[str, set[str]] = {}
        for sup in supervised_references:
            sup_ids_by_bench.setdefault(sup.benchmark_id, set()).add(sup.system_id)

        guardrail_notes: list[str] = []
        if supervised_references:
            guardrail_notes.append(
                f"Isolated {len(supervised_references)} supervised upper-bound "
                "reference(s) outside same-regime statistical winner tables."
            )

        system_rows: list[AggregatedSystemRow] = []
        comparison_rows: list[AggregatedComparisonRow] = []

        for report in per_document_reports:
            exec_regime = (
                execution_regimes_by_benchmark.get(report.benchmark_id)
                if execution_regimes_by_benchmark is not None
                else None
            ) or _infer_exec_regime(report)
            phase_label = (
                phases_by_benchmark.get(report.benchmark_id)
                if phases_by_benchmark is not None
                else None
            ) or _infer_phase_label(report)

            sup_conflict_ids = sup_ids_by_bench.get(report.benchmark_id, set())
            for sys_id, summary in report.systems.items():
                if sys_id in sup_conflict_ids:
                    raise ValueError(
                        f"Supervised-vs-same-regime conflation detected: system "
                        f"{sys_id!r} in benchmark {report.benchmark_id!r} is tagged "
                        "as a supervised_upper_bound reference and cannot appear in "
                        "same-regime PerDocumentBenchmarkReport results."
                    )
                if summary.kind == "supervised_reference":  # type: ignore[comparison-overlap]
                    raise ValueError(
                        f"Supervised reference {sys_id!r} cannot enter same-regime "
                        f"benchmark report {report.benchmark_id!r}."
                    )

            is_lp, lp_note = enforce_low_power_case_study_guardrail(
                report.document_count,
                threshold=self.low_power_threshold,
            )
            if is_lp and lp_note:
                guardrail_notes.append(f"[{report.benchmark_id}] {lp_note}")

            pareto_rep = _ensure_pareto_frontier(report, self.pareto_evaluator)
            pareto_by_sys = (
                {e.point.run_id: e for e in pareto_rep.entries}
                if pareto_rep is not None
                else {}
            )
            primary_name = pareto_rep.primary_metric_name if pareto_rep else None
            hv_2d = pareto_rep.hypervolume_2d if pareto_rep else None

            # Collect comparison rows and fill Holm-Bonferroni adjusted p-values if absent
            primary_cmp_by_cand: dict[str, AggregatedComparisonRow] = {}
            for cmp in report.comparisons:
                raw_deltas = list(cmp.deltas)
                raw_p_indices = [
                    idx
                    for idx, d in enumerate(raw_deltas)
                    if d.p_value is not None and d.adjusted_p_value is None
                ]
                computed_adj: dict[int, float] = {}
                if raw_p_indices:
                    adj_vals = holm_bonferroni(
                        [float(raw_deltas[i].p_value or 1.0) for i in raw_p_indices]
                    )
                    for idx, adj_p in zip(raw_p_indices, adj_vals, strict=True):
                        computed_adj[idx] = adj_p

                for idx, delta in enumerate(raw_deltas):
                    adj_p = (
                        delta.adjusted_p_value
                        if delta.adjusted_p_value is not None
                        else computed_adj.get(idx)
                    )
                    delta_lp = bool(delta.low_power or is_lp)
                    winner = "inconclusive (low_power)" if delta_lp else delta.winner
                    crow = AggregatedComparisonRow(
                        benchmark_id=report.benchmark_id,
                        dataset_id=report.dataset_id,
                        execution_regime=exec_regime,
                        prompt_regime=report.prompt_regime,
                        episteme_prompt_fp=report.episteme_prompt_fp,
                        baseline_prompt_fp=report.baseline_prompt_fp,
                        baseline_system_id=cmp.baseline_run_id,
                        candidate_system_id=cmp.candidate_run_id,
                        metric_name=delta.metric_name,
                        domain=delta.domain,
                        baseline_value=round(float(delta.baseline_value), 6),
                        candidate_value=round(float(delta.candidate_value), 6),
                        delta=round(float(delta.delta), 6),
                        ci_lower=(
                            round(float(delta.ci.lower), 6)
                            if delta.ci is not None
                            else None
                        ),
                        ci_upper=(
                            round(float(delta.ci.upper), 6)
                            if delta.ci is not None
                            else None
                        ),
                        p_value=(
                            round(float(delta.p_value), 8)
                            if delta.p_value is not None
                            else None
                        ),
                        adjusted_p_value=(
                            round(float(adj_p), 8) if adj_p is not None else None
                        ),
                        effect_size=(
                            round(float(delta.effect_size), 6)
                            if delta.effect_size is not None
                            else None
                        ),
                        low_power=delta_lp,
                        winner=winner,
                    )
                    comparison_rows.append(crow)
                    if (
                        primary_name is not None
                        and delta.metric_name == primary_name
                        and cmp.candidate_run_id not in primary_cmp_by_cand
                    ):
                        primary_cmp_by_cand[cmp.candidate_run_id] = crow

            for sys_id, summary in report.systems.items():
                metric_map: dict[str, AggregatedMetricCell] = {}
                for mv in summary.aggregated_metrics:
                    cell = _metric_to_cell(mv)
                    if cell is None:
                        continue
                    metric_map.setdefault(mv.name, cell)
                    metric_map[f"{mv.domain.value}.{mv.name}"] = cell

                p_entry = pareto_by_sys.get(sys_id)
                primary_cell = (
                    _pick_metric_cell(summary, [primary_name]) if primary_name else None
                )
                primary_cmp = primary_cmp_by_cand.get(sys_id)
                system_rows.append(
                    AggregatedSystemRow(
                        benchmark_id=report.benchmark_id,
                        dataset_id=report.dataset_id,
                        phase=phase_label,
                        execution_regime=exec_regime,
                        system_id=summary.system_id,
                        label=summary.label,
                        kind=summary.kind,
                        is_baseline=summary.is_baseline,
                        comparator_regime="same_regime",
                        prompt_regime=summary.provenance.prompt_regime
                        or report.prompt_regime,
                        episteme_prompt_fp=(
                            summary.provenance.episteme_prompt_fp
                            or report.episteme_prompt_fp
                        ),
                        baseline_prompt_fp=(
                            summary.provenance.baseline_prompt_fp
                            or report.baseline_prompt_fp
                        ),
                        primary_metric_name=primary_name,
                        primary_metric=primary_cell,
                        t_f1=_pick_metric_cell(summary, ("t_f1",)),
                        g_f1=_pick_metric_cell(summary, ("g_f1",)),
                        g_bs=_pick_metric_cell(summary, ("g_bs",)),
                        gm_gbs=_pick_metric_cell(summary, ("gm_gbs",)),
                        micro_f1=_pick_metric_cell(
                            summary, ("edge_micro_f1", "node_micro_f1")
                        ),
                        soft_f1=_pick_metric_cell(
                            summary, ("soft_f1", "adu_soft_f1", "continuous_soft_f1")
                        ),
                        ser=_pick_metric_cell(
                            summary, ("spurious_error_rate", "edge_ser")
                        ),
                        omission_rate=_pick_metric_cell(
                            summary, ("omission_rate", "edge_omission_rate")
                        ),
                        directionality_inversion_rate=_pick_metric_cell(
                            summary, ("directionality_inversion_rate",)
                        ),
                        metrics=metric_map,
                        empty_prediction_rate=round(
                            float(summary.empty_prediction_rate), 6
                        ),
                        schema_parse_failure_rate=round(
                            float(summary.schema_parse_failure_rate), 6
                        ),
                        estimated_total_cost_usd=round(
                            float(summary.cost_profile.estimated_total_cost_usd), 8
                        ),
                        estimated_billed_cost_usd=round(
                            float(summary.cost_profile.estimated_billed_cost_usd), 8
                        ),
                        wall_clock_seconds=round(
                            float(summary.cost_profile.wall_clock_seconds), 6
                        ),
                        is_pareto_optimal=(
                            p_entry.is_pareto_optimal if p_entry is not None else None
                        ),
                        pareto_front_rank=(
                            p_entry.front_rank if p_entry is not None else None
                        ),
                        pareto_hypervolume_2d=hv_2d,
                        document_count=report.document_count,
                        low_power=is_lp,
                        low_power_note=lp_note if is_lp else None,
                        vs_baseline_system_id=(
                            primary_cmp.baseline_system_id if primary_cmp else None
                        ),
                        primary_delta=primary_cmp.delta if primary_cmp else None,
                        primary_p_value=primary_cmp.p_value if primary_cmp else None,
                        primary_adjusted_p_value=(
                            primary_cmp.adjusted_p_value if primary_cmp else None
                        ),
                        primary_winner=(
                            primary_cmp.winner
                            if primary_cmp
                            else ("inconclusive (low_power)" if is_lp else None)
                        ),
                    )
                )

        ovc_rows: list[AggregatedOracleVsCompoundedRow] = []
        for ovc in oracle_vs_compounded_results:
            o_prov = ovc.oracle_report.provenance
            c_prov = ovc.compounded_report.provenance
            delta_by_key = {
                f"{d.domain.value}.{d.metric_name}": d for d in ovc.comparison.deltas
            }
            for metric_key, loss in sorted(ovc.propagation_loss_by_metric.items()):
                delta = delta_by_key.get(metric_key)
                ovc_rows.append(
                    AggregatedOracleVsCompoundedRow(
                        study_id=ovc.study_id,
                        dataset_id=ovc.dataset_id,
                        stage_key=ovc.stage_key,
                        oracle_run_id=ovc.oracle_run_id,
                        compounded_run_id=ovc.compounded_run_id,
                        prompt_regime=o_prov.prompt_regime
                        or c_prov.prompt_regime
                        or "unspecified",
                        episteme_prompt_fp=o_prov.episteme_prompt_fp
                        or c_prov.episteme_prompt_fp,
                        baseline_prompt_fp=o_prov.baseline_prompt_fp
                        or c_prov.baseline_prompt_fp,
                        metric_name=metric_key,
                        oracle_score=(
                            round(float(delta.baseline_value), 6)
                            if delta is not None
                            else None
                        ),
                        compounded_score=(
                            round(float(delta.candidate_value), 6)
                            if delta is not None
                            else None
                        ),
                        propagation_loss=round(float(loss), 6),
                        oracle_cost_usd=round(
                            float(
                                ovc.oracle_report.cost_profile.estimated_total_cost_usd
                            ),
                            8,
                        ),
                        compounded_cost_usd=round(
                            float(
                                ovc.compounded_report.cost_profile.estimated_total_cost_usd
                            ),
                            8,
                        ),
                        oracle_latency_s=round(
                            float(ovc.oracle_report.cost_profile.wall_clock_seconds), 6
                        ),
                        compounded_latency_s=round(
                            float(
                                ovc.compounded_report.cost_profile.wall_clock_seconds
                            ),
                            6,
                        ),
                    )
                )

        transfer_rows = [
            AggregatedTransferRow(
                source_dataset_id=tr.source_dataset_id,
                target_dataset_id=tr.target_dataset_id,
                prompt_regime=tr.prompt_regime,
                episteme_prompt_fp=tr.episteme_prompt_fp,
                baseline_prompt_fp=tr.target_report.provenance.baseline_prompt_fp
                or tr.source_report.provenance.baseline_prompt_fp,
                prompts_frozen_verified=tr.prompts_frozen_verified,
                thresholds_frozen_verified=tr.thresholds_frozen_verified,
                primary_metric_name=tr.primary_metric_name,
                source_primary_score=round(float(tr.source_primary_score), 6),
                target_primary_score=round(float(tr.target_primary_score), 6),
                transfer_retention_ratio=(
                    round(float(tr.transfer_retention_ratio), 6)
                    if tr.transfer_retention_ratio is not None
                    else None
                ),
                retention_guard_reason=tr.retention_guard_reason,
                empty_prediction_rate_delta=round(
                    float(tr.empty_prediction_rate_delta), 6
                ),
                schema_parse_failure_rate_delta=round(
                    float(tr.schema_parse_failure_rate_delta), 6
                ),
            )
            for tr in transfer_reports
        ]

        ablation_rows: list[AggregatedPromptAblationRow] = []
        for ab_rep in prompt_ablation_reports:
            pl = ab_rep.primary_lift
            for row in ab_rep.rows:
                ablation_rows.append(
                    AggregatedPromptAblationRow(
                        benchmark_id=ab_rep.benchmark_id,
                        dataset_id=ab_rep.dataset_id,
                        cell_id=row.cell_id,
                        system_family=row.system_family,
                        system_id=row.system_id,
                        prompt_regime=row.prompt_regime,
                        episteme_prompt_fp=row.episteme_prompt_fp,
                        baseline_prompt_fp=row.baseline_prompt_fp,
                        primary_metric_name=row.primary_metric_name
                        or ab_rep.primary_metric_name,
                        primary_metric_value=row.primary_metric_value,
                        empty_prediction_rate=row.empty_prediction_rate,
                        schema_parse_failure_rate=row.schema_parse_failure_rate,
                        estimated_total_cost_usd=row.estimated_total_cost_usd,
                        wall_clock_seconds=row.wall_clock_seconds,
                        prompt_lift_tier1=pl.prompt_lift_tier1 if pl else None,
                        prompt_lift_episteme=pl.prompt_lift_episteme if pl else None,
                        architecture_lift_zero_tuning=(
                            pl.architecture_lift_zero_tuning if pl else None
                        ),
                        architecture_lift_dev_adapted=(
                            pl.architecture_lift_dev_adapted if pl else None
                        ),
                        interaction_effect=pl.interaction_effect if pl else None,
                        total_lift=pl.total_lift if pl else None,
                    )
                )

        fp_payload = {
            "aggregator": self.fingerprint(),
            "system_rows": [r.model_dump(mode="json") for r in system_rows],
            "comparisons": [c.model_dump(mode="json") for c in comparison_rows],
            "oracle_vs_compounded_rows": [r.model_dump(mode="json") for r in ovc_rows],
            "transfer_rows": [r.model_dump(mode="json") for r in transfer_rows],
            "prompt_ablation_rows": [r.model_dump(mode="json") for r in ablation_rows],
            "supervised_references": [
                s.model_dump(mode="json") for s in supervised_references
            ],
            "guardrail_notes": guardrail_notes,
        }
        return AggregatedBenchmarkReport(
            schema_version=1,
            report_fingerprint=stable_fingerprint(fp_payload),
            low_power_threshold=self.low_power_threshold,
            system_rows=tuple(system_rows),
            comparisons=tuple(comparison_rows),
            oracle_vs_compounded_rows=tuple(ovc_rows),
            transfer_rows=tuple(transfer_rows),
            prompt_ablation_rows=tuple(ablation_rows),
            supervised_references=tuple(supervised_references),
            guardrail_notes=tuple(guardrail_notes),
        )


def load_report_artifact(path: str | Path) -> ReportArtifact:
    """Load and type-discriminate a persisted benchmark report JSON artifact.

    Supports :class:`PerDocumentBenchmarkReport`,
    :class:`OracleVsCompoundedResult` (bare or wrapped inside
    :class:`AblationArtifact`), :class:`CrossSchemaTransferReport`, and
    :class:`PromptArchitectureAblationReport`.

    Parameters
    ----------
    path : str or Path
        Filesystem path to the JSON report artifact.

    Returns
    -------
    ReportArtifact
        Validated immutable report model.

    Raises
    ------
    FileNotFoundError
        If ``path`` does not exist.
    ValueError
        If the JSON payload does not match any supported report schema.
    """
    _ensure_stats_models_rebuilt()
    report_path = Path(path)
    if not report_path.is_file():
        raise FileNotFoundError(f"Report artifact not found: {report_path}")
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"Expected JSON object in report artifact {report_path}.")

    if "schema_version" in payload and "result" in payload:
        artifact = AblationArtifact.model_validate(payload)
        if isinstance(artifact.result, OracleVsCompoundedResult):
            return artifact.result
        raise ValueError(
            f"Unsupported AblationArtifact result kind {artifact.result.kind!r} "
            f"in {report_path}; expected 'oracle_vs_compounded'."
        )
    if payload.get("kind") == "oracle_vs_compounded" or (
        "propagation_loss_by_metric" in payload and "oracle_report" in payload
    ):
        return OracleVsCompoundedResult.model_validate(payload)
    if "source_dataset_id" in payload and "target_dataset_id" in payload:
        return CrossSchemaTransferReport.model_validate(payload)
    if "zero_tuning_report" in payload and "dev_adapted_report" in payload:
        return PromptArchitectureAblationReport.model_validate(payload)
    if "systems" in payload and "dataset_fingerprint" in payload:
        return PerDocumentBenchmarkReport.model_validate(payload)

    raise ValueError(
        f"Unrecognized report artifact schema in {report_path}. "
        f"Top-level keys: {sorted(payload.keys())}"
    )


__all__ = [
    "AggregatedBenchmarkReport",
    "AggregatedComparisonRow",
    "AggregatedMetricCell",
    "AggregatedOracleVsCompoundedRow",
    "AggregatedPromptAblationRow",
    "AggregatedSystemRow",
    "AggregatedTransferRow",
    "BenchmarkReportAggregator",
    "ReportArtifact",
    "SupervisedReferenceRow",
    "load_report_artifact",
    "render_aggregated_benchmark_markdown",
]
