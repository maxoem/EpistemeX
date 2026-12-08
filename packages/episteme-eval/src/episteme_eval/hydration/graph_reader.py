"""In-memory embedding-backed ``GraphReader`` for zero-pipeline snapshot retrieval."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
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
from episteme_contracts.protocols.models import EmbeddingModel
from episteme_contracts.protocols.query import GraphReader
from epistemetrics.core.similarity import cosine_similarity, cosine_similarity_matrix


class InMemoryEmbeddingGraphReader(GraphReader):
    """Read-only in-memory :class:`GraphReader` backed by ``epistemetrics.core.similarity``.

    Hydrated purely from projected L1–L4 domain contracts without importing
    ``episteme-pipeline`` or requiring a Neo4j connection. Supports dense cosine
    ``vector_search`` over chunks, canonical L2 entities, and L3 theory atoms.

    Parameters
    ----------
    documents : Iterable of L1Document, optional
        Hydrated Layer-1 documents.
    chunks : Iterable of L1Chunk, optional
        Hydrated Layer-1 chunks (with optional precomputed ``embedding`` vectors).
    entities : Iterable of L2Entity, optional
        Canonicalized Layer-2 entities.
    triples : Iterable of L2Triple, optional
        Canonicalized local and global Layer-2 triples.
    theory_atoms : Iterable of TheoryAtom, optional
        Canonicalized Layer-3 theory atoms.
    theory_relations : Iterable of TheoryRelation, optional
        Canonicalized Layer-3 theory relations.
    entity_envelopes : Mapping of str to list of str, optional
        Mapping from canonical entity ID to mention textual envelopes.
    entity_mentions : Mapping of str to list of dict, optional
        Mapping from canonical entity ID to mention metadata records.
    embedding_model : EmbeddingModel or None, optional
        Optional embedding model used to lazily embed entities, atoms, or
        unembedded chunks during ``vector_search``.
    """

    def __init__(
        self,
        *,
        documents: Iterable[L1Document] = (),
        chunks: Iterable[L1Chunk] = (),
        entities: Iterable[L2Entity] = (),
        triples: Iterable[L2Triple] = (),
        theory_atoms: Iterable[TheoryAtom] = (),
        theory_relations: Iterable[TheoryRelation] = (),
        entity_envelopes: Mapping[str, list[str]] | None = None,
        entity_mentions: Mapping[str, list[dict[str, Any]]] | None = None,
        embedding_model: EmbeddingModel | None = None,
    ) -> None:
        """Initialize the in-memory embedding-backed graph reader."""
        self._documents: dict[str, L1Document] = {doc.id: doc for doc in documents}
        self._chunks: dict[str, L1Chunk] = {chunk.id: chunk for chunk in chunks}
        self._entities: dict[str, L2Entity] = {ent.id: ent for ent in entities}
        self._triples: list[L2Triple] = list(triples)
        self._theory_atoms: dict[str, TheoryAtom] = {
            atom.id: atom for atom in theory_atoms
        }
        self._theory_relations: list[TheoryRelation] = list(theory_relations)
        self._entity_envelopes: dict[str, list[str]] = {
            eid: list(envs) for eid, envs in (entity_envelopes or {}).items()
        }
        for ent in self._entities.values():
            if ent.textual_envelope:
                bucket = self._entity_envelopes.setdefault(ent.id, [])
                if ent.textual_envelope not in bucket:
                    bucket.append(ent.textual_envelope)
        self._entity_mentions: dict[str, list[dict[str, Any]]] = {
            eid: list(recs) for eid, recs in (entity_mentions or {}).items()
        }
        self._embedding_model = embedding_model
        self._chunk_embedding_cache: dict[str, list[float]] = {
            chunk.id: list(chunk.embedding)
            for chunk in self._chunks.values()
            if chunk.embedding
        }
        self._entity_embedding_cache: dict[str, list[float]] = {}
        self._atom_embedding_cache: dict[str, list[float]] = {}

    @staticmethod
    def _entity_embedding_text(entity: L2Entity) -> str:
        """Format entity text used for lazy dense embedding."""
        context = entity.description or entity.textual_envelope or ""
        return f"{entity.name}: {context}" if context else entity.name

    async def _ensure_chunk_embeddings(self) -> None:
        """Lazily embed chunks lacking precomputed vectors when an embedding model is set."""
        if self._embedding_model is None:
            return
        missing_ids = [
            cid
            for cid in self._chunks
            if cid not in self._chunk_embedding_cache and self._chunks[cid].text
        ]
        if not missing_ids:
            return
        texts = [self._chunks[cid].text for cid in missing_ids]
        vectors = await self._embedding_model.aget_text_embedding_batch(texts)
        for cid, vec in zip(missing_ids, vectors, strict=True):
            self._chunk_embedding_cache[cid] = list(vec)

    async def _ensure_entity_embeddings(self) -> None:
        """Lazily embed canonical entities using ``self._embedding_model``."""
        if self._embedding_model is None:
            return
        missing_ids = [
            eid for eid in self._entities if eid not in self._entity_embedding_cache
        ]
        if not missing_ids:
            return
        texts = [
            self._entity_embedding_text(self._entities[eid]) for eid in missing_ids
        ]
        vectors = await self._embedding_model.aget_text_embedding_batch(texts)
        for eid, vec in zip(missing_ids, vectors, strict=True):
            self._entity_embedding_cache[eid] = list(vec)

    async def _ensure_atom_embeddings(self) -> None:
        """Lazily embed canonical theory atoms using ``self._embedding_model``."""
        if self._embedding_model is None:
            return
        missing_ids = [
            aid
            for aid in self._theory_atoms
            if aid not in self._atom_embedding_cache and self._theory_atoms[aid].text
        ]
        if not missing_ids:
            return
        texts = [self._theory_atoms[aid].text for aid in missing_ids]
        vectors = await self._embedding_model.aget_text_embedding_batch(texts)
        for aid, vec in zip(missing_ids, vectors, strict=True):
            self._atom_embedding_cache[aid] = list(vec)

    async def close(self) -> None:
        """Close reader resources (no-op for in-memory reader)."""
        return

    async def get_chunks(
        self,
        filters: dict[str, Any] | None = None,
        limit: int | None = None,
    ) -> list[L1Chunk]:
        """Return chunks ordered by ``(sequence_index, id)`` matching optional filters."""
        chunks = sorted(
            self._chunks.values(),
            key=lambda chunk: (chunk.sequence_index, chunk.id),
        )
        if filters:
            matched: list[L1Chunk] = []
            for chunk in chunks:
                chunk_dict = chunk.model_dump()
                ok = True
                for key, val in filters.items():
                    if key in chunk_dict and chunk_dict[key] != val:
                        ok = False
                        break
                    if key not in chunk_dict and chunk.metadata.get(key) != val:
                        ok = False
                        break
                if ok:
                    matched.append(chunk)
            chunks = matched
        if limit is not None:
            chunks = chunks[: max(0, limit)]
        return chunks

    async def get_entities(
        self,
        labels: list[str] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> list[L2Entity]:
        """Return canonical entities matching optional label and property filters."""
        entities = sorted(self._entities.values(), key=lambda ent: ent.id)
        if labels:
            allowed = set(labels)
            entities = [ent for ent in entities if ent.label in allowed]
        if filters:
            matched: list[L2Entity] = []
            for ent in entities:
                ent_dict = ent.model_dump()
                if all(ent_dict.get(key) == val for key, val in filters.items()):
                    matched.append(ent)
            entities = matched
        return entities

    async def get_all_entity_triples(self) -> list[L2Triple]:
        """Return all canonical local and global Layer-2 triples."""
        return list(self._triples)

    async def get_neighborhood(self, node_id: str, depth: int = 1) -> SubGraph:
        """Return a depth-limited structural neighborhood around ``node_id``."""
        frontier: set[str] = {node_id}
        atom = self._theory_atoms.get(node_id)
        if atom is not None and atom.entity_ids:
            frontier.update(atom.entity_ids)

        visited_nodes: set[str] = set(frontier)
        collected_triples: list[L2Triple] = []
        seen_keys: set[tuple[str, str, str, str]] = set()

        for _ in range(max(1, depth)):
            next_frontier: set[str] = set()
            for triple in self._triples:
                if triple.subject_id in frontier or triple.object_id in frontier:
                    tkey = (
                        triple.subject_id,
                        triple.predicate,
                        triple.object_id,
                        triple.scope,
                    )
                    if tkey not in seen_keys:
                        seen_keys.add(tkey)
                        collected_triples.append(triple)
                    if triple.subject_id not in visited_nodes:
                        next_frontier.add(triple.subject_id)
                    if triple.object_id not in visited_nodes:
                        next_frontier.add(triple.object_id)
            visited_nodes.update(next_frontier)
            frontier = next_frontier
            if not frontier:
                break

        nodes = [
            self._entities[nid]
            for nid in sorted(visited_nodes)
            if nid in self._entities
        ]
        return SubGraph(
            center_id=node_id,
            nodes=nodes,
            triples=collected_triples,
            depth=depth,
        )

    async def vector_search(
        self,
        embedding: list[float],
        top_k: int,
        node_label: str | None = None,
        run_id: str | None = None,
    ) -> list[SearchResult]:
        """Perform dense cosine search over chunks, entities, and theory atoms."""
        del run_id
        if top_k <= 0 or not embedding:
            return []

        label_norm = node_label.strip().lower() if node_label else None
        results: list[SearchResult] = []

        include_chunks = label_norm is None or label_norm in {"chunk", "l1chunk"}
        include_entities = (
            label_norm is None
            or label_norm
            in {
                "entity",
                "l2entity",
            }
            or any(ent.label.lower() == label_norm for ent in self._entities.values())
        )
        include_atoms = (
            label_norm is None
            or label_norm
            in {
                "theoryatom",
                "theory_atom",
                "atom",
            }
            or any(
                atom.component_type.lower() == label_norm
                for atom in self._theory_atoms.values()
            )
        )

        query_arr = np.asarray(embedding, dtype=np.float32)
        if (
            query_arr.ndim != 1
            or query_arr.size == 0
            or float(np.linalg.norm(query_arr)) <= 1e-12
        ):
            return []
        query_dim = int(query_arr.shape[0])

        def _batch_cosines(vecs: list[list[float]]) -> list[float]:
            """Compute vectorized cosine similarities guarding mismatched dimensions."""
            if not vecs:
                return []
            if all(len(v) == query_dim for v in vecs):
                mat = np.asarray(vecs, dtype=np.float32)
                norms = np.linalg.norm(mat, axis=1)
                sims = np.asarray(
                    cosine_similarity_matrix(query_arr, mat), dtype=np.float64
                )
                return [
                    float(sims[idx]) if norms[idx] > 1e-12 else 0.0
                    for idx in range(len(vecs))
                ]
            return [cosine_similarity(query_arr, v) for v in vecs]

        if include_chunks:
            await self._ensure_chunk_embeddings()
            chunk_items = list(self._chunk_embedding_cache.items())
            chunk_scores = _batch_cosines([vec for _, vec in chunk_items])
            for (chunk_id, _), score in zip(chunk_items, chunk_scores, strict=True):
                results.append(
                    SearchResult(
                        node_id=chunk_id,
                        score=score,
                        node_label="Chunk",
                        node_name=chunk_id,
                    )
                )

        if include_entities:
            await self._ensure_entity_embeddings()
            ent_items: list[tuple[str, L2Entity, list[float]]] = []
            for entity_id, vec in self._entity_embedding_cache.items():
                ent = self._entities[entity_id]
                if (
                    label_norm is not None
                    and label_norm not in {"entity", "l2entity"}
                    and ent.label.lower() != label_norm
                ):
                    continue
                ent_items.append((entity_id, ent, vec))
            ent_scores = _batch_cosines([vec for _, _, vec in ent_items])
            for (entity_id, ent, _), score in zip(ent_items, ent_scores, strict=True):
                results.append(
                    SearchResult(
                        node_id=entity_id,
                        score=score,
                        node_label=ent.label,
                        node_name=ent.name,
                    )
                )

        if include_atoms:
            await self._ensure_atom_embeddings()
            atom_items: list[tuple[str, TheoryAtom, list[float]]] = []
            for atom_id, vec in self._atom_embedding_cache.items():
                atom = self._theory_atoms[atom_id]
                if (
                    label_norm is not None
                    and label_norm not in {"theoryatom", "theory_atom", "atom"}
                    and atom.component_type.lower() != label_norm
                ):
                    continue
                atom_items.append((atom_id, atom, vec))
            atom_scores = _batch_cosines([vec for _, _, vec in atom_items])
            for (atom_id, atom, _), score in zip(atom_items, atom_scores, strict=True):
                results.append(
                    SearchResult(
                        node_id=atom_id,
                        score=score,
                        node_label=atom.component_type,
                        node_name=atom.text[:80] if atom.text else atom_id,
                    )
                )

        results.sort(key=lambda item: (-item.score, item.node_id))
        return results[:top_k]

    async def get_theory_atoms(self) -> list[TheoryAtom]:
        """Return all canonical :class:`TheoryAtom` nodes."""
        return sorted(self._theory_atoms.values(), key=lambda atom: atom.id)

    async def get_all_theory_relations(self) -> list[TheoryRelation]:
        """Return all canonical :class:`TheoryRelation` edges."""
        return list(self._theory_relations)

    async def find_entities_by_name(
        self, name: str, label: str | None = None
    ) -> list[L2Entity]:
        """Find canonical entities matching ``name`` (case-insensitive exact then substring)."""
        query = name.strip().lower()
        if not query:
            return []
        exact: list[L2Entity] = []
        partial: list[L2Entity] = []
        for ent in self._entities.values():
            if label and ent.label != label:
                continue
            cand = ent.name.strip().lower()
            if cand == query:
                exact.append(ent)
            elif query in cand or cand in query:
                partial.append(ent)
        exact.sort(key=lambda ent: (-(ent.confidence or 0.0), ent.id))
        partial.sort(key=lambda ent: (-(ent.confidence or 0.0), ent.id))
        return [*exact, *partial]

    async def get_entity_envelopes(self, entity_id: str) -> list[str]:
        """Return stored mention textual envelopes for ``entity_id``."""
        envelopes = list(self._entity_envelopes.get(entity_id, []))
        if not envelopes:
            ent = self._entities.get(entity_id)
            if ent is not None and ent.textual_envelope:
                envelopes.append(ent.textual_envelope)
        return envelopes

    async def get_chunk_entities(self, chunk_id: str) -> list[L2Entity]:
        """Return canonical entities grounded in ``chunk_id``."""
        matched: list[L2Entity] = []
        for ent in self._entities.values():
            if chunk_id in ent.source_chunk_ids:
                matched.append(ent)
                continue
            mentions = self._entity_mentions.get(ent.id, [])
            if any(rec.get("chunk_id") == chunk_id for rec in mentions):
                matched.append(ent)
        matched.sort(key=lambda ent: ent.id)
        return matched


__all__ = ["InMemoryEmbeddingGraphReader"]
