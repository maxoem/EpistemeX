"""Strict domain-commensurable metric and run comparison engine.

Prevents cross-domain or cross-metric aliasing (such as comparing
``TheoryNetView.poset_f1`` against ``KnowledgeGraphView.relation_f1``) by
raising :class:`ComparisonCommensurabilityError`.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import uuid4

from episteme_contracts.evaluation import (
    CostLatencyProfile,
    EvaluationComparison,
    EvaluationDomain,
    EvaluationReport,
    MetricValue,
    PairedMetricDelta,
)


class ComparisonCommensurabilityError(ValueError):
    """Raised when comparing metrics from incompatible domains, names, units, or directions."""


class EvaluationComparator:
    """Strict paired metric and run comparator enforcing domain commensurability.

    Parameters
    ----------
    tie_tolerance : float, default 1e-12
        Absolute delta below which two metric values are classified as a ``"tie"``.
    """

    def __init__(self, *, tie_tolerance: float = 1e-12) -> None:
        """Initialize the commensurability-enforcing comparator."""
        if tie_tolerance < 0.0:
            raise ValueError(f"tie_tolerance must be >= 0, got {tie_tolerance}")
        self.tie_tolerance = float(tie_tolerance)

    def compare_metrics(
        self,
        baseline: MetricValue,
        candidate: MetricValue,
    ) -> PairedMetricDelta:
        """Compare two :class:`MetricValue` instances under strict commensurability.

        Parameters
        ----------
        baseline : MetricValue
            Baseline scalar metric.
        candidate : MetricValue
            Candidate scalar metric.

        Returns
        -------
        PairedMetricDelta
            Signed delta and direction-aware winner summary.

        Raises
        ------
        ComparisonCommensurabilityError
            If ``domain``, ``name``, ``unit``, or ``higher_is_better`` differ.
        """
        if baseline.domain != candidate.domain:
            raise ComparisonCommensurabilityError(
                f"Incommensurable evaluation domains: baseline '{baseline.domain.value}' "
                f"({baseline.name}) vs. candidate '{candidate.domain.value}' ({candidate.name})."
            )
        if baseline.name != candidate.name:
            raise ComparisonCommensurabilityError(
                f"Incommensurable metric names within domain '{baseline.domain.value}': "
                f"baseline '{baseline.name}' vs. candidate '{candidate.name}'."
            )
        if baseline.unit != candidate.unit:
            raise ComparisonCommensurabilityError(
                f"Incommensurable metric units for '{baseline.name}': "
                f"baseline '{baseline.unit}' vs. candidate '{candidate.unit}'."
            )
        if baseline.higher_is_better != candidate.higher_is_better:
            raise ComparisonCommensurabilityError(
                f"Incommensurable optimization directions for '{baseline.name}': "
                f"baseline higher_is_better={baseline.higher_is_better} vs. "
                f"candidate higher_is_better={candidate.higher_is_better}."
            )

        delta = float(candidate.value) - float(baseline.value)
        if abs(delta) <= self.tie_tolerance:
            winner = "tie"
        elif baseline.higher_is_better:
            winner = "candidate" if delta > 0.0 else "baseline"
        else:
            winner = "candidate" if delta < 0.0 else "baseline"

        low_power = bool(baseline.low_power or candidate.low_power)
        return PairedMetricDelta(
            metric_name=baseline.name,
            domain=baseline.domain,
            baseline_value=float(baseline.value),
            candidate_value=float(candidate.value),
            delta=delta,
            higher_is_better=baseline.higher_is_better,
            commensurable_domain=True,
            low_power=low_power,
            winner=winner,
        )

    @staticmethod
    def _index_metrics(
        report: EvaluationReport,
    ) -> dict[tuple[EvaluationDomain, str], MetricValue]:
        """Index report metrics uniquely by ``(domain, metric_name)``."""
        indexed: dict[tuple[EvaluationDomain, str], MetricValue] = {}
        for sl in report.slices:
            for metric in sl.metrics:
                key = (metric.domain, metric.name)
                if key not in indexed:
                    indexed[key] = metric
        return indexed

    def compare_reports(
        self,
        baseline: EvaluationReport,
        candidate: EvaluationReport,
        *,
        axis: str = "method",
        metric_pairs: Sequence[
            tuple[tuple[EvaluationDomain, str], tuple[EvaluationDomain, str]]
        ]
        | None = None,
        require_shared_metrics: bool = True,
        comparison_id: str | None = None,
    ) -> EvaluationComparison:
        """Compare two :class:`EvaluationReport` instances with commensurability checks.

        Parameters
        ----------
        baseline : EvaluationReport
            Baseline evaluation report.
        candidate : EvaluationReport
            Candidate evaluation report.
        axis : str, default "method"
            Experimental axis varied between runs.
        metric_pairs : Sequence of paired ``((domain, name), (domain, name))`` or None, optional
            Optional explicit metric pair list to compare. Any pair whose
            ``(domain, name)`` differs raises
            :class:`ComparisonCommensurabilityError`.
        require_shared_metrics : bool, default True
            When ``True``, raises :class:`ComparisonCommensurabilityError` if
            two non-empty reports share zero commensurable ``(domain, name)``
            metrics.
        comparison_id : str or None, optional
            Optional deterministic comparison identifier.

        Returns
        -------
        EvaluationComparison
            Paired metric deltas and cost/latency profiles.
        """
        base_map = self._index_metrics(baseline)
        cand_map = self._index_metrics(candidate)
        deltas: list[PairedMetricDelta] = []

        if metric_pairs is not None:
            for base_key, cand_key in metric_pairs:
                base_metric = base_map.get(base_key)
                cand_metric = cand_map.get(cand_key)
                if base_metric is None:
                    raise ComparisonCommensurabilityError(
                        f"Baseline report is missing metric ({base_key[0].value}, {base_key[1]!r})."
                    )
                if cand_metric is None:
                    raise ComparisonCommensurabilityError(
                        f"Candidate report is missing metric ({cand_key[0].value}, {cand_key[1]!r})."
                    )
                deltas.append(self.compare_metrics(base_metric, cand_metric))
        else:
            shared_keys = sorted(
                base_map.keys() & cand_map.keys(),
                key=lambda item: (item[0].value, item[1]),
            )
            if require_shared_metrics and base_map and cand_map and not shared_keys:
                base_desc = sorted(f"{d.value}.{n}" for d, n in base_map)
                cand_desc = sorted(f"{d.value}.{n}" for d, n in cand_map)
                raise ComparisonCommensurabilityError(
                    "Reports share zero commensurable (domain, metric) pairs: "
                    f"baseline={base_desc}, candidate={cand_desc}."
                )
            for key in shared_keys:
                deltas.append(self.compare_metrics(base_map[key], cand_map[key]))

        resolved_id = (
            comparison_id
            or f"cmp-{baseline.provenance.run_id}-vs-{candidate.provenance.run_id}-{uuid4().hex[:6]}"
        )
        summary = (
            f"Compared {len(deltas)} commensurable metric(s) along axis='{axis}' "
            f"({baseline.provenance.run_id} -> {candidate.provenance.run_id})."
        )
        return EvaluationComparison(
            comparison_id=resolved_id,
            baseline_run_id=baseline.provenance.run_id,
            candidate_run_id=candidate.provenance.run_id,
            dataset_id=candidate.dataset_id or baseline.dataset_id,
            axis=axis,
            deltas=tuple(deltas),
            baseline_cost=baseline.cost_profile,
            candidate_cost=candidate.cost_profile,
            summary=summary,
        )

    @staticmethod
    def compute_cost_delta(
        baseline: CostLatencyProfile,
        candidate: CostLatencyProfile,
    ) -> dict[str, float | int]:
        """Compute marginal ``candidate - baseline`` resource and cost deltas."""
        return {
            "wall_clock_seconds_delta": (
                candidate.wall_clock_seconds - baseline.wall_clock_seconds
            ),
            "billed_prompt_tokens_delta": (
                candidate.billed_prompt_tokens - baseline.billed_prompt_tokens
            ),
            "billed_completion_tokens_delta": (
                candidate.billed_completion_tokens - baseline.billed_completion_tokens
            ),
            "cached_prompt_tokens_delta": (
                candidate.cached_prompt_tokens - baseline.cached_prompt_tokens
            ),
            "cached_completion_tokens_delta": (
                candidate.cached_completion_tokens - baseline.cached_completion_tokens
            ),
            "prompt_tokens_delta": candidate.prompt_tokens - baseline.prompt_tokens,
            "completion_tokens_delta": (
                candidate.completion_tokens - baseline.completion_tokens
            ),
            "cached_llm_hits_delta": candidate.cached_llm_hits
            - baseline.cached_llm_hits,
            "estimated_billed_cost_usd_delta": (
                candidate.estimated_billed_cost_usd - baseline.estimated_billed_cost_usd
            ),
            "estimated_total_cost_usd_delta": (
                candidate.estimated_total_cost_usd - baseline.estimated_total_cost_usd
            ),
        }


__all__ = [
    "ComparisonCommensurabilityError",
    "EvaluationComparator",
]
