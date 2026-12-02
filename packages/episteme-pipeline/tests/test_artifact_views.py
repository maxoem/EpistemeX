"""Tests for ArtifactsView kind validation in execution.py."""

from episteme_contracts.artifacts import ArtifactKind, ArtifactProvenance
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import RunManifest
from episteme_contracts.schema import SchemaConfig
from episteme_pipeline.artifacts.builders import (
    build_argument_component_artifact,
    build_argument_relation_artifact,
    build_chunk_artifact,
    build_document_artifact,
    build_entity_mention_artifact,
    build_fusion_cluster_artifact,
    build_global_relation_artifact,
    build_linked_entity_artifact,
    build_local_relation_artifact,
)
from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    ArtifactExecutionContext,
    EpistemicDeficitArtifactsView,
    Phase1ArtifactsView,
    Phase2ArtifactsView,
    Phase4ArtifactsView,
)
from episteme_pipeline.artifacts.models import (
    PipelineArtifactEnvelope,
    TheoreticalEnrichmentArtifact,
)
from episteme_pipeline.runtime.hydration_service import RunHydrationService
from episteme_pipeline.runtime.workflow_dag import WorkflowNode

_run_manifest = RunManifest(run_id="test-run")


def _make_phase1_context():
    return ArtifactExecutionContext(
        run_id="test",
        manifest=_run_manifest,
        pipeline_input=PipelineInput(source_paths=[]),
    )


def test_phase1_view_filters_to_allowed_kinds():
    """Phase1ArtifactsView should only include DOCUMENT and CHUNK artifacts."""
    doc = L1Document(
        id="doc-1", title="Doc", source_path="/doc.md", chapter_count=1, chunk_count=1
    )
    chunk = L1Chunk(
        id="chunk-1",
        text="Hello",
        source_doc_id="doc-1",
        chapter_id="chap-1",
        sequence_index=0,
        token_count=1,
    )

    doc_artifact = build_document_artifact(
        doc, run_id="test", phase_name="Phase 1", method="test"
    )
    chunk_artifact = build_chunk_artifact(
        chunk, run_id="test", phase_name="Phase 1", method="test"
    )
    # A phase 4 artifact that would be noise in phase 1
    fusion_artifact = build_fusion_cluster_artifact(
        cluster=["d1"],
        theory_fusion_applied=False,
        run_id="test",
        phase_name="Phase 5a",
        method="test",
    )

    collection = ArtifactCollection([doc_artifact, chunk_artifact, fusion_artifact])
    view = Phase1ArtifactsView.from_collection(collection)

    assert len(view.documents) == 1
    assert len(view.chunks) == 1
    # Fusion artifact should not appear in Phase1 view


def test_phase2_view_filters_to_allowed_kinds():
    """Phase2ArtifactsView should only include ENTITY_MENTION, LINKED_ENTITY, LOCAL_RELATION."""
    entities = L2Entity(id="e1", label="PERSON", name="Kant", source_chunk_ids=["c1"])
    mention = build_entity_mention_artifact(
        entity=entities,
        chunk_id="c1",
        run_id="test",
        phase_name="Phase 2",
        method="test",
    )
    linked = build_linked_entity_artifact(
        entity=entities,
        mention_artifact_ids=[mention.artifact_id],
        run_id="test",
        phase_name="Phase 2",
        method="test",
    )
    relation = build_local_relation_artifact(
        triple=L2Triple(
            subject_id="e1",
            predicate="MENTIONS",
            object_id="e2",
            confidence=0.9,
            scope="local",
            source_chunk_id="c1",
        ),
        run_id="test",
        phase_name="Phase 2",
        method="test",
    )

    collection = ArtifactCollection([mention, linked, relation])
    view = Phase2ArtifactsView.from_collection(collection)

    assert len(view.entities) == 1
    assert len(view.local_triples) == 1


def test_phase3_view_filters_to_allowed_kinds():
    """Phase3ArtifactsView should only include CHUNK and GLOBAL_RELATION artifacts."""
    triple = build_global_relation_artifact(
        triple=L2Triple(
            subject_id="e1",
            predicate="IMPLIZIERT",
            object_id="e2",
            confidence=0.9,
            scope="global",
            source_chunk_id="c1",
        ),
        relation_dist={"IMPLIZIERT": 1},
        run_id="test",
        phase_name="Phase 3",
        method="test",
    )

    collection = ArtifactCollection([triple])
    from episteme_pipeline.artifacts.execution import Phase3ArtifactsView

    view = Phase3ArtifactsView.from_collection(collection)

    assert len(view.global_triples) == 1


def test_phase4_view_filters_to_allowed_kinds():
    """Phase4ArtifactsView should only include ARGUMENT_COMPONENT and ARGUMENT_RELATION."""
    component = build_argument_component_artifact(
        component=TheoryAtom(
            id="ac1",
            text="Claim text",
            component_type="ANTECEDENT",
            source_chunk_id="c1",
        ),
        run_id="test",
        phase_name="Phase 4",
        method="test",
    )
    relation = build_argument_relation_artifact(
        relation=TheoryRelation(
            source_id="ac1",
            target_id="ac2",
            relation_type="SUPPORTS",
            confidence=0.9,
            scope="local",
        ),
        run_id="test",
        phase_name="Phase 4",
        method="test",
    )

    collection = ArtifactCollection([component, relation])
    from episteme_pipeline.artifacts.execution import Phase4ArtifactsView

    view = Phase4ArtifactsView.from_collection(collection)

    assert len(view.theory_atoms) == 1
    assert len(view.theory_relations) == 1


def test_artifact_view_respects_of_kind_filter():
    """Phase views should use of_kind to filter artifacts, not iterate all."""
    # Build artifacts of multiple kinds
    doc = L1Document(
        id="d1", title="T", source_path="/x", chapter_count=1, chunk_count=1
    )
    doc_artifact = build_document_artifact(
        doc, run_id="test", phase_name="Phase 1", method="test"
    )
    fusion_artifact = build_fusion_cluster_artifact(
        cluster=["d1"],
        theory_fusion_applied=False,
        run_id="test",
        phase_name="Phase 5a",
        method="test",
    )

    collection = ArtifactCollection([doc_artifact, fusion_artifact])

    # Phase 1 view should only process documents/chunks, ignoring fusion
    view = Phase1ArtifactsView.from_collection(collection)
    assert len(view.documents) == 1
    assert len(view.chunks) == 0


def test_phase4_view_respects_custom_schema_observation_type() -> None:
    """Phase4ArtifactsView and callers exclude all Partition-B types from cluster fallback."""
    obs_atom = TheoryAtom(
        id="obs-1",
        text="Custom empirical datum",
        component_type="CustomDatum",
        source_chunk_id="chunk-1",
        plausibility=0.9,
    )
    emp_atom = TheoryAtom(
        id="emp-1",
        text="Secondary empirical statement",
        component_type="CustomEmpiricalRecord",
        source_chunk_id="chunk-1",
        plausibility=0.85,
    )
    hyp_atom = TheoryAtom(
        id="hyp-1",
        text="Custom law",
        component_type="CustomLaw",
        source_chunk_id="chunk-1",
        plausibility=0.8,
    )
    fallback_hyp_atom = TheoryAtom(
        id="hyp-2",
        text="Cluster-matched custom law",
        component_type="CustomLaw",
        source_chunk_id="chunk-1",
        plausibility=0.75,
    )
    enrichment = TheoreticalEnrichmentArtifact(
        enrichment_id="enr-1",
        cluster_id="cluster-chunk-1",
        theory_id="t1",
        claimant_atom_ids=["hyp-1"],
        local_tenability=0.77,
        aggregated_tenability=0.77,
        admissible_blur_delta=0.1,
        is_tenable=True,
    )
    enr_env = PipelineArtifactEnvelope(
        artifact_id="artifact::theoretical-enrichment::enr-1",
        identity_key="theoretical-enrichment::enr-1",
        kind=ArtifactKind.THEORETICAL_ENRICHMENT,
        run_id="test",
        phase_name="Theoretical Enrichment",
        method="test",
        provenance=ArtifactProvenance(
            run_id="test", phase_name="Theoretical Enrichment", method="test"
        ),
        payload=enrichment,
    )
    collection = ArtifactCollection(
        [
            build_argument_component_artifact(
                obs_atom, run_id="test", phase_name="Phase 4", method="test"
            ),
            build_argument_component_artifact(
                emp_atom, run_id="test", phase_name="Phase 4", method="test"
            ),
            build_argument_component_artifact(
                hyp_atom, run_id="test", phase_name="Phase 4", method="test"
            ),
            build_argument_component_artifact(
                fallback_hyp_atom, run_id="test", phase_name="Phase 4", method="test"
            ),
            enr_env,
        ]
    )
    custom_schema = SchemaConfig(
        component_types=["CustomDatum", "CustomEmpiricalRecord", "CustomLaw"],
        component_partitions={
            "CustomDatum": "B",
            "CustomEmpiricalRecord": "B",
            "CustomLaw": "A",
        },
    )

    view = Phase4ArtifactsView.from_collection(collection, schema=custom_schema)
    atoms_by_id = {a.id: a for a in view.theory_atoms}
    assert atoms_by_id["obs-1"].local_tenability is None
    assert atoms_by_id["emp-1"].local_tenability is None
    assert atoms_by_id["hyp-1"].local_tenability == 0.77
    assert atoms_by_id["hyp-2"].local_tenability == 0.77

    deficit_view = EpistemicDeficitArtifactsView.from_collection(
        collection, schema=custom_schema
    )
    deficit_atoms = {a.id: a for a in deficit_view.theory_atoms}
    assert deficit_atoms["obs-1"].local_tenability is None
    assert deficit_atoms["emp-1"].local_tenability is None
    assert deficit_atoms["hyp-2"].local_tenability == 0.77

    node = WorkflowNode(
        index=6,
        runner=object(),  # type: ignore[arg-type]
        phase_key="phase6",
        input_view=Phase4ArtifactsView,
    )
    hydrated = RunHydrationService.build_phase_input(
        entry=node,
        pipeline_input=PipelineInput(source_paths=[]),
        previous=collection,
        schema=custom_schema,
    )
    hydrated_atoms = {a.id: a for a in hydrated.theory_atoms}
    assert hydrated_atoms["obs-1"].local_tenability is None
    assert hydrated_atoms["emp-1"].local_tenability is None
    assert hydrated_atoms["hyp-2"].local_tenability == 0.77
