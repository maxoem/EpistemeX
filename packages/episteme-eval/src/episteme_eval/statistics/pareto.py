"""Multi-objective Pareto efficiency evaluator across accuracy, USD cost, latency, and RAM.

Implements ``WP-6`` (``ISSUE-132 §2.3``) multi-objective non-dominated Pareto
frontiers over ``EvaluationReport`` suites or explicit ``ParetoRunPoint`` records.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationReport,
    EvaluationSliceResult,
    MetricValue,
)
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.evaluators._metrics import evaluator_fp, make_metric
from episteme_eval.orchestration.comparison import ComparisonCommensurabilityError


class ParetoRunPoint(BaseModel):
    """Single evaluated run point in accuracy-cost-latency-memory objective space.

    Attributes
    ----------
    run_id : str
        Unique evaluated run identifier.
    label : str
        Human-readable variant or baseline label.
    primary_metric_name : str
        Primary accuracy/quality metric name.
    primary_score : float
        Observed primary quality metric value.
    higher_is_better : bool, default True
        Whether higher ``primary_score`` is preferred.
    estimated_cost_usd : float, default 0.0
        Estimated provider spend in USD (minimized).
    wall_clock_seconds : float, default 0.0
        End-to-end wall-clock runtime in seconds (minimized).
    peak_memory_mb : float or None, optional
        Peak resident/traced memory in MiB (minimized when present).
    metadata : dict of str to Any, optional
        Auxiliary point metadata.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    label: str
    primary_metric_name: str
    primary_score: float
    higher_is_better: bool = True
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    wall_clock_seconds: float = Field(default=0.0, ge=0.0)
    peak_memory_mb: float | None = Field(default=None, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ParetoFrontierEntry(BaseModel):
    """Pareto ranking and dominance metadata for a single :class:`ParetoRunPoint`."""

    model_config = ConfigDict(frozen=True)

    point: ParetoRunPoint
    is_pareto_optimal: bool
    front_rank: int
    dominated_by: tuple[str, ...] = ()


class ParetoFrontierReport(BaseModel):
    """Multi-objective non-dominated Pareto frontier summary across candidate runs."""

    model_config = ConfigDict(frozen=True)

    primary_metric_name: str
    domain: EvaluationDomain
    objectives: tuple[str, ...]
    entries: tuple[ParetoFrontierEntry, ...] = ()
    frontier_run_ids: tuple[str, ...] = ()
    hypervolume_2d: float = 0.0
    best_accuracy_run_id: str | None = None
    lowest_cost_run_id: str | None = None
    marginal_cost_per_accuracy: dict[str, float] = Field(default_factory=dict)


def _minimization_vector(
    point: ParetoRunPoint, *, include_memory: bool
) -> tuple[float, ...]:
    """Convert point objectives into minimization coordinates."""
    quality_loss = (
        -float(point.primary_score)
        if point.higher_is_better
        else float(point.primary_score)
    )
    coords: list[float] = [
        quality_loss,
        float(point.estimated_cost_usd),
        float(point.wall_clock_seconds),
    ]
    if include_memory:
        coords.append(
            float(point.peak_memory_mb) if point.peak_memory_mb is not None else 0.0
        )
    return tuple(coords)


def _dominates(
    vec_a: Sequence[float], vec_b: Sequence[float], eps: float = 1e-12
) -> bool:
    """Return ``True`` when ``vec_a`` Pareto-dominates ``vec_b`` (minimization)."""
    no_worse = all(a <= b + eps for a, b in zip(vec_a, vec_b, strict=True))
    strictly_better = any(a < b - eps for a, b in zip(vec_a, vec_b, strict=True))
    return no_worse and strictly_better


def _compute_normalized_2d_hypervolume(
    frontier_points: Sequence[ParetoRunPoint],
) -> float:
    """Compute normalized 2D hypervolume over ``(primary_score, estimated_cost_usd)``."""
    if not frontier_points:
        return 0.0
    qualities = [
        float(p.primary_score) if p.higher_is_better else -float(p.primary_score)
        for p in frontier_points
    ]
    costs = [float(p.estimated_cost_usd) for p in frontier_points]
    q_min = min(qualities)
    q_max = max(qualities)
    c_max = max(costs)
    if q_min >= 0.0 and q_max <= 1.0:
        q_ref = 0.0
        q_span = 1.0
    else:
        q_span = max(q_max - q_min, 1.0)
        q_ref = q_min - 0.05 * q_span
        q_span = max(q_max - q_ref, 1e-9)
    c_ref = max(c_max * 1.05, 1e-9)

    pairs = sorted(
        [
            (
                max(0.0, min(1.0, (q - q_ref) / q_span)),
                max(0.0, 1.0 - (c / c_ref)),
            )
            for q, c in zip(qualities, costs, strict=True)
        ],
        key=lambda pair: (-pair[0], -pair[1]),
    )
    hv = 0.0
    best_cost_utility = 0.0
    # Sweep descending in normalized quality utility
    for q_u, c_u in pairs:
        if c_u > best_cost_utility:
            hv += q_u * (c_u - best_cost_utility)
            best_cost_utility = c_u
    return round(max(0.0, min(1.0, hv)), 6)


class ParetoEfficiencyEvaluator:
    """Evaluates non-dominated Pareto efficiency frontiers across accuracy, cost, latency, and RAM.

    Parameters
    ----------
    name : str, default "pareto_efficiency"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    include_memory : bool, default True
        Whether to include ``peak_memory_mb`` as a minimized fourth objective when
        any point reports memory telemetry.
    """

    domain: EvaluationDomain = EvaluationDomain.SYSTEM_PERFORMANCE

    def __init__(
        self,
        *,
        name: str = "pareto_efficiency",
        include_memory: bool = True,
    ) -> None:
        """Initialize the Pareto efficiency evaluator."""
        self.name = name
        self.include_memory = bool(include_memory)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "include_memory": self.include_memory,
        }

    def evaluate_points(
        self,
        points: Sequence[ParetoRunPoint],
        *,
        domain: EvaluationDomain = EvaluationDomain.SYSTEM_PERFORMANCE,
        include_memory: bool | None = None,
    ) -> ParetoFrontierReport:
        """Compute non-dominated fronts, dominance links, and 2D hypervolume.

        Parameters
        ----------
        points : Sequence of ParetoRunPoint
            Candidate runs positioned in accuracy-cost-latency-memory space.
        domain : EvaluationDomain, default EvaluationDomain.SYSTEM_PERFORMANCE
            Target evaluation domain for metadata binding.
        include_memory : bool or None, optional
            Optional override controlling inclusion of ``peak_memory_mb``.

        Returns
        -------
        ParetoFrontierReport
            Ordered frontier entries, front ranks, hypervolume, and marginal costs.
        """
        if not points:
            return ParetoFrontierReport(
                primary_metric_name="unknown",
                domain=domain,
                objectives=(),
            )

        primary_name = points[0].primary_metric_name
        primary_hib = points[0].higher_is_better
        for pt in points[1:]:
            if pt.primary_metric_name != primary_name:
                raise ComparisonCommensurabilityError(
                    f"Incommensurable primary metrics in ParetoEvaluation: "
                    f"'{primary_name}' vs. '{pt.primary_metric_name}'."
                )
            if pt.higher_is_better != primary_hib:
                raise ComparisonCommensurabilityError(
                    f"Incommensurable optimization directions for '{primary_name}'."
                )
        use_mem = (
            self.include_memory if include_memory is None else bool(include_memory)
        ) and all(pt.peak_memory_mb is not None for pt in points)

        objectives = (
            (primary_name, "estimated_cost_usd", "wall_clock_seconds", "peak_memory_mb")
            if use_mem
            else (primary_name, "estimated_cost_usd", "wall_clock_seconds")
        )
        vecs = [_minimization_vector(pt, include_memory=use_mem) for pt in points]

        dominators: dict[int, list[str]] = {idx: [] for idx in range(len(points))}
        for i in range(len(points)):
            for j in range(len(points)):
                if i == j:
                    continue
                if _dominates(vecs[j], vecs[i]):
                    dominators[i].append(points[j].run_id)

        # Iterative front peeling (rank 1 = non-dominated frontier)
        remaining = set(range(len(points)))
        ranks: dict[int, int] = {}
        current_rank = 1
        while remaining:
            front = [
                i
                for i in sorted(remaining)
                if not any(_dominates(vecs[j], vecs[i]) for j in remaining if j != i)
            ]
            for idx in front:
                ranks[idx] = current_rank
                remaining.remove(idx)
            current_rank += 1

        entries = tuple(
            ParetoFrontierEntry(
                point=points[idx],
                is_pareto_optimal=(ranks[idx] == 1),
                front_rank=ranks[idx],
                dominated_by=tuple(sorted(dominators[idx])),
            )
            for idx in sorted(
                range(len(points)),
                key=lambda i: (
                    ranks[i],
                    -points[i].primary_score
                    if points[i].higher_is_better
                    else points[i].primary_score,
                    points[i].estimated_cost_usd,
                    points[i].run_id,
                ),
            )
        )

        frontier_pts = [entry.point for entry in entries if entry.is_pareto_optimal]
        frontier_ids = tuple(pt.run_id for pt in frontier_pts)
        hv_2d = _compute_normalized_2d_hypervolume(frontier_pts)

        best_acc = max(
            points,
            key=lambda p: p.primary_score if p.higher_is_better else -p.primary_score,
        )
        low_cost = min(
            points, key=lambda p: (p.estimated_cost_usd, p.wall_clock_seconds)
        )

        # Marginal cost per accuracy improvement along cost-sorted frontier
        sorted_frontier = sorted(
            frontier_pts,
            key=lambda p: (
                p.estimated_cost_usd,
                -p.primary_score if p.higher_is_better else p.primary_score,
            ),
        )
        marginal: dict[str, float] = {}
        for idx in range(1, len(sorted_frontier)):
            prev = sorted_frontier[idx - 1]
            curr = sorted_frontier[idx]
            d_cost = curr.estimated_cost_usd - prev.estimated_cost_usd
            d_acc = (
                (curr.primary_score - prev.primary_score)
                if curr.higher_is_better
                else (prev.primary_score - curr.primary_score)
            )
            if d_acc > 1e-9:
                marginal[f"{prev.run_id}->{curr.run_id}"] = round(d_cost / d_acc, 6)

        return ParetoFrontierReport(
            primary_metric_name=primary_name,
            domain=domain,
            objectives=objectives,
            entries=entries,
            frontier_run_ids=frontier_ids,
            hypervolume_2d=hv_2d,
            best_accuracy_run_id=best_acc.run_id,
            lowest_cost_run_id=low_cost.run_id,
            marginal_cost_per_accuracy=marginal,
        )

    def evaluate_reports(
        self,
        reports: Sequence[EvaluationReport],
        *,
        primary_metric_name: str,
        metric_domain: EvaluationDomain | None = None,
        cost_basis: Literal["billed", "total"] = "total",
        include_memory: bool | None = None,
    ) -> ParetoFrontierReport:
        """Build a Pareto frontier directly from :class:`EvaluationReport` instances.

        Parameters
        ----------
        reports : Sequence of EvaluationReport
            Completed evaluation reports containing ``cost_profile`` and target metrics.
        primary_metric_name : str
            Metric name extracted via :meth:`EvaluationReport.metric_by_name`.
        metric_domain : EvaluationDomain or None, optional
            Optional domain filter when looking up ``primary_metric_name``.
        cost_basis : {"billed", "total"}, default "total"
            Whether to rank by ``estimated_billed_cost_usd`` or ``estimated_total_cost_usd``.
        include_memory : bool or None, optional
            Optional override controlling inclusion of ``peak_memory_mb``.

        Returns
        -------
        ParetoFrontierReport
            Non-dominated frontier across the extracted reports.
        """
        points: list[ParetoRunPoint] = []
        resolved_domain = metric_domain or EvaluationDomain.SYSTEM_PERFORMANCE
        for report in reports:
            metric = report.metric_by_name(primary_metric_name, domain=metric_domain)
            if metric is None:
                continue
            resolved_domain = metric.domain
            cost_val = (
                report.cost_profile.estimated_billed_cost_usd
                if cost_basis == "billed"
                else report.cost_profile.estimated_total_cost_usd
            )
            points.append(
                ParetoRunPoint(
                    run_id=report.provenance.run_id,
                    label=report.provenance.run_id,
                    primary_metric_name=metric.name,
                    primary_score=float(metric.value),
                    higher_is_better=metric.higher_is_better,
                    estimated_cost_usd=float(cost_val),
                    wall_clock_seconds=float(report.cost_profile.wall_clock_seconds),
                    peak_memory_mb=report.cost_profile.peak_memory_mb,
                    metadata={"dataset_id": report.dataset_id},
                )
            )
        return self.evaluate_points(
            points, domain=resolved_domain, include_memory=include_memory
        )

    def to_slice_result(self, report: ParetoFrontierReport) -> EvaluationSliceResult:
        """Project a :class:`ParetoFrontierReport` into an :class:`EvaluationSliceResult`."""
        total = len(report.entries)
        front_n = len(report.frontier_run_ids)
        ratio = (float(front_n) / float(total)) if total > 0 else 0.0
        metrics: tuple[MetricValue, ...] = (
            make_metric(
                "pareto_frontier_size",
                self.domain,
                float(front_n),
                unit="count",
                sample_size=total,
            ),
            make_metric(
                "pareto_frontier_ratio",
                self.domain,
                ratio,
                sample_size=total,
            ),
            make_metric(
                "pareto_hypervolume_2d",
                self.domain,
                report.hypervolume_2d,
                sample_size=total,
            ),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="pareto_frontier",
            metrics=metrics,
            metadata={
                "primary_metric_name": report.primary_metric_name,
                "frontier_run_ids": list(report.frontier_run_ids),
                "best_accuracy_run_id": report.best_accuracy_run_id,
                "lowest_cost_run_id": report.lowest_cost_run_id,
                "marginal_cost_per_accuracy": dict(report.marginal_cost_per_accuracy),
            },
        )


__all__ = [
    "ParetoEfficiencyEvaluator",
    "ParetoFrontierEntry",
    "ParetoFrontierReport",
    "ParetoRunPoint",
]
