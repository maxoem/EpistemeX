"""Sovereign offline evaluation walkthrough for ``episteme-eval``.

Demonstrates zero-pipeline, zero-database, zero-API-key evaluation across
four core pillars:
1. Bourbaki structuralist subsumption & specialization poset (``TheoryNetView``).
2. Knowledge graph exact-match, token-overlap, polarity, and edit-rate scoring (``KnowledgeGraphView``).
3. Extrinsic subgraph retrieval with ``InMemoryEmbeddingGraphReader`` (``RetrievalView``).
4. Tier-0 floor baseline comparison & cluster-level statistical comparison.

Run
---
    rtk uv run python packages/episteme-eval/examples/evaluation_run.py
    rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode structuralist
    rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode kg
    rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode retrieval
    rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode baseline
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    CostLatencyProfile,
    EvaluationDomain,
    EvaluationSliceResult,
)
from episteme_contracts.schema import DEFAULT_SCHEMA
from episteme_eval import (
    ClusterMetricSeries,
    EvaluationComparator,
    GraphEditRateScorer,
    HeuristicClauseTripleFloor,
    InMemoryEmbeddingGraphReader,
    OptimalBipartiteTripleAligner,
    OptimalStructuralistAligner,
    PolarityConcordanceEvaluator,
    RetrievalQuerySpec,
    SpecializationPosetEvaluator,
    StatisticalComparisonEngine,
    StrictExactTripleEvaluator,
    StructuralistSubsumptionEvaluator,
    SubgraphRetrievalEvaluator,
    TokenOverlapTripleScorer,
    load_structuralist_benchmark,
)
from episteme_eval.hydration.views import (
    SnapshotKnowledgeGraphView,
    SnapshotRetrievalView,
    SnapshotTheoryNetView,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STNB_BENCHMARK = REPO_ROOT / "datasets" / "stnb_freud_unbewusste_1915_de.jsonld"
DEFAULT_CPM_QUERIES = REPO_ROOT / "datasets" / "stnb_cpm_queries.yaml"


class DeterministicHashEmbedder:
    """Offline SHA-256 token-hash embedder satisfying :class:`EmbeddingModel`."""

    def __init__(self, dims: int = 64) -> None:
        """Initialize deterministic token-hash embedder."""
        self._dims = dims

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic embedder configuration fingerprint."""
        return {"class": type(self).__name__, "dims": self._dims}

    def _embed_sync(self, text: str) -> list[float]:
        """Project ``text`` into a normalized 64-d signed token-hash vector."""
        vec = [0.0] * self._dims
        tokens = re.findall(r"[a-zA-Z0-9_]+", text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self._dims
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm <= 1e-12:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    async def aget_text_embedding(self, text: str) -> list[float]:
        """Return normalized deterministic embedding for a single string."""
        return self._embed_sync(text)

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        """Return normalized deterministic embeddings for a batch of strings."""
        return [self._embed_sync(t) for t in texts]


def create_sample_cpm_theory_net() -> TheoryNet:
    """Create a sample Classical Particle Mechanics ``TheoryNet`` for demos."""
    atoms = [
        TheoryAtom(
            id="str:T_CPM_Base",
            text="Classical Particle Mechanics Base",
            component_type="theory_element",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:T_CPM_Grav",
            text="Gravitation Specialization",
            component_type="theory_element",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:T_CPM_Harmonic",
            text="Harmonic Oscillator Specialization",
            component_type="theory_element",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:M_CPM_Newton1",
            text="Newton First Law of Inertia",
            component_type="actual_model",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:M_CPM_Newton2",
            text="Newton Second Law F = m * a",
            component_type="actual_model",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:M_CPM_Newton3",
            text="Newton Third Law Action and Reaction",
            component_type="actual_model",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:M_CPM_Grav",
            text="Inverse Square Law of Gravitation",
            component_type="actual_model",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:M_CPM_Hooke",
            text="Hooke Restoring Force Law",
            component_type="actual_model",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:Mp_CPM",
            text="Potential Models of Particle Kinematics",
            component_type="potential_model",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:Mpp_CPM",
            text="Partial Potential Models (Kinematics)",
            component_type="partial_potential_model",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:GC_Mass",
            text="Mass Invariance Constraint",
            component_type="constraint",
            source_chunk_id="chunk_0",
        ),
        TheoryAtom(
            id="str:I0_PlanetaryOrbits",
            text="Keplerian Planetary Orbits",
            component_type="paradigm",
            source_chunk_id="chunk_0",
        ),
    ]
    relations = [
        TheoryRelation(
            source_id="str:T_CPM_Grav",
            target_id="str:T_CPM_Base",
            relation_type="SPECIALIZES",
            confidence=1.0,
            scope="global",
        ),
        TheoryRelation(
            source_id="str:T_CPM_Harmonic",
            target_id="str:T_CPM_Base",
            relation_type="SPECIALIZES",
            confidence=1.0,
            scope="global",
        ),
    ]
    return TheoryNet(atoms=atoms, relations=relations)


async def run_structuralist_demo(
    benchmark_path: Path = DEFAULT_STNB_BENCHMARK,
) -> tuple[EvaluationSliceResult, EvaluationSliceResult]:
    """Evaluate Bourbaki capability subsumption and specialization poset on STNB."""
    bundle = load_structuralist_benchmark(
        benchmark_path,
        regime="full_document_haystack",
    )
    gold_view = bundle.to_theory_net_view()
    aligner = OptimalStructuralistAligner(schema=bundle.schema_config)
    alignment = await aligner.align(gold_view, gold_view)

    subsumption = await StructuralistSubsumptionEvaluator(
        schema=bundle.schema_config,
        aligner=aligner,
    ).evaluate(gold_view, gold_view, alignment=alignment)
    poset = await SpecializationPosetEvaluator(
        schema=bundle.schema_config,
        aligner=aligner,
    ).evaluate(gold_view, gold_view, alignment=alignment)
    return subsumption, poset


async def run_kg_demo() -> dict[str, EvaluationSliceResult]:
    """Evaluate L2 KG triples via exact-match, token-overlap, polarity, and edit rate."""
    ref_entities = [
        L2Entity(id="e_newton", name="Isaac Newton", label="Concept"),
        L2Entity(id="e_principia", name="Principia", label="Concept"),
        L2Entity(id="e_inertia", name="Inertia", label="Concept"),
    ]
    ref_triples = [
        L2Triple(
            subject_id="e_newton",
            predicate="SUPPORTS",
            object_id="e_inertia",
            confidence=0.95,
            scope="global",
        ),
        L2Triple(
            subject_id="e_principia",
            predicate="EXPLAINS",
            object_id="e_inertia",
            confidence=0.90,
            scope="local",
        ),
    ]
    pred_triples = [
        L2Triple(
            subject_id="e_newton",
            predicate="SUPPORTS",
            object_id="e_inertia",
            confidence=0.92,
            scope="global",
        ),
        L2Triple(
            subject_id="e_principia",
            predicate="REFUTES",
            object_id="e_inertia",
            confidence=0.65,
            scope="local",
        ),
    ]
    ref_view = SnapshotKnowledgeGraphView(
        entities=ref_entities,
        local_triples=[t for t in ref_triples if t.scope == "local"],
        global_triples=[t for t in ref_triples if t.scope == "global"],
    )
    pred_view = SnapshotKnowledgeGraphView(
        entities=ref_entities,
        local_triples=[t for t in pred_triples if t.scope == "local"],
        global_triples=[t for t in pred_triples if t.scope == "global"],
    )
    aligner = OptimalBipartiteTripleAligner(schema=DEFAULT_SCHEMA)
    alignment = await aligner.align(pred_view, ref_view)

    return {
        "exact": await StrictExactTripleEvaluator(schema=DEFAULT_SCHEMA).evaluate(
            pred_view, ref_view, alignment=alignment
        ),
        "token_overlap": await TokenOverlapTripleScorer(schema=DEFAULT_SCHEMA).evaluate(
            pred_view, ref_view, alignment=alignment
        ),
        "polarity": await PolarityConcordanceEvaluator(
            schema=DEFAULT_SCHEMA, aligner=aligner
        ).evaluate(pred_view, ref_view, alignment=alignment),
        "edit_rate": await GraphEditRateScorer(
            schema=DEFAULT_SCHEMA, aligner=aligner
        ).evaluate(pred_view, ref_view, alignment=alignment),
    }


async def run_retrieval_demo(
    queries_path: Path = DEFAULT_CPM_QUERIES,
) -> EvaluationSliceResult:
    """Run offline extrinsic subgraph retrieval using :class:`InMemoryEmbeddingGraphReader`."""
    net = create_sample_cpm_theory_net()
    embedder = DeterministicHashEmbedder()
    reader = InMemoryEmbeddingGraphReader(
        theory_atoms=net.atoms,
        theory_relations=net.relations,
        embedding_model=embedder,
    )
    ret_view = SnapshotRetrievalView(
        graph_reader=reader,
        cost_profile=CostLatencyProfile(),
    )
    raw = yaml.safe_load(queries_path.read_text(encoding="utf-8")) or {}
    specs = [
        RetrievalQuerySpec(
            query_id=str(q["id"]),
            query_text=str(q["query"]),
            gold_target_ids=tuple(str(t) for t in q.get("gold_target_ids", ())),
        )
        for q in raw.get("queries", [])
    ]
    evaluator = SubgraphRetrievalEvaluator(embedding_model=embedder, top_k=10)
    return await evaluator.evaluate(ret_view, specs)


async def run_baseline_and_stats_demo() -> dict[str, Any]:
    """Compare a Tier-0 clause floor against a predicted graph with cluster stats."""
    docs = [
        L1Document(
            id="doc_1",
            title="Synthetic Principia",
            source_path="synthetic.txt",
            chapter_count=1,
            chunk_count=1,
        )
    ]
    chunks = [
        L1Chunk(
            id="chunk_1",
            source_doc_id="doc_1",
            text="Newton supports Inertia. Hooke explains Springs.",
            sequence_index=0,
            token_count=8,
        )
    ]
    floor = HeuristicClauseTripleFloor(schema=DEFAULT_SCHEMA)
    floor_res = floor.extract_chunks(chunks, documents=docs)
    gold_view = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="newton", name="Newton", label="Concept"),
            L2Entity(id="inertia", name="Inertia", label="Concept"),
        ],
        local_triples=[
            L2Triple(
                subject_id="newton",
                predicate="SUPPORTS",
                object_id="inertia",
                confidence=1.0,
                scope="local",
            )
        ],
    )
    scorer = TokenOverlapTripleScorer(schema=DEFAULT_SCHEMA)
    floor_slice = await scorer.evaluate(floor_res.snapshot.knowledge_graph, gold_view)
    oracle_slice = await scorer.evaluate(gold_view, gold_view)

    comparator = EvaluationComparator()
    f1_base = next(
        m for m in floor_slice.metrics if m.name == "continuous_token_overlap_f1"
    )
    f1_cand = next(
        m for m in oracle_slice.metrics if m.name == "continuous_token_overlap_f1"
    )
    paired_delta = comparator.compare_metrics(f1_base, f1_cand)

    # Demonstrate N < 20 low-power guardrail in StatisticalComparisonEngine
    stats_engine = StatisticalComparisonEngine(resamples=500, seed=42)
    base_series = ClusterMetricSeries(
        metric_name="continuous_token_overlap_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        stat_kind="macro_mean",
        cluster_values={"doc_1": f1_base.value, "doc_2": 0.4},
    )
    cand_series = ClusterMetricSeries(
        metric_name="continuous_token_overlap_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        stat_kind="macro_mean",
        cluster_values={"doc_1": f1_cand.value, "doc_2": 0.9},
    )
    comparison = stats_engine.compare_cluster_series(
        [base_series],
        [cand_series],
        baseline_run_id="tier0_floor",
        candidate_run_id="oracle_kg",
        dataset_id="cpm_demo",
    )
    return {
        "paired_delta": paired_delta,
        "cluster_comparison": comparison,
        "snapshot_view_type": type(
            SnapshotTheoryNetView(theory_net=create_sample_cpm_theory_net())
        ).__name__,
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the sovereign evaluation walkthrough."""
    parser = argparse.ArgumentParser(
        description="Run sovereign offline episteme-eval benchmark scenarios."
    )
    parser.add_argument(
        "--mode",
        choices=("all", "structuralist", "kg", "retrieval", "baseline"),
        default="all",
        help="Evaluation scenario to execute (default: all).",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


async def _run_selected(mode: str) -> None:
    """Execute the selected evaluation scenarios and print concise summaries."""
    if mode in ("all", "structuralist"):
        sub_slice, poset_slice = await run_structuralist_demo()
        print("[structuralist]", {m.name: m.value for m in sub_slice.metrics[:5]})
        print("[poset]", {m.name: m.value for m in poset_slice.metrics[:5]})
    if mode in ("all", "kg"):
        kg_slices = await run_kg_demo()
        for name, sl in kg_slices.items():
            print(f"[kg:{name}]", {m.name: m.value for m in sl.metrics[:4]})
    if mode in ("all", "retrieval"):
        ret_slice = await run_retrieval_demo()
        print("[retrieval]", {m.name: m.value for m in ret_slice.metrics})
    if mode in ("all", "baseline"):
        res = await run_baseline_and_stats_demo()
        print(
            "[baseline]",
            res["paired_delta"].delta,
            "low_power=",
            res["cluster_comparison"].deltas[0].low_power,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Entrypoint for the sovereign ``episteme-eval`` example script."""
    args = parse_args(argv)
    asyncio.run(_run_selected(args.mode))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
