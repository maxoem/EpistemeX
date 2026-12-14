"""Tests for CalibrationEvaluator, SubgraphRetrievalEvaluator, ClassificationConfusionEvaluator, and end-to-end suite integration."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from episteme_contracts.domain import (
    L1Chunk,
    L2Entity,
    L2Triple,
    SearchResult,
    TextAnchor,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    AlignmentStatus,
    CostLatencyProfile,
    EdgeAlignment,
    EvaluationDomain,
    GraphAlignment,
    NodeAlignment,
    ProvenanceBinding,
)
from episteme_contracts.events import (
    AlignmentCompleted,
    EvaluationCompleted,
    EvaluationStarted,
    EvaluatorSliceCompleted,
    PipelineEvent,
)
from episteme_contracts.events_bus import EventEmitter, EventObserver
from episteme_contracts.schema import DEFAULT_SCHEMA
from episteme_eval.alignment import OptimalBipartiteTripleAligner
from episteme_eval.evaluators import (
    CalibrationEvaluator,
    CalibrationReference,
    ClassificationConfusionEvaluator,
    ClassificationRecord,
    GraphEditRateScorer,
    RetrievalQuerySpec,
    SemanticTripleAlignScorer,
    StrictExactTripleEvaluator,
    SubgraphRetrievalEvaluator,
)
from episteme_eval.hydration import InMemoryEmbeddingGraphReader, RunSnapshot
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotCascadeView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotRetrievalView,
    SnapshotTemporalTrajectoryView,
    SnapshotTheoryNetView,
)
from episteme_eval.orchestration import EvaluationSuiteBuilder


def _metric_map(res: Any) -> dict[str, float]:
    """Index slice metrics by name."""
    return {m.name: m.value for m in res.metrics}


@pytest.mark.asyncio
async def test_calibration_evaluator_invariant_to_random_uuids_and_excludes_owa_splits() -> (
    None
):
    """Verify ECE/ACE/Brier are identical under randomized predicted UUIDs and exclude OWA surplus / SPLIT_PARTITION."""
    gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="gold_a1",
                text="Mass resists acceleration.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                confidence=1.0,
            ),
            TheoryAtom(
                id="gold_a2",
                text="Force equals mass times acceleration.",
                component_type="EmpiricalStatement",
                source_chunk_id="c1",
                confidence=1.0,
            ),
        ],
        relations=[
            TheoryRelation(
                id="gold_r1",
                source_id="gold_a1",
                target_id="gold_a2",
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            )
        ],
    )

    def _make_pred(
        id1: str, id2: str, id_spurious: str, rel_id: str
    ) -> SnapshotArgumentGraphView:
        return SnapshotArgumentGraphView(
            atoms=[
                TheoryAtom(
                    id=id1,
                    text="Mass resists acceleration.",
                    component_type="TheoreticalHypothesis",
                    source_chunk_id="c1",
                    confidence=0.90,
                ),
                TheoryAtom(
                    id=id2,
                    text="Force equals mass times acceleration.",
                    component_type="EmpiricalStatement",
                    source_chunk_id="c1",
                    confidence=0.80,
                ),
                TheoryAtom(
                    id=id_spurious,
                    text="Unrelated fabricated hypothesis.",
                    component_type="TheoreticalHypothesis",
                    source_chunk_id="c1",
                    confidence=0.70,
                ),
            ],
            relations=[
                TheoryRelation(
                    id=rel_id,
                    source_id=id1,
                    target_id=id2,
                    relation_type="SUPPORTS_ARG",
                    calibrated_confidence=0.85,
                    confidence=0.85,
                    scope="local",
                )
            ],
        )

    pred_a = _make_pred("p_a1", "p_a2", "p_sp", "p_r1")
    pred_b = _make_pred(
        f"uuid-{uuid.uuid4()}",
        f"uuid-{uuid.uuid4()}",
        f"uuid-{uuid.uuid4()}",
        f"uuid-{uuid.uuid4()}",
    )

    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.ARGUMENT_HYPERGRAPH)
    cal_ev = CalibrationEvaluator(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH, aligner=aligner
    )
    res_a = await cal_ev.evaluate(pred_a, gold)
    res_b = await cal_ev.evaluate(pred_b, gold)

    ma = _metric_map(res_a)
    mb = _metric_map(res_b)
    assert ma["ece"] == pytest.approx(mb["ece"])
    assert ma["ace"] == pytest.approx(mb["ace"])
    assert ma["mce"] == pytest.approx(mb["mce"])
    assert ma["brier_score"] == pytest.approx(mb["brier_score"])
    assert ma["evaluated_item_count"] == 4.0
    # 3 matched items (0.90, 0.80, 0.85) + 1 spurious (0.70) -> empirical_accuracy = 0.75
    assert ma["empirical_accuracy"] == pytest.approx(0.75)

    # Verify GROUNDED_OWA_SURPLUS and SPLIT_PARTITION exclusion in core_only_owa
    custom_align = GraphAlignment(
        alignment_id="cal-owa",
        run_id="r1",
        dataset_id="d1",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        aligner_fingerprint="fp",
        node_alignments=(
            NodeAlignment(
                pred_id="p_a1",
                ref_id="gold_a1",
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            ),
            NodeAlignment(
                pred_id="p_a2",
                ref_id="gold_a1",
                similarity=0.8,
                status=AlignmentStatus.SPLIT_PARTITION,
            ),
            NodeAlignment(
                pred_id="p_sp",
                ref_id=None,
                similarity=0.0,
                status=AlignmentStatus.GROUNDED_OWA_SURPLUS,
            ),
        ),
        edge_alignments=(
            EdgeAlignment(
                pred_edge_key="p_r1",
                ref_edge_key="gold_r1",
                similarity=1.0,
                status=AlignmentStatus.EXACT,
            ),
        ),
    )
    owa_cal_ev = CalibrationEvaluator(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        completeness_regime="core_only_owa",
        exclude_split_partition=True,
    )
    owa_res = await owa_cal_ev.evaluate(
        pred_a,
        CalibrationReference(gold=gold, owa_surplus_keys=frozenset()),
        alignment=custom_align,
    )
    om = _metric_map(owa_res)
    assert om["evaluated_item_count"] == 2.0
    assert om["excluded_owa_split_count"] == 2.0
    assert om["empirical_accuracy"] == 1.0


@pytest.mark.asyncio
async def test_subgraph_retrieval_requires_embedding_model_resolves_uuids_and_span_containment(
    mock_embedding_model: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify SubgraphRetrievalEvaluator rejects None EmbeddingModel, resolves runtime UUIDs, and scores chunk span containment."""
    with pytest.raises(ValueError, match="requires an explicit EmbeddingModel"):
        SubgraphRetrievalEvaluator(embedding_model=None)

    # 1. Runtime UUID TheoryAtom resolution via GraphAlignment
    rand_atom_id = f"runtime-atom-{uuid.uuid4()}"
    atom = TheoryAtom(
        id=rand_atom_id,
        text="Inertial mass resists acceleration under applied force.",
        component_type="TheoreticalHypothesis",
        source_chunk_id="chunk-long",
    )
    reader_atoms = InMemoryEmbeddingGraphReader(
        theory_atoms=[atom],
        embedding_model=mock_embedding_model,
    )
    view_atoms = SnapshotRetrievalView(
        graph_reader=reader_atoms, cost_profile=CostLatencyProfile()
    )
    queries = [
        RetrievalQuerySpec(
            query_id="q1",
            query_text="inertial mass resists acceleration",
            gold_target_ids=("gold_atom_newton_2",),
        )
    ]
    alignment = GraphAlignment(
        alignment_id="ret-align-1",
        run_id="r1",
        dataset_id="d1",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        aligner_fingerprint="fp",
        node_alignments=(
            NodeAlignment(
                pred_id=rand_atom_id,
                ref_id="gold_atom_newton_2",
                similarity=0.98,
                status=AlignmentStatus.EXACT,
            ),
        ),
    )
    ret_ev = SubgraphRetrievalEvaluator(embedding_model=mock_embedding_model, top_k=10)
    res_atoms = await ret_ev.evaluate(view_atoms, queries, alignment=alignment)
    am = _metric_map(res_atoms)
    assert am["mrr"] == 1.0
    assert am["ndcg_at_10"] == 1.0
    assert am["recall_at_10"] == 1.0

    monkeypatch.setattr(
        reader_atoms,
        "vector_search",
        AsyncMock(
            return_value=[
                SearchResult(
                    node_id="miss",
                    node_name="Distractor",
                    node_label="TheoryAtom",
                    score=0.9,
                ),
                SearchResult(
                    node_id=rand_atom_id,
                    node_name=atom.text,
                    node_label="TheoryAtom",
                    score=0.8,
                ),
            ]
        ),
    )
    ranked = _metric_map(
        await ret_ev.evaluate(view_atoms, queries, alignment=alignment)
    )
    assert ranked["mrr"] == 0.5
    assert ranked["hit_rate_at_1"] == 0.0
    assert ranked["hit_rate_at_3"] == ranked["hit_rate_at_10"] == 1.0
    shorter = SubgraphRetrievalEvaluator(embedding_model=mock_embedding_model, top_k=2)
    restricted = _metric_map(
        await shorter.evaluate(view_atoms, queries, alignment=alignment)
    )
    assert {key for key in restricted if key.startswith("hit_rate_at_")} == {
        "hit_rate_at_1",
        "hit_rate_at_2",
    }

    # 2. Passage-level chunk baseline (400-char chunk enclosing 30-char gold span:
    # raw IoU = 30/400 = 0.075 < 0.5, yet span containment = 30/30 = 1.0 >= 0.8!)
    long_text = (
        "Background paragraph on mechanics. " * 6
        + "F equals mass times acceleration. "
        + "Additional surrounding discussion. " * 6
    )
    gold_start = long_text.index("F equals mass times acceleration.")
    gold_end = gold_start + len("F equals mass times acceleration.")
    chunk = L1Chunk(
        id="chunk-400",
        text=long_text,
        source_doc_id="doc-1",
        sequence_index=0,
        token_count=70,
        text_anchor=TextAnchor(
            source_doc_id="doc-1", char_start=0, char_end=len(long_text)
        ),
    )
    reader_chunks = InMemoryEmbeddingGraphReader(
        chunks=[chunk], embedding_model=mock_embedding_model
    )
    view_chunks = SnapshotRetrievalView(
        graph_reader=reader_chunks, cost_profile=CostLatencyProfile()
    )
    chunk_queries = [
        RetrievalQuerySpec(
            query_id="q-span",
            query_text="F equals mass times acceleration",
            gold_spans=(
                TextAnchor(
                    source_doc_id="doc-1",
                    char_start=gold_start,
                    char_end=gold_end,
                    verbatim_quote="F equals mass times acceleration.",
                ),
            ),
        )
    ]
    res_chunks = await ret_ev.evaluate(view_chunks, chunk_queries)
    cm = _metric_map(res_chunks)
    assert cm["mrr"] == 1.0
    assert cm["recall_at_10"] == 1.0

    # 3. Mixed query with 1 gold_target_id and 2 gold_spans matched by chunks
    # must never produce ndcg_at_10 > 1.0.
    chunk_a = L1Chunk(
        id="chunk-span-a",
        text="Alpha evidence discusses inertial frame invariance.",
        source_doc_id="doc-mixed",
        sequence_index=0,
        token_count=8,
        text_anchor=TextAnchor(source_doc_id="doc-mixed", char_start=0, char_end=50),
    )
    chunk_b = L1Chunk(
        id="chunk-span-b",
        text="Beta evidence discusses force proportional to acceleration.",
        source_doc_id="doc-mixed",
        sequence_index=1,
        token_count=8,
        text_anchor=TextAnchor(source_doc_id="doc-mixed", char_start=50, char_end=109),
    )
    mixed_reader = InMemoryEmbeddingGraphReader(
        chunks=[chunk_a, chunk_b], embedding_model=mock_embedding_model
    )
    mixed_view = SnapshotRetrievalView(
        graph_reader=mixed_reader, cost_profile=CostLatencyProfile()
    )
    mixed_queries = [
        RetrievalQuerySpec(
            query_id="q-mixed",
            query_text="inertial frame force acceleration",
            gold_target_ids=("gold_single_atom",),
            gold_spans=(
                TextAnchor(
                    source_doc_id="doc-mixed",
                    char_start=0,
                    char_end=50,
                    verbatim_quote="Alpha evidence discusses inertial frame invariance.",
                ),
                TextAnchor(
                    source_doc_id="doc-mixed",
                    char_start=50,
                    char_end=109,
                    verbatim_quote="Beta evidence discusses force proportional to acceleration.",
                ),
            ),
        )
    ]
    res_mixed = await ret_ev.evaluate(mixed_view, mixed_queries)
    mm = _metric_map(res_mixed)
    assert 0.0 < mm["ndcg_at_10"] <= 1.0
    assert 0.0 < mm["recall_at_10"] <= 1.0


@pytest.mark.asyncio
async def test_classification_confusion_evaluator_matrices_mcc_and_faithfulness() -> (
    None
):
    """Verify (K+2)x(K+2) OMITTED/SPURIOUS matrix, Gorodkin MCC, aligned_recall_coverage, and 2x2 faithfulness."""
    records = [
        ClassificationRecord(
            item_id="i1", gold_label="Claim", pred_label="Claim", evidence_grounded=True
        ),
        ClassificationRecord(
            item_id="i2",
            gold_label="Claim",
            pred_label="Claim",
            evidence_grounded=False,
        ),
        ClassificationRecord(
            item_id="i3",
            gold_label="Premise",
            pred_label="Premise",
            evidence_grounded=True,
        ),
        ClassificationRecord(
            item_id="i4",
            gold_label="Premise",
            pred_label="Claim",
            evidence_grounded=False,
        ),
        ClassificationRecord(
            item_id="i5", gold_label="MajorClaim", pred_label=None
        ),  # OMITTED
        ClassificationRecord(
            item_id="i6", gold_label=None, pred_label="Premise", evidence_grounded=False
        ),  # SPURIOUS
    ]
    ev = ClassificationConfusionEvaluator(
        task="records",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        labels=("MajorClaim", "Claim", "Premise"),
    )
    res = await ev.evaluate(records)
    m = _metric_map(res)

    assert len(res.confusion_matrices) == 1
    cm = res.confusion_matrices[0]
    assert cm.labels == ("MajorClaim", "Claim", "Premise")
    assert cm.unconditioned_labels == (
        "MajorClaim",
        "Claim",
        "Premise",
        "OMITTED",
        "SPURIOUS",
    )
    assert len(cm.matrix) == 3
    assert len(cm.unconditioned_matrix) == 5
    # 4 aligned gold items out of 5 total gold items -> 0.8
    assert cm.aligned_recall_coverage == pytest.approx(0.8)
    assert m["aligned_recall_coverage"] == pytest.approx(0.8)
    # Conditioned accuracy: 3 / 4 = 0.75
    assert cm.accuracy == pytest.approx(0.75)
    assert m["matthews_corrcoef"] == pytest.approx(cm.matthews_corrcoef)
    assert m["unconditioned_matthews_corrcoef"] < cm.matthews_corrcoef
    assert cm.top_confusions == (("Premise", "Claim", 1),)

    assert len(res.faithfulness_matrices) == 1
    fm = res.faithfulness_matrices[0]
    assert fm.correct_and_grounded == 2
    assert fm.correct_and_ungrounded == 1
    assert fm.incorrect_and_grounded == 0
    assert fm.incorrect_and_ungrounded == 1
    assert fm.unfaithful_shortcut_rate == pytest.approx(1.0 / 3.0)
    assert fm.grounded_accuracy == pytest.approx(0.5)

    # Also verify view-based IntensionalMode confusion matrix
    arg_gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="g1",
                text="A",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="g2",
                text="B",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                intensional_mode="attributed",
            ),
            TheoryAtom(
                id="g3",
                text="C",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                intensional_mode="suppositional",
            ),
            TheoryAtom(
                id="g4",
                text="D",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                intensional_mode="historical",
            ),
        ]
    )
    mode_ev = ClassificationConfusionEvaluator(task="intensional_mode")
    mode_res = await mode_ev.evaluate(arg_gold, arg_gold)
    assert _metric_map(mode_res)["accuracy"] == 1.0
    assert _metric_map(mode_res)["matthews_corrcoef"] == pytest.approx(1.0)


class _RecordingObserver(EventObserver):
    """Minimal in-memory event observer for suite integration testing."""

    def __init__(self) -> None:
        self.events: list[PipelineEvent] = []

    def on_event(self, event: PipelineEvent) -> None:
        self.events.append(event)


class _InMemoryEventEmitter(EventEmitter):
    """Minimal in-memory event emitter for suite integration testing."""

    def __init__(self) -> None:
        self._observers: list[EventObserver] = []
        self.events: list[PipelineEvent] = []

    def emit(self, event: PipelineEvent) -> None:
        self.events.append(event)
        for obs in self._observers:
            obs.on_event(event)

    def register_observer(self, observer: EventObserver) -> None:
        self._observers.append(observer)

    def unregister_observer(self, observer: EventObserver) -> None:
        self._observers = [o for o in self._observers if o is not observer]

    def flush(self) -> None:
        for obs in self._observers:
            obs.flush()

    def get_observer_telemetry(self) -> dict[str, Any]:
        return {"events_delivered": {}, "observer_errors": {}}


@pytest.mark.asyncio
async def test_wp3_evaluators_integrate_with_suite_builder_cache_and_observability(
    tmp_path: Path,
) -> None:
    """Verify WP-2 + WP-3 composition via EvaluationSuiteBuilder, GraphAlignmentCache, and lifecycle events."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Person", name="Kant", confidence=1.0),
            L2Entity(id="g2", label="Person", name="Hume", confidence=1.0),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="REFUTES",
                object_id="g2",
                confidence=1.0,
                scope="global",
            )
        ],
    )
    pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p1", label="Person", name="Kant", confidence=0.92),
            L2Entity(id="p2", label="Person", name="Hume", confidence=0.91),
        ],
        global_triples=[
            L2Triple(
                subject_id="p1",
                predicate="REFUTES",
                object_id="p2",
                confidence=0.90,
                scope="global",
            )
        ],
    )

    snapshot = RunSnapshot(
        run_id="wp3-int-run",
        manifest=None,
        provenance=ProvenanceBinding(run_id="wp3-int-run", authoritative=True),
        cost_profile=CostLatencyProfile(billed_prompt_tokens=100),
        schema=DEFAULT_SCHEMA,
        grounding=SnapshotGroundingView(),
        knowledge_graph=pred,
        argument_graph=SnapshotArgumentGraphView(),
        theory_net=SnapshotTheoryNetView(theory_net=TheoryNet(atoms=[], relations=[])),
        cascade=SnapshotCascadeView(),
        retrieval=SnapshotRetrievalView(
            graph_reader=InMemoryEmbeddingGraphReader(),
            cost_profile=CostLatencyProfile(billed_prompt_tokens=100),
        ),
        temporal_trajectory=SnapshotTemporalTrajectoryView(),
    )

    observer = _RecordingObserver()
    emitter = _InMemoryEventEmitter()
    emitter.register_observer(observer)

    suite = (
        EvaluationSuiteBuilder()
        .with_alignment_cache(tmp_path / "reports")
        .with_event_emitter(emitter)
        .with_aligner(
            OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
        )
        .with_evaluator(StrictExactTripleEvaluator())
        .with_evaluator(SemanticTripleAlignScorer())
        .with_evaluator(GraphEditRateScorer())
        .with_evaluator(CalibrationEvaluator(domain=EvaluationDomain.KNOWLEDGE_GRAPH))
        .with_evaluator(ClassificationConfusionEvaluator(task="entity_type"))
        .build()
    )

    report = await suite.evaluate_snapshot(
        snapshot,
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold},
        dataset_id="wp3-smoke",
    )
    assert report.outcome == "pass"
    assert len(report.slices) == 5
    assert "evaluator.strict_exact_triple" in report.provenance.evaluator_fingerprints
    assert "evaluator.semantic_triple_align" in report.provenance.evaluator_fingerprints
    assert "evaluator.graph_edit_rate" in report.provenance.evaluator_fingerprints
    assert "evaluator.calibration" in report.provenance.evaluator_fingerprints
    assert (
        "evaluator.classification_confusion_entity_type"
        in report.provenance.evaluator_fingerprints
    )

    event_types = [type(e) for e in observer.events]
    assert EvaluationStarted in event_types
    assert AlignmentCompleted in event_types
    assert event_types.count(EvaluatorSliceCompleted) == 5
    assert EvaluationCompleted in event_types
