"""Tests for ``MultiModalGroundingEvaluator`` (L1<->L2/L3 grounding, quotes, chunk boundaries)."""

from __future__ import annotations

from typing import Any

import pytest
from episteme_contracts.domain import L1Chunk, L1Document, TextAnchor
from episteme_contracts.evaluation import (
    AlignmentStatus,
    AnchoredAssertion,
    EvaluationDomain,
    GraphAlignment,
    NodeAlignment,
)
from episteme_eval.evaluators import MultiModalGroundingEvaluator
from episteme_eval.hydration.views import SnapshotGroundingView


def _metric_map(res: Any) -> dict[str, float]:
    """Index slice metrics by name."""
    return {m.name: m.value for m in res.metrics}


@pytest.mark.asyncio
async def test_grounding_evaluator_handles_unequal_lengths_and_all_modalities() -> None:
    """Verify unequal |V_pred| != |V_ref| handling across text, bbox, table, and formula anchors."""
    doc_text = (
        "Classical particle mechanics states that F = m * a holds in inertial frames."
    )
    chunk = L1Chunk(
        id="c1",
        text=doc_text,
        source_doc_id="doc-1",
        sequence_index=0,
        token_count=14,
        text_anchor=TextAnchor(
            source_doc_id="doc-1", char_start=0, char_end=len(doc_text)
        ),
    )
    pred = SnapshotGroundingView(
        documents=[
            L1Document(
                id="doc-1",
                title="Mechanics",
                source_path="mech.md",
                chapter_count=1,
                chunk_count=1,
            )
        ],
        chunks=[chunk],
        anchored_spans=[
            AnchoredAssertion(
                assertion_id="p-text",
                layer="L3",
                text="F = m * a",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    char_start=41,
                    char_end=50,
                    verbatim_quote="F = m * a",
                ),
            ),
            AnchoredAssertion(
                assertion_id="p-vis",
                layer="L2",
                text="Figure 1",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    bbox=[10.0, 20.0, 110.0, 120.0],
                    page=1,
                ),
            ),
            AnchoredAssertion(
                assertion_id="p-tab",
                layer="L2",
                text="Table cell",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    table_id="tbl-1",
                    table_row=2,
                    table_col=1,
                ),
            ),
            AnchoredAssertion(
                assertion_id="p-form",
                layer="L3",
                text="Equation 1",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    formula_id="eq-newton-2",
                ),
            ),
            AnchoredAssertion(
                assertion_id="p-extra",
                layer="L2",
                text="Extra unmatched span",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    verbatim_quote="inertial frames",
                ),
            ),
        ],
    )
    ref = SnapshotGroundingView(
        anchored_spans=[
            AnchoredAssertion(
                assertion_id="r-text",
                layer="L3",
                text="F = m * a",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    char_start=41,
                    char_end=50,
                    verbatim_quote="F = m * a",
                ),
            ),
            AnchoredAssertion(
                assertion_id="r-vis",
                layer="L2",
                text="Figure 1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    bbox=[10.0, 20.0, 110.0, 120.0],
                    page=1,
                ),
            ),
            AnchoredAssertion(
                assertion_id="r-tab",
                layer="L2",
                text="Table cell",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    table_id="tbl-1",
                    table_row=2,
                    table_col=1,
                ),
            ),
            AnchoredAssertion(
                assertion_id="r-form",
                layer="L3",
                text="Equation 1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    formula_id="eq-newton-2",
                ),
            ),
        ]
    )
    alignment = GraphAlignment(
        alignment_id="align-ground-1",
        run_id="run-1",
        dataset_id="ds-1",
        domain=EvaluationDomain.SPAN_GROUNDING,
        aligner_fingerprint="fp",
        node_alignments=(
            NodeAlignment(
                pred_id="p-text",
                ref_id="r-text",
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            ),
            NodeAlignment(
                pred_id="p-vis",
                ref_id="r-vis",
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            ),
            NodeAlignment(
                pred_id="p-tab",
                ref_id="r-tab",
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            ),
            NodeAlignment(
                pred_id="p-form",
                ref_id="r-form",
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            ),
            NodeAlignment(
                pred_id="p-extra",
                ref_id=None,
                similarity=0.0,
                status=AlignmentStatus.SPURIOUS,
            ),
        ),
    )

    ev = MultiModalGroundingEvaluator(min_iou=0.5)
    res = await ev.evaluate(pred, ref, alignment=alignment)
    metrics = _metric_map(res)
    assert metrics["ag_iou"] == 1.0
    assert metrics["text_iou"] == 1.0
    assert metrics["visual_iou"] == 1.0
    assert metrics["tabular_iou"] == 1.0
    assert metrics["formula_iou"] == 1.0
    assert metrics["verbatim_quote_faithfulness"] == 1.0
    assert metrics["chunk_boundary_split_error_rate"] == 0.0

    # Also succeeds without precomputed GraphAlignment even though len(pred) != len(ref)
    res_no_align = await ev.evaluate(pred, ref)
    assert _metric_map(res_no_align)["ag_iou"] == 1.0


@pytest.mark.asyncio
async def test_grounding_evaluator_flags_fabricated_quotes_and_chunk_boundary_splits() -> (
    None
):
    """Detect fabricated verbatim quotes and omitted gold spans straddling consecutive chunks."""
    c1_text = "Part one introduces mass "
    c2_text = "and acceleration vectors."
    pred = SnapshotGroundingView(
        chunks=[
            L1Chunk(
                id="c1",
                text=c1_text,
                source_doc_id="doc-1",
                sequence_index=0,
                token_count=5,
                text_anchor=TextAnchor(
                    source_doc_id="doc-1", char_start=0, char_end=len(c1_text)
                ),
            ),
            L1Chunk(
                id="c2",
                text=c2_text,
                source_doc_id="doc-1",
                sequence_index=1,
                token_count=4,
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    char_start=len(c1_text),
                    char_end=len(c1_text) + len(c2_text),
                ),
            ),
        ],
        anchored_spans=[
            AnchoredAssertion(
                assertion_id="p-real",
                layer="L3",
                text="mass",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    char_start=20,
                    char_end=24,
                    verbatim_quote="mass",
                ),
            ),
            AnchoredAssertion(
                assertion_id="p-fake",
                layer="L3",
                text="quantum entanglement",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1",
                    char_start=0,
                    char_end=10,
                    verbatim_quote="quantum entanglement never appears here",
                ),
            ),
        ],
    )
    ref = SnapshotGroundingView(
        anchored_spans=[
            AnchoredAssertion(
                assertion_id="r-real",
                layer="L3",
                text="mass",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1", char_start=20, char_end=24
                ),
            ),
            # Straddles boundary at offset len(c1_text) = 25
            AnchoredAssertion(
                assertion_id="r-straddle",
                layer="L3",
                text="mass and acceleration",
                text_anchor=TextAnchor(
                    source_doc_id="doc-1", char_start=20, char_end=41
                ),
            ),
        ]
    )
    alignment = GraphAlignment(
        alignment_id="align-ground-2",
        run_id="run-2",
        dataset_id="ds-2",
        domain=EvaluationDomain.SPAN_GROUNDING,
        aligner_fingerprint="fp",
        node_alignments=(
            NodeAlignment(
                pred_id="p-real",
                ref_id="r-real",
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            ),
            NodeAlignment(
                pred_id="p-fake",
                ref_id=None,
                similarity=0.0,
                status=AlignmentStatus.SPURIOUS,
            ),
            NodeAlignment(
                pred_id=None,
                ref_id="r-straddle",
                similarity=0.0,
                status=AlignmentStatus.OMITTED,
            ),
        ),
    )

    ev = MultiModalGroundingEvaluator()
    res = await ev.evaluate(pred, ref, alignment=alignment)
    metrics = _metric_map(res)
    assert metrics["verbatim_quote_faithfulness"] == 0.5
    assert metrics["chunk_boundary_split_error_rate"] == 1.0
    bucket_counts = {b.bucket: b.count for b in res.error_buckets}
    assert bucket_counts["fabricated_verbatim_quote"] == 1
    assert bucket_counts["chunk_boundary_error"] == 1
    assert res.metadata["fabricated_assertion_ids"] == ["p-fake"]
    assert res.metadata["straddling_omitted_ids"] == ["r-straddle"]
