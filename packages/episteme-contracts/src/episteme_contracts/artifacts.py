"""Pure, backend-agnostic artifact envelope, provenance, and identifier schemas."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import BaseModel, Field, model_validator


def utc_now() -> datetime:
    """Return the current UTC timestamp.

    Returns
    -------
    datetime
        Timezone-aware UTC timestamp.
    """
    return datetime.now(UTC)


class MentionId:
    """Structured identifier helper for L2 entity mentions within L1 chunks.

    Canonical wire format is ``mention::<entity_id>::<chunk_id>`` (or
    ``mention::<chunk_id>`` when no entity ID is bound), optionally prefixed with
    ``artifact::`` in artifact envelopes.
    """

    PREFIX: ClassVar[str] = "mention"
    ARTIFACT_PREFIX: ClassVar[str] = "artifact::"
    SEPARATOR: ClassVar[str] = "::"

    @classmethod
    def format(cls, entity_id: str, chunk_id: str | None = None) -> str:
        """Build a canonical mention identifier from entity and chunk IDs.

        Parameters
        ----------
        entity_id : str
            Canonical or raw entity identifier.
        chunk_id : str or None, optional
            Source chunk identifier, by default None.

        Returns
        -------
        str
            Formatted mention identifier string.
        """
        if chunk_id:
            return f"{cls.PREFIX}{cls.SEPARATOR}{entity_id}{cls.SEPARATOR}{chunk_id}"
        return f"{cls.PREFIX}{cls.SEPARATOR}{entity_id}"

    @classmethod
    def parse(cls, raw_id: str) -> tuple[str, str | None]:
        """Parse a canonical or artifact-prefixed mention identifier.

        Parameters
        ----------
        raw_id : str
            Raw mention identifier string.

        Returns
        -------
        tuple of (str, str or None)
            ``(entity_id, chunk_id)`` pair extracted from ``raw_id``. If the
            format does not match ``mention::...``, returns ``(stripped_id, None)``.
        """
        stripped = raw_id.removeprefix(cls.ARTIFACT_PREFIX)
        parts = stripped.split(cls.SEPARATOR)
        if len(parts) == 3 and parts[0] == cls.PREFIX:
            return parts[1], (parts[2] or None)
        if len(parts) == 2 and parts[0] == cls.PREFIX:
            return "", (parts[1] or None)
        return stripped, None


class ArtifactKind(StrEnum):
    """Canonical taxonomy of run-scoped artifact types emitted by pipeline stages."""

    DOCUMENT = "document"
    CHUNK = "chunk"
    ENTITY_MENTION = "entity_mention"
    LINKED_ENTITY = "linked_entity"
    LOCAL_RELATION = "local_relation"
    GLOBAL_RELATION = "global_relation"
    THEORY_ATOM = "theory_atom"
    THEORY_RELATION = "theory_relation"
    FUSION_DECISION = "fusion_decision"
    CANONICALIZATION = "canonicalization"
    THEORETICAL_ENRICHMENT = "theoretical_enrichment"
    EPISTEMIC_DEFICIT = "epistemic_deficit"


class ArtifactRef(BaseModel):
    """Lightweight reference identifying a persisted artifact envelope."""

    artifact_id: str
    kind: ArtifactKind
    run_id: str
    phase_name: str


class ArtifactProvenance(BaseModel):
    """Provenance and refinement lineage metadata attached to an artifact envelope.

    Parameters
    ----------
    source_path : str or None, optional
        Source document path on disk, by default None.
    source_document_id : str or None, optional
        Originating L1 document identifier, by default None.
    source_chunk_id : str or None, optional
        Originating L1 chunk identifier, by default None.
    upstream_artifact_ids : list of str, optional
        Artifact IDs consumed to produce this artifact.
    notes : dict of str to str, optional
        Freeform provenance key-value notes.
    refinement_pass : int, default 0
        Hermeneutic refinement iteration number that produced this artifact
        (``0`` for initial forward construction).
    deficit_id : str or None, optional
        Identifier of the :class:`EpistemicDeficit` that triggered localized
        refinement for this artifact, if any.
    """

    source_path: str | None = None
    source_document_id: str | None = None
    source_chunk_id: str | None = None
    upstream_artifact_ids: list[str] = Field(default_factory=list)
    notes: dict[str, str] = Field(default_factory=dict)
    refinement_pass: int = Field(default=0, ge=0)
    deficit_id: str | None = None


class ArtifactEnvelope[PayloadT = Any](BaseModel):
    """Immutable run-scoped wrapper carrying an artifact payload and its lineage metadata.

    Attributes
    ----------
    artifact_id : str
        Unique artifact identifier within the run.
    identity_key : str or None, optional
        Canonical deduplication identity key; defaults to ``artifact_id``.
    kind : ArtifactKind
        Artifact taxonomy kind.
    run_id : str
        Run identifier that produced this envelope.
    phase_name : str
        Display name of the producing phase or stage.
    method : str
        Method or component name that emitted the artifact.
    method_version : str, default "v1"
        Method version tag.
    config_fingerprint : str or None, optional
        Configuration hash active at emission time.
    dependency_fingerprint : str or None, optional
        Dependency/lineage hash active at emission time.
    created_at : datetime
        UTC creation timestamp.
    provenance : ArtifactProvenance
        Lineage metadata linking source documents, chunks, and upstream artifacts.
    payload : PayloadT
        Typed artifact payload (or JSON-compatible dictionary in pure read contexts).
    metadata : dict of str to Any, optional
        Freeform envelope metadata.
    """

    artifact_id: str
    identity_key: str | None = None
    kind: ArtifactKind
    run_id: str
    phase_name: str
    method: str
    method_version: str = "v1"
    config_fingerprint: str | None = None
    dependency_fingerprint: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    provenance: ArtifactProvenance = Field(default_factory=ArtifactProvenance)
    payload: PayloadT
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def populate_identity_key(self) -> ArtifactEnvelope[PayloadT]:
        """Default ``identity_key`` to ``artifact_id`` when omitted.

        Returns
        -------
        ArtifactEnvelope
            Validated envelope instance.
        """
        if self.identity_key is None:
            self.identity_key = self.artifact_id
        return self

    def ref(self) -> ArtifactRef:
        """Create a compact :class:`ArtifactRef` pointing to this envelope.

        Returns
        -------
        ArtifactRef
            Lightweight artifact reference.
        """
        return ArtifactRef(
            artifact_id=self.artifact_id,
            kind=self.kind,
            run_id=self.run_id,
            phase_name=self.phase_name,
        )
