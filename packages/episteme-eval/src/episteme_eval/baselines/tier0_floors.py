"""Tier-0 deterministic zero-API sanity floor baselines.

Explicitly named as deterministic sanity floors so benchmark reports never
confuse lexical BM25 retrieval or schema-phrase heuristics with neural/LLM
baselines. Contains zero benchmark-specific regexes and zero hardcoded IDs.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from collections.abc import Sequence
from typing import Any

from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    SearchResult,
    SubGraph,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import RetrievedContext
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.query import GraphReader
from episteme_contracts.runs import RunUsageSummary
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.baselines.base import (
    BaselineExecutionResult,
    build_baseline_snapshot,
)
from episteme_eval.retrievers.budget import TokenBudgeter

_WORD_RE = re.compile(r"[a-zA-Z0-9]+", re.UNICODE)
_CLAUSE_SPLIT_RE = re.compile(r"[.;\n]+")
_LEADING_ARTICLE_RE = re.compile(r"^(?:the|a|an|where|that|which)\s+", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"\W+")


def _tokenize_bm25(text: str) -> list[str]:
    """Lowercase alphanumeric tokenization for Okapi BM25 scoring."""
    return [tok.lower() for tok in _WORD_RE.findall(text)]


class BM25ChunkGraphReader(GraphReader):
    """Read-only in-memory :class:`GraphReader` backed by deterministic Okapi BM25."""

    def __init__(
        self,
        *,
        floor: LexicalBM25RetrievalFloor,
        documents: Sequence[L1Document] = (),
    ) -> None:
        """Initialize the BM25-backed chunk graph reader."""
        self._floor = floor
        self._documents = {d.id: d for d in documents}

    async def close(self) -> None:
        """Close reader resources (no-op)."""
        return

    async def get_chunks(
        self, filters: dict[str, Any] | None = None, limit: int | None = None
    ) -> list[L1Chunk]:
        """Return indexed chunks ordered by ``(sequence_index, id)``."""
        chunks = sorted(self._floor.chunks, key=lambda c: (c.sequence_index, c.id))
        if filters:
            filtered: list[L1Chunk] = []
            for chunk in chunks:
                dumped = chunk.model_dump()
                ok = True
                for k, v in filters.items():
                    if k in dumped and dumped[k] != v:
                        ok = False
                        break
                    if k not in dumped and chunk.metadata.get(k) != v:
                        ok = False
                        break
                if ok:
                    filtered.append(chunk)
            chunks = filtered
        if limit is not None:
            chunks = chunks[: max(0, limit)]
        return list(chunks)

    async def get_entities(
        self,
        labels: list[str] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> list[L2Entity]:
        """Return empty entity list (Tier-0 chunk floor extracts no L2 graph)."""
        del labels, filters
        return []

    async def get_all_entity_triples(self) -> list[L2Triple]:
        """Return empty triple list (Tier-0 chunk floor extracts no L2 graph)."""
        return []

    async def get_neighborhood(self, node_id: str, depth: int = 1) -> SubGraph:
        """Return an empty neighborhood centered at ``node_id``."""
        return SubGraph(center_id=node_id, nodes=[], triples=[], depth=depth)

    async def vector_search(
        self,
        embedding: list[float],
        top_k: int,
        node_label: str | None = None,
        run_id: str | None = None,
    ) -> list[SearchResult]:
        """Return deterministic chunk listing when queried without lexical text."""
        del embedding, run_id
        if node_label is not None and node_label.strip().lower() not in {
            "chunk",
            "l1chunk",
        }:
            return []
        return [
            SearchResult(
                node_id=chunk.id,
                score=1.0 / float(idx + 1),
                node_label="Chunk",
                node_name=chunk.id,
            )
            for idx, chunk in enumerate(self._floor.chunks[: max(0, top_k)])
        ]

    def search_text(self, query: str, *, top_k: int = 10) -> list[SearchResult]:
        """Rank chunks lexically using Okapi BM25."""
        return [
            SearchResult(
                node_id=chunk.id,
                score=float(score),
                node_label="Chunk",
                node_name=chunk.id,
            )
            for chunk, score in self._floor.rank_chunks(query, top_k=top_k)
        ]

    async def get_theory_atoms(self) -> list[TheoryAtom]:
        """Return empty atom list (Tier-0 chunk floor extracts no L3 graph)."""
        return []

    async def get_all_theory_relations(self) -> list[TheoryRelation]:
        """Return empty theory-relation list (Tier-0 chunk floor extracts no L3 graph)."""
        return []

    async def find_entities_by_name(
        self, name: str, label: str | None = None
    ) -> list[L2Entity]:
        """Return empty entity list."""
        del name, label
        return []

    async def get_entity_envelopes(self, entity_id: str) -> list[str]:
        """Return empty envelope list."""
        del entity_id
        return []

    async def get_chunk_entities(self, chunk_id: str) -> list[L2Entity]:
        """Return empty entity list."""
        del chunk_id
        return []


class LexicalBM25RetrievalFloor:
    """Tier-0 deterministic Okapi BM25 retrieval floor over ``L1Chunk``s.

    Implements :class:`ContextRetriever` and :class:`Fingerprintable` with zero
    API calls, zero LLM usage, and strict :class:`TokenBudgeter` parity.

    Parameters
    ----------
    chunks : Sequence of L1Chunk, optional
        Indexed Layer-1 chunks.
    k1 : float, default 1.5
        Okapi BM25 term-frequency saturation parameter.
    b : float, default 0.75
        Okapi BM25 document-length normalization parameter.
    candidate_top_k : int, default 20
        Maximum top-scoring chunks considered before token-budget packing.
    budgeter : TokenBudgeter or None, optional
        Shared token counter and context packer.
    name : str, default "lexical_bm25_floor"
        Baseline identifier.
    """

    retriever_kind: str = "lexical_bm25_floor"

    def __init__(
        self,
        chunks: Sequence[L1Chunk] = (),
        *,
        k1: float = 1.5,
        b: float = 0.75,
        candidate_top_k: int = 20,
        budgeter: TokenBudgeter | None = None,
        name: str = "lexical_bm25_floor",
    ) -> None:
        """Initialize the deterministic Okapi BM25 retrieval floor."""
        self.chunks: tuple[L1Chunk, ...] = tuple(chunks)
        self.k1 = float(k1)
        self.b = float(b)
        self.candidate_top_k = max(1, int(candidate_top_k))
        self.budgeter = budgeter or TokenBudgeter()
        self.name = name

        self._doc_tfs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        self._df: Counter[str] = Counter()
        for chunk in self.chunks:
            toks = _tokenize_bm25(chunk.text)
            tf = Counter(toks)
            self._doc_tfs.append(tf)
            self._doc_lens.append(len(toks))
            for term in tf:
                self._df[term] += 1
        self._avgdl: float = (
            float(sum(self._doc_lens)) / float(len(self._doc_lens))
            if self._doc_lens
            else 0.0
        )

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable baseline fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "retriever_kind": self.retriever_kind,
            "k1": self.k1,
            "b": self.b,
            "candidate_top_k": self.candidate_top_k,
            "budgeter": self.budgeter.fingerprint(),
        }

    def rank_chunks(
        self, query: str, *, top_k: int | None = None
    ) -> list[tuple[L1Chunk, float]]:
        """Rank indexed chunks by Okapi BM25 relevance to ``query``.

        Parameters
        ----------
        query : str
            Natural-language query string.
        top_k : int or None, optional
            Maximum number of ranked chunks to return.

        Returns
        -------
        list of tuple of (L1Chunk, float)
            Ordered ``(chunk, bm25_score)`` pairs sorted descending by score.
        """
        if not self.chunks:
            return []
        q_terms = _tokenize_bm25(query)
        n_docs = len(self.chunks)
        limit = self.candidate_top_k if top_k is None else max(0, int(top_k))
        if limit == 0:
            return []
        if not q_terms:
            return [(chunk, 0.0) for chunk in self.chunks[:limit]]

        scored: list[tuple[int, float]] = []
        avgdl = self._avgdl if self._avgdl > 0.0 else 1.0
        for idx, tf in enumerate(self._doc_tfs):
            dl = float(self._doc_lens[idx])
            score = 0.0
            for term in q_terms:
                f = float(tf.get(term, 0))
                if f <= 0.0:
                    continue
                df = float(self._df.get(term, 0))
                idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
                denom = f + self.k1 * (1.0 - self.b + self.b * (dl / avgdl))
                score += idf * ((f * (self.k1 + 1.0)) / max(1e-12, denom))
            scored.append((idx, score))

        scored.sort(key=lambda pair: (-pair[1], self.chunks[pair[0]].id))
        return [(self.chunks[idx], score) for idx, score in scored[:limit]]

    async def retrieve_context(
        self, query: str, *, max_tokens: int
    ) -> RetrievedContext:
        """Retrieve BM25-ranked chunks packed strictly within ``max_tokens``."""
        ranked = self.rank_chunks(query, top_k=self.candidate_top_k)
        segments = [chunk.text for chunk, _ in ranked if chunk.text.strip()]
        ranked_nonempty = [chunk for chunk, _ in ranked if chunk.text.strip()]
        serialized, tok_count, packed = self.budgeter.pack_segments(
            segments, max_tokens=max_tokens
        )
        packed_indices = [idx for idx, _ in packed]
        chosen_chunks = [ranked_nonempty[idx] for idx in packed_indices]
        return RetrievedContext(
            query=query,
            serialized_context=serialized,
            token_count=tok_count,
            retrieved_item_ids=tuple(c.id for c in chosen_chunks),
            retrieved_text_spans=tuple(text for _, text in packed),
            retriever_kind=self.retriever_kind,
            metadata={
                "tokenizer_mode": self.budgeter.tokenizer_mode,
                "k1": self.k1,
                "b": self.b,
            },
        )

    def to_graph_reader(
        self, *, documents: Sequence[L1Document] = ()
    ) -> BM25ChunkGraphReader:
        """Return a read-only :class:`BM25ChunkGraphReader` over indexed chunks."""
        return BM25ChunkGraphReader(floor=self, documents=documents)

    def build_result(
        self,
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Build a :class:`BaselineExecutionResult` summarizing this Tier-0 floor."""
        t0 = time.perf_counter()
        resolved_run_id = (
            run_id or f"tier0-bm25-{stable_fingerprint(self.fingerprint())[:8]}"
        )
        empty_chunks = sum(1 for c in self.chunks if not c.text.strip())
        total = len(self.chunks)
        empty_rate = float(empty_chunks) / float(total) if total > 0 else 1.0
        elapsed = time.perf_counter() - t0
        usage = RunUsageSummary(stage_latencies_seconds={self.name: round(elapsed, 6)})
        fp = stable_fingerprint(self.fingerprint())
        snapshot, cost_profile = build_baseline_snapshot(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            documents=documents,
            chunks=self.chunks,
            usage_summary=usage,
            wall_clock_seconds=elapsed,
            graph_reader=self.to_graph_reader(documents=documents),
            authoritative=True,
        )
        return BaselineExecutionResult(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            tier="tier0_floor",
            snapshot=snapshot,
            usage_summary=usage,
            cost_profile=cost_profile,
            empty_prediction_rate=empty_rate,
            schema_parse_failure_rate=0.0,
            total_units=total,
            empty_units=empty_chunks,
            parse_failure_units=0,
        )


class HeuristicClauseTripleFloor:
    """Tier-0 deterministic schema-guided clause/triple extraction floor.

    Renamed from legacy ``BaselineNaiveKG`` so benchmark reports never mistake
    deterministic schema-phrase matching for neural or LLM OpenIE. Extracts
    only via dynamically iterated ``schema.relation_types`` and
    ``schema.argument_relation_types`` with zero hardcoded domain regexes or
    gold node IDs.

    Parameters
    ----------
    schema : SchemaConfig or None, optional
        Active schema supplying candidate relation phrases.
    min_span_chars : int, default 2
        Minimum character length for extracted subject/object noun phrases.
    max_span_chars : int, default 60
        Maximum character length for extracted subject/object noun phrases.
    name : str, default "heuristic_clause_triple_floor"
        Baseline identifier.
    """

    def __init__(
        self,
        *,
        schema: SchemaConfig | None = None,
        min_span_chars: int = 2,
        max_span_chars: int = 60,
        name: str = "heuristic_clause_triple_floor",
    ) -> None:
        """Initialize the deterministic clause-matching Tier-0 floor."""
        self.schema = schema or DEFAULT_SCHEMA
        self.min_span_chars = max(1, int(min_span_chars))
        self.max_span_chars = max(self.min_span_chars, int(max_span_chars))
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable floor fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "min_span_chars": self.min_span_chars,
            "max_span_chars": self.max_span_chars,
        }

    def _extract_from_text(
        self, text: str, *, source_chunk_id: str | None = None
    ) -> tuple[list[L2Entity], list[L2Triple]]:
        """Extract deterministic clause triples matching injected ``SchemaConfig`` relations."""
        entities: dict[str, L2Entity] = {}
        triples: list[L2Triple] = []
        candidate_relations = list(self.schema.relation_types) + list(
            self.schema.argument_relation_types
        )
        default_label = (
            self.schema.node_types[0] if self.schema.node_types else "Concept"
        )

        for clause in _CLAUSE_SPLIT_RE.split(text):
            cleaned_clause = clause.strip()
            if not cleaned_clause:
                continue
            for rel in candidate_relations:
                rel_phrase = rel.lower().replace("_", " ")
                pattern = rf"\b{re.escape(rel_phrase)}(?:s|ed|ing)?\b"
                match = re.search(pattern, cleaned_clause, re.IGNORECASE)
                if match is None:
                    continue
                subj_raw = cleaned_clause[: match.start()].strip()
                obj_raw = cleaned_clause[match.end() :].strip()
                subj_cleaned = _LEADING_ARTICLE_RE.sub("", subj_raw).strip()
                obj_cleaned = _LEADING_ARTICLE_RE.sub("", obj_raw).strip()
                if not (
                    self.min_span_chars <= len(subj_cleaned) <= self.max_span_chars
                    and self.min_span_chars <= len(obj_cleaned) <= self.max_span_chars
                ):
                    continue
                s_id = _NON_ALNUM_RE.sub("_", subj_cleaned.lower()).strip("_")
                o_id = _NON_ALNUM_RE.sub("_", obj_cleaned.lower()).strip("_")
                if not s_id or not o_id or s_id == o_id:
                    continue
                if s_id not in entities:
                    entities[s_id] = L2Entity(
                        id=s_id,
                        name=subj_cleaned,
                        label=default_label,
                        source_chunk_ids=[source_chunk_id] if source_chunk_id else [],
                    )
                if o_id not in entities:
                    entities[o_id] = L2Entity(
                        id=o_id,
                        name=obj_cleaned,
                        label=default_label,
                        source_chunk_ids=[source_chunk_id] if source_chunk_id else [],
                    )
                triples.append(
                    L2Triple(
                        subject_id=s_id,
                        predicate=rel,
                        object_id=o_id,
                        confidence=0.85,
                        scope="local",
                        source_chunk_id=source_chunk_id,
                    )
                )
        return list(entities.values()), triples

    def extract_chunks(
        self,
        chunks: Sequence[L1Chunk],
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Run deterministic schema-phrase extraction across ``chunks``."""
        t0 = time.perf_counter()
        entities_by_id: dict[str, L2Entity] = {}
        triples: list[L2Triple] = []
        empty_units = 0

        for chunk in chunks:
            ents, trips = self._extract_from_text(chunk.text, source_chunk_id=chunk.id)
            if not ents and not trips:
                empty_units += 1
            for ent in ents:
                entities_by_id.setdefault(ent.id, ent)
            triples.extend(trips)

        elapsed = time.perf_counter() - t0
        total = len(chunks)
        empty_rate = float(empty_units) / float(total) if total > 0 else 1.0
        fp = stable_fingerprint(self.fingerprint())
        resolved_run_id = run_id or f"tier0-clause-{fp[:8]}"
        usage = RunUsageSummary(stage_latencies_seconds={self.name: round(elapsed, 6)})
        snapshot, cost_profile = build_baseline_snapshot(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            schema=self.schema,
            documents=documents,
            chunks=chunks,
            entities=list(entities_by_id.values()),
            local_triples=triples,
            usage_summary=usage,
            wall_clock_seconds=elapsed,
            authoritative=True,
        )
        return BaselineExecutionResult(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            tier="tier0_floor",
            snapshot=snapshot,
            usage_summary=usage,
            cost_profile=cost_profile,
            empty_prediction_rate=empty_rate,
            schema_parse_failure_rate=0.0,
            total_units=total,
            empty_units=empty_units,
            parse_failure_units=0,
        )


__all__ = [
    "BM25ChunkGraphReader",
    "HeuristicClauseTripleFloor",
    "LexicalBM25RetrievalFloor",
]
