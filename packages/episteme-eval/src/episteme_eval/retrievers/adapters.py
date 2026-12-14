"""Five controlled ``ContextRetriever`` adapters and ``GraphQARetrieverSet`` bundle.

Implements ``WP-4B`` (``ISSUE-134`` §2.2) over pure contracts and SRP role views
with strict shared token-budget parity via :class:`TokenBudgeter` and zero
imports from ``episteme_pipeline``.

Conditions
----------
0. :class:`ClosedBookZeroContextRetriever` (zero-context memorization baseline)
1. :class:`DenseChunkContextRetriever` (flat dense chunk RAG)
2. :class:`KnowledgeGraphSubgraphRetriever` (L2 entity/triple subgraph RAG)
3. :class:`TheoryGraphSubgraphRetriever` (Phase A L3/L4 ``TheorySubgraphQuery`` + D-QBAF :math:`\\tau^*`)
5. :class:`GoldGraphOrOracleRetriever` (upper-bound clean :math:`G_{\\text{ref}}` or gold passages)
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from episteme_contracts.domain import (
    L1Chunk,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    GraphQABenchmarkReference,
    GraphQAItem,
    RetrievedContext,
    l2_triple_edge_key,
)
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.evaluation import (
    ArgumentGraphView,
    ContextRetriever,
    GroundingView,
    KnowledgeGraphView,
    RetrievalView,
    TheoryNetView,
)
from episteme_contracts.protocols.models import EmbeddingModel
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from epistemetrics.adapters.contracts import theory_graph_from_theory_net
from epistemetrics.core.similarity import cosine_similarity_matrix
from epistemetrics.epistemic.qbaf import solve_continuous_qbaf

from episteme_eval.alignment.scoring import normalize_text, token_jaccard
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.observability.decorators import PerspectiveAwareRetriever
from episteme_eval.retrievers.budget import TokenBudgeter
from episteme_eval.retrievers.perturbation import (
    corrupt_knowledge_graph_view,
    corrupt_theory_net_view,
)

_STRUCTURAL_LINK_TYPES = frozenset(
    {
        "SPECIALIZES",
        "SPECIALIZES_TO",
        "SPECIALIZED_BY",
        "REDUCES_TO",
        "HAS_EMPIRICAL_APP",
        "CONSTRAINS",
    }
)


def _embedding_model_fp(model: EmbeddingModel) -> Any:
    """Return deterministic fingerprint for an :class:`EmbeddingModel` without reflection."""
    if isinstance(model, Fingerprintable):
        return model.fingerprint()
    return {"class": type(model).__name__}


def _cosine_scores(
    query_vec: Sequence[float], item_vecs: Sequence[Sequence[float]]
) -> list[float]:
    """Compute cosine similarities guarding empty inputs, zero norms, and dim mismatches."""
    if not item_vecs:
        return []
    q_arr = np.asarray(query_vec, dtype=np.float32)
    if q_arr.ndim != 1 or q_arr.size == 0 or float(np.linalg.norm(q_arr)) <= 1e-12:
        return [0.0 for _ in item_vecs]
    q_dim = int(q_arr.shape[0])
    if all(len(vec) == q_dim for vec in item_vecs):
        mat = np.asarray(item_vecs, dtype=np.float32)
        norms = np.linalg.norm(mat, axis=1)
        sims = np.asarray(cosine_similarity_matrix(q_arr, mat), dtype=np.float64)
        return [
            float(sims[idx]) if norms[idx] > 1e-12 else 0.0
            for idx in range(len(item_vecs))
        ]
    q_norm = float(np.linalg.norm(q_arr))
    out: list[float] = []
    for vec in item_vecs:
        if len(vec) != q_dim:
            out.append(0.0)
            continue
        v_arr = np.asarray(vec, dtype=np.float32)
        v_norm = float(np.linalg.norm(v_arr))
        if v_norm <= 1e-12:
            out.append(0.0)
        else:
            out.append(float(np.dot(q_arr, v_arr)) / (q_norm * v_norm))
    return out


class ClosedBookZeroContextRetriever:
    """Condition 0: Zero-context memorization baseline implementing :class:`ContextRetriever`.

    Always returns an empty serialized context with ``token_count = 0`` to
    quantify how much of a benchmark the frozen Reader LLM answers from
    parametric pretraining weights alone.

    Parameters
    ----------
    budgeter : TokenBudgeter or None, optional
        Optional token budgeter tracked in fingerprint metadata.
    """

    retriever_kind: str = "closed_book"

    def __init__(self, *, budgeter: TokenBudgeter | None = None) -> None:
        """Initialize the zero-context memorization baseline retriever."""
        self.budgeter = budgeter or TokenBudgeter()

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable retriever fingerprint."""
        return {
            "class": type(self).__name__,
            "retriever_kind": self.retriever_kind,
            "budgeter": self.budgeter.fingerprint(),
        }

    async def retrieve_context(
        self, query: str, *, max_tokens: int
    ) -> RetrievedContext:
        """Return empty context with ``token_count = 0`` after validating ``max_tokens``."""
        if max_tokens < 0:
            raise ValueError(f"max_tokens must be >= 0, got {max_tokens}")
        return RetrievedContext(
            query=query,
            serialized_context="",
            token_count=0,
            retrieved_item_ids=(),
            retrieved_text_spans=(),
            retriever_kind=self.retriever_kind,
            metadata={"tokenizer_mode": self.budgeter.tokenizer_mode},
        )


class DenseChunkContextRetriever:
    """Condition 1: Flat dense chunk RAG baseline over :class:`GroundingView`.

    Ranks ``L1Chunk`` passages using the exact same :class:`EmbeddingModel`
    (or ``RetrievalView.graph_reader().vector_search`` when provided) and packs
    top-ranked chunks up to ``max_tokens``.

    Parameters
    ----------
    grounding_view : GroundingView
        Read-only Layer-1 grounding view providing chunks.
    embedding_model : EmbeddingModel
        Shared embedding model used to embed queries and unembedded chunks.
    retrieval_view : RetrievalView or None, optional
        Optional retrieval view whose ``GraphReader.vector_search`` is queried first.
    candidate_top_k : int, default 20
        Maximum chunk candidates requested before token-budget packing.
    budgeter : TokenBudgeter or None, optional
        Shared token counter and context packer.
    """

    retriever_kind: str = "dense_chunk"

    def __init__(
        self,
        *,
        grounding_view: GroundingView,
        embedding_model: EmbeddingModel,
        retrieval_view: RetrievalView | None = None,
        candidate_top_k: int = 20,
        budgeter: TokenBudgeter | None = None,
    ) -> None:
        """Initialize the dense chunk RAG context retriever."""
        if not isinstance(embedding_model, EmbeddingModel):
            raise TypeError(
                "DenseChunkContextRetriever requires an explicit EmbeddingModel."
            )
        self.grounding_view = grounding_view
        self.embedding_model = embedding_model
        self.retrieval_view = retrieval_view
        self.candidate_top_k = max(1, int(candidate_top_k))
        self.budgeter = budgeter or TokenBudgeter()
        self._chunk_embedding_cache: dict[str, list[float]] = {
            chunk.id: list(chunk.embedding)
            for chunk in grounding_view.chunks()
            if chunk.embedding
        }

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable retriever fingerprint."""
        return {
            "class": type(self).__name__,
            "retriever_kind": self.retriever_kind,
            "embedding_model": _embedding_model_fp(self.embedding_model),
            "candidate_top_k": self.candidate_top_k,
            "budgeter": self.budgeter.fingerprint(),
        }

    async def _rank_chunks(self, query: str) -> list[L1Chunk]:
        """Rank available chunks by dense cosine similarity to ``query``."""
        chunks = list(self.grounding_view.chunks())
        if not chunks:
            return []
        chunk_by_id = {c.id: c for c in chunks}
        q_vec = await self.embedding_model.aget_text_embedding(query)

        if self.retrieval_view is not None:
            reader = self.retrieval_view.graph_reader()
            hits = await reader.vector_search(
                list(q_vec), top_k=self.candidate_top_k, node_label="Chunk"
            )
            ranked_from_reader = [
                chunk_by_id[h.node_id] for h in hits if h.node_id in chunk_by_id
            ]
            if ranked_from_reader:
                return ranked_from_reader

        missing = [
            c
            for c in chunks
            if c.id not in self._chunk_embedding_cache and c.text.strip()
        ]
        if missing:
            vecs = await self.embedding_model.aget_text_embedding_batch(
                [c.text for c in missing]
            )
            for chunk, vec in zip(missing, vecs, strict=True):
                self._chunk_embedding_cache[chunk.id] = list(vec)

        ordered_chunks = [c for c in chunks if c.id in self._chunk_embedding_cache]
        if not ordered_chunks:
            return chunks[: self.candidate_top_k]

        sims = _cosine_scores(
            q_vec, [self._chunk_embedding_cache[c.id] for c in ordered_chunks]
        )
        scored = sorted(
            zip(ordered_chunks, sims, strict=True),
            key=lambda item: (
                -(item[1] + 0.10 * token_jaccard(query, item[0].text)),
                item[0].sequence_index,
                item[0].id,
            ),
        )
        return [chunk for chunk, _ in scored[: self.candidate_top_k]]

    async def retrieve_context(
        self, query: str, *, max_tokens: int
    ) -> RetrievedContext:
        """Retrieve top-ranked ``L1Chunk`` passages strictly within ``max_tokens``."""
        if max_tokens < 0:
            raise ValueError(f"max_tokens must be >= 0, got {max_tokens}")
        ranked = await self._rank_chunks(query)
        segments = [
            f"[Chunk {chunk.id} | doc={chunk.source_doc_id}] {chunk.text}"
            for chunk in ranked
            if chunk.text.strip()
        ]
        active_chunks = [chunk for chunk in ranked if chunk.text.strip()]
        serialized, tok_count, packed = self.budgeter.pack_segments(
            segments, max_tokens=max_tokens
        )
        item_ids = tuple(active_chunks[idx].id for idx, _ in packed)
        spans: list[str] = []
        for idx, packed_seg in packed:
            header = f"[Chunk {active_chunks[idx].id} | doc={active_chunks[idx].source_doc_id}] "
            span_text = packed_seg.removeprefix(header)
            if span_text:
                spans.append(span_text)
        return RetrievedContext(
            query=query,
            serialized_context=serialized,
            token_count=tok_count,
            retrieved_item_ids=item_ids,
            retrieved_text_spans=tuple(spans),
            retriever_kind=self.retriever_kind,
            metadata={"tokenizer_mode": self.budgeter.tokenizer_mode},
        )


class KnowledgeGraphSubgraphRetriever:
    """Condition 2: Layer-2 entity/triple subgraph retriever over :class:`KnowledgeGraphView`.

    Selects seed canonical ``L2Entity`` nodes via dense cosine similarity,
    expands a 1–2 hop canonical ``L2Triple`` neighborhood, and linearizes
    triples strictly within ``max_tokens``.

    Parameters
    ----------
    kg_view : KnowledgeGraphView
        Canonicalized Stage-4 Layer-2 knowledge graph view.
    embedding_model : EmbeddingModel
        Shared embedding model used to score candidate seed entities.
    grounding_view : GroundingView or None, optional
        Optional Layer-1 view used to attach backing chunk evidence snippets.
    seed_top_k : int, default 5
        Number of seed entities selected per query.
    max_hops : int, default 2
        Maximum hop radius around seed entities.
    triple_scope : {"local", "global", "all"}, default "all"
        Triple scope filter passed to ``kg_view.triples(...)``.
    include_confidence : bool, default False
        Whether to serialize triple confidence scores (kept ``False`` by default
        to match unweighted L2 triple RAG baselines in ``ISSUE-134`` §2.4).
    budgeter : TokenBudgeter or None, optional
        Shared token counter and context packer.
    """

    retriever_kind: str = "knowledge_graph"

    def __init__(
        self,
        *,
        kg_view: KnowledgeGraphView,
        embedding_model: EmbeddingModel,
        grounding_view: GroundingView | None = None,
        seed_top_k: int = 5,
        max_hops: int = 2,
        triple_scope: Literal["local", "global", "all"] = "all",
        include_confidence: bool = False,
        budgeter: TokenBudgeter | None = None,
    ) -> None:
        """Initialize the Layer-2 knowledge graph subgraph retriever."""
        if not isinstance(embedding_model, EmbeddingModel):
            raise TypeError(
                "KnowledgeGraphSubgraphRetriever requires an explicit EmbeddingModel."
            )
        self.kg_view = kg_view
        self.embedding_model = embedding_model
        self.grounding_view = grounding_view
        self.seed_top_k = max(1, int(seed_top_k))
        self.max_hops = max(1, int(max_hops))
        self.triple_scope: Literal["local", "global", "all"] = triple_scope
        self.include_confidence = bool(include_confidence)
        self.budgeter = budgeter or TokenBudgeter()
        self._entity_embedding_cache: dict[str, list[float]] = {}

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable retriever fingerprint."""
        return {
            "class": type(self).__name__,
            "retriever_kind": self.retriever_kind,
            "embedding_model": _embedding_model_fp(self.embedding_model),
            "seed_top_k": self.seed_top_k,
            "max_hops": self.max_hops,
            "triple_scope": self.triple_scope,
            "include_confidence": self.include_confidence,
            "budgeter": self.budgeter.fingerprint(),
        }

    @staticmethod
    def _entity_text(entity: L2Entity) -> str:
        """Format entity surface name and description for dense embedding."""
        desc = entity.description or entity.textual_envelope or ""
        return f"{entity.name}: {desc}" if desc else entity.name

    async def _score_entities(
        self, query: str, entities: Sequence[L2Entity]
    ) -> dict[str, float]:
        """Return query-to-entity relevance scores combining cosine + lexical overlap."""
        if not entities:
            return {}
        missing = [
            ent for ent in entities if ent.id not in self._entity_embedding_cache
        ]
        if missing:
            vecs = await self.embedding_model.aget_text_embedding_batch(
                [self._entity_text(ent) for ent in missing]
            )
            for ent, vec in zip(missing, vecs, strict=True):
                self._entity_embedding_cache[ent.id] = list(vec)

        q_vec = await self.embedding_model.aget_text_embedding(query)
        sims = _cosine_scores(
            q_vec, [self._entity_embedding_cache[ent.id] for ent in entities]
        )
        q_norm = normalize_text(query)
        scores: dict[str, float] = {}
        for ent, sim in zip(entities, sims, strict=True):
            name_norm = normalize_text(ent.name)
            mention_bonus = 0.20 if (name_norm and name_norm in q_norm) else 0.0
            lex_bonus = 0.10 * token_jaccard(query, self._entity_text(ent))
            scores[ent.id] = float(sim) + mention_bonus + lex_bonus
        return scores

    async def retrieve_context(
        self, query: str, *, max_tokens: int
    ) -> RetrievedContext:
        """Expand a 1–2 hop canonical L2 subgraph and linearize within ``max_tokens``."""
        if max_tokens < 0:
            raise ValueError(f"max_tokens must be >= 0, got {max_tokens}")

        entities = list(self.kg_view.entities())
        triples = list(self.kg_view.triples(self.triple_scope))
        if not entities and not triples:
            return RetrievedContext(
                query=query,
                serialized_context="",
                token_count=0,
                retrieved_item_ids=(),
                retrieved_text_spans=(),
                retriever_kind=self.retriever_kind,
                metadata={"tokenizer_mode": self.budgeter.tokenizer_mode},
            )

        ent_by_id = {ent.id: ent for ent in entities}
        ent_scores = await self._score_entities(query, entities)
        ranked_seeds = sorted(
            entities,
            key=lambda ent: (-ent_scores.get(ent.id, 0.0), ent.id),
        )[: self.seed_top_k]
        seed_ids = [ent.id for ent in ranked_seeds]

        hop_dist: dict[str, int] = {eid: 0 for eid in seed_ids}
        frontier: deque[str] = deque(seed_ids)
        adj: dict[str, list[str]] = {}
        for triple in triples:
            adj.setdefault(triple.subject_id, []).append(triple.object_id)
            adj.setdefault(triple.object_id, []).append(triple.subject_id)

        while frontier:
            curr = frontier.popleft()
            dist = hop_dist[curr]
            if dist >= self.max_hops:
                continue
            for nbr in sorted(adj.get(curr, ())):
                if nbr not in hop_dist:
                    hop_dist[nbr] = dist + 1
                    frontier.append(nbr)

        visited = set(hop_dist)
        if visited:
            candidate_triples = [
                t for t in triples if t.subject_id in visited or t.object_id in visited
            ]
        else:
            candidate_triples = list(triples)

        def _triple_priority(triple: L2Triple) -> tuple[float, int, str]:
            """Rank triples by endpoint relevance, hop distance, and canonical key."""
            d_s = hop_dist.get(triple.subject_id, self.max_hops + 1)
            d_o = hop_dist.get(triple.object_id, self.max_hops + 1)
            min_d = min(d_s, d_o)
            rel_score = (
                ent_scores.get(triple.subject_id, 0.0)
                + ent_scores.get(triple.object_id, 0.0)
            ) / 2.0
            return (-rel_score, min_d, l2_triple_edge_key(triple))

        ordered_triples = sorted(candidate_triples, key=_triple_priority)
        chunk_map: dict[str, L1Chunk] = (
            {c.id: c for c in self.grounding_view.chunks()}
            if self.grounding_view is not None
            else {}
        )

        segments: list[str] = []
        seg_item_ids: list[str] = []
        seg_spans: list[str] = []

        for triple in ordered_triples:
            s_ent = ent_by_id.get(triple.subject_id)
            o_ent = ent_by_id.get(triple.object_id)
            s_name = s_ent.name if s_ent is not None else triple.subject_id
            o_name = o_ent.name if o_ent is not None else triple.object_id
            ev_parts: list[str] = []
            if triple.source_chunk_id and triple.source_chunk_id in chunk_map:
                ev_parts.append(chunk_map[triple.source_chunk_id].text.strip())
            if self.include_confidence:
                ev_parts.append(f"conf={triple.confidence:.2f}")
            ev_suffix = f" [evidence: {'; '.join(ev_parts)}]" if ev_parts else ""
            line = f"({s_name} -[{triple.predicate}]-> {o_name}{ev_suffix})"
            segments.append(line)
            seg_item_ids.append(l2_triple_edge_key(triple))
            seg_spans.append(line)

        if not segments:
            for ent in ranked_seeds:
                desc = ent.description or ent.textual_envelope or ent.label
                line = f"[Entity {ent.id} | {ent.label}] {ent.name}: {desc}"
                segments.append(line)
                seg_item_ids.append(ent.id)
                seg_spans.append(line)

        serialized, tok_count, packed = self.budgeter.pack_segments(
            segments, max_tokens=max_tokens
        )
        packed_indices = [idx for idx, _ in packed]
        packed_item_ids = list(
            dict.fromkeys(
                [
                    *[seg_item_ids[idx] for idx in packed_indices],
                    *[
                        eid
                        for idx in packed_indices
                        if idx < len(ordered_triples)
                        for eid in (
                            ordered_triples[idx].subject_id,
                            ordered_triples[idx].object_id,
                        )
                        if eid in ent_by_id
                    ],
                ]
            )
        )
        packed_spans = tuple(text for _, text in packed)
        return RetrievedContext(
            query=query,
            serialized_context=serialized,
            token_count=tok_count,
            retrieved_item_ids=tuple(packed_item_ids),
            retrieved_text_spans=packed_spans,
            retriever_kind=self.retriever_kind,
            metadata={"tokenizer_mode": self.budgeter.tokenizer_mode},
        )


class TheoryGraphSubgraphRetriever:
    """Condition 3: Schema-agnostic L3/L4 Theory-Graph retriever (Phase A).

    Expands ``TheorySubgraphQuery`` (``poset_ancestors``, ``k_hop_cone``,
    ``contrastive_anchors``) across :class:`TheoryNetView` &
    :class:`ArgumentGraphView`, preserving ``IntensionalMode`` / ``perspective``
    tags, reified multi-premise hyperedges, D-QBAF :math:`\\tau^*` equilibria,
    and calibrated edge confidence warnings up to ``max_tokens``.

    Parameters
    ----------
    theory_net_view : TheoryNetView
        Read-only Layer-3/4 TheoryNet view exposing ``TheorySubgraphQuery``.
    embedding_model : EmbeddingModel
        Shared embedding model used to select seed theory atoms.
    argument_view : ArgumentGraphView or None, optional
        Optional argument hypergraph view providing reified inference summaries.
    kg_view : KnowledgeGraphView or None, optional
        Optional Layer-2 view for entity name resolution on contrastive anchors.
    schema : SchemaConfig or None, optional
        Active schema governing relation polarities for D-QBAF solving.
    seed_top_k : int, default 5
        Number of seed atoms ranked per query.
    max_hops : int, default 2
        Hop depth passed to ``TheorySubgraphQuery.k_hop_cone``.
    perspective : str, default "all"
        Default intensional perspective filter passed to ``TheorySubgraphQuery``.
    recompute_qbaf : bool, default True
        Whether to solve continuous D-QBAF :math:`\\tau^*` via ``epistemetrics``.
    low_confidence_threshold : float, default 0.35
        Threshold below which edges emit an explicit ``[LOW_CONFIDENCE]`` tag.
    low_tau_threshold : float, default 0.30
        Threshold below which atoms emit an explicit ``[LOW_TAU]`` tag.
    budgeter : TokenBudgeter or None, optional
        Shared token counter and context packer.
    """

    retriever_kind: str = "theory_graph"

    def __init__(
        self,
        *,
        theory_net_view: TheoryNetView,
        embedding_model: EmbeddingModel,
        argument_view: ArgumentGraphView | None = None,
        kg_view: KnowledgeGraphView | None = None,
        schema: SchemaConfig | None = None,
        seed_top_k: int = 5,
        max_hops: int = 2,
        perspective: str = "all",
        recompute_qbaf: bool = True,
        low_confidence_threshold: float = 0.35,
        low_tau_threshold: float = 0.30,
        budgeter: TokenBudgeter | None = None,
    ) -> None:
        """Initialize the L3/L4 Theory-Graph subgraph retriever."""
        if not isinstance(embedding_model, EmbeddingModel):
            raise TypeError(
                "TheoryGraphSubgraphRetriever requires an explicit EmbeddingModel."
            )
        self.theory_net_view = theory_net_view
        self.embedding_model = embedding_model
        self.argument_view = argument_view
        self.kg_view = kg_view
        self.schema = schema or DEFAULT_SCHEMA
        self.seed_top_k = max(1, int(seed_top_k))
        self.max_hops = max(0, int(max_hops))
        self.perspective = perspective
        self.recompute_qbaf = bool(recompute_qbaf)
        self.low_confidence_threshold = float(low_confidence_threshold)
        self.low_tau_threshold = float(low_tau_threshold)
        self.budgeter = budgeter or TokenBudgeter()
        self._atom_embedding_cache: dict[str, list[float]] = {}
        self._cached_tau_stars: dict[str, float] | None = None

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable retriever fingerprint."""
        return {
            "class": type(self).__name__,
            "retriever_kind": self.retriever_kind,
            "embedding_model": _embedding_model_fp(self.embedding_model),
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "seed_top_k": self.seed_top_k,
            "max_hops": self.max_hops,
            "perspective": self.perspective,
            "recompute_qbaf": self.recompute_qbaf,
            "low_confidence_threshold": self.low_confidence_threshold,
            "low_tau_threshold": self.low_tau_threshold,
            "budgeter": self.budgeter.fingerprint(),
        }

    def _resolve_tau_stars(self) -> dict[str, float]:
        """Compute or retrieve D-QBAF :math:`\\tau^*` degrees for all net atoms."""
        if self._cached_tau_stars is not None:
            return self._cached_tau_stars
        net = self.theory_net_view.theory_net()
        if not net.atoms:
            self._cached_tau_stars = {}
            return self._cached_tau_stars
        if not self.recompute_qbaf and all(
            a.equilibrium_strength is not None for a in net.atoms
        ):
            self._cached_tau_stars = {
                a.id: float(a.equilibrium_strength)
                for a in net.atoms
                if a.equilibrium_strength is not None
            }
            return self._cached_tau_stars
        tg = theory_graph_from_theory_net(net, schema=self.schema)
        res = solve_continuous_qbaf(tg)
        self._cached_tau_stars = {aid: float(deg) for aid, deg in res.degrees.items()}
        return self._cached_tau_stars

    async def _rank_seed_atoms(
        self, query: str, atoms: Sequence[TheoryAtom]
    ) -> list[TheoryAtom]:
        """Rank candidate theory atoms by cosine similarity and lexical overlap."""
        if not atoms:
            return []
        missing = [
            a
            for a in atoms
            if a.id not in self._atom_embedding_cache and a.text.strip()
        ]
        if missing:
            vecs = await self.embedding_model.aget_text_embedding_batch(
                [a.text for a in missing]
            )
            for atom, vec in zip(missing, vecs, strict=True):
                self._atom_embedding_cache[atom.id] = list(vec)

        q_vec = await self.embedding_model.aget_text_embedding(query)
        cand_atoms = [a for a in atoms if a.id in self._atom_embedding_cache]
        if not cand_atoms:
            return list(atoms[: self.seed_top_k])
        sims = _cosine_scores(
            q_vec, [self._atom_embedding_cache[a.id] for a in cand_atoms]
        )
        ranked = sorted(
            zip(cand_atoms, sims, strict=True),
            key=lambda item: (
                -(item[1] + 0.15 * token_jaccard(query, item[0].text)),
                item[0].id,
            ),
        )
        return [atom for atom, _ in ranked[: self.seed_top_k]]

    def _format_atom_line(
        self,
        atom: TheoryAtom,
        tau_stars: Mapping[str, float],
        *,
        section_tag: str = "Atom",
        entity_names: Mapping[str, str] | None = None,
    ) -> str:
        """Linearize a ``TheoryAtom`` with intensional mode, attribution, and ``tau*``."""
        tau = tau_stars.get(
            atom.id,
            atom.equilibrium_strength
            if atom.equilibrium_strength is not None
            else atom.modal_prior,
        )
        attr_tag = (
            f" | attributed_to={atom.attributed_to}" if atom.attributed_to else ""
        )
        ten_tag = (
            f" | TS_local={atom.local_tenability:.2f}"
            if atom.local_tenability is not None
            else ""
        )
        ent_tag = ""
        if section_tag == "ContrastiveAnchor" and entity_names and atom.entity_ids:
            resolved_names = [
                entity_names[eid] for eid in atom.entity_ids if eid in entity_names
            ]
            if resolved_names:
                ent_tag = f" | entities={', '.join(resolved_names)}"
        low_tau_tag = " [LOW_TAU]" if tau < self.low_tau_threshold else ""
        supp_tag = (
            " [SUPPOSITIONAL_HYPOTHESIS]"
            if atom.intensional_mode == "suppositional"
            else ""
        )
        return (
            f"[{section_tag} {atom.id} | type={atom.component_type} "
            f"| mode={atom.intensional_mode}{attr_tag}{ent_tag} | tau*={tau:.3f}"
            f"{ten_tag}{low_tau_tag}{supp_tag}] {atom.text}"
        )

    def _format_relation_line(self, rel: TheoryRelation) -> str:
        """Linearize a reified or higher-order ``TheoryRelation`` with calibration."""
        premises = " & ".join(rel.effective_premise_ids)
        pol = self.schema.resolve_edge_polarity(
            rel.relation_type,
            weight_support=rel.weight_support,
            weight_attack=rel.weight_attack,
            weight=rel.weight,
        )
        pol_tag = "+1" if pol > 0 else ("-1" if pol < 0 else "0")
        conf = (
            float(rel.calibrated_confidence)
            if rel.calibrated_confidence is not None
            else float(rel.confidence)
        )
        low_conf_tag = (
            " [LOW_CONFIDENCE]" if conf < self.low_confidence_threshold else ""
        )
        target_ref = (
            f"edge:{rel.undercuts_relation_id}"
            if rel.undercuts_relation_id
            else rel.target_id
        )
        struct_tag = (
            " [STRUCTURAL_LINK]"
            if rel.relation_type.strip().upper() in _STRUCTURAL_LINK_TYPES
            else ""
        )
        return (
            f"[Relation {rel.relation_id}] ({premises}) -[{rel.relation_type} "
            f"pol={pol_tag} conf={conf:.2f} w={rel.active_weight:.2f}"
            f"{low_conf_tag}{struct_tag}]-> {target_ref}"
        )

    async def retrieve_context_for_perspective(
        self,
        query: str,
        *,
        max_tokens: int,
        perspective: str,
    ) -> RetrievedContext:
        """Expand ``TheorySubgraphQuery`` cones for an explicit ``perspective``."""
        return await self.retrieve_context(
            query, max_tokens=max_tokens, perspective=perspective
        )

    async def retrieve_context(
        self,
        query: str,
        *,
        max_tokens: int,
        perspective: str | None = None,
    ) -> RetrievedContext:
        """Expand ``TheorySubgraphQuery`` cones and serialize within ``max_tokens``."""
        if max_tokens < 0:
            raise ValueError(f"max_tokens must be >= 0, got {max_tokens}")

        net = self.theory_net_view.theory_net()
        if not net.atoms and not net.relations:
            return RetrievedContext(
                query=query,
                serialized_context="",
                token_count=0,
                retrieved_item_ids=(),
                retrieved_text_spans=(),
                retriever_kind=self.retriever_kind,
                metadata={
                    "atom_tau_stars": {},
                    "all_atom_tau_stars": {},
                    "atom_texts": {},
                    "tokenizer_mode": self.budgeter.tokenizer_mode,
                },
            )

        active_perspective = perspective or self.perspective
        tau_stars = self._resolve_tau_stars()
        atom_by_id = {atom.id: atom for atom in net.atoms}
        seeds = await self._rank_seed_atoms(query, net.atoms)
        seed_ids = tuple(atom.id for atom in seeds)

        subgraph_query = self.theory_net_view.subgraph_query()
        cone_atoms, cone_relations, excluded_suppositional = subgraph_query.k_hop_cone(
            seed_ids,
            perspective=active_perspective,
            depth=self.max_hops,
        )
        # Fallback if perspective excluded all seeds (e.g. only suppositional seeds matched)
        if not cone_atoms and active_perspective != "all":
            cone_atoms, cone_relations, _ = subgraph_query.k_hop_cone(
                seed_ids, perspective="all", depth=self.max_hops
            )

        ancestors = subgraph_query.poset_ancestors(seed_ids)
        seed_entity_ids = tuple(
            dict.fromkeys(
                eid for atom in (cone_atoms or seeds) for eid in atom.entity_ids
            )
        )
        contrastive = subgraph_query.contrastive_anchors(
            seed_entity_ids, perspective=active_perspective
        )

        entity_names: dict[str, str] = (
            {ent.id: ent.name for ent in self.kg_view.entities()}
            if self.kg_view is not None
            else {}
        )

        # Build prioritized segments preserving atoms, relations, poset, contrastive, & tenability
        segments: list[str] = []
        seg_item_ids: list[str] = []
        seg_atom_ids: list[str | None] = []
        seg_spans: list[str] = []

        seen_atom_ids: set[str] = set()
        seed_set = set(seed_ids)
        ancestor_id_set = {a.id for a in ancestors}
        contrastive_id_set = {a.id for a in contrastive}
        seed_rank = {aid: idx for idx, aid in enumerate(seed_ids)}
        ordered_cone_atoms = sorted(
            cone_atoms,
            key=lambda atom: (
                seed_rank.get(atom.id, len(seed_ids) + 1),
                -tau_stars.get(atom.id, atom.modal_prior),
                atom.id,
            ),
        )
        for atom in ordered_cone_atoms:
            seen_atom_ids.add(atom.id)
            if atom.id in ancestor_id_set and atom.id not in seed_set:
                tag = "SpecializationAncestor"
            elif atom.id in contrastive_id_set and atom.id not in seed_set:
                tag = "ContrastiveAnchor"
            else:
                tag = "TheoryAtom"
            line = self._format_atom_line(
                atom, tau_stars, section_tag=tag, entity_names=entity_names
            )
            segments.append(line)
            seg_item_ids.append(atom.id)
            seg_atom_ids.append(atom.id)
            seg_spans.append(atom.text)

        # Sort high-confidence / structural / attack relations before low-confidence noise
        ordered_relations = sorted(
            cone_relations,
            key=lambda rel: (
                -(
                    float(rel.calibrated_confidence)
                    if rel.calibrated_confidence is not None
                    else float(rel.confidence)
                ),
                rel.relation_id,
            ),
        )
        for rel in ordered_relations:
            line = self._format_relation_line(rel)
            segments.append(line)
            seg_item_ids.append(rel.relation_id)
            seg_atom_ids.append(None)
            seg_spans.append(line)

        for atom in ancestors:
            if atom.id not in seen_atom_ids:
                seen_atom_ids.add(atom.id)
                line = self._format_atom_line(
                    atom,
                    tau_stars,
                    section_tag="SpecializationAncestor",
                    entity_names=entity_names,
                )
                segments.append(line)
                seg_item_ids.append(atom.id)
                seg_atom_ids.append(atom.id)
                seg_spans.append(atom.text)

        for atom in contrastive:
            if atom.id not in seen_atom_ids:
                seen_atom_ids.add(atom.id)
                line = self._format_atom_line(
                    atom,
                    tau_stars,
                    section_tag="ContrastiveAnchor",
                    entity_names=entity_names,
                )
                segments.append(line)
                seg_item_ids.append(atom.id)
                seg_atom_ids.append(atom.id)
                seg_spans.append(atom.text)

        cone_rel_ids = {rel.relation_id for rel in cone_relations}
        if self.argument_view is not None:
            relevant_inferences = [
                inf
                for inf in self.argument_view.reified_inferences()
                if inf.inference_id in cone_rel_ids
                or inf.target_id in seen_atom_ids
                or any(pid in seen_atom_ids for pid in inf.premise_ids)
            ]
            relevant_inferences.sort(
                key=lambda inf: (
                    0
                    if (
                        len(inf.premise_ids) > 1
                        or inf.undercuts_relation_id is not None
                    )
                    else 1,
                    -float(inf.confidence),
                    inf.inference_id,
                )
            )
            for inf in relevant_inferences:
                premises = " & ".join(inf.premise_ids)
                target_ref = (
                    f"edge:{inf.undercuts_relation_id}"
                    if inf.undercuts_relation_id
                    else inf.target_id
                )
                pol_tag = (
                    "+1" if inf.polarity > 0 else ("-1" if inf.polarity < 0 else "0")
                )
                inf_line = (
                    f"[ReifiedInference {inf.inference_id}] ({premises}) "
                    f"-[{inf.relation_type} pol={pol_tag} conf={inf.confidence:.2f}]-> {target_ref}"
                )
                segments.append(inf_line)
                seg_item_ids.append(inf.inference_id)
                seg_atom_ids.append(None)
                seg_spans.append(inf_line)

        if excluded_suppositional:
            excl_line = "[ExcludedSuppositionalPremises] " + ", ".join(
                excluded_suppositional
            )
            segments.append(excl_line)
            seg_item_ids.append("__excluded_suppositional__")
            seg_atom_ids.append(None)
            seg_spans.append(excl_line)

        for enr in self.theory_net_view.enrichments():
            enr_line = (
                f"[Tenability {enr.theory_id} | local={enr.local_tenability:.2f} "
                f"| agg={enr.aggregated_tenability:.2f} | tenable={enr.is_tenable}]"
            )
            segments.append(enr_line)
            seg_item_ids.append(enr.enrichment_id)
            seg_atom_ids.append(None)
            seg_spans.append(enr_line)

        serialized, tok_count, packed = self.budgeter.pack_segments(
            segments, max_tokens=max_tokens
        )
        packed_indices = [idx for idx, _ in packed]
        packed_item_ids = tuple(
            dict.fromkeys(
                seg_item_ids[idx]
                for idx in packed_indices
                if seg_item_ids[idx] != "__excluded_suppositional__"
            )
        )
        packed_atom_ids = [
            seg_atom_ids[idx] for idx in packed_indices if seg_atom_ids[idx] is not None
        ]
        packed_spans = tuple(
            dict.fromkeys(
                span
                for idx, packed_text in packed
                for span in (
                    (seg_spans[idx],)
                    if packed_text == segments[idx]
                    else (packed_text,)
                )
                if span
            )
        )
        retrieved_tau_map = {
            aid: round(float(tau_stars.get(aid, atom_by_id[aid].modal_prior)), 6)
            for aid in packed_atom_ids
            if aid in atom_by_id
        }
        all_tau_map = {aid: round(float(val), 6) for aid, val in tau_stars.items()}
        atom_texts = {
            aid: atom_by_id[aid].text for aid in packed_atom_ids if aid in atom_by_id
        }
        return RetrievedContext(
            query=query,
            serialized_context=serialized,
            token_count=tok_count,
            retrieved_item_ids=packed_item_ids,
            retrieved_text_spans=packed_spans,
            retriever_kind=self.retriever_kind,
            metadata={
                "atom_tau_stars": retrieved_tau_map,
                "all_atom_tau_stars": all_tau_map,
                "atom_texts": atom_texts,
                "excluded_suppositional_ids": list(excluded_suppositional),
                "poset_ancestor_ids": [a.id for a in ancestors],
                "contrastive_anchor_ids": [a.id for a in contrastive],
                "perspective": active_perspective,
                "tokenizer_mode": self.budgeter.tokenizer_mode,
            },
        )


class GoldGraphOrOracleRetriever:
    """Condition 5: Upper-bound reference retriever (Kabal et al., 2026).

    Feeds either the clean expert reference graph :math:`G_{\\text{ref}}`
    (``upper_bound_kind="gold_graph"``) or gold supporting evidence passages
    (``upper_bound_kind="gold_passages"``) under the exact same ``max_tokens``
    cap, cleanly decomposing ``graph_extraction_loss`` vs.
    ``oracle_passage_gap``.

    Parameters
    ----------
    upper_bound_kind : {"gold_graph", "gold_passages"}
        Whether the upper bound represents an oracle reference graph or gold prose passages.
    delegate : TheoryGraphSubgraphRetriever or KnowledgeGraphSubgraphRetriever or None, optional
        Underlying graph retriever when ``upper_bound_kind="gold_graph"``.
    passages_by_query : Mapping of str to Sequence of str or None, optional
        Mapping from query text (or ``query_id``) to gold supporting passages when
        ``upper_bound_kind="gold_passages"``.
    budgeter : TokenBudgeter or None, optional
        Shared token counter and context packer.
    """

    def __init__(
        self,
        *,
        upper_bound_kind: Literal["gold_graph", "gold_passages"],
        delegate: (
            TheoryGraphSubgraphRetriever | KnowledgeGraphSubgraphRetriever | None
        ) = None,
        passages_by_query: Mapping[str, Sequence[str]] | None = None,
        budgeter: TokenBudgeter | None = None,
    ) -> None:
        """Initialize the Condition 5 upper-bound reference retriever."""
        if upper_bound_kind == "gold_graph" and delegate is None:
            raise ValueError(
                "GoldGraphOrOracleRetriever(upper_bound_kind='gold_graph') requires a delegate retriever."
            )
        self.upper_bound_kind: Literal["gold_graph", "gold_passages"] = upper_bound_kind
        self.retriever_kind: str = (
            "gold_graph" if upper_bound_kind == "gold_graph" else "oracle_passages"
        )
        self.delegate = delegate
        self.passages_by_query: dict[str, tuple[str, ...]] = {
            k: tuple(v) for k, v in (passages_by_query or {}).items()
        }
        self.budgeter = budgeter or (
            delegate.budgeter if delegate is not None else TokenBudgeter()
        )

    @classmethod
    def from_gold_theory_net(
        cls,
        theory_net_view: TheoryNetView,
        *,
        embedding_model: EmbeddingModel,
        argument_view: ArgumentGraphView | None = None,
        kg_view: KnowledgeGraphView | None = None,
        schema: SchemaConfig | None = None,
        seed_top_k: int = 5,
        max_hops: int = 2,
        perspective: str = "all",
        recompute_qbaf: bool = True,
        budgeter: TokenBudgeter | None = None,
    ) -> GoldGraphOrOracleRetriever:
        """Construct a Condition 5 ``gold_graph`` retriever over a gold ``TheoryNetView``."""
        delegate = TheoryGraphSubgraphRetriever(
            theory_net_view=theory_net_view,
            embedding_model=embedding_model,
            argument_view=argument_view,
            kg_view=kg_view,
            schema=schema,
            seed_top_k=seed_top_k,
            max_hops=max_hops,
            perspective=perspective,
            recompute_qbaf=recompute_qbaf,
            budgeter=budgeter,
        )
        return cls(
            upper_bound_kind="gold_graph",
            delegate=delegate,
            budgeter=delegate.budgeter,
        )

    @classmethod
    def from_gold_knowledge_graph(
        cls,
        kg_view: KnowledgeGraphView,
        *,
        embedding_model: EmbeddingModel,
        grounding_view: GroundingView | None = None,
        seed_top_k: int = 5,
        max_hops: int = 2,
        triple_scope: Literal["local", "global", "all"] = "all",
        budgeter: TokenBudgeter | None = None,
    ) -> GoldGraphOrOracleRetriever:
        """Construct a Condition 5 ``gold_graph`` retriever over a gold ``KnowledgeGraphView``."""
        delegate = KnowledgeGraphSubgraphRetriever(
            kg_view=kg_view,
            embedding_model=embedding_model,
            grounding_view=grounding_view,
            seed_top_k=seed_top_k,
            max_hops=max_hops,
            triple_scope=triple_scope,
            budgeter=budgeter,
        )
        return cls(
            upper_bound_kind="gold_graph",
            delegate=delegate,
            budgeter=delegate.budgeter,
        )

    @classmethod
    def from_oracle_passages(
        cls,
        passages_by_query: Mapping[str, Sequence[str]],
        *,
        budgeter: TokenBudgeter | None = None,
    ) -> GoldGraphOrOracleRetriever:
        """Construct a Condition 5 ``gold_passages`` retriever from query-keyed passages."""
        return cls(
            upper_bound_kind="gold_passages",
            passages_by_query=passages_by_query,
            budgeter=budgeter,
        )

    @classmethod
    def from_qa_items(
        cls,
        items: Sequence[GraphQAItem],
        *,
        budgeter: TokenBudgeter | None = None,
    ) -> GoldGraphOrOracleRetriever:
        """Construct a Condition 5 ``gold_passages`` retriever from :class:`GraphQAItem`s."""
        mapping: dict[str, tuple[str, ...]] = {}
        for item in items:
            passages = item.gold_passages or item.supporting_facts
            if passages:
                mapping[item.query] = tuple(passages)
                mapping[item.query_id] = tuple(passages)
        return cls.from_oracle_passages(mapping, budgeter=budgeter)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable retriever fingerprint."""
        return {
            "class": type(self).__name__,
            "retriever_kind": self.retriever_kind,
            "upper_bound_kind": self.upper_bound_kind,
            "delegate": (
                self.delegate.fingerprint() if self.delegate is not None else None
            ),
            "passage_query_count": len(self.passages_by_query),
            "budgeter": self.budgeter.fingerprint(),
        }

    async def retrieve_context_for_perspective(
        self,
        query: str,
        *,
        max_tokens: int,
        perspective: str,
    ) -> RetrievedContext:
        """Retrieve clean reference graph or oracle passages scoped to ``perspective``."""
        return await self.retrieve_context(
            query, max_tokens=max_tokens, perspective=perspective
        )

    async def retrieve_context(
        self,
        query: str,
        *,
        max_tokens: int,
        perspective: str | None = None,
    ) -> RetrievedContext:
        """Retrieve clean reference graph or oracle passages strictly within ``max_tokens``."""
        if max_tokens < 0:
            raise ValueError(f"max_tokens must be >= 0, got {max_tokens}")

        if self.upper_bound_kind == "gold_graph" and self.delegate is not None:
            if perspective is not None and isinstance(
                self.delegate, PerspectiveAwareRetriever
            ):
                ctx = await self.delegate.retrieve_context_for_perspective(
                    query, max_tokens=max_tokens, perspective=perspective
                )
            else:
                ctx = await self.delegate.retrieve_context(query, max_tokens=max_tokens)
            meta = dict(ctx.metadata)
            meta["upper_bound_kind"] = "gold_graph"
            return ctx.model_copy(
                update={"retriever_kind": self.retriever_kind, "metadata": meta}
            )

        passages = self.passages_by_query.get(query, ())
        segments = [
            f"[OraclePassage {idx + 1}] {text}"
            for idx, text in enumerate(passages)
            if text.strip()
        ]
        active_passages = [text for text in passages if text.strip()]
        serialized, tok_count, packed = self.budgeter.pack_segments(
            segments, max_tokens=max_tokens
        )
        spans: list[str] = []
        for idx, packed_seg in packed:
            header = f"[OraclePassage {idx + 1}] "
            span_text = packed_seg.removeprefix(header)
            if span_text:
                spans.append(span_text)
        return RetrievedContext(
            query=query,
            serialized_context=serialized,
            token_count=tok_count,
            retrieved_item_ids=tuple(f"oracle_{idx}" for idx, _ in packed),
            retrieved_text_spans=tuple(spans)
            if spans
            else tuple(active_passages[: len(packed)]),
            retriever_kind=self.retriever_kind,
            metadata={
                "upper_bound_kind": "gold_passages",
                "tokenizer_mode": self.budgeter.tokenizer_mode,
            },
        )


@dataclass(frozen=True, slots=True)
class GraphQARetrieverSet:
    """Typed bundle of all five controlled Graph-QA ``ContextRetriever`` conditions.

    Attributes
    ----------
    closed_book : ContextRetriever
        Condition 0 zero-context memorization baseline.
    dense_chunk : ContextRetriever
        Condition 1 dense Layer-1 chunk RAG baseline.
    knowledge_graph : ContextRetriever
        Condition 2 Layer-2 entity/triple subgraph retriever.
    theory_graph : ContextRetriever
        Condition 3 Layer-3/4 Theory-Graph subgraph retriever.
    upper_bound : ContextRetriever or None, optional
        Condition 5 clean ``GoldGraphOrOracleRetriever`` upper bound.
    corrupted_knowledge_graph : ContextRetriever or None, optional
        Optional synthetic low-confidence corrupted L2 retriever for noise-transfer slicing.
    corrupted_theory_graph : ContextRetriever or None, optional
        Optional synthetic low-confidence/low-:math:`\\tau^*` corrupted L3 retriever.
    """

    closed_book: ContextRetriever
    dense_chunk: ContextRetriever
    knowledge_graph: ContextRetriever
    theory_graph: ContextRetriever
    upper_bound: ContextRetriever | None = None
    corrupted_knowledge_graph: ContextRetriever | None = None
    corrupted_theory_graph: ContextRetriever | None = None

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable bundle fingerprint."""
        return {
            "class": type(self).__name__,
            "closed_book": self.closed_book.fingerprint(),
            "dense_chunk": self.dense_chunk.fingerprint(),
            "knowledge_graph": self.knowledge_graph.fingerprint(),
            "theory_graph": self.theory_graph.fingerprint(),
            "upper_bound": (
                self.upper_bound.fingerprint() if self.upper_bound is not None else None
            ),
            "corrupted_knowledge_graph": (
                self.corrupted_knowledge_graph.fingerprint()
                if self.corrupted_knowledge_graph is not None
                else None
            ),
            "corrupted_theory_graph": (
                self.corrupted_theory_graph.fingerprint()
                if self.corrupted_theory_graph is not None
                else None
            ),
        }

    @classmethod
    def from_snapshot(
        cls,
        snapshot: RunSnapshot,
        *,
        embedding_model: EmbeddingModel,
        reference: GraphQABenchmarkReference | Sequence[GraphQAItem] | None = None,
        gold_theory_net_view: TheoryNetView | None = None,
        gold_kg_view: KnowledgeGraphView | None = None,
        budgeter: TokenBudgeter | None = None,
        seed_top_k: int = 5,
        max_hops: int = 2,
        perspective: str = "all",
        corruption_rate: float = 0.0,
        corruption_seed: int = 42,
    ) -> GraphQARetrieverSet:
        """Assemble all controlled ``ContextRetriever`` conditions from a ``RunSnapshot``."""
        shared_budgeter = budgeter or TokenBudgeter()
        closed_book = ClosedBookZeroContextRetriever(budgeter=shared_budgeter)
        dense_chunk = DenseChunkContextRetriever(
            grounding_view=snapshot.grounding,
            embedding_model=embedding_model,
            retrieval_view=snapshot.retrieval,
            budgeter=shared_budgeter,
        )
        kg_retriever = KnowledgeGraphSubgraphRetriever(
            kg_view=snapshot.knowledge_graph,
            embedding_model=embedding_model,
            grounding_view=snapshot.grounding,
            seed_top_k=seed_top_k,
            max_hops=max_hops,
            budgeter=shared_budgeter,
        )
        tn_retriever = TheoryGraphSubgraphRetriever(
            theory_net_view=snapshot.theory_net,
            embedding_model=embedding_model,
            argument_view=snapshot.argument_graph,
            kg_view=snapshot.knowledge_graph,
            schema=snapshot.schema,
            seed_top_k=seed_top_k,
            max_hops=max_hops,
            perspective=perspective,
            budgeter=shared_budgeter,
        )

        upper_bound: ContextRetriever | None = None
        if gold_theory_net_view is not None:
            upper_bound = GoldGraphOrOracleRetriever.from_gold_theory_net(
                gold_theory_net_view,
                embedding_model=embedding_model,
                kg_view=gold_kg_view,
                schema=snapshot.schema,
                seed_top_k=seed_top_k,
                max_hops=max_hops,
                perspective=perspective,
                budgeter=shared_budgeter,
            )
        elif gold_kg_view is not None:
            upper_bound = GoldGraphOrOracleRetriever.from_gold_knowledge_graph(
                gold_kg_view,
                embedding_model=embedding_model,
                seed_top_k=seed_top_k,
                max_hops=max_hops,
                budgeter=shared_budgeter,
            )
        elif reference is not None:
            qa_items = (
                list(reference.items)
                if isinstance(reference, GraphQABenchmarkReference)
                else list(reference)
            )
            if any(it.gold_passages or it.supporting_facts for it in qa_items):
                upper_bound = GoldGraphOrOracleRetriever.from_qa_items(
                    qa_items, budgeter=shared_budgeter
                )

        corrupted_kg: ContextRetriever | None = None
        corrupted_tn: ContextRetriever | None = None
        if corruption_rate > 0.0:
            c_kg_view, _ = corrupt_knowledge_graph_view(
                snapshot.knowledge_graph,
                corruption_rate=corruption_rate,
                seed=corruption_seed,
            )
            c_tn_view, c_arg_view, _ = corrupt_theory_net_view(
                snapshot.theory_net,
                corruption_rate=corruption_rate,
                seed=corruption_seed,
                schema=snapshot.schema,
            )
            corrupted_kg = KnowledgeGraphSubgraphRetriever(
                kg_view=c_kg_view,
                embedding_model=embedding_model,
                grounding_view=snapshot.grounding,
                seed_top_k=seed_top_k,
                max_hops=max_hops,
                budgeter=shared_budgeter,
            )
            corrupted_tn = TheoryGraphSubgraphRetriever(
                theory_net_view=c_tn_view,
                embedding_model=embedding_model,
                argument_view=c_arg_view,
                kg_view=snapshot.knowledge_graph,
                schema=snapshot.schema,
                seed_top_k=seed_top_k,
                max_hops=max_hops,
                perspective=perspective,
                recompute_qbaf=False,
                budgeter=shared_budgeter,
            )

        return cls(
            closed_book=closed_book,
            dense_chunk=dense_chunk,
            knowledge_graph=kg_retriever,
            theory_graph=tn_retriever,
            upper_bound=upper_bound,
            corrupted_knowledge_graph=corrupted_kg,
            corrupted_theory_graph=corrupted_tn,
        )


__all__ = [
    "ClosedBookZeroContextRetriever",
    "DenseChunkContextRetriever",
    "GoldGraphOrOracleRetriever",
    "GraphQARetrieverSet",
    "KnowledgeGraphSubgraphRetriever",
    "TheoryGraphSubgraphRetriever",
]
