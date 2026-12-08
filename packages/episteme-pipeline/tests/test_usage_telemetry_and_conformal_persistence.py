"""Unit tests for UsageTelemetryObserver, StoragePorts injection, and ConformalDecisionRecord persistence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.domain import L1Chunk, L1Document
from episteme_contracts.evaluation import ConformalDecisionRecord
from episteme_contracts.events import LLMGenerationCompleted, PhaseCompleted
from episteme_contracts.fingerprint import find_components
from episteme_contracts.protocols.decision import DecisionNoulResult, DecisionScore
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import RunStatus
from episteme_pipeline.artifacts.builders import (
    build_chunk_artifact,
    build_document_artifact,
)
from episteme_pipeline.artifacts.execution import ArtifactCollection
from episteme_pipeline.artifacts.store import InMemoryArtifactStore, JsonArtifactStore
from episteme_pipeline.config import PipelineConfig, QualityGatesConfig
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.events import (
    SimpleEventEmitter,
    UsageTelemetryObserver,
    use_event_emitter,
)
from episteme_pipeline.llm.cache import DiskCachedStructuredLLM
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.runs.persistence import InMemoryRunManifestStore
from episteme_pipeline.runtime.execution_engine import ArtifactExecutionEngine
from episteme_pipeline.runtime.pipeline_factory import PipelineFactory
from episteme_pipeline.runtime.ports import ModelPorts, StoragePorts
from episteme_pipeline.runtime.workflow_dag import WorkflowDAG
from pydantic import BaseModel


class _DummyStructuredOut(BaseModel):
    label: str = "ok"


class _StubBaseLLM:
    model_name = "gpt-4o-mini"

    def __init__(self) -> None:
        self.calls = 0

    async def predict_structured(
        self,
        output_cls: type[_DummyStructuredOut],
        prompt_bundle: Any,
        strategy: Any = "direct_constrained",
        fallback_behavior: Any = "retry_then_omit",
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> _DummyStructuredOut:
        from episteme_pipeline.events.context import get_event_emitter

        self.calls += 1
        get_event_emitter().emit(
            LLMGenerationCompleted(
                model_name="gpt-4o-mini",
                prompt=str(prompt_bundle),
                output_text='{"label":"ok"}',
                output_json={"label": "ok"},
                prompt_tokens=100,
                completion_tokens=20,
                total_tokens=120,
                duration_seconds=0.05,
                cached=False,
            )
        )
        return output_cls(label="ok")

    async def predict_text(
        self,
        prompt: Any,
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> str:
        return "ok"


class _StubInnerDecisionEngine:
    name = "stub_jev"

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_StubInnerDecisionEngine"}

    async def evaluate_noul(
        self, state: str | dict[str, Any] | list[Any], question: str
    ) -> DecisionNoulResult:
        return DecisionNoulResult(
            passed=True, probability=0.95, empirical_accuracy=0.95
        )

    async def evaluate_choice(
        self,
        state: str | dict[str, Any] | list[Any],
        question: str,
        options: list[str] | dict[str, str],
        alpha: float | None = None,
    ) -> DecisionScore:
        opts = list(options.keys()) if isinstance(options, dict) else list(options)
        selected = opts[0] if opts else "NONE"
        return DecisionScore(
            selected_option=selected,
            class_probability=0.9,
            empirical_accuracy=0.91,
            probabilities={selected: 0.9},
            prediction_set=[selected],
        )

    async def evaluate_score(
        self,
        state: str | dict[str, Any] | list[Any],
        question: str,
        levels: list[int | str],
    ) -> DecisionScore:
        selected = str(levels[0]) if levels else "0"
        return DecisionScore(
            selected_option=selected,
            class_probability=0.85,
            empirical_accuracy=0.88,
            probabilities={selected: 0.85},
            prediction_set=[selected],
        )


class _StubPhaseRunner(PhaseRunner[PipelineInput]):
    name = "Phase 1: Ingestion"
    phase_name = "Phase 1: Ingestion"
    phase_key = "ingestion"
    input_view = None

    def __init__(self, decision_engine: ObservableDecisionEngine) -> None:
        self.decision_engine = decision_engine

    async def run(self, phase_input: PipelineInput, context: Any) -> ArtifactCollection:
        from episteme_pipeline.events.context import get_event_emitter

        await self.decision_engine.evaluate_choice(
            {"item": "x"},
            "Select relation",
            ["SUPPORTS_ARG", "ATTACKS"],
            task_id="p4_arc",
            language="en",
        )
        get_event_emitter().emit(
            LLMGenerationCompleted(
                model_name="gpt-4o-mini",
                prompt="Extract entities from Newton Principia.",
                output_text='{"entities":["Newton"]}',
                prompt_tokens=200,
                completion_tokens=40,
                total_tokens=240,
                duration_seconds=0.1,
                cached=False,
            )
        )
        doc = L1Document(
            id="doc-1",
            title="Test",
            source_path=phase_input.source_paths[0]
            if phase_input.source_paths
            else "doc.md",
            chapter_count=1,
            chunk_count=1,
        )
        chunk = L1Chunk(
            id="chunk-1",
            text="Newton formulated mechanics.",
            source_doc_id="doc-1",
            sequence_index=0,
            token_count=4,
        )
        return ArtifactCollection(
            [
                build_document_artifact(
                    doc,
                    run_id=context.run_id,
                    phase_name=self.name,
                    method="stub_ingestion",
                ),
                build_chunk_artifact(
                    chunk,
                    run_id=context.run_id,
                    phase_name=self.name,
                    method="stub_ingestion",
                ),
            ]
        )


@pytest.mark.asyncio
async def test_usage_telemetry_observer_distinguishes_billed_vs_cached_tokens(
    tmp_path: Path,
) -> None:
    """Verify UsageTelemetryObserver tracks billed vs. cached tokens/USD including cache hits."""
    obs = UsageTelemetryObserver()
    emitter = SimpleEventEmitter()
    emitter.register_observer(obs)

    stub = _StubBaseLLM()
    cached_llm = DiskCachedStructuredLLM(stub, cache_dir=tmp_path / "llm_cache")

    with use_event_emitter(emitter):
        # Miss -> billed=True
        await cached_llm.predict_structured(
            _DummyStructuredOut, "Prompt: {x}", x="hello"
        )
        # Hit -> cached=True with 0 tokens in event, estimated logically by observer
        await cached_llm.predict_structured(
            _DummyStructuredOut, "Prompt: {x}", x="hello"
        )
        emitter.emit(
            PhaseCompleted(
                phase_name="Phase 1: Ingestion",
                duration_seconds=0.42,
                artifact_count=2,
                success=True,
            )
        )

    assert stub.calls == 1
    summary = obs.build_usage_summary()
    assert summary.billed_prompt_tokens == 100
    assert summary.billed_completion_tokens == 20
    assert summary.cached_llm_hits == 1
    assert summary.cached_prompt_tokens > 0
    assert summary.cached_completion_tokens > 0
    assert summary.prompt_tokens == (
        summary.billed_prompt_tokens + summary.cached_prompt_tokens
    )
    assert summary.completion_tokens == (
        summary.billed_completion_tokens + summary.cached_completion_tokens
    )
    assert summary.estimated_billed_cost_usd > 0.0
    assert summary.estimated_total_cost_usd > summary.estimated_billed_cost_usd
    assert summary.stage_latencies_seconds["Phase 1: Ingestion"] == pytest.approx(0.42)


def test_pipeline_builder_registers_usage_observer_and_is_fingerprint_excluded(
    tmp_path: Path,
) -> None:
    """Verify PipelineFactory registers UsageTelemetryObserver by default without altering fingerprints."""
    config = PipelineConfig(quality_gates=QualityGatesConfig(enabled=False))
    config.execution.runs_dir = str(tmp_path / "runs")
    config.execution.artifacts_dir = str(tmp_path / "artifacts")

    class _DummyEmbedder:
        async def aget_text_embedding(self, text: str) -> list[float]:
            return [1.0, 0.0]

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    class _DummyReranker:
        def fingerprint(self) -> str:
            return "reranker-fp"

        async def score_relation(self, *args: Any, **kwargs: Any) -> float:
            return 0.5

    components = PipelineFactory.resolve_components(
        config=config,
        models=ModelPorts(
            llm=_StubBaseLLM(),
            embedding_model=_DummyEmbedder(),
            relation_reranker=_DummyReranker(),
        ),
        storage=StoragePorts(),
    )
    assert isinstance(components.usage_observer, UsageTelemetryObserver)
    assert isinstance(components.event_emitter, SimpleEventEmitter)
    assert components.usage_observer in components.event_emitter._observers
    # FingerprintExcluded prevents observer from entering component discovery
    assert "usage_observer" not in find_components(components)


@pytest.mark.asyncio
async def test_in_memory_stores_and_conformal_decision_persistence(
    tmp_path: Path,
) -> None:
    """Verify StoragePorts store injection, RunManifest.usage_summary, and conformal persistence."""
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()
    obs = UsageTelemetryObserver()
    emitter = SimpleEventEmitter()
    emitter.register_observer(obs)

    decision_engine = ObservableDecisionEngine(
        inner=_StubInnerDecisionEngine(),
        stochastic_audit_rate=0.0,
        seed=42,
    )
    config = PipelineConfig(quality_gates=QualityGatesConfig(enabled=False))
    config.execution.runs_dir = str(tmp_path / "runs")
    config.execution.artifacts_dir = str(tmp_path / "artifacts")

    engine = ArtifactExecutionEngine(
        workflow=WorkflowDAG(phases=[_StubPhaseRunner(decision_engine)]),
        config=config,
        event_emitter=emitter,
        decision_engine=decision_engine,
        manifest_store=manifest_store,
        artifact_store=artifact_store,
        usage_observer=obs,
    )
    result = await engine.run(
        PipelineInput(source_paths=["doc.md"]), run_id="run-mem-1"
    )
    assert result.manifest.status == RunStatus.COMPLETED
    assert result.manifest.usage_summary is not None
    assert result.manifest.usage_summary.billed_prompt_tokens == 200
    assert result.manifest.usage_summary.billed_completion_tokens == 40
    assert result.manifest.decision_metrics is not None
    assert result.manifest.decision_metrics["total_decisions"] == 1
    assert result.manifest.decision_metrics["fast_exit_count"] == 1

    persisted_manifest = manifest_store.read_manifest("run-mem-1")
    assert persisted_manifest is not None
    assert persisted_manifest.usage_summary == result.manifest.usage_summary

    persisted_records = await artifact_store.list_conformal_decisions("run-mem-1")
    assert len(persisted_records) == 1
    assert persisted_records[0].task_id == "p4_arc"
    assert persisted_records[0].fast_exit is True

    # Also verify JsonArtifactStore round-trips conformal_decisions.jsonl cleanly
    json_store = JsonArtifactStore(tmp_path / "json_artifacts")
    rec = ConformalDecisionRecord(
        record_id="r-1",
        phase_key="argument_mining",
        task_id="p4_arc",
        item_id="hash-1",
        prediction_set=("SUPPORTS_ARG",),
        selected_value="SUPPORTS_ARG",
        fast_exit=True,
    )
    await json_store.write_conformal_decisions("run-disk-1", [rec])
    loaded = await json_store.list_conformal_decisions("run-disk-1")
    assert loaded == [rec]


@pytest.mark.asyncio
async def test_hundred_percent_cached_run_computes_cost_and_model_pricing(
    tmp_path: Path,
) -> None:
    """Verify a fresh UsageTelemetryObserver on a 100%-cached run still prices tokens using model_name."""
    stub = _StubBaseLLM()
    cached_llm = DiskCachedStructuredLLM(stub, cache_dir=tmp_path / "llm_cache")
    await cached_llm.predict_structured(_DummyStructuredOut, "Prompt: {x}", x="cached")
    assert stub.calls == 1

    fresh_obs = UsageTelemetryObserver()
    emitter = SimpleEventEmitter()
    emitter.register_observer(fresh_obs)

    with use_event_emitter(emitter):
        await cached_llm.predict_structured(
            _DummyStructuredOut, "Prompt: {x}", x="cached"
        )

    assert stub.calls == 1
    summary = fresh_obs.build_usage_summary()
    assert summary.cached_llm_hits == 1
    assert summary.billed_prompt_tokens == 0
    assert summary.cached_prompt_tokens > 0
    assert summary.estimated_billed_cost_usd == 0.0
    assert summary.estimated_total_cost_usd > 0.0
    assert "gpt-4o-mini" in summary.model_pricing_metadata
    assert all(len(k) < 64 for k in summary.model_pricing_metadata)


@pytest.mark.asyncio
async def test_conformal_propensity_non_singleton_empty_set_and_document_id(
    tmp_path: Path,
) -> None:
    """Verify non-singleton propensity=1.0, empty-set escalation, and document_id propagation."""

    class _MixedSetEngine:
        name = "mixed_jev"

        async def evaluate_noul(
            self, state: str | dict[str, Any] | list[Any], question: str
        ) -> DecisionNoulResult:
            return DecisionNoulResult(
                passed=True, probability=0.9, empirical_accuracy=0.9
            )

        async def evaluate_choice(
            self,
            state: str | dict[str, Any] | list[Any],
            question: str,
            options: list[str] | dict[str, str],
            alpha: float | None = None,
        ) -> DecisionScore:
            return DecisionScore(
                selected_option="A",
                class_probability=0.5,
                empirical_accuracy=0.5,
                probabilities={"A": 0.5, "B": 0.5},
                prediction_set=["A", "B"],
            )

        async def evaluate_score(
            self,
            state: str | dict[str, Any] | list[Any],
            question: str,
            levels: list[int | str],
        ) -> DecisionScore:
            return DecisionScore(
                selected_option="1",
                class_probability=0.1,
                empirical_accuracy=0.1,
                probabilities={"1": 0.1},
                prediction_set=[],
            )

    obs = UsageTelemetryObserver()
    emitter = SimpleEventEmitter()
    emitter.register_observer(obs)

    engine = ObservableDecisionEngine(
        inner=_MixedSetEngine(),
        stochastic_audit_rate=0.5,
        seed=42,
        task_id="p4_arc",
        language="en",
    )

    with use_event_emitter(emitter):
        for idx in range(6):
            await engine.evaluate_choice(
                {"idx": idx},
                "Select stance",
                ["A", "B"],
                document_id=f"doc-{idx}",
            )
        await engine.evaluate_score(
            {"ood": True},
            "Rate",
            [1, 2],
            document_id="doc-ood",
        )

    records = engine.consume_decision_records()
    ambiguous_recs = [r for r in records if len(r.prediction_set) == 2]
    assert len(ambiguous_recs) == 6
    for idx, rec in enumerate(ambiguous_recs):
        assert rec.audited is False
        assert rec.fast_exit is False
        assert rec.escalated_to_system2 is True
        assert rec.propensity_score == pytest.approx(1.0)
        assert rec.document_id == f"doc-{idx}"

    empty_rec = records[-1]
    assert empty_rec.prediction_set == ()
    assert empty_rec.audited is False
    assert empty_rec.fast_exit is False
    assert empty_rec.escalated_to_system2 is True
    assert empty_rec.propensity_score == pytest.approx(1.0)
    assert empty_rec.document_id == "doc-ood"

    obs_records = obs.get_conformal_decision_records()
    assert len(obs_records) == 7
    assert obs_records[-1].prediction_set == ()
    assert obs_records[-1].escalated_to_system2 is True

    json_store = JsonArtifactStore(tmp_path / "doc_id_artifacts")
    await json_store.write_conformal_decisions("run-doc-id", records)
    reloaded = await json_store.list_conformal_decisions("run-doc-id")
    assert reloaded == records


def test_pipeline_builder_with_storage_injects_stores_and_usage_observer(
    tmp_path: Path,
) -> None:
    """Verify Pipeline.builder().with_storage(...) wires manifest/artifact stores and UsageTelemetryObserver."""
    config = PipelineConfig(quality_gates=QualityGatesConfig(enabled=False))
    config.execution.runs_dir = str(tmp_path / "runs")
    config.execution.artifacts_dir = str(tmp_path / "artifacts")

    class _DummyEmbedder:
        async def aget_text_embedding(self, text: str) -> list[float]:
            return [1.0, 0.0]

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    class _DummyReranker:
        def fingerprint(self) -> str:
            return "reranker-fp"

        async def score_relation(self, *args: Any, **kwargs: Any) -> float:
            return 0.5

    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()
    pipeline = (
        Pipeline.builder(
            config=config,
            models=ModelPorts(
                llm=_StubBaseLLM(),
                embedding_model=_DummyEmbedder(),
                relation_reranker=_DummyReranker(),
            ),
        )
        .with_storage(
            StoragePorts(
                manifest_store=manifest_store,
                artifact_store=artifact_store,
            )
        )
        .build()
    )
    assert pipeline.manifest_store is manifest_store
    assert pipeline.artifact_store is artifact_store
    assert isinstance(pipeline.engine.usage_observer, UsageTelemetryObserver)
