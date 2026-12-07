"""Run-scoped artifact models for the Episteme pipeline.

Each concrete ``*Artifact`` class inherits its pure Pydantic payload schema from
:mod:`episteme_contracts.artifact_payloads` and adds polymorphic graph
projection methods (:meth:`project_to_graph`, :meth:`collect_for_projection`)
and domain hydration (:meth:`to_domain`) for ``episteme-pipeline``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, TypeVar

from episteme_contracts.artifact_payloads import (
    CanonicalizationPayload,
    ChunkPayload,
    DocumentPayload,
    EntityMentionPayload,
    EpistemicDeficitPayload,
    FusionDecisionPayload,
    GlobalRelationPayload,
    LinkedEntityPayload,
    LocalRelationPayload,
    TheoreticalEnrichmentPayload,
    TheoryAtomPayload,
    TheoryRelationPayload,
)
from episteme_contracts.artifacts import (
    ArtifactEnvelope,
    ArtifactKind,
    ArtifactProvenance,
    ArtifactRef,
    MentionId,
    utc_now,
)
from episteme_contracts.domain import (
    EpistemicDeficit,
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.schema import StructuralRelationType
from pydantic import BaseModel

if TYPE_CHECKING:
    from episteme_pipeline.protocols.graph_projection import (
        ProjectionBatchAccumulator,
    )
    from episteme_pipeline.protocols.graph_store import ProjectionGraph

DomainT = TypeVar("DomainT")


class BaseArtifactPayload(BaseModel, ABC):
    """Abstract base interface for all run-scoped artifact payloads.

    Enforces polymorphic graph projection (both single-envelope and batched
    collection accumulation) so callers never need procedural ``isinstance``
    dispatch chains over concrete payload classes.
    """

    @abstractmethod
    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this payload directly into ``graph_store``."""
        ...

    @abstractmethod
    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this payload into a topological ``ProjectionBatchAccumulator``."""
        ...


class DomainObjectPayload[DomainT](BaseArtifactPayload, ABC):
    """Abstract interface for artifact payloads backed by a domain contract ``DomainT``."""

    @abstractmethod
    def to_domain(self) -> DomainT:
        """Hydrate this artifact payload into its corresponding domain model."""
        ...


class DocumentArtifact(DocumentPayload, DomainObjectPayload[L1Document]):
    """Run-scoped document artifact payload with graph projection support."""

    def to_domain(self) -> L1Document:
        """Hydrate into an :class:`L1Document` via :class:`DocumentCodec`."""
        from episteme_pipeline.artifacts.codecs import DocumentCodec

        return DocumentCodec.to_domain(self)

    def to_node_properties(self) -> dict[str, Any]:
        """Build target graph node properties for this document."""
        props: dict[str, Any] = {
            "title": self.title,
            "source_path": self.source_path,
        }
        if self.chapter_count is not None:
            props["chapter_count"] = self.chapter_count
        if self.chunk_count is not None:
            props["chunk_count"] = self.chunk_count
        if self.structural_anchor is not None:
            anchor = self.structural_anchor
            if anchor.toc_structure:
                props["toc_structure"] = (
                    "\n".join(anchor.toc_structure)
                    if isinstance(anchor.toc_structure, list)
                    else str(anchor.toc_structure)
                )
            if anchor.document_summary:
                props["document_summary"] = anchor.document_summary
            if anchor.global_thesis:
                props["global_thesis"] = anchor.global_thesis
        if self.metadata:
            props.update(self.metadata)
        return props

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this document node into ``graph_store``."""
        await graph_store.upsert_node(
            label="Document",
            node_id=self.document_id,
            properties=self.to_node_properties(),
        )

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this document payload into ``batch``."""
        batch.add_document(self)


class ChunkArtifact(ChunkPayload, DomainObjectPayload[L1Chunk]):
    """Run-scoped chunk artifact payload with graph projection support."""

    def to_domain(self) -> L1Chunk:
        """Hydrate into an :class:`L1Chunk` via :class:`ChunkCodec`."""
        from episteme_pipeline.artifacts.codecs import ChunkCodec

        return ChunkCodec.to_domain(self)

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this chunk into ``graph_store``."""
        await graph_store.upsert_chunk(self.to_domain())

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this chunk into ``batch``."""
        batch.add_chunk(self.to_domain())


class EntityMentionArtifact(EntityMentionPayload, BaseArtifactPayload):
    """Run-scoped entity mention payload with graph projection support."""

    def to_relation_spec(self) -> dict[str, Any]:
        """Build the ``EXTRACTED_FROM`` edge specification for this mention."""
        parsed_entity_id, _ = MentionId.parse(self.mention_id)
        resolved_entity_id = self.entity_id or parsed_entity_id or self.mention_id
        props: dict[str, Any] = {
            "entity_type": self.entity_type,
            "surface_form": self.surface_form,
        }
        if self.textual_envelope:
            props["textual_envelope"] = self.textual_envelope
        if self.confidence is not None:
            props["confidence"] = self.confidence
        return {
            "from_id": resolved_entity_id,
            "relation_type": StructuralRelationType.EXTRACTED_FROM.value,
            "to_id": self.chunk_id,
            "properties": props,
        }

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this mention as an ``EXTRACTED_FROM`` relation, or prune if retired."""
        parsed_entity_id, _ = MentionId.parse(self.mention_id)
        resolved_entity_id = self.entity_id or parsed_entity_id or self.mention_id
        if self.is_retired:
            await graph_store.prune_retired_mentions(
                [(resolved_entity_id, self.chunk_id)]
            )
            return
        rel_spec = self.to_relation_spec()
        await graph_store.upsert_relation(
            rel_spec["from_id"],
            rel_spec["relation_type"],
            rel_spec["to_id"],
            rel_spec["properties"],
        )

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this mention's ``EXTRACTED_FROM`` relation or retirement into ``batch``."""
        if self.is_retired:
            parsed_entity_id, _ = MentionId.parse(self.mention_id)
            resolved_entity_id = self.entity_id or parsed_entity_id or self.mention_id
            batch.add_retired_mention(resolved_entity_id, self.chunk_id)
            return
        batch.add_relation(self.to_relation_spec())


class LinkedEntityArtifact(LinkedEntityPayload, DomainObjectPayload[L2Entity]):
    """Run-scoped linked entity artifact payload with graph projection support."""

    def to_domain(self) -> L2Entity:
        """Hydrate into an :class:`L2Entity` via :class:`LinkedEntityCodec`."""
        from episteme_pipeline.artifacts.codecs import LinkedEntityCodec

        return LinkedEntityCodec.to_domain(self)

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this entity into ``graph_store``, or prune if retired."""
        if self.is_retired:
            await graph_store.prune_retired_entities([self.entity_id])
            return
        await graph_store.upsert_entity(self.to_domain())

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this entity or retirement pruning into ``batch``."""
        if self.is_retired:
            batch.add_retired_entity(self.entity_id)
            return
        batch.add_entity(self.to_domain())


class LocalRelationArtifact(LocalRelationPayload, DomainObjectPayload[L2Triple]):
    """Run-scoped local relation artifact payload with graph projection support."""

    def to_domain(self) -> L2Triple:
        """Hydrate into a local :class:`L2Triple` via :class:`LocalRelationCodec`."""
        from episteme_pipeline.artifacts.codecs import LocalRelationCodec

        return LocalRelationCodec.to_domain(self)

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this local triple into ``graph_store``."""
        await graph_store.upsert_triple(self.to_domain())

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this local triple into ``batch``."""
        batch.add_triple(self.to_domain())


class GlobalRelationArtifact(GlobalRelationPayload, DomainObjectPayload[L2Triple]):
    """Run-scoped global relation artifact payload with graph projection support."""

    def to_domain(self) -> L2Triple:
        """Hydrate into a global :class:`L2Triple` via :class:`GlobalRelationCodec`."""
        from episteme_pipeline.artifacts.codecs import GlobalRelationCodec

        return GlobalRelationCodec.to_domain(self)

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this global triple into ``graph_store``."""
        await graph_store.upsert_triple(self.to_domain())

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this global triple into ``batch``."""
        batch.add_triple(self.to_domain())


class FusionDecisionArtifact(FusionDecisionPayload, BaseArtifactPayload):
    """Run-scoped fusion decision audit payload."""

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """No-op direct projection for fusion decision audit records."""
        return

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """No-op batch projection for fusion decision audit records."""
        return


class CanonicalizationArtifact(CanonicalizationPayload, BaseArtifactPayload):
    """Run-scoped canonicalization cluster payload projecting ``SAME_AS`` links."""

    def to_relation_specs(self) -> list[dict[str, Any]]:
        """Build ``SAME_AS`` edge specifications for all non-canonical alias IDs."""
        return [
            {
                "from_id": original_id,
                "relation_type": StructuralRelationType.SAME_AS.value,
                "to_id": self.canonical_id,
                "properties": {
                    "confidence": 1.0,
                    "source": "phase3b_consolidation",
                },
            }
            for original_id in self.original_artifact_ids
            if original_id != self.canonical_id
        ]

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project ``SAME_AS`` relations into ``graph_store``."""
        for spec in self.to_relation_specs():
            await graph_store.upsert_relation(
                spec["from_id"],
                spec["relation_type"],
                spec["to_id"],
                spec["properties"],
            )

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register ``SAME_AS`` relations into ``batch``."""
        for spec in self.to_relation_specs():
            batch.add_relation(spec)


class TheoryAtomArtifact(TheoryAtomPayload, DomainObjectPayload[TheoryAtom]):
    """Artifact payload capturing a Layer 3 TheoryAtom with Stratified Epistemic State Tuple."""

    def to_domain(self) -> TheoryAtom:
        """Hydrate into a :class:`TheoryAtom` via :class:`TheoryAtomCodec`."""
        from episteme_pipeline.artifacts.codecs import TheoryAtomCodec

        return TheoryAtomCodec.to_domain(self)

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this theory atom into ``graph_store``."""
        await graph_store.upsert_argument_component(self.to_domain())

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this theory atom into ``batch``."""
        batch.add_theory_atom(self.to_domain())


class TheoryRelationArtifact(
    TheoryRelationPayload, DomainObjectPayload[TheoryRelation]
):
    """Artifact payload capturing a dialectical TheoryRelation."""

    def to_domain(self) -> TheoryRelation:
        """Hydrate into a :class:`TheoryRelation` via :class:`TheoryRelationCodec`."""
        from episteme_pipeline.artifacts.codecs import TheoryRelationCodec

        return TheoryRelationCodec.to_domain(self)

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """Project this theory relation into ``graph_store``."""
        await graph_store.upsert_theory_relation(self.to_domain())

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this theory relation into ``batch``."""
        batch.add_theory_relation(self.to_domain())


TheoryInferenceArtifact = TheoryRelationArtifact


class TheoreticalEnrichmentArtifact(TheoreticalEnrichmentPayload, BaseArtifactPayload):
    """Artifact payload capturing theoretical enrichment and tenability outputs."""

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """No-op direct single-envelope projection for enrichment summaries."""
        return

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """Register this theoretical enrichment payload into ``batch``."""
        batch.add_enrichment(self)


class EpistemicDeficitArtifact(
    EpistemicDeficitPayload, DomainObjectPayload[EpistemicDeficit]
):
    """Artifact payload capturing a top-down epistemic deficit signal (ISSUE-053)."""

    def to_domain(self) -> EpistemicDeficit:
        """Hydrate into an :class:`EpistemicDeficit` via :class:`EpistemicDeficitCodec`."""
        from episteme_pipeline.artifacts.codecs import EpistemicDeficitCodec

        return EpistemicDeficitCodec.to_domain(self)

    async def project_to_graph(self, graph_store: ProjectionGraph) -> None:
        """No-op direct projection for epistemic deficit audit payloads."""
        return

    def collect_for_projection(self, batch: ProjectionBatchAccumulator) -> None:
        """No-op batch projection for epistemic deficit audit payloads."""
        return


ArtifactPayload = (
    DocumentArtifact
    | ChunkArtifact
    | EntityMentionArtifact
    | LinkedEntityArtifact
    | LocalRelationArtifact
    | GlobalRelationArtifact
    | TheoryAtomArtifact
    | TheoryRelationArtifact
    | FusionDecisionArtifact
    | CanonicalizationArtifact
    | TheoreticalEnrichmentArtifact
    | EpistemicDeficitArtifact
)

ArtifactPayloadT = TypeVar("ArtifactPayloadT", bound=ArtifactPayload)

PipelineArtifactEnvelope = ArtifactEnvelope[ArtifactPayload]

__all__ = [
    "ArtifactEnvelope",
    "ArtifactKind",
    "ArtifactPayload",
    "ArtifactPayloadT",
    "ArtifactProvenance",
    "ArtifactRef",
    "BaseArtifactPayload",
    "CanonicalizationArtifact",
    "ChunkArtifact",
    "DocumentArtifact",
    "DomainObjectPayload",
    "EntityMentionArtifact",
    "EpistemicDeficitArtifact",
    "FusionDecisionArtifact",
    "GlobalRelationArtifact",
    "LinkedEntityArtifact",
    "LocalRelationArtifact",
    "MentionId",
    "PipelineArtifactEnvelope",
    "TheoreticalEnrichmentArtifact",
    "TheoryAtomArtifact",
    "TheoryInferenceArtifact",
    "TheoryRelationArtifact",
    "utc_now",
]
