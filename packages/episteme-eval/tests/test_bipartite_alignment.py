"""Adversarial unit tests for 3-pass Kuhn-Munkres ``OptimalBipartiteTripleAligner``."""

from __future__ import annotations

import numpy as np
import pytest
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
    Measurement,
    TextAnchor,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import AlignmentStatus, EvaluationDomain
from episteme_contracts.schema import DEFAULT_SCHEMA
from episteme_eval.alignment import (
    OptimalBipartiteTripleAligner,
    compute_roc_auc,
    compute_split_tolerant_node_prf,
    compute_strict_node_prf,
    compute_token_overlap_soft_f1,
    solve_cardinality_prioritized_assignment,
)
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotKnowledgeGraphView,
)


def test_cardinality_prioritized_solver_beats_greedy_and_surplus_subtraction() -> None:
    """Verify exact (C + S) assignment strictly prioritizes |M| then sum(S_ij)."""
    # Row 0 prefers Col 0 (0.95) over Col 1 (0.72), while Row 1 can ONLY match Col 0 (0.70 >= tau=0.60).
    # Greedy picks (0,0) leaving Row 1 unmatched (|M|=1, sum=0.95).
    # Naive surplus subtraction (W = max(0, S - 0.6)) gives (0,0)=0.35 > (0,1)+(1,0)=0.12+0.10=0.22 -> |M|=1.
    # Lexicographic (C + S) finds {(0,1), (1,0)} with |M|=2, sum=1.42!
    sim = np.array(
        [
            [0.95, 0.72],
            [0.70, 0.10],
        ],
        dtype=np.float64,
    )
    matches = solve_cardinality_prioritized_assignment(sim, threshold=0.60)
    assert [(r, c) for r, c, _ in matches] == [(0, 1), (1, 0)]


@pytest.mark.asyncio
async def test_duplicate_predicted_edges_yield_one_match_and_k_minus_one_spurious() -> (
    None
):
    """Duplicating a predicted edge k times against 1 gold edge yields 1 match and k-1 SPURIOUS."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Person", name="Kant"),
            L2Entity(id="g2", label="Person", name="Hume"),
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
            L2Entity(id="p1", label="Person", name="Kant"),
            L2Entity(id="p2", label="Person", name="Hume"),
        ],
        global_triples=[
            L2Triple(
                subject_id="p1",
                predicate="REFUTES",
                object_id="p2",
                confidence=0.9,
                scope="global",
            )
            for _ in range(4)
        ],
    )
    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
    alignment = await aligner.align(pred, gold, run_id="r-dup", dataset_id="d-dup")

    matched = [
        e
        for e in alignment.edge_alignments
        if e.status in {AlignmentStatus.EXACT, AlignmentStatus.SOFT_MATCH}
    ]
    spurious = [
        e for e in alignment.edge_alignments if e.status == AlignmentStatus.SPURIOUS
    ]
    assert len(matched) == 1
    assert len(spurious) == 3

    standalone_matched = [
        e
        for e in alignment.standalone_edge_alignments
        if e.status in {AlignmentStatus.EXACT, AlignmentStatus.SOFT_MATCH}
    ]
    standalone_spurious = [
        e
        for e in alignment.standalone_edge_alignments
        if e.status == AlignmentStatus.SPURIOUS
    ]
    assert len(standalone_matched) == 1
    assert len(standalone_spurious) == 3


@pytest.mark.asyncio
async def test_kant_refutes_hume_not_equal_newton_refutes_descartes() -> None:
    """Adversarial check: identical predicate with disjoint entities yields 0 matches and Soft F1 == 0.0."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Person", name="Immanuel Kant"),
            L2Entity(id="g2", label="Person", name="David Hume"),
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
            L2Entity(id="p1", label="Person", name="Isaac Newton"),
            L2Entity(id="p2", label="Person", name="Rene Descartes"),
        ],
        global_triples=[
            L2Triple(
                subject_id="p1",
                predicate="REFUTES",
                object_id="p2",
                confidence=0.9,
                scope="global",
            )
        ],
    )
    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
    alignment = await aligner.align(pred, gold)

    assert all(
        e.status in {AlignmentStatus.SPURIOUS, AlignmentStatus.OMITTED}
        for e in alignment.edge_alignments
    )
    assert all(
        e.status in {AlignmentStatus.SPURIOUS, AlignmentStatus.OMITTED}
        for e in alignment.standalone_edge_alignments
    )
    assert all(e.similarity == 0.0 for e in alignment.unthresholded_edge_alignments)
    assert all(
        e.similarity == 0.0 for e in alignment.unthresholded_standalone_edge_alignments
    )
    overlap = compute_token_overlap_soft_f1(pred, gold)
    assert overlap.full_overlap_f1 == 0.0
    assert overlap.half_overlap_f1 == 0.0
    assert overlap.continuous_f1 == 0.0


@pytest.mark.asyncio
async def test_symmetric_inverse_dedup_and_asymmetric_directionality_inversion() -> (
    None
):
    """Symmetric/inverse mirrors deduplicate while reversed asymmetric edges flag directionality_inversion_rate."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="a", label="Concept", name="Inertia"),
            L2Entity(id="b", label="Concept", name="Momentum"),
            L2Entity(id="c", label="Concept", name="Physics"),
            L2Entity(id="d", label="Concept", name="Mechanics"),
        ],
        global_triples=[
            L2Triple(
                subject_id="a",
                predicate="CONTRADICTS",
                object_id="b",
                confidence=1.0,
                scope="global",
            ),
            L2Triple(
                subject_id="c",
                predicate="PART_OF",
                object_id="d",
                confidence=1.0,
                scope="global",
            ),
            L2Triple(
                subject_id="d",
                predicate="SUBCLASS_OF",
                object_id="c",
                confidence=1.0,
                scope="global",
            ),
        ],
    )
    # Predicted emits BOTH symmetric orientations (a,CONTRADICTS,b)&(b,CONTRADICTS,a),
    # BOTH inverse orientations (c,PART_OF,d)&(d,HAS_PART,c),
    # and REVERSED asymmetric (c,SUBCLASS_OF,d) instead of (d,SUBCLASS_OF,c).
    pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="pa", label="Concept", name="Inertia"),
            L2Entity(id="pb", label="Concept", name="Momentum"),
            L2Entity(id="pc", label="Concept", name="Physics"),
            L2Entity(id="pd", label="Concept", name="Mechanics"),
        ],
        global_triples=[
            L2Triple(
                subject_id="pa",
                predicate="CONTRADICTS",
                object_id="pb",
                confidence=0.9,
                scope="global",
            ),
            L2Triple(
                subject_id="pb",
                predicate="CONTRADICTS",
                object_id="pa",
                confidence=0.9,
                scope="global",
            ),
            L2Triple(
                subject_id="pc",
                predicate="PART_OF",
                object_id="pd",
                confidence=0.9,
                scope="global",
            ),
            L2Triple(
                subject_id="pd",
                predicate="HAS_PART",
                object_id="pc",
                confidence=0.9,
                scope="global",
            ),
            L2Triple(
                subject_id="pc",
                predicate="SUBCLASS_OF",
                object_id="pd",
                confidence=0.9,
                scope="global",
            ),
        ],
    )
    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
    alignment = await aligner.align(pred, gold)

    matched = [
        e
        for e in alignment.edge_alignments
        if e.status in {AlignmentStatus.EXACT, AlignmentStatus.SOFT_MATCH}
    ]
    # CONTRADICTS and PART_OF/HAS_PART match cleanly; reversed SUBCLASS_OF fails in both modes
    assert len(matched) == 2
    standalone_matched = [
        e
        for e in alignment.standalone_edge_alignments
        if e.status in {AlignmentStatus.EXACT, AlignmentStatus.SOFT_MATCH}
    ]
    assert len(standalone_matched) == 2
    # Asymmetric predicted edges: PART_OF/HAS_PART (1 canonical edge) + reversed SUBCLASS_OF (1) = 2 -> 1/2 = 0.5
    assert alignment.directionality_inversion_rate == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_higher_order_undercuts_and_dual_mode_decoupling() -> None:
    """Verify Pass-2b higher-order UNDERCUTS (target_kind='edge') and standalone mode decoupling."""
    gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="g-p1",
                text="Observations show perihelion precession",
                component_type="ObservationUnit",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g-p2",
                text="Solar oblateness is negligible",
                component_type="EmpiricalStatement",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g-t",
                text="Newtonian gravity accounts for Mercury orbit",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g-u",
                text="Relativistic spacetime curvature alters perihelion shift",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
        ],
        relations=[
            TheoryRelation(
                id="g-inf-1",
                premise_ids=("g-p1", "g-p2"),
                target_id="g-t",
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="g-undercut-1",
                source_id="g-u",
                target_id="g-inf-1",
                undercuts_relation_id="g-inf-1",
                relation_type="UNDERCUTS",
                confidence=1.0,
                scope="local",
            ),
        ],
    )
    pred = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="p-p1",
                text="Observations show perihelion precession",
                component_type="ObservationUnit",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p-p2",
                text="Solar oblateness is negligible",
                component_type="EmpiricalStatement",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p-t",
                text="Newtonian gravity accounts for Mercury orbit",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p-u",
                text="Relativistic spacetime curvature alters perihelion shift",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
        ],
        relations=[
            TheoryRelation(
                id="p-inf-1",
                premise_ids=("p-p1", "p-p2"),
                target_id="p-t",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
            TheoryRelation(
                id="p-undercut-1",
                source_id="p-u",
                target_id="p-inf-1",
                undercuts_relation_id="p-inf-1",
                relation_type="UNDERCUTS",
                confidence=0.9,
                scope="local",
            ),
        ],
    )
    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.ARGUMENT_HYPERGRAPH)
    alignment = await aligner.align(pred, gold)

    pass2a = [e for e in alignment.edge_alignments if e.target_kind == "node"]
    pass2b = [e for e in alignment.edge_alignments if e.target_kind == "edge"]
    assert len(pass2a) == 1
    assert pass2a[0].pred_premise_ids == ("p-p1", "p-p2")
    assert pass2a[0].status == AlignmentStatus.EXACT
    assert len(pass2b) == 1
    assert pass2b[0].pred_target_id == "p-inf-1"
    assert pass2b[0].ref_target_id == "g-inf-1"
    assert pass2b[0].status == AlignmentStatus.EXACT


class _StubNLIVerifier:
    """Deterministic stub NLIVerifier confirming atomic split entailment."""

    def fingerprint(self) -> str:
        return "stub-nli-v1"

    def predict_nli(
        self, pairs: list[tuple[str, str]]
    ) -> list[tuple[float, float, float]]:
        return [
            (0.92, 0.05, 0.03)
            if "mass" in hyp.lower() or "acceleration" in hyp.lower()
            else (0.1, 0.8, 0.1)
            for _prem, hyp in pairs
        ]


@pytest.mark.asyncio
async def test_split_partition_tolerance_and_recall_cap_at_one() -> None:
    """Verify deterministic SPLIT_PARTITION excludes FPs in P_split while capping Recall at 1.0."""
    gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="g1",
                text="Force depends on mass and acceleration",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc1", char_start=0, char_end=100
                ),
            )
        ],
    )
    pred = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="p1",
                text="Force depends on mass",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="doc1", char_start=0, char_end=50),
            ),
            TheoryAtom(
                id="p2",
                text="Force depends on acceleration",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(
                    source_doc_id="doc1", char_start=50, char_end=100
                ),
            ),
        ],
    )
    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        node_sim_threshold=0.50,
        nli_verifier=_StubNLIVerifier(),
    )
    alignment = await aligner.align(pred, gold)

    statuses = {
        entry.pred_id: entry.status
        for entry in alignment.node_alignments
        if entry.pred_id
    }
    assert AlignmentStatus.SPLIT_PARTITION in statuses.values()

    strict_prf = compute_strict_node_prf(alignment)
    split_prf = compute_split_tolerant_node_prf(alignment)
    assert strict_prf.precision == pytest.approx(0.5)
    assert strict_prf.recall == pytest.approx(1.0)
    assert split_prf.precision == pytest.approx(1.0)
    assert split_prf.recall == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_signed_2hop_enthymeme_equivalence_forbids_double_negative_and_anchored() -> (
    None
):
    """Allow +o+ -> + and +o- -> - across unanchored implicit enthymemes; forbid -o- and anchored."""
    gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="g-a",
                text="Premise Alpha",
                component_type="ObservationUnit",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g-b",
                text="Hypothesis Beta",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g-c",
                text="Claim Gamma",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g-d",
                text="Claim Delta",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g-e",
                text="Claim Epsilon",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
        ],
        relations=[
            TheoryRelation(
                id="g-pos",
                source_id="g-a",
                target_id="g-b",
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="g-neg",
                source_id="g-b",
                target_id="g-c",
                relation_type="ATTACKS",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="g-dblneg",
                source_id="g-c",
                target_id="g-d",
                relation_type="ATTACKS",
                confidence=1.0,
                scope="local",
            ),
            TheoryRelation(
                id="g-anch",
                source_id="g-d",
                target_id="g-e",
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            ),
        ],
    )
    pred = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="p-a",
                text="Premise Alpha",
                component_type="ObservationUnit",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p-b",
                text="Hypothesis Beta",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p-c",
                text="Claim Gamma",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p-d",
                text="Claim Delta",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p-e",
                text="Claim Epsilon",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            # Unanchored implicit enthymemes
            TheoryAtom(
                id="ac_enthymeme_1",
                text="Implicit warrant 1",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="ac_enthymeme_2",
                text="Implicit warrant 2",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="ac_enthymeme_3",
                text="Implicit warrant 3",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            # Anchored intermediate atom (must NOT qualify for 2-hop equivalence)
            TheoryAtom(
                id="ac_enthymeme_4",
                text="Explicitly anchored warrant",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="doc1", char_start=0, char_end=10),
            ),
        ],
        relations=[
            # + o + -> + (allowed -> matches g-pos)
            TheoryRelation(
                source_id="p-a",
                target_id="ac_enthymeme_1",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
            TheoryRelation(
                source_id="ac_enthymeme_1",
                target_id="p-b",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
            # + o - -> - (allowed -> matches g-neg)
            TheoryRelation(
                source_id="p-b",
                target_id="ac_enthymeme_2",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
            TheoryRelation(
                source_id="ac_enthymeme_2",
                target_id="p-c",
                relation_type="ATTACKS",
                confidence=0.9,
                scope="local",
            ),
            # - o - -> FORBIDDEN (must NOT match g-dblneg!)
            TheoryRelation(
                source_id="p-c",
                target_id="ac_enthymeme_3",
                relation_type="ATTACKS",
                confidence=0.9,
                scope="local",
            ),
            TheoryRelation(
                source_id="ac_enthymeme_3",
                target_id="p-d",
                relation_type="ATTACKS",
                confidence=0.9,
                scope="local",
            ),
            # Anchored intermediate -> FORBIDDEN (must NOT match g-anch!)
            TheoryRelation(
                source_id="p-d",
                target_id="ac_enthymeme_4",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
            TheoryRelation(
                source_id="ac_enthymeme_4",
                target_id="p-e",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
        ],
    )
    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.ARGUMENT_HYPERGRAPH)
    alignment = await aligner.align(pred, gold)

    matched_refs = {
        e.ref_edge_key
        for e in alignment.edge_alignments
        if e.status in {AlignmentStatus.EXACT, AlignmentStatus.SOFT_MATCH}
    }
    assert matched_refs == {"g-pos", "g-neg"}
    omitted_refs = {
        e.ref_edge_key
        for e in alignment.edge_alignments
        if e.status == AlignmentStatus.OMITTED
    }
    assert omitted_refs == {"g-dblneg", "g-anch"}


@pytest.mark.asyncio
async def test_dual_mode_decouples_standalone_from_entity_linking_misses() -> None:
    """Standalone contextualized alignment matches paraphrased triples even when Pass-1 entity linking misses."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Concept", name="Newtonian Gravitational Law"),
            L2Entity(id="g2", label="Concept", name="Planetary Orbit"),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="IMPLIES",
                object_id="g2",
                confidence=1.0,
                scope="global",
            )
        ],
    )
    pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p1", label="Concept", name="Newtonian Gravity Law"),
            L2Entity(id="p2", label="Concept", name="Planetary Orbit"),
        ],
        global_triples=[
            L2Triple(
                subject_id="p1",
                predicate="IMPLIES",
                object_id="p2",
                confidence=0.9,
                scope="global",
            )
        ],
    )
    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        node_sim_threshold=0.95,
        edge_sim_threshold=0.55,
    )
    alignment = await aligner.align(pred, gold)

    graph_matched = [
        e
        for e in alignment.edge_alignments
        if e.status in {AlignmentStatus.EXACT, AlignmentStatus.SOFT_MATCH}
    ]
    standalone_matched = [
        e
        for e in alignment.standalone_edge_alignments
        if e.status in {AlignmentStatus.EXACT, AlignmentStatus.SOFT_MATCH}
    ]
    assert len(graph_matched) == 0
    assert len(standalone_matched) == 1


@pytest.mark.asyncio
async def test_pass3_attributes_curation_overrides_calibration_and_token_overlap() -> (
    None
):
    """Verify ROC-AUC calibration, Pass-3 AttributeAgreementMatrix, curation masks, and TokenOverlap anchor."""
    assert compute_roc_auc([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1]) == pytest.approx(1.0)

    aligner_cal, node_cal, edge_cal = await OptimalBipartiteTripleAligner.calibrated(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH
    )
    assert node_cal.roc_auc >= 0.9
    assert edge_cal.roc_auc >= 0.9
    assert set(node_cal.topics) == {
        "molecular_biology",
        "macroeconomics",
        "geomorphology",
        "constitutional_law",
    }

    gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="g1",
                text="Force equals mass times acceleration",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                intensional_mode="asserted",
                scope_type="Essentieller Allsatz",
                epistemic_status="Synthetisch",
                measurements=[Measurement(dimension="mass", value=1.0, unit="kg")],
            ),
            TheoryAtom(
                id="g2",
                text="Aether carries electromagnetic waves",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                intensional_mode="attributed",
                attributed_to="Lorentz",
            ),
        ],
        relations=[
            TheoryRelation(
                id="gr1",
                source_id="g1",
                target_id="g2",
                relation_type="ATTACKS",
                confidence=1.0,
                scope="local",
            )
        ],
    )
    pred = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="p1",
                text="Net force equals m times a",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                intensional_mode="asserted",
                scope_type="Lokalisierter Allsatz",
                epistemic_status="Synthetisch",
                measurements=[Measurement(dimension="mass", value=1.0, unit="kg")],
            ),
            TheoryAtom(
                id="p2",
                text="Aether carries electromagnetic waves",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                intensional_mode="asserted",  # mismatch with attributed
            ),
        ],
        relations=[
            TheoryRelation(
                id="pr1",
                source_id="p1",
                target_id="p2",
                relation_type="ATTACKS",
                confidence=0.9,
                scope="local",
            )
        ],
    )

    # Curation ledger: force p1->g1 (must_link) and forbid p2->g2 (cannot_link)
    ledger = EpistemicCurationLedger(
        must_link_entities={("p1", "g1")},
        cannot_link_entities={("p2", "g2")},
    )
    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        node_sim_threshold=aligner_cal.node_sim_threshold,
        edge_sim_threshold=aligner_cal.edge_sim_threshold,
        curation_ledger=ledger,
    )
    alignment = await aligner.align(pred, gold)
    by_pred = {n.pred_id: n for n in alignment.node_alignments if n.pred_id}
    assert by_pred["p1"].status == AlignmentStatus.CURATED_MATCH
    assert by_pred["p1"].ref_id == "g1"
    assert by_pred["p2"].status == AlignmentStatus.SPURIOUS

    # Pass-3 AttributeAgreementMatrix populated with residuals and coverage recall
    assert alignment.attribute_agreement is not None
    assert "scope_type" in alignment.attribute_agreement.node_fields
    assert (
        alignment.attribute_agreement.node_fields["scope_type"].exact_agreement_rate
        == 0.0
    )
    assert (
        alignment.attribute_agreement.node_fields["measurements"].exact_agreement_rate
        == 1.0
    )
    assert 0.0 < alignment.attribute_agreement.aligned_coverage_recall < 1.0

    # Zero-embedding Token-Overlap anchor
    tok_anchor = compute_token_overlap_soft_f1(pred, gold, schema=DEFAULT_SCHEMA)
    assert tok_anchor.half_overlap_f1 >= tok_anchor.full_overlap_f1


@pytest.mark.asyncio
async def test_calibrated_thresholds_pick_separation_midpoint_not_floor() -> None:
    """Verify ROC-AUC calibrator picks the positive/negative margin midpoint instead of min_threshold=0.25."""

    class _ParaphraseStubEmbedder:
        model_name = "paraphrase-stub-v1"

        @staticmethod
        def _vec(text: str) -> list[float]:
            low = text.lower()
            topics = [
                (
                    "polymerase",
                    "rna",
                    "splice",
                    "intron",
                    "protease",
                    "capsid",
                    "mrna",
                    "ribosom",
                    "helicase",
                    "ubiquitin",
                    "histone",
                    "insulin",
                    "glucagon",
                ),
                (
                    "central bank",
                    "bond",
                    "yield",
                    "inflation",
                    "fiscal",
                    "credit",
                    "tariff",
                    "wage",
                    "sovereign",
                ),
                (
                    "alluvial",
                    "glacial",
                    "moraine",
                    "karst",
                    "limestone",
                    "river",
                    "stream",
                    "permafrost",
                    "coastal",
                ),
                (
                    "judicial",
                    "legislative",
                    "due process",
                    "supremacy",
                    "preemption",
                    "prior restraint",
                    "habeas",
                    "executive",
                ),
            ]
            vec = [0.05] * len(topics)
            for idx, keys in enumerate(topics):
                if any(k in low for k in keys):
                    vec[idx] = 1.0
            return vec

        async def aget_text_embedding(self, text: str) -> list[float]:
            return self._vec(text)

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [self._vec(t) for t in texts]

    _, node_cal, edge_cal = await OptimalBipartiteTripleAligner.calibrated(
        embedding_model=_ParaphraseStubEmbedder(),
        fixture_version="v1",
    )
    assert node_cal.threshold > 0.25
    assert edge_cal.threshold > 0.25
    assert node_cal.roc_auc >= 0.90
    assert edge_cal.roc_auc >= 0.90


@pytest.mark.asyncio
async def test_duplicate_split_partition_and_full_coverage_primary_are_spurious() -> (
    None
):
    """Duplicate split siblings and splits under wholly covered gold spans must be SPURIOUS."""
    gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="g1",
                text="Force depends on mass and acceleration",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="d1", char_start=0, char_end=100),
            )
        ]
    )
    pred_dup = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="p1",
                text="Force depends on mass",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="d1", char_start=0, char_end=50),
            ),
            TheoryAtom(
                id="p2",
                text="Force depends on acceleration",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="d1", char_start=50, char_end=100),
            ),
            TheoryAtom(
                id="p3_dup",
                text="Force depends on acceleration",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="d1", char_start=50, char_end=100),
            ),
        ]
    )
    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH, node_sim_threshold=0.50
    )
    res_dup = await aligner.align(pred_dup, gold)
    by_pred = {n.pred_id: n.status for n in res_dup.node_alignments if n.pred_id}
    assert by_pred["p2"] == AlignmentStatus.SPLIT_PARTITION
    assert by_pred["p3_dup"] == AlignmentStatus.SPURIOUS
    assert compute_split_tolerant_node_prf(res_dup).precision == pytest.approx(
        2.0 / 3.0
    )

    # If p1 already covers 100% of gold span, a sub-span p2 is SPURIOUS (not SPLIT_PARTITION)
    pred_full = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="p1",
                text="Force depends on mass and acceleration",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="d1", char_start=0, char_end=100),
            ),
            TheoryAtom(
                id="p2",
                text="Force depends on mass",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                text_anchor=TextAnchor(source_doc_id="d1", char_start=0, char_end=50),
            ),
        ]
    )
    res_full = await aligner.align(pred_full, gold)
    full_statuses = {n.pred_id: n.status for n in res_full.node_alignments if n.pred_id}
    assert full_statuses["p1"] == AlignmentStatus.EXACT
    assert full_statuses["p2"] == AlignmentStatus.SPURIOUS


@pytest.mark.asyncio
async def test_l2_triple_edge_key_scope_aliases_and_unthresholded_2hop() -> None:
    """Verify canonical l2_triple_edge_key, EdgeAlignment.scope, one-sided inverse dedup, and unthresholded 2-hop."""
    from episteme_contracts.evaluation import l2_triple_edge_key
    from episteme_contracts.schema import SchemaConfig

    one_sided_schema = SchemaConfig(
        relation_types=["PART_OF", "HAS_PART"],
        symmetric_relations=frozenset(),
        inverse_relations={"HAS_PART": "PART_OF"},
    )
    t_part = L2Triple(
        subject_id="p1",
        predicate="PART_OF",
        object_id="p2",
        confidence=0.9,
        scope="local",
    )
    t_has = L2Triple(
        subject_id="p2",
        predicate="HAS_PART",
        object_id="p1",
        confidence=0.9,
        scope="local",
    )
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Concept", name="Electron"),
            L2Entity(id="g2", label="Concept", name="Atom"),
        ],
        local_triples=[
            L2Triple(
                subject_id="g1",
                predicate="PART_OF",
                object_id="g2",
                confidence=1.0,
                scope="local",
            )
        ],
    )
    pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p1", label="Concept", name="Electron"),
            L2Entity(id="p2", label="Concept", name="Atom"),
        ],
        local_triples=[t_part, t_has],
    )
    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        schema=one_sided_schema,
        triple_scope="local",
    )
    alignment = await aligner.align(pred, gold)
    assert len(alignment.edge_alignments) == 1
    assert alignment.edge_alignments[0].scope == "local"
    assert alignment.is_matched_pred_edge(l2_triple_edge_key(t_part)) is True
    assert alignment.is_matched_pred_edge(l2_triple_edge_key(t_has)) is True

    # Unthresholded 2-hop enthymeme bridge retained even when edge_sim_threshold is unattainably high
    arg_gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="ga",
                text="Premise Alpha",
                component_type="ObservationUnit",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="gb",
                text="Claim Beta",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
        ],
        relations=[
            TheoryRelation(
                id="gr1",
                source_id="ga",
                target_id="gb",
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            )
        ],
    )
    arg_pred = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="pa",
                text="Premise Alpha observed",
                component_type="ObservationUnit",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="pb",
                text="Claim Beta holds",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="ac_enthymeme_mid",
                text="Implicit bridge",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            ),
        ],
        relations=[
            TheoryRelation(
                id="pr_in",
                source_id="pa",
                target_id="ac_enthymeme_mid",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
            TheoryRelation(
                id="pr_out",
                source_id="ac_enthymeme_mid",
                target_id="pb",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            ),
        ],
    )
    strict_thresh_aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        node_sim_threshold=0.5,
        edge_sim_threshold=0.98,
    )
    arg_align = await strict_thresh_aligner.align(arg_pred, arg_gold)
    # Thresholded pass drops unmatched bridge -> pr_in & pr_out remain SPURIOUS
    assert all(
        e.ref_edge_key != "gr1" or e.status == AlignmentStatus.OMITTED
        for e in arg_align.edge_alignments
    )
    # Unthresholded pass still retains the 2-hop bridge match!
    assert any(
        e.ref_edge_key == "gr1" and e.pred_edge_key is not None and e.similarity > 0.7
        for e in arg_align.unthresholded_edge_alignments
    )

    # Normal thresholded 2-hop resolves constituent keys via edge_key_aliases
    normal_aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        node_sim_threshold=0.5,
        edge_sim_threshold=0.5,
    )
    arg_align_ok = await normal_aligner.align(arg_pred, arg_gold)
    assert arg_align_ok.is_matched_pred_edge("pr_in") is True
    assert arg_align_ok.is_matched_pred_edge("pr_out") is True
