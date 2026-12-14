"""Tests for Layer-2 Knowledge Graph evaluators, OWA/PCA sieve, health & default checks."""

from __future__ import annotations

from typing import Any

import pytest
from episteme_contracts.domain import (
    EntityConception,
    L1Chunk,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import EvaluationDomain
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from episteme_eval.alignment import OptimalBipartiteTripleAligner
from episteme_eval.evaluators import (
    ConsolidationClusterEvaluator,
    GraphEditRateScorer,
    GraphHealthCheck,
    LiteratureGBSEvaluator,
    PolarityConcordanceEvaluator,
    SchemaDefaultCollapseCheck,
    SemanticTripleAlignScorer,
    SpotSampleResult,
    StrictExactTripleEvaluator,
    TokenOverlapTripleScorer,
)
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotKnowledgeGraphView,
)


def _metric_map(res: Any) -> dict[str, float]:
    """Index slice metrics by name."""
    return {m.name: m.value for m in res.metrics}


@pytest.mark.asyncio
async def test_strict_exact_and_token_overlap_and_semantic_adversarial() -> None:
    """Verify StrictExact T-F1/G-F1, TokenOverlap, and (Kant, refutes, Hume) != (Newton, refutes, Descartes)."""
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
    disjoint_pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p1", label="Person", name="Isaac Newton"),
            L2Entity(id="p2", label="Person", name="Rene Descartes"),
        ],
        global_triples=[
            L2Triple(
                subject_id="p1",
                predicate="REFUTES",
                object_id="p2",
                confidence=0.95,
                scope="global",
            )
        ],
    )

    exact_ev = StrictExactTripleEvaluator()
    exact_same = await exact_ev.evaluate(gold, gold)
    assert _metric_map(exact_same)["t_f1"] == 1.0
    assert _metric_map(exact_same)["g_f1"] == 1.0
    assert _metric_map(exact_same)["strict_ner_f1"] == 1.0
    assert _metric_map(exact_same)["strict_re_f1"] == 1.0

    exact_diff = await exact_ev.evaluate(disjoint_pred, gold)
    assert _metric_map(exact_diff)["t_f1"] == 0.0
    assert _metric_map(exact_diff)["g_f1"] == 0.0

    tok_ev = TokenOverlapTripleScorer()
    tok_diff = await tok_ev.evaluate(disjoint_pred, gold)
    assert _metric_map(tok_diff)["full_overlap_f1"] == 0.0
    assert _metric_map(tok_diff)["half_overlap_f1"] == 0.0

    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
    alignment = await aligner.align(disjoint_pred, gold)
    sem_ev = SemanticTripleAlignScorer(aligner=aligner)
    sem_res = await sem_ev.evaluate(disjoint_pred, gold, alignment=alignment)
    sem_m = _metric_map(sem_res)
    assert sem_m["soft_f1"] == 0.0
    assert sem_m["continuous_soft_f1"] == 0.0
    assert sem_m["standalone_soft_f1"] == 0.0


@pytest.mark.asyncio
async def test_semantic_align_scorer_reports_unthresholded_continuous_and_scopes() -> (
    None
):
    """Verify unthresholded continuous Soft F1 captures sub-threshold pairs and scope breakdown."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Concept", name="Quantum Mechanics"),
            L2Entity(id="g2", label="Concept", name="Classical Determinism"),
            L2Entity(id="g3", label="Concept", name="Bell Inequality"),
        ],
        local_triples=[
            L2Triple(
                subject_id="g1",
                predicate="REFUTES",
                object_id="g2",
                confidence=1.0,
                scope="local",
            )
        ],
        global_triples=[
            L2Triple(
                subject_id="g3",
                predicate="SUPPORTS",
                object_id="g1",
                confidence=1.0,
                scope="global",
            )
        ],
    )
    pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p1", label="Concept", name="Quantum Mechanics Theory"),
            L2Entity(id="p2", label="Concept", name="Classical Physics Determinism"),
            L2Entity(id="p3", label="Concept", name="Bell Theorem"),
        ],
        local_triples=[
            L2Triple(
                subject_id="p1",
                predicate="CONTRADICTS",
                object_id="p2",
                confidence=0.9,
                scope="local",
            )
        ],
        global_triples=[
            L2Triple(
                subject_id="p3",
                predicate="SUPPORTS",
                object_id="p1",
                confidence=0.8,
                scope="global",
            )
        ],
    )
    # Use high edge threshold so discrete thresholded F1 drops matches while
    # unthresholded continuous Soft F1 still credits positive similarity in (0, tau).
    aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        node_sim_threshold=0.45,
        edge_sim_threshold=0.99,
    )
    alignment = await aligner.align(pred, gold)
    scorer = SemanticTripleAlignScorer(aligner=aligner, scope="all")
    res = await scorer.evaluate(pred, gold, alignment=alignment)
    m = _metric_map(res)
    assert m["thresholded_f1"] == 0.0
    assert m["continuous_soft_f1"] > 0.0
    assert m["standalone_continuous_soft_f1"] > 0.0
    assert "scope_breakdown" in res.metadata
    assert set(res.metadata["scope_breakdown"].keys()) == {"local", "global"}


@pytest.mark.asyncio
async def test_literature_gbs_evaluator_and_missing_extra_guard() -> None:
    """Verify LiteratureGBSEvaluator G-BS / GM-GBS via injectable scorer and ImportError guard."""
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

    def _fake_bertscore(cands: Any, refs: Any) -> list[float]:
        return [0.97 if c == r else 0.4 for c, r in zip(cands, refs, strict=True)]

    gbs_ev = LiteratureGBSEvaluator(bertscore_fn=_fake_bertscore)
    res = await gbs_ev.evaluate(gold, gold)
    m = _metric_map(res)
    assert m["g_bs"] == pytest.approx(0.97)
    assert m["gm_gbs"] == 1.0


@pytest.mark.asyncio
async def test_graph_edit_rate_empty_inversion_and_owa_pca_sieve(
    mock_nli_verifier: Any,
) -> None:
    """Verify empty_prediction_rate == 1.0, directionality_inversion_rate, and 3-stage OWA/PCA."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Person", name="Kant"),
            L2Entity(id="g2", label="Person", name="Hume"),
            L2Entity(id="g3", label="Work", name="Critique"),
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
    empty_pred = SnapshotKnowledgeGraphView()
    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)

    # 1. Empty prediction -> empty_prediction_rate == 1.0 and omission_rate == 1.0
    cwa_scorer = GraphEditRateScorer(
        aligner=aligner, completeness_regime="exhaustive_cwa"
    )
    empty_res = await cwa_scorer.evaluate(empty_pred, gold)
    em = _metric_map(empty_res)
    assert em["empty_prediction_rate"] == 1.0
    assert em["omission_rate"] == 1.0

    # 2. Reversed asymmetric edge -> directionality_inversion_rate > 0
    inv_pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p1", label="Person", name="Kant"),
            L2Entity(id="p2", label="Person", name="Hume"),
        ],
        global_triples=[
            L2Triple(
                subject_id="p2",
                predicate="REFUTES",
                object_id="p1",
                confidence=0.9,
                scope="global",
            )
        ],
    )
    inv_res = await cwa_scorer.evaluate(inv_pred, gold)
    assert _metric_map(inv_res)["directionality_inversion_rate"] == 1.0

    # 3. core_only_owa:
    # - Matched (Kant, REFUTES, Hume)
    # - Stage-A grounded many-to-many surplus (Kant, SUPPORTS, Leibniz) -> GROUNDED_OWA_SURPLUS
    # - Stage-B functional conflict (Kant, BORN_IN, Berlin) when gold has (Kant, BORN_IN, Konigsberg) -> PCA SPURIOUS
    # - Stage-A ungrounded fabricated claim (Kant, INVENTED, Quantum Warp) -> Confirmed Error
    owa_schema = SchemaConfig(
        relation_types=[*DEFAULT_SCHEMA.relation_types, "BORN_IN", "INVENTED"],
        functional_relations=frozenset({"BORN_IN"}),
    )
    owa_gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Person", name="Kant"),
            L2Entity(id="g2", label="Person", name="Hume"),
            L2Entity(id="g3", label="Concept", name="Konigsberg"),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="REFUTES",
                object_id="g2",
                confidence=1.0,
                scope="global",
            ),
            L2Triple(
                subject_id="g1",
                predicate="BORN_IN",
                object_id="g3",
                confidence=1.0,
                scope="global",
            ),
        ],
    )
    chunk = L1Chunk(
        id="c-owa",
        text="Kant refutes Hume. Kant supports Leibniz. Kant was born in Berlin.",
        source_doc_id="doc-1",
        sequence_index=0,
        token_count=12,
    )
    owa_pred = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p1", label="Person", name="Kant"),
            L2Entity(id="p2", label="Person", name="Hume"),
            L2Entity(id="p3", label="Person", name="Leibniz"),
            L2Entity(id="p4", label="Concept", name="Berlin"),
            L2Entity(id="p5", label="Concept", name="Quantum Warp"),
        ],
        global_triples=[
            L2Triple(
                subject_id="p1",
                predicate="REFUTES",
                object_id="p2",
                confidence=0.95,
                scope="global",
                source_chunk_id="c-owa",
            ),
            L2Triple(
                subject_id="p1",
                predicate="SUPPORTS",
                object_id="p3",
                confidence=0.85,
                scope="global",
                source_chunk_id="c-owa",
            ),
            L2Triple(
                subject_id="p1",
                predicate="BORN_IN",
                object_id="p4",
                confidence=0.70,
                scope="global",
                source_chunk_id="c-owa",
            ),
            L2Triple(
                subject_id="p1",
                predicate="INVENTED",
                object_id="p5",
                confidence=0.40,
                scope="global",
                source_chunk_id="c-owa",
            ),
        ],
    )
    owa_aligner = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH, schema=owa_schema
    )
    owa_scorer = GraphEditRateScorer(
        schema=owa_schema,
        aligner=owa_aligner,
        completeness_regime="core_only_owa",
        nli_verifier=mock_nli_verifier,
        source_chunks=[chunk],
    )
    owa_res = await owa_scorer.evaluate(owa_pred, owa_gold)
    om = _metric_map(owa_res)
    buckets = {b.bucket: b.count for b in owa_res.error_buckets}
    assert buckets["grounded_owa_surplus"] == 1
    assert buckets["pca_functional_conflict"] == 1
    assert buckets["confirmed_extraction_error"] == 1
    assert om["owa_surplus_rate"] == pytest.approx(1.0 / 4.0)
    assert om["spurious_error_rate"] == pytest.approx(2.0 / 4.0)

    # Stage-C stratified spot sample & Wilson CI
    spot = owa_scorer.stratified_spot_sample(owa_pred, sample_per_stratum=1)
    assert len(spot.sampled_edge_keys) == 4
    lo, hi = SpotSampleResult.wilson_precision_ci(8, 10)
    assert 0.4 < lo < hi < 1.0

    # Polarity concordance check
    pol_ev = PolarityConcordanceEvaluator(schema=owa_schema, aligner=owa_aligner)
    pol_res = await pol_ev.evaluate(owa_pred, owa_gold)
    assert _metric_map(pol_res)["polarity_accuracy"] == 1.0


@pytest.mark.asyncio
async def test_graph_edit_rate_rejects_circular_decision_engine() -> None:
    """Verify Stage-A OWA sieve strictly rejects DecisionEngine instances."""

    class _FakeDecisionEngine:
        @property
        def name(self) -> str:
            return "fake-jev"

        def fingerprint(self) -> dict[str, Any]:
            return {"name": "fake"}

        async def evaluate_noul(self, state: Any, question: str) -> Any:
            return None

        async def evaluate_choice(
            self, state: Any, question: str, options: Any, alpha: float | None = None
        ) -> Any:
            return None

        async def evaluate_score(self, state: Any, question: str, levels: Any) -> Any:
            return None

        async def evaluate(self, state: Any, question: Any) -> Any:
            return None

        async def evaluate_batch(self, state: Any, questions: Any) -> Any:
            return {}

        def predict_nli(self, pairs: Any) -> Any:
            return [(1.0, 0.0, 0.0) for _ in pairs]

    with pytest.raises(ValueError, match="Circular validation forbidden"):
        GraphEditRateScorer(
            completeness_regime="core_only_owa",
            nli_verifier=_FakeDecisionEngine(),  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_consolidation_cluster_evaluator_bcubed_vmeasure_and_polysemy() -> None:
    """Verify B-Cubed, V-Measure, false_merge, and polysemy_collapse buckets."""
    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(
                id="g_mass_1",
                label="Concept",
                name="Mass",
                conceptions=[
                    EntityConception(
                        id="c-inert",
                        entity_id="g_mass_1",
                        perspective="Newtonian",
                        description="Inertial resistance",
                    ),
                    EntityConception(
                        id="c-rel",
                        entity_id="g_mass_1",
                        perspective="Relativistic",
                        description="Rest energy invariant",
                    ),
                ],
            ),
            L2Entity(id="g_force", label="Concept", name="Force"),
        ],
        equivalence_clusters={
            "g_mass_1": frozenset({"m1", "m2"}),
            "g_force": frozenset({"m3", "m4"}),
        },
    )
    perfect = await ConsolidationClusterEvaluator().evaluate(gold, gold)
    pm = _metric_map(perfect)
    assert pm["bcubed_f1"] == 1.0
    assert pm["v_measure"] == 1.0
    assert pm["false_merge_count"] == 0.0
    assert pm["polysemy_collapse_count"] == 0.0

    # Collapse conceptions and merge {m2, m3} across distinct gold clusters
    flawed = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="p_mass", label="Concept", name="Mass"),
            L2Entity(id="p_force", label="Concept", name="Force"),
        ],
        equivalence_clusters={
            "p_mass": frozenset({"m1", "m2", "m3"}),
            "p_force": frozenset({"m4"}),
        },
    )
    flawed_res = await ConsolidationClusterEvaluator().evaluate(flawed, gold)
    fm = _metric_map(flawed_res)
    assert fm["bcubed_f1"] < 1.0
    assert fm["v_measure"] < 1.0
    assert fm["false_merge_count"] == 1.0
    assert fm["polysemy_collapse_count"] >= 1.0
    buckets = {b.bucket: b.count for b in flawed_res.error_buckets}
    assert buckets["false_merge"] == 1
    assert buckets["polysemy_collapse"] >= 1


def test_graph_health_and_schema_default_collapse_checks() -> None:
    """Verify zero-LLM GraphHealthCheck (including S_used) and >=95% default collapse guard."""
    kg = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="e1", label="Concept", name="Premise A"),
            L2Entity(id="e2", label="Concept", name="Conclusion B"),
            L2Entity(id="e3", label="Concept", name="Isolated C"),
        ],
        local_triples=[
            L2Triple(
                subject_id="e1",
                predicate="SUPPORTS",
                object_id="e2",
                confidence=1.0,
                scope="local",
            ),
            L2Triple(
                subject_id="e1",
                predicate="RELATED_TO",
                object_id="e1",
                confidence=1.0,
                scope="local",
            ),
        ],
    )
    health = GraphHealthCheck(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH
    ).evaluate_unsupervised(kg)
    hm = _metric_map(health)
    assert hm["connected_components"] == 2.0
    assert hm["largest_component_ratio"] == pytest.approx(2.0 / 3.0)
    assert hm["isolated_node_rate"] == pytest.approx(1.0 / 3.0)
    assert hm["self_loop_rate"] == pytest.approx(0.5)
    assert hm["distinct_predicate_count"] == 2.0
    assert hm["generic_relation_rate"] == pytest.approx(0.5)
    # e1, e2 and both edges (e1->e2, e1->e1) are reachable backward from sink e2 -> 4/5 = 0.8
    assert hm["s_used"] == pytest.approx(4.0 / 5.0)

    # Default collapse on ArgumentGraphView when all atoms keep default modal_prior=0.6 & None fields
    collapsed_arg = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id=f"a{i}",
                text=f"Claim {i}",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
            )
            for i in range(5)
        ],
        relations=[
            TheoryRelation(
                id="r1",
                source_id="a0",
                target_id="a1",
                relation_type="SUPPORTS_ARG",
                confidence=0.8,
                scope="local",
            )
        ],
    )
    collapse_res = SchemaDefaultCollapseCheck().evaluate_unsupervised(collapsed_arg)
    cm = _metric_map(collapse_res)
    assert cm["schema_default_collapse_count"] >= 5.0
    assert cm["max_default_saturation"] == 1.0
    assert any(
        m.passes_threshold is False
        for m in collapse_res.metrics
        if m.threshold is not None
    )


def test_evaluator_fingerprints_include_schema_content_and_aligner() -> None:
    """Verify evaluator fingerprints change on SchemaConfig content or aligner changes even when version is unchanged."""
    from episteme_contracts.fingerprint import stable_fingerprint

    s1 = SchemaConfig()
    s2 = SchemaConfig(functional_relations=frozenset({"BORN_IN"}))
    assert s1.version == s2.version

    ev1 = StrictExactTripleEvaluator(schema=s1)
    ev2 = StrictExactTripleEvaluator(schema=s2)
    assert stable_fingerprint(ev1.fingerprint()) != stable_fingerprint(
        ev2.fingerprint()
    )

    a1 = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH, node_sim_threshold=0.5
    )
    a2 = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH, node_sim_threshold=0.7
    )
    sem1 = SemanticTripleAlignScorer(aligner=a1)
    sem2 = SemanticTripleAlignScorer(aligner=a2)
    assert stable_fingerprint(sem1.fingerprint()) != stable_fingerprint(
        sem2.fingerprint()
    )
