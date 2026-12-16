"""Pure run metadata, manifest, invalidation, and report schemas."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

CANONICAL_FORWARD_STAGES: tuple[tuple[int, str, str], ...] = (
    (1, "ingestion", "Stage 1: Span-Grounded Ingestion"),
    (2, "entity_discovery", "Stage 2: Entity & Local Relation Discovery"),
    (3, "global_relations", "Stage 3: Global Relation Extraction"),
    (4, "entity_consolidation", "Stage 4: Latent Entity Consolidation"),
    (5, "entity_maturation", "Stage 5: Entity & Sense Maturation"),
    (6, "argument_mining", "Stage 6: Argument Hypergraph Mining"),
    (7, "cross_doc_fusion", "Stage 7: Cross-Document Argument Fusion"),
    (8, "theorynet_equilibrium", "Stage 8: TheoryNet Equilibrium & Projection"),
)

__all__ = [
    "CANONICAL_FORWARD_STAGES",
    "ArtifactReportEntry",
    "ExecutionResult",
    "InvalidationDecision",
    "ResumePoint",
    "RunManifest",
    "RunPhaseRecord",
    "RunReport",
    "RunStatus",
    "RunUsageSummary",
    "utc_now",
]


def utc_now() -> datetime:
    """Return the current UTC timestamp.

    Returns
    -------
    datetime
        Timezone-aware UTC timestamp.
    """
    return datetime.now(UTC)


class RunStatus(StrEnum):
    """Lifecycle status values for pipeline runs and individual phase records."""

    PLANNED = "planned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"


class RunPhaseRecord(BaseModel):
    """Execution and lineage record for a single pipeline phase or post-forward stage.

    Attributes
    ----------
    phase_name : str
        Human-readable display name of the phase.
    phase_ordinal : int
        1-based execution ordinal (aliased as ``ordinal``).
    phase_key : str or None, optional
        Canonical machine key identifying the phase or stage.
    status : RunStatus, default RunStatus.PLANNED
        Phase execution status.
    started_at : datetime or None, optional
        UTC timestamp when execution began.
    completed_at : datetime or None, optional
        UTC timestamp when execution finished.
    config_fingerprint : str or None, optional
        Deterministic hash of the governing configuration section.
    input_fingerprint : str or None, optional
        Deterministic hash of phase inputs or lineage.
    output_fingerprint : str or None, optional
        Deterministic hash of phase output artifacts.
    reused : bool, default False
        Whether this phase's artifacts were hydrated from a prior run.
    input_artifact_ids : list of str, optional
        Identifiers of consumed upstream artifacts.
    output_artifact_ids : list of str, optional
        Identifiers of emitted output artifacts.
    artifact_ids : list of str, optional
        Identifiers of artifacts associated with this phase record.
    refinement_pass : int, default 0
        Hermeneutic refinement cycle index (``0`` for forward execution).
    notes : dict of str to str, optional
        Freeform metadata notes.
    """

    model_config = ConfigDict(populate_by_name=True)

    phase_name: str
    phase_ordinal: int = Field(alias="ordinal")
    phase_key: str | None = None
    status: RunStatus = RunStatus.PLANNED
    started_at: datetime | None = None
    completed_at: datetime | None = None
    config_fingerprint: str | None = None
    input_fingerprint: str | None = None
    output_fingerprint: str | None = None
    reused: bool = False
    input_artifact_ids: list[str] = Field(default_factory=list)
    output_artifact_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    refinement_pass: int = Field(default=0, ge=0)
    notes: dict[str, str] = Field(default_factory=dict)


class RunUsageSummary(BaseModel):
    """Immutable run-level LLM token, cache, latency, and cost telemetry summary.

    Separates actual billed tokens and USD spend from logically served cached
    tokens so cost-efficiency and Pareto analyses never conflate cache hits with
    zero-token computations or billed provider spend.

    Attributes
    ----------
    billed_prompt_tokens : int, default 0
        Prompt tokens consumed on non-cached provider calls.
    billed_completion_tokens : int, default 0
        Completion tokens generated on non-cached provider calls.
    cached_prompt_tokens : int, default 0
        Logical prompt tokens served from disk cache.
    cached_completion_tokens : int, default 0
        Logical completion tokens served from disk cache.
    prompt_tokens : int, default 0
        Logical total prompt tokens (``billed_prompt_tokens + cached_prompt_tokens``).
    completion_tokens : int, default 0
        Logical total completion tokens (``billed_completion_tokens + cached_completion_tokens``).
    cached_llm_hits : int, default 0
        Total count of LLM calls satisfied from cache.
    stage_latencies_seconds : dict of str to float, optional
        Wall-clock execution latencies keyed by stage/phase name.
    estimated_billed_cost_usd : float, default 0.0
        Estimated provider spend in USD for non-cached calls.
    estimated_total_cost_usd : float, default 0.0
        Estimated logical value in USD across both billed and cached calls.
    model_pricing_metadata : dict of str to dict of str to float, optional
        Per-model pricing metadata (USD per 1M prompt/completion tokens).
    """

    model_config = ConfigDict(frozen=True)

    billed_prompt_tokens: int = Field(default=0, ge=0)
    billed_completion_tokens: int = Field(default=0, ge=0)
    cached_prompt_tokens: int = Field(default=0, ge=0)
    cached_completion_tokens: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cached_llm_hits: int = Field(default=0, ge=0)
    stage_latencies_seconds: dict[str, float] = Field(default_factory=dict)
    estimated_billed_cost_usd: float = Field(default=0.0, ge=0.0)
    estimated_total_cost_usd: float = Field(default=0.0, ge=0.0)
    model_pricing_metadata: dict[str, dict[str, float]] = Field(default_factory=dict)


class RunManifest(BaseModel):
    """Durable manifest capturing provenance, fingerprints, and phase records for a run.

    Attributes
    ----------
    run_id : str
        Unique pipeline run identifier.
    pipeline_version : str, default "0.1.0"
        Pipeline package version string.
    schema_version : str or None, optional
        Active graph schema version identifier.
    schema_fingerprint : str or None, optional
        Deterministic SHA-256 fingerprint of the active ``SchemaConfig``.
    schema_revision_id : str or None, optional
        Optional content-addressed ``SchemaRevision.revision_id`` used for this run.
    status : RunStatus, default RunStatus.PLANNED
        Overall run status.
    created_at : datetime
        UTC timestamp when the manifest was initialized.
    started_at : datetime or None, optional
        UTC timestamp when execution started.
    completed_at : datetime or None, optional
        UTC timestamp when execution completed or failed.
    source_fingerprint : str or None, optional
        Deterministic fingerprint of source documents.
    document_fingerprints : dict of str to str, optional
        Mapping of document identifier or path to content fingerprint.
    curation_ledger_fingerprint : str or None, optional
        Fingerprint of the active human-in-the-loop curation ledger.
    input_fingerprint : str or None, optional
        Combined input fingerprint across sources and ledger.
    input_fingerprint_inputs : dict of str to object, optional
        Structured inputs contributing to ``input_fingerprint``.
    config_fingerprint : str or None, optional
        Global configuration fingerprint.
    method_fingerprints : dict of str to str, optional
        Mapping of dotted component paths to method/class fingerprints.
    prompts_fingerprints : dict of str to str, optional
        Mapping of phase keys to prompt bundle fingerprints.
    phase_config_fingerprints : dict of str to object, optional
        Mapping of phase/stage keys to section configuration fingerprints.
    config_schema : dict of str to Any or None, optional
        JSON Schema for the pipeline configuration captured with this run.
    config_snapshot : dict of str to object, optional
        Serialized configuration snapshot for auditability.
    input_sources : list of str, optional
        Source document paths or URIs.
    phase_records : list of RunPhaseRecord, optional
        Ordered phase and post-forward stage execution records.
    tags : list of str, optional
        Optional user-assigned run tags.
    parent_run_id : str or None, optional
        Identifier of the parent run when resuming or reusing artifacts.
    decision_metrics : dict of str to object or None, optional
        Aggregated System-1 decision telemetry summary.
    invalidation_reason : str or None, optional
        Diagnostic explanation when prior phases are invalidated.
    refinement_pass : int, default 0
        Highest completed refinement pass index.
    post_forward_lineage_fingerprints : dict of str to str, optional
        Mapping of ``stage_key`` to self-contained post-forward lineage hashes.
    observer_telemetry : dict of str to Any, optional
        Telemetry snapshots collected from attached event observers.
    usage_summary : RunUsageSummary or None, optional
        Aggregated billed-vs-cached token, latency, and USD cost summary.
    """

    run_id: str
    pipeline_version: str = "0.1.0"
    schema_version: str | None = None
    schema_fingerprint: str | None = None
    schema_revision_id: str | None = None
    status: RunStatus = RunStatus.PLANNED
    created_at: datetime = Field(default_factory=utc_now)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    source_fingerprint: str | None = None
    document_fingerprints: dict[str, str] = Field(default_factory=dict)
    curation_ledger_fingerprint: str | None = None
    input_fingerprint: str | None = None
    input_fingerprint_inputs: dict[str, object] = Field(default_factory=dict)
    config_fingerprint: str | None = None
    method_fingerprints: dict[str, str] = Field(default_factory=dict)
    prompts_fingerprints: dict[str, str] = Field(default_factory=dict)
    phase_config_fingerprints: dict[str, object] = Field(default_factory=dict)
    config_snapshot: dict[str, object] = Field(default_factory=dict)
    config_schema: dict[str, Any] | None = None
    input_sources: list[str] = Field(default_factory=list)
    phase_records: list[RunPhaseRecord] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    parent_run_id: str | None = None
    decision_metrics: dict[str, object] | None = None
    invalidation_reason: str | None = None
    refinement_pass: int = Field(default=0, ge=0)
    post_forward_lineage_fingerprints: dict[str, str] = Field(default_factory=dict)
    observer_telemetry: dict[str, Any] = Field(default_factory=dict)
    usage_summary: RunUsageSummary | None = None


class ResumePoint(BaseModel):
    """Target execution point when resuming or partially reusing a prior run."""

    run_id: str | None = None
    phase_ordinal: int | None = None
    phase_name: str | None = None


class InvalidationDecision(BaseModel):
    """Result of evaluating phase reuse eligibility against a prior run manifest."""

    resume_point: ResumePoint
    reused_phase_ordinals: list[int] = Field(default_factory=list)
    invalidated_phase_ordinals: list[int] = Field(default_factory=list)
    reason: str = ""


class ArtifactReportEntry(BaseModel):
    """Summary entry describing a single artifact emitted or reused in a run."""

    artifact_id: str
    identity_key: str
    kind: str
    phase_name: str
    run_id: str | None = None
    reused: bool = False


class RunReport(BaseModel):
    """Structured execution report summarizing phase outcomes and artifact counts."""

    manifest: RunManifest | None = None
    run_id: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    status: RunStatus = RunStatus.PLANNED
    phase_records: list[RunPhaseRecord] = Field(default_factory=list)
    artifact_counts_by_kind: dict[str, int] = Field(default_factory=dict)
    artifact_counts_by_phase: dict[str, int] = Field(default_factory=dict)
    new_artifact_counts_by_kind: dict[str, int] = Field(default_factory=dict)
    new_artifact_counts_by_phase: dict[str, int] = Field(default_factory=dict)
    reused_artifact_counts_by_kind: dict[str, int] = Field(default_factory=dict)
    reused_artifact_counts_by_phase: dict[str, int] = Field(default_factory=dict)
    reused_phase_ordinals: list[int] = Field(default_factory=list)
    invalidated_phase_ordinals: list[int] = Field(default_factory=list)
    invalidation_reason: str | None = None
    artifact_entries: list[ArtifactReportEntry] = Field(default_factory=list)
    observer_telemetry: dict[str, Any] = Field(default_factory=dict)


class ExecutionResult(BaseModel):
    """Top-level return container pairing the final ``RunManifest`` and ``RunReport``."""

    manifest: RunManifest
    report: RunReport
