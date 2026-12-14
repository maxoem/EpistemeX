"""Tests for the optional ``epistemetrics[contracts]`` adapter."""

from __future__ import annotations

import pytest

contracts_mod = pytest.importorskip("episteme_contracts.domain")
schema_mod = pytest.importorskip("episteme_contracts.schema")

from epistemetrics.adapters.contracts import (
    theory_edge_from_relation,
    theory_graph_from_theory_net,
    theory_net_from_theory_graph,
    theory_node_from_atom,
)
from epistemetrics.core.models import EpistemicStatus, NodeType, RelationType


def test_theory_net_roundtrip_via_contracts_adapter() -> None:
    """Verify lossless forward/reverse conversion between ``TheoryNet`` and ``TheoryGraph``."""
    TheoryAtom = contracts_mod.TheoryAtom
    TheoryNet = contracts_mod.TheoryNet
    TheoryRelation = contracts_mod.TheoryRelation
    SchemaConfig = schema_mod.SchemaConfig

    atom_a = TheoryAtom(
        id="atom-1",
        text="All bodies attract proportionally to mass.",
        component_type="actual_model",
        source_chunk_id="chunk-1",
        confidence=0.95,
        modal_prior=0.85,
        equilibrium_strength=0.9,
    )
    atom_b = TheoryAtom(
        id="atom-2",
        text="Planetary orbits follow ellipses.",
        component_type="claim",
        source_chunk_id="chunk-2",
        confidence=0.88,
        modal_prior=0.7,
    )
    rel = TheoryRelation(
        id="rel-1",
        source_id="atom-1",
        target_id="atom-2",
        relation_type="SUPPORTS",
        confidence=0.92,
        weight=0.8,
        scope="global",
        inferential_warrant=0.75,
        perception_stance_prob=0.9,
    )
    net = TheoryNet(atoms=[atom_a, atom_b], relations=[rel])

    tg = theory_graph_from_theory_net(net, name="NewtonNet", schema=SchemaConfig())
    assert tg.name == "NewtonNet"
    assert tg.num_nodes == 2
    assert tg.num_edges == 1
    node_a = tg.get_node("atom-1")
    assert node_a is not None
    assert node_a.node_type == NodeType.ACTUAL_MODEL
    assert node_a.epistemic_status == EpistemicStatus.HARD_CORE
    assert node_a.attributes["plausibility"] == 0.9

    solver_node = theory_node_from_atom(atom_a, solver_mode=True)
    assert solver_node.name == "atom-1"
    edge = theory_edge_from_relation(rel, schema=SchemaConfig())
    assert edge.relation_type == RelationType.SUPPORTS
    assert edge.polarity == 1

    reconstructed = theory_net_from_theory_graph(tg)
    assert len(reconstructed.atoms) == 2
    assert len(reconstructed.relations) == 1
    assert reconstructed.atoms[0].id == "atom-1"
    assert reconstructed.relations[0].source_id == "atom-1"
    assert reconstructed.relations[0].target_id == "atom-2"


def test_default_schema_atoms_do_not_collapse_into_actual_models() -> None:
    """Verify ``theory_node_from_atom`` preserves Bourbaki classes without stamping ``formalAxiom`` on DEFAULT_SCHEMA atoms."""
    from epistemetrics.epistemic.model_evaluation import (
        classify_model_components,
        extract_graph_nodes_and_edges,
    )

    TheoryAtom = contracts_mod.TheoryAtom
    TheoryNet = contracts_mod.TheoryNet
    SchemaConfig = schema_mod.SchemaConfig

    default_atoms = [
        TheoryAtom(
            id="obs-1",
            text="The thermometer reads 293 K.",
            component_type="ObservationUnit",
            source_chunk_id="c1",
        ),
        TheoryAtom(
            id="emp-1",
            text="Gas volume scales inversely with pressure.",
            component_type="EmpiricalStatement",
            source_chunk_id="c1",
        ),
        TheoryAtom(
            id="hyp-1",
            text="Ideal gas particles undergo elastic collisions.",
            component_type="TheoreticalHypothesis",
            source_chunk_id="c1",
        ),
        TheoryAtom(
            id="core-1",
            text="Special boundary constraint for low temperature.",
            component_type="CoreExpansion",
            source_chunk_id="c1",
        ),
    ]
    bourbaki_atoms = [
        TheoryAtom(
            id="mp-1",
            text="Potential kinematics <P, T, s, m, f>",
            component_type="potential_model",
            source_chunk_id="c2",
            parameters={"base_sets": ["P", "T"]},
        ),
        TheoryAtom(
            id="m-1",
            text="F = m * a",
            component_type="actual_model",
            source_chunk_id="c2",
        ),
        TheoryAtom(
            id="mpp-1",
            text="Trajectory <P, T, s>",
            component_type="partial_potential_model",
            source_chunk_id="c2",
            parameters={"observational_base": ["s"]},
        ),
        TheoryAtom(
            id="gc-1",
            text="Mass is invariant across applications",
            component_type="constraint",
            source_chunk_id="c2",
            parameters={"invariant_property": "m_x(p) = m_x'(p)"},
        ),
        TheoryAtom(
            id="i0-1",
            text="Solar system exemplar",
            component_type="paradigm",
            source_chunk_id="c2",
            parameters={"exemplar_system": "solar_system"},
        ),
    ]

    for atom in default_atoms:
        node = theory_node_from_atom(atom, solver_mode=False)
        assert "formalAxiom" not in node.attributes
        assert "formal_axiom" not in node.attributes

    tg = theory_graph_from_theory_net(
        TheoryNet(atoms=[*default_atoms, *bourbaki_atoms], relations=[]),
        schema=SchemaConfig(),
    )
    nodes, edges = extract_graph_nodes_and_edges(tg)
    classes = classify_model_components(nodes, edges)

    assert classes["actual_models"] == {"m-1"}
    assert classes["potential_models"] == {"mp-1"}
    assert classes["partial_potential_models"] == {"mpp-1"}
    assert classes["constraints"] == {"gc-1"}
    assert classes["paradigms"] == {"i0-1"}
    for atom in default_atoms:
        assert atom.id not in classes["actual_models"]


def test_theory_graph_from_theory_net_preserves_qbaf_priors_and_intensional_mode() -> (
    None
):
    """Verify ``theory_graph_from_theory_net`` preserves ``base_score``, ``modal_strength``, and ``intensional_mode`` for D-QBAF."""
    from epistemetrics.epistemic.qbaf import solve_continuous_qbaf

    TheoryAtom = contracts_mod.TheoryAtom
    TheoryNet = contracts_mod.TheoryNet
    SchemaConfig = schema_mod.SchemaConfig

    net = TheoryNet(
        atoms=[
            TheoryAtom(
                id="low-prior",
                text="Low prior empirical hypothesis.",
                component_type="EmpiricalStatement",
                source_chunk_id="c1",
                modal_prior=0.3,
                confidence=1.0,
                intensional_mode="attributed",
                attributed_to="Descartes",
            ),
            TheoryAtom(
                id="asserted-high",
                text="High prior asserted hypothesis.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                modal_prior=0.8,
                confidence=1.0,
                intensional_mode="asserted",
            ),
            TheoryAtom(
                id="suppositional-high",
                text="High prior suppositional hypothesis.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="c1",
                modal_prior=0.8,
                confidence=1.0,
                intensional_mode="suppositional",
            ),
        ],
        relations=[],
    )
    tg = theory_graph_from_theory_net(net, schema=SchemaConfig())

    assert tg.nodes["low-prior"].base_score == pytest.approx(0.3)
    assert tg.nodes["low-prior"].modal_strength == pytest.approx(0.3)
    assert tg.nodes["low-prior"].intensional_mode == "attributed"
    assert tg.nodes["low-prior"].attributed_to == "Descartes"
    assert tg.nodes["asserted-high"].base_score == pytest.approx(0.8)
    assert tg.nodes["suppositional-high"].base_score == pytest.approx(0.8)
    assert tg.nodes["suppositional-high"].intensional_mode == "suppositional"

    res_isolated = solve_continuous_qbaf(tg)
    assert res_isolated.degrees["low-prior"] == pytest.approx(0.3)
    assert res_isolated.degrees["asserted-high"] == pytest.approx(0.8)
    assert res_isolated.degrees["suppositional-high"] == pytest.approx(0.0)
    assert res_isolated.suppositional_isolated_count == 1

    res_unisolated = solve_continuous_qbaf(tg, isolate_suppositional=False)
    assert res_unisolated.degrees["suppositional-high"] == pytest.approx(0.8)
