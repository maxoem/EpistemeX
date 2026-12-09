"""Layer-1 to Layer-2/3 multi-modal span grounding evaluator."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from episteme_contracts.domain import L1Chunk, TextAnchor
from episteme_contracts.evaluation import (
    AlignmentStatus,
    AnchoredAssertion,
    EvaluationDomain,
    EvaluationErrorBucket,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
)
from episteme_contracts.protocols.evaluation import GroundingView

from episteme_eval.alignment.scoring import token_jaccard
from episteme_eval.alignment.solver import solve_cardinality_prioritized_assignment
from episteme_eval.evaluators._metrics import (
    MATCHED_ALIGNMENT_STATUSES,
    evaluator_fp,
    is_anchor_verbatim_grounded,
    make_metric,
    multimodal_anchor_iou,
)


def _chunk_spans_by_doc(
    chunks: Sequence[L1Chunk],
) -> dict[str, list[tuple[int, int, str]]]:
    """Reconstruct ordered ``(char_start, char_end, chunk_id)`` spans per document."""
    by_doc_raw: dict[str, list[L1Chunk]] = {}
    for chunk in chunks:
        by_doc_raw.setdefault(chunk.source_doc_id, []).append(chunk)

    spans_by_doc: dict[str, list[tuple[int, int, str]]] = {}
    for doc_id, doc_chunks in by_doc_raw.items():
        ordered = sorted(doc_chunks, key=lambda c: (c.sequence_index, c.id))
        cursor = 0
        doc_spans: list[tuple[int, int, str]] = []
        for chunk in ordered:
            anchor = chunk.text_anchor
            if (
                anchor is not None
                and anchor.char_start is not None
                and anchor.char_end is not None
                and anchor.char_end > anchor.char_start
            ):
                start, end = int(anchor.char_start), int(anchor.char_end)
            else:
                start = cursor
                end = cursor + len(chunk.text)
            cursor = max(cursor, end)
            doc_spans.append((start, end, chunk.id))
        doc_spans.sort(key=lambda item: (item[0], item[1]))
        spans_by_doc[doc_id] = doc_spans
    return spans_by_doc


def _is_straddling_chunk_boundary(
    anchor: TextAnchor | None,
    spans_by_doc: dict[str, list[tuple[int, int, str]]],
) -> bool:
    """Return ``True`` if ``anchor`` straddles consecutive chunks without single-chunk containment."""
    if anchor is None or anchor.char_start is None or anchor.char_end is None:
        return False
    if anchor.char_end <= anchor.char_start:
        return False

    candidate_docs: list[list[tuple[int, int, str]]]
    if anchor.source_doc_id and anchor.source_doc_id in spans_by_doc:
        candidate_docs = [spans_by_doc[anchor.source_doc_id]]
    elif not anchor.source_doc_id and len(spans_by_doc) == 1:
        candidate_docs = list(spans_by_doc.values())
    else:
        return False

    s_start = anchor.char_start
    s_end = anchor.char_end
    for doc_spans in candidate_docs:
        if len(doc_spans) < 2:
            continue
        if any(
            c_start <= s_start and s_end <= c_end for c_start, c_end, _ in doc_spans
        ):
            continue
        overlapping_indices = [
            idx
            for idx, (c_start, c_end, _) in enumerate(doc_spans)
            if max(s_start, c_start) < min(s_end, c_end)
        ]
        if len(overlapping_indices) >= 2:
            return True
    return False


class MultiModalGroundingEvaluator:
    """Evaluates L1 span/bbox/table/formula grounding, quote faithfulness, and chunk splits.

    Implements :class:`~episteme_contracts.protocols.evaluation.Evaluator` over
    :class:`~episteme_contracts.protocols.evaluation.GroundingView` without requiring
    equal-length predicted and reference assertion lists.

    Parameters
    ----------
    min_iou : float, default 0.5
        Minimum anchor IoU threshold counted toward ``anchor_match_rate``.
    standalone_match_threshold : float, default 0.3
        Fallback bipartite matching threshold when no precomputed
        :class:`GraphAlignment` is passed to :meth:`evaluate`.
    name : str, default "multimodal_grounding"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    domain: EvaluationDomain = EvaluationDomain.SPAN_GROUNDING

    def __init__(
        self,
        *,
        min_iou: float = 0.5,
        standalone_match_threshold: float = 0.3,
        name: str = "multimodal_grounding",
    ) -> None:
        """Initialize the multi-modal span grounding evaluator."""
        self.min_iou = float(min_iou)
        self.standalone_match_threshold = float(standalone_match_threshold)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "min_iou": self.min_iou,
            "standalone_match_threshold": self.standalone_match_threshold,
        }

    def _resolve_assertion_pairs(
        self,
        pred_spans: Sequence[AnchoredAssertion],
        ref_spans: Sequence[AnchoredAssertion],
        alignment: GraphAlignment | None,
    ) -> tuple[
        list[tuple[AnchoredAssertion, AnchoredAssertion]], list[AnchoredAssertion]
    ]:
        """Resolve matched assertion pairs and omitted gold assertions."""
        pred_by_id = {item.assertion_id: item for item in pred_spans}
        ref_by_id = {item.assertion_id: item for item in ref_spans}

        pairs: list[tuple[AnchoredAssertion, AnchoredAssertion]] = []
        matched_ref_ids: set[str] = set()
        omitted_ref_ids: set[str] = set()

        if alignment is not None:
            valid_statuses = MATCHED_ALIGNMENT_STATUSES | {
                AlignmentStatus.SPLIT_PARTITION
            }
            for entry in alignment.node_alignments:
                if (
                    entry.status in valid_statuses
                    and entry.pred_id is not None
                    and entry.ref_id is not None
                ):
                    p_item = pred_by_id.get(entry.pred_id)
                    r_item = ref_by_id.get(entry.ref_id)
                    if p_item is not None and r_item is not None:
                        pairs.append((p_item, r_item))
                        matched_ref_ids.add(entry.ref_id)
                elif (
                    entry.status == AlignmentStatus.OMITTED
                    and entry.ref_id is not None
                    and entry.ref_id in ref_by_id
                ):
                    omitted_ref_ids.add(entry.ref_id)

            for rid in ref_by_id:
                if rid not in matched_ref_ids:
                    omitted_ref_ids.add(rid)
            omitted = [ref_by_id[rid] for rid in sorted(omitted_ref_ids)]
            return pairs, omitted

        if not pred_spans or not ref_spans:
            return [], list(ref_spans)

        sim = np.zeros((len(pred_spans), len(ref_spans)), dtype=np.float64)
        for i, p_item in enumerate(pred_spans):
            for j, r_item in enumerate(ref_spans):
                anchor_iou, _ = multimodal_anchor_iou(
                    r_item.text_anchor, p_item.text_anchor
                )
                lex = token_jaccard(p_item.text, r_item.text)
                sim[i, j] = max(anchor_iou, lex)

        matches = solve_cardinality_prioritized_assignment(
            sim, threshold=self.standalone_match_threshold
        )
        for ri, ci, _ in matches:
            pairs.append((pred_spans[ri], ref_spans[ci]))
            matched_ref_ids.add(ref_spans[ci].assertion_id)

        omitted = [
            r_item for r_item in ref_spans if r_item.assertion_id not in matched_ref_ids
        ]
        return pairs, omitted

    async def evaluate(
        self,
        predicted: GroundingView,
        reference: GroundingView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Score aligned anchor IoU, verbatim faithfulness, and chunk-boundary splits.

        Parameters
        ----------
        predicted : GroundingView
            Predicted Layer-1 chunks and anchored L2/L3 assertions.
        reference : GroundingView
            Reference gold grounding view.
        alignment : GraphAlignment or None, optional
            Optional shared bipartite node alignment linking predicted and gold IDs.

        Returns
        -------
        EvaluationSliceResult
            Grounding metrics and ``fabricated_verbatim_quote`` /
            ``chunk_boundary_error`` diagnostic buckets.
        """
        pred_spans = list(predicted.anchored_spans())
        ref_spans = list(reference.anchored_spans())
        pred_chunks = list(predicted.chunks())

        pairs, omitted_refs = self._resolve_assertion_pairs(
            pred_spans, ref_spans, alignment
        )

        overall_ious: list[float] = []
        modality_ious: dict[str, list[float]] = {
            "text": [],
            "visual": [],
            "tabular": [],
            "formula": [],
        }
        anchor_matches = 0
        for p_item, r_item in pairs:
            iou, modality = multimodal_anchor_iou(
                r_item.text_anchor, p_item.text_anchor
            )
            overall_ious.append(iou)
            modality_ious[modality].append(iou)
            if iou >= self.min_iou:
                anchor_matches += 1

        if overall_ious:
            ag_iou = sum(overall_ious) / float(len(overall_ious))
            match_rate = float(anchor_matches) / float(len(overall_ious))
        elif not pred_spans and not ref_spans:
            ag_iou = 1.0
            match_rate = 1.0
        else:
            ag_iou = 0.0
            match_rate = 0.0

        text_iou = (
            sum(modality_ious["text"]) / float(len(modality_ious["text"]))
            if modality_ious["text"]
            else 1.0
        )
        visual_iou = (
            sum(modality_ious["visual"]) / float(len(modality_ious["visual"]))
            if modality_ious["visual"]
            else 1.0
        )
        tabular_iou = (
            sum(modality_ious["tabular"]) / float(len(modality_ious["tabular"]))
            if modality_ious["tabular"]
            else 1.0
        )
        formula_iou = (
            sum(modality_ious["formula"]) / float(len(modality_ious["formula"]))
            if modality_ious["formula"]
            else 1.0
        )

        # Reference-free verbatim quote & span slice faithfulness check
        checked_count = 0
        faithful_count = 0
        fabricated_ids: list[str] = []
        for assertion in pred_spans:
            if assertion.text_anchor is None:
                continue
            checked_count += 1
            if is_anchor_verbatim_grounded(
                assertion.text_anchor,
                pred_chunks,
                source_chunk_id=assertion.source_chunk_id,
            ):
                faithful_count += 1
            else:
                fabricated_ids.append(assertion.assertion_id)

        verbatim_faithfulness = (
            float(faithful_count) / float(checked_count) if checked_count > 0 else 1.0
        )

        # Chunk-boundary split error rate across omitted gold spans
        spans_by_doc = _chunk_spans_by_doc(pred_chunks)
        straddling_omitted_ids: list[str] = []
        for ref_item in omitted_refs:
            if _is_straddling_chunk_boundary(ref_item.text_anchor, spans_by_doc):
                straddling_omitted_ids.append(ref_item.assertion_id)

        chunk_boundary_rate = (
            float(len(straddling_omitted_ids)) / float(len(omitted_refs))
            if omitted_refs
            else 0.0
        )

        metrics: tuple[MetricValue, ...] = (
            make_metric("ag_iou", self.domain, ag_iou, sample_size=len(pairs)),
            make_metric(
                "text_iou",
                self.domain,
                text_iou,
                sample_size=len(modality_ious["text"]),
            ),
            make_metric(
                "visual_iou",
                self.domain,
                visual_iou,
                sample_size=len(modality_ious["visual"]),
            ),
            make_metric(
                "tabular_iou",
                self.domain,
                tabular_iou,
                sample_size=len(modality_ious["tabular"]),
            ),
            make_metric(
                "formula_iou",
                self.domain,
                formula_iou,
                sample_size=len(modality_ious["formula"]),
            ),
            make_metric(
                "anchor_match_rate",
                self.domain,
                match_rate,
                sample_size=len(pairs),
            ),
            make_metric(
                "verbatim_quote_faithfulness",
                self.domain,
                verbatim_faithfulness,
                sample_size=checked_count,
            ),
            make_metric(
                "chunk_boundary_split_error_rate",
                self.domain,
                chunk_boundary_rate,
                higher_is_better=False,
                sample_size=len(omitted_refs),
            ),
        )

        buckets: list[EvaluationErrorBucket] = []
        if fabricated_ids:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="fabricated_verbatim_quote",
                    count=len(fabricated_ids),
                    description="Predicted assertions whose verbatim_quote or offsets do not match L1Chunk.text.",
                )
            )
        if straddling_omitted_ids:
            buckets.append(
                EvaluationErrorBucket(
                    bucket="chunk_boundary_error",
                    count=len(straddling_omitted_ids),
                    description="Omitted gold assertions whose character spans straddle two consecutive L1Chunk boundaries.",
                )
            )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="overall",
            metrics=metrics,
            error_buckets=tuple(buckets),
            alignment_id=alignment.alignment_id if alignment is not None else None,
            artifact_refs=tuple(item.assertion_id for item in pred_spans),
            metadata={
                "aligned_pair_count": len(pairs),
                "omitted_gold_count": len(omitted_refs),
                "checked_verbatim_count": checked_count,
                "fabricated_assertion_ids": fabricated_ids,
                "straddling_omitted_ids": straddling_omitted_ids,
            },
        )


__all__ = ["MultiModalGroundingEvaluator"]
