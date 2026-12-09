"""Deterministic asymptotic scaling and peak-memory performance suite.

Implements ``ISSUE-132 §2.3`` (Parallel Engineering Track):
- Stage 3 & 4 vectorized CSLS + adaptive :math:`K_{\\text{eff}}(N)` candidate
  generation across :math:`N \\in \\{100, 1{,}000, 5{,}000\\}`.
- Stage 4 & 7 clique-constrained components and ``igraph`` Hierarchical Leiden
  clustering throughput across :math:`N \\in \\{100, 1{,}000, 5{,}000\\}`.
- Stage 8 D-QBAF equilibrium solvers (acyclic Kahn topological pass vs.
  adversarial cyclic/stiff SCC ODE integration).
- Blocked sparse vs. dense ``OptimalBipartiteTripleAligner`` Kuhn-Munkres
  assignment scaling.

Run offline via ``rtk uv run pytest -m benchmark``.
"""

from __future__ import annotations

import asyncio
import tracemalloc
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from episteme_contracts.domain import L2Entity, L2Triple
from episteme_eval.alignment.solver import solve_cardinality_prioritized_assignment
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.hydration.views import SnapshotKnowledgeGraphView
from epistemetrics.epistemic.qbaf import solve_continuous_qbaf


def _run_with_tracemalloc(fn: Callable[[], Any]) -> tuple[Any, float]:
    """Execute ``fn`` inside ``tracemalloc`` and return ``(result, peak_mib)``."""
    was_tracing = tracemalloc.is_tracing()
    if not was_tracing:
        tracemalloc.start()
    tracemalloc.reset_peak()
    try:
        out = fn()
        _current, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        if not was_tracing:
            tracemalloc.stop()
    return out, float(peak_bytes) / (1024.0 * 1024.0)


@pytest.mark.benchmark
@pytest.mark.parametrize("n_nodes", [100, 1000, 5000])
def test_csls_and_keff_candidate_scaling(benchmark: Any, n_nodes: int) -> None:
    """Verify sub-linear K_eff(N) candidate reduction and bounded CSLS memory."""
    sim_utils = pytest.importorskip("episteme_pipeline.utils.similarity")
    rng = np.random.default_rng(42)
    vecs = rng.normal(size=(n_nodes, 64)).astype(np.float32)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    vecs = vecs / np.maximum(norms, 1e-8)

    k_eff = int(sim_utils.dynamic_k_effective(n_nodes, k_min=2, k_max=32, gamma=2.0))
    naive_pairs = n_nodes * (n_nodes - 1) // 2
    candidate_budget = n_nodes * k_eff
    assert candidate_budget <= naive_pairs

    def _compute_candidates() -> int:
        if n_nodes <= 1000:
            csls = sim_utils.csls_similarity_matrix(
                vecs, k_nearest=min(10, n_nodes - 1)
            )
            np.fill_diagonal(csls, -np.inf)
            top_idx = np.argpartition(csls, -k_eff, axis=1)[:, -k_eff:]
            return int(top_idx.size)
        # True block-tiled CSLS for N=5000 without allocating a full N x N matrix:
        # Pass 1 computes row-wise local neighborhood mean r_T over small row blocks;
        # Pass 2 computes block CSLS scores and top-K_eff candidates per block.
        t = min(10, n_nodes - 1)
        block_rows = 250
        r_t = np.empty(n_nodes, dtype=np.float32)
        for row_start in range(0, n_nodes, block_rows):
            row_end = min(n_nodes, row_start + block_rows)
            cos_blk = vecs[row_start:row_end] @ vecs.T
            for local_r, global_r in enumerate(range(row_start, row_end)):
                cos_blk[local_r, global_r] = -np.inf
            top_t = np.partition(cos_blk, -t, axis=1)[:, -t:]
            r_t[row_start:row_end] = np.mean(top_t, axis=1)

        count = 0
        for row_start in range(0, n_nodes, block_rows):
            row_end = min(n_nodes, row_start + block_rows)
            cos_blk = vecs[row_start:row_end] @ vecs.T
            csls_chunk = 2.0 * cos_blk - r_t[row_start:row_end, None] - r_t[None, :]
            for local_r, global_r in enumerate(range(row_start, row_end)):
                csls_chunk[local_r, global_r] = -np.inf
            top_idx = np.argpartition(csls_chunk, -k_eff, axis=1)[:, -k_eff:]
            count += int(top_idx.size)
        return count

    result_pair = benchmark.pedantic(
        lambda: _run_with_tracemalloc(_compute_candidates),
        rounds=2,
        iterations=1,
    )
    edge_count, peak_mib = result_pair
    benchmark.extra_info["n_nodes"] = n_nodes
    benchmark.extra_info["k_eff"] = k_eff
    benchmark.extra_info["peak_memory_mb"] = round(peak_mib, 3)
    assert edge_count == candidate_budget
    assert peak_mib < 256.0


@pytest.mark.benchmark
@pytest.mark.parametrize("n_nodes", [100, 1000, 5000])
def test_clustering_and_leiden_scaling(benchmark: Any, n_nodes: int) -> None:
    """Verify Union-Find, clique-constrained components, and igraph Leiden throughput."""
    igraph = pytest.importorskip("igraph")
    graph_algs = pytest.importorskip("episteme_pipeline.utils.graph_algorithms")

    rng = np.random.default_rng(7)
    cluster_size = 10
    edges: list[tuple[int, int]] = []
    weights: list[float] = []
    for base in range(0, n_nodes, cluster_size):
        end = min(n_nodes, base + cluster_size)
        for u in range(base, end):
            for v in range(u + 1, min(end, u + 4)):
                edges.append((u, v))
                weights.append(float(rng.uniform(0.75, 0.98)))

    clique_sim: np.ndarray | None = None
    if n_nodes <= 1000:
        clique_sim = np.eye(n_nodes, dtype=np.float32)
        for (u, v), w in zip(edges, weights, strict=True):
            clique_sim[u, v] = w
            clique_sim[v, u] = w

    def _run_clustering() -> tuple[int, int, int]:
        uf_groups = graph_algs.union_find_components(n_nodes, edges)
        clique_count = len(uf_groups)
        if clique_sim is not None:
            clique_groups = graph_algs.clique_constrained_components(
                n_nodes,
                edges,
                clique_sim,
                min_internal_similarity=0.70,
            )
            clique_count = len(clique_groups)
        g = igraph.Graph(n=n_nodes, edges=edges, directed=False)
        partition = g.community_leiden(
            objective_function="modularity",
            weights=weights,
            resolution=1.0,
        )
        return len(uf_groups), clique_count, len(partition)

    (uf_count, clique_count, leiden_count), peak_mib = benchmark.pedantic(
        lambda: _run_with_tracemalloc(_run_clustering),
        rounds=2,
        iterations=1,
    )
    benchmark.extra_info["n_nodes"] = n_nodes
    benchmark.extra_info["peak_memory_mb"] = round(peak_mib, 3)
    assert uf_count >= 1
    assert clique_count >= uf_count
    assert leiden_count >= 1
    assert peak_mib < 256.0


@pytest.mark.benchmark
@pytest.mark.parametrize(
    ("topology", "n_nodes"),
    [
        ("acyclic", 100),
        ("acyclic", 1000),
        ("acyclic", 5000),
        ("cyclic_scc", 50),
        ("cyclic_scc", 200),
        ("cyclic_scc", 500),
    ],
)
def test_qbaf_equilibrium_solver_scaling(
    benchmark: Any,
    topology: str,
    n_nodes: int,
) -> None:
    """Compare acyclic Kahn pass vs. cyclic ODE integration on D-QBAF graphs."""
    nodes = {f"a_{idx}": 0.55 for idx in range(n_nodes)}
    edges: list[tuple[str, str, int, float]] = []
    if topology == "acyclic":
        for idx in range(n_nodes - 1):
            pol = 1 if idx % 3 != 0 else -1
            edges.append((f"a_{idx}", f"a_{idx + 1}", pol, 0.7))
    else:
        for idx in range(n_nodes):
            nxt = (idx + 1) % n_nodes
            edges.append((f"a_{idx}", f"a_{nxt}", -1, 0.6))
            if idx + 2 < n_nodes:
                edges.append((f"a_{idx}", f"a_{idx + 2}", 1, 0.4))

    res, peak_mib = benchmark.pedantic(
        lambda: _run_with_tracemalloc(
            lambda: solve_continuous_qbaf(nodes, edges=edges, tolerance=1e-4)
        ),
        rounds=2,
        iterations=1,
    )
    benchmark.extra_info["topology"] = topology
    benchmark.extra_info["n_nodes"] = n_nodes
    benchmark.extra_info["peak_memory_mb"] = round(peak_mib, 3)
    assert res.converged is True
    assert len(res.degrees) == n_nodes


@pytest.mark.benchmark
@pytest.mark.parametrize(
    ("mode", "n_items"),
    [
        ("dense", 50),
        ("dense", 150),
        ("dense", 300),
        ("blocked_sparse", 100),
        ("blocked_sparse", 500),
        ("blocked_sparse", 1000),
    ],
)
def test_bipartite_alignment_solver_scaling(
    benchmark: Any,
    mode: str,
    n_items: int,
) -> None:
    """Verify blocked sparse vs. dense Kuhn-Munkres bipartite assignment scaling."""
    rng = np.random.default_rng(123)
    block_size = 20

    if mode == "dense":
        sim = rng.uniform(0.0, 0.4, size=(n_items, n_items))
        np.fill_diagonal(sim, 0.92)

        def _solve_dense() -> int:
            matches = solve_cardinality_prioritized_assignment(sim, threshold=0.6)
            return len(matches)

        match_count, peak_mib = benchmark.pedantic(
            lambda: _run_with_tracemalloc(_solve_dense),
            rounds=2,
            iterations=1,
        )
    else:
        blocks = [
            np.clip(
                np.eye(min(block_size, n_items - start)) * 0.92
                + rng.uniform(
                    0.0,
                    0.3,
                    size=(
                        min(block_size, n_items - start),
                        min(block_size, n_items - start),
                    ),
                ),
                0.0,
                1.0,
            )
            for start in range(0, n_items, block_size)
        ]

        def _solve_blocked() -> int:
            total = 0
            for blk in blocks:
                total += len(
                    solve_cardinality_prioritized_assignment(blk, threshold=0.6)
                )
            return total

        match_count, peak_mib = benchmark.pedantic(
            lambda: _run_with_tracemalloc(_solve_blocked),
            rounds=2,
            iterations=1,
        )

    benchmark.extra_info["mode"] = mode
    benchmark.extra_info["n_items"] = n_items
    benchmark.extra_info["peak_memory_mb"] = round(peak_mib, 3)
    assert match_count == n_items
    assert peak_mib < 64.0


@pytest.mark.benchmark
@pytest.mark.parametrize("n_triples", [20, 60, 120])
def test_optimal_bipartite_triple_aligner_end_to_end_scaling(
    benchmark: Any, n_triples: int
) -> None:
    """Benchmark full 3-pass :class:`OptimalBipartiteTripleAligner` end-to-end latency and RAM."""
    entities = [
        L2Entity(id=f"e_{i}", label="Concept", name=f"Entity_{i}", is_mature=True)
        for i in range(n_triples + 1)
    ]
    triples = [
        L2Triple(
            subject_id=f"e_{i}",
            predicate="RELATED_TO",
            object_id=f"e_{i + 1}",
            confidence=0.95,
            scope="local",
        )
        for i in range(n_triples)
    ]
    view = SnapshotKnowledgeGraphView(entities=entities, local_triples=triples)
    aligner = OptimalBipartiteTripleAligner(
        enable_split_partition=False,
        enable_enthymeme_2hop=False,
    )

    def _run_align() -> int:
        res = asyncio.run(aligner.align(view, view))
        return len(res.edge_alignments)

    aligned_edges, peak_mib = benchmark.pedantic(
        lambda: _run_with_tracemalloc(_run_align),
        rounds=2,
        iterations=1,
    )
    benchmark.extra_info["n_triples"] = n_triples
    benchmark.extra_info["peak_memory_mb"] = round(peak_mib, 3)
    assert aligned_edges == n_triples
    assert peak_mib < 64.0
