"""Pure read-only artifact payload DTOs shared across contracts, runtime, eval, and Studio.

These payload schemas define the serialized structure stored inside
:class:`~episteme_contracts.artifacts.ArtifactEnvelope` envelopes without any
graph-database projection methods or filesystem I/O.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from episteme_contracts.artifacts import ArtifactEnvelope, ArtifactKind, utc_now
from episteme_contracts.domain import (
    EntityConception,
    EpistemicDeficitKind,
    GlobalStructuralAnchor,
    Measurement,
    TenabilityResult,
    TextAnchor,
)
from episteme_contracts.schema import IntensionalModeLiteral


class DocumentPayload(BaseModel):
    """Pure artifact payload representing an ingested L1 document."""

    document_id: str
    title: str
    source_path: str
    chapter_count: int | None = None
    chunk_count: int | None = None
    structural_anchor: GlobalStructuralAnchor | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    ingested_at: datetime = Field(default_factory=utc_now)


class ChunkPayload(BaseModel):
    """Pure artifact payload representing a chunked L1 text span."""

    chunk_id: str
    document_id: str
    text: str
    sequence_index: int
    chapter_id: str | None = None
    token_count: int
    embedding: list[float] | None = None
    text_anchor: TextAnchor | None = None
    chunk_metadata: dict[str, Any] = Field(default_factory=dict)


class EntityMentionPayload(BaseModel):
    """Pure artifact payload representing a raw entity mention within an L1 chunk."""

    mention_id: str
    chunk_id: str
    surface_form: str
    entity_type: str
    entity_id: str | None = None
    textual_envelope: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    confidence: float | None = None
    is_retired: bool = False


class LinkedEntityPayload(BaseModel):
    """Pure artifact payload representing a linked/matured Layer-2 entity."""

    entity_id: str
    canonical_name: str
    entity_type: str
    mention_ids: list[str] = Field(default_factory=list)
    source_chunk_ids: list[str] = Field(default_factory=list)
    description: str | None = None
    textual_envelope: str | None = None
    is_mature: bool = False
    confidence: float | None = None
    text_anchor: TextAnchor | None = None
    conceptions: list[EntityConception] = Field(default_factory=list)
    polysemy_variance: float | None = Field(default=None, ge=0.0)
    is_retired: bool = False


class LocalRelationPayload(BaseModel):
    """Pure artifact payload representing a chunk-local Layer-2 relation triple."""

    relation_id: str
    subject_entity_id: str
    predicate: str
    object_entity_id: str
    source_chunk_id: str | None = None
    confidence: float
    rerank_score: float | None = None
    scope: Literal["local"] = "local"


class GlobalRelationPayload(BaseModel):
    """Pure artifact payload representing a cross-chunk global Layer-2 relation triple."""

    relation_id: str
    subject_entity_id: str
    predicate: str
    object_entity_id: str
    supporting_chunk_ids: list[str] = Field(default_factory=list)
    confidence: float
    rerank_score: float | None = None
    scope: Literal["global"] = "global"
    source_chunk_id: str | None = None


class FusionDecisionPayload(BaseModel):
    """Pure artifact payload recording a Stage-7 cross-document fusion decision."""

    decision_id: str
    artifact_ids: list[str] = Field(default_factory=list)
    decision_type: Literal["merge", "keep_separate", "cluster"]
    canonical_artifact_id: str | None = None
    rationale: str | None = None
    confidence: float | None = None


class CanonicalizationPayload(BaseModel):
    """Pure artifact payload recording a Stage-4 entity canonicalization cluster."""

    canonical_id: str = ""
    original_artifact_ids: list[str] = Field(default_factory=list)
    canonical_label: str = ""
    canonical_type: str = "entity"
    rationale: str | None = None


class TheoryAtomPayload(BaseModel):
    """Pure artifact payload capturing a Layer-3 TheoryAtom with Stratified Epistemic State Tuple."""

    component_id: str
    chunk_id: str
    text: str
    component_type: str
    confidence: float | None = None
    epistemic_status: str | None = None
    scope_type: str | None = None
    entity_ids: list[str] = Field(default_factory=list)
    modal_prior: float | None = None
    local_tenability: float | None = None
    equilibrium_strength: float | None = None
    controversy_volatility: float | None = None
    intensional_mode: IntensionalModeLiteral = "asserted"
    attributed_to: str | None = None
    resolver_type: str | None = None
    syntax_bounds: tuple[float, float] | None = None
    text_anchor: TextAnchor | None = None
    measurements: list[Measurement] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    tenability: TenabilityResult | None = None


class TheoryRelationPayload(BaseModel):
    """Pure artifact payload capturing a dialectical Layer-3 TheoryRelation or hyperedge."""

    relation_id: str
    source_component_id: str
    target_component_id: str
    relation_type: str
    scope: str
    confidence: float
    id: str | None = None
    premise_ids: tuple[str, ...] = ()
    undercuts_relation_id: str | None = None
    weight: float | None = None
    perception_stance_prob: float | None = None
    perception_empirical_acc: float | None = None
    inferential_warrant: float | None = None
    structural_correspondence: float | None = None
    is_admissible: bool = True
    active_weight: float = 0.75
    effective_weight: float | None = None
    decision_engine_provider: str | None = None
    edge_tenability: float | None = None
    calibrated_confidence: float | None = None
    weight_support: float | None = None
    weight_attack: float | None = None


TheoryInferencePayload = TheoryRelationPayload


class TheoreticalEnrichmentPayload(BaseModel):
    """Pure artifact payload capturing theoretical enrichment and tenability outputs."""

    enrichment_id: str
    cluster_id: str
    theory_id: str
    claimant_atom_ids: list[str] = Field(default_factory=list)
    projected_parameters: dict[str, Any] = Field(default_factory=dict)
    local_tenability: float
    edge_tenabilities: dict[str, float] = Field(default_factory=dict)
    equilibrium_strengths: dict[str, float] = Field(default_factory=dict)
    aggregated_tenability: float
    admissible_blur_delta: float
    is_tenable: bool
    anomalies: list[str] = Field(default_factory=list)


class EpistemicDeficitPayload(BaseModel):
    """Pure artifact payload capturing a top-down epistemic deficit signal."""

    deficit_id: str
    deficit_kind: EpistemicDeficitKind
    severity: float = Field(default=0.5, ge=0.0, le=1.0)
    target_chunk_ids: list[str] = Field(default_factory=list)
    target_entity_ids: list[str] = Field(default_factory=list)
    target_atom_ids: list[str] = Field(default_factory=list)
    target_relation_ids: list[str] = Field(default_factory=list)
    theory_id: str | None = None
    theory_lens: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    metrics: dict[str, float] = Field(default_factory=dict)
    detected_in_phase: str = ""
    refinement_pass: int = Field(default=0, ge=0)


ReadOnlyArtifactPayload = (
    DocumentPayload
    | ChunkPayload
    | EntityMentionPayload
    | LinkedEntityPayload
    | LocalRelationPayload
    | GlobalRelationPayload
    | TheoryAtomPayload
    | TheoryRelationPayload
    | FusionDecisionPayload
    | CanonicalizationPayload
    | TheoreticalEnrichmentPayload
    | EpistemicDeficitPayload
)

ReadOnlyArtifactEnvelope = ArtifactEnvelope[ReadOnlyArtifactPayload]

PAYLOAD_CLASS_BY_KIND: dict[ArtifactKind, type[BaseModel]] = {
    ArtifactKind.DOCUMENT: DocumentPayload,
    ArtifactKind.CHUNK: ChunkPayload,
    ArtifactKind.ENTITY_MENTION: EntityMentionPayload,
    ArtifactKind.LINKED_ENTITY: LinkedEntityPayload,
    ArtifactKind.LOCAL_RELATION: LocalRelationPayload,
    ArtifactKind.GLOBAL_RELATION: GlobalRelationPayload,
    ArtifactKind.THEORY_ATOM: TheoryAtomPayload,
    ArtifactKind.THEORY_RELATION: TheoryRelationPayload,
    ArtifactKind.FUSION_DECISION: FusionDecisionPayload,
    ArtifactKind.CANONICALIZATION: CanonicalizationPayload,
    ArtifactKind.THEORETICAL_ENRICHMENT: TheoreticalEnrichmentPayload,
    ArtifactKind.EPISTEMIC_DEFICIT: EpistemicDeficitPayload,
}

__all__ = [
    "PAYLOAD_CLASS_BY_KIND",
    "CanonicalizationPayload",
    "ChunkPayload",
    "DocumentPayload",
    "EntityMentionPayload",
    "EpistemicDeficitPayload",
    "FusionDecisionPayload",
    "GlobalRelationPayload",
    "LinkedEntityPayload",
    "LocalRelationPayload",
    "ReadOnlyArtifactEnvelope",
    "ReadOnlyArtifactPayload",
    "TheoreticalEnrichmentPayload",
    "TheoryAtomPayload",
    "TheoryInferencePayload",
    "TheoryRelationPayload",
]
