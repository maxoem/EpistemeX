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
