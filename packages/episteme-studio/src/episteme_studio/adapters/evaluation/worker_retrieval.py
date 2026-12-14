"""Score competency queries and offline baselines."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import networkx as nx
import yaml
from episteme_contracts.domain import (
    TheoryNet,
)
from episteme_contracts.evaluation import (
    CostLatencyProfile,
    EvaluationDomain,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
)

from episteme_studio.adapters.evaluation.worker_comparison import (
    _format_comparison_markdown,
)
from episteme_studio.adapters.evaluation.worker_targets import (
    _extract_kg_from_target,
)
from episteme_studio.domain.evaluation import (
    ComparativeMetricDelta,
    RetrievalEvaluationDetail,
)

if TYPE_CHECKING:
    from episteme_eval.benchmarks import BenchmarkBundle


logger = logging.getLogger(__name__)


class _DeterministicStudioEmbedder:
    """Offline SHA-256 token-hash embedder satisfying :class:`EmbeddingModel`."""

    def __init__(self, dims: int = 64) -> None:
        """Initialize deterministic token-hash embedder."""
        self._dims = dims

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint for alignment/retrieval cache keys."""
        return {"class": "_DeterministicStudioEmbedder", "dims": self._dims}

    def _embed_sync(self, text: str) -> list[float]:
        """Embed text deterministically via signed token hashing."""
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
        """Return deterministic normalized embedding vector for ``text``."""
        return self._embed_sync(text)

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        """Return deterministic normalized embedding vectors for ``texts``."""
        return [self._embed_sync(t) for t in texts]


async def evaluate_retrieval(
    target_queries: str | Path | None,
    pred_net_for_retrieval: TheoryNet | None,
    alignment: GraphAlignment | None,
) -> tuple[RetrievalEvaluationDetail | None, EvaluationSliceResult | None]:
    """Score optional competency queries against the run graph."""
    from episteme_eval.evaluators.retrieval import (
        RetrievalQuerySpec,
        SubgraphRetrievalEvaluator,
    )
    from episteme_eval.hydration.graph_reader import InMemoryEmbeddingGraphReader
    from episteme_eval.hydration.views import (
        SnapshotRetrievalView,
    )

    # 4. Optional Extrinsic Retrieval Scoring
    retrieval_detail: RetrievalEvaluationDetail | None = None
    ret_slice: EvaluationSliceResult | None = None
    if target_queries and Path(target_queries).is_file():
        try:
            with open(target_queries, "r", encoding="utf-8") as qf:  # noqa: ASYNC230 baseline
                q_data = yaml.safe_load(qf) or {}
            raw_queries = q_data.get("queries", [])
            if raw_queries:
                embedder = _DeterministicStudioEmbedder()
                atoms_for_ret = (
                    pred_net_for_retrieval.atoms
                    if pred_net_for_retrieval is not None
                    else []
                )
                rels_for_ret = (
                    pred_net_for_retrieval.relations
                    if pred_net_for_retrieval is not None
                    else []
                )
                graph_reader = InMemoryEmbeddingGraphReader(
                    theory_atoms=atoms_for_ret,
                    theory_relations=rels_for_ret,
                    embedding_model=embedder,
                )
                ret_view = SnapshotRetrievalView(
                    graph_reader=graph_reader,
                    cost_profile=CostLatencyProfile(),
                )
                query_specs = [
                    RetrievalQuerySpec(
                        query_id=str(q.get("id", f"q_{idx}")),
                        query_text=str(q.get("query", "")),
                        gold_target_ids=tuple(
                            str(t) for t in q.get("gold_target_ids", ())
                        ),
                    )
                    for idx, q in enumerate(raw_queries)
                    if isinstance(q, dict)
                ]
                ret_eval = SubgraphRetrievalEvaluator(
                    embedding_model=embedder,
                    top_k=10,
                )
                ret_slice = await ret_eval.evaluate(
                    ret_view, query_specs, alignment=alignment
                )
                ret_map = {m.name: float(m.value) for m in ret_slice.metrics}
                retrieval_detail = RetrievalEvaluationDetail(
                    mrr=ret_map.get("mrr", 0.0),
                    hits_at_1=ret_map.get("hit_rate_at_1", 0.0),
                    hits_at_3=ret_map.get("hit_rate_at_3", 0.0),
                    hits_at_10=ret_map.get("hit_rate_at_10", 0.0),
                    ndcg=ret_map.get("ndcg_at_10", 0.0),
                    num_queries=len(query_specs),
                )
        except Exception as e:  # noqa: BLE001 baseline
            logger.warning("Downstream retrieval evaluation skipped: %s", e)

    return retrieval_detail, ret_slice


async def evaluate_baseline(
    baseline: str | None,
    run_id: str,
    slices: Sequence[EvaluationSliceResult],
    ret_slice: EvaluationSliceResult | None,
    gold_bundle: BenchmarkBundle,
    predicted_target: TheoryNet | nx.DiGraph,
    target_queries: str | Path | None,
) -> tuple[list[ComparativeMetricDelta], str]:
    """Score an offline baseline and compare metrics in the same domain."""
    from episteme_eval.baselines.tier0_floors import (
        HeuristicClauseTripleFloor,
        LexicalBM25RetrievalFloor,
    )
    from episteme_eval.evaluators.knowledge_graph import (
        TokenOverlapTripleScorer,
    )
    from episteme_eval.evaluators.retrieval import (
        RetrievalQuerySpec,
        SubgraphRetrievalEvaluator,
    )
    from episteme_eval.hydration.views import (
        SnapshotKnowledgeGraphView,
        SnapshotRetrievalView,
    )
    from episteme_eval.orchestration.comparison import EvaluationComparator

    # 5. Optional Comparative Baseline Evaluation
    comparative_deltas: list[ComparativeMetricDelta] = []
    baseline_summary_md = ""
    baseline_run_id = f"baseline_{baseline}_{run_id}" if baseline else ""

    if baseline and baseline.strip():
        b_name = baseline.strip().lower()
        if b_name == "zero_shot":
            raise ValueError(
                "Baseline 'zero_shot' requires a configured StructuredLLM ModelPorts "
                "worker; use 'naive_kg' or 'text_rag' for offline Studio comparisons."
            )
        if b_name not in ("naive_kg", "text_rag"):
            raise ValueError(
                f"Unsupported baseline '{baseline}'. Supported offline baselines: "
                "'naive_kg', 'text_rag'."
            )
        try:
            pipeline_metrics: dict[str, MetricValue] = {}
            for sl in slices:
                for mv in sl.metrics:
                    pipeline_metrics[mv.name] = mv
            if ret_slice is not None:
                for mv in ret_slice.metrics:
                    pipeline_metrics[mv.name] = mv

            baseline_metrics: dict[str, MetricValue] = {}
            if b_name == "naive_kg" and gold_bundle is not None:
                floor = HeuristicClauseTripleFloor(schema=gold_bundle.schema_config)
                floor_res = floor.extract_chunks(
                    gold_bundle.chunks,
                    documents=gold_bundle.documents,
                    run_id=baseline_run_id,
                )
                floor_kg = floor_res.snapshot.knowledge_graph
                gold_kg = gold_bundle.to_knowledge_graph_view()
                tok_scorer = TokenOverlapTripleScorer(schema=gold_bundle.schema_config)
                # Compute commensurable KNOWLEDGE_GRAPH metrics for both baseline and pipeline
                tok_slice_base = await tok_scorer.evaluate(floor_kg, gold_kg)
                for mv in tok_slice_base.metrics:
                    baseline_metrics[mv.name] = mv
                if not any(
                    m.domain == EvaluationDomain.KNOWLEDGE_GRAPH
                    for m in pipeline_metrics.values()
                ):
                    pred_entities, pred_triples = _extract_kg_from_target(
                        predicted_target
                    )
                    pred_kg_cmp = SnapshotKnowledgeGraphView(
                        entities=pred_entities,
                        local_triples=[t for t in pred_triples if t.scope != "global"],
                        global_triples=[t for t in pred_triples if t.scope == "global"],
                    )
                    tok_slice_pipe = await tok_scorer.evaluate(pred_kg_cmp, gold_kg)
                    for mv in tok_slice_pipe.metrics:
                        pipeline_metrics[mv.name] = mv
            elif b_name == "text_rag" and gold_bundle is not None and target_queries:
                with open(target_queries, "r", encoding="utf-8") as qf:  # noqa: ASYNC230 baseline
                    q_data = yaml.safe_load(qf) or {}
                raw_queries = q_data.get("queries", [])
                floor_bm25 = LexicalBM25RetrievalFloor(chunks=gold_bundle.chunks)
                embedder = _DeterministicStudioEmbedder()
                ret_view_b = SnapshotRetrievalView(
                    graph_reader=floor_bm25.to_graph_reader(
                        documents=gold_bundle.documents
                    ),
                    cost_profile=CostLatencyProfile(),
                )
                query_specs_b = [
                    RetrievalQuerySpec(
                        query_id=str(q.get("id", f"q_{idx}")),
                        query_text=str(q.get("query", "")),
                        gold_target_ids=tuple(
                            str(t) for t in q.get("gold_target_ids", ())
                        ),
                    )
                    for idx, q in enumerate(raw_queries)
                    if isinstance(q, dict)
                ]
                ret_slice_b = await SubgraphRetrievalEvaluator(
                    embedding_model=embedder, top_k=10
                ).evaluate(ret_view_b, query_specs_b)
                for mv in ret_slice_b.metrics:
                    baseline_metrics[mv.name] = mv

            comparator = EvaluationComparator()
            for m_name in sorted(pipeline_metrics.keys() & baseline_metrics.keys()):
                pm = pipeline_metrics[m_name]
                bm = baseline_metrics[m_name]
                if pm.domain != bm.domain:
                    continue
                cmp_res = comparator.compare_metrics(bm, pm)
                winner_label = (
                    "Pipeline"
                    if cmp_res.winner == "candidate"
                    else ("Baseline" if cmp_res.winner == "baseline" else "Tie")
                )
                comparative_deltas.append(
                    ComparativeMetricDelta(
                        metric_name=m_name,
                        value_baseline=cmp_res.baseline_value,
                        value_pipeline=cmp_res.candidate_value,
                        delta=round(cmp_res.delta, 6),
                        favorable=(cmp_res.winner == "candidate")
                        if cmp_res.winner != "tie"
                        else None,
                        winner=winner_label,
                    )
                )
            if comparative_deltas:
                baseline_summary_md = "\n\n" + _format_comparison_markdown(
                    comparative_deltas,
                    title=f"Comparative Benchmark ({b_name.upper()})",
                    name_a="Baseline",
                    name_b="Pipeline",
                )
        except Exception as e:  # noqa: BLE001 baseline
            logger.warning("Baseline evaluation %s failed: %s", b_name, e)

    return comparative_deltas, baseline_summary_md
