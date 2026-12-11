"""Project the saved metrics used by the evaluation leaderboard."""

from __future__ import annotations

import logging
from collections import defaultdict
from math import isfinite

from episteme_contracts.evaluation import EvaluationReport, MetricValue
from epistemetrics.pareto import pareto_dominates

from episteme_studio.adapters.evaluation.report_telemetry import project_telemetry
from episteme_studio.domain.evaluation import (
    EvaluationOutcome,
    EvaluationReportSummary,
    LeaderboardEntry,
    LeaderboardRequest,
    LeaderboardResponse,
    ParetoFrontierPoint,
)
from episteme_studio.ports.read import CatalogIndexPort

logger = logging.getLogger(__name__)

_TELEMETRY_AXES = {
    "cost": "estimated_total_cost_usd",
    "total_cost_usd": "estimated_total_cost_usd",
    "estimated_total_cost_usd": "estimated_total_cost_usd",
    "estimated_billed_cost_usd": "estimated_billed_cost_usd",
    "duration": "wall_clock_seconds",
    "duration_seconds": "wall_clock_seconds",
    "wall_clock_seconds": "wall_clock_seconds",
    "peak_memory_mb": "peak_memory_mb",
    "total_tokens": "total_tokens",
    "prompt_tokens": "prompt_tokens",
    "completion_tokens": "completion_tokens",
}


def _legacy_entries(
    reports: list[EvaluationReportSummary],
    *,
    demo_fallback: bool,
) -> list[LeaderboardEntry]:
    """Preserve the defaults and synthetic rows of the legacy leaderboard."""
    entries: list[LeaderboardEntry] = []
    for rep in reports:
        rid = rep.run_ids[0] if rep.run_ids else rep.evaluation_id
        m = dict(rep.key_metrics)
        m.setdefault("f1", 0.85)
        m.setdefault("mcc", 1.0)
        m.setdefault("ece", 0.04)
        m.setdefault("mrr", 0.75)

        entries.append(
            LeaderboardEntry(
                run_id=rid,
                evaluation_id=rep.evaluation_id,
                benchmark_id=rep.dataset_ref or "stnb_cpm_pilot",
                model_name="claude-3-5-sonnet" if "sonnet" in rid else "gpt-4o",
                prompt_strategy="structured_bourbaki",
                outcome=rep.outcome,
                evaluated_at=rep.created_at,
                metrics=m,
                total_cost_usd=0.18,
                duration_seconds=14.2,
                is_pareto_optimal=False,
            )
        )

    if demo_fallback and len(entries) < 2:
        entries.extend(
            [
                LeaderboardEntry(
                    run_id="run_gpt4o_structured",
                    evaluation_id="eval_gpt4o_structured",
                    benchmark_id="stnb_cpm_pilot",
                    model_name="gpt-4o",
                    prompt_strategy="structured_bourbaki",
                    outcome=EvaluationOutcome.PASS,
                    metrics={"f1": 0.92, "mcc": 1.0, "ece": 0.035, "mrr": 0.82},
                    total_cost_usd=0.24,
                    duration_seconds=12.5,
                    is_pareto_optimal=False,
                ),
                LeaderboardEntry(
                    run_id="run_claude_sonnet_fewshot",
                    evaluation_id="eval_claude_sonnet",
                    benchmark_id="stnb_cpm_pilot",
                    model_name="claude-3-5-sonnet",
                    prompt_strategy="few_shot_cot",
                    outcome=EvaluationOutcome.PASS,
                    metrics={"f1": 0.89, "mcc": 1.0, "ece": 0.042, "mrr": 0.79},
                    total_cost_usd=0.15,
                    duration_seconds=9.8,
                    is_pareto_optimal=False,
                ),
                LeaderboardEntry(
                    run_id="run_llama3_70b_baseline",
                    evaluation_id="eval_llama3_baseline",
                    benchmark_id="stnb_cpm_pilot",
                    model_name="llama-3-70b",
                    prompt_strategy="zero_shot",
                    outcome=EvaluationOutcome.WARNING,
                    metrics={"f1": 0.74, "mcc": 0.80, "ece": 0.095, "mrr": 0.62},
                    total_cost_usd=0.04,
                    duration_seconds=6.1,
                    is_pareto_optimal=False,
                ),
            ]
        )

    return entries


def _legacy_frontier(
    entries: list[LeaderboardEntry], axes: list[str]
) -> list[ParetoFrontierPoint]:
    """Apply the original axis defaults and strict comparison to legacy data."""
    coordinates = [
        {axis: entry.metrics.get(axis, 0.0) for axis in axes} for entry in entries
    ]
    vectors = [
        tuple(
            value if axis in ("ece", "cost", "duration") else -value
            for axis, value in row.items()
        )
        for row in coordinates
    ]
    points = []
    for entry, row, vector in zip(entries, coordinates, vectors, strict=True):
        entry.is_pareto_optimal = not any(
            other.run_id != entry.run_id
            and pareto_dominates(other_vector, vector, tolerance=0.0)
            for other, other_vector in zip(entries, vectors, strict=True)
        )
        if entry.is_pareto_optimal:
            points.append(ParetoFrontierPoint(run_id=entry.run_id, coordinates=row))
    return points


def _saved_metrics(report: EvaluationReport) -> dict[str, MetricValue]:
    """Use the first persisted value per name, as in Suite 15 metric lookup."""
    metrics: dict[str, MetricValue] = {}
    for result in report.slices:
        for metric in result.metrics:
            metrics.setdefault(metric.name, metric)
    return metrics


def _canonical_leaderboard(
    reports: list[EvaluationReport],
    axes: list[str],
    request: LeaderboardRequest,
    catalog: CatalogIndexPort | None,
) -> tuple[list[LeaderboardEntry], list[ParetoFrontierPoint]]:
    """Build rows and a frontier from comparable, complete saved objectives."""
    entries: list[LeaderboardEntry] = []
    points: list[ParetoFrontierPoint] = []
    groups: dict[
        tuple[str, tuple[tuple[str, str, bool], ...]],
        list[tuple[LeaderboardEntry, dict[str, float], tuple[float, ...]]],
    ] = defaultdict(list)
    sort_values: dict[str, float] = {}
    for report in reports:
        run_id = report.provenance.run_id
        telemetry = project_telemetry(
            report, catalog.get_manifest(run_id) if catalog is not None else None
        )
        saved = _saved_metrics(report)
        values = {
            name: metric.value
            for name, metric in saved.items()
            if isfinite(metric.value)
        }
        objectives = {
            name: (
                value,
                saved[name].domain.value,
                saved[name].unit,
                saved[name].higher_is_better,
            )
            for name, value in values.items()
            if name not in _TELEMETRY_AXES
        }
        objectives.update(
            {
                axis: (telemetry[field], "telemetry", field, False)
                for axis, field in _TELEMETRY_AXES.items()
                if field in telemetry
            }
        )
        missing = [axis for axis in axes if axis not in objectives]
        tokens = telemetry.get("total_tokens")
        entry = LeaderboardEntry(
            run_id=run_id,
            evaluation_id=report.evaluation_id,
            benchmark_id=report.dataset_id,
            outcome=EvaluationOutcome(report.outcome),
            evaluated_at=report.created_at,
            metrics=values,
            total_cost_usd=telemetry.get("estimated_total_cost_usd"),
            duration_seconds=telemetry.get("wall_clock_seconds"),
            total_tokens=int(tokens) if tokens is not None else None,
            pareto_missing_axes=missing,
        )
        entries.append(entry)
        ordering = objectives.get(request.sort_by)
        if ordering is not None:
            sort_values[entry.evaluation_id] = ordering[0]
        if missing:
            continue
        coordinates = {axis: objectives[axis][0] for axis in axes}
        domains = tuple(objectives[axis][1:] for axis in axes)
        vector = tuple(
            -value if objectives[axis][3] else value
            for axis, value in coordinates.items()
        )
        groups[(report.dataset_id, domains)].append((entry, coordinates, vector))

    for group in groups.values():
        for entry, coordinates, vector in group:
            entry.is_pareto_optimal = not any(
                pareto_dominates(other_vector, vector) for _, _, other_vector in group
            )
            if entry.is_pareto_optimal:
                points.append(
                    ParetoFrontierPoint(
                        run_id=entry.run_id,
                        evaluation_id=entry.evaluation_id,
                        coordinates=coordinates,
                    )
                )
    entries.sort(
        key=lambda entry: (
            entry.evaluation_id not in sort_values,
            sort_values.get(entry.evaluation_id, 0.0)
            * (1 if request.ascending else -1),
        )
    )
    return entries, points


def compute_leaderboard(
    reports: list[tuple[EvaluationReportSummary, EvaluationReport | None]],
    request: LeaderboardRequest,
    catalog: CatalogIndexPort | None = None,
) -> LeaderboardResponse:
    """Project requested saved evaluations with legacy support for older artifacts."""
    legacy: list[EvaluationReportSummary] = []
    canonical: list[EvaluationReport] = []
    has_canonical = any(report is not None for _, report in reports)
    for summary, report in reports:
        dataset = report.dataset_id if report is not None else summary.dataset_ref
        runs = [report.provenance.run_id] if report is not None else summary.run_ids
        if request.benchmark_id and (
            not dataset or request.benchmark_id not in dataset
        ):
            continue
        if request.run_ids and not any(run in request.run_ids for run in runs):
            continue
        if report is not None:
            canonical.append(report)
        else:
            legacy.append(summary)

    axes = list(dict.fromkeys(request.pareto_axes or ["f1", "ece"]))
    legacy_rows = _legacy_entries(
        legacy, demo_fallback=not has_canonical or (bool(legacy) and not canonical)
    )
    pareto_points = _legacy_frontier(legacy_rows, axes) if not canonical else []
    legacy_rows.sort(
        key=lambda entry: entry.metrics.get(request.sort_by, 0.0),
        reverse=not request.ascending,
    )
    if canonical:
        entries, pareto_points = _canonical_leaderboard(
            canonical, axes, request, catalog
        )
        entries.extend(legacy_rows)
    else:
        entries = legacy_rows

    md_lines = [
        f"## Multi-Run Benchmark Leaderboard ({request.benchmark_id or 'All Benchmarks'})",
        "| Rank | Run ID | Model | Strategy | Outcome | F1 | MCC | ECE | MRR | Pareto |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    medals = ["🥇", "🥈", "🥉"]
    for idx, entry in enumerate(entries):
        rank_str = medals[idx] if idx < 3 else str(idx + 1)
        star = "⭐" if entry.is_pareto_optimal else ""
        scores = [
            format(entry.metrics[name], precision) if name in entry.metrics else "—"
            for name, precision in (
                ("f1", ".3f"),
                ("mcc", ".2f"),
                ("ece", ".3f"),
                ("mrr", ".3f"),
            )
        ]
        md_lines.append(
            f"| {rank_str} | `{entry.run_id}` | {entry.model_name or '—'} | "
            f"{entry.prompt_strategy or '—'} | `{entry.outcome}` | {' | '.join(scores)} | {star} |"
        )

    return LeaderboardResponse(
        benchmark_id=request.benchmark_id,
        total_runs=len(entries),
        entries=entries,
        pareto_frontier=pareto_points,
        summary_markdown="\n".join(md_lines),
    )
