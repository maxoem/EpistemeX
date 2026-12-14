"""Bidirectional codecs translating between domain contracts and pipeline artifact payloads.

Delegates all field-mapping logic to the canonical codecs in
:mod:`episteme_contracts.artifact_codecs`, binding ``payload_cls`` to the
corresponding polymorphic ``*Artifact`` payload subclasses.
"""

from __future__ import annotations

from typing import ClassVar, cast

from episteme_contracts.artifact_codecs import (
    ArtifactCodec,
)
from episteme_contracts.artifact_codecs import (
    ChunkCodec as _BaseChunkCodec,
)
from episteme_contracts.artifact_codecs import (
    DocumentCodec as _BaseDocumentCodec,
)
from episteme_contracts.artifact_codecs import (
    EpistemicDeficitCodec as _BaseEpistemicDeficitCodec,
)
from episteme_contracts.artifact_codecs import (
    GlobalRelationCodec as _BaseGlobalRelationCodec,
)
from episteme_contracts.artifact_codecs import (
    LinkedEntityCodec as _BaseLinkedEntityCodec,
)
from episteme_contracts.artifact_codecs import (
    LocalRelationCodec as _BaseLocalRelationCodec,
)
from episteme_contracts.artifact_codecs import (
    TheoryAtomCodec as _BaseTheoryAtomCodec,
)
from episteme_contracts.artifact_codecs import (
    TheoryRelationCodec as _BaseTheoryRelationCodec,
)
from episteme_contracts.artifact_codecs import (
    TripleCodec as _BaseTripleCodec,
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

from episteme_pipeline.artifacts.models import (
    ChunkArtifact,
    DocumentArtifact,
    EpistemicDeficitArtifact,
    GlobalRelationArtifact,
    LinkedEntityArtifact,
    LocalRelationArtifact,
    TheoryAtomArtifact,
    TheoryRelationArtifact,
)


class DocumentCodec(_BaseDocumentCodec):
    """Bidirectional codec for ``L1Document`` and ``DocumentArtifact``."""

    payload_cls: ClassVar[type[DocumentArtifact]] = DocumentArtifact

    @classmethod
    def to_payload(cls, domain_obj: L1Document) -> DocumentArtifact:
        """Serialize an ``L1Document`` into ``DocumentArtifact``."""
        return cast(DocumentArtifact, super().to_payload(domain_obj))


class ChunkCodec(_BaseChunkCodec):
    """Bidirectional codec for ``L1Chunk`` and ``ChunkArtifact``."""

    payload_cls: ClassVar[type[ChunkArtifact]] = ChunkArtifact

    @classmethod
    def to_payload(cls, domain_obj: L1Chunk) -> ChunkArtifact:
        """Serialize an ``L1Chunk`` into ``ChunkArtifact``."""
        return cast(ChunkArtifact, super().to_payload(domain_obj))


class LinkedEntityCodec(_BaseLinkedEntityCodec):
    """Bidirectional codec for ``L2Entity`` and ``LinkedEntityArtifact``."""

    payload_cls: ClassVar[type[LinkedEntityArtifact]] = LinkedEntityArtifact

    @classmethod
    def to_payload(cls, domain_obj: L2Entity) -> LinkedEntityArtifact:
        """Serialize an ``L2Entity`` into ``LinkedEntityArtifact``."""
        return cast(LinkedEntityArtifact, super().to_payload(domain_obj))


class LocalRelationCodec(_BaseLocalRelationCodec):
    """Bidirectional codec for local ``L2Triple`` and ``LocalRelationArtifact``."""

    payload_cls: ClassVar[type[LocalRelationArtifact]] = LocalRelationArtifact

    @classmethod
    def to_payload(cls, domain_obj: L2Triple) -> LocalRelationArtifact:
        """Serialize a local ``L2Triple`` into ``LocalRelationArtifact``."""
        return cast(LocalRelationArtifact, super().to_payload(domain_obj))


class GlobalRelationCodec(_BaseGlobalRelationCodec):
    """Bidirectional codec for global ``L2Triple`` and ``GlobalRelationArtifact``."""

    payload_cls: ClassVar[type[GlobalRelationArtifact]] = GlobalRelationArtifact

    @classmethod
    def to_payload(cls, domain_obj: L2Triple) -> GlobalRelationArtifact:
        """Serialize a global ``L2Triple`` into ``GlobalRelationArtifact``."""
        return cast(GlobalRelationArtifact, super().to_payload(domain_obj))


class TripleCodec(_BaseTripleCodec):
    """Unified bidirectional codec for ``L2Triple`` dispatching by scope."""

    local_codec: ClassVar[type[LocalRelationCodec]] = LocalRelationCodec
    global_codec: ClassVar[type[GlobalRelationCodec]] = GlobalRelationCodec

    @classmethod
    def to_payload(
        cls, domain_obj: L2Triple
    ) -> LocalRelationArtifact | GlobalRelationArtifact:
        """Serialize an ``L2Triple`` into its scoped pipeline artifact payload."""
        return cast(
            LocalRelationArtifact | GlobalRelationArtifact,
            super().to_payload(domain_obj),
        )


class TheoryAtomCodec(_BaseTheoryAtomCodec):
    """Bidirectional codec for ``TheoryAtom`` and ``TheoryAtomArtifact``."""

    payload_cls: ClassVar[type[TheoryAtomArtifact]] = TheoryAtomArtifact

    @classmethod
    def to_payload(cls, domain_obj: TheoryAtom) -> TheoryAtomArtifact:
        """Serialize a ``TheoryAtom`` into ``TheoryAtomArtifact``."""
        return cast(TheoryAtomArtifact, super().to_payload(domain_obj))


class TheoryRelationCodec(_BaseTheoryRelationCodec):
    """Bidirectional codec for ``TheoryRelation`` and ``TheoryRelationArtifact``."""

    payload_cls: ClassVar[type[TheoryRelationArtifact]] = TheoryRelationArtifact

    @classmethod
    def to_payload(cls, domain_obj: TheoryRelation) -> TheoryRelationArtifact:
        """Serialize a ``TheoryRelation`` into ``TheoryRelationArtifact``."""
        return cast(TheoryRelationArtifact, super().to_payload(domain_obj))


class EpistemicDeficitCodec(_BaseEpistemicDeficitCodec):
    """Bidirectional codec for ``EpistemicDeficit`` and ``EpistemicDeficitArtifact``."""

    payload_cls: ClassVar[type[EpistemicDeficitArtifact]] = EpistemicDeficitArtifact

    @classmethod
    def to_payload(cls, domain_obj: EpistemicDeficit) -> EpistemicDeficitArtifact:
        """Serialize an ``EpistemicDeficit`` into ``EpistemicDeficitArtifact``."""
        return cast(EpistemicDeficitArtifact, super().to_payload(domain_obj))


__all__ = [
    "ArtifactCodec",
    "ChunkCodec",
    "DocumentCodec",
    "EpistemicDeficitCodec",
    "GlobalRelationCodec",
    "LinkedEntityCodec",
    "LocalRelationCodec",
    "TheoryAtomCodec",
    "TheoryRelationCodec",
    "TripleCodec",
]
