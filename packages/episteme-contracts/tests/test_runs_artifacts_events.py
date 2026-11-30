"""Unit tests for pure run, artifact envelope, and event contracts in episteme_contracts."""

from __future__ import annotations

from episteme_contracts.artifacts import (
    ArtifactEnvelope,
    ArtifactKind,
    ArtifactProvenance,
    MentionId,
)
from episteme_contracts.events import (
    BaseEvent,
    EntityProcessed,
    PhaseCompleted,
    RunStarted,
    get_event_type_name,
    serialize_event,
)
from episteme_contracts.runs import (
    ArtifactReportEntry,
    ExecutionResult,
    InvalidationDecision,
    ResumePoint,
    RunManifest,
    RunPhaseRecord,
    RunReport,
    RunStatus,
)


def test_run_manifest_and_report_roundtrip() -> None:
    """Verify ``RunManifest``, ``RunReport``, and ``ExecutionResult`` JSON round-trip."""
    phase_rec = RunPhaseRecord(
        phase_name="Stage 1: Ingestion",
        ordinal=1,
        phase_key="ingestion",
        status=RunStatus.COMPLETED,
        output_artifact_ids=["doc-1"],
    )
    manifest = RunManifest(
        run_id="run-001",
        status=RunStatus.COMPLETED,
        phase_records=[phase_rec],
        post_forward_lineage_fingerprints={"refinement": "abc123"},
    )
    report = RunReport(
        manifest=manifest,
        run_id="run-001",
        status=RunStatus.COMPLETED,
        phase_records=[phase_rec],
        artifact_entries=[
            ArtifactReportEntry(
                artifact_id="doc-1",
                identity_key="doc-1",
                kind="document",
                phase_name="Stage 1: Ingestion",
                run_id="run-001",
            )
        ],
    )
    result = ExecutionResult(manifest=manifest, report=report)
    rehydrated = ExecutionResult.model_validate_json(result.model_dump_json())

    assert rehydrated.manifest.run_id == "run-001"
    assert rehydrated.manifest.post_forward_lineage_fingerprints == {
        "refinement": "abc123"
    }
    assert rehydrated.report.phase_records[0].phase_ordinal == 1
    decision = InvalidationDecision(
        resume_point=ResumePoint(run_id="run-001", phase_ordinal=2),
        reused_phase_ordinals=[1],
        invalidated_phase_ordinals=[2],
        reason="config changed",
    )
    assert decision.resume_point.phase_ordinal == 2


def test_artifact_envelope_and_mention_id_roundtrip() -> None:
    """Verify ``ArtifactEnvelope`` default identity population and ``MentionId`` parsing."""
    raw_mention = MentionId.format("ent-1", "chunk-2")
    assert raw_mention == "mention::ent-1::chunk-2"
    assert MentionId.parse(f"artifact::{raw_mention}") == ("ent-1", "chunk-2")

    env = ArtifactEnvelope(
        artifact_id="art-1",
        kind=ArtifactKind.CHUNK,
        run_id="run-1",
        phase_name="Stage 1",
        method="chunker",
        provenance=ArtifactProvenance(source_chunk_id="chunk-2"),
        payload={"chunk_id": "chunk-2", "text": "hello"},
    )
    assert env.identity_key == "art-1"
    assert env.ref().kind == ArtifactKind.CHUNK
    rehydrated = ArtifactEnvelope.model_validate_json(env.model_dump_json())
    assert rehydrated.payload == {"chunk_id": "chunk-2", "text": "hello"}


def test_event_schemas_and_helpers() -> None:
    """Verify ``BaseEvent`` subclasses and serialization helpers."""
    ev = EntityProcessed(
        run_id="run-1",
        phase="Stage 2",
        entity_id="e1",
        entity_name="Force",
        entity_type="Concept",
    )
    assert isinstance(ev, BaseEvent)
    assert get_event_type_name(ev) == "EntityProcessed"
    serialized = serialize_event(ev)
    assert serialized["entity_id"] == "e1"

    completed = PhaseCompleted(
        phase_name="Stage 2",
        duration_seconds=1.25,
        artifact_count=4,
        success=True,
        error=None,
    )
    started = RunStarted(run_id="run-1", reused_phase_ordinals=[1])
    assert completed.error_message is None
    assert started.reused_phase_ordinals == [1]
