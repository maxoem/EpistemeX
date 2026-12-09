"""Conformal cascade coverage, Mondrian stratum, efficiency, and IPW bias evaluator.

Implements ``WP-4A`` (``ISSUE-130`` Phase A) for active Stage 2–7 split and
Mondrian conformal prediction cascades hydrated into :class:`CascadeView` from
persisted :class:`ConformalDecisionRecord` logs and ``RunManifest.decision_metrics``.

References
----------
.. [1] Angelopoulos, A. N., & Bates, S. (2023). Conformal Prediction: A Gentle
   Introduction. *Foundations and Trends in Machine Learning*, 16(4), 494–591.
.. [2] Clopper, C. J., & Pearson, E. S. (1934). The use of confidence or fiducial
   limits illustrated in the case of the binomial. *Biometrika*, 26(4), 404–413.
.. [3] Vovk, V., Gammerman, A., & Shafer, G. (2005). *Algorithmic Learning in a
   Random World*. Springer.
.. [4] Vovk, V. (2012). Conditional validity of inductive conformal predictors.
   *Machine Learning*, 92(2–3), 349–376.
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from episteme_contracts.evaluation import (
    AlignmentStatus,
    ConfidenceInterval,
    ConformalDecisionRecord,
    ConfusionMatrixResult,
    EvaluationDomain,
    EvaluationErrorBucket,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
    MondrianStratumCoverage,
    ReasoningFaithfulnessMatrix,
    UncensoredCascadeItem,
    UncensoredCascadeReference,
)
from episteme_contracts.protocols.evaluation import CascadeView
from scipy import stats

from episteme_eval.evaluators._metrics import (
    evaluator_fp,
    make_metric,
    match_cascade_records,
)
from episteme_eval.evaluators.confusion import (
    ClassificationRecord,
    compute_confusion_matrix_result,
    compute_reasoning_faithfulness_matrix,
)

_TRIAGE_LABELS: tuple[str, ...] = ("fast_exit", "escalate_to_system2")
_HUME_ROUTER_LABELS: tuple[str, ...] = (
    "FORMAL_CASCADE",
    "EMPIRICAL_WORLD",
    "BRIDGE_SYNTHESIS",
    "DQBAF_ONLY",
)


class CalibrationLeakageError(ValueError):
    """Raised when calibration and test splits share overlapping documents or topics."""


@dataclass(frozen=True, slots=True)
class EvaluatedCascadePair:
    """Resolved pair joining one :class:`ConformalDecisionRecord` with oracle truth.

    Attributes
    ----------
    record : ConformalDecisionRecord
        Persisted System-1/2 conformal triage record from ``CascadeView``.
    reference : UncensoredCascadeItem
        100%-Oracle or 100%-System-2 ground-truth observation.
    document_id : str
        Resolved document/cluster identifier used for cluster resampling and
        1-item-per-document subsampling.
    language : str or None
        Normalized lowercase language stratum code, if present.
    task_id : str
        Resolved Mondrian task identifier.
    phase_key : str
        Resolved pipeline phase key.
    miscovered : int
        ``1`` when ``reference.true_label not in record.prediction_set``, else ``0``.
    observed_in_production : bool
        ``True`` when the item reached System-2 (escalated or stochastically audited).
    has_explicit_doc_id : bool, default True
        ``True`` when either the record or oracle item carried an explicit
        ``document_id`` (``False`` indicates item-level cluster fallback).
    """

    record: ConformalDecisionRecord
    reference: UncensoredCascadeItem
    document_id: str
    language: str | None
    task_id: str
    phase_key: str
    miscovered: int
    observed_in_production: bool
    has_explicit_doc_id: bool = True


def compute_clopper_pearson_ci(
    failures: int,
    trials: int,
    *,
    confidence_level: float = 0.95,
    low_power_threshold: int = 20,
) -> ConfidenceInterval:
    """Compute exact finite-sample Clopper-Pearson binomial confidence bounds.

    Intended strictly for independent Bernoulli units (such as a 1-item-per-document
    subsample or document-level miscoverage indicators), never correlated intra-document
    item pools (Clopper & Pearson, 1934).

    Parameters
    ----------
    failures : int
        Number of observed miscoverage events :math:`k \\in [0, m]`.
    trials : int
        Number of independent evaluation units :math:`m \\ge 0`.
    confidence_level : float, default 0.95
        Nominal two-sided confidence level :math:`1 - \\gamma \\in (0, 1)`.
    low_power_threshold : int, default 20
        Minimum unit count below which ``low_power`` is flagged ``True``.

    Returns
    -------
    ConfidenceInterval
        Immutable exact Clopper-Pearson interval with ``method="clopper_pearson"``.
    """
    if not (0.0 < confidence_level < 1.0):
        raise ValueError(
            f"confidence_level must lie strictly in (0, 1), got {confidence_level}"
        )
    if trials <= 0:
        return ConfidenceInterval(
            lower=0.0,
            upper=1.0,
            confidence_level=confidence_level,
            method="clopper_pearson",
            resamples=0,
            low_power=True,
        )

    k = max(0, min(int(failures), int(trials)))
    m = int(trials)
    gamma = 1.0 - confidence_level
    lower = 0.0 if k == 0 else float(stats.beta.ppf(gamma / 2.0, k, m - k + 1))
    upper = 1.0 if k == m else float(stats.beta.ppf(1.0 - gamma / 2.0, k + 1, m - k))
    return ConfidenceInterval(
        lower=round(max(0.0, min(1.0, lower)), 6),
        upper=round(max(0.0, min(1.0, upper)), 6),
        confidence_level=confidence_level,
        method="clopper_pearson",
        resamples=0,
        low_power=(m < low_power_threshold),
    )


def compute_document_cluster_bootstrap_ci(
    cluster_errors: Sequence[tuple[int, int]],
    *,
    confidence_level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 42,
    low_power_threshold: int = 20,
) -> ConfidenceInterval:
    """Compute document-cluster block bootstrap CI via pooled sufficient statistics.

    Resamples whole document clusters with replacement and evaluates the pooled
    ratio estimator :math:`\\hat{R}^{(b)} = \\sum_j k_{c_{b,j}} / \\sum_j m_{c_{b,j}}`,
    preserving arbitrary intra-document correlation across item decisions.

    Parameters
    ----------
    cluster_errors : Sequence of tuple of (int, int)
        Ordered ``(miscoverage_count, item_count)`` sufficient statistics per
        distinct document cluster.
    confidence_level : float, default 0.95
        Nominal two-sided confidence level in ``(0, 1)``.
    resamples : int, default 10000
        Number of deterministic bootstrap replicates.
    seed : int, default 42
        Seed for ``numpy.random.default_rng``.
    low_power_threshold : int, default 20
        Minimum document-cluster count below which ``low_power`` is flagged ``True``.

    Returns
    -------
    ConfidenceInterval
        Immutable cluster-bootstrap interval with ``method="cluster_bootstrap"``.
    """
    if not (0.0 < confidence_level < 1.0):
        raise ValueError(
            f"confidence_level must lie strictly in (0, 1), got {confidence_level}"
        )
    num_clusters = len(cluster_errors)
    if num_clusters == 0:
        return ConfidenceInterval(
            lower=0.0,
            upper=1.0,
            confidence_level=confidence_level,
            method="cluster_bootstrap",
            resamples=0,
            low_power=True,
        )

    errs = np.asarray([c[0] for c in cluster_errors], dtype=np.float64)
    cnts = np.asarray([c[1] for c in cluster_errors], dtype=np.float64)
    if num_clusters == 1:
        point = float(errs[0] / cnts[0]) if cnts[0] > 0.0 else 0.0
        rounded = round(max(0.0, min(1.0, point)), 6)
        return ConfidenceInterval(
            lower=rounded,
            upper=rounded,
            confidence_level=confidence_level,
            method="cluster_bootstrap",
            resamples=resamples,
            low_power=True,
        )

    rng = np.random.default_rng(seed)
    n_resamples = max(1, int(resamples))
    chunk_size = 2000
    rates = np.empty(n_resamples, dtype=np.float64)
    offset = 0
    while offset < n_resamples:
        batch = min(chunk_size, n_resamples - offset)
        idx = rng.integers(0, num_clusters, size=(batch, num_clusters))
        num = errs[idx].sum(axis=1)
        den = cnts[idx].sum(axis=1)
        rates[offset : offset + batch] = np.where(den > 0.0, num / den, 0.0)
        offset += batch

    gamma = 1.0 - confidence_level
    lower = float(np.quantile(rates, gamma / 2.0))
    upper = float(np.quantile(rates, 1.0 - gamma / 2.0))
    return ConfidenceInterval(
        lower=round(max(0.0, min(1.0, lower)), 6),
        upper=round(max(0.0, min(1.0, upper)), 6),
        confidence_level=confidence_level,
        method="cluster_bootstrap",
        resamples=n_resamples,
        low_power=(num_clusters < low_power_threshold),
    )


def select_one_per_document_subsample(
    pairs: Sequence[EvaluatedCascadePair],
    *,
    seed: int = 42,
) -> list[EvaluatedCascadePair]:
    """Select an order-invariant, independent 1-item-per-document subsample.

    Within each document cluster, selects the single item minimizing the
    deterministic SHA-256 digest of ``(seed, document_id, item_id, record_id)``.

    Parameters
    ----------
    pairs : Sequence of EvaluatedCascadePair
        Evaluated cascade decision pairs.
    seed : int, default 42
        Deterministic tie-breaking/selection seed.

    Returns
    -------
    list of EvaluatedCascadePair
        One representative item per distinct ``document_id``, sorted by ``document_id``.
    """
    by_doc: dict[str, list[EvaluatedCascadePair]] = defaultdict(list)
    for pair in pairs:
        by_doc[pair.document_id].append(pair)

    selected: list[EvaluatedCascadePair] = []
    for doc_id in sorted(by_doc):
        candidates = by_doc[doc_id]
        chosen = min(
            candidates,
            key=lambda p: hashlib.sha256(
                f"{seed}:{doc_id}:{p.record.item_id}:{p.record.record_id}".encode()
            ).hexdigest(),
        )
        selected.append(chosen)
    return selected


def compute_calibration_beta_summary(
    n_cal: int,
    alpha: float,
) -> dict[str, Any]:
    """Compute conditional-on-:math:`D_{\\text{cal}}` Beta calibration variance summary.

    In split conformal prediction, conditional on a calibration split of size
    :math:`n_{\\text{cal}}`, coverage follows
    :math:`\\text{Beta}(n_{\\text{cal}} + 1 - \\ell, \\ell)` with
    :math:`\\ell = \\lfloor (n_{\\text{cal}} + 1)\\alpha \\rfloor`
    (Vovk, 2012; Angelopoulos & Bates, 2023).

    Parameters
    ----------
    n_cal : int
        Calibration set size :math:`n_{\\text{cal}}`.
    alpha : float
        Target miscoverage level :math:`\\alpha \\in (0, 1)`.

    Returns
    -------
    dict of str to Any
        Dictionary with Beta parameters, expected conditional miscoverage,
        calibration-set standard deviation, and 95th-percentile conditional miscoverage.
    """
    n_safe = max(0, int(n_cal))
    ell = math.floor((n_safe + 1) * float(alpha))
    if n_safe == 0 or ell <= 0:
        return {
            "n_cal": n_safe,
            "alpha": round(float(alpha), 6),
            "ell": 0,
            "beta_a": n_safe + 1,
            "beta_b": 0,
            "expected_miscoverage": 0.0,
            "miscoverage_std_dev": 0.0,
            "upper_95_conditional_miscoverage": 0.0,
        }
    if ell >= n_safe + 1:
        return {
            "n_cal": n_safe,
            "alpha": round(float(alpha), 6),
            "ell": ell,
            "beta_a": 0,
            "beta_b": n_safe + 1,
            "expected_miscoverage": 1.0,
            "miscoverage_std_dev": 0.0,
            "upper_95_conditional_miscoverage": 1.0,
        }
    beta_a = n_safe + 1 - ell
    beta_b = ell
    total = float(beta_a + beta_b)
    exp_misc = float(beta_b) / total
    std_dev = math.sqrt(
        (float(beta_a) * float(beta_b)) / (total * total * (total + 1.0))
    )
    upper_95 = float(stats.beta.ppf(0.95, beta_b, beta_a))
    return {
        "n_cal": n_safe,
        "alpha": round(float(alpha), 6),
        "ell": ell,
        "beta_a": beta_a,
        "beta_b": beta_b,
        "expected_miscoverage": round(exp_misc, 6),
        "miscoverage_std_dev": round(std_dev, 6),
        "upper_95_conditional_miscoverage": round(upper_95, 6),
    }


def compute_ipw_miscoverage(
    pairs: Sequence[EvaluatedCascadePair],
) -> tuple[float, float, float, int]:
    """Compute Horvitz-Thompson IPW, Hajek IPW, and escalated-only miscoverage rates.

    Parameters
    ----------
    pairs : Sequence of EvaluatedCascadePair
        Evaluated uncensored cascade pairs.

    Returns
    -------
    tuple of (float, float, float, int)
        ``(ht_ipw, hajek_ipw, escalated_only_rate, observed_count)``.
    """
    n = len(pairs)
    if n == 0:
        return 0.0, 0.0, 0.0, 0

    weighted_err_sum = 0.0
    weight_sum = 0.0
    obs_err_sum = 0
    obs_count = 0

    for pair in pairs:
        if not pair.observed_in_production:
            continue
        obs_count += 1
        obs_err_sum += pair.miscovered
        propensity = max(float(pair.record.propensity_score), 1e-12)
        w = 1.0 / propensity
        weight_sum += w
        weighted_err_sum += w * float(pair.miscovered)

    ht_ipw = weighted_err_sum / float(n)
    hajek_ipw = (weighted_err_sum / weight_sum) if weight_sum > 0.0 else 0.0
    escalated_only = (float(obs_err_sum) / float(obs_count)) if obs_count > 0 else 0.0
    return ht_ipw, hajek_ipw, escalated_only, obs_count


def _cluster_sufficient_stats(
    pairs: Sequence[EvaluatedCascadePair],
) -> list[tuple[int, int]]:
    """Aggregate deterministic ``(miscoverages, item_count)`` pairs per document."""
    by_doc: dict[str, list[int]] = defaultdict(list)
    for pair in pairs:
        by_doc[pair.document_id].append(pair.miscovered)
    return [(sum(by_doc[doc_id]), len(by_doc[doc_id])) for doc_id in sorted(by_doc)]


def _match_records_to_reference(
    records: Sequence[ConformalDecisionRecord],
    reference: UncensoredCascadeReference,
    *,
    stage_key: str | None = None,
) -> tuple[list[EvaluatedCascadePair], int, int]:
    """Deterministically match persisted cascade records to uncensored oracle items."""
    matched, unmatched_recs, unmatched_refs = match_cascade_records(
        records, reference, stage_key=stage_key
    )
    pairs: list[EvaluatedCascadePair] = []
    for rec, ref_item in matched:
        explicit_doc = rec.document_id or ref_item.document_id
        doc_id = explicit_doc or f"__item__:{rec.phase_key}:{rec.item_id}"
        raw_lang = rec.language or ref_item.language
        norm_lang = raw_lang.strip().lower() if raw_lang else None
        task_id = rec.task_id or ref_item.task_id or rec.phase_key
        phase_key = rec.phase_key or ref_item.phase_key or task_id
        miscovered = 0 if ref_item.true_label in rec.prediction_set else 1
        observed = bool(rec.escalated_to_system2 or rec.audited)
        pairs.append(
            EvaluatedCascadePair(
                record=rec,
                reference=ref_item,
                document_id=doc_id,
                language=norm_lang,
                task_id=task_id,
                phase_key=phase_key,
                miscovered=miscovered,
                observed_in_production=observed,
                has_explicit_doc_id=(explicit_doc is not None),
            )
        )
    return pairs, len(unmatched_recs), len(unmatched_refs)


def _resolve_stratum_alpha(
    *,
    axis: Literal["language", "task", "task_language", "phase"],
    raw_keys: tuple[str, ...],
    reference: UncensoredCascadeReference,
    default_alpha: float,
) -> float:
    """Resolve target miscoverage :math:`\\alpha_g` for a Mondrian stratum."""
    for candidate in raw_keys:
        if candidate in reference.stratum_alphas:
            return float(reference.stratum_alphas[candidate])
    if axis in {"task", "phase", "task_language"}:
        for candidate in raw_keys:
            if candidate in reference.stage_alphas:
                return float(reference.stage_alphas[candidate])
    return float(default_alpha)


def _resolve_stratum_calibration_size(
    *,
    stratum_key: str,
    raw_keys: tuple[str, ...],
    reference: UncensoredCascadeReference,
) -> int | None:
    """Resolve optional calibration split size :math:`n_{\\text{cal}, g}` for a stratum."""
    for candidate in (stratum_key, *raw_keys):
        if candidate in reference.stratum_calibration_sizes:
            return int(reference.stratum_calibration_sizes[candidate])
    return None


class ConformalCascadeEvaluator:
    """Offline evaluator for Stage 2–7 split & Mondrian conformal cascades.

    Consumes :class:`CascadeView` (hydrated from persisted
    :class:`ConformalDecisionRecord` logs and ``RunManifest.decision_metrics``)
    paired against an :class:`UncensoredCascadeReference` holdout split.

    Computes:
    - Marginal uncensored empirical miscoverage :math:`\\hat{R}` vs. allocated
      :math:`\\alpha_k`, with document-cluster block bootstrap 95% CIs.
    - Independent 1-item-per-document and document-level miscoverage rates with
      exact finite-sample Clopper-Pearson binomial bounds.
    - Conditional-on-:math:`D_{\\text{cal}}` Beta calibration-variance reporting
      (Vovk, 2012; Angelopoulos & Bates, 2023).
    - Worst-stratum Mondrian coverage gap across language (``DE`` vs. ``EN``),
      task/relation, and joint strata guarded by :math:`n_g \\ge n_{\\min}`
      (flagging underpowered strata with ``low_power=True``).
    - Cascade efficiency profile (singleton fast-exit, ambiguous escalation,
      OOD empty-set, stochastic audit, and fast-exit false-accept rates).
    - Horvitz-Thompson IPW vs. uncensored estimation bias
      :math:`|\\hat{R}_{\\text{IPW}} - \\hat{R}_{\\text{uncensored}}|`.
    - Triage routing (``fast_exit`` vs. ``escalate_to_system2``), label prediction,
      and optional ``EpistemicNodeRouter`` confusion matrices + 2x2 faithfulness.

    Parameters
    ----------
    stage_key : str or None, optional
        Optional pipeline stage or task filter forwarded to
        ``CascadeView.conformal_records(stage_key=...)``.
    target_alpha : float or None, optional
        Optional significance level override; defaults to
        ``reference.stage_alphas[stage_key]`` or ``reference.target_alpha``.
    min_stratum_support : int, default 20
        Minimum item count :math:`n_{\\min}` required for a Mondrian stratum to
        enter ``worst_stratum_mondrian_coverage_gap`` without ``low_power=True``.
    min_cluster_count : int, default 20
        Minimum document cluster count :math:`N_{\\min}` below which cluster
        confidence intervals are marked ``low_power=True``.
    confidence_level : float, default 0.95
        Nominal confidence level for cluster bootstrap and Clopper-Pearson bounds.
    bootstrap_resamples : int, default 10000
        Number of deterministic document-cluster bootstrap replicates.
    bootstrap_seed : int, default 42
        Deterministic seed controlling cluster resampling and 1-per-doc selection.
    enforce_disjoint_splits : bool, default True
        When ``True``, raises :class:`CalibrationLeakageError` if test documents
        or topics overlap ``reference.calibration_document_ids`` or
        ``reference.calibration_topic_ids``.
    name : str or None, optional
        Optional custom evaluator name.
    """

    def __init__(
        self,
        *,
        stage_key: str | None = None,
        target_alpha: float | None = None,
        min_stratum_support: int = 20,
        min_cluster_count: int = 20,
        confidence_level: float = 0.95,
        bootstrap_resamples: int = 10_000,
        bootstrap_seed: int = 42,
        enforce_disjoint_splits: bool = True,
        name: str | None = None,
    ) -> None:
        """Initialize the conformal cascade evaluator."""
        if not (0.0 < confidence_level < 1.0):
            raise ValueError(
                f"confidence_level must lie strictly in (0, 1), got {confidence_level}"
            )
        if target_alpha is not None and not (0.0 < target_alpha < 1.0):
            raise ValueError(
                f"target_alpha must lie strictly in (0, 1), got {target_alpha}"
            )
        self.domain: EvaluationDomain = EvaluationDomain.VERIFICATION_CASCADE
        self.stage_key = stage_key
        self.target_alpha = target_alpha
        self.min_stratum_support = max(1, int(min_stratum_support))
        self.min_cluster_count = max(1, int(min_cluster_count))
        self.confidence_level = float(confidence_level)
        self.bootstrap_resamples = max(100, int(bootstrap_resamples))
        self.bootstrap_seed = int(bootstrap_seed)
        self.enforce_disjoint_splits = bool(enforce_disjoint_splits)
        self.name = name or (
            f"conformal_cascade_{stage_key}" if stage_key else "conformal_cascade"
        )

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "stage_key": self.stage_key,
            "target_alpha": self.target_alpha,
            "min_stratum_support": self.min_stratum_support,
            "min_cluster_count": self.min_cluster_count,
            "confidence_level": self.confidence_level,
            "bootstrap_resamples": self.bootstrap_resamples,
            "bootstrap_seed": self.bootstrap_seed,
            "enforce_disjoint_splits": self.enforce_disjoint_splits,
        }

    def _resolve_marginal_alpha(self, reference: UncensoredCascadeReference) -> float:
        """Resolve effective marginal significance target :math:`\\alpha`."""
        if self.target_alpha is not None:
            return float(self.target_alpha)
        if self.stage_key is not None and self.stage_key in reference.stage_alphas:
            return float(reference.stage_alphas[self.stage_key])
        return float(reference.target_alpha)

    def _check_split_disjointness(
        self,
        pairs: Sequence[EvaluatedCascadePair],
        reference: UncensoredCascadeReference,
    ) -> tuple[list[str], list[str], str]:
        """Verify document- and topic-disjointness between :math:`D_{\\text{cal}}` and test."""
        test_docs = {
            doc_id
            for p in pairs
            for doc_id in (p.record.document_id, p.reference.document_id)
            if doc_id is not None
        }
        test_topics = {
            p.reference.topic_id for p in pairs if p.reference.topic_id is not None
        }
        doc_overlap = sorted(
            str(d) for d in test_docs if d in reference.calibration_document_ids
        )
        topic_overlap = sorted(
            str(t) for t in test_topics if t in reference.calibration_topic_ids
        )
        if doc_overlap or topic_overlap:
            if self.enforce_disjoint_splits:
                raise CalibrationLeakageError(
                    "Calibration/test split leakage detected: "
                    f"overlapping_documents={doc_overlap[:5]} (count={len(doc_overlap)}), "
                    f"overlapping_topics={topic_overlap[:5]} (count={len(topic_overlap)}). "
                    "Conformal evaluation requires document- and topic-disjoint splits."
                )
            return doc_overlap, topic_overlap, "leakage_detected"

        doc_checked = bool(reference.calibration_document_ids) and bool(test_docs)
        topic_checked = bool(reference.calibration_topic_ids) and bool(test_topics)
        if doc_checked and topic_checked:
            status = "verified"
        elif doc_checked or topic_checked:
            status = "partially_verified"
        else:
            status = "unverified"
        return doc_overlap, topic_overlap, status

    def _compute_mondrian_strata(
        self,
        pairs: Sequence[EvaluatedCascadePair],
        reference: UncensoredCascadeReference,
        default_alpha: float,
    ) -> list[MondrianStratumCoverage]:
        """Compute per-stratum Mondrian coverage and CIs across language, task, and phase."""
        grouped: dict[
            tuple[Literal["language", "task", "task_language", "phase"], str],
            tuple[tuple[str, ...], list[EvaluatedCascadePair]],
        ] = {}

        def _add(
            axis: Literal["language", "task", "task_language", "phase"],
            stratum_key: str,
            alpha_keys: tuple[str, ...],
            pair: EvaluatedCascadePair,
        ) -> None:
            """Insert ``pair`` under the normalized ``(axis, stratum_key)`` bucket."""
            entry = grouped.get((axis, stratum_key))
            if entry is None:
                grouped[(axis, stratum_key)] = (alpha_keys, [pair])
            else:
                entry[1].append(pair)

        for pair in pairs:
            if pair.language is not None:
                _add(
                    "language",
                    f"lang={pair.language}",
                    (pair.language, f"lang={pair.language}"),
                    pair,
                )
            _add(
                "task",
                f"task={pair.task_id}",
                (
                    pair.task_id,
                    f"task={pair.task_id}",
                    pair.phase_key,
                    f"phase={pair.phase_key}",
                ),
                pair,
            )
            if pair.language is not None:
                _add(
                    "task_language",
                    f"task={pair.task_id}|lang={pair.language}",
                    (
                        f"{pair.task_id}|{pair.language}",
                        f"{pair.task_id}::{pair.language}",
                        f"task={pair.task_id}|lang={pair.language}",
                        f"{pair.phase_key}|{pair.language}",
                        f"{pair.phase_key}::{pair.language}",
                        pair.task_id,
                        pair.phase_key,
                        pair.language,
                    ),
                    pair,
                )
            if pair.phase_key and pair.phase_key != pair.task_id:
                _add(
                    "phase",
                    f"phase={pair.phase_key}",
                    (pair.phase_key, f"phase={pair.phase_key}"),
                    pair,
                )

        strata: list[MondrianStratumCoverage] = []
        for (axis, stratum_key), (alpha_keys, stratum_pairs) in sorted(
            grouped.items(), key=lambda item: (item[0][0], item[0][1])
        ):
            n_g = len(stratum_pairs)
            alpha_g = _resolve_stratum_alpha(
                axis=axis,
                raw_keys=alpha_keys,
                reference=reference,
                default_alpha=default_alpha,
            )
            n_cal_g = _resolve_stratum_calibration_size(
                stratum_key=stratum_key,
                raw_keys=alpha_keys,
                reference=reference,
            )
            cal_var_g = (
                compute_calibration_beta_summary(n_cal_g, alpha_g)
                if n_cal_g is not None
                else None
            )
            misc_g = sum(p.miscovered for p in stratum_pairs) / float(n_g)
            gap_g = max(0.0, misc_g - alpha_g)

            fast_exit_singletons = [
                p
                for p in stratum_pairs
                if len(p.record.prediction_set) == 1 and p.record.fast_exit
            ]
            fast_exit_rate = len(fast_exit_singletons) / float(n_g)
            false_accept_rate = (
                sum(p.miscovered for p in fast_exit_singletons)
                / float(len(fast_exit_singletons))
                if fast_exit_singletons
                else 0.0
            )

            stratum_missing_docs = any(not p.has_explicit_doc_id for p in stratum_pairs)
            cluster_stats = _cluster_sufficient_stats(stratum_pairs)
            doc_count = 0 if stratum_missing_docs else len(cluster_stats)
            cluster_ci = compute_document_cluster_bootstrap_ci(
                cluster_stats,
                confidence_level=self.confidence_level,
                resamples=self.bootstrap_resamples,
                seed=self.bootstrap_seed,
                low_power_threshold=self.min_cluster_count,
            )
            if stratum_missing_docs:
                cluster_ci = cluster_ci.model_copy(update={"low_power": True})
                cp_ci: ConfidenceInterval | None = None
            else:
                one_per_doc = select_one_per_document_subsample(
                    stratum_pairs, seed=self.bootstrap_seed
                )
                cp_ci = compute_clopper_pearson_ci(
                    sum(p.miscovered for p in one_per_doc),
                    len(one_per_doc),
                    confidence_level=self.confidence_level,
                    low_power_threshold=self.min_cluster_count,
                )
            is_low_power = (n_g < self.min_stratum_support) or stratum_missing_docs

            strata.append(
                MondrianStratumCoverage(
                    stratum_key=stratum_key,
                    axis=axis,
                    sample_size=n_g,
                    document_count=doc_count,
                    target_alpha=round(alpha_g, 6),
                    empirical_miscoverage=round(misc_g, 6),
                    coverage_gap=round(gap_g, 6),
                    singleton_fast_exit_rate=round(fast_exit_rate, 6),
                    false_accept_rate=round(false_accept_rate, 6),
                    cluster_ci=cluster_ci,
                    clopper_pearson_ci=cp_ci,
                    low_power=is_low_power,
                    calibration_variance=cal_var_g,
                )
            )
        return strata

    @staticmethod
    def _build_confusion_and_faithfulness(
        pairs: Sequence[EvaluatedCascadePair],
        reference: UncensoredCascadeReference,
    ) -> tuple[
        tuple[ConfusionMatrixResult, ...],
        tuple[ReasoningFaithfulnessMatrix, ...],
        ConfusionMatrixResult | None,
    ]:
        """Build triage, prediction, optional ``EpistemicNodeRouter``, and faithfulness matrices."""
        triage_records: list[ClassificationRecord] = []
        pred_records: list[ClassificationRecord] = []
        router_records: list[ClassificationRecord] = []

        has_custom_router = bool(reference.router_labels) or any(
            p.reference.expected_route is not None
            and p.reference.expected_route not in _TRIAGE_LABELS
            for p in pairs
        )

        for pair in pairs:
            rec = pair.record
            ref = pair.reference
            pred_val = (
                rec.selected_value
                if rec.selected_value is not None
                else (rec.prediction_set[0] if len(rec.prediction_set) == 1 else None)
            )
            pred_triage = "fast_exit" if rec.fast_exit else "escalate_to_system2"
            if ref.expected_route in _TRIAGE_LABELS:
                gold_triage = str(ref.expected_route)
            else:
                gold_triage = (
                    "fast_exit"
                    if (pred_val is not None and pred_val == ref.true_label)
                    else "escalate_to_system2"
                )
            triage_records.append(
                ClassificationRecord(
                    item_id=rec.item_id,
                    gold_label=gold_triage,
                    pred_label=pred_triage,
                    evidence_grounded=ref.evidence_grounded,
                    alignment_status=AlignmentStatus.EXACT,
                )
            )
            pred_records.append(
                ClassificationRecord(
                    item_id=rec.item_id,
                    gold_label=ref.true_label,
                    pred_label=pred_val,
                    evidence_grounded=ref.evidence_grounded,
                    alignment_status=(
                        AlignmentStatus.EXACT
                        if pred_val is not None
                        else AlignmentStatus.OMITTED
                    ),
                )
            )
            if has_custom_router:
                gold_router = (
                    ref.expected_route
                    if ref.expected_route is not None
                    else ref.true_label
                )
                router_records.append(
                    ClassificationRecord(
                        item_id=rec.item_id,
                        gold_label=gold_router,
                        pred_label=pred_val,
                        evidence_grounded=ref.evidence_grounded,
                        alignment_status=(
                            AlignmentStatus.EXACT
                            if pred_val is not None
                            else AlignmentStatus.OMITTED
                        ),
                    )
                )

        triage_cm = compute_confusion_matrix_result(
            "cascade_triage", triage_records, _TRIAGE_LABELS
        )
        pred_cm = compute_confusion_matrix_result(
            "cascade_prediction", pred_records, ()
        )
        cm_list: list[ConfusionMatrixResult] = [triage_cm, pred_cm]

        router_cm: ConfusionMatrixResult | None = None
        if has_custom_router:
            router_vocab = (
                reference.router_labels
                if reference.router_labels
                else _HUME_ROUTER_LABELS
            )
            router_cm = compute_confusion_matrix_result(
                "epistemic_router", router_records, router_vocab
            )
            cm_list.append(router_cm)

        faith_list: list[ReasoningFaithfulnessMatrix] = []
        if any(p.reference.evidence_grounded is not None for p in pairs):
            faith_list.append(
                compute_reasoning_faithfulness_matrix("cascade_triage", triage_records)
            )
            if has_custom_router:
                faith_list.append(
                    compute_reasoning_faithfulness_matrix(
                        "epistemic_router", router_records
                    )
                )

        return tuple(cm_list), tuple(faith_list), router_cm

    @staticmethod
    def _phase_b_sidecar_summary(predicted: CascadeView) -> dict[str, Any]:
        """Safely summarize optional Phase B Suite 12 sidecars on ``CascadeView``."""
        return {
            "verification_verdicts_count": len(predicted.verification_verdicts()),
            "has_signature_ledger": predicted.signature_ledger() is not None,
            "operationalized_scenarios_count": len(
                predicted.operationalized_scenarios()
            ),
        }

    async def evaluate(
        self,
        predicted: CascadeView,
        reference: UncensoredCascadeReference,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Evaluate conformal cascade coverage, Mondrian gaps, efficiency, and IPW bias.

        Parameters
        ----------
        predicted : CascadeView
            Hydrated conformal cascade view exposing ``conformal_records()`` and
            ``decision_metrics``.
        reference : UncensoredCascadeReference
            100%-Oracle / 100%-System-2 uncensored holdout split with calibration
            disjointness metadata and target significance levels.
        alignment : GraphAlignment or None, optional
            Unused optional graph alignment (preserved for :class:`Evaluator` conformance).

        Returns
        -------
        EvaluationSliceResult
            Domain-scoped ``VERIFICATION_CASCADE`` evaluation slice with CIs,
            Mondrian stratum summaries, IPW diagnostics, and confusion matrices.

        Raises
        ------
        TypeError
            If ``predicted`` is not a :class:`CascadeView` or ``reference`` is not
            an :class:`UncensoredCascadeReference`.
        CalibrationLeakageError
            If ``enforce_disjoint_splits=True`` and test documents/topics overlap
            the calibration split.
        """
        if not isinstance(predicted, CascadeView):
            raise TypeError(
                f"ConformalCascadeEvaluator requires CascadeView, got {type(predicted).__name__}."
            )
        if not isinstance(reference, UncensoredCascadeReference):
            raise TypeError(
                "ConformalCascadeEvaluator requires UncensoredCascadeReference, "
                f"got {type(reference).__name__}."
            )

        records = list(predicted.conformal_records(stage_key=self.stage_key))
        eff_alpha = self._resolve_marginal_alpha(reference)
        pairs, unmatched_records, unmatched_refs = _match_records_to_reference(
            records, reference, stage_key=self.stage_key
        )
        doc_overlap, topic_overlap, split_status = self._check_split_disjointness(
            pairs, reference
        )

        n_eval = len(pairs)
        sidecar_summary = self._phase_b_sidecar_summary(predicted)
        manifest_metrics = dict(predicted.decision_metrics)
        slice_name = (
            f"conformal_cascade:{self.stage_key}"
            if self.stage_key
            else "conformal_cascade:all_stages"
        )

        cal_variance = (
            compute_calibration_beta_summary(reference.calibration_size, eff_alpha)
            if reference.calibration_size is not None
            else None
        )
        cal_scope_note = (
            f"Conditional-on-D_cal coverage evaluated against target alpha={eff_alpha:.4f}; "
            f"n_cal={reference.calibration_size}, Beta(a={cal_variance['beta_a']}, "
            f"b={cal_variance['beta_b']}) calibration-set std={cal_variance['miscoverage_std_dev']:.6f}, "
            f"upper_95_miscoverage={cal_variance['upper_95_conditional_miscoverage']:.6f} "
            "(Vovk, 2012; Angelopoulos & Bates, 2023)."
            if cal_variance is not None
            else (
                f"Conditional-on-D_cal coverage evaluated against target alpha={eff_alpha:.4f}; "
                "calibration_size not provided, so Beta(n_cal+1-l, l) calibration-set "
                "variance is unreported (Vovk, 2012; Angelopoulos & Bates, 2023)."
            )
        )

        if n_eval == 0:
            empty_buckets: list[EvaluationErrorBucket] = [
                EvaluationErrorBucket(
                    bucket="empty_cascade_slice",
                    count=1,
                    description="No matched conformal decision records were available for scoring.",
                )
            ]
            if unmatched_records > 0:
                empty_buckets.append(
                    EvaluationErrorBucket(
                        bucket="unmatched_decision_records",
                        count=unmatched_records,
                        description="Cascade decision records missing from UncensoredCascadeReference.",
                    )
                )
            if unmatched_refs > 0:
                empty_buckets.append(
                    EvaluationErrorBucket(
                        bucket="unmatched_reference_items",
                        count=unmatched_refs,
                        description="Reference items missing from CascadeView conformal_records.",
                    )
                )
            return EvaluationSliceResult(
                evaluator_name=self.name,
                evaluator_fingerprint=evaluator_fp(self),
                domain=self.domain,
                slice_name=slice_name,
                metrics=(
                    make_metric(
                        "empirical_miscoverage_rate",
                        self.domain,
                        0.0,
                        higher_is_better=False,
                        threshold=None,
                        sample_size=0,
                        low_power=True,
                    ),
                    make_metric(
                        "evaluated_item_count",
                        self.domain,
                        0.0,
                        unit="count",
                        sample_size=0,
                        low_power=True,
                    ),
                ),
                error_buckets=tuple(empty_buckets),
                alignment_id=alignment.alignment_id if alignment is not None else None,
                notes={
                    "calibration_scope": cal_scope_note,
                    "split_disjointness": (
                        "Split disjointness unverified: no matched cascade records available."
                    ),
                    "empty_slice": "No matched conformal decision records were available for scoring.",
                },
                metadata={
                    "evaluated_item_count": 0,
                    "document_cluster_count": 0,
                    "target_alpha": eff_alpha,
                    "stage_key": self.stage_key,
                    "split_disjointness_status": split_status,
                    "missing_document_cluster_id_count": 0,
                    "calibration_variance": cal_variance,
                    "strata": [],
                    "manifest_decision_metrics": manifest_metrics,
                    "phase_b_sidecars": sidecar_summary,
                },
            )

        # 1. Marginal uncensored miscoverage & document-cluster bootstrap CI
        total_misc = sum(p.miscovered for p in pairs)
        emp_miscoverage = float(total_misc) / float(n_eval)
        emp_coverage = 1.0 - emp_miscoverage
        marginal_gap = max(0.0, emp_miscoverage - eff_alpha)

        missing_doc_count = sum(1 for p in pairs if not p.has_explicit_doc_id)
        cluster_stats = _cluster_sufficient_stats(pairs)
        num_docs = 0 if missing_doc_count > 0 else len(cluster_stats)
        low_power_docs = (num_docs < self.min_cluster_count) or (missing_doc_count > 0)
        cluster_ci = compute_document_cluster_bootstrap_ci(
            cluster_stats,
            confidence_level=self.confidence_level,
            resamples=self.bootstrap_resamples,
            seed=self.bootstrap_seed,
            low_power_threshold=self.min_cluster_count,
        )
        if missing_doc_count > 0:
            cluster_ci = cluster_ci.model_copy(update={"low_power": True})

        # 2. Independent 1-item-per-document & document-level exact Clopper-Pearson bounds
        if missing_doc_count > 0:
            one_per_doc_sample_size = 0
            one_per_doc_rate = emp_miscoverage
            one_per_doc_cp_ci: ConfidenceInterval | None = None
            doc_any_misc_rate = 0.0
            doc_any_cp_ci: ConfidenceInterval | None = None
        else:
            one_per_doc = select_one_per_document_subsample(
                pairs, seed=self.bootstrap_seed
            )
            one_per_doc_sample_size = len(one_per_doc)
            one_per_doc_misc = sum(p.miscovered for p in one_per_doc)
            one_per_doc_rate = float(one_per_doc_misc) / float(len(one_per_doc))
            one_per_doc_cp_ci = compute_clopper_pearson_ci(
                one_per_doc_misc,
                len(one_per_doc),
                confidence_level=self.confidence_level,
                low_power_threshold=self.min_cluster_count,
            )

            docs_with_any_misc = sum(1 for err_cnt, _ in cluster_stats if err_cnt > 0)
            doc_any_misc_rate = float(docs_with_any_misc) / float(num_docs)
            doc_any_cp_ci = compute_clopper_pearson_ci(
                docs_with_any_misc,
                num_docs,
                confidence_level=self.confidence_level,
                low_power_threshold=self.min_cluster_count,
            )

        # 3. Cascade efficiency & fast-exit false-accept diagnostics
        fast_exit_singletons = [
            p for p in pairs if len(p.record.prediction_set) == 1 and p.record.fast_exit
        ]
        fast_exit_false_accepts = sum(p.miscovered for p in fast_exit_singletons)
        ambiguous_count = sum(1 for p in pairs if len(p.record.prediction_set) > 1)
        ambiguous_misc = sum(
            p.miscovered for p in pairs if len(p.record.prediction_set) > 1
        )
        ood_empty_count = sum(1 for p in pairs if len(p.record.prediction_set) == 0)
        audited_count = sum(1 for p in pairs if p.record.audited)
        total_escalated_count = sum(1 for p in pairs if p.record.escalated_to_system2)
        mean_set_size = sum(len(p.record.prediction_set) for p in pairs) / float(n_eval)

        singleton_fast_exit_rate = len(fast_exit_singletons) / float(n_eval)
        ambiguous_escalation_rate = ambiguous_count / float(n_eval)
        ood_empty_set_rate = ood_empty_count / float(n_eval)
        stochastic_audit_rate = audited_count / float(n_eval)
        total_escalation_rate = total_escalated_count / float(n_eval)
        cond_false_accept_rate = (
            float(fast_exit_false_accepts) / float(len(fast_exit_singletons))
            if fast_exit_singletons
            else 0.0
        )
        joint_fast_exit_error_rate = float(fast_exit_false_accepts) / float(n_eval)

        # 4. Mondrian strata & worst-stratum coverage gap (n_g >= n_min guard)
        strata = self._compute_mondrian_strata(pairs, reference, eff_alpha)
        powered_strata = [s for s in strata if not s.low_power]
        underpowered_strata = [s for s in strata if s.low_power]
        worst_gap = (
            max(s.coverage_gap for s in powered_strata) if powered_strata else 0.0
        )
        worst_gap_low_power = len(powered_strata) == 0

        # 5. IPW vs. uncensored estimation bias
        ht_ipw, hajek_ipw, escalated_only, obs_count = compute_ipw_miscoverage(pairs)
        ipw_bias = abs(ht_ipw - emp_miscoverage)
        escalated_only_bias = abs(escalated_only - emp_miscoverage)

        # 6. Triage, prediction, and optional EpistemicNodeRouter confusion matrices
        confusion_matrices, faithfulness_matrices, router_cm = (
            self._build_confusion_and_faithfulness(pairs, reference)
        )
        triage_cm = confusion_matrices[0]

        metrics: list[MetricValue] = [
            make_metric(
                "empirical_miscoverage_rate",
                self.domain,
                emp_miscoverage,
                higher_is_better=False,
                ci=cluster_ci,
                threshold=eff_alpha,
                sample_size=num_docs,
                low_power=low_power_docs,
            ),
            make_metric(
                "empirical_coverage_rate",
                self.domain,
                emp_coverage,
                higher_is_better=True,
                threshold=1.0 - eff_alpha,
                sample_size=num_docs,
                low_power=low_power_docs,
            ),
            make_metric(
                "marginal_coverage_gap",
                self.domain,
                marginal_gap,
                higher_is_better=False,
                threshold=0.0,
                sample_size=num_docs,
                low_power=low_power_docs,
            ),
            make_metric(
                "one_per_doc_miscoverage_rate",
                self.domain,
                one_per_doc_rate,
                higher_is_better=False,
                ci=one_per_doc_cp_ci,
                threshold=None if missing_doc_count > 0 else eff_alpha,
                sample_size=one_per_doc_sample_size,
                low_power=low_power_docs,
            ),
            make_metric(
                "document_any_miscoverage_rate",
                self.domain,
                doc_any_misc_rate,
                higher_is_better=False,
                ci=doc_any_cp_ci,
                sample_size=num_docs,
                low_power=low_power_docs,
            ),
            make_metric(
                "worst_stratum_mondrian_coverage_gap",
                self.domain,
                worst_gap,
                higher_is_better=False,
                threshold=0.0,
                sample_size=len(powered_strata),
                low_power=worst_gap_low_power,
            ),
            make_metric(
                "underpowered_stratum_count",
                self.domain,
                float(len(underpowered_strata)),
                higher_is_better=False,
                unit="count",
                sample_size=len(strata),
            ),
            make_metric(
                "singleton_fast_exit_rate",
                self.domain,
                singleton_fast_exit_rate,
                higher_is_better=True,
                sample_size=n_eval,
            ),
            make_metric(
                "singleton_fast_exit_false_accept_rate",
                self.domain,
                cond_false_accept_rate,
                higher_is_better=False,
                sample_size=len(fast_exit_singletons),
            ),
            make_metric(
                "joint_fast_exit_error_rate",
                self.domain,
                joint_fast_exit_error_rate,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric(
                "ambiguous_escalation_rate",
                self.domain,
                ambiguous_escalation_rate,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric(
                "total_escalation_rate",
                self.domain,
                total_escalation_rate,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric(
                "ood_empty_set_rate",
                self.domain,
                ood_empty_set_rate,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric(
                "stochastic_audit_rate",
                self.domain,
                stochastic_audit_rate,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric(
                "mean_prediction_set_size",
                self.domain,
                mean_set_size,
                higher_is_better=False,
                unit="count",
                sample_size=n_eval,
            ),
            make_metric(
                "ipw_miscoverage_rate",
                self.domain,
                ht_ipw,
                higher_is_better=False,
                sample_size=obs_count,
            ),
            make_metric(
                "ipw_vs_uncensored_bias",
                self.domain,
                ipw_bias,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric(
                "escalated_only_miscoverage_rate",
                self.domain,
                escalated_only,
                higher_is_better=False,
                sample_size=obs_count,
            ),
            make_metric(
                "escalated_only_selection_bias",
                self.domain,
                escalated_only_bias,
                higher_is_better=False,
                sample_size=n_eval,
            ),
            make_metric(
                "triage_matthews_corrcoef",
                self.domain,
                triage_cm.matthews_corrcoef,
                higher_is_better=True,
                sample_size=n_eval,
            ),
            make_metric(
                "triage_macro_f1",
                self.domain,
                triage_cm.macro_f1,
                higher_is_better=True,
                sample_size=n_eval,
            ),
        ]

        if router_cm is not None:
            metrics.extend(
                [
                    make_metric(
                        "router_matthews_corrcoef",
                        self.domain,
                        router_cm.matthews_corrcoef,
                        higher_is_better=True,
                        sample_size=n_eval,
                    ),
                    make_metric(
                        "router_macro_f1",
                        self.domain,
                        router_cm.macro_f1,
                        higher_is_better=True,
                        sample_size=n_eval,
                    ),
                ]
            )

        if cal_variance is not None:
            metrics.append(
                make_metric(
                    "calibration_set_miscoverage_std",
                    self.domain,
                    float(cal_variance["miscoverage_std_dev"]),
                    higher_is_better=False,
                    sample_size=int(cal_variance["n_cal"]),
                )
            )

        buckets: list[EvaluationErrorBucket] = []
        if fast_exit_false_accepts > 0:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="fast_exit_false_accept",
                    count=fast_exit_false_accepts,
                    description=(
                        "Singleton fast-exit decisions (|C(X)|=1, fast_exit=True) "
                        "whose label disagreed with uncensored oracle ground truth."
                    ),
                )
            )
        if ood_empty_count > 0:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="ood_empty_set",
                    count=ood_empty_count,
                    description="Decisions emitting an empty OOD conformal prediction set |C(X)|=0.",
                )
            )
        if ambiguous_misc > 0:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="ambiguous_miscoverage",
                    count=ambiguous_misc,
                    description="Ambiguous prediction sets (|C(X)|>1) omitting ground truth.",
                )
            )
        if underpowered_strata:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="underpowered_mondrian_strata",
                    count=len(underpowered_strata),
                    description=(
                        f"Mondrian strata with n_g < {self.min_stratum_support} excluded "
                        "from worst_stratum_mondrian_coverage_gap."
                    ),
                )
            )
        if unmatched_records > 0:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="unmatched_decision_records",
                    count=unmatched_records,
                    description="Cascade decision records without a matching reference item.",
                )
            )
        if unmatched_refs > 0:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="unmatched_reference_items",
                    count=unmatched_refs,
                    description="Reference items without a matching persisted cascade record.",
                )
            )
        if missing_doc_count > 0:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="missing_document_cluster_ids",
                    count=missing_doc_count,
                    description=(
                        "Matched items lacked explicit document_id metadata; item-level "
                        "fallback is not cluster-valid, low_power=True was forced, and "
                        "exact Clopper-Pearson bounds were suppressed."
                    ),
                )
            )
        if doc_overlap or topic_overlap:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="calibration_split_leakage",
                    count=len(doc_overlap) + len(topic_overlap),
                    description=(
                        "Calibration/test overlap detected while enforce_disjoint_splits=False."
                    ),
                )
            )

        if split_status == "verified":
            disjoint_note = (
                "Verified document- and topic-disjoint calibration vs. test splits."
            )
        elif split_status == "partially_verified":
            disjoint_note = (
                "Partially verified split disjointness: only one of "
                "(calibration_document_ids + document_id) or "
                "(calibration_topic_ids + topic_id) was supplied."
            )
        elif split_status == "leakage_detected":
            disjoint_note = (
                f"WARNING: calibration/test split leakage detected "
                f"(docs={len(doc_overlap)}, topics={len(topic_overlap)})."
            )
        else:
            disjoint_note = (
                "Split disjointness unverified: calibration_document_ids/"
                "calibration_topic_ids or test document_id/topic_id metadata missing."
            )

        if missing_doc_count > 0:
            bound_note = (
                f"WARNING: {missing_doc_count}/{n_eval} matched items lacked explicit "
                "document_id metadata; item-level bootstrap fallback is not cluster-valid, "
                "low_power=True was forced, and exact Clopper-Pearson bounds were suppressed."
            )
        else:
            bound_note = (
                "Document-cluster block bootstrap (pooled sufficient statistics) is used "
                "for correlated item-level miscoverage; exact Clopper-Pearson binomial "
                "bounds are restricted strictly to independent 1-item-per-document "
                "subsamples and document-level miscoverage rates."
            )

        notes = {
            "calibration_scope": cal_scope_note,
            "split_disjointness": disjoint_note,
            "bound_validity": bound_note,
        }

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=slice_name,
            metrics=tuple(metrics),
            error_buckets=tuple(buckets),
            confusion_matrices=confusion_matrices,
            faithfulness_matrices=faithfulness_matrices,
            alignment_id=alignment.alignment_id if alignment is not None else None,
            notes=notes,
            metadata={
                "evaluated_item_count": n_eval,
                "document_cluster_count": num_docs,
                "missing_document_cluster_id_count": missing_doc_count,
                "target_alpha": eff_alpha,
                "stage_key": self.stage_key,
                "min_stratum_support": self.min_stratum_support,
                "cluster_bootstrap_ci": cluster_ci.model_dump(mode="json"),
                "one_per_doc_clopper_pearson_ci": (
                    one_per_doc_cp_ci.model_dump(mode="json")
                    if one_per_doc_cp_ci is not None
                    else None
                ),
                "document_any_clopper_pearson_ci": (
                    doc_any_cp_ci.model_dump(mode="json")
                    if doc_any_cp_ci is not None
                    else None
                ),
                "calibration_variance": cal_variance,
                "calibration_dataset_sha256": reference.calibration_dataset_sha256,
                "split_disjointness_status": split_status,
                "leakage_detected": bool(doc_overlap or topic_overlap),
                "overlapping_documents": doc_overlap,
                "overlapping_topics": topic_overlap,
                "strata": [s.model_dump(mode="json") for s in strata],
                "powered_strata_keys": [s.stratum_key for s in powered_strata],
                "underpowered_strata_keys": [
                    s.stratum_key for s in underpowered_strata
                ],
                "ipw_diagnostics": {
                    "ht_ipw_miscoverage_rate": round(ht_ipw, 6),
                    "hajek_ipw_miscoverage_rate": round(hajek_ipw, 6),
                    "escalated_only_miscoverage_rate": round(escalated_only, 6),
                    "observed_count": obs_count,
                    "uncensored_fast_exit_count": len(fast_exit_singletons),
                },
                "manifest_decision_metrics": manifest_metrics,
                "phase_b_sidecars": sidecar_summary,
            },
        )

    def evaluate_unsupervised(self, predicted: CascadeView) -> EvaluationSliceResult:
        """Compute reference-free cascade efficiency profile from ``CascadeView``.

        Summarizes singleton fast-exit, ambiguous escalation, OOD empty-set, and
        stochastic audit rates directly from persisted ``ConformalDecisionRecord``
        logs, falling back gracefully to ``RunManifest.decision_metrics`` when
        per-item logs are absent.

        Parameters
        ----------
        predicted : CascadeView
            Hydrated conformal cascade view.

        Returns
        -------
        EvaluationSliceResult
            Reference-free ``VERIFICATION_CASCADE`` telemetry slice.
        """
        if not isinstance(predicted, CascadeView):
            raise TypeError(
                f"ConformalCascadeEvaluator requires CascadeView, got {type(predicted).__name__}."
            )

        records = list(predicted.conformal_records(stage_key=self.stage_key))
        manifest_metrics = dict(predicted.decision_metrics)
        sidecar_summary = self._phase_b_sidecar_summary(predicted)
        slice_name = (
            f"conformal_cascade_unsupervised:{self.stage_key}"
            if self.stage_key
            else "conformal_cascade_unsupervised:all_stages"
        )

        notes: dict[str, str] = {}
        if records:
            n = len(records)
            fast_exit_singletons = sum(
                1 for r in records if len(r.prediction_set) == 1 and r.fast_exit
            )
            ambiguous = sum(1 for r in records if len(r.prediction_set) > 1)
            ood_empty = sum(1 for r in records if len(r.prediction_set) == 0)
            audited = sum(1 for r in records if r.audited)
            escalated = sum(1 for r in records if r.escalated_to_system2)
            mean_size = sum(len(r.prediction_set) for r in records) / float(n)

            fast_exit_rate = fast_exit_singletons / float(n)
            ambiguous_rate = ambiguous / float(n)
            ood_rate = ood_empty / float(n)
            audit_rate = audited / float(n)
            escalation_rate = escalated / float(n)
        else:
            stage_stats: Mapping[str, Any] | None = None
            has_stage_breakdown = isinstance(
                manifest_metrics.get("by_phase"), Mapping
            ) or isinstance(manifest_metrics.get("by_task"), Mapping)
            if self.stage_key is not None:
                by_phase = manifest_metrics.get("by_phase")
                by_task = manifest_metrics.get("by_task")
                if isinstance(by_phase, Mapping) and isinstance(
                    by_phase.get(self.stage_key), Mapping
                ):
                    stage_stats = by_phase[self.stage_key]
                elif isinstance(by_task, Mapping) and isinstance(
                    by_task.get(self.stage_key), Mapping
                ):
                    stage_stats = by_task[self.stage_key]

            if stage_stats is not None:
                raw_total = stage_stats.get("total", 0)
                n = int(raw_total) if isinstance(raw_total, (int, float)) else 0
                raw_fe_cnt = stage_stats.get("fast_exit", 0)
                fast_exit_rate = (
                    float(raw_fe_cnt) / float(n)
                    if (n > 0 and isinstance(raw_fe_cnt, (int, float)))
                    else 0.0
                )
                raw_esc = stage_stats.get("escalated", 0)
                raw_aud = stage_stats.get("audited", 0)
                escalation_rate = (
                    float(raw_esc) / float(n)
                    if (n > 0 and isinstance(raw_esc, (int, float)))
                    else 0.0
                )
                audit_rate = (
                    float(raw_aud) / float(n)
                    if (n > 0 and isinstance(raw_aud, (int, float)))
                    else 0.0
                )
                ambiguous_rate = max(0.0, escalation_rate - audit_rate)
                mean_size = 0.0
                ood_rate = 0.0
                if n > 0:
                    notes["telemetry_source"] = (
                        f"Derived stage-scoped efficiency summary for '{self.stage_key}' "
                        "from RunManifest.decision_metrics because per-item "
                        "conformal_records were absent."
                    )
            elif self.stage_key is not None and has_stage_breakdown:
                n = 0
                fast_exit_rate = 0.0
                mean_size = 0.0
                escalation_rate = 0.0
                audit_rate = 0.0
                ambiguous_rate = 0.0
                ood_rate = 0.0
                notes["telemetry_source"] = (
                    f"No entries found for stage_key='{self.stage_key}' in "
                    "RunManifest.decision_metrics['by_phase'/'by_task']."
                )
            else:
                raw_total = manifest_metrics.get("total_decisions", 0)
                n = int(raw_total) if isinstance(raw_total, (int, float)) else 0
                raw_fe = manifest_metrics.get("fast_exit_rate", 0.0)
                fast_exit_rate = (
                    float(raw_fe) if isinstance(raw_fe, (int, float)) else 0.0
                )
                raw_mean_sz = manifest_metrics.get("mean_prediction_set_size", 0.0)
                mean_size = (
                    float(raw_mean_sz) if isinstance(raw_mean_sz, (int, float)) else 0.0
                )
                raw_esc = manifest_metrics.get("escalated_count", 0)
                raw_aud = manifest_metrics.get("audited_count", 0)
                escalation_rate = (
                    float(raw_esc) / float(n)
                    if (n > 0 and isinstance(raw_esc, (int, float)))
                    else 0.0
                )
                audit_rate = (
                    float(raw_aud) / float(n)
                    if (n > 0 and isinstance(raw_aud, (int, float)))
                    else 0.0
                )
                ambiguous_rate = max(0.0, escalation_rate - audit_rate)
                ood_rate = 0.0
                if n > 0:
                    notes["telemetry_source"] = (
                        "Derived efficiency summary from RunManifest.decision_metrics "
                        "because per-item conformal_records were absent."
                    )

        metrics = (
            make_metric(
                "singleton_fast_exit_rate",
                self.domain,
                fast_exit_rate,
                higher_is_better=True,
                sample_size=n,
            ),
            make_metric(
                "ambiguous_escalation_rate",
                self.domain,
                ambiguous_rate,
                higher_is_better=False,
                sample_size=n,
            ),
            make_metric(
                "total_escalation_rate",
                self.domain,
                escalation_rate,
                higher_is_better=False,
                sample_size=n,
            ),
            make_metric(
                "ood_empty_set_rate",
                self.domain,
                ood_rate,
                higher_is_better=False,
                sample_size=n,
            ),
            make_metric(
                "stochastic_audit_rate",
                self.domain,
                audit_rate,
                higher_is_better=False,
                sample_size=n,
            ),
            make_metric(
                "mean_prediction_set_size",
                self.domain,
                mean_size,
                higher_is_better=False,
                unit="count",
                sample_size=n,
            ),
            make_metric(
                "total_decision_count",
                self.domain,
                float(n),
                higher_is_better=True,
                unit="count",
                sample_size=n,
            ),
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name=slice_name,
            metrics=metrics,
            notes=notes,
            metadata={
                "record_count": len(records),
                "manifest_decision_metrics": manifest_metrics,
                "phase_b_sidecars": sidecar_summary,
                "stage_key": self.stage_key,
            },
        )


__all__ = [
    "CalibrationLeakageError",
    "ConformalCascadeEvaluator",
    "EvaluatedCascadePair",
    "compute_calibration_beta_summary",
    "compute_clopper_pearson_ci",
    "compute_document_cluster_bootstrap_ci",
    "compute_ipw_miscoverage",
    "select_one_per_document_subsample",
]
