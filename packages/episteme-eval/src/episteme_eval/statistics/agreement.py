"""Krippendorff's alpha, unitizing span alpha_U, and pairwise Cohen's kappa.

Implements ``WP-6`` (``ISSUE-132 §2.1``) inter-annotator agreement across
nominal, ordinal, interval, ratio, and span-unitizing measurements with
native support for arbitrary :math:`m \\ge 2` raters and missing codings.

References
----------
.. [1] Cohen, J. (1960). A coefficient of agreement for nominal scales.
   *Educational and Psychological Measurement*, 20(1), 37–46.
.. [2] Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability.
   *Annenberg School for Communication Departmental Papers*, University of
   Pennsylvania.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from episteme_contracts.evaluation import EvaluationJudgment
from pydantic import BaseModel, ConfigDict, model_validator

from episteme_eval.evaluators.confusion import compute_cohens_kappa

MeasurementLevel = Literal["nominal", "ordinal", "interval", "ratio", "jaccard"]


def _is_missing(value: Any) -> bool:
    """Return ``True`` when ``value`` represents a missing reliability coding."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and value.strip() == ""


def _canonical_value_key(
    value: Any,
    level: MeasurementLevel,
) -> Any:
    """Normalize raw reliability cell values according to ``level``."""
    if level in {"interval", "ratio"}:
        return float(value)
    if level == "ordinal":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return str(value)
    if level == "jaccard":
        if isinstance(value, (set, frozenset, list, tuple)):
            return frozenset(value)
        return frozenset(str(value).lower().split())
    return value


def _delta_squared(
    v1: Any,
    v2: Any,
    level: MeasurementLevel,
    ordinal_cum_ranks: Mapping[Any, float] | None = None,
) -> float:
    """Compute Krippendorff (2011) squared metric difference :math:`\\delta^2(v_1, v_2)`."""
    if v1 == v2:
        return 0.0
    if level == "nominal":
        return 1.0
    if level == "ordinal":
        if ordinal_cum_ranks is None:
            raise ValueError("ordinal_cum_ranks required for ordinal measurement.")
        diff = float(ordinal_cum_ranks[v1]) - float(ordinal_cum_ranks[v2])
        return diff * diff
    if level == "interval":
        diff = float(v1) - float(v2)
        return diff * diff
    if level == "ratio":
        f1 = float(v1)
        f2 = float(v2)
        denom = f1 + f2
        if denom == 0.0:
            return 0.0
        ratio_diff = (f1 - f2) / denom
        return ratio_diff * ratio_diff
    # jaccard set distance
    s1 = v1 if isinstance(v1, frozenset) else frozenset(v1)
    s2 = v2 if isinstance(v2, frozenset) else frozenset(v2)
    union = len(s1 | s2)
    if union == 0:
        return 0.0
    inter = len(s1 & s2)
    return 1.0 - (float(inter) / float(union))


class KrippendorffAlphaResult(BaseModel):
    """Result summary for Krippendorff's :math:`\\alpha` reliability estimation.

    Attributes
    ----------
    alpha : float
        Krippendorff's :math:`\\alpha` coefficient in ``(-inf, 1.0]``.
    observed_disagreement : float
        Weighted observed coincidence disagreement :math:`D_o`.
    expected_disagreement : float
        Weighted expected marginal disagreement :math:`D_e`.
    level_of_measurement : {"nominal", "ordinal", "interval", "ratio", "jaccard"}
        Metric difference function applied.
    n_raters : int
        Total rater rows in the reliability matrix.
    n_units : int
        Total coding units in the reliability matrix.
    n_pairable_units : int
        Number of units with :math:`m_u \\ge 2` non-missing ratings.
    n_pairable_codings : int
        Total pairable codings :math:`n = \\sum_{m_u \\ge 2} m_u`.
    meets_acceptance_threshold : bool
        ``True`` when ``alpha >= acceptance_threshold`` (default ``0.80``).
    needs_adjudication : bool
        ``True`` when ``adjudication_floor <= alpha < acceptance_threshold``.
    degenerate_marginals : bool, default False
        ``True`` when :math:`D_e == 0` (all pairable ratings collapse to one value).
    """

    model_config = ConfigDict(frozen=True)

    alpha: float
    observed_disagreement: float
    expected_disagreement: float
    level_of_measurement: MeasurementLevel
    n_raters: int
    n_units: int
    n_pairable_units: int
    n_pairable_codings: int
    meets_acceptance_threshold: bool
    needs_adjudication: bool
    degenerate_marginals: bool = False


class UnitizingSpan(BaseModel):
    """Single character-span annotation for continuum unitizing :math:`\\alpha_U`.

    Attributes
    ----------
    rater_id : str
        Annotator identifier.
    document_id : str
        Document identifier.
    start : int
        Zero-based inclusive start character offset.
    end : int
        Zero-based exclusive end character offset.
    label : str, default "span"
        Optional component category label.
    document_length : int or None, optional
        Optional document character length override.
    """

    model_config = ConfigDict(frozen=True)

    rater_id: str
    document_id: str
    start: int
    end: int
    label: str = "span"
    document_length: int | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> UnitizingSpan:
        """Ensure character span satisfies ``0 <= start < end``."""
        if self.start < 0 or self.end <= self.start:
            raise ValueError(
                f"UnitizingSpan requires 0 <= start < end, got [{self.start}, {self.end})."
            )
        if self.document_length is not None and self.end > self.document_length:
            raise ValueError(
                f"UnitizingSpan end={self.end} exceeds document_length={self.document_length}."
            )
        return self


class UnitizingAlphaResult(BaseModel):
    """Continuum unitizing Krippendorff's :math:`\\alpha_U` over character spans."""

    model_config = ConfigDict(frozen=True)

    alpha_u: float
    observed_disagreement: float
    expected_disagreement: float
    n_raters: int
    n_documents: int
    total_spans: int
    mean_pairwise_span_iou: float


class PairwiseKappaResult(BaseModel):
    """Pairwise Cohen's :math:`\\kappa` summary across :math:`m \\ge 2` raters."""

    model_config = ConfigDict(frozen=True)

    pairwise_kappas: dict[str, float]
    mean_kappa: float
    n_pairs: int


def compute_krippendorff_alpha(
    reliability_data: Sequence[Sequence[Any]],
    *,
    level_of_measurement: MeasurementLevel = "nominal",
    acceptance_threshold: float = 0.80,
    adjudication_floor: float = 0.67,
) -> KrippendorffAlphaResult:
    """Compute Krippendorff's :math:`\\alpha` for arbitrary raters and missing data.

    Follows Krippendorff (2011) verbatim: each row is one rater and each column
    is one unit; units with fewer than two non-missing values are excluded from
    both observed disagreement :math:`D_o` and expected disagreement :math:`D_e`.

    Parameters
    ----------
    reliability_data : Sequence of Sequence of Any
        Reliability matrix of shape ``(n_raters, n_units)`` with ``None`` or
        ``float('nan')`` indicating missing codings.
    level_of_measurement : {"nominal", "ordinal", "interval", "ratio", "jaccard"}, default "nominal"
        Metric difference function :math:`\\delta^2(c, k)`.
    acceptance_threshold : float, default 0.80
        Threshold above which agreement passes without mandatory adjudication.
    adjudication_floor : float, default 0.67
        Lower bound of the borderline adjudication band ``[floor, threshold)``.

    Returns
    -------
    KrippendorffAlphaResult
        Exact Krippendorff's :math:`\\alpha` and diagnostic counts.
    """
    n_raters = len(reliability_data)
    if n_raters == 0:
        return KrippendorffAlphaResult(
            alpha=0.0,
            observed_disagreement=0.0,
            expected_disagreement=0.0,
            level_of_measurement=level_of_measurement,
            n_raters=0,
            n_units=0,
            n_pairable_units=0,
            n_pairable_codings=0,
            meets_acceptance_threshold=False,
            needs_adjudication=False,
            degenerate_marginals=True,
        )

    n_units = len(reliability_data[0])
    if any(len(row) != n_units for row in reliability_data):
        raise ValueError(
            "All rater rows in reliability_data must have identical length."
        )

    pairable_units: list[list[Any]] = []
    for u_idx in range(n_units):
        unit_vals = [
            _canonical_value_key(reliability_data[r_idx][u_idx], level_of_measurement)
            for r_idx in range(n_raters)
            if not _is_missing(reliability_data[r_idx][u_idx])
        ]
        if len(unit_vals) >= 2:
            pairable_units.append(unit_vals)

    n_pairable_units = len(pairable_units)
    n_pairable_codings = sum(len(u) for u in pairable_units)
    if n_pairable_codings < 2:
        return KrippendorffAlphaResult(
            alpha=0.0,
            observed_disagreement=0.0,
            expected_disagreement=0.0,
            level_of_measurement=level_of_measurement,
            n_raters=n_raters,
            n_units=n_units,
            n_pairable_units=n_pairable_units,
            n_pairable_codings=n_pairable_codings,
            meets_acceptance_threshold=False,
            needs_adjudication=False,
            degenerate_marginals=True,
        )

    marginals: Counter[Any] = Counter()
    for unit_vals in pairable_units:
        marginals.update(unit_vals)

    ordinal_cum_ranks: dict[Any, float] | None = None
    if level_of_measurement == "ordinal":
        sorted_vals = sorted(marginals.keys())
        ordinal_cum_ranks = {}
        cumulative = 0.0
        for val in sorted_vals:
            freq = float(marginals[val])
            ordinal_cum_ranks[val] = cumulative + 0.5 * freq
            cumulative += freq

    # Observed coincidence sum weighted by 1 / (m_u - 1)
    obs_num = 0.0
    for unit_vals in pairable_units:
        m_u = len(unit_vals)
        inv_denom = 1.0 / float(m_u - 1)
        counts_u = Counter(unit_vals)
        distinct_u = list(counts_u.keys())
        for i, val_a in enumerate(distinct_u):
            cnt_a = counts_u[val_a]
            for val_b in distinct_u[i + 1 :]:
                cnt_b = counts_u[val_b]
                d2 = _delta_squared(
                    val_a,
                    val_b,
                    level_of_measurement,
                    ordinal_cum_ranks=ordinal_cum_ranks,
                )
                obs_num += 2.0 * float(cnt_a * cnt_b) * inv_denom * d2

    d_o = obs_num / float(n_pairable_codings)

    # Expected disagreement over marginal pairable frequencies
    exp_num = 0.0
    distinct_all = list(marginals.keys())
    for i, val_a in enumerate(distinct_all):
        n_a = marginals[val_a]
        for val_b in distinct_all[i + 1 :]:
            n_b = marginals[val_b]
            d2 = _delta_squared(
                val_a,
                val_b,
                level_of_measurement,
                ordinal_cum_ranks=ordinal_cum_ranks,
            )
            exp_num += 2.0 * float(n_a * n_b) * d2

    d_e = exp_num / float(n_pairable_codings * (n_pairable_codings - 1))
    if d_e <= 0.0:
        alpha = 1.0 if d_o <= 0.0 else 0.0
        degenerate = True
    else:
        alpha = 1.0 - (d_o / d_e)
        degenerate = False

    return KrippendorffAlphaResult(
        alpha=round(float(alpha), 6),
        observed_disagreement=round(float(d_o), 6),
        expected_disagreement=round(float(d_e), 6),
        level_of_measurement=level_of_measurement,
        n_raters=n_raters,
        n_units=n_units,
        n_pairable_units=n_pairable_units,
        n_pairable_codings=n_pairable_codings,
        meets_acceptance_threshold=(alpha >= acceptance_threshold),
        needs_adjudication=(adjudication_floor <= alpha < acceptance_threshold),
        degenerate_marginals=degenerate,
    )


def compute_unitizing_alpha_u(
    spans: Sequence[UnitizingSpan],
    *,
    document_lengths: Mapping[str, int] | None = None,
    label_sensitive: bool = False,
) -> UnitizingAlphaResult:
    """Compute continuum character-interval nominal Krippendorff's :math:`\\alpha_U` and pairwise span IoU.

    Partitions each document's character continuum into exact atomic intervals
    induced by all annotator span boundaries (complexity :math:`O(S \\log S)`),
    evaluating nominal agreement over active-rater intervals weighted by
    interval width alongside exact :math:`O(S \\log S)` pairwise span IoU
    restricted to raters active on each document.

    Parameters
    ----------
    spans : Sequence of UnitizingSpan
        Character-offset annotations contributed by :math:`m \\ge 2` raters.
    document_lengths : Mapping of str to int or None, optional
        Optional document character lengths keyed by ``document_id``.
    label_sensitive : bool, default False
        When ``True``, spans with differing ``label`` disagree even when overlapping.

    Returns
    -------
    UnitizingAlphaResult
        Continuum interval :math:`\\alpha_U` and mean pairwise span IoU.
    """
    if not spans:
        return UnitizingAlphaResult(
            alpha_u=0.0,
            observed_disagreement=0.0,
            expected_disagreement=0.0,
            n_raters=0,
            n_documents=0,
            total_spans=0,
            mean_pairwise_span_iou=0.0,
        )

    raters = sorted({sp.rater_id for sp in spans})
    docs = sorted({sp.document_id for sp in spans})
    n_raters = len(raters)
    if n_raters < 2:
        return UnitizingAlphaResult(
            alpha_u=0.0,
            observed_disagreement=0.0,
            expected_disagreement=0.0,
            n_raters=n_raters,
            n_documents=len(docs),
            total_spans=len(spans),
            mean_pairwise_span_iou=0.0,
        )

    by_doc: dict[str, list[UnitizingSpan]] = defaultdict(list)
    for sp in spans:
        by_doc[sp.document_id].append(sp)

    # Atomic interval weights per document -> weighted nominal Krippendorff alpha
    marginals: Counter[str] = Counter()
    obs_num = 0.0
    total_codings = 0
    iou_values: list[float] = []

    for doc_id in docs:
        doc_spans = by_doc[doc_id]
        by_rater_spans: dict[str, list[UnitizingSpan]] = defaultdict(list)
        for sp in doc_spans:
            by_rater_spans[sp.rater_id].append(sp)
        doc_raters = sorted(by_rater_spans.keys())
        m_u = len(doc_raters)
        if m_u < 2:
            continue

        max_end = max(sp.end for sp in doc_spans)
        explicit_len = (
            document_lengths.get(doc_id) if document_lengths is not None else None
        )
        span_declared = max(
            (sp.document_length for sp in doc_spans if sp.document_length is not None),
            default=0,
        )
        doc_len = max(max_end, span_declared, int(explicit_len or 0))
        if doc_len <= 0:
            continue

        boundaries = {0, doc_len}
        for sp in doc_spans:
            boundaries.add(sp.start)
            boundaries.add(sp.end)

        sorted_bounds = sorted(boundaries)
        pair_inter: dict[tuple[int, int], int] = defaultdict(int)
        pair_union: dict[tuple[int, int], int] = defaultdict(int)

        for b_idx in range(len(sorted_bounds) - 1):
            seg_start = sorted_bounds[b_idx]
            seg_end = sorted_bounds[b_idx + 1]
            width = seg_end - seg_start
            if width <= 0:
                continue

            seg_labels: list[str] = []
            seg_active_sets: list[frozenset[str]] = []
            for rater in doc_raters:
                active = [
                    sp
                    for sp in by_rater_spans[rater]
                    if sp.start <= seg_start and sp.end >= seg_end
                ]
                if not active:
                    seg_labels.append("__GAP__")
                    seg_active_sets.append(frozenset())
                elif label_sensitive:
                    lbl_set = frozenset(sp.label for sp in active)
                    seg_labels.append("|".join(sorted(lbl_set)))
                    seg_active_sets.append(lbl_set)
                else:
                    seg_labels.append("__SPAN__")
                    seg_active_sets.append(frozenset({"__SPAN__"}))

            counts = Counter(seg_labels)
            distinct = list(counts.keys())
            inv_denom = 1.0 / float(m_u - 1)
            seg_disagree = 0.0
            for i, lbl_a in enumerate(distinct):
                cnt_a = counts[lbl_a]
                for lbl_b in distinct[i + 1 :]:
                    cnt_b = counts[lbl_b]
                    seg_disagree += 2.0 * float(cnt_a * cnt_b) * inv_denom
            obs_num += float(width) * seg_disagree
            for lbl, cnt in counts.items():
                marginals[lbl] += width * cnt
            total_codings += width * m_u

            for r_i in range(m_u):
                set_a = seg_active_sets[r_i]
                for r_j in range(r_i + 1, m_u):
                    set_b = seg_active_sets[r_j]
                    if not set_a and not set_b:
                        continue
                    pair_key = (r_i, r_j)
                    if label_sensitive:
                        if set_a and set_b and set_a == set_b:
                            pair_inter[pair_key] += width
                            pair_union[pair_key] += width
                        elif set_a and set_b:
                            # Both raters annotated this interval with different labels:
                            # disjoint in labeled space (counts as 2 distinct label-chars in union)
                            pair_union[pair_key] += width * 2
                        else:
                            pair_union[pair_key] += width
                    else:
                        if set_a and set_b:
                            pair_inter[pair_key] += width
                        pair_union[pair_key] += width

        for r_i in range(m_u):
            for r_j in range(r_i + 1, m_u):
                u_len = pair_union.get((r_i, r_j), 0)
                if u_len == 0:
                    iou_values.append(1.0)
                else:
                    i_len = pair_inter.get((r_i, r_j), 0)
                    iou_values.append(float(i_len) / float(u_len))

    if total_codings < 2:
        return UnitizingAlphaResult(
            alpha_u=0.0,
            observed_disagreement=0.0,
            expected_disagreement=0.0,
            n_raters=n_raters,
            n_documents=len(docs),
            total_spans=len(spans),
            mean_pairwise_span_iou=0.0,
        )

    d_o = obs_num / float(total_codings)
    exp_num = 0.0
    distinct_all = list(marginals.keys())
    for i, lbl_a in enumerate(distinct_all):
        n_a = marginals[lbl_a]
        for lbl_b in distinct_all[i + 1 :]:
            n_b = marginals[lbl_b]
            exp_num += 2.0 * float(n_a * n_b)
    d_e = exp_num / float(total_codings * (total_codings - 1))
    alpha_u = (1.0 - (d_o / d_e)) if d_e > 0.0 else (1.0 if d_o <= 0.0 else 0.0)
    mean_iou = (sum(iou_values) / float(len(iou_values))) if iou_values else 0.0

    return UnitizingAlphaResult(
        alpha_u=round(float(alpha_u), 6),
        observed_disagreement=round(float(d_o), 6),
        expected_disagreement=round(float(d_e), 6),
        n_raters=n_raters,
        n_documents=len(docs),
        total_spans=len(spans),
        mean_pairwise_span_iou=round(float(mean_iou), 6),
    )


def compute_pairwise_cohens_kappa(
    reliability_data: Sequence[Sequence[Any]],
    *,
    rater_ids: Sequence[str] | None = None,
) -> PairwiseKappaResult:
    """Compute pairwise Cohen's :math:`\\kappa` across all rater pairs with shared units.

    Parameters
    ----------
    reliability_data : Sequence of Sequence of Any
        Reliability matrix of shape ``(n_raters, n_units)``.
    rater_ids : Sequence of str or None, optional
        Optional human-readable rater identifiers matching row count.

    Returns
    -------
    PairwiseKappaResult
        Pairwise Cohen's :math:`\\kappa` mapping and mean agreement.
    """
    n_raters = len(reliability_data)
    if n_raters < 2:
        return PairwiseKappaResult(pairwise_kappas={}, mean_kappa=1.0, n_pairs=0)
    n_units = len(reliability_data[0])
    labels_by_rater = (
        list(rater_ids)
        if rater_ids is not None
        else [f"rater_{idx}" for idx in range(n_raters)]
    )
    if len(labels_by_rater) != n_raters:
        raise ValueError(
            "rater_ids length must match number of rows in reliability_data."
        )

    kappas: dict[str, float] = {}
    for i in range(n_raters):
        for j in range(i + 1, n_raters):
            shared_pairs = [
                (reliability_data[i][u], reliability_data[j][u])
                for u in range(n_units)
                if not _is_missing(reliability_data[i][u])
                and not _is_missing(reliability_data[j][u])
            ]
            pair_key = f"{labels_by_rater[i]}::{labels_by_rater[j]}"
            if not shared_pairs:
                kappas[pair_key] = 0.0
                continue
            vocab = sorted({val for pair in shared_pairs for val in pair}, key=str)
            idx_map = {val: idx for idx, val in enumerate(vocab)}
            mat = [[0] * len(vocab) for _ in range(len(vocab))]
            for va, vb in shared_pairs:
                mat[idx_map[va]][idx_map[vb]] += 1
            kappas[pair_key] = round(compute_cohens_kappa(mat), 6)

    mean_k = sum(kappas.values()) / float(len(kappas)) if kappas else 1.0
    return PairwiseKappaResult(
        pairwise_kappas=kappas,
        mean_kappa=round(mean_k, 6),
        n_pairs=len(kappas),
    )


class InterAnnotatorAgreement:
    """Inter-annotator agreement engine supporting Krippendorff's :math:`\\alpha`, :math:`\\alpha_U`, and :math:`\\kappa`.

    Parameters
    ----------
    acceptance_threshold : float, default 0.80
        Minimum Krippendorff's :math:`\\alpha` required for gold acceptance.
    adjudication_floor : float, default 0.67
        Lower bound for borderline adjudication routing.
    """

    def __init__(
        self,
        *,
        acceptance_threshold: float = 0.80,
        adjudication_floor: float = 0.67,
    ) -> None:
        """Initialize the inter-annotator agreement engine."""
        self.acceptance_threshold = float(acceptance_threshold)
        self.adjudication_floor = float(adjudication_floor)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable agreement configuration fingerprint."""
        return {
            "class": type(self).__name__,
            "acceptance_threshold": self.acceptance_threshold,
            "adjudication_floor": self.adjudication_floor,
        }

    def krippendorff_alpha(
        self,
        reliability_data: Sequence[Sequence[Any]],
        *,
        level_of_measurement: MeasurementLevel = "nominal",
    ) -> KrippendorffAlphaResult:
        """Compute Krippendorff's :math:`\\alpha` on a reliability matrix."""
        return compute_krippendorff_alpha(
            reliability_data,
            level_of_measurement=level_of_measurement,
            acceptance_threshold=self.acceptance_threshold,
            adjudication_floor=self.adjudication_floor,
        )

    def unitizing_alpha(
        self,
        spans: Sequence[UnitizingSpan],
        *,
        document_lengths: Mapping[str, int] | None = None,
        label_sensitive: bool = False,
    ) -> UnitizingAlphaResult:
        """Compute character-continuum unitizing Krippendorff's :math:`\\alpha_U`."""
        return compute_unitizing_alpha_u(
            spans,
            document_lengths=document_lengths,
            label_sensitive=label_sensitive,
        )

    @staticmethod
    def pairwise_cohens_kappa(
        reliability_data: Sequence[Sequence[Any]],
        *,
        rater_ids: Sequence[str] | None = None,
    ) -> PairwiseKappaResult:
        """Compute pairwise Cohen's :math:`\\kappa` across rater rows."""
        return compute_pairwise_cohens_kappa(reliability_data, rater_ids=rater_ids)

    def from_judgments(
        self,
        judgments: Sequence[EvaluationJudgment],
        *,
        criterion: str | None = None,
        level_of_measurement: Literal[
            "nominal", "ordinal", "interval", "ratio"
        ] = "interval",
        use_level_labels: bool = False,
    ) -> KrippendorffAlphaResult:
        """Compute Krippendorff's :math:`\\alpha` directly from :class:`EvaluationJudgment` records.

        Parameters
        ----------
        judgments : Sequence of EvaluationJudgment
            Immutable human review judgment records.
        criterion : str or None, optional
            Optional criterion filter.
        level_of_measurement : {"nominal", "ordinal", "interval", "ratio"}, default "interval"
            Measurement scale applied to judgment values.
        use_level_labels : bool, default False
            When ``True`` (or when ``level_of_measurement == "nominal"``), pivots
            ``judgment.level`` strings; otherwise pivots ``judgment.score`` floats.

        Returns
        -------
        KrippendorffAlphaResult
            Reliability result over ``(reviewer_id, (rubric_id, criterion, artifact_ref))``.
        """
        filtered = [
            j for j in judgments if criterion is None or j.criterion == criterion
        ]
        reviewers = sorted({j.reviewer_id or "anonymous" for j in filtered})
        units = sorted({(j.rubric_id, j.criterion, j.artifact_ref) for j in filtered})
        if not reviewers or not units:
            return compute_krippendorff_alpha(
                [],
                level_of_measurement=level_of_measurement,
                acceptance_threshold=self.acceptance_threshold,
                adjudication_floor=self.adjudication_floor,
            )

        lookup: dict[tuple[str, tuple[str, str, str]], Any] = {}
        use_label = use_level_labels or level_of_measurement == "nominal"
        for j in filtered:
            rev = j.reviewer_id or "anonymous"
            unit = (j.rubric_id, j.criterion, j.artifact_ref)
            lookup[(rev, unit)] = j.level if use_label else float(j.score)

        matrix = [
            [lookup.get((rev, unit), None) for unit in units] for rev in reviewers
        ]
        return self.krippendorff_alpha(
            matrix, level_of_measurement=level_of_measurement
        )


__all__ = [
    "InterAnnotatorAgreement",
    "KrippendorffAlphaResult",
    "MeasurementLevel",
    "PairwiseKappaResult",
    "UnitizingAlphaResult",
    "UnitizingSpan",
    "compute_krippendorff_alpha",
    "compute_pairwise_cohens_kappa",
    "compute_unitizing_alpha_u",
]
