"""Tests for Layer-3 ``ArgumentHypergraphEvaluator`` and Layer-3/4 TheoryNet evaluators."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.domain import (
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.evaluation import AlignmentStatus, EvaluationDomain
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from episteme_eval.alignment import (
    OptimalBipartiteTripleAligner,
    OptimalStructuralistAligner,
)
from episteme_eval.evaluators import (
    ArgumentHypergraphEvaluator,
    ReferenceFreeVirtueEvaluator,
    SpecializationPosetEvaluator,
    StructuralistSubsumptionEvaluator,
)
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotTheoryNetView,
)


def _metric_map(res: Any) -> dict[str, float]:
    """Index slice metrics by name."""
    return {m.name: m.value for m in res.metrics}


@pytest.mark.asyncio
async def test_structuralist_scorers_with_rejected_specialization_pair() -> None:
    """Change only the edge assignment between two identical TheoryNets."""
    view = SnapshotTheoryNetView(
        theory_net=TheoryNet(
            atoms=[
                TheoryAtom(
                    id=node,
                    text=node,
                    component_type="theory_element",
                    source_chunk_id="c1",
                )
                for node in ("Parent theory", "Child theory")
            ],
            relations=[
                TheoryRelation(
                    source_id="Parent theory",
                    target_id="Child theory",
                    relation_type="SPECIALIZES",
                    confidence=1.0,
                    scope="global",
                )
            ],
        )
    )
    alignment = await OptimalStructuralistAligner().align(view, view)
    (edge,) = alignment.edge_alignments
    rejected = alignment.model_copy(
        update={
            "alignment_id": "reviewed",
            "edge_alignments": (
                edge.model_copy(
                    update={
                        "ref_edge_key": None,
                        "status": AlignmentStatus.SPURIOUS,
                    }
                ),
                edge.model_copy(
                    update={
                        "pred_edge_key": None,
                        "status": AlignmentStatus.OMITTED,
                    }
                ),
            ),
        }
    )
    poset = SpecializationPosetEvaluator()
    before_poset = await poset.evaluate(view, view, alignment=alignment)
    after_poset = await poset.evaluate(view, view, alignment=rejected)
    assert _metric_map(before_poset)["poset_f1"] == 1.0
    assert after_poset.metrics == before_poset.metrics
    assert after_poset.metadata == before_poset.metadata

    subsumption = StructuralistSubsumptionEvaluator()
    before = _metric_map(await subsumption.evaluate(view, view, alignment=alignment))
    after = _metric_map(await subsumption.evaluate(view, view, alignment=rejected))
    assert before["edge_fidelity"] == before["pfs"] == before["is_subsumed"] == 1.0
    assert after == {**before, "edge_fidelity": 0.0, "pfs": 0.5, "is_subsumed": 0.0}

    net = view.theory_net()
    pred_view = SnapshotTheoryNetView(
        theory_net=net.model_copy(
            update={
                "relations": [
                    net.relations[0].model_copy(update={"relation_type": "ATTACKS"})
                ]
            }
        )
    )
    baseline = await OptimalStructuralistAligner(sim_threshold=0.75).align(
        pred_view, view
    )
    (candidate,) = baseline.unthresholded_edge_alignments
    assert candidate.pred_edge_key is not None and candidate.ref_edge_key is not None
    assert candidate.similarity < 0.75
    assert (
        _metric_map(await subsumption.evaluate(pred_view, view, alignment=baseline))[
            "edge_fidelity"
        ]
        == 0.0
    )
    curated = await OptimalStructuralistAligner(
        sim_threshold=0.75,
        curation_ledger=EpistemicCurationLedger(
            must_link_entities={(candidate.pred_edge_key, candidate.ref_edge_key)}
        ),
    ).align(pred_view, view)
    assert curated.edge_alignments == curated.unthresholded_edge_alignments
    assert curated.edge_alignments[0].status == AlignmentStatus.CURATED_MATCH
    measured = _metric_map(
        await subsumption.evaluate(pred_view, view, alignment=curated)
    )
    assert measured["edge_fidelity"] == 0.45
    assert measured["pfs"] == 0.725


@pytest.mark.asyncio
async def test_argument_hypergraph_aspic_gold_stratification_hyperedge_enthymeme_and_qbaf() -> (
    None
):
    """Verify gold-role ASPIC+ stratification, Pass-2b undercutting, enthymemes, hyperedge Jaccard, and D-QBAF concordance."""
    # Gold graph:
    # - p1 (Premise, in_support=0) + p2 (Premise) --SUPPORTS_ARG (r_supp)--> c1 (Claim, in_support=1)
    # - p_undermine_src --ATTACKS (r_um)--> p1 (Premise -> Undermining!)
    # - p_rebut_src --ATTACKS (r_reb)--> c1 (Claim -> Rebuttal!)
    # - p_uc_src --UNDERCUTS (r_uc)--> r_supp (Pass 2b Inference-Undercutting!)
    # - e_imp (implicit enthymeme, unanchored)
    gold = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="g_p1",
                text="Temperature increases kinetic energy.",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                modal_prior=0.8,
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="g_p2",
                text="Volume is held constant.",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                modal_prior=0.8,
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="g_c1",
                text="Gas pressure must rise.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                modal_prior=0.55,
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="g_um",
                text="Thermometer calibration drifted.",
                component_type="EmpiricalStatement",
                source_chunk_id="c1",
                modal_prior=0.7,
                intensional_mode="attributed",
                attributed_to="Smith",
            ),
            TheoryAtom(
                id="g_reb",
                text="Pressure dropped in closed trials.",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                modal_prior=0.9,
                intensional_mode="historical",
                attributed_to="Boyle",
            ),
            TheoryAtom(
                id="g_uc",
                text="Ideal gas assumptions fail near condensation.",
                component_type="CoreExpansion",
                source_chunk_id="c1",
                modal_prior=0.6,
                intensional_mode="suppositional",
            ),
            TheoryAtom(
                id="g_enthymeme",
                text="Pressure is proportional to average molecular kinetic energy.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                parameters={"is_implicit_enthymeme": True},
                resolver_type="enthymeme_recovery",
            ),
        ],
        relations=[
            TheoryRelation(
                id="g_r_supp",
                source_id="g_p1",
                premise_ids=("g_p1", "g_p2"),
                target_id="g_c1",
                relation_type="SUPPORTS_ARG",
                confidence=0.95,
                scope="local",
            ),
            TheoryRelation(
                id="g_r_um",
                source_id="g_um",
                target_id="g_p1",
                relation_type="ATTACKS",
                confidence=0.85,
                scope="local",
            ),
            TheoryRelation(
                id="g_r_reb",
                source_id="g_reb",
                target_id="g_c1",
                relation_type="ATTACKS",
                confidence=0.90,
                scope="local",
            ),
            TheoryRelation(
                id="g_r_uc",
                source_id="g_uc",
                target_id="g_r_supp",
                undercuts_relation_id="g_r_supp",
                relation_type="UNDERCUTS",
                confidence=0.88,
                scope="local",
            ),
        ],
    )

    # Predicted graph omits the support edge (so g_c1 would look like in_support==0
    # in G_pred!) AND omits the rebuttal attack (flipping QBAF acceptability of g_c1).
    # ASPIC+ stratification MUST classify p_reb's target via gold role ("claim"), NOT G_pred!
    pred_no_supp = SnapshotArgumentGraphView(
        atoms=[
            TheoryAtom(
                id="p_p1",
                text="Temperature increases kinetic energy.",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                modal_prior=0.8,
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="p_p2",
                text="Volume is held constant.",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                modal_prior=0.8,
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="p_c1",
                text="Gas pressure must rise.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                modal_prior=0.55,
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="p_um",
                text="Thermometer calibration drifted.",
                component_type="EmpiricalStatement",
                source_chunk_id="c1",
                modal_prior=0.7,
                intensional_mode="attributed",
                attributed_to="Smith",
            ),
            TheoryAtom(
                id="p_reb",
                text="Pressure dropped in closed trials.",
                component_type="ObservationUnit",
                source_chunk_id="c1",
                modal_prior=0.9,
                intensional_mode="historical",
                attributed_to="Boyle",
            ),
            TheoryAtom(
                id="p_uc",
                text="Ideal gas assumptions fail near condensation.",
                component_type="CoreExpansion",
                source_chunk_id="c1",
                modal_prior=0.6,
                intensional_mode="suppositional",
            ),
            TheoryAtom(
                id="p_enthymeme",
                text="Pressure is proportional to average molecular kinetic energy.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                parameters={"is_implicit_enthymeme": True},
                resolver_type="enthymeme_recovery",
            ),
        ],
        relations=[
            # Predicted omits g_r_supp, keeps undermining and rebuttal (plus wrong mode on p_reb?)
            TheoryRelation(
                id="p_r_um",
                source_id="p_um",
                target_id="p_p1",
                relation_type="ATTACKS",
                confidence=0.85,
                scope="local",
            ),
            # Include attack on p_c1 to test rebuttal classification EVEN WHEN p_c1 has in_support==0 in G_pred!
            TheoryRelation(
                id="p_r_reb",
                source_id="p_reb",
                target_id="p_c1",
                relation_type="ATTACKS",
                confidence=0.90,
                scope="local",
            ),
        ],
    )

    aligner = OptimalBipartiteTripleAligner(domain=EvaluationDomain.ARGUMENT_HYPERGRAPH)
    ev = ArgumentHypergraphEvaluator(aligner=aligner)

    # 1. Exact self-evaluation -> 1.0 across all metrics
    perfect_res = await ev.evaluate(gold, gold)
    pm = _metric_map(perfect_res)
    assert pm["adu_exact_f1"] == 1.0
    assert pm["adu_soft_f1"] == 1.0
    assert pm["aspic_undermining_f1"] == 1.0
    assert pm["aspic_rebuttal_f1"] == 1.0
    assert pm["aspic_undercutting_f1"] == 1.0
    assert pm["enthymeme_recovery_f1"] == 1.0
    assert pm["linked_hyperedge_jaccard_f1"] == 1.0
    assert pm["qbaf_tau_spearman_rho"] == pytest.approx(1.0)
    assert pm["qbaf_tau_mae"] == pytest.approx(0.0)
    assert pm["qbaf_top_claim_acceptability_f1"] == 1.0
    assert pm["intensional_mode_accuracy"] == 1.0
    assert pm["attribution_accuracy"] == 1.0

    # 2. Missing support edge in G_pred:
    # p_r_reb MUST still be classified as Rebuttal (not Undermining!) via gold role of g_c1.
    no_supp_res = await ev.evaluate(pred_no_supp, gold)
    nm = _metric_map(no_supp_res)
    assert nm["aspic_undermining_f1"] == 1.0
    assert nm["aspic_rebuttal_f1"] == 1.0
    assert nm["aspic_undercutting_f1"] == 0.0
    assert nm["linked_hyperedge_jaccard_f1"] == 0.0
    assert nm["qbaf_tau_mae"] > 0.0


@pytest.mark.asyncio
async def test_structuralist_subsumption_poset_and_reference_free_virtues() -> None:
    """Verify Bourbaki subsumption (component_completeness), poset F1 under random UUIDs, and Z1 virtues."""
    gold_atoms = [
        TheoryAtom(
            id="T0",
            text="Classical Particle Mechanics",
            component_type="theory_element",
            source_chunk_id="c1",
            modal_prior=0.8,
        ),
        TheoryAtom(
            id="T1",
            text="Newtonian Gravitation",
            component_type="theory_element",
            source_chunk_id="c1",
            modal_prior=0.8,
        ),
        TheoryAtom(
            id="Mp_CPM",
            text="<P, T, s, m, f>",
            component_type="potential_model",
            source_chunk_id="c1",
            parameters={"base_sets": ["P", "T"]},
        ),
        TheoryAtom(
            id="M_CPM",
            text="F = m * a",
            component_type="actual_model",
            source_chunk_id="c1",
        ),
        TheoryAtom(
            id="Mpp_CPM",
            text="<P, T, s>",
            component_type="partial_potential_model",
            source_chunk_id="c1",
            parameters={"observational_base": ["s"]},
        ),
        TheoryAtom(
            id="GC_CPM",
            text="Mass is constant across applications",
            component_type="constraint",
            source_chunk_id="c1",
            parameters={"invariant_property": "m_x(p) = m_x'(p)"},
        ),
        TheoryAtom(
            id="I0_CPM",
            text="Planetary orbits",
            component_type="paradigm",
            source_chunk_id="c1",
            parameters={"exemplar_system": "solar_system"},
        ),
    ]
    gold_rels = [
        TheoryRelation(
            id="r_spec",
            source_id="T0",
            target_id="T1",
            relation_type="SPECIALIZES",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            id="r_mp",
            source_id="T0",
            target_id="Mp_CPM",
            relation_type="HAS_POTENTIAL_MODEL",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            id="r_m",
            source_id="T0",
            target_id="M_CPM",
            relation_type="HAS_ACTUAL_MODEL",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            id="r_mpp",
            source_id="T0",
            target_id="Mpp_CPM",
            relation_type="HAS_PARTIAL_POTENTIAL_MODEL",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            id="r_gc",
            source_id="T0",
            target_id="GC_CPM",
            relation_type="HAS_CONSTRAINT",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            id="r_i0",
            source_id="T0",
            target_id="I0_CPM",
            relation_type="HAS_PARADIGM",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            id="r_m_t1",
            source_id="T1",
            target_id="M_CPM",
            relation_type="HAS_ACTUAL_MODEL",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            id="r_z1",
            source_id="Mpp_CPM",
            target_id="M_CPM",
            relation_type="SUPPORTS_ARG",
            confidence=0.9,
            scope="global",
        ),
    ]

    # Randomize every predicted node UUID to verify GraphAlignment resolution
    id_remap = {atom.id: f"uuid-{uuid.uuid4().hex[:8]}" for atom in gold_atoms}
    pred_atoms = [
        atom.model_copy(update={"id": id_remap[atom.id]}) for atom in gold_atoms
    ]
    pred_rels = [
        rel.model_copy(
            update={
                "id": f"p_{rel.relation_id}",
                "source_id": id_remap[rel.source_id],
                "target_id": id_remap[rel.target_id],
            }
        )
        for rel in gold_rels
    ]

    gold_view = SnapshotTheoryNetView(
        theory_net=TheoryNet(atoms=gold_atoms, relations=gold_rels)
    )
    pred_view = SnapshotTheoryNetView(
        theory_net=TheoryNet(atoms=pred_atoms, relations=pred_rels)
    )

    aligner = OptimalStructuralistAligner()
    alignment = await aligner.align(pred_view, gold_view)

    sub_ev = StructuralistSubsumptionEvaluator(aligner=aligner)
    sub_res = await sub_ev.evaluate(pred_view, gold_view, alignment=alignment)
    with pytest.raises(ValueError, match="requires a GraphAlignment"):
        await StructuralistSubsumptionEvaluator().evaluate(pred_view, gold_view)
    sm = _metric_map(sub_res)
    assert "mcc" not in sm
    assert sm["component_completeness"] == 1.0
    assert sm["aor"] == 0.0
    assert sm["pfs"] == 1.0
    assert sm["is_subsumed"] == 1.0
    assert sm["completeness_potential_models"] == 1.0
    assert sm["completeness_actual_models"] == 1.0
    assert sm["completeness_partial_potential_models"] == 1.0
    assert sm["completeness_constraints"] == 1.0
    assert sm["completeness_paradigms"] == 1.0

    poset_ev = SpecializationPosetEvaluator(aligner=aligner, gold_root_id="T0")
    poset_res = await poset_ev.evaluate(pred_view, gold_view, alignment=alignment)
    pm = _metric_map(poset_res)
    assert pm["is_dag"] == 1.0
    assert pm["root_conformity"] == 1.0
    assert pm["poset_f1"] == 1.0
    assert pm["reachability_f1"] == 1.0

    bourbaki_z1_schema = SchemaConfig(
        component_partitions={
            **DEFAULT_SCHEMA.component_partitions,
            "actual_model": "A",
            "partial_potential_model": "B",
        }
    )
    virtue_ev = ReferenceFreeVirtueEvaluator(schema=bourbaki_z1_schema)
    virtue_res = virtue_ev.evaluate_unsupervised(pred_view)
    vm = _metric_map(virtue_res)
    assert vm["qbaf_converged"] == 1.0
    assert vm["qbaf_final_delta"] <= 1e-4
    # M_CPM (actual_model) is reachable from Mpp_CPM (partial_potential_model)
    assert vm["z1_empirical_content_ratio"] > 0.0
