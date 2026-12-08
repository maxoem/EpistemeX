"""Unit and integration tests for hexagonal ``RunSnapshotLoader``, readers, and SRP views."""

from __future__ import annotations

import inspect
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.artifacts import ArtifactEnvelope, ArtifactKind
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TextAnchor,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import ConformalDecisionRecord
from episteme_contracts.protocols.evaluation import (
    ArgumentGraphView,
    CascadeView,
    GroundingView,
    KnowledgeGraphView,
    RetrievalView,
    TemporalTrajectoryView,
    TheoryNetView,
)
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import (
    ArtifactReportEntry,
    ExecutionResult,
    RunManifest,
    RunPhaseRecord,
    RunReport,
    RunStatus,
    RunUsageSummary,
)
from episteme_eval.hydration import (
    InMemoryEmbeddingGraphReader,
    JsonArtifactReader,
    JsonRunManifestReader,
    RunSnapshotLoader,
    SnapshotHydrationError,
    load_external_prediction,
)
from episteme_eval.orchestration import EvaluationSuiteBuilder
from episteme_pipeline.artifacts.builders import (
    build_canonicalization_artifact,
    build_chunk_artifact,
    build_document_artifact,
    build_fusion_cluster_artifact,
    build_global_relation_artifact,
    build_linked_entity_artifact,
    build_local_relation_artifact,
    build_theory_atom_artifact,
    build_theory_relation_artifact,
)
from episteme_pipeline.artifacts.execution import ArtifactCollection
from episteme_pipeline.artifacts.models import TheoreticalEnrichmentArtifact
from episteme_pipeline.artifacts.store import InMemoryArtifactStore, JsonArtifactStore
from episteme_pipeline.config import PipelineConfig, QualityGatesConfig
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.events import SimpleEventEmitter, UsageTelemetryObserver
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.protocols.post_forward import PostForwardStage
from episteme_pipeline.runs.persistence import (
    InMemoryRunManifestStore,
    JsonRunManifestStore,
)
from episteme_pipeline.runtime.execution_engine import ArtifactExecutionEngine
from episteme_pipeline.runtime.workflow_dag import WorkflowDAG


class _StubEmbeddingModel:
    """Deterministic keyword-axis embedding model for vector_search tests."""

    model_name = "stub-embed-3d"

    @staticmethod
    def _vec(text: str) -> list[float]:
        low = text.lower()
        return [
            1.0 if "inertia" in low or "motion" in low else 0.1,
            1.0 if "gravity" in low or "attraction" in low else 0.1,
            1.0 if "aether" in low else 0.1,
        ]

    async def aget_text_embedding(self, text: str) -> list[float]:
        return self._vec(text)

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]


def test_run_snapshot_loader_enforces_port_injection_with_no_defaults() -> None:
    """Verify RunSnapshotLoader.__init__ requires manifest_reader and artifact_reader ports."""
    sig = inspect.signature(RunSnapshotLoader.__init__)
    assert sig.parameters["manifest_reader"].default is inspect.Parameter.empty
    assert sig.parameters["artifact_reader"].default is inspect.Parameter.empty


@pytest.mark.asyncio
async def test_in_memory_run_snapshot_loader_hydrates_all_seven_views() -> None:
    """Verify 100% in-memory loading with InMemoryRunManifestStore + InMemoryArtifactStore."""
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()
    run_id = "run-inmem-001"

    doc = L1Document(
        id="doc-1",
        title="Principia",
        source_path="principia.md",
        chapter_count=1,
        chunk_count=1,
    )
    chunk = L1Chunk(
        id="chunk-1",
        text="Bodies persevere in uniform rectilinear motion unless acted on.",
        source_doc_id="doc-1",
        sequence_index=0,
        token_count=9,
        embedding=[1.0, 0.0, 0.0],
    )
    ent_a1 = L2Entity(
        id="ent-inertia-raw",
        label="Concept",
        name="Inertia",
        source_chunk_ids=["chunk-1"],
        text_anchor=TextAnchor(source_doc_id="doc-1", char_start=0, char_end=15),
    )
    ent_a2 = L2Entity(
        id="ent-inertia",
        label="Concept",
        name="Law of Inertia",
        source_chunk_ids=["chunk-1"],
        text_anchor=TextAnchor(source_doc_id="doc-1", char_start=0, char_end=20),
    )
    ent_b = L2Entity(
        id="ent-force",
        label="Concept",
        name="Impressed Force",
        source_chunk_ids=["chunk-1"],
    )
    triple_local = L2Triple(
        subject_id="ent-inertia-raw",
        predicate="REFUTES",
        object_id="ent-force",
        confidence=0.9,
        scope="local",
        source_chunk_id="chunk-1",
    )
    triple_global = L2Triple(
        subject_id="ent-inertia",
        predicate="IMPLIES",
        object_id="ent-force",
        confidence=0.95,
        scope="global",
    )
    atom_root = TheoryAtom(
        id="atom-root",
        text="Classical mechanics root axiom",
        component_type="TheoreticalHypothesis",
        source_chunk_id="chunk-1",
        entity_ids=["ent-inertia"],
        intensional_mode="asserted",
    )
    atom_child = TheoryAtom(
        id="atom-child",
        text="Uniform rectilinear inertia holds",
        component_type="ObservationUnit",
        source_chunk_id="chunk-1",
        entity_ids=["ent-inertia"],
        intensional_mode="asserted",
        text_anchor=TextAnchor(source_doc_id="doc-1", char_start=0, char_end=30),
    )
    atom_fused_alias = TheoryAtom(
        id="atom-child-alias",
        text="Bodies stay in uniform rectilinear motion",
        component_type="ObservationUnit",
        source_chunk_id="chunk-1",
        entity_ids=["ent-inertia"],
        intensional_mode="asserted",
    )
    rel_spec = TheoryRelation(
        id="rel-spec-1",
        source_id="atom-root",
        target_id="atom-child-alias",
        relation_type="SPECIALIZES",
        confidence=0.92,
        scope="local",
    )

    envelopes = [
        build_document_artifact(doc, run_id=run_id, phase_name="Stage 1", method="m1"),
        build_chunk_artifact(chunk, run_id=run_id, phase_name="Stage 1", method="m1"),
        build_linked_entity_artifact(
            ent_a1, [], run_id=run_id, phase_name="Stage 2", method="m2"
        ),
        build_linked_entity_artifact(
            ent_a2, [], run_id=run_id, phase_name="Stage 2", method="m2"
        ),
        build_linked_entity_artifact(
            ent_b, [], run_id=run_id, phase_name="Stage 2", method="m2"
        ),
        build_local_relation_artifact(
            triple_local,
            run_id=run_id,
            phase_name="Stage 2",
            method="m2",
        ),
        build_global_relation_artifact(
            triple_global,
            {"IMPLIES": 1},
            run_id=run_id,
            phase_name="Stage 3",
            method="m3",
        ),
        build_canonicalization_artifact(
            "ent-inertia-raw",
            "ent-inertia",
            run_id=run_id,
            phase_name="Stage 4",
            method="m4",
        ),
        build_theory_atom_artifact(
            atom_root, run_id=run_id, phase_name="Stage 6", method="m6"
        ),
        build_theory_atom_artifact(
            atom_child, run_id=run_id, phase_name="Stage 6", method="m6"
        ),
        build_theory_atom_artifact(
            atom_fused_alias, run_id=run_id, phase_name="Stage 6", method="m6"
        ),
        build_theory_relation_artifact(
            rel_spec, run_id=run_id, phase_name="Stage 6", method="m6"
        ),
        build_fusion_cluster_artifact(
            ["atom-child", "atom-child-alias"],
            True,
            run_id=run_id,
            phase_name="Stage 7",
            method="m7",
        ),
        ArtifactEnvelope(
            artifact_id="artifact::enr-1",
            kind=ArtifactKind.THEORETICAL_ENRICHMENT,
            run_id=run_id,
            phase_name="PostForward",
            method="enr",
            payload=TheoreticalEnrichmentArtifact(
                enrichment_id="enr-1",
                cluster_id="cluster-chunk-1",
                theory_id="atom-root",
                claimant_atom_ids=["atom-child"],
                local_tenability=0.9,
                edge_tenabilities={},
                equilibrium_strengths={"atom-child": 0.88},
                aggregated_tenability=0.9,
                admissible_blur_delta=0.05,
                is_tenable=True,
            ),
        ),
    ]
    for env in envelopes:
        await artifact_store.write_artifact(env)

    await artifact_store.write_conformal_decisions(
        run_id,
        [
            ConformalDecisionRecord(
                record_id="dec-1",
                phase_key="argument_mining",
                task_id="p4_arc",
                document_id="doc-1",
                language="en",
                item_id="item-1",
                prediction_set=("SUPPORTS_ARG",),
                selected_value="SUPPORTS_ARG",
                class_probability=0.95,
                empirical_accuracy=0.94,
                fast_exit=True,
            )
        ],
    )

    t0 = datetime.now(UTC)
    manifest = RunManifest(
        run_id=run_id,
        status=RunStatus.COMPLETED,
        started_at=t0,
        completed_at=t0 + timedelta(seconds=2.5),
        input_fingerprint="inp-fp",
        config_fingerprint="cfg-fp",
        phase_records=[
            RunPhaseRecord(
                phase_name="Stage 1",
                ordinal=1,
                phase_key="ingestion",
                status=RunStatus.COMPLETED,
                output_artifact_ids=[env.artifact_id for env in envelopes],
            )
        ],
        decision_metrics={"fast_exit_rate": 1.0, "total_decisions": 1},
        usage_summary=RunUsageSummary(
            billed_prompt_tokens=300,
            billed_completion_tokens=60,
            cached_prompt_tokens=100,
            cached_completion_tokens=20,
            prompt_tokens=400,
            completion_tokens=80,
            cached_llm_hits=1,
            stage_latencies_seconds={"ingestion": 1.25},
            estimated_billed_cost_usd=0.002,
            estimated_total_cost_usd=0.0028,
        ),
    )
    manifest_store.write_manifest(manifest)

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
        embedding_model=_StubEmbeddingModel(),
    )
    snap = await loader.load_snapshot(run_id)

    assert snap.provenance.authoritative is True
    assert snap.cost_profile.billed_prompt_tokens == 300
    assert snap.cost_profile.cached_prompt_tokens == 100
    assert snap.cost_profile.system1_fast_exit_rate == pytest.approx(1.0)
    assert snap.cost_profile.wall_clock_seconds == pytest.approx(2.5)

    # Verify all 7 runtime-checkable SRP role-view protocols
    assert isinstance(snap.grounding, GroundingView)
    assert isinstance(snap.knowledge_graph, KnowledgeGraphView)
    assert isinstance(snap.argument_graph, ArgumentGraphView)
    assert isinstance(snap.theory_net, TheoryNetView)
    assert isinstance(snap.cascade, CascadeView)
    assert isinstance(snap.retrieval, RetrievalView)
    assert isinstance(snap.temporal_trajectory, TemporalTrajectoryView)

    # View 1: GroundingView
    assert len(snap.grounding.documents()) == 1
    assert len(snap.grounding.chunks()) == 1
    assert len(snap.grounding.anchored_spans()) >= 3

    # View 2: KnowledgeGraphView (Stage 4 pi_L2 canonicalization preserved)
    entity_ids = {e.id for e in snap.knowledge_graph.entities()}
    assert entity_ids == {"ent-inertia", "ent-force"}
    assert snap.knowledge_graph.triples("local")[0].subject_id == "ent-inertia"
    assert snap.knowledge_graph.triples("global")[0].subject_id == "ent-inertia"
    assert (
        "ent-inertia-raw" in snap.knowledge_graph.equivalence_clusters()["ent-inertia"]
    )

    # View 3: ArgumentGraphView (Stage 7 pi_L3 fusion preserved)
    atom_ids = {a.id for a in snap.argument_graph.atoms()}
    assert atom_ids == {"atom-root", "atom-child"}
    assert snap.argument_graph.relations()[0].target_id == "atom-child"
    assert len(snap.argument_graph.reified_inferences()) == 1
    assert "atom-child-alias" in snap.argument_graph.fusion_clusters()["atom-child"]

    # View 4: TheoryNetView + TheorySubgraphQuery
    ancestors = snap.theory_net.subgraph_query().poset_ancestors(("atom-child",))
    assert [a.id for a in ancestors] == ["atom-root"]
    assert len(snap.theory_net.enrichments()) == 1

    # View 5: CascadeView
    assert len(snap.cascade.conformal_records("argument_mining")) == 1
    assert snap.cascade.conformal_records("p4_arc")[0].fast_exit is True

    # View 6: RetrievalView (InMemoryEmbeddingGraphReader)
    reader = snap.retrieval.graph_reader()
    assert isinstance(reader, InMemoryEmbeddingGraphReader)
    hits = await reader.vector_search([1.0, 0.0, 0.0], top_k=3)
    assert hits and hits[0].node_id in {"chunk-1", "ent-inertia", "atom-child"}

    # View 7: TemporalTrajectoryView
    assert len(snap.temporal_trajectory.epoch_snapshots()) == 1
    assert snap.temporal_trajectory.cost_profile().billed_prompt_tokens == 300


@pytest.mark.asyncio
async def test_missing_usage_summary_marks_non_authoritative_and_missing_artifacts_fail() -> (
    None
):
    """Verify authoritative=False without usage_summary and count mismatch rejection."""
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()
    run_id = "run-no-usage"

    doc = L1Document(
        id="doc-1",
        title="Doc",
        source_path="doc.md",
        chapter_count=1,
        chunk_count=1,
    )
    doc_art = build_document_artifact(
        doc, run_id=run_id, phase_name="Stage 1", method="m1"
    )
    await artifact_store.write_artifact(doc_art)

    manifest = RunManifest(
        run_id=run_id,
        status=RunStatus.COMPLETED,
        phase_records=[
            RunPhaseRecord(
                phase_name="Stage 1",
                ordinal=1,
                phase_key="ingestion",
                status=RunStatus.COMPLETED,
                output_artifact_ids=[doc_art.artifact_id],
            )
        ],
        usage_summary=None,
    )
    manifest_store.write_manifest(manifest)

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store, artifact_reader=artifact_store
    )
    snap = await loader.load_snapshot(run_id)
    assert snap.provenance.authoritative is False

    # Silent empty-graph guard: report expects 2 documents, store only has 1
    bad_exec = ExecutionResult(
        manifest=manifest,
        report=RunReport(
            run_id=run_id,
            status=RunStatus.COMPLETED,
            artifact_counts_by_kind={"document": 2},
            artifact_entries=[
                ArtifactReportEntry(
                    artifact_id=doc_art.artifact_id,
                    identity_key=doc_art.artifact_id,
                    kind="document",
                    phase_name="Stage 1",
                ),
                ArtifactReportEntry(
                    artifact_id="missing-art-2",
                    identity_key="missing-art-2",
                    kind="document",
                    phase_name="Stage 1",
                ),
            ],
        ),
    )
    with pytest.raises(SnapshotHydrationError, match="missing"):
        await loader.load_snapshot(run_id, execution_result=bad_exec)


@pytest.mark.asyncio
async def test_reused_parent_artifacts_hydrated_via_get_artifact() -> None:
    """Verify reused upstream artifacts from parent_run_id are resolved via get_artifact."""
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()

    doc = L1Document(
        id="doc-parent",
        title="Parent",
        source_path="p.md",
        chapter_count=1,
        chunk_count=1,
    )
    parent_art = build_document_artifact(
        doc, run_id="run-parent", phase_name="Stage 1", method="m1"
    )
    await artifact_store.write_artifact(parent_art)

    child_manifest = RunManifest(
        run_id="run-child",
        parent_run_id="run-parent",
        status=RunStatus.COMPLETED,
        phase_records=[
            RunPhaseRecord(
                phase_name="Stage 1",
                ordinal=1,
                phase_key="ingestion",
                status=RunStatus.COMPLETED,
                reused=True,
                output_artifact_ids=[parent_art.artifact_id],
            )
        ],
        usage_summary=RunUsageSummary(billed_prompt_tokens=10, prompt_tokens=10),
    )
    manifest_store.write_manifest(child_manifest)

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store, artifact_reader=artifact_store
    )
    snap = await loader.load_snapshot("run-child")
    assert len(snap.grounding.documents()) == 1
    assert snap.grounding.documents()[0].id == "doc-parent"


def test_load_from_external_prediction_json_and_jsonld(tmp_path: Path) -> None:
    """Verify standalone external JSON and JSON-LD hydration without pipeline deps."""
    jsonld_path = tmp_path / "external_pred.jsonld"
    jsonld_path.write_text(
        json.dumps(
            {
                "@context": {},
                "@graph": [
                    {"@id": "e1", "@type": "Concept", "name": "Mass"},
                    {"@id": "e2", "@type": "Concept", "name": "Acceleration"},
                    {
                        "@type": "Relation",
                        "source": "e1",
                        "predicate": "IMPLIES",
                        "target": "e2",
                        "confidence": 0.9,
                    },
                    {
                        "@id": "a1",
                        "@type": "TheoryAtom",
                        "text": "Force equals mass times acceleration",
                        "component_type": "TheoreticalHypothesis",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    snap = load_external_prediction(jsonld_path)
    assert snap.provenance.authoritative is False
    assert len(snap.knowledge_graph.entities()) == 2
    assert len(snap.knowledge_graph.triples("all")) == 1
    assert len(snap.argument_graph.atoms()) == 1


class _StubStageRunner(PhaseRunner[PipelineInput]):
    """Minimal phase runner emitting artifacts for a specified stage."""

    input_view = None

    def __init__(
        self,
        *,
        name: str,
        phase_key: str,
        decision_engine: ObservableDecisionEngine | None = None,
    ) -> None:
        self.name = name
        self.phase_name = name
        self.phase_key = phase_key
        self.decision_engine = decision_engine

    async def run(self, phase_input: PipelineInput, context: Any) -> ArtifactCollection:
        run_id = context.run_id
        if self.phase_key == "ingestion":
            doc = L1Document(
                id="doc-live",
                title="Live",
                source_path=phase_input.source_paths[0]
                if phase_input.source_paths
                else "live.md",
                chapter_count=1,
                chunk_count=1,
            )
            chunk = L1Chunk(
                id="chunk-live",
                text="Gravity attracts masses inversely with distance squared.",
                source_doc_id="doc-live",
                sequence_index=0,
                token_count=7,
                embedding=[0.2, 0.9, 0.1],
            )
            return ArtifactCollection(
                [
                    build_document_artifact(
                        doc, run_id=run_id, phase_name=self.name, method="live_s1"
                    ),
                    build_chunk_artifact(
                        chunk, run_id=run_id, phase_name=self.name, method="live_s1"
                    ),
                ]
            )
        if self.phase_key == "entity_discovery":
            from episteme_contracts.events import LLMGenerationCompleted
            from episteme_pipeline.events.context import get_event_emitter

            get_event_emitter().emit(
                LLMGenerationCompleted(
                    model_name="gpt-4o-mini",
                    prompt="Extract entities",
                    output_text="Gravity",
                    prompt_tokens=120,
                    completion_tokens=30,
                    total_tokens=150,
                    duration_seconds=0.05,
                    cached=False,
                )
            )
            ent1 = L2Entity(
                id="ent-g",
                label="Concept",
                name="Gravity",
                source_chunk_ids=["chunk-live"],
            )
            ent2 = L2Entity(
                id="ent-m",
                label="Concept",
                name="Mass",
                source_chunk_ids=["chunk-live"],
            )
            return ArtifactCollection(
                [
                    build_linked_entity_artifact(
                        ent1, [], run_id=run_id, phase_name=self.name, method="live_s2"
                    ),
                    build_linked_entity_artifact(
                        ent2, [], run_id=run_id, phase_name=self.name, method="live_s2"
                    ),
                ]
            )
        if self.phase_key == "global_relations":
            return ArtifactCollection(
                [
                    build_global_relation_artifact(
                        L2Triple(
                            subject_id="ent-g",
                            predicate="IMPLIES",
                            object_id="ent-m",
                            confidence=0.91,
                            scope="global",
                        ),
                        {"IMPLIES": 1},
                        run_id=run_id,
                        phase_name=self.name,
                        method="live_s3",
                    )
                ]
            )
        if self.phase_key == "argument_mining":
            if self.decision_engine is not None:
                await self.decision_engine.evaluate_choice(
                    {"pair": "a1->a2"},
                    "Relation",
                    ["SUPPORTS_ARG", "ATTACKS"],
                    task_id="p4_arc",
                    language="en",
                )
            a1 = TheoryAtom(
                id="atom-live-1",
                text="Gravity acts instantaneously at a distance.",
                component_type="TheoreticalHypothesis",
                source_chunk_id="chunk-live",
                entity_ids=["ent-g", "ent-m"],
            )
            a2 = TheoryAtom(
                id="atom-live-2",
                text="Planetary orbits obey inverse-square law.",
                component_type="ObservationUnit",
                source_chunk_id="chunk-live",
                entity_ids=["ent-g"],
            )
            rel = TheoryRelation(
                id="trel-live-1",
                source_id="atom-live-2",
                target_id="atom-live-1",
                relation_type="SUPPORTS_ARG",
                confidence=0.9,
                scope="local",
            )
            return ArtifactCollection(
                [
                    build_theory_atom_artifact(
                        a1, run_id=run_id, phase_name=self.name, method="live_s6"
                    ),
                    build_theory_atom_artifact(
                        a2, run_id=run_id, phase_name=self.name, method="live_s6"
                    ),
                    build_theory_relation_artifact(
                        rel, run_id=run_id, phase_name=self.name, method="live_s6"
                    ),
                ]
            )
        return ArtifactCollection([])


class _StubPostForwardEnrichment(PostForwardStage):
    """Post-forward stage emitting TheoreticalEnrichmentArtifact."""

    stage_key = "theoretical_enrichment"
    stage_name = "PostForward: Enrichment"

    def is_enabled(self, config: PipelineConfig) -> bool:
        return True

    def lineage_fingerprint(self, config: PipelineConfig) -> str:
        return "stub-enr-fp"

    async def run(self, state: Any, context: Any) -> ArtifactCollection:
        return ArtifactCollection(
            [
                ArtifactEnvelope(
                    artifact_id="artifact::enr-live-1",
                    kind=ArtifactKind.THEORETICAL_ENRICHMENT,
                    run_id=context.run_id,
                    phase_name=self.stage_name,
                    method="live_enr",
                    payload=TheoreticalEnrichmentArtifact(
                        enrichment_id="enr-live-1",
                        cluster_id="cluster-chunk-live",
                        theory_id="atom-live-1",
                        claimant_atom_ids=["atom-live-1"],
                        local_tenability=0.95,
                        edge_tenabilities={},
                        equilibrium_strengths={"atom-live-1": 0.93},
                        aggregated_tenability=0.95,
                        admissible_blur_delta=0.02,
                        is_tenable=True,
                    ),
                )
            ]
        )


class _StubInnerDecision:
    name = "stub_dec"

    def fingerprint(self) -> str:
        return "stub-dec-fp"

    async def evaluate_noul(self, state: Any, question: str) -> Any:
        from episteme_contracts.protocols.decision import DecisionNoulResult

        return DecisionNoulResult(
            passed=True, probability=0.95, empirical_accuracy=0.95
        )

    async def evaluate_choice(
        self,
        state: Any,
        question: str,
        options: list[str] | dict[str, str],
        alpha: float | None = None,
    ) -> Any:
        from episteme_contracts.protocols.decision import DecisionScore

        opts = list(options.keys()) if isinstance(options, dict) else list(options)
        sel = opts[0]
        return DecisionScore(
            selected_option=sel,
            class_probability=0.95,
            empirical_accuracy=0.95,
            probabilities={sel: 0.95},
            prediction_set=[sel],
        )

    async def evaluate_score(
        self, state: Any, question: str, levels: list[int | str]
    ) -> Any:
        from episteme_contracts.protocols.decision import DecisionScore

        sel = str(levels[0])
        return DecisionScore(
            selected_option=sel,
            class_probability=0.95,
            empirical_accuracy=0.95,
            probabilities={sel: 0.95},
            prediction_set=[sel],
        )


@pytest.mark.asyncio
async def test_live_build_graph_pipeline_persists_and_hydrates_100_percent(
    tmp_path: Path,
) -> None:
    """Live pipeline run persists artifacts + usage_summary + conformal logs and hydrates cleanly via Json readers."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    reports_dir = tmp_path / "reports"

    manifest_store = JsonRunManifestStore(runs_dir)
    artifact_store = JsonArtifactStore(artifacts_dir)
    usage_obs = UsageTelemetryObserver()
    emitter = SimpleEventEmitter()
    emitter.register_observer(usage_obs)
    obs_dec = ObservableDecisionEngine(inner=_StubInnerDecision(), seed=7)

    config = PipelineConfig(quality_gates=QualityGatesConfig(enabled=False))
    config.execution.runs_dir = str(runs_dir)
    config.execution.artifacts_dir = str(artifacts_dir)

    workflow = WorkflowDAG(
        phases=[
            _StubStageRunner(name="Stage 1: Ingestion", phase_key="ingestion"),
            _StubStageRunner(name="Stage 2: Discovery", phase_key="entity_discovery"),
            _StubStageRunner(name="Stage 3: Global", phase_key="global_relations"),
            _StubStageRunner(
                name="Stage 4: Consolidation", phase_key="entity_consolidation"
            ),
            _StubStageRunner(name="Stage 5: Maturation", phase_key="entity_maturation"),
            _StubStageRunner(
                name="Stage 6: Arguments",
                phase_key="argument_mining",
                decision_engine=obs_dec,
            ),
            _StubStageRunner(name="Stage 7: Fusion", phase_key="cross_doc_fusion"),
            _StubStageRunner(
                name="Stage 8: TheoryNet", phase_key="theorynet_equilibrium"
            ),
        ]
    )
    engine = ArtifactExecutionEngine(
        workflow=workflow,
        config=config,
        event_emitter=emitter,
        decision_engine=obs_dec,
        manifest_store=manifest_store,
        artifact_store=artifact_store,
        usage_observer=usage_obs,
        post_forward_stages=[_StubPostForwardEnrichment()],
    )

    run_id = "run-live-build-graph"
    exec_result = await engine.run(
        PipelineInput(source_paths=["live.md"]), run_id=run_id
    )
    assert exec_result.manifest.status == RunStatus.COMPLETED
    assert exec_result.manifest.usage_summary is not None
    assert exec_result.manifest.usage_summary.billed_prompt_tokens == 120

    suite = EvaluationSuiteBuilder.from_json_dirs(
        runs_dir=runs_dir,
        artifacts_dir=artifacts_dir,
        reports_dir=reports_dir,
        embedding_model=_StubEmbeddingModel(),
    ).build()
    assert suite.snapshot_loader is not None
    assert isinstance(suite.snapshot_loader.manifest_reader, JsonRunManifestReader)
    assert isinstance(suite.snapshot_loader.artifact_reader, JsonArtifactReader)

    snap = await suite.snapshot_loader.load_snapshot(
        run_id, execution_result=exec_result
    )
    expected_total = sum(exec_result.report.artifact_counts_by_kind.values())
    assert len(snap.loaded_artifact_ids) == expected_total
    assert snap.provenance.authoritative is True
    assert snap.cost_profile.billed_prompt_tokens == 120
    assert snap.cost_profile.billed_completion_tokens == 30
    assert snap.cost_profile.system1_fast_exit_rate == pytest.approx(1.0)
    assert len(snap.knowledge_graph.entities()) == 2
    assert len(snap.knowledge_graph.triples("global")) == 1
    assert len(snap.argument_graph.atoms()) == 2
    assert len(snap.argument_graph.relations()) == 1
    assert len(snap.theory_net.enrichments()) == 1
    assert len(snap.cascade.conformal_records()) == 1


@pytest.mark.asyncio
async def test_reused_parent_stage_does_not_clobber_child_stage5_or_pass1_disk(
    tmp_path: Path,
) -> None:
    """Verify child Stage-5 and Refinement Pass-1 artifacts always supersede older Stage-2/parent artifacts."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"

    manifest_store = JsonRunManifestStore(runs_dir)
    artifact_store = JsonArtifactStore(artifacts_dir)

    raw_ent = L2Entity(
        id="e1",
        label="Concept",
        name="Inertia",
        description=None,
        is_mature=False,
    )
    mat_ent = L2Entity(
        id="e1",
        label="Concept",
        name="Inertia",
        description="Matured description from Stage 5",
        is_mature=True,
    )
    pass1_ent = L2Entity(
        id="e1",
        label="Concept",
        name="Inertia",
        description="Refined Pass-1 description",
        is_mature=True,
    )

    # Case A: Child run re-runs Stage 5 while reusing Stage 2 from parent_run_id
    parent_art = build_linked_entity_artifact(
        raw_ent, [], run_id="run-parent", phase_name="Stage 2", method="m2"
    )
    child_art = build_linked_entity_artifact(
        mat_ent,
        [],
        run_id="run-child",
        phase_name="Stage 5",
        method="m5",
        phase_tag="phase4_maturation",
    )
    await artifact_store.write_artifact(parent_art)
    await artifact_store.write_artifact(child_art)

    manifest_store.write_manifest(
        RunManifest(
            run_id="run-parent",
            status=RunStatus.COMPLETED,
            phase_records=[
                RunPhaseRecord(
                    phase_name="Stage 2",
                    ordinal=2,
                    phase_key="entity_discovery",
                    status=RunStatus.COMPLETED,
                    output_artifact_ids=[parent_art.artifact_id],
                )
            ],
            usage_summary=RunUsageSummary(billed_prompt_tokens=10, prompt_tokens=10),
        )
    )
    manifest_store.write_manifest(
        RunManifest(
            run_id="run-child",
            parent_run_id="run-parent",
            status=RunStatus.COMPLETED,
            phase_records=[
                RunPhaseRecord(
                    phase_name="Stage 2",
                    ordinal=2,
                    phase_key="entity_discovery",
                    status=RunStatus.COMPLETED,
                    reused=True,
                    output_artifact_ids=[parent_art.artifact_id],
                ),
                RunPhaseRecord(
                    phase_name="Stage 5",
                    ordinal=5,
                    phase_key="entity_maturation",
                    status=RunStatus.COMPLETED,
                    reused=False,
                    output_artifact_ids=[child_art.artifact_id],
                ),
            ],
            usage_summary=RunUsageSummary(billed_prompt_tokens=20, prompt_tokens=20),
        )
    )

    loader = RunSnapshotLoader(
        manifest_reader=JsonRunManifestReader(runs_dir),
        artifact_reader=JsonArtifactReader(artifacts_dir),
    )
    child_snap = await loader.load_snapshot("run-child")
    assert len(child_snap.knowledge_graph.entities()) == 1
    assert child_snap.knowledge_graph.entities()[0].is_mature is True
    assert (
        child_snap.knowledge_graph.entities()[0].description
        == "Matured description from Stage 5"
    )

    # Case B: Within a single run on disk, pass1 ("...::pass1.json") sorts alphabetically BEFORE "...::phase4_maturation.json"
    single_stage5 = build_linked_entity_artifact(
        mat_ent,
        [],
        run_id="run-refined",
        phase_name="Stage 5",
        method="m5",
        phase_tag="phase4_maturation",
    )
    single_pass1 = build_linked_entity_artifact(
        pass1_ent,
        [],
        run_id="run-refined",
        phase_name="ClosedLoopRefinement",
        method="refiner",
        refinement_pass=1,
    )
    await artifact_store.write_artifact(single_stage5)
    await artifact_store.write_artifact(single_pass1)
    manifest_store.write_manifest(
        RunManifest(
            run_id="run-refined",
            status=RunStatus.COMPLETED,
            phase_records=[
                RunPhaseRecord(
                    phase_name="Stage 5",
                    ordinal=5,
                    phase_key="entity_maturation",
                    status=RunStatus.COMPLETED,
                    output_artifact_ids=[single_stage5.artifact_id],
                ),
                RunPhaseRecord(
                    phase_name="ClosedLoopRefinement",
                    ordinal=9,
                    phase_key="refinement",
                    status=RunStatus.COMPLETED,
                    refinement_pass=1,
                    output_artifact_ids=[single_pass1.artifact_id],
                ),
            ],
            usage_summary=RunUsageSummary(billed_prompt_tokens=30, prompt_tokens=30),
        )
    )
    refined_snap = await loader.load_snapshot("run-refined")
    assert (
        refined_snap.knowledge_graph.entities()[0].description
        == "Refined Pass-1 description"
    )


@pytest.mark.asyncio
async def test_run_from_stage_with_execution_result_hydrates_cleanly(
    tmp_path: Path,
) -> None:
    """Verify real ArtifactExecutionEngine.run_from_stage() ExecutionResult passes RunSnapshotLoader verification."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"

    manifest_store = JsonRunManifestStore(runs_dir)
    artifact_store = JsonArtifactStore(artifacts_dir)
    usage_obs = UsageTelemetryObserver()
    emitter = SimpleEventEmitter()
    emitter.register_observer(usage_obs)

    config = PipelineConfig(quality_gates=QualityGatesConfig(enabled=False))
    config.execution.runs_dir = str(runs_dir)
    config.execution.artifacts_dir = str(artifacts_dir)

    workflow = WorkflowDAG(
        phases=[
            _StubStageRunner(name="Stage 1: Ingestion", phase_key="ingestion"),
            _StubStageRunner(name="Stage 2: Discovery", phase_key="entity_discovery"),
            _StubStageRunner(name="Stage 3: Global", phase_key="global_relations"),
        ]
    )
    engine = ArtifactExecutionEngine(
        workflow=workflow,
        config=config,
        event_emitter=emitter,
        manifest_store=manifest_store,
        artifact_store=artifact_store,
        usage_observer=usage_obs,
    )
    base_res = await engine.run(
        PipelineInput(source_paths=["live.md"]), run_id="run-base-ablation"
    )
    assert base_res.manifest.status == RunStatus.COMPLETED

    child_res = await engine.run_from_stage(
        "global_relations",
        input=PipelineInput(source_paths=["live.md"]),
        run_id="run-variant-ablation",
        parent_run_id="run-base-ablation",
    )
    assert child_res.manifest.status == RunStatus.COMPLETED
    assert child_res.report.reused_phase_ordinals == [1, 2]

    loader = RunSnapshotLoader(
        manifest_reader=JsonRunManifestReader(runs_dir),
        artifact_reader=JsonArtifactReader(artifacts_dir),
    )
    snap = await loader.load_snapshot(
        "run-variant-ablation", execution_result=child_res
    )
    assert len(snap.grounding.documents()) == 1
    assert len(snap.knowledge_graph.entities()) == 2
    assert len(snap.knowledge_graph.triples("global")) == 1
