"""Read-only graph and Layer-3 theory subgraph query protocol contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Protocol, runtime_checkable

from episteme_contracts.domain import (
    L1Chunk,
    L2Entity,
    L2Triple,
    SearchResult,
    SubGraph,
    TheoryAtom,
    TheoryRelation,
)


class GraphHandle(ABC):
    """Lifecycle surface shared by every graph-backed handle.

    Each handle owns a driver and a connection pool; leaking one keeps the event
    loop alive at shutdown. ``close()`` was previously an undeclared
    implementation detail that callers relied on anyway (F-11).
    """

    @abstractmethod
    async def close(self) -> None: ...


class GraphReader(GraphHandle, ABC):
    """Read surface for graph-backed pipeline components."""

    @abstractmethod
    async def get_chunks(
        self, filters: dict[str, Any] | None = None, limit: int | None = None
    ) -> list[L1Chunk]: ...

    @abstractmethod
    async def get_entities(
        self,
        labels: list[str] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> list[L2Entity]: ...

    @abstractmethod
    async def get_all_entity_triples(self) -> list[L2Triple]: ...

    @abstractmethod
    async def get_neighborhood(self, node_id: str, depth: int = 1) -> SubGraph:
        """Return a depth-limited structural neighborhood around a node.

        Parameters
        ----------
        node_id
            Identifier of the center node whose local graph context should be
            retrieved.
        depth
            Maximum hop distance from ``node_id`` to include in the returned
            neighborhood.

        Returns
        -------
        SubGraph
            Serializable neighborhood snapshot centered on ``node_id``. The
            result must expose the center identifier, neighboring nodes,
            directed relations, and the requested depth without leaking
            backend-specific driver objects.

        Notes
        -----
        This method defines a pipeline contract, not a storage-engine detail.
        Implementations may use Neo4j, in-memory fixtures, or other backends,
        but consumers should only rely on the ``SubGraph`` semantics.
        """
        ...

    @abstractmethod
    async def vector_search(
        self,
        embedding: list[float],
        top_k: int,
        node_label: str | None = None,
        run_id: str | None = None,
    ) -> list[SearchResult]: ...

    @abstractmethod
    async def get_theory_atoms(self) -> list[TheoryAtom]: ...

    @abstractmethod
    async def get_all_theory_relations(self) -> list[TheoryRelation]: ...

    @abstractmethod
    async def find_entities_by_name(
        self, name: str, label: str | None = None
    ) -> list[L2Entity]: ...

    @abstractmethod
    async def get_entity_envelopes(self, entity_id: str) -> list[str]:
        """Return the stored textual envelopes for ``entity_id``.

        An envelope is the sentence-level context a mention was extracted from.
        Phase 4 maturation needs these to synthesise an entity description, and
        used to guard the call with ``hasattr`` because the contract did not
        declare it. Implementations with no envelope storage return an
        empty list.
        """
        ...

    @abstractmethod
    async def get_chunk_entities(self, chunk_id: str) -> list[L2Entity]:
        """Return all entities extracted from a specific chunk."""
        ...


@runtime_checkable
class TheorySubgraphQuery(Protocol):
    """Read-only L3 query interface decoupling algorithms from artifact storage.

    Implemented by ``EpistemicStateView`` during batch runs in ``episteme-pipeline``
    and by live session snapshots in ``episteme-studio`` or extension plugins.
    """

    def poset_ancestors(self, atom_ids: tuple[str, ...]) -> list[TheoryAtom]:
        """Return root ``T_0`` and intermediate specialization ancestors for ``atom_ids``."""
        ...

    def k_hop_cone(
        self,
        atom_ids: tuple[str, ...],
        *,
        perspective: str,
        depth: int = 2,
    ) -> tuple[list[TheoryAtom], list[TheoryRelation], tuple[str, ...]]:
        """Return perspective-filtered atoms, relations, and excluded suppositional IDs."""
        ...

    def contrastive_anchors(
        self,
        entity_ids: tuple[str, ...],
        *,
        perspective: str,
    ) -> list[TheoryAtom]:
        """Return polarity-opposed asserted atoms sharing canonical ``L2Entity`` referents."""
        ...
