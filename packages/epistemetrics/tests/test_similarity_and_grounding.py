"""Unit tests for shared similarity and Z1 empirical grounding math in epistemetrics."""

from __future__ import annotations

import numpy as np
import pytest
from episteme_contracts.domain import TheoryAtom, TheoryRelation
from episteme_contracts.schema import DEFAULT_SCHEMA
from epistemetrics.adapters.contracts import compute_z1_grounding
from epistemetrics.core.models import NodeType, RelationType
from epistemetrics.core.similarity import (
    cosine_similarity,
    cosine_similarity_matrix,
    l2_normalize,
)
from epistemetrics.epistemic.grounding import (
    Z1GroundingResult,
    compute_theory_graph_z1_grounding,
)
from epistemetrics.graph.theory_graph import TheoryGraph


def test_similarity_primitives_zero_norm_and_matrix_shapes() -> None:
    """Verify l2_normalize, cosine_similarity_matrix, and scalar cosine_similarity."""
    normalized = l2_normalize([[3.0, 4.0], [0.0, 0.0]])
    assert normalized.shape == (2, 2)
    assert np.allclose(normalized[0], [0.6, 0.8], atol=1e-6)
    assert np.allclose(normalized[1], [0.0, 0.0], atol=1e-6)

    mat = cosine_similarity_matrix([[1.0, 0.0], [0.0, 1.0]], [[1.0, 0.0]])
    assert mat.shape == (2, 1)
    assert float(mat[0, 0]) == pytest.approx(1.0)
    assert float(mat[1, 0]) == pytest.approx(0.0)

    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([1.0], [1.0, 2.0]) == 0.0


def test_theory_graph_z1_grounding_pure_and_contracts_bridge() -> None:
    """Verify TheoryGraph Z1 grounding works both without and with contracts adapter."""
    tg = TheoryGraph("Z1Test")
    tg.add_node("obs1", node_type=NodeType.EVIDENCE)
    tg.add_node("h1", node_type=NodeType.HYPOTHESIS)
    tg.add_node("h2", node_type=NodeType.AXIOM)
    tg.add_node("h_iso", node_type=NodeType.HYPOTHESIS)
    tg.add_edge("obs1", "h1", relation_type=RelationType.SUPPORTS, polarity=1)
    tg.add_edge("h1", "h2", relation_type=RelationType.SUPPORTS, polarity=1)
    tg.add_edge("obs1", "h_iso", relation_type=RelationType.ATTACKS, polarity=-1)

    pure_res = compute_theory_graph_z1_grounding(tg)
    assert isinstance(pure_res, Z1GroundingResult)
    assert pure_res.a_atom_ids == frozenset({"h1", "h2", "h_iso"})
    assert pure_res.b_atom_ids == frozenset({"obs1"})
    assert pure_res.z1_grounded_ids == frozenset({"h1", "h2"})
    assert pure_res.empirical_content_ratio == pytest.approx(2 / 3)

    atoms = [
        TheoryAtom(
            id="obs1",
            text="Observed data",
            component_type="ObservationUnit",
            source_chunk_id="c1",
        ),
        TheoryAtom(
            id="h1",
            text="Hypothesis 1",
            component_type="TheoreticalHypothesis",
            source_chunk_id="c1",
        ),
        TheoryAtom(
            id="h2",
            text="Hypothesis 2",
            component_type="TheoreticalHypothesis",
            source_chunk_id="c1",
        ),
        TheoryAtom(
            id="h_iso",
            text="Unconnected hypothesis",
            component_type="CoreExpansion",
            source_chunk_id="c1",
        ),
    ]
    rels = [
        TheoryRelation(
            source_id="obs1",
            target_id="h1",
            relation_type="SUPPORTS_ARG",
            confidence=0.9,
            scope="local",
        ),
        TheoryRelation(
            source_id="h1",
            target_id="h2",
            relation_type="ENTAILS",
            confidence=0.9,
            scope="local",
        ),
        TheoryRelation(
            source_id="obs1",
            target_id="h_iso",
            relation_type="ATTACKS",
            confidence=0.9,
            scope="local",
        ),
    ]
    bridge_res = compute_z1_grounding(atoms, rels, DEFAULT_SCHEMA)
    assert bridge_res.z1_grounded_ids == pure_res.z1_grounded_ids
    assert bridge_res.empirical_content_ratio == pytest.approx(
        pure_res.empirical_content_ratio
    )
    assert bridge_res.in_support_degree["h1"] == 1
    assert bridge_res.in_support_degree["h2"] == 1
