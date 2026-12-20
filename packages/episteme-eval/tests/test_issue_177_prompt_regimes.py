"""Deterministic tests for ISSUE-177 ``PromptRegime``, lock validation, and transfer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.artifacts import ArtifactEnvelope, ArtifactKind
from episteme_contracts.domain import L1Chunk, L1Document, L2Entity, L2Triple
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    EvaluationDomain,
    FewShotExemplar,
    PromptLockManifest,
    ProvenanceBinding,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import ExecutionResult, RunManifest, RunReport, RunStatus
from episteme_contracts.schema import SchemaConfig
from episteme_eval import StrictExactTripleEvaluator
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.benchmarks.abstrct import ABSTRCT_SCHEMA
from episteme_eval.benchmarks.arg_microtexts import ARG_MICROTEXTS_SCHEMA
from episteme_eval.hydration.loader import RunSnapshotLoader
from episteme_eval.hydration.views import SnapshotKnowledgeGraphView
from episteme_eval.orchestration.suite_builder import EvaluationSuiteBuilder
from episteme_eval.orchestration.transfer import (
    CrossSchemaTransferRunner,
    DomainTransferSplit,
)
from pydantic import ValidationError


class _InMemoryManifestStore:
    """Minimal ``RunManifestReader`` storing manifests in memory."""

    def __init__(self) -> None:
        self._manifests: dict[str, RunManifest] = {}

    def save(self, manifest: RunManifest) -> None:
        """Persist a manifest in memory."""
        self._manifests[manifest.run_id] = manifest

    def read_manifest(self, run_id: str) -> RunManifest | None:
        """Load a previously saved manifest by ``run_id``."""
        return self._manifests.get(run_id)

    def list_manifests(self) -> list[RunManifest]:
        """List all persisted run manifests."""
        return list(self._manifests.values())


class _InMemoryArtifactStore:
    """Minimal ``ArtifactReader`` storing envelopes in memory."""

    def __init__(self) -> None:
        self._artifacts: dict[str, list[ArtifactEnvelope]] = {}
        self._by_id: dict[str, ArtifactEnvelope] = {}

    def save_run(self, run_id: str, envelopes: list[ArtifactEnvelope]) -> None:
        """Persist artifact envelopes for a run."""
        self._artifacts[run_id] = list(envelopes)
        for env in envelopes:
            self._by_id[env.artifact_id] = env

    async def get_artifact(self, artifact_id: str) -> ArtifactEnvelope | None:
        """Retrieve a single artifact envelope by ``artifact_id``."""
        return self._by_id.get(artifact_id)

    async def list_run_artifacts(self, run_id: str) -> list[ArtifactEnvelope]:
        """List all envelopes recorded for ``run_id``."""
        return list(self._artifacts.get(run_id, []))

    async def list_conformal_decisions(self, run_id: str) -> list[Any]:
        """Return empty conformal decision records for ``run_id``."""
        return []


class _FrozenPromptStubPipeline:
    """Minimal ``RunnablePipeline`` emitting deterministic prompt fingerprints."""

    def __init__(
        self,
        *,
        schema: SchemaConfig,
        manifest_store: _InMemoryManifestStore,
        artifact_store: _InMemoryArtifactStore,
        prompt_fps: dict[str, str],
    ) -> None:
        self.schema = schema
        self.manifest_store = manifest_store
        self.artifact_store = artifact_store
        self.prompt_fps = dict(prompt_fps)

    async def run(
        self, pipeline_input: PipelineInput, run_id: str | None = None
    ) -> ExecutionResult:
        """Emit a deterministic completed ``ExecutionResult`` with L2 artifacts."""
        rid = run_id or f"run-{self.schema.version}"
        doc = L1Document(
            id="d1",
            title="d1",
            source_path="d1.txt",
            chapter_count=1,
            chunk_count=1,
        )
        chunk = L1Chunk(
            id="c1",
            text="Aspirin treats pain.",
            source_doc_id="d1",
            sequence_index=0,
            token_count=3,
        )
        e1 = L2Entity(id="e1", name="Aspirin", label="Concept")
        e2 = L2Entity(id="e2", name="Pain", label="Concept")
        triple = L2Triple(
            subject_id="e1",
            predicate="IMPLIES",
            object_id="e2",
            confidence=0.9,
            scope="global",
        )
        manifest = RunManifest(
            run_id=rid,
            status=RunStatus.COMPLETED,
            schema_version=self.schema.version,
            schema_fingerprint=stable_fingerprint(self.schema.model_dump(mode="json")),
            prompts_fingerprints=dict(self.prompt_fps),
        )
        envelopes = [
            ArtifactEnvelope(
                artifact_id=f"{rid}::doc",
                kind=ArtifactKind.DOCUMENT,
                run_id=rid,
                phase_key="ingestion",
                phase_name="ingestion",
                method="stub",
                payload=doc.model_dump(mode="json"),
            ),
            ArtifactEnvelope(
                artifact_id=f"{rid}::chunk",
                kind=ArtifactKind.CHUNK,
                run_id=rid,
                phase_key="ingestion",
                phase_name="ingestion",
                method="stub",
                payload=chunk.model_dump(mode="json"),
            ),
            ArtifactEnvelope(
                artifact_id=f"{rid}::e1",
                kind=ArtifactKind.LINKED_ENTITY,
                run_id=rid,
                phase_key="entity_consolidation",
                phase_name="entity_consolidation",
                method="stub",
                payload=e1.model_dump(mode="json"),
            ),
            ArtifactEnvelope(
                artifact_id=f"{rid}::e2",
                kind=ArtifactKind.LINKED_ENTITY,
                run_id=rid,
                phase_key="entity_consolidation",
                phase_name="entity_consolidation",
                method="stub",
                payload=e2.model_dump(mode="json"),
            ),
            ArtifactEnvelope(
                artifact_id=f"{rid}::t1",
                kind=ArtifactKind.GLOBAL_RELATION,
                run_id=rid,
                phase_key="global_relations",
                phase_name="global_relations",
                method="stub",
                payload=triple.model_dump(mode="json"),
            ),
        ]
        self.manifest_store.save(manifest)
        self.artifact_store.save_run(rid, envelopes)
        return ExecutionResult(
            manifest=manifest,
            report=RunReport(
                run_id=rid,
                status=RunStatus.COMPLETED,
                manifest=manifest,
            ),
        )


def test_benchmark_manifest_enforces_prompt_regime_and_baseline_parity() -> None:
    """Verify ``BenchmarkRunManifestConfig`` enforces required regime, parity, and leakage checks."""
    # Missing prompt_regime fails validation
    with pytest.raises(ValidationError):
        BenchmarkRunManifestConfig(benchmark_id="arg_microtexts")  # type: ignore[call-arg]

    # zero_tuning_schema_only forbids few-shots and per-benchmark task framing
    exemplar = FewShotExemplar(
        source_split="dev",
        doc_id="dev_001",
        input_text="Example premise.",
        expected_output={"label": "Claim"},
    )
    with pytest.raises(ValidationError, match="forbids few-shot exemplars"):
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="zero_tuning_schema_only",
            few_shot_exemplars=(exemplar,),
        )
    with pytest.raises(ValidationError, match="forbids per-benchmark task framing"):
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="zero_tuning_schema_only",
            episteme_task_framing="Custom task framing for Arg-Microtexts.",
        )
    with pytest.raises(ValidationError, match="forbids per-benchmark task framing"):
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="zero_tuning_schema_only",
            baseline_task_framing="Custom baseline framing for Arg-Microtexts.",
        )

    # Test-split exemplar is rejected at schema validation time
    with pytest.raises(ValidationError):
        FewShotExemplar(
            source_split="test",  # type: ignore[arg-type]
            doc_id="test_001",
            input_text="Leaked text.",
            expected_output="Claim",
        )

    # dev_adapted_prompt requires Tier-1 baseline prompt declaration
    with pytest.raises(ValidationError, match="Tier-1 baseline prompt parity"):
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="dev_adapted_prompt",
            episteme_prompt_fp="a" * 64,
        )

    # dev_adapted_prompt with few-shots requires matching baseline few-shots (both directions)
    with pytest.raises(ValidationError, match="identical dev/train few-shot exemplars"):
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="dev_adapted_prompt",
            episteme_prompt_fp="a" * 64,
            baseline_prompt_fp="b" * 64,
            few_shot_exemplars=(exemplar,),
        )
    with pytest.raises(ValidationError, match="identical dev/train few-shot exemplars"):
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="dev_adapted_prompt",
            episteme_prompt_fp="a" * 64,
            baseline_prompt_fp="b" * 64,
            few_shot_exemplars=(),
            baseline_few_shot_exemplars=(exemplar,),
        )

    other_exemplar = FewShotExemplar(
        source_split="dev",
        doc_id="dev_002",
        input_text="Different premise.",
        expected_output={"label": "Opponent"},
    )
    with pytest.raises(ValidationError, match="identical dev/train few-shot exemplars"):
        BenchmarkRunManifestConfig(
            benchmark_id="arg_microtexts",
            prompt_regime="dev_adapted_prompt",
            episteme_prompt_fp="a" * 64,
            baseline_prompt_fp="b" * 64,
            few_shot_exemplars=(exemplar,),
            baseline_few_shot_exemplars=(other_exemplar,),
        )

    # Valid dev_adapted_prompt config builds lock and detects test overlap
    valid_cfg = BenchmarkRunManifestConfig(
        benchmark_id="arg_microtexts",
        prompt_regime="dev_adapted_prompt",
        prompt_profile_name="arg_microtexts_dev_v1",
        episteme_prompt_fp="a" * 64,
        baseline_prompt_fp="b" * 64,
        few_shot_exemplars=(exemplar,),
        baseline_few_shot_exemplars=(exemplar,),
    )
    valid_cfg.validate_no_test_leakage({"test_001", "test_002"})
    with pytest.raises(ValueError, match="Test-split leakage detected"):
        valid_cfg.validate_no_test_leakage({"test_001", "dev_001"})

    lock = valid_cfg.build_prompt_lock()
    assert isinstance(lock, PromptLockManifest)
    assert lock.prompt_regime == "dev_adapted_prompt"
    assert lock.episteme_prompt_fp == "a" * 64
    assert lock.baseline_prompt_fp == "b" * 64
    assert lock.few_shot_split == "dev"
    assert lock.few_shot_doc_ids == ("dev_001",)
    with pytest.raises(ValueError, match="Test-split leakage detected"):
        lock.validate_against_test_split(["dev_001"])

    # Valid zero_tuning_schema_only config builds lock without baseline_prompt_fp
    zt_cfg = BenchmarkRunManifestConfig(
        benchmark_id="redocred",
        prompt_regime="zero_tuning_schema_only",
        prompt_profile_name="prompts_domain_neutral",
        episteme_prompt_fp="c" * 64,
    )
    zt_lock = zt_cfg.build_prompt_lock()
    assert zt_lock.prompt_regime == "zero_tuning_schema_only"
    assert zt_lock.episteme_prompt_fp == "c" * 64
    assert zt_lock.baseline_prompt_fp is None
    assert zt_lock.few_shot_doc_ids == ()

    # ProvenanceBinding carries optional prompt regime metadata
    prov = ProvenanceBinding(
        run_id="r1",
        prompt_regime="dev_adapted_prompt",
        episteme_prompt_fp="a" * 64,
        baseline_prompt_fp="b" * 64,
    )
    assert prov.prompt_regime == "dev_adapted_prompt"
    assert prov.episteme_prompt_fp == "a" * 64
    assert prov.baseline_prompt_fp == "b" * 64


@pytest.mark.asyncio
async def test_cross_schema_transfer_runner_verifies_frozen_prompt_regime(
    tmp_path: Path,
) -> None:
    """Verify ``CrossSchemaTransferRunner`` enforces ``zero_tuning_schema_only`` across disjoint schemas."""
    doc = tmp_path / "doc.txt"
    doc.write_text("Aspirin treats pain.", encoding="utf-8")

    manifest_store = _InMemoryManifestStore()
    artifact_store = _InMemoryArtifactStore()
    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
    )
    frozen_prompt_fps = {
        "entity_discovery.ner_extraction": stable_fingerprint("frozen-ner"),
        "argument_mining.acc_classification": stable_fingerprint("frozen-acc"),
        "argument_mining.arc_classification": stable_fingerprint("frozen-arc"),
    }

    def _pipe_factory(schema: SchemaConfig) -> Any:
        return _FrozenPromptStubPipeline(
            schema=schema,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
            prompt_fps=frozen_prompt_fps,
        )

    def _suite_factory(schema: SchemaConfig) -> Any:
        return (
            EvaluationSuiteBuilder()
            .with_snapshot_loader(loader)
            .with_aligner(
                OptimalBipartiteTripleAligner(
                    domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                    schema=schema,
                    node_sim_threshold=0.55,
                )
            )
            .with_evaluator(StrictExactTripleEvaluator(schema=schema))
            .build()
        )

    gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", name="Aspirin", label="Concept"),
            L2Entity(id="g2", name="Pain", label="Concept"),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="IMPLIES",
                object_id="g2",
                confidence=0.9,
                scope="global",
            )
        ],
    )

    runner = CrossSchemaTransferRunner(snapshot_loader=loader)
    report = await runner.run_transfer(
        source=DomainTransferSplit(
            dataset_id="arg_microtexts",
            schema=ARG_MICROTEXTS_SCHEMA,
            pipeline_input=PipelineInput(source_paths=[str(doc)]),
            references={EvaluationDomain.KNOWLEDGE_GRAPH: gold},
        ),
        target=DomainTransferSplit(
            dataset_id="abstrct",
            schema=ABSTRCT_SCHEMA,
            pipeline_input=PipelineInput(source_paths=[str(doc)]),
            references={EvaluationDomain.KNOWLEDGE_GRAPH: gold},
        ),
        pipeline_factory=_pipe_factory,
        suite_factory=_suite_factory,
        primary_metric_name="t_f1",
        prompt_regime="zero_tuning_schema_only",
    )
    assert report.prompts_frozen_verified is True
    assert report.prompt_regime == "zero_tuning_schema_only"
    assert report.episteme_prompt_fp is not None
    assert len(report.episteme_prompt_fp) == 64

    with pytest.raises(ValueError, match="zero_tuning_schema_only"):
        await runner.run_transfer(
            source=DomainTransferSplit(
                dataset_id="arg_microtexts",
                schema=ARG_MICROTEXTS_SCHEMA,
                pipeline_input=PipelineInput(source_paths=[str(doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: gold},
            ),
            target=DomainTransferSplit(
                dataset_id="abstrct",
                schema=ABSTRCT_SCHEMA,
                pipeline_input=PipelineInput(source_paths=[str(doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: gold},
            ),
            pipeline_factory=_pipe_factory,
            suite_factory=_suite_factory,
            primary_metric_name="t_f1",
            prompt_regime="dev_adapted_prompt",
        )
