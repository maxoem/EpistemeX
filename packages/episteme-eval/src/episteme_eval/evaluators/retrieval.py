"""Alignment-backed extrinsic subgraph retrieval evaluator with span containment parity."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from episteme_contracts.domain import L1Chunk, SearchResult, TextAnchor
from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
)
from episteme_contracts.protocols.evaluation import RetrievalView
from episteme_contracts.protocols.models import EmbeddingModel
from epistemetrics.retrieval import hit_rate_at
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.evaluators._metrics import (
    character_span_containment,
    evaluator_fp,
    make_metric,
)


class RetrievalQuerySpec(BaseModel):
    """Typed extrinsic retrieval benchmark query with gold targets and source spans.

    Attributes
    ----------
    query_id : str
        Unique query identifier.
    query_text : str
        Natural-language query embedded via ``EmbeddingModel``.
    gold_target_ids : tuple of str, optional
        Gold entity, atom, or chunk identifiers relevant to ``query_text``.
    gold_spans : tuple of TextAnchor, optional
        Gold evidence spans enabling span-containment parity scoring for
        passage/chunk-level baselines.
    node_label : str or None, optional
        Optional target node label filter passed to ``GraphReader.vector_search``.
    relevant_weights : dict of str to float, optional
        Optional graded relevance gains keyed by gold target ID (defaults to ``1.0``).
    """

    model_config = ConfigDict(frozen=True)

    query_id: str
    query_text: str
    gold_target_ids: tuple[str, ...] = ()
    gold_spans: tuple[TextAnchor, ...] = ()
    node_label: str | None = None
    relevant_weights: dict[str, float] = Field(default_factory=dict)


def _dcg(relevances: Sequence[float]) -> float:
    """Compute Discounted Cumulative Gain at log base 2."""
    total = 0.0
    for idx, rel in enumerate(relevances):
        if rel > 0.0:
            total += float(rel) / math.log2(float(idx + 2))
    return total


class SubgraphRetrievalEvaluator:
    """Evaluates extrinsic graph/chunk retrieval using ``GraphAlignment`` and span containment.

    Requires an explicit :class:`EmbeddingModel` in ``__init__`` (eliminating
    silent MD5 word-hash fallbacks), resolves runtime predicted IDs via
    :class:`GraphAlignment`, and evaluates passage/chunk-level baselines using
    character-span containment recall (``>= 0.8`` by default) rather than raw
    character-span IoU.

    Parameters
    ----------
    embedding_model : EmbeddingModel
        Explicit embedding model encoding evaluation queries.
    top_k : int, default 10
        Maximum retrieved items inspected per query.
    span_containment_threshold : float, default 0.8
        Minimum fraction ``|chunk & gold_span| / |gold_span|`` required for
        chunk-level span containment parity.
    name : str, default "subgraph_retrieval"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    domain: EvaluationDomain = EvaluationDomain.EXTRINSIC_RETRIEVAL

    def __init__(
        self,
        *,
        embedding_model: EmbeddingModel | None,
        top_k: int = 10,
        span_containment_threshold: float = 0.8,
        name: str = "subgraph_retrieval",
    ) -> None:
        """Initialize the extrinsic subgraph retrieval evaluator."""
        if embedding_model is None or not isinstance(embedding_model, EmbeddingModel):
            raise ValueError(
                "SubgraphRetrievalEvaluator requires an explicit EmbeddingModel "
                "in __init__; deterministic hash embedders are restricted to tests."
            )
        self.embedding_model = embedding_model
        self.top_k = max(1, int(top_k))
        self.hit_rate_cutoffs = tuple(
            sorted(k for k in {1, 3, 10, self.top_k} if k <= self.top_k)
        )
        self.span_containment_threshold = float(span_containment_threshold)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "embedding_model": self.embedding_model.fingerprint(),
            "top_k": self.top_k,
            "hit_rate_cutoffs": self.hit_rate_cutoffs,
            "span_containment_threshold": self.span_containment_threshold,
        }

    def _resolve_hit_targets(
        self,
        result: SearchResult,
        query: RetrievalQuerySpec,
        *,
        alignment: GraphAlignment | None,
        chunk_by_id: dict[str, L1Chunk],
    ) -> tuple[list[str], float]:
        """Resolve retrieved node/chunk to matched gold target keys and relevance gain."""
        gold_ids = set(query.gold_target_ids)
        matched_keys: list[str] = []

        if result.node_id in gold_ids:
            matched_keys.append(result.node_id)

        if alignment is not None:
            mapped_ref = alignment.ref_id_for_pred(result.node_id)
            if (
                mapped_ref is not None
                and mapped_ref in gold_ids
                and mapped_ref not in matched_keys
            ):
                matched_keys.append(mapped_ref)

        chunk = chunk_by_id.get(result.node_id)
        if chunk is not None and query.gold_spans:
            for idx, gold_span in enumerate(query.gold_spans):
                span_key = f"__span_{idx}"
                if (
                    character_span_containment(gold_span, chunk.text_anchor)
                    >= self.span_containment_threshold
                ) or (
                    gold_span.verbatim_quote
                    and gold_span.verbatim_quote.strip()
                    and gold_span.verbatim_quote.strip() in chunk.text
                    and (
                        not gold_span.source_doc_id
                        or gold_span.source_doc_id == chunk.source_doc_id
                    )
                ):
                    matched_keys.append(span_key)

        if not matched_keys:
            return [], 0.0

        gain = max(query.relevant_weights.get(k, 1.0) for k in matched_keys)
        return matched_keys, float(gain)

    async def evaluate(
        self,
        predicted: RetrievalView,
        reference: Sequence[RetrievalQuerySpec],
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Compute MRR, nDCG@k, Recall@k, and Hit-Rate@k over ``RetrievalView``."""
        queries = list(reference)
        if not queries:
            metrics_empty: tuple[MetricValue, ...] = (
                make_metric("mrr", self.domain, 1.0, sample_size=0),
                make_metric(f"ndcg_at_{self.top_k}", self.domain, 1.0, sample_size=0),
                make_metric(f"recall_at_{self.top_k}", self.domain, 1.0, sample_size=0),
                *(
                    make_metric(
                        f"hit_rate_at_{cutoff}", self.domain, 1.0, sample_size=0
                    )
                    for cutoff in self.hit_rate_cutoffs
                ),
                make_metric(
                    "mean_retrieved_count",
                    self.domain,
                    0.0,
                    unit="count",
                    sample_size=0,
                ),
            )
            return EvaluationSliceResult(
                evaluator_name=self.name,
                evaluator_fingerprint=evaluator_fp(self),
                domain=self.domain,
                slice_name="retrieval",
                metrics=metrics_empty,
                alignment_id=alignment.alignment_id if alignment is not None else None,
            )

        reader = predicted.graph_reader()
        needs_chunks = any(bool(q.gold_spans) for q in queries)
        chunk_by_id: dict[str, L1Chunk] = {}
        if needs_chunks:
            chunks = await reader.get_chunks()
            chunk_by_id = {c.id: c for c in chunks}

        q_embeddings = await self.embedding_model.aget_text_embedding_batch(
            [q.query_text for q in queries]
        )

        rr_scores: list[float] = []
        ndcg_scores: list[float] = []
        ndcg_10_scores: list[float] = []
        recall_scores: list[float] = []
        first_hit_ranks: list[int | None] = []
        retrieved_counts: list[int] = []
        per_query_details: list[dict[str, Any]] = []

        for query, q_vec in zip(queries, q_embeddings, strict=True):
            results = await reader.vector_search(
                list(q_vec), top_k=self.top_k, node_label=query.node_label
            )
            retrieved_counts.append(len(results))

            covered_targets: set[str] = set()
            relevances: list[float] = []
            candidates: list[dict[str, Any]] = []
            first_hit_rank: int | None = None

            for rank_idx, res in enumerate(results):
                hit_keys, gain = self._resolve_hit_targets(
                    res,
                    query,
                    alignment=alignment,
                    chunk_by_id=chunk_by_id,
                )
                candidates.append(
                    {
                        **res.model_dump(),
                        "is_relevant": bool(hit_keys and gain > 0.0),
                    }
                )
                novel_keys = [k for k in hit_keys if k not in covered_targets]
                if novel_keys and gain > 0.0:
                    covered_targets.update(novel_keys)
                    relevances.append(gain)
                    if first_hit_rank is None:
                        first_hit_rank = rank_idx + 1
                else:
                    relevances.append(0.0)

            used_span_matching = any(k.startswith("__span_") for k in covered_targets)
            used_id_matching = any(not k.startswith("__span_") for k in covered_targets)
            id_gains = [
                query.relevant_weights.get(gid, 1.0) for gid in query.gold_target_ids
            ]
            span_gains = [1.0 for _ in query.gold_spans]
            if used_span_matching and used_id_matching:
                expected_total = len(query.gold_target_ids) + len(query.gold_spans)
                raw_ideal_gains = [*id_gains, *span_gains]
            elif used_span_matching:
                expected_total = len(query.gold_spans)
                raw_ideal_gains = span_gains
            elif query.gold_target_ids:
                expected_total = len(query.gold_target_ids)
                raw_ideal_gains = id_gains
            else:
                expected_total = len(query.gold_spans)
                raw_ideal_gains = span_gains

            rr = 1.0 / float(first_hit_rank) if first_hit_rank is not None else 0.0
            rec = (
                min(1.0, float(len(covered_targets)) / float(expected_total))
                if expected_total > 0
                else 1.0
            )

            ideal_gains = sorted(raw_ideal_gains, reverse=True)
            idcg_k = _dcg(ideal_gains[: self.top_k])
            ndcg_k = (
                min(1.0, _dcg(relevances[: self.top_k]) / idcg_k)
                if idcg_k > 0.0
                else 0.0
            )

            rr_scores.append(rr)
            ndcg_scores.append(ndcg_k)
            recall_scores.append(rec)
            first_hit_ranks.append(first_hit_rank)
            if self.top_k >= 10:
                idcg_10 = _dcg(ideal_gains[:10])
                ndcg_10 = (
                    min(1.0, _dcg(relevances[:10]) / idcg_10) if idcg_10 > 0.0 else 0.0
                )
                ndcg_10_scores.append(ndcg_10)

            per_query_details.append(
                {
                    "query_id": query.query_id,
                    "query_text": query.query_text,
                    "gold_target_ids": list(query.gold_target_ids),
                    "first_hit_rank": first_hit_rank,
                    "candidates": candidates,
                    "rr": round(rr, 6),
                    "ndcg": round(ndcg_k, 6),
                    "recall": round(rec, 6),
                    "covered_targets": sorted(covered_targets),
                }
            )

        n_q = len(queries)
        mean_mrr = sum(rr_scores) / float(n_q)
        mean_ndcg = sum(ndcg_scores) / float(n_q)
        mean_recall = sum(recall_scores) / float(n_q)
        mean_ret = sum(retrieved_counts) / float(n_q)

        metrics: list[MetricValue] = [
            make_metric("mrr", self.domain, mean_mrr, sample_size=n_q),
            make_metric(
                f"ndcg_at_{self.top_k}", self.domain, mean_ndcg, sample_size=n_q
            ),
            make_metric(
                f"recall_at_{self.top_k}", self.domain, mean_recall, sample_size=n_q
            ),
            *(
                make_metric(
                    f"hit_rate_at_{cutoff}",
                    self.domain,
                    hit_rate_at(first_hit_ranks, cutoff),
                    sample_size=n_q,
                )
                for cutoff in self.hit_rate_cutoffs
            ),
            make_metric(
                "mean_retrieved_count",
                self.domain,
                mean_ret,
                unit="count",
                sample_size=n_q,
            ),
        ]
        if self.top_k >= 10:
            mean_ndcg_10 = sum(ndcg_10_scores) / float(n_q)
            if f"ndcg_at_{self.top_k}" != "ndcg_at_10":
                metrics.append(
                    make_metric(
                        "ndcg_at_10", self.domain, mean_ndcg_10, sample_size=n_q
                    )
                )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="retrieval",
            metrics=tuple(metrics),
            alignment_id=alignment.alignment_id if alignment is not None else None,
            metadata={"top_k": self.top_k, "per_query": per_query_details},
        )


__all__ = ["RetrievalQuerySpec", "SubgraphRetrievalEvaluator"]
