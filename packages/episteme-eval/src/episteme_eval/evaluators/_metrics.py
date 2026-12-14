"""Shared pure metric, threshold, and typed ``TextAnchor`` grounding helpers.

Provides deterministic precision/recall/F1 calculations, :class:`MetricValue`
builders, fingerprint helpers, and multi-modal :class:`TextAnchor` IoU,
containment, and verbatim faithfulness verification without reflection dispatch.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from episteme_contracts.domain import L1Chunk, TextAnchor
from episteme_contracts.evaluation import (
    AlignmentStatus,
    ConfidenceInterval,
    ConformalDecisionRecord,
    EvaluationDomain,
    MetricValue,
    UncensoredCascadeItem,
    UncensoredCascadeReference,
)
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint

from episteme_eval.alignment.scoring import token_jaccard

MATCHED_ALIGNMENT_STATUSES: frozenset[AlignmentStatus] = frozenset(
    {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
)


def prf_from_counts(
    tp: int, pred_count: int, ref_count: int
) -> tuple[float, float, float]:
    """Compute rounded ``(precision, recall, f1)`` from discrete match counts.

    Parameters
    ----------
    tp : int
        True-positive matched item count.
    pred_count : int
        Total predicted item count.
    ref_count : int
        Total reference item count.

    Returns
    -------
    tuple of (float, float, float)
        Rounded ``(precision, recall, f1)`` in ``[0.0, 1.0]``. Returns
        ``(1.0, 1.0, 1.0)`` when both ``pred_count`` and ``ref_count`` are zero,
        and ``(0.0, 0.0, 0.0)`` when only one side is zero.
    """
    if pred_count == 0 and ref_count == 0:
        return 1.0, 1.0, 1.0
    if pred_count == 0 or ref_count == 0:
        return 0.0, 0.0, 0.0
    precision = float(tp) / float(pred_count)
    recall = float(tp) / float(ref_count)
    f1 = (
        (2.0 * precision * recall / (precision + recall))
        if (precision + recall) > 0.0
        else 0.0
    )
    return round(precision, 6), round(recall, 6), round(f1, 6)


def prf_from_weights(
    weight_sum: float, pred_count: int, ref_count: int
) -> tuple[float, float, float]:
    """Compute rounded ``(precision, recall, f1)`` from continuous weight sums.

    Parameters
    ----------
    weight_sum : float
        Sum of matched similarity weights.
    pred_count : int
        Total predicted item count.
    ref_count : int
        Total reference item count.

    Returns
    -------
    tuple of (float, float, float)
        Rounded ``(precision, recall, f1)`` in ``[0.0, 1.0]``.
    """
    if pred_count == 0 and ref_count == 0:
        return 1.0, 1.0, 1.0
    if pred_count == 0 or ref_count == 0:
        return 0.0, 0.0, 0.0
    precision = max(0.0, min(1.0, float(weight_sum) / float(pred_count)))
    recall = max(0.0, min(1.0, float(weight_sum) / float(ref_count)))
    f1 = (
        (2.0 * precision * recall / (precision + recall))
        if (precision + recall) > 0.0
        else 0.0
    )
    return round(precision, 6), round(recall, 6), round(f1, 6)


def make_metric(
    name: str,
    domain: EvaluationDomain,
    value: float,
    *,
    higher_is_better: bool = True,
    unit: str = "ratio",
    std_dev: float | None = None,
    ci: ConfidenceInterval | None = None,
    threshold: float | None = None,
    sample_size: int | None = None,
    low_power: bool = False,
) -> MetricValue:
    """Build an immutable :class:`MetricValue` with automatic threshold gating.

    Parameters
    ----------
    name : str
        Canonical metric identifier.
    domain : EvaluationDomain
        Evaluation domain preventing cross-domain aliasing.
    value : float
        Observed scalar metric value.
    higher_is_better : bool, default True
        Directional preference for threshold comparison.
    unit : str, default "ratio"
        Measurement unit string.
    std_dev : float or None, optional
        Optional multi-seed or cluster standard deviation.
    ci : ConfidenceInterval or None, optional
        Optional confidence interval bound around ``value``.
    threshold : float or None, optional
        Optional quality-gate threshold.
    sample_size : int or None, optional
        Number of evaluated items or clusters.
    low_power : bool, default False
        Whether cluster sample size is below statistical power floor.

    Returns
    -------
    MetricValue
        Immutable metric contract.
    """
    passes: bool | None = None
    if threshold is not None:
        passes = value >= threshold if higher_is_better else value <= threshold
    return MetricValue(
        name=name,
        domain=domain,
        value=round(float(value), 6),
        higher_is_better=higher_is_better,
        unit=unit,
        std_dev=(round(float(std_dev), 6) if std_dev is not None else None),
        ci=ci,
        threshold=threshold,
        passes_threshold=passes,
        sample_size=sample_size,
        low_power=low_power,
    )


def evaluator_fp(evaluator: Fingerprintable) -> str:
    """Return deterministic SHA-256 hex digest of ``evaluator.fingerprint()``.

    Parameters
    ----------
    evaluator : Fingerprintable
        Evaluator instance implementing ``fingerprint()``.

    Returns
    -------
    str
        SHA-256 hex digest.
    """
    return stable_fingerprint(evaluator.fingerprint())


def character_span_iou(
    anchor_a: TextAnchor | None, anchor_b: TextAnchor | None
) -> float | None:
    """Compute character-span IoU when both anchors expose valid character bounds.

    Parameters
    ----------
    anchor_a : TextAnchor or None
        First text anchor.
    anchor_b : TextAnchor or None
        Second text anchor.

    Returns
    -------
    float or None
        IoU in ``[0.0, 1.0]``, or ``None`` if either anchor lacks valid bounds.
    """
    if anchor_a is None or anchor_b is None:
        return None
    if (
        anchor_a.char_start is None
        or anchor_a.char_end is None
        or anchor_b.char_start is None
        or anchor_b.char_end is None
    ):
        return None
    if (
        anchor_a.char_end <= anchor_a.char_start
        or anchor_b.char_end <= anchor_b.char_start
    ):
        return None
    if (
        anchor_a.source_doc_id
        and anchor_b.source_doc_id
        and anchor_a.source_doc_id != anchor_b.source_doc_id
    ):
        return 0.0
    inter_start = max(anchor_a.char_start, anchor_b.char_start)
    inter_end = min(anchor_a.char_end, anchor_b.char_end)
    inter = max(0, inter_end - inter_start)
    union_start = min(anchor_a.char_start, anchor_b.char_start)
    union_end = max(anchor_a.char_end, anchor_b.char_end)
    union = max(0, union_end - union_start)
    return float(inter) / float(union) if union > 0 else 0.0


def character_span_containment(
    child: TextAnchor | None, container: TextAnchor | None
) -> float:
    """Compute fraction of ``child`` character span contained within ``container``.

    Parameters
    ----------
    child : TextAnchor or None
        Target/gold assertion anchor.
    container : TextAnchor or None
        Enclosing passage or chunk anchor.

    Returns
    -------
    float
        Containment recall ``|child & container| / |child|`` in ``[0.0, 1.0]``.
    """
    if child is None or container is None:
        return 0.0
    if (
        child.char_start is None
        or child.char_end is None
        or container.char_start is None
        or container.char_end is None
    ):
        return 0.0
    child_len = child.char_end - child.char_start
    container_len = container.char_end - container.char_start
    if child_len <= 0 or container_len <= 0:
        return 0.0
    if (
        child.source_doc_id
        and container.source_doc_id
        and child.source_doc_id != container.source_doc_id
    ):
        return 0.0
    inter_start = max(child.char_start, container.char_start)
    inter_end = min(child.char_end, container.char_end)
    inter = max(0, inter_end - inter_start)
    return float(inter) / float(child_len)


def bbox_iou(
    bbox_a: Sequence[float] | None,
    bbox_b: Sequence[float] | None,
    *,
    page_a: int | None = None,
    page_b: int | None = None,
) -> float | None:
    """Compute 2D spatial IoU between ``[x0, y0, x1, y1(, page)]`` bounding boxes.

    Parameters
    ----------
    bbox_a : Sequence of float or None
        First bounding box sequence.
    bbox_b : Sequence of float or None
        Second bounding box sequence.
    page_a : int or None, optional
        Optional explicit page number for ``bbox_a``.
    page_b : int or None, optional
        Optional explicit page number for ``bbox_b``.

    Returns
    -------
    float or None
        Spatial IoU in ``[0.0, 1.0]``, or ``None`` if either box is absent/invalid.
    """
    if bbox_a is None or bbox_b is None:
        return None
    if len(bbox_a) < 4 or len(bbox_b) < 4:
        return None
    ax0, ay0, ax1, ay1 = (
        float(bbox_a[0]),
        float(bbox_a[1]),
        float(bbox_a[2]),
        float(bbox_a[3]),
    )
    bx0, by0, bx1, by1 = (
        float(bbox_b[0]),
        float(bbox_b[1]),
        float(bbox_b[2]),
        float(bbox_b[3]),
    )
    eff_page_a = int(bbox_a[4]) if len(bbox_a) >= 5 else page_a
    eff_page_b = int(bbox_b[4]) if len(bbox_b) >= 5 else page_b
    if eff_page_a is not None and eff_page_b is not None and eff_page_a != eff_page_b:
        return 0.0

    inter_w = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    inter_h = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter_area = inter_w * inter_h
    area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
    area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    union_area = area_a + area_b - inter_area
    if union_area <= 0.0:
        return 1.0 if (area_a == 0.0 and area_b == 0.0) else 0.0
    return float(inter_area) / float(union_area)


def tabular_anchor_iou(
    anchor_a: TextAnchor | None, anchor_b: TextAnchor | None
) -> float | None:
    """Compute tabular cell IoU across ``table_id``, ``table_row``, and ``table_col``.

    Parameters
    ----------
    anchor_a : TextAnchor or None
        First text anchor.
    anchor_b : TextAnchor or None
        Second text anchor.

    Returns
    -------
    float or None
        Tabular match score in ``[0.0, 1.0]``, or ``None`` if neither anchor
        carries ``table_id``.
    """
    if anchor_a is None or anchor_b is None:
        return None
    if anchor_a.table_id is None and anchor_b.table_id is None:
        return None
    if anchor_a.table_id is None or anchor_b.table_id is None:
        return 0.0
    if anchor_a.table_id.strip() != anchor_b.table_id.strip():
        return 0.0
    has_cell_a = anchor_a.table_row is not None or anchor_a.table_col is not None
    has_cell_b = anchor_b.table_row is not None or anchor_b.table_col is not None
    if not has_cell_a and not has_cell_b:
        return 1.0
    if not has_cell_a or not has_cell_b:
        return 0.0
    row_match = anchor_a.table_row == anchor_b.table_row
    col_match = anchor_a.table_col == anchor_b.table_col
    if row_match and col_match:
        return 1.0
    if row_match or col_match:
        return 0.5
    return 0.0


def formula_anchor_iou(
    anchor_a: TextAnchor | None, anchor_b: TextAnchor | None
) -> float | None:
    """Compute formula identifier IoU between two :class:`TextAnchor` instances.

    Parameters
    ----------
    anchor_a : TextAnchor or None
        First text anchor.
    anchor_b : TextAnchor or None
        Second text anchor.

    Returns
    -------
    float or None
        ``1.0`` on matching ``formula_id``, ``0.0`` on mismatch, or ``None``
        when neither anchor carries a ``formula_id``.
    """
    if anchor_a is None or anchor_b is None:
        return None
    if anchor_a.formula_id is None and anchor_b.formula_id is None:
        return None
    if anchor_a.formula_id is None or anchor_b.formula_id is None:
        return 0.0
    return 1.0 if anchor_a.formula_id.strip() == anchor_b.formula_id.strip() else 0.0


def multimodal_anchor_iou(
    ref_anchor: TextAnchor | None, pred_anchor: TextAnchor | None
) -> tuple[float, str]:
    """Compute multi-modal anchor IoU and dominant modality label.

    Evaluates 2D bounding boxes (``"visual"``), tabular coordinates
    (``"tabular"``), formula identifiers (``"formula"``), and character spans /
    verbatim quotes (``"text"``).

    Parameters
    ----------
    ref_anchor : TextAnchor or None
        Reference gold anchor.
    pred_anchor : TextAnchor or None
        Predicted anchor.

    Returns
    -------
    tuple of (float, str)
        ``(iou, modality)`` where ``iou`` is in ``[0.0, 1.0]`` and ``modality``
        is one of ``"visual"``, ``"tabular"``, ``"formula"``, or ``"text"``.
    """
    if ref_anchor is None and pred_anchor is None:
        return 1.0, "text"

    def _infer_modality(anchor: TextAnchor | None) -> str:
        """Infer primary modality from a non-None anchor."""
        if anchor is None:
            return "text"
        if anchor.bbox is not None or anchor.figure_id is not None:
            return "visual"
        if anchor.table_id is not None:
            return "tabular"
        if anchor.formula_id is not None:
            return "formula"
        return "text"

    if ref_anchor is None or pred_anchor is None:
        modality = _infer_modality(
            ref_anchor if ref_anchor is not None else pred_anchor
        )
        return 0.0, modality

    if (
        ref_anchor.source_doc_id
        and pred_anchor.source_doc_id
        and ref_anchor.source_doc_id.strip() != pred_anchor.source_doc_id.strip()
    ):
        return 0.0, _infer_modality(ref_anchor)

    if ref_anchor.bbox is not None or pred_anchor.bbox is not None:
        box_score = bbox_iou(
            ref_anchor.bbox,
            pred_anchor.bbox,
            page_a=ref_anchor.page,
            page_b=pred_anchor.page,
        )
        return (box_score if box_score is not None else 0.0), "visual"

    if ref_anchor.figure_id is not None or pred_anchor.figure_id is not None:
        if ref_anchor.figure_id is None or pred_anchor.figure_id is None:
            return 0.0, "visual"
        return (
            1.0
            if ref_anchor.figure_id.strip() == pred_anchor.figure_id.strip()
            else 0.0
        ), "visual"

    tab_score = tabular_anchor_iou(ref_anchor, pred_anchor)
    if tab_score is not None:
        return tab_score, "tabular"

    form_score = formula_anchor_iou(ref_anchor, pred_anchor)
    if form_score is not None:
        return form_score, "formula"

    span_score = character_span_iou(ref_anchor, pred_anchor)
    if span_score is not None:
        return span_score, "text"

    if ref_anchor.verbatim_quote and pred_anchor.verbatim_quote:
        return token_jaccard(
            ref_anchor.verbatim_quote, pred_anchor.verbatim_quote
        ), "text"

    return 0.0, "text"


def is_anchor_verbatim_grounded(
    anchor: TextAnchor | None,
    chunks: Sequence[L1Chunk],
    *,
    source_chunk_id: str | None = None,
) -> bool:
    """Verify whether an anchor's ``verbatim_quote`` and offsets exist in ``chunks``.

    Parameters
    ----------
    anchor : TextAnchor or None
        Predicted anchor to verify.
    chunks : Sequence of L1Chunk
        Source Layer-1 chunks available for grounding verification.
    source_chunk_id : str or None, optional
        Optional originating chunk ID narrowing candidate chunks.

    Returns
    -------
    bool
        ``True`` when the anchor is backed by actual chunk text, ``False`` if
        ``verbatim_quote`` is fabricated or character offsets are out of bounds.
    """
    if anchor is None or not chunks:
        return False

    candidates = [
        chunk
        for chunk in chunks
        if (not anchor.source_doc_id or chunk.source_doc_id == anchor.source_doc_id)
    ]
    if source_chunk_id:
        exact_chunk = [c for c in candidates if c.id == source_chunk_id]
        if exact_chunk:
            candidates = exact_chunk
    if not candidates:
        return False

    quote = anchor.verbatim_quote.strip() if anchor.verbatim_quote else ""
    has_bounds = (
        anchor.char_start is not None
        and anchor.char_end is not None
        and anchor.char_end > anchor.char_start
    )

    if quote:
        quote_norm = " ".join(quote.lower().split())
        matching_chunks = [
            chunk
            for chunk in candidates
            if quote in chunk.text or quote_norm in " ".join(chunk.text.lower().split())
        ]
        if not matching_chunks:
            return False
        if not has_bounds:
            return True
        assert anchor.char_start is not None and anchor.char_end is not None
        for chunk in matching_chunks:
            # Check chunk-local slice
            if 0 <= anchor.char_start < anchor.char_end <= len(chunk.text):
                sliced = chunk.text[anchor.char_start : anchor.char_end].strip()
                if sliced and (
                    quote in sliced
                    or sliced in quote
                    or " ".join(sliced.lower().split()) == quote_norm
                ):
                    return True
            # Check document-level offsets when chunk carries a TextAnchor
            c_anchor = chunk.text_anchor
            if (
                c_anchor is not None
                and c_anchor.char_start is not None
                and c_anchor.char_end is not None
            ):
                rel_start = anchor.char_start - c_anchor.char_start
                rel_end = anchor.char_end - c_anchor.char_start
                if 0 <= rel_start < rel_end <= len(chunk.text):
                    sliced = chunk.text[rel_start:rel_end].strip()
                    if sliced and (
                        quote in sliced
                        or sliced in quote
                        or " ".join(sliced.lower().split()) == quote_norm
                    ):
                        return True
        return False

    if has_bounds:
        assert anchor.char_start is not None and anchor.char_end is not None
        for chunk in candidates:
            c_anchor = chunk.text_anchor
            if (
                c_anchor is not None
                and c_anchor.char_start is not None
                and c_anchor.char_end is not None
            ):
                if (
                    c_anchor.char_start
                    <= anchor.char_start
                    < anchor.char_end
                    <= c_anchor.char_end
                ):
                    return True
            elif 0 <= anchor.char_start < anchor.char_end <= len(chunk.text):
                return True
        return False

    # Non-text modality anchor (bbox/table/formula) bound to existing document/chunk
    return (
        anchor.bbox is not None
        or anchor.table_id is not None
        or anchor.formula_id is not None
        or anchor.figure_id is not None
    )


def cascade_item_matches_stage(
    item: UncensoredCascadeItem, stage_key: str | None
) -> bool:
    """Return ``True`` when an uncensored reference item belongs to ``stage_key``.

    Parameters
    ----------
    item : UncensoredCascadeItem
        Reference oracle observation.
    stage_key : str or None
        Optional pipeline phase or task filter.

    Returns
    -------
    bool
        ``True`` if ``stage_key`` is ``None``, the item carries no stage tags,
        or ``item.phase_key``/``item.task_id`` matches ``stage_key``.
    """
    if stage_key is None:
        return True
    if item.phase_key is None and item.task_id is None:
        return True
    return item.phase_key == stage_key or item.task_id == stage_key


def _cascade_stage_compatible(
    rec: ConformalDecisionRecord, item: UncensoredCascadeItem
) -> bool:
    """Return ``True`` when ``rec`` and ``item`` do not conflict on phase or task."""
    if item.phase_key is not None and item.phase_key != rec.phase_key:
        return False
    return not (item.task_id is not None and item.task_id != rec.task_id)


def match_cascade_records(
    records: Sequence[ConformalDecisionRecord],
    reference: UncensoredCascadeReference,
    *,
    stage_key: str | None = None,
) -> tuple[
    list[tuple[ConformalDecisionRecord, UncensoredCascadeItem]],
    list[ConformalDecisionRecord],
    list[UncensoredCascadeItem],
]:
    """Deterministically pair persisted cascade records with stage-compatible references.

    Parameters
    ----------
    records : Sequence of ConformalDecisionRecord
        Persisted conformal triage records (optionally already filtered by stage).
    reference : UncensoredCascadeReference
        Uncensored oracle ground-truth split.
    stage_key : str or None, optional
        Optional stage filter applied to ``reference.items`` so unrelated stages
        do not emit spurious ``unmatched_reference_items`` buckets.

    Returns
    -------
    tuple
        ``(matched_pairs, unmatched_records, unmatched_refs)``.
    """
    scoped_refs = [
        item for item in reference.items if cascade_item_matches_stage(item, stage_key)
    ]
    ref_by_full: dict[tuple[str, str, str], list[UncensoredCascadeItem]] = defaultdict(
        list
    )
    ref_by_task: dict[tuple[str, str], list[UncensoredCascadeItem]] = defaultdict(list)
    ref_by_item: dict[str, list[UncensoredCascadeItem]] = defaultdict(list)

    for item in scoped_refs:
        if item.phase_key is not None and item.task_id is not None:
            ref_by_full[(item.phase_key, item.task_id, item.item_id)].append(item)
        if item.task_id is not None:
            ref_by_task[(item.task_id, item.item_id)].append(item)
        ref_by_item[item.item_id].append(item)

    matched: list[tuple[ConformalDecisionRecord, UncensoredCascadeItem]] = []
    unmatched_records: list[ConformalDecisionRecord] = []
    matched_ref_ids: set[int] = set()

    for rec in records:
        ref_item: UncensoredCascadeItem | None = None
        for candidate in ref_by_full.get((rec.phase_key, rec.task_id, rec.item_id), ()):
            if id(candidate) not in matched_ref_ids:
                ref_item = candidate
                break
        if ref_item is None:
            for candidate in ref_by_task.get((rec.task_id, rec.item_id), ()):
                if id(candidate) not in matched_ref_ids and _cascade_stage_compatible(
                    rec, candidate
                ):
                    ref_item = candidate
                    break
        if ref_item is None:
            for key in (rec.item_id, rec.record_id):
                for candidate in ref_by_item.get(key, ()):
                    if id(
                        candidate
                    ) not in matched_ref_ids and _cascade_stage_compatible(
                        rec, candidate
                    ):
                        ref_item = candidate
                        break
                if ref_item is not None:
                    break

        if ref_item is None:
            unmatched_records.append(rec)
            continue
        matched_ref_ids.add(id(ref_item))
        matched.append((rec, ref_item))

    unmatched_refs = [item for item in scoped_refs if id(item) not in matched_ref_ids]
    return matched, unmatched_records, unmatched_refs


__all__ = [
    "MATCHED_ALIGNMENT_STATUSES",
    "bbox_iou",
    "cascade_item_matches_stage",
    "character_span_containment",
    "character_span_iou",
    "evaluator_fp",
    "formula_anchor_iou",
    "is_anchor_verbatim_grounded",
    "make_metric",
    "match_cascade_records",
    "multimodal_anchor_iou",
    "prf_from_counts",
    "prf_from_weights",
    "tabular_anchor_iou",
]
