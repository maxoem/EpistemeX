"""Tests for ``OptimalStructuralistAligner`` and ``GraphAlignmentCache``."""

from __future__ import annotations

from pathlib import Path

import epistemetrics as em
import pytest
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.domain import TheoryAtom, TheoryNet, TheoryRelation
from episteme_contracts.evaluation import AlignmentStatus, EvaluationDomain
from episteme_contracts.fingerprint import find_components
from episteme_eval.alignment import (
    GraphAlignmentCache,
    OptimalBipartiteTripleAligner,
    OptimalStructuralistAligner,
)
from episteme_eval.hydration.views import (
    SnapshotKnowledgeGraphView,
    SnapshotTheoryNetView,
)


@pytest.mark.asyncio
async def test_optimal_structuralist_aligner_beats_greedy_on_conflicting_weights() -> (
    None
):
    """Verify OptimalStructuralistAligner finds |M|=2 where greedy sorting gets |M|=1."""
    gold = em.TheoryGraph(name="GoldGreedyTrap")
    gold.add_node("g1", name="alpha beta gamma", node_type=em.NodeType.ACTUAL_MODEL)
    gold.add_node("g2", name="alpha", node_type=em.NodeType.ACTUAL_MODEL)

    pred = em.TheoryGraph(name="PredGreedyTrap")
    pred.add_node("p1", name="alpha beta gamma", node_type=em.NodeType.ACTUAL_MODEL)
    pred.add_node("p2", name="gamma", node_type=em.NodeType.ACTUAL_MODEL)

    aligner = OptimalStructuralistAligner(sim_threshold=0.65)
    alignment = await aligner.align(pred, gold, run_id="r-conf", dataset_id="d-conf")

    matched = {
        (entry.ref_id, entry.pred_id)
        for entry in alignment.node_alignments
        if entry.pred_id is not None and entry.ref_id is not None
    }
    assert matched == {("g1", "p2"), ("g2", "p1")}


@pytest.mark.asyncio
async def test_optimal_structuralist_aligner_class_stratified_and_curation(
    tmp_path: Path,
) -> None:
    """Verify OptimalStructuralistAligner matches Bourbaki classes, honors ledger, and caches."""
    pred_net = TheoryNet(
        atoms=[
            TheoryAtom(
                id="p_mp",
                text="Kinematics base sets",
                component_type="potential_model",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p_m",
                text="F = m * a",
                component_type="actual_model",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="p_t",
                text="Classical Mechanics",
                component_type="theory_element",
                source_chunk_id="c1",
            ),
        ],
        relations=[
            TheoryRelation(
                source_id="p_t",
                target_id="p_m",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            )
        ],
    )
    gold_net = TheoryNet(
        atoms=[
            TheoryAtom(
                id="g_mp",
                text="Kinematics base sets",
                component_type="potential_model",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g_m",
                text="F = m * a",
                component_type="actual_model",
                source_chunk_id="c1",
            ),
            TheoryAtom(
                id="g_t",
                text="Classical Mechanics",
                component_type="theory_element",
                source_chunk_id="c1",
            ),
        ],
        relations=[
            TheoryRelation(
                source_id="g_t",
                target_id="g_m",
                relation_type="SUPPORTS_ARG",
                confidence=1.0,
                scope="local",
            )
        ],
    )

    cache = GraphAlignmentCache(tmp_path / "reports")
    aligner = OptimalStructuralistAligner(sim_threshold=0.5, cache=cache)
    assert aligner.domain == EvaluationDomain.THEORY_NET
    # Cache must be FingerprintExcluded from find_components()
    assert "cache" not in find_components(aligner)

    pred_view = SnapshotTheoryNetView(theory_net=pred_net)
    gold_view = SnapshotTheoryNetView(theory_net=gold_net)

    a1 = await aligner.align(pred_view, gold_view, run_id="r1", dataset_id="stnb")
    assert cache.misses == 1
    assert cache.hits == 0
    assert len([n for n in a1.node_alignments if n.pred_id and n.ref_id]) == 3
    assert a1.attribute_agreement is not None
    assert a1.attribute_agreement.aligned_coverage_recall == pytest.approx(1.0)

    # Repeat call hits disk cache deterministically
    a2 = await aligner.align(pred_view, gold_view, run_id="r1", dataset_id="stnb")
    assert cache.hits == 1
    assert a2 == a1

    # Curation override invalidates cache key and forces CURATED_MATCH / SPURIOUS
    ledger = EpistemicCurationLedger(cannot_link_entities={("p_mp", "g_mp")})
    aligner_curated = OptimalStructuralistAligner(
        sim_threshold=0.5, curation_ledger=ledger, cache=cache
    )
    a3 = await aligner_curated.align(
        pred_view, gold_view, run_id="r1", dataset_id="stnb"
    )
    assert cache.misses == 2
    by_pred = {n.pred_id: n for n in a3.node_alignments if n.pred_id}
    assert by_pred["p_mp"].status == AlignmentStatus.SPURIOUS


@pytest.mark.asyncio
async def test_graph_alignment_cache_invalidates_on_threshold_and_embedding_model(
    tmp_path: Path,
) -> None:
    """Verify GraphAlignmentCache hits on identical state and invalidates on threshold/EmbeddingModel change."""

    class _EmbedA:
        model_name = "embed-model-v1"

        async def aget_text_embedding(self, text: str) -> list[float]:
            return [1.0, 0.0]

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    class _EmbedB:
        model_name = "embed-model-v2"

        async def aget_text_embedding(self, text: str) -> list[float]:
            return [1.0, 0.0]

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    from episteme_contracts.domain import L2Entity, L2Triple

    view = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="e1", label="Concept", name="Mass"),
            L2Entity(id="e2", label="Concept", name="Force"),
        ],
        global_triples=[
            L2Triple(
                subject_id="e1",
                predicate="IMPLIES",
                object_id="e2",
                confidence=1.0,
                scope="global",
            )
        ],
    )

    cache = GraphAlignmentCache(tmp_path / "reports")
    aligner_a = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        embedding_model=_EmbedA(),
        node_sim_threshold=0.55,
        cache=cache,
    )
    await aligner_a.align(view, view, run_id="r1", dataset_id="d1")
    await aligner_a.align(view, view, run_id="r1", dataset_id="d1")
    assert cache.misses == 1
    assert cache.hits == 1

    # Threshold change -> cache miss
    aligner_thresh = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        embedding_model=_EmbedA(),
        node_sim_threshold=0.65,
        cache=cache,
    )
    await aligner_thresh.align(view, view, run_id="r1", dataset_id="d1")
    assert cache.misses == 2

    # EmbeddingModel change -> cache miss
    aligner_emb = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        embedding_model=_EmbedB(),
        node_sim_threshold=0.55,
        cache=cache,
    )
    await aligner_emb.align(view, view, run_id="r1", dataset_id="d1")
    assert cache.misses == 3

    cache_files = list((tmp_path / "reports" / "_alignment_cache").glob("*.json"))
    assert len(cache_files) == 3


@pytest.mark.asyncio
async def test_graph_alignment_cache_invalidates_for_slotted_embedding_dataclass(
    tmp_path: Path,
) -> None:
    """Verify cache invalidation across two instances of the same @dataclass(slots=True) EmbeddingModel."""
    from dataclasses import dataclass

    from episteme_contracts.domain import L2Entity

    @dataclass(slots=True)
    class _SlottedEmbedder:
        model_name: str
        dimension: int = 2

        async def aget_text_embedding(self, text: str) -> list[float]:
            return [1.0, 0.0]

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    view = SnapshotKnowledgeGraphView(
        entities=[L2Entity(id="e1", label="Concept", name="Inertia")]
    )
    cache = GraphAlignmentCache(tmp_path / "slotted_reports")
    a1 = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        embedding_model=_SlottedEmbedder(model_name="embed-v1"),
        cache=cache,
    )
    a2 = OptimalBipartiteTripleAligner(
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        embedding_model=_SlottedEmbedder(model_name="embed-v2"),
        cache=cache,
    )
    await a1.align(view, view, run_id="r1", dataset_id="d1")
    await a2.align(view, view, run_id="r1", dataset_id="d1")
    assert cache.misses == 2
