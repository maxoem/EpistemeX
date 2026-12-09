"""Document/query-level cluster block bootstrap, randomization tests, and multi-seed aggregation.

Implements ``WP-6`` (``ISSUE-132 §2.1``) statistical inference:
- Non-parametric paired cluster block bootstrap 95% confidence intervals
  (:math:`B = 10{,}000` default) over independent document or query clusters,
  pooling per-cluster sufficient statistics for corpus micro-metrics
  (``micro_f1``, ``ser``, ``ece``, ``mcc``) rather than averaging per-doc ratios.
- Explicit :math:`N < 20` low-power guardrail (sets ``low_power = True``, disables
  BCa bootstrap, and notes :math:`p_{\\min} = 2^{1-N}` for exact sign-flip tests).
- Exact/Monte-Carlo cluster-level paired approximate randomization tests (Yeh, 2000;
  Dror et al., 2018) and McNemar's test (exact binomial vs. continuity-corrected
  chi-squared).
- Holm-Bonferroni step-down multiple-testing correction (Holm, 1979).
- Multi-seed (:math:`k \\ge 3`) mean/SD and prompt-cache telemetry aggregation.

References
----------
.. [1] Dror, R., Baumer, G., Shlomov, S., & Reichart, R. (2018). The Hitchhiker's
   Guide to Testing Statistical Significance in Natural Language Processing. *ACL*,
   1383–1392.
.. [2] Efron, B., & Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*.
   Chapman & Hall/CRC.
.. [3] Holm, S. (1979). A Simple Sequentially Rejective Multiple Test Procedure.
   *Scandinavian Journal of Statistics*, 6(2), 65–70.
.. [4] Yeh, A. (2000). More Accurate Tests for the Statistical Significance of
   Result Differences. *COLING*, 947–953.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from typing import Any, Literal
from uuid import uuid4

import numpy as np
from episteme_contracts.evaluation import (
    ConfidenceInterval,
    CostLatencyProfile,
    EvaluationComparison,
    EvaluationDomain,
    EvaluationReport,
    MetricValue,
    PairedMetricDelta,
)
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy import stats

from episteme_eval.evaluators.calibration import compute_calibration_metrics
from episteme_eval.evaluators.confusion import (
    compute_cohens_kappa,
    compute_gorodkin_mcc,
)
from episteme_eval.orchestration.comparison import ComparisonCommensurabilityError

StatKind = Literal[
    "macro_mean",
    "micro_f1",
    "micro_precision",
    "micro_recall",
    "ser",
    "omission_rate",
    "mcc",
    "accuracy",
    "cohens_kappa",
    "ece",
    "brier_score",
    "ratio",
]

BootstrapMethod = Literal["cluster_bootstrap", "bca_bootstrap", "paired_bootstrap"]


class PRFClusterStats(BaseModel):
    """Per-document/query sufficient statistics for pooled micro-F1, SER, and omission.

    Attributes
    ----------
    cluster_id : str
        Independent document or query cluster identifier.
    tp : int, default 0
        True positive count within this cluster.
    fp : int, default 0
        False positive (or spurious/hallucinated) count within this cluster.
    fn : int, default 0
        False negative (or omitted) count within this cluster.
    """

    model_config = ConfigDict(frozen=True)

    cluster_id: str
    tp: int = Field(default=0, ge=0)
    fp: int = Field(default=0, ge=0)
    fn: int = Field(default=0, ge=0)


class ConfusionClusterStats(BaseModel):
    """Per-document/query confusion matrix sufficient statistics for MCC/kappa/accuracy.

    Attributes
    ----------
    cluster_id : str
        Independent document or query cluster identifier.
    labels : tuple of str
        Ordered class label vocabulary.
    matrix : tuple of tuple of int
        Square :math:`K \\times K` confusion matrix for this cluster.
    """

    model_config = ConfigDict(frozen=True)

    cluster_id: str
    labels: tuple[str, ...]
    matrix: tuple[tuple[int, ...], ...]

    @model_validator(mode="after")
    def _validate_square_matrix(self) -> ConfusionClusterStats:
        """Verify confusion matrix dimensions match ``len(labels)``."""
        k = len(self.labels)
        if len(self.matrix) != k or any(len(row) != k for row in self.matrix):
            raise ValueError(
                f"ConfusionClusterStats matrix for {self.cluster_id!r} must be {k}x{k}."
            )
        return self


class CalibrationClusterStats(BaseModel):
    """Per-document/query calibration pairs for pooled corpus ECE and Brier score.

    Attributes
    ----------
    cluster_id : str
        Independent document or query cluster identifier.
    pairs : tuple of tuple of (float, int)
        Ordered ``(confidence, binary_correct)`` observations in this cluster.
    n_bins : int, default 10
        Number of equal-width calibration bins for ECE aggregation.
    """

    model_config = ConfigDict(frozen=True)

    cluster_id: str
    pairs: tuple[tuple[float, int], ...] = ()
    n_bins: int = Field(default=10, ge=2)


class RatioClusterStats(BaseModel):
    """Per-document/query numerator and denominator sufficient statistics for ratio metrics.

    Attributes
    ----------
    cluster_id : str
        Independent document or query cluster identifier.
    numerator : float
        Cluster numerator contribution.
    denominator : float
        Cluster denominator contribution (non-negative).
    """

    model_config = ConfigDict(frozen=True)

    cluster_id: str
    numerator: float
    denominator: float = Field(ge=0.0)


class ClusterMetricSeries(BaseModel):
    """Cluster-stratified observations or sufficient statistics for one metric.

    For macro-averaged metrics, supply ``macro_scores`` keyed by cluster ID. For
    corpus-pooled micro-metrics (``micro_f1``, ``ser``, ``ece``, ``mcc``, etc.),
    supply the corresponding sufficient-statistics tuples so bootstrap resamples
    and randomization swaps re-aggregate from pooled sufficient statistics rather
    than averaging per-document ratios.

    Attributes
    ----------
    metric_name : str
        Canonical metric identifier.
    domain : EvaluationDomain
        Evaluation domain preventing cross-domain metric aliasing.
    higher_is_better : bool, default True
        Whether larger values indicate better performance.
    unit : str, default "ratio"
        Measurement unit string.
    stat_kind : StatKind, default "macro_mean"
        Aggregation functional over cluster items.
    macro_scores : dict of str to float, optional
        Per-cluster scalar values for ``stat_kind == "macro_mean"``.
    prf_clusters : tuple of PRFClusterStats, optional
        Per-cluster ``(tp, fp, fn)`` counts for PRF/SER/omission micro-metrics.
    confusion_clusters : tuple of ConfusionClusterStats, optional
        Per-cluster confusion matrices for MCC/kappa/accuracy pooling.
    calibration_clusters : tuple of CalibrationClusterStats, optional
        Per-cluster ``(confidence, label)`` pairs for ECE/Brier pooling.
    ratio_clusters : tuple of RatioClusterStats, optional
        Per-cluster ``(numerator, denominator)`` sums for pooled ratio metrics.
    """

    model_config = ConfigDict(frozen=True)

    metric_name: str
    domain: EvaluationDomain
    higher_is_better: bool = True
    unit: str = "ratio"
    stat_kind: StatKind = "macro_mean"
    macro_scores: dict[str, float] = Field(default_factory=dict)
    prf_clusters: tuple[PRFClusterStats, ...] = ()
    confusion_clusters: tuple[ConfusionClusterStats, ...] = ()
    calibration_clusters: tuple[CalibrationClusterStats, ...] = ()
    ratio_clusters: tuple[RatioClusterStats, ...] = ()

    @model_validator(mode="after")
    def _validate_populated_clusters(self) -> ClusterMetricSeries:
        """Ensure the cluster payload matches ``stat_kind`` with unique cluster IDs."""
        ids = self.cluster_ids()
        if len(ids) != len(set(ids)):
            raise ValueError(
                f"ClusterMetricSeries '{self.metric_name}' contains duplicate cluster IDs."
            )
        return self

    def cluster_ids(self) -> tuple[str, ...]:
        """Return ordered cluster identifiers backing this metric series."""
        if self.stat_kind == "macro_mean":
            return tuple(sorted(self.macro_scores.keys()))
        if self.stat_kind in {
            "micro_f1",
            "micro_precision",
            "micro_recall",
            "ser",
            "omission_rate",
        }:
            return tuple(item.cluster_id for item in self.prf_clusters)
        if self.stat_kind in {"mcc", "accuracy", "cohens_kappa"}:
            return tuple(item.cluster_id for item in self.confusion_clusters)
        if self.stat_kind in {"ece", "brier_score"}:
            return tuple(item.cluster_id for item in self.calibration_clusters)
        return tuple(item.cluster_id for item in self.ratio_clusters)

    def cluster_map(self) -> dict[str, Any]:
        """Return a mapping from ``cluster_id`` to the cluster observation payload."""
        if self.stat_kind == "macro_mean":
            return dict(self.macro_scores)
        if self.stat_kind in {
            "micro_f1",
            "micro_precision",
            "micro_recall",
            "ser",
            "omission_rate",
        }:
            return {item.cluster_id: item for item in self.prf_clusters}
        if self.stat_kind in {"mcc", "accuracy", "cohens_kappa"}:
            return {item.cluster_id: item for item in self.confusion_clusters}
        if self.stat_kind in {"ece", "brier_score"}:
            return {item.cluster_id: item for item in self.calibration_clusters}
        return {item.cluster_id: item for item in self.ratio_clusters}


class RandomizationTestResult(BaseModel):
    """Result of a paired cluster-level approximate or exact randomization test.

    Attributes
    ----------
    observed_delta : float
        Observed pooled difference ``candidate - baseline``.
    p_value : float
        Two-sided permutation p-value.
    exact : bool
        ``True`` when all :math:`2^N` cluster sign-flips were enumerated.
    permutations : int
        Number of permutations evaluated.
    n_clusters : int
        Number of independent document/query clusters :math:`N`.
    min_achievable_p_value : float
        Theoretical minimum two-sided exact sign-flip p-value :math:`2^{1-N}`.
    low_power : bool
        ``True`` when :math:`N < 20`.
    note : str, default ""
        Diagnostic note describing exactness or small-sample power bounds.
    """

    model_config = ConfigDict(frozen=True)

    observed_delta: float
    p_value: float
    exact: bool
    permutations: int
    n_clusters: int
    min_achievable_p_value: float
    low_power: bool
    note: str = ""


class McNemarTestResult(BaseModel):
    """Result of paired McNemar's test on binary correctness decisions.

    Attributes
    ----------
    baseline_only_correct : int
        Items correct under baseline and incorrect under candidate (:math:`b`).
    candidate_only_correct : int
        Items incorrect under baseline and correct under candidate (:math:`c`).
    both_correct : int
        Items correct under both runs.
    both_incorrect : int
        Items incorrect under both runs.
    statistic : float
        Continuity-corrected chi-squared statistic (``0.0`` when exact binomial used).
    p_value : float
        Two-sided McNemar p-value.
    exact : bool
        ``True`` when exact binomial test was used (discordant count ``< 25``).
    winner : {"baseline", "candidate", "inconclusive (n.s.)"}
        Significance-gated winner label.
    """

    model_config = ConfigDict(frozen=True)

    baseline_only_correct: int
    candidate_only_correct: int
    both_correct: int
    both_incorrect: int
    statistic: float
    p_value: float
    exact: bool
    winner: Literal["baseline", "candidate", "inconclusive (n.s.)"]


class MultiSeedMetricSummary(BaseModel):
    """Multi-seed mean, SD, and range summary for a single metric."""

    model_config = ConfigDict(frozen=True)

    metric_name: str
    domain: EvaluationDomain
    slice_name: str = "default"
    seed_count: int
    mean: float
    std_dev: float
    min_value: float
    max_value: float
    low_seed_count: bool
    higher_is_better: bool = True
    unit: str = "ratio"


class MultiSeedCostSummary(BaseModel):
    """Multi-seed compute, latency, USD, and prompt-cache breakdown summary."""

    model_config = ConfigDict(frozen=True)

    seed_count: int
    mean_wall_clock_seconds: float
    std_wall_clock_seconds: float
    mean_billed_prompt_tokens: float
    mean_cached_prompt_tokens: float
    mean_billed_completion_tokens: float = 0.0
    mean_cached_completion_tokens: float = 0.0
    mean_cached_llm_hits: float
    mean_cache_hit_ratio: float
    mean_billed_cost_usd: float
    mean_total_cost_usd: float


class MultiSeedReportSummary(BaseModel):
    """Aggregated multi-seed summary across :math:`k` independent evaluation reports."""

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    run_ids: tuple[str, ...]
    seed_count: int
    low_seed_count: bool
    metrics: tuple[MultiSeedMetricSummary, ...] = ()
    cost_summary: MultiSeedCostSummary


def _evaluate_pooled_statistic(stat_kind: StatKind, items: Sequence[Any]) -> float:
    """Evaluate pooled scalar metric from a sequence of cluster observations."""
    if not items:
        return 0.0
    if stat_kind == "macro_mean":
        return float(np.mean(np.asarray(items, dtype=np.float64)))
    if stat_kind in {
        "micro_f1",
        "micro_precision",
        "micro_recall",
        "ser",
        "omission_rate",
    }:
        tp = sum(int(item.tp) for item in items)
        fp = sum(int(item.fp) for item in items)
        fn = sum(int(item.fn) for item in items)
        pred_total = tp + fp
        ref_total = tp + fn
        if stat_kind == "micro_precision":
            if pred_total == 0 and ref_total == 0:
                return 1.0
            return float(tp) / float(pred_total) if pred_total > 0 else 0.0
        if stat_kind == "micro_recall":
            if pred_total == 0 and ref_total == 0:
                return 1.0
            return float(tp) / float(ref_total) if ref_total > 0 else 0.0
        if stat_kind == "micro_f1":
            if pred_total == 0 and ref_total == 0:
                return 1.0
            denom = 2 * tp + fp + fn
            return float(2 * tp) / float(denom) if denom > 0 else 0.0
        if stat_kind == "ser":
            if ref_total == 0:
                return 1.0 if fp > 0 else 0.0
            return float(fp + fn) / float(ref_total)
        # omission_rate
        if ref_total == 0:
            return 0.0
        return float(fn) / float(ref_total)
    if stat_kind in {"mcc", "accuracy", "cohens_kappa"}:
        first: ConfusionClusterStats = items[0]
        k = len(first.labels)
        if k == 0:
            return 0.0
        pooled = [[0] * k for _ in range(k)]
        for item in items:
            if item.labels != first.labels:
                raise ValueError(
                    "All ConfusionClusterStats in a series must share identical label order."
                )
            for r in range(k):
                for c in range(k):
                    pooled[r][c] += int(item.matrix[r][c])
        if stat_kind == "mcc":
            return compute_gorodkin_mcc(pooled)
        if stat_kind == "cohens_kappa":
            return compute_cohens_kappa(pooled)
        total = sum(sum(row) for row in pooled)
        if total == 0:
            return 0.0
        correct = sum(pooled[idx][idx] for idx in range(k))
        return float(correct) / float(total)
    if stat_kind in {"ece", "brier_score"}:
        n_bins = int(items[0].n_bins)
        confs: list[float] = []
        labels: list[int] = []
        for item in items:
            for conf, label in item.pairs:
                confs.append(float(conf))
                labels.append(int(label))
        if not confs:
            return 0.0
        ece, _ace, _mce, brier, _bins = compute_calibration_metrics(
            confs, labels, num_bins=n_bins
        )
        return ece if stat_kind == "ece" else brier
    # ratio
    num = sum(float(item.numerator) for item in items)
    den = sum(float(item.denominator) for item in items)
    return (num / den) if den > 0.0 else 0.0


def _aligned_cluster_items(
    baseline: ClusterMetricSeries,
    candidate: ClusterMetricSeries,
) -> tuple[list[Any], list[Any], tuple[str, ...]]:
    """Extract matched cluster payloads in deterministic sorted cluster-ID order."""
    base_map = baseline.cluster_map()
    cand_map = candidate.cluster_map()
    base_ids = set(base_map.keys())
    cand_ids = set(cand_map.keys())
    if base_ids != cand_ids:
        raise ComparisonCommensurabilityError(
            f"Paired cluster series for '{baseline.metric_name}' have mismatched cluster IDs: "
            f"only_baseline={sorted(base_ids - cand_ids)[:5]}, "
            f"only_candidate={sorted(cand_ids - base_ids)[:5]}."
        )
    ordered_ids = tuple(sorted(base_ids))
    return (
        [base_map[cid] for cid in ordered_ids],
        [cand_map[cid] for cid in ordered_ids],
        ordered_ids,
    )


def holm_bonferroni(p_values: Sequence[float]) -> list[float]:
    """Compute Holm-Bonferroni step-down adjusted p-values (Holm, 1979).

    Parameters
    ----------
    p_values : Sequence of float
        Raw unadjusted two-sided p-values in ``[0.0, 1.0]``.

    Returns
    -------
    list of float
        Step-down adjusted p-values in the original input order, bounded in ``[0.0, 1.0]``.
    """
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(float(p) for p in p_values), key=lambda pair: pair[1])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (orig_idx, p_val) in enumerate(indexed):
        p_clamped = max(0.0, min(1.0, p_val))
        scaled = p_clamped * float(m - rank)
        running_max = min(1.0, max(running_max, scaled))
        adjusted[orig_idx] = round(running_max, 8)
    return adjusted


def mcnemar_test(
    baseline_correct: Sequence[bool | int],
    candidate_correct: Sequence[bool | int],
    *,
    alpha: float = 0.05,
    exact_threshold: int = 25,
) -> McNemarTestResult:
    """Run paired McNemar's test comparing binary correctness vectors.

    Parameters
    ----------
    baseline_correct : Sequence of bool or int
        Binary correctness indicator (``1``/``True`` vs ``0``/``False``) per item for baseline.
    candidate_correct : Sequence of bool or int
        Binary correctness indicator per item for candidate.
    alpha : float, default 0.05
        Significance threshold for winner declaration.
    exact_threshold : int, default 25
        Discordant pair count below which exact two-sided binomial test is used.

    Returns
    -------
    McNemarTestResult
        Contingency counts, test statistic, p-value, and significance-gated winner.
    """
    if len(baseline_correct) != len(candidate_correct):
        raise ValueError(
            f"McNemar inputs must have equal length: "
            f"{len(baseline_correct)} != {len(candidate_correct)}"
        )
    b = 0  # baseline correct, candidate wrong
    c = 0  # baseline wrong, candidate correct
    both_ok = 0
    both_bad = 0
    for base_val, cand_val in zip(baseline_correct, candidate_correct, strict=True):
        base_b = bool(base_val)
        cand_b = bool(cand_val)
        if base_b and cand_b:
            both_ok += 1
        elif base_b and not cand_b:
            b += 1
        elif not base_b and cand_b:
            c += 1
        else:
            both_bad += 1

    discordant = b + c
    if discordant == 0:
        return McNemarTestResult(
            baseline_only_correct=b,
            candidate_only_correct=c,
            both_correct=both_ok,
            both_incorrect=both_bad,
            statistic=0.0,
            p_value=1.0,
            exact=True,
            winner="inconclusive (n.s.)",
        )

    if discordant < exact_threshold:
        res = stats.binomtest(min(b, c), n=discordant, p=0.5, alternative="two-sided")
        p_val = float(res.pvalue)
        stat_val = 0.0
        used_exact = True
    else:
        num = (abs(float(b - c)) - 1.0) ** 2
        stat_val = num / float(discordant)
        p_val = float(stats.chi2.sf(stat_val, df=1))
        used_exact = False

    if p_val < alpha and c != b:
        winner: Literal["baseline", "candidate", "inconclusive (n.s.)"] = (
            "candidate" if c > b else "baseline"
        )
    else:
        winner = "inconclusive (n.s.)"

    return McNemarTestResult(
        baseline_only_correct=b,
        candidate_only_correct=c,
        both_correct=both_ok,
        both_incorrect=both_bad,
        statistic=round(stat_val, 6),
        p_value=round(max(0.0, min(1.0, p_val)), 8),
        exact=used_exact,
        winner=winner,
    )


def compute_cluster_bootstrap_ci[StatT](
    cluster_items: Sequence[StatT],
    statistic_fn: Callable[[Sequence[StatT]], float],
    *,
    confidence_level: float = 0.95,
    resamples: int = 10_000,
    method: BootstrapMethod = "cluster_bootstrap",
    seed: int = 42,
    low_power_threshold: int = 20,
) -> ConfidenceInterval:
    """Compute a non-parametric document/query-level cluster block bootstrap CI.

    Resamples whole independent clusters with replacement and evaluates
    ``statistic_fn`` on each resampled cluster pool. When ``len(cluster_items) <
    low_power_threshold`` (default ``20``), forces ``low_power=True`` and
    automatically disables BCa bootstrap, falling back to percentile intervals.

    Parameters
    ----------
    cluster_items : Sequence of StatT
        Independent cluster observations or sufficient statistics.
    statistic_fn : Callable[[Sequence[StatT]], float]
        Functional mapping a sequence of cluster items to a scalar statistic.
    confidence_level : float, default 0.95
        Nominal two-sided confidence level in ``(0, 1)``.
    resamples : int, default 10000
        Number of bootstrap replicates :math:`B`.
    method : {"cluster_bootstrap", "bca_bootstrap", "paired_bootstrap"}, default "cluster_bootstrap"
        Requested bootstrap interval method. Downgraded from ``"bca_bootstrap"``
        when ``N < low_power_threshold``.
    seed : int, default 42
        Random seed for deterministic resampling.
    low_power_threshold : int, default 20
        Minimum cluster count required for full statistical power and BCa.

    Returns
    -------
    ConfidenceInterval
        Immutable confidence interval with ``low_power`` guardrail flag.
    """
    if not (0.0 < confidence_level < 1.0):
        raise ValueError(
            f"confidence_level must lie strictly in (0, 1), got {confidence_level}"
        )
    n_clusters = len(cluster_items)
    is_low_power = n_clusters < low_power_threshold
    effective_method: BootstrapMethod = method
    if is_low_power and method == "bca_bootstrap":
        effective_method = "cluster_bootstrap"

    if n_clusters == 0:
        return ConfidenceInterval(
            lower=0.0,
            upper=0.0,
            confidence_level=confidence_level,
            method=effective_method,
            resamples=0,
            low_power=True,
        )

    observed = float(statistic_fn(cluster_items))
    if n_clusters == 1:
        rounded = round(observed, 6)
        return ConfidenceInterval(
            lower=rounded,
            upper=rounded,
            confidence_level=confidence_level,
            method=effective_method,
            resamples=max(1, int(resamples)),
            low_power=True,
        )

    n_boot = max(1, int(resamples))
    rng = np.random.default_rng(seed)
    boot_vals = np.empty(n_boot, dtype=np.float64)
    for b_idx in range(n_boot):
        indices = rng.integers(0, n_clusters, size=n_clusters)
        sample = [cluster_items[int(idx)] for idx in indices]
        boot_vals[b_idx] = float(statistic_fn(sample))

    gamma = 1.0 - confidence_level
    q_low = gamma / 2.0
    q_high = 1.0 - gamma / 2.0

    if effective_method == "bca_bootstrap":
        prop_less = float(
            np.mean(boot_vals < observed) + 0.5 * np.mean(boot_vals == observed)
        )
        prop_less = max(
            1.0 / (2.0 * n_boot), min(1.0 - 1.0 / (2.0 * n_boot), prop_less)
        )
        z0 = float(stats.norm.ppf(prop_less))

        jack = np.empty(n_clusters, dtype=np.float64)
        for leave_idx in range(n_clusters):
            loo = [cluster_items[idx] for idx in range(n_clusters) if idx != leave_idx]
            jack[leave_idx] = float(statistic_fn(loo))
        jack_mean = float(np.mean(jack))
        diffs = jack_mean - jack
        denom = 6.0 * (float(np.sum(diffs**2)) ** 1.5)
        accel = float(np.sum(diffs**3)) / denom if denom > 1e-15 else 0.0

        z_alpha_low = float(stats.norm.ppf(q_low))
        z_alpha_high = float(stats.norm.ppf(q_high))

        def _bca_quantile(z_alpha: float) -> float:
            """Compute bias-corrected and accelerated BCa quantile probability."""
            num = z0 + z_alpha
            den = 1.0 - accel * num
            if abs(den) < 1e-12:
                return float(stats.norm.cdf(z0 + z_alpha))
            return float(stats.norm.cdf(z0 + num / den))

        adj_low = max(0.0, min(1.0, _bca_quantile(z_alpha_low)))
        adj_high = max(0.0, min(1.0, _bca_quantile(z_alpha_high)))
        if adj_low > adj_high:
            adj_low, adj_high = adj_high, adj_low
        lower = float(np.quantile(boot_vals, adj_low))
        upper = float(np.quantile(boot_vals, adj_high))
    else:
        lower = float(np.quantile(boot_vals, q_low))
        upper = float(np.quantile(boot_vals, q_high))

    return ConfidenceInterval(
        lower=round(lower, 6),
        upper=round(upper, 6),
        confidence_level=confidence_level,
        method=effective_method,
        resamples=n_boot,
        low_power=is_low_power,
    )


def compute_paired_cluster_randomization[StatT](
    baseline_clusters: Sequence[StatT],
    candidate_clusters: Sequence[StatT],
    statistic_fn: Callable[[Sequence[StatT]], float],
    *,
    permutations: int = 10_000,
    seed: int = 42,
    exact_max_clusters: int = 12,
    low_power_threshold: int = 20,
) -> RandomizationTestResult:
    """Compute paired cluster-level sign-flip randomization p-value (Yeh, 2000).

    For each independent cluster :math:`d`, a random sign flip swaps
    ``(baseline_d, candidate_d) <-> (candidate_d, baseline_d)`` and re-evaluates
    the pooled statistic difference :math:`M(\\text{candidate}') - M(\\text{baseline}')`.

    Parameters
    ----------
    baseline_clusters : Sequence of StatT
        Baseline cluster observations aligned 1-to-1 with ``candidate_clusters``.
    candidate_clusters : Sequence of StatT
        Candidate cluster observations aligned 1-to-1 with ``baseline_clusters``.
    statistic_fn : Callable[[Sequence[StatT]], float]
        Pooled statistic evaluator over cluster items.
    permutations : int, default 10000
        Number of Monte Carlo permutations when ``N > exact_max_clusters``.
    seed : int, default 42
        Random seed for Monte Carlo sign-flip sampling.
    exact_max_clusters : int, default 12
        Maximum cluster count for exact :math:`2^N` enumeration.
    low_power_threshold : int, default 20
        Minimum cluster count required for full statistical power.

    Returns
    -------
    RandomizationTestResult
        Observed delta, two-sided p-value, exactness flag, and power note.
    """
    if len(baseline_clusters) != len(candidate_clusters):
        raise ValueError(
            "Paired randomization requires identical cluster lengths: "
            f"{len(baseline_clusters)} != {len(candidate_clusters)}"
        )
    n_clusters = len(baseline_clusters)
    if n_clusters == 0:
        return RandomizationTestResult(
            observed_delta=0.0,
            p_value=1.0,
            exact=True,
            permutations=0,
            n_clusters=0,
            min_achievable_p_value=1.0,
            low_power=True,
            note="Empty cluster series.",
        )

    obs_delta = float(statistic_fn(candidate_clusters)) - float(
        statistic_fn(baseline_clusters)
    )
    abs_obs = abs(obs_delta)
    min_p = float(2.0 ** (1 - n_clusters))
    low_power = n_clusters < low_power_threshold

    if n_clusters <= exact_max_clusters:
        total_perms = 1 << n_clusters
        extreme = 0
        for signs in itertools.product((False, True), repeat=n_clusters):
            perm_base = [
                candidate_clusters[idx] if flip else baseline_clusters[idx]
                for idx, flip in enumerate(signs)
            ]
            perm_cand = [
                baseline_clusters[idx] if flip else candidate_clusters[idx]
                for idx, flip in enumerate(signs)
            ]
            perm_delta = float(statistic_fn(perm_cand)) - float(statistic_fn(perm_base))
            if abs(perm_delta) >= abs_obs - 1e-12:
                extreme += 1
        p_value = float(extreme) / float(total_perms)
        exact = True
        used_perms = total_perms
    else:
        rng = np.random.default_rng(seed)
        used_perms = max(1, int(permutations))
        extreme = 0
        for _ in range(used_perms):
            flips = rng.integers(0, 2, size=n_clusters, dtype=np.int8)
            perm_base = [
                candidate_clusters[idx] if int(flips[idx]) else baseline_clusters[idx]
                for idx in range(n_clusters)
            ]
            perm_cand = [
                baseline_clusters[idx] if int(flips[idx]) else candidate_clusters[idx]
                for idx in range(n_clusters)
            ]
            perm_delta = float(statistic_fn(perm_cand)) - float(statistic_fn(perm_base))
            if abs(perm_delta) >= abs_obs - 1e-12:
                extreme += 1
        p_value = float(1 + extreme) / float(used_perms + 1)
        exact = False

    note = ""
    if n_clusters <= 5:
        note = (
            f"Low-power guardrail active (N={n_clusters} <= 5): minimum two-sided "
            f"exact sign-flip p-value is 2^(1-{n_clusters}) = {min_p:.4f} > 0.05."
        )
    elif low_power:
        note = (
            f"Low-power guardrail active (N={n_clusters} < {low_power_threshold}): "
            f"BCa bootstrap disabled; minimum exact sign-flip p-value is {min_p:.6f}."
        )

    return RandomizationTestResult(
        observed_delta=round(obs_delta, 6),
        p_value=round(max(0.0, min(1.0, p_value)), 8),
        exact=exact,
        permutations=used_perms,
        n_clusters=n_clusters,
        min_achievable_p_value=round(min_p, 8),
        low_power=low_power,
        note=note,
    )


def aggregate_multi_seed_runs(
    reports: Sequence[EvaluationReport],
) -> MultiSeedReportSummary:
    """Aggregate :math:`k \\ge 1` stochastic seed reports into mean, SD, and cache stats.

    Parameters
    ----------
    reports : Sequence of EvaluationReport
        Evaluation reports produced across independent random seeds on the same dataset.

    Returns
    -------
    MultiSeedReportSummary
        Per-metric mean/SD/min/max and prompt-cache cost breakdown.
    """
    if not reports:
        raise ValueError(
            "aggregate_multi_seed_runs requires at least one EvaluationReport."
        )

    dataset_id = reports[0].dataset_id
    run_ids = tuple(report.provenance.run_id for report in reports)
    k = len(reports)
    low_seed = k < 3

    grouped: dict[tuple[EvaluationDomain, str, str], list[MetricValue]] = {}
    for report in reports:
        seen_in_report: set[tuple[EvaluationDomain, str, str]] = set()
        for sl in report.slices:
            for metric in sl.metrics:
                key = (metric.domain, sl.slice_name, metric.name)
                if key in seen_in_report:
                    continue
                seen_in_report.add(key)
                grouped.setdefault(key, []).append(metric)

    metric_summaries: list[MultiSeedMetricSummary] = []
    for (domain, slice_name, name), values in sorted(
        grouped.items(), key=lambda entry: (entry[0][0].value, entry[0][1], entry[0][2])
    ):
        arr = np.asarray([float(m.value) for m in values], dtype=np.float64)
        mean_v = float(np.mean(arr))
        sd_v = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
        metric_summaries.append(
            MultiSeedMetricSummary(
                metric_name=name,
                domain=domain,
                slice_name=slice_name,
                seed_count=len(values),
                mean=round(mean_v, 6),
                std_dev=round(sd_v, 6),
                min_value=round(float(np.min(arr)), 6),
                max_value=round(float(np.max(arr)), 6),
                low_seed_count=len(values) < 3,
                higher_is_better=values[0].higher_is_better,
                unit=values[0].unit,
            )
        )

    walls = np.asarray(
        [float(r.cost_profile.wall_clock_seconds) for r in reports], dtype=np.float64
    )
    billed_prompts = np.asarray(
        [float(r.cost_profile.billed_prompt_tokens) for r in reports], dtype=np.float64
    )
    cached_prompts = np.asarray(
        [float(r.cost_profile.cached_prompt_tokens) for r in reports], dtype=np.float64
    )
    billed_completions = np.asarray(
        [float(r.cost_profile.billed_completion_tokens) for r in reports],
        dtype=np.float64,
    )
    cached_completions = np.asarray(
        [float(r.cost_profile.cached_completion_tokens) for r in reports],
        dtype=np.float64,
    )
    cache_hits = np.asarray(
        [float(r.cost_profile.cached_llm_hits) for r in reports], dtype=np.float64
    )
    billed_usd = np.asarray(
        [float(r.cost_profile.estimated_billed_cost_usd) for r in reports],
        dtype=np.float64,
    )
    total_usd = np.asarray(
        [float(r.cost_profile.estimated_total_cost_usd) for r in reports],
        dtype=np.float64,
    )
    total_prompts = billed_prompts + cached_prompts
    cache_ratios = np.where(total_prompts > 0.0, cached_prompts / total_prompts, 0.0)

    cost_summary = MultiSeedCostSummary(
        seed_count=k,
        mean_wall_clock_seconds=round(float(np.mean(walls)), 6),
        std_wall_clock_seconds=round(float(np.std(walls, ddof=1)) if k > 1 else 0.0, 6),
        mean_billed_prompt_tokens=round(float(np.mean(billed_prompts)), 2),
        mean_cached_prompt_tokens=round(float(np.mean(cached_prompts)), 2),
        mean_billed_completion_tokens=round(float(np.mean(billed_completions)), 2),
        mean_cached_completion_tokens=round(float(np.mean(cached_completions)), 2),
        mean_cached_llm_hits=round(float(np.mean(cache_hits)), 2),
        mean_cache_hit_ratio=round(float(np.mean(cache_ratios)), 6),
        mean_billed_cost_usd=round(float(np.mean(billed_usd)), 6),
        mean_total_cost_usd=round(float(np.mean(total_usd)), 6),
    )
    return MultiSeedReportSummary(
        dataset_id=dataset_id,
        run_ids=run_ids,
        seed_count=k,
        low_seed_count=low_seed,
        metrics=tuple(metric_summaries),
        cost_summary=cost_summary,
    )


class StatisticalComparisonEngine:
    """Publication-grade paired statistical comparison and cluster bootstrap engine.

    Enforces document/query-level cluster block bootstrapping, pooled sufficient
    statistics for corpus micro-metrics, :math:`N < 20` low-power guardrails
    (disabling BCa and noting :math:`p_{\\min} = 2^{1-N}`), Holm-Bonferroni
    multiple-hypothesis correction, and strict domain commensurability.

    Parameters
    ----------
    resamples : int, default 10000
        Number of bootstrap resamples and Monte Carlo randomization permutations.
    confidence_level : float, default 0.95
        Nominal two-sided confidence level for bootstrap CIs.
    alpha : float, default 0.05
        Family-wise significance threshold applied after Holm-Bonferroni correction.
    bootstrap_method : {"cluster_bootstrap", "bca_bootstrap", "paired_bootstrap"}, default "bca_bootstrap"
        Bootstrap CI method when ``N >= low_power_threshold`` (automatically
        downgraded to ``"cluster_bootstrap"`` when ``N < low_power_threshold``).
    seed : int, default 42
        Deterministic RNG seed.
    low_power_threshold : int, default 20
        Minimum independent cluster count required before declaring statistical winners.
    tie_tolerance : float, default 1e-12
        Magnitude threshold below which ``delta`` is treated as zero.
    """

    def __init__(
        self,
        *,
        resamples: int = 10_000,
        confidence_level: float = 0.95,
        alpha: float = 0.05,
        bootstrap_method: BootstrapMethod = "bca_bootstrap",
        seed: int = 42,
        low_power_threshold: int = 20,
        tie_tolerance: float = 1e-12,
    ) -> None:
        """Initialize the statistical comparison engine."""
        if not (0.0 < confidence_level < 1.0):
            raise ValueError(
                f"confidence_level must lie strictly in (0, 1), got {confidence_level}"
            )
        if not (0.0 < alpha < 1.0):
            raise ValueError(f"alpha must lie strictly in (0, 1), got {alpha}")
        self.resamples = max(1, int(resamples))
        self.confidence_level = float(confidence_level)
        self.alpha = float(alpha)
        self.bootstrap_method: BootstrapMethod = bootstrap_method
        self.seed = int(seed)
        self.low_power_threshold = max(2, int(low_power_threshold))
        self.tie_tolerance = float(tie_tolerance)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable engine fingerprint."""
        return {
            "class": type(self).__name__,
            "resamples": self.resamples,
            "confidence_level": self.confidence_level,
            "alpha": self.alpha,
            "bootstrap_method": self.bootstrap_method,
            "seed": self.seed,
            "low_power_threshold": self.low_power_threshold,
            "tie_tolerance": self.tie_tolerance,
        }

    def estimate_metric_ci(self, series: ClusterMetricSeries) -> MetricValue:
        """Compute point estimate and cluster block bootstrap CI for one series.

        Parameters
        ----------
        series : ClusterMetricSeries
            Cluster-indexed observations or sufficient statistics.

        Returns
        -------
        MetricValue
            Scalar metric carrying cluster bootstrap CI and ``low_power`` flag.
        """
        cluster_map = series.cluster_map()
        ordered_ids = sorted(cluster_map.keys())
        items = [cluster_map[cid] for cid in ordered_ids]
        stat_fn = lambda subset: _evaluate_pooled_statistic(series.stat_kind, subset)
        point = stat_fn(items)
        ci = compute_cluster_bootstrap_ci(
            items,
            stat_fn,
            confidence_level=self.confidence_level,
            resamples=self.resamples,
            method=self.bootstrap_method,
            seed=self.seed,
            low_power_threshold=self.low_power_threshold,
        )
        std_dev: float | None = None
        if series.stat_kind == "macro_mean" and len(items) > 1:
            std_dev = round(
                float(np.std(np.asarray(items, dtype=np.float64), ddof=1)), 6
            )
        return MetricValue(
            name=series.metric_name,
            domain=series.domain,
            value=round(point, 6),
            higher_is_better=series.higher_is_better,
            unit=series.unit,
            std_dev=std_dev,
            ci=ci,
            sample_size=len(items),
            low_power=ci.low_power,
        )

    @staticmethod
    def _validate_commensurable(
        baseline: ClusterMetricSeries,
        candidate: ClusterMetricSeries,
    ) -> None:
        """Raise :class:`ComparisonCommensurabilityError` on incompatible series."""
        if baseline.domain != candidate.domain:
            raise ComparisonCommensurabilityError(
                f"Incommensurable domains: '{baseline.domain.value}' ({baseline.metric_name}) "
                f"vs. '{candidate.domain.value}' ({candidate.metric_name})."
            )
        if baseline.metric_name != candidate.metric_name:
            raise ComparisonCommensurabilityError(
                f"Incommensurable metric names: '{baseline.metric_name}' vs. '{candidate.metric_name}'."
            )
        if baseline.unit != candidate.unit:
            raise ComparisonCommensurabilityError(
                f"Incommensurable units for '{baseline.metric_name}': "
                f"'{baseline.unit}' vs. '{candidate.unit}'."
            )
        if baseline.higher_is_better != candidate.higher_is_better:
            raise ComparisonCommensurabilityError(
                f"Incommensurable directionality for '{baseline.metric_name}'."
            )
        if baseline.stat_kind != candidate.stat_kind:
            raise ComparisonCommensurabilityError(
                f"Incommensurable aggregation kind for '{baseline.metric_name}': "
                f"'{baseline.stat_kind}' vs. '{candidate.stat_kind}'."
            )

    def compare_cluster_series(
        self,
        baseline_family: Sequence[ClusterMetricSeries],
        candidate_family: Sequence[ClusterMetricSeries],
        *,
        baseline_run_id: str,
        candidate_run_id: str,
        dataset_id: str,
        axis: str = "method",
        baseline_cost: CostLatencyProfile | None = None,
        candidate_cost: CostLatencyProfile | None = None,
        comparison_id: str | None = None,
    ) -> EvaluationComparison:
        """Compare paired metric families with cluster bootstrap CIs and Holm-Bonferroni control.

        Parameters
        ----------
        baseline_family : Sequence of ClusterMetricSeries
            Baseline metric series across one or more commensurable metrics.
        candidate_family : Sequence of ClusterMetricSeries
            Candidate metric series paired 1-to-1 with ``baseline_family``.
        baseline_run_id : str
            Baseline run identifier.
        candidate_run_id : str
            Candidate run identifier.
        dataset_id : str
            Shared benchmark dataset identifier.
        axis : str, default "method"
            Experimental axis varied between baseline and candidate.
        baseline_cost : CostLatencyProfile or None, optional
            Optional baseline compute/cost profile.
        candidate_cost : CostLatencyProfile or None, optional
            Optional candidate compute/cost profile.
        comparison_id : str or None, optional
            Optional deterministic comparison identifier.

        Returns
        -------
        EvaluationComparison
            Paired metric deltas with cluster bootstrap CIs, raw & adjusted p-values,
            effect sizes, and low-power guarded winner verdicts.
        """
        if len(baseline_family) != len(candidate_family):
            raise ComparisonCommensurabilityError(
                "Baseline and candidate families must have equal length: "
                f"{len(baseline_family)} != {len(candidate_family)}."
            )
        if not baseline_family:
            raise ValueError(
                "compare_cluster_series requires at least one metric pair."
            )

        raw_records: list[dict[str, Any]] = []
        raw_p_values: list[float] = []
        notes: list[str] = []

        for idx, (base_series, cand_series) in enumerate(
            zip(baseline_family, candidate_family, strict=True)
        ):
            self._validate_commensurable(base_series, cand_series)
            base_items, cand_items, _ordered_ids = _aligned_cluster_items(
                base_series, cand_series
            )
            n_clusters = len(base_items)
            stat_kind = base_series.stat_kind
            stat_fn = lambda subset, sk=stat_kind: _evaluate_pooled_statistic(
                sk, subset
            )

            base_val = stat_fn(base_items)
            cand_val = stat_fn(cand_items)
            obs_delta = cand_val - base_val

            paired_items = list(zip(base_items, cand_items, strict=True))
            delta_fn = lambda pairs, fn=stat_fn: (
                fn([p[1] for p in pairs]) - fn([p[0] for p in pairs])
            )
            ci = compute_cluster_bootstrap_ci(
                paired_items,
                delta_fn,
                confidence_level=self.confidence_level,
                resamples=self.resamples,
                method=self.bootstrap_method,
                seed=self.seed + idx,
                low_power_threshold=self.low_power_threshold,
            )
            rand = compute_paired_cluster_randomization(
                base_items,
                cand_items,
                stat_fn,
                permutations=self.resamples,
                seed=self.seed + idx,
                low_power_threshold=self.low_power_threshold,
            )
            if rand.note:
                notes.append(f"{base_series.metric_name}: {rand.note}")

            effect_size: float | None = None
            if n_clusters > 1:
                per_cluster_deltas = np.asarray(
                    [
                        stat_fn([cand_items[i]]) - stat_fn([base_items[i]])
                        for i in range(n_clusters)
                    ],
                    dtype=np.float64,
                )
                sd_delta = float(np.std(per_cluster_deltas, ddof=1))
                if sd_delta > 1e-12:
                    effect_size = round(
                        float(np.mean(per_cluster_deltas)) / sd_delta, 6
                    )
                else:
                    effect_size = 0.0

            raw_p_values.append(rand.p_value)
            raw_records.append(
                {
                    "series": base_series,
                    "base_val": round(base_val, 6),
                    "cand_val": round(cand_val, 6),
                    "delta": round(obs_delta, 6),
                    "ci": ci,
                    "p_value": rand.p_value,
                    "effect_size": effect_size,
                    "low_power": bool(ci.low_power or rand.low_power),
                }
            )

        adjusted_ps = holm_bonferroni(raw_p_values)
        deltas: list[PairedMetricDelta] = []
        for rec, adj_p in zip(raw_records, adjusted_ps, strict=True):
            series = rec["series"]
            delta_val = float(rec["delta"])
            is_low_power = bool(rec["low_power"])
            winner: Literal[
                "baseline",
                "candidate",
                "tie",
                "inconclusive (n.s.)",
                "inconclusive (low_power)",
            ]
            if is_low_power:
                winner = "inconclusive (low_power)"
            elif abs(delta_val) <= self.tie_tolerance:
                winner = "inconclusive (n.s.)"
            elif adj_p < self.alpha:
                if series.higher_is_better:
                    winner = "candidate" if delta_val > 0.0 else "baseline"
                else:
                    winner = "candidate" if delta_val < 0.0 else "baseline"
            else:
                winner = "inconclusive (n.s.)"

            deltas.append(
                PairedMetricDelta(
                    metric_name=series.metric_name,
                    domain=series.domain,
                    baseline_value=float(rec["base_val"]),
                    candidate_value=float(rec["cand_val"]),
                    delta=delta_val,
                    higher_is_better=series.higher_is_better,
                    ci=rec["ci"],
                    p_value=float(rec["p_value"]),
                    adjusted_p_value=float(adj_p),
                    effect_size=rec["effect_size"],
                    commensurable_domain=True,
                    low_power=is_low_power,
                    winner=winner,
                )
            )

        resolved_id = (
            comparison_id
            or f"statcmp-{baseline_run_id}-vs-{candidate_run_id}-{uuid4().hex[:6]}"
        )
        base_summary = (
            f"Cluster-paired comparison across {len(deltas)} metric(s) "
            f"(axis='{axis}', Holm-Bonferroni alpha={self.alpha})."
        )
        if notes:
            base_summary = f"{base_summary} {' '.join(sorted(set(notes)))}"

        return EvaluationComparison(
            comparison_id=resolved_id,
            baseline_run_id=baseline_run_id,
            candidate_run_id=candidate_run_id,
            dataset_id=dataset_id,
            axis=axis,
            deltas=tuple(deltas),
            baseline_cost=baseline_cost,
            candidate_cost=candidate_cost,
            summary=base_summary,
        )

    @staticmethod
    def aggregate_multi_seed(
        reports: Sequence[EvaluationReport],
    ) -> MultiSeedReportSummary:
        """Aggregate multi-seed evaluation reports into mean, SD, and cache summary."""
        return aggregate_multi_seed_runs(reports)

    def run_mcnemar(
        self,
        baseline_correct: Sequence[bool | int],
        candidate_correct: Sequence[bool | int],
    ) -> McNemarTestResult:
        """Run McNemar's test using this engine's significance threshold ``alpha``."""
        return mcnemar_test(
            baseline_correct,
            candidate_correct,
            alpha=self.alpha,
        )


__all__ = [
    "BootstrapMethod",
    "CalibrationClusterStats",
    "ClusterMetricSeries",
    "ConfusionClusterStats",
    "McNemarTestResult",
    "MultiSeedCostSummary",
    "MultiSeedMetricSummary",
    "MultiSeedReportSummary",
    "PRFClusterStats",
    "RandomizationTestResult",
    "RatioClusterStats",
    "StatKind",
    "StatisticalComparisonEngine",
    "aggregate_multi_seed_runs",
    "compute_cluster_bootstrap_ci",
    "compute_paired_cluster_randomization",
    "holm_bonferroni",
    "mcnemar_test",
]
