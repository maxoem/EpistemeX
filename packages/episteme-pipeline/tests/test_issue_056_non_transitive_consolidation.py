"""Tests for ISSUE-056: Non-transitive consolidation and compositional conformal risk control.

Verifies:
1. Phase 3b (LatentGraphConsolidation) and Phase 5 (EmbeddingArgumentClustering) enforce diameter
   and minimum-internal-similarity constraints (clique_constrained_components) during cluster formation
   to prevent single-linkage bridge chaining (A ~ B ~ C where A !~ C).
2. DecisionEngineConfig and ConformalCalibrator support per-phase / per-task alpha_m allocation
   derived from a global pipeline risk budget alpha_global via weighted union bounds.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from episteme_contracts.domain import L2Entity, TheoryAtom
from episteme_pipeline.config import DecisionEngineConfig
from episteme_pipeline.decision.conformal import ConformalCalibrator
from episteme_pipeline.phases.phase3b_consolidation.consolidation import (
    LatentGraphConsolidation,
)
from episteme_pipeline.phases.phase5_fusion.argument_clustering import (
    EmbeddingArgumentClustering,
)
from episteme_pipeline.utils.graph_algorithms import (
    clique_constrained_components,
    union_find_components,
)

# ---------------------------------------------------------------------------
# Criterion 1: Prevention of Single-Linkage Chaining via Clique Constraints
# ---------------------------------------------------------------------------


def test_clique_constrained_components_blocks_bridge_chaining():
    """Verify clique_constrained_components prevents bridge chaining A ~ B ~ C when A !~ C."""
    # 3 nodes: 0, 1, 2
    # Pair similarities: (0, 1) = 0.90, (1, 2) = 0.88, (0, 2) = 0.30
    sim_matrix = np.array(
        [
            [1.00, 0.90, 0.30],
            [0.90, 1.00, 0.88],
            [0.30, 0.88, 1.00],
        ]
    )
    edges = [(0, 1), (1, 2)]

    # Unconstrained Union-Find merges all 3 into a single giant component [0, 1, 2]
    uf_clusters = union_find_components(3, edges)
    assert len(uf_clusters) == 1
    assert sorted(uf_clusters[0]) == [0, 1, 2]

    # Clique-constrained components with min_internal_similarity=0.70 prevents merging (1, 2) into {0, 1}
    # because min(sim(0, 2)) = 0.30 < 0.70
    clique_clusters = clique_constrained_components(
        3, edges, sim_matrix, min_internal_similarity=0.70
    )
    assert len(clique_clusters) == 2
    cluster_sets = [set(c) for c in clique_clusters]
    # Cluster {0, 1} formed first by greedy descending weight 0.90, leaving {2} alone
    assert {0, 1} in cluster_sets
    assert {2} in cluster_sets


@pytest.mark.asyncio
async def test_phase3b_consolidation_enforces_clique_constraints():
    """Verify LatentGraphConsolidation does not collapse non-similar entities through a polysemous bridge."""
    # Entities: e0 (Kant), e1 (Bridge), e2 (Hume)
    # e0 ~ e1 (0.90), e1 ~ e2 (0.89), but e0 !~ e2 (0.20)
    e0 = L2Entity(id="e0", name="Kant", label="Person", source_chunk_ids=["c1"])
    e1 = L2Entity(
        id="e1", name="Bridge Thinker", label="Person", source_chunk_ids=["c1"]
    )
    e2 = L2Entity(id="e2", name="Hume", label="Person", source_chunk_ids=["c1"])

    store = AsyncMock()
    store.get_entities.return_value = [e0, e1, e2]

    neighborhood = MagicMock()
    neighborhood.nodes = []
    neighborhood.triples = []
    store.get_neighborhood.return_value = neighborhood

    embedding_model = AsyncMock()
    # Provide unit vectors where BOTH bridge edges (0, 1) and (1, 2) exceed threshold 0.85:
    # cos(v0, v1) = 0.88 >= 0.85 (edge (0, 1) formed)
    # cos(v1, v2) = 0.88 >= 0.85 (edge (1, 2) formed)
    # cos(v0, v2) = 0.88^2 - 0.47497368^2 = 0.5488 < 0.75 (violates min_internal_similarity)
    v0 = [0.88, 0.47497368, 0.0]
    v1 = [1.0, 0.0, 0.0]
    v2 = [0.88, -0.47497368, 0.0]
    embedding_model.aget_text_embedding_batch.return_value = [v0, v1, v2]

    # Prove that both bridge edges exceed 0.85 so unconstrained Union-Find WOULD collapse all 3:
    from episteme_pipeline.utils.similarity import cosine_similarity_matrix

    raw_sim = cosine_similarity_matrix(np.array([v0, v1, v2]))
    threshold_edges = [
        (i, j) for i in range(3) for j in range(i + 1, 3) if raw_sim[i, j] >= 0.85
    ]
    assert threshold_edges == [(0, 1), (1, 2)]
    assert union_find_components(3, threshold_edges) == [[0, 1, 2]]

    consolidation = LatentGraphConsolidation(
        embedding_model=embedding_model,
        dense_similarity_threshold=0.85,
        relation_overlap_threshold=0.0,
        min_internal_similarity=0.75,
        use_csls=False,
    )

    fused_map = await consolidation.fuse(store)

    # e0 and e1 merge, while e0 and e2 must NEVER be mapped to the same canonical entity
    assert len(fused_map) == 1
    canon_e0 = fused_map.get("e0", "e0")
    canon_e1 = fused_map.get("e1", "e1")
    canon_e2 = fused_map.get("e2", "e2")
    assert canon_e0 == canon_e1
    assert canon_e0 != canon_e2


@pytest.mark.asyncio
async def test_phase5_argument_clustering_enforces_clique_constraints():
    """Verify EmbeddingArgumentClustering enforces min_internal_similarity during cluster formation."""
    # 3 TheoryAtoms: a0, a1, a2
    a0 = TheoryAtom(
        id="a0", text="Claim A", component_type="CLAIM", source_chunk_id="c1"
    )
    a1 = TheoryAtom(
        id="a1", text="Claim B", component_type="CLAIM", source_chunk_id="c2"
    )
    a2 = TheoryAtom(
        id="a2", text="Claim C", component_type="CLAIM", source_chunk_id="c3"
    )

    store = AsyncMock()
    store.get_theory_atoms.return_value = [a0, a1, a2]

    # Craft pairwise similarities where BOTH (0, 1) and (1, 2) exceed threshold 0.85:
    # sim(0, 1) = 0.88 >= 0.85, sim(1, 2) = 0.88 >= 0.85, sim(0, 2) = 0.5488 < 0.75
    embedding_model = AsyncMock()
    v0 = [0.88, 0.47497368, 0.0]
    v1 = [1.0, 0.0, 0.0]
    v2 = [0.88, -0.47497368, 0.0]
    embedding_model.aget_text_embedding_batch.return_value = [v0, v1, v2]

    clustering = EmbeddingArgumentClustering(
        embedding_model=embedding_model,
        similarity_threshold=0.85,
        min_internal_similarity=0.75,
    )

    clusters = await clustering.cluster(store)

    # Only a0 and a1 should be clustered together; a2 must not be merged despite sim(1, 2) = 0.88 >= 0.85
    assert len(clusters) == 1
    assert set(clusters[0]) == {"a0", "a1"}
    assert "a2" not in clusters[0]


# ---------------------------------------------------------------------------
# Criterion 2: Compositional Conformal Risk Control & Alpha Allocation
# ---------------------------------------------------------------------------


def test_decision_engine_config_global_alpha_budget_allocation():
    """Verify DecisionEngineConfig allocates per-phase alpha_m derived from global_alpha."""
    config = DecisionEngineConfig(
        global_alpha=0.05,
        risk_budget_weights={
            "phase2_linking": 0.20,
            "phase3_relations": 0.20,
            "phase3b_consolidation": 0.10,  # Irreversible structural phase gets tighter budget
            "phase4_argument_mining": 0.30,
            "phase5_fusion": 0.20,
        },
    )

    alphas = config.allocate_phase_alphas()

    # Sum of allocated alphas must be <= global_alpha (union bound guarantee)
    total_alpha = sum(alphas.values())
    assert np.isclose(total_alpha, 0.05, atol=1e-6)

    # Phase 3b consolidation gets tighter budget (0.10 * 0.05 = 0.005)
    assert np.isclose(alphas["phase3b_consolidation"], 0.005)
    # Phase 4 argument mining gets larger share (0.30 * 0.05 = 0.015)
    assert np.isclose(alphas["phase4_argument_mining"], 0.015)

    assert np.isclose(config.get_allocated_alpha("phase3b_consolidation"), 0.005)
    # Unweighted phase falls back to default conformal_alpha
    assert np.isclose(
        config.get_allocated_alpha("unknown_phase"), config.conformal_alpha
    )


def test_conformal_calibrator_allocate_risk_budget():
    """Verify ConformalCalibrator.allocate_risk_budget computes exact weighted risk allocations."""
    weights = {
        "p2": 1.0,
        "p3b": 0.5,
        "p4": 1.5,
        "p5": 1.0,
    }
    # Total weight = 4.0, global_alpha = 0.08
    allocated = ConformalCalibrator.allocate_risk_budget(
        global_alpha=0.08, weights=weights
    )

    assert np.isclose(sum(allocated.values()), 0.08)
    assert np.isclose(allocated["p2"], 0.08 * (1.0 / 4.0))  # 0.02
    assert np.isclose(allocated["p3b"], 0.08 * (0.5 / 4.0))  # 0.01 (tightest)
    assert np.isclose(allocated["p4"], 0.08 * (1.5 / 4.0))  # 0.03

    # Error handling on invalid weights
    with pytest.raises(ValueError, match="strictly positive"):
        ConformalCalibrator.allocate_risk_budget(
            global_alpha=0.05, weights={"p1": 0.0, "p2": -1.0}
        )


def test_conformal_calibrator_instance_allocated_alpha_lookup():
    """Verify ConformalCalibrator instance get_allocated_alpha integrates with global risk budget."""
    calibrator = ConformalCalibrator(
        alpha=0.05,
        global_alpha=0.04,
        risk_budget_weights={"phase3b": 0.25, "phase4": 0.75},
    )

    assert np.isclose(calibrator.get_allocated_alpha("phase3b"), 0.01)
    assert np.isclose(calibrator.get_allocated_alpha("phase4"), 0.03)
    assert np.isclose(calibrator.get_allocated_alpha("unlisted_phase"), 0.05)

    # Fingerprint includes global_alpha and risk_budget_weights
    fp = calibrator.fingerprint()
    assert fp["global_alpha"] == 0.04
    assert fp["risk_budget_weights"] == {"phase3b": 0.25, "phase4": 0.75}


def test_latent_graph_consolidation_fingerprint():
    """Verify LatentGraphConsolidation implements Fingerprintable with deterministic metadata."""
    consolidation = LatentGraphConsolidation(
        embedding_model=None,
        dense_similarity_threshold=0.88,
        relation_overlap_threshold=0.75,
        min_internal_similarity=0.72,
        conformal_merge_alpha=0.02,
        merge_confidence_threshold=0.85,
    )

    fp = consolidation.fingerprint()
    assert fp["class"] == "LatentGraphConsolidation"
    assert fp["dense_similarity_threshold"] == 0.88
    assert fp["relation_overlap_threshold"] == 0.75
    assert fp["min_internal_similarity"] == 0.72
    assert fp["conformal_merge_alpha"] == 0.02
    assert fp["merge_confidence_threshold"] == 0.85
    assert fp["embedding_model"] is None


def test_latent_graph_consolidation_from_config():
    """Verify LatentGraphConsolidation.from_config correctly sets merge and conformal thresholds."""
    from episteme_pipeline.config import ConsolidationVerificationConfig, Phase3bConfig

    cfg = Phase3bConfig(
        dense_similarity_threshold=0.89,
        relation_overlap_threshold=0.82,
        min_internal_similarity=0.73,
        verification=ConsolidationVerificationConfig(
            confidence_threshold=0.87,
            conformal_alpha=0.03,
        ),
    )

    consolidation = LatentGraphConsolidation.from_config(cfg)
    assert consolidation.dense_similarity_threshold == 0.89
    assert consolidation.relation_overlap_threshold == 0.82
    assert consolidation.min_internal_similarity == 0.73
    assert consolidation.merge_confidence_threshold == 0.87
    assert consolidation.conformal_merge_alpha == 0.03


def test_pipeline_config_sync_allocated_risk_budgets():
    """Verify PipelineConfig.sync_allocated_risk_budgets propagates allocated alphas across phases."""
    from episteme_pipeline.config import PipelineConfig

    config = PipelineConfig(
        decision_engine=DecisionEngineConfig(
            global_alpha=0.08,
            risk_budget_weights={
                "phase2_entity_discovery": 0.25,
                "phase3b_consolidation": 0.125,
                "phase4_argument_mining": 0.375,
                "phase5_fusion": 0.25,
            },
        )
    )

    config.sync_allocated_risk_budgets()

    # Total weight = 1.0, global_alpha = 0.08
    # phase2: 0.08 * 0.25 = 0.02
    # phase3b: 0.08 * 0.125 = 0.01
    # phase4: 0.08 * 0.375 = 0.03
    # phase5: 0.08 * 0.25 = 0.02
    assert np.isclose(config.phase2.conformal_linking_alpha, 0.02)
    assert np.isclose(config.phase3b.verification.conformal_alpha, 0.01)
    assert np.isclose(config.phase4.conformal_alpha, 0.03)
    assert np.isclose(config.phase5.gating.conformal_alpha, 0.02)


def test_decision_question_from_bundle_without_reflection():
    """Verify DecisionQuestion.from_bundle maps typed fields without reflection hacks."""
    from episteme_contracts.protocols.decision import DecisionQuestion
    from episteme_pipeline.prompts.models import StructuredPromptBundle

    bundle = StructuredPromptBundle(
        direct_template="Direct prompt for {topic}",
        decision_template="Should we fuse concepts on {topic}?",
        decision_criteria={"YES": "Fuse", "NO": "Keep separate"},
    )

    question = DecisionQuestion.from_bundle(
        bundle=bundle,
        type="choice",
        format_kwargs={"topic": "epistemology"},
        alpha=0.01,
    )

    assert question.question == "Should we fuse concepts on epistemology?"
    assert question.type == "choice"
    assert question.criteria == {"YES": "Fuse", "NO": "Keep separate"}
    assert question.alpha == 0.01


def test_pipeline_for_task_wires_calibrator_with_global_alpha_and_syncs():
    """Verify Pipeline.for_task wires ConformalCalibrator with global_alpha and syncs phase alphas."""
    from unittest.mock import MagicMock

    from episteme_contracts.protocols.decision import DecisionEngine
    from episteme_pipeline.config import PipelineConfig

    config = PipelineConfig(
        decision_engine=DecisionEngineConfig(
            global_alpha=0.04,
            risk_budget_weights={
                "phase2_entity_discovery": 0.25,
                "phase3b_consolidation": 0.25,
                "phase4_argument_mining": 0.25,
                "phase5_fusion": 0.25,
            },
        )
    )

    mock_llm = MagicMock()
    mock_llm.model = "test-model"
    mock_llm.temperature = 0.0

    mock_embed = AsyncMock()
    mock_embed.aget_text_embedding_batch = AsyncMock(return_value=[[0.1, 0.2]])

    mock_cross = MagicMock()
    mock_cross.predict = MagicMock(return_value=[0.9])

    mock_engine = MagicMock(spec=DecisionEngine)
    mock_engine.name = "mock_jev"
    mock_engine.evaluate_choice = AsyncMock()

    from episteme_pipeline.runtime import DecisionPorts, ModelPorts, PipelineBuilder

    pipeline = (
        PipelineBuilder(
            config=config,
            models=ModelPorts(
                llm=mock_llm,
                embedding_model=mock_embed,
                cross_encoder=mock_cross,
            ),
        )
        .with_decision(DecisionPorts(decision_engine=mock_engine))
        .build(task="knowledge_graph")
    )

    # Check that calibrator on observable decision engine received global_alpha
    obs_engine = pipeline.decision_engine
    assert obs_engine is not None
    assert obs_engine.calibrator is not None
    assert obs_engine.calibrator.global_alpha == 0.04
    assert np.isclose(
        obs_engine.calibrator.get_allocated_alpha("phase3b_consolidation"), 0.01
    )

    # Check that phase configs were synced
    assert np.isclose(pipeline.config.phase2.conformal_linking_alpha, 0.01)
    assert np.isclose(pipeline.config.phase3b.verification.conformal_alpha, 0.01)
    assert np.isclose(pipeline.config.phase4.conformal_alpha, 0.01)
    assert np.isclose(pipeline.config.phase5.gating.conformal_alpha, 0.01)


def test_clique_constrained_components_max_diameter():
    """Verify clique_constrained_components enforces max_diameter bounds."""
    # 3 nodes: 0, 1, 2
    # sim(0, 1) = 0.95, sim(1, 2) = 0.85, sim(0, 2) = 0.75
    # Distances: d(0, 1) = 0.05, d(1, 2) = 0.15, d(0, 2) = 0.25
    sim_matrix = np.array(
        [
            [1.00, 0.95, 0.75],
            [0.95, 1.00, 0.85],
            [0.75, 0.85, 1.00],
        ]
    )
    edges = [(0, 1), (1, 2), (0, 2)]

    # With max_diameter=0.20, merging {0, 1} and {2} is blocked because d(0, 2) = 0.25 > 0.20
    # even though all similarities exceed min_internal_similarity=0.70!
    clusters = clique_constrained_components(
        3, edges, sim_matrix, min_internal_similarity=0.70, max_diameter=0.20
    )
    assert len(clusters) == 2
    assert [0, 1] in clusters
    assert [2] in clusters

    # With max_diameter=0.30, merging is permitted
    clusters_loose = clique_constrained_components(
        3, edges, sim_matrix, min_internal_similarity=0.70, max_diameter=0.30
    )
    assert len(clusters_loose) == 1
    assert clusters_loose[0] == [0, 1, 2]


def test_clique_constrained_components_deterministic_ordering_and_edge_cases():
    """Verify clique_constrained_components handles edge cases and returns deterministically sorted clusters."""
    # Empty nodes
    assert clique_constrained_components(0, [], np.zeros((0, 0))) == []

    # Empty edges: singletons sorted
    sim = np.eye(3)
    singletons = clique_constrained_components(3, [], sim)
    assert singletons == [[0], [1], [2]]

    # Self-loops and out-of-bounds edges are safely ignored
    dirty_edges = [(0, 0), (1, 1), (0, 1), (5, 9)]
    sim_pair = np.array(
        [
            [1.0, 0.9, 0.1],
            [0.9, 1.0, 0.1],
            [0.1, 0.1, 1.0],
        ]
    )
    comps = clique_constrained_components(
        3, dirty_edges, sim_pair, min_internal_similarity=0.8
    )
    assert comps == [[0, 1], [2]]


def test_embedding_argument_clustering_fingerprint():
    """Verify EmbeddingArgumentClustering implements deterministic fingerprinting."""
    clustering = EmbeddingArgumentClustering(
        embedding_model=None,
        similarity_threshold=0.88,
        max_components=5000,
        min_internal_similarity=0.78,
        max_diameter=0.25,
    )

    fp = clustering.fingerprint()
    assert fp["class"] == "EmbeddingArgumentClustering"
    assert fp["similarity_threshold"] == 0.88
    assert fp["max_components"] == 5000
    assert fp["min_internal_similarity"] == 0.78
    assert fp["max_diameter"] == 0.25
    assert fp["embedding_model"] is None


def test_decision_engine_config_fallback_on_invalid_weights():
    """Verify DecisionEngineConfig gracefully falls back when total weight <= 0."""
    config = DecisionEngineConfig(
        conformal_alpha=0.05,
        risk_budget_weights={"p1": 0.0, "p2": -1.0},
    )
    alphas = config.allocate_phase_alphas()
    assert alphas["p1"] == 0.05
    assert alphas["p2"] == 0.05
