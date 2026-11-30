"""Unit and integration tests for component fingerprinting and tree discovery.

Grounding & Verification:
- Verifies that any object implementing the ``Fingerprintable`` protocol
  is automatically discovered across phase runners and nested composite subgraphs.
- Verifies that DecisionEngine, ModalStrengthResolver, rerankers, and extractors
  participate in deterministic manifest fingerprinting and cache invalidation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest
from episteme_contracts.fingerprint import (
    Fingerprintable,
    FingerprintExcluded,
    find_components,
    is_component,
)
from episteme_contracts.runs import (
    RunManifest,
    RunPhaseRecord,
    RunStatus,
)
from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    ArtifactExecutionContext,
)
from episteme_pipeline.config import HermeneuticRefinementConfig, PipelineConfig
from episteme_pipeline.decision.jev_client import LayaDecisionEngine
from episteme_pipeline.decision.mock import MockJevDecisionEngine
from episteme_pipeline.decision.modal_resolver import (
    DecisionEngineModalResolver,
    HybridModalResolver,
    StructuralistModalResolver,
)
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.runs.fingerprints import fingerprint_method
from episteme_pipeline.runtime.ports import ModelPorts
from pydantic import BaseModel


class CustomLeafComponent:
    """Mock leaf component implementing Fingerprintable."""

    def __init__(self, model_id: str, threshold: float = 0.5) -> None:
        self.model_id = model_id
        self.threshold = threshold

    def fingerprint(self) -> dict[str, Any]:
        return {
            "class": self.__class__.__name__,
            "model_id": self.model_id,
            "threshold": self.threshold,
        }


class CustomCompositeComponent:
    """Mock composite component containing nested components."""

    def __init__(self, name: str, sub_component: CustomLeafComponent) -> None:
        self.name = name
        self.sub_component = sub_component


class DummyPhase(PhaseRunner[Any]):
    name = "Phase: Custom Verification"
    phase_key = "phase1"

    def __init__(
        self,
        component_a: Any,
        component_list: list[Any] | None = None,
        component_dict: dict[str, Any] | None = None,
    ) -> None:
        self.component_a = component_a
        self.component_list = component_list or []
        self.component_dict = component_dict or {}

    async def run(
        self, input: Any, context: ArtifactExecutionContext
    ) -> ArtifactCollection:
        return ArtifactCollection([])


def test_is_component_identifies_fingerprintable() -> None:
    leaf = CustomLeafComponent("m1", 0.8)
    assert is_component(leaf) is True
    assert isinstance(leaf, Fingerprintable)


def test_is_component_ignores_primitives() -> None:
    assert is_component("hello") is False
    assert is_component(42) is False
    assert is_component(True) is False
    assert is_component(None) is False


def test_is_component_ignores_pydantic_models() -> None:
    class DummyConfig(BaseModel):
        threshold: float = 0.5
        name: str = "config"

    cfg = DummyConfig()
    assert is_component(cfg) is False


def test_is_component_requires_fingerprintable_protocol() -> None:
    class UnannotatedModel:
        pass

    obj = UnannotatedModel()
    assert is_component(obj) is False

    class AnnotatedComponent:
        def fingerprint(self) -> dict[str, str]:
            return {"type": "annotated"}

    assert is_component(AnnotatedComponent()) is True


def test_is_component_rejects_non_callable_fingerprint() -> None:
    class NonCallableFingerprint:
        fingerprint = "not-a-method"

    obj = NonCallableFingerprint()
    # While PEP 544 @runtime_checkable does shallow attribute existence check,
    # is_component strictly verifies that the fingerprint method is callable.
    assert is_component(obj) is False


def test_find_components_ignores_private_attributes() -> None:
    class RunnerWithPrivate:
        def __init__(self) -> None:
            self._private_comp = CustomLeafComponent("hidden", 0.5)
            self.public_comp = CustomLeafComponent("visible", 0.5)

    discovered = find_components(RunnerWithPrivate())
    assert "public_comp" in discovered
    assert "_private_comp" not in discovered


def test_find_components_handles_mocks_safely() -> None:
    class RunnerWithMocks:
        def __init__(self) -> None:
            self.mock_service = MagicMock()
            self.llm = Mock()
            self.llm.fingerprint = Mock(return_value={"model": "test"})
            self.real_comp = CustomLeafComponent("real", 0.7)

    runner = RunnerWithMocks()
    discovered = find_components(runner)
    assert "llm" in discovered
    assert "real_comp" in discovered
    assert not any("mock_service." in k for k in discovered)
    assert not any("llm." in k for k in discovered)


def test_phase_runner_components_method_delegation() -> None:
    leaf = CustomLeafComponent("bert", 0.8)
    runner = DummyPhase(component_a=leaf)
    comps = runner.components()
    assert "component_a" in comps
    assert comps["component_a"] is leaf


def test_find_components_mixed_collections() -> None:
    leaf = CustomLeafComponent("item", 0.5)

    class RunnerWithMixed:
        def __init__(self) -> None:
            self.items = [1, "text", None, leaf, False]
            self.mapping = {"num": 10, "leaf": leaf, "_priv": leaf}

    discovered = find_components(RunnerWithMixed())
    assert "items[3]" in discovered
    assert discovered["items[3]"] is leaf
    assert len([k for k in discovered if k.startswith("items")]) == 1

    assert "mapping.leaf" in discovered
    assert discovered["mapping.leaf"] is leaf
    assert "mapping._priv" not in discovered


def test_find_components_recursive_discovery() -> None:
    leaf = CustomLeafComponent("bert-base", 0.9)
    composite = CustomCompositeComponent("outer", leaf)
    item_in_list = CustomLeafComponent("list-item", 0.1)
    item_in_dict = CustomLeafComponent("dict-item", 0.2)

    runner = DummyPhase(
        component_a=composite,
        component_list=[item_in_list],
        component_dict={"special": item_in_dict},
    )

    discovered = find_components(runner)

    # Sub-component in composite
    assert "component_a.sub_component" in discovered
    assert discovered["component_a.sub_component"] is leaf

    # Items in lists and dicts
    assert "component_list[0]" in discovered
    assert discovered["component_list[0]"] is item_in_list
    assert "component_dict.special" in discovered
    assert discovered["component_dict.special"] is item_in_dict


def test_find_components_cycle_protection() -> None:
    class CyclicNode:
        def __init__(self) -> None:
            self.child: Any = None

        def fingerprint(self) -> dict[str, Any]:
            return {"class": "CyclicNode"}

    node_a = CyclicNode()
    node_b = CyclicNode()
    node_a.child = node_b
    node_b.child = node_a

    # Should not raise RecursionError
    discovered = find_components(node_a)
    assert len(discovered) > 0


def test_decision_engine_fingerprint_sensitivity() -> None:
    eng1 = LayaDecisionEngine(checkpoint="model-v1", default_confidence_threshold=0.8)
    eng2 = LayaDecisionEngine(checkpoint="model-v1", default_confidence_threshold=0.9)
    eng3 = LayaDecisionEngine(checkpoint="model-v2", default_confidence_threshold=0.8)

    fp1 = fingerprint_method(eng1)
    fp2 = fingerprint_method(eng2)
    fp3 = fingerprint_method(eng3)

    assert fp1 is not None and fp2 is not None and fp3 is not None
    assert fp1 != fp2, "Changing confidence threshold must change fingerprint"
    assert fp1 != fp3, "Changing checkpoint must change fingerprint"


def test_mock_decision_engine_fingerprint_sensitivity() -> None:
    mock1 = MockJevDecisionEngine(default_confidence_threshold=0.85)
    mock2 = MockJevDecisionEngine(default_confidence_threshold=0.95)

    fp1 = fingerprint_method(mock1)
    fp2 = fingerprint_method(mock2)

    assert fp1 is not None and fp2 is not None
    assert fp1 != fp2

    mock1.register_noul_response("test question", probability=0.9)
    fp1_with_rule = fingerprint_method(mock1)
    assert fp1 != fp1_with_rule, "Registering rule must change mock fingerprint"


def test_observable_decision_engine_propagates_fingerprint() -> None:
    inner = MockJevDecisionEngine(default_confidence_threshold=0.85)
    obs1 = ObservableDecisionEngine(inner, stochastic_audit_rate=0.0)
    obs2 = ObservableDecisionEngine(inner, stochastic_audit_rate=0.1)

    fp1 = fingerprint_method(obs1)
    fp2 = fingerprint_method(obs2)

    assert fp1 != fp2, "Changing stochastic audit rate must change fingerprint"

    inner2 = MockJevDecisionEngine(default_confidence_threshold=0.95)
    obs3 = ObservableDecisionEngine(inner2, stochastic_audit_rate=0.0)
    fp3 = fingerprint_method(obs3)

    assert fp1 != fp3, "Changing inner engine must change wrapped fingerprint"


def test_modal_resolver_fingerprint_sensitivity() -> None:
    struct1 = StructuralistModalResolver(default_base_score=0.6)
    struct2 = StructuralistModalResolver(default_base_score=0.7)

    assert fingerprint_method(struct1) != fingerprint_method(struct2)

    eng = MockJevDecisionEngine()
    dec_res1 = DecisionEngineModalResolver(eng, question_template="Q1")
    dec_res2 = DecisionEngineModalResolver(eng, question_template="Q2")

    assert fingerprint_method(dec_res1) != fingerprint_method(dec_res2)

    hybrid1 = HybridModalResolver(
        structural_resolver=struct1, decision_resolver=dec_res1, mode="guardrail"
    )
    hybrid2 = HybridModalResolver(
        structural_resolver=struct1, decision_resolver=dec_res1, mode="convex"
    )

    assert fingerprint_method(hybrid1) != fingerprint_method(hybrid2)


@pytest.mark.asyncio
async def test_pipeline_invalidates_when_decision_engine_changes(tmp_path, graph_store):
    """Integration test: changing DecisionEngine invalidates the consuming phase."""
    config = PipelineConfig()
    config.execution.runs_dir = str(tmp_path / "runs")
    config.execution.artifacts_dir = str(tmp_path / "artifacts")

    eng_old = MockJevDecisionEngine(default_confidence_threshold=0.80)
    eng_new = MockJevDecisionEngine(default_confidence_threshold=0.95)

    class PhaseWithDecisionEngine(PhaseRunner[Any]):
        name = "Phase 2: Entity & Local Relation Discovery"
        phase_key = "phase2"

        def __init__(self, engine: Any) -> None:
            self.decision_engine = engine

        async def run(
            self, input: Any, context: ArtifactExecutionContext
        ) -> ArtifactCollection:
            return ArtifactCollection([])

    pipeline = Pipeline(
        phases=[PhaseWithDecisionEngine(eng_new)],
        config=config,
        graph_reader=graph_store,
        projection_graph=graph_store,
        checkpoint_store=graph_store,
    )

    old_manifest_fps = {
        "Phase 2: Entity & Local Relation Discovery.decision_engine": fingerprint_method(
            eng_old
        )
    }

    prior = RunManifest(
        run_id="run-old",
        status=RunStatus.COMPLETED,
        input_fingerprint="same-input",
        phase_config_fingerprints={"phase2": "same"},
        method_fingerprints=old_manifest_fps,
        phase_records=[
            RunPhaseRecord(
                phase_name="Phase 2: Entity & Local Relation Discovery",
                ordinal=1,
                status=RunStatus.COMPLETED,
            ),
        ],
    )
    pipeline.manifest_store.write_manifest(prior)

    current_manifest = pipeline.engine.build_manifest(
        run_id="run-new",
        pipeline_input=MagicMock(
            source_paths=[], bib_paths=[], metadata={}, structural_anchor=None
        ),
    )
    current_manifest.input_fingerprint = "same-input"
    current_manifest.phase_config_fingerprints = {"phase2": "same"}

    decision = await pipeline.engine.choose_reuse_source(current_manifest)

    assert 1 in decision.invalidated_phase_ordinals, (
        "Phase 2 must be invalidated due to decision engine change"
    )
    assert "method-changed" in decision.reason


def test_pipeline_manifest_captures_nested_component_hierarchy(
    tmp_path, graph_store
) -> None:
    """Verify that Pipeline manifest captures dotted paths for nested components."""
    config = PipelineConfig()
    config.execution.runs_dir = str(tmp_path / "runs")
    config.execution.artifacts_dir = str(tmp_path / "artifacts")

    leaf = CustomLeafComponent("bert-base", 0.95)
    composite = CustomCompositeComponent("wrapper", leaf)
    phase = DummyPhase(component_a=composite)

    pipeline = Pipeline(
        phases=[phase],
        config=config,
        graph_reader=graph_store,
        projection_graph=graph_store,
        checkpoint_store=graph_store,
    )

    manifest = pipeline.engine.build_manifest(
        run_id="run-hierarchy",
        pipeline_input=MagicMock(
            source_paths=[], bib_paths=[], metadata={}, structural_anchor=None
        ),
    )

    expected_key = "Phase: Custom Verification.component_a.sub_component"
    assert expected_key in manifest.method_fingerprints
    assert manifest.method_fingerprints[expected_key] == fingerprint_method(leaf)


def test_pipeline_extension_bundles_fingerprint_components_and_exclude_sinks(
    tmp_path,
) -> None:
    """Verify ``PipelineBuilder.with_extension`` hashes components and skips excluded sinks."""

    class _Verifier:
        def __init__(self, version: str) -> None:
            self.version = version

        def fingerprint(self) -> dict[str, str]:
            return {"verifier": self.version}

    class _TrajectorySink(FingerprintExcluded):
        def __init__(self) -> None:
            self.written_events: list[str] = []

        def fingerprint(self) -> dict[str, Any]:
            return {"events": list(self.written_events)}

    @dataclass(frozen=True, slots=True)
    class _VerificationPorts:
        verifier: _Verifier
        trajectory_sink: _TrajectorySink

    config = PipelineConfig()
    config.execution.runs_dir = str(tmp_path / "runs")
    config.execution.artifacts_dir = str(tmp_path / "artifacts")

    class _StubLLM:
        async def apredict(self, prompt: Any, **kwargs: Any) -> str:
            return ""

        def fingerprint(self) -> dict[str, str]:
            return {"model": "stub-llm"}

    class _StubEmbedder:
        async def aget_text_embedding(self, text: str) -> list[float]:
            return [0.0, 0.0]

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [[0.0, 0.0] for _ in texts]

        def fingerprint(self) -> dict[str, str]:
            return {"embedder": "stub"}

    class _StubReranker:
        def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [1.0 for _ in pairs]

        def fingerprint(self) -> dict[str, str]:
            return {"reranker": "stub"}

    sink = _TrajectorySink()
    verifier = _Verifier("lean4-v1")

    pipeline = (
        Pipeline.builder(
            config=config,
            models=ModelPorts(
                llm=_StubLLM(),
                embedding_model=_StubEmbedder(),
                relation_reranker=_StubReranker(),
            ),
        )
        .with_extension(
            "verification",
            _VerificationPorts(verifier=verifier, trajectory_sink=sink),
        )
        .build()
    )

    manifest_before = pipeline.engine.build_manifest(
        run_id="run-ext-1",
        pipeline_input=MagicMock(
            source_paths=[], bib_paths=[], metadata={}, structural_anchor=None
        ),
    )
    assert "extensions.verification.verifier" in manifest_before.method_fingerprints
    assert manifest_before.method_fingerprints[
        "extensions.verification.verifier"
    ] == fingerprint_method(verifier)
    assert not any(
        "trajectory_sink" in key for key in manifest_before.method_fingerprints
    )

    sink.written_events.append("mutated-after-run")
    manifest_after = pipeline.engine.build_manifest(
        run_id="run-ext-2",
        pipeline_input=MagicMock(
            source_paths=[], bib_paths=[], metadata={}, structural_anchor=None
        ),
    )
    assert manifest_after.method_fingerprints == manifest_before.method_fingerprints


def test_engine_fingerprint_records_post_forward_stages_uniformly(tmp_path) -> None:
    """Verify ``ArtifactExecutionEngine.fingerprint()`` tracks refinement uniformly."""

    class _StubCoordinator:
        def fingerprint(self) -> dict[str, str]:
            return {"coordinator": "stub"}

        async def refine(
            self, collection: Any, context: Any, *, config: Any = None
        ) -> Any:
            return collection

    def _build_engine(cycles: int) -> Any:
        cfg = PipelineConfig(
            refinement=HermeneuticRefinementConfig(max_refinement_cycles=cycles)
        )
        cfg.execution.runs_dir = str(tmp_path / "runs")
        cfg.execution.artifacts_dir = str(tmp_path / "artifacts")
        pipe = Pipeline(
            phases=[],
            config=cfg,
            refinement_coordinator=_StubCoordinator(),
        )
        return pipe.engine

    fp_one = _build_engine(1).fingerprint()
    fp_two = _build_engine(2).fingerprint()

    assert "refinement_coordinator" not in fp_one
    assert "max_refinement_cycles" not in fp_one
    assert fp_one["post_forward_stages"]["refinement"] == {
        "max_refinement_cycles": 1,
        "coordinator": {"coordinator": "stub"},
    }
    assert fp_one != fp_two


def test_post_forward_lineage_tracks_matching_extension_bundle_and_skips_sink(
    tmp_path,
) -> None:
    """Verify ``PostForwardRunner.compute_stage_lineage_fingerprint`` inspects the stage directly."""
    from episteme_contracts.protocols.phase import PipelineInput
    from episteme_pipeline.runtime.post_forward_runner import PostForwardRunner

    class _Verifier:
        def __init__(self, version: str) -> None:
            self.version = version

        def fingerprint(self) -> dict[str, str]:
            return {"verifier": self.version}

    class _TrajectorySink(FingerprintExcluded):
        def __init__(self) -> None:
            self.records: list[str] = []

        def fingerprint(self) -> dict[str, Any]:
            return {"records": list(self.records)}

    @dataclass(frozen=True, slots=True)
    class _VerificationPorts:
        verifier: _Verifier
        sink: _TrajectorySink

    class _VerificationStage:
        stage_key = "verification"

        def __init__(self, ports: _VerificationPorts) -> None:
            self.ports = ports

        def is_enabled(self, config: PipelineConfig) -> bool:
            return True

        def config_fingerprint(self, config: PipelineConfig) -> str | None:
            return None

        def fingerprint(self) -> dict[str, str]:
            return {"stage": self.stage_key}

        async def run(
            self,
            collection: ArtifactCollection,
            context: ArtifactExecutionContext,
        ) -> ArtifactCollection:
            return collection

    class _StubLLM:
        def fingerprint(self) -> dict[str, str]:
            return {"model": "stub-llm"}

    class _StubEmbedder:
        async def aget_text_embedding(self, text: str) -> list[float]:
            return [0.0, 0.0]

        async def aget_text_embedding_batch(
            self, texts: list[str]
        ) -> list[list[float]]:
            return [[0.0, 0.0] for _ in texts]

        def fingerprint(self) -> dict[str, str]:
            return {"embedder": "stub"}

    class _StubReranker:
        def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [1.0 for _ in pairs]

        def fingerprint(self) -> dict[str, str]:
            return {"reranker": "stub"}

    def _build_stage_and_manifest(
        version: str, sink: _TrajectorySink
    ) -> tuple[_VerificationStage, PipelineConfig, RunManifest]:
        cfg = PipelineConfig()
        cfg.execution.runs_dir = str(tmp_path / "runs")
        cfg.execution.artifacts_dir = str(tmp_path / "artifacts")
        ports = _VerificationPorts(verifier=_Verifier(version), sink=sink)
        stage = _VerificationStage(ports)
        pipe = (
            Pipeline.builder(
                config=cfg,
                models=ModelPorts(
                    llm=_StubLLM(),
                    embedding_model=_StubEmbedder(),
                    relation_reranker=_StubReranker(),
                ),
            )
            .with_extension("verification", ports)
            .with_post_forward_stages((stage,))
            .build()
        )
        manifest = pipe.engine.build_manifest(
            run_id=f"run-{version}",
            pipeline_input=PipelineInput(source_paths=[]),
        )
        return stage, cfg, manifest

    sink = _TrajectorySink()
    s1, cfg1, m1 = _build_stage_and_manifest("v1", sink)
    sink.records.append("new-trajectory-entry")
    s1_sink, cfg1_sink, m1_after_sink_write = _build_stage_and_manifest("v1", sink)
    s2, cfg2, m2 = _build_stage_and_manifest("v2", sink)

    empty_upstream = ArtifactCollection([])
    fp1 = PostForwardRunner.compute_stage_lineage_fingerprint(
        stage=s1, config=cfg1, manifest=m1, upstream_collection=empty_upstream
    )
    fp1_after_sink = PostForwardRunner.compute_stage_lineage_fingerprint(
        stage=s1_sink,
        config=cfg1_sink,
        manifest=m1_after_sink_write,
        upstream_collection=empty_upstream,
    )
    fp2 = PostForwardRunner.compute_stage_lineage_fingerprint(
        stage=s2, config=cfg2, manifest=m2, upstream_collection=empty_upstream
    )

    assert fp1 == fp1_after_sink
    assert fp1 != fp2


@pytest.mark.asyncio
async def test_two_post_forward_stages_sharing_frozen_bundle_invalidate_jointly(
    tmp_path,
) -> None:
    """Verify two stages sharing one frozen slotted dataclass bundle both invalidate when nested Fingerprintable state changes while ignoring non-Fingerprintable write-only sinks."""
    from episteme_contracts.protocols.phase import PipelineInput
    from episteme_pipeline.config import ExecutionConfig
    from episteme_pipeline.runtime.execution_engine import ArtifactExecutionEngine
    from episteme_pipeline.runtime.workflow_dag import WorkflowDAG

    class _NestedRouter:
        def __init__(self, routing_policy: str) -> None:
            self.routing_policy = routing_policy

        def fingerprint(self) -> dict[str, str]:
            return {"routing_policy": self.routing_policy}

    class _WriteOnlySink:
        """Non-Fingerprintable write-only sink whose buffer mutates at runtime."""

        def __init__(self) -> None:
            self.records: list[str] = []

        def append(self, item: str) -> None:
            self.records.append(item)

    @dataclass(frozen=True, slots=True)
    class _SharedVerificationBundle:
        router: _NestedRouter
        sink: _WriteOnlySink

    class _SharedBundleStage:
        def __init__(
            self,
            stage_key: str,
            bundle: _SharedVerificationBundle,
            exec_log: list[str],
        ) -> None:
            self._stage_key = stage_key
            self.bundle = bundle
            self._exec_log = exec_log

        @property
        def stage_key(self) -> str:
            return self._stage_key

        def is_enabled(self, config: PipelineConfig) -> bool:
            return True

        def config_fingerprint(self, config: PipelineConfig) -> str | None:
            return None

        def fingerprint(self) -> dict[str, str]:
            return {"stage_impl": self._stage_key}

        async def run(
            self,
            collection: ArtifactCollection,
            context: ArtifactExecutionContext,
        ) -> ArtifactCollection:
            self._exec_log.append(self._stage_key)
            self.bundle.sink.append(f"{self._stage_key}:{context.run_id}")
            return collection

    class _NoOpForwardPhase(PhaseRunner[PipelineInput]):
        name = "Forward Stub"
        phase_key = "forward_stub"
        input_view = None
        reads_kinds: frozenset[Any] = frozenset()
        writes_kinds: frozenset[Any] = frozenset()

        async def run(
            self,
            input: PipelineInput,
            context: ArtifactExecutionContext,
        ) -> ArtifactCollection:
            return ArtifactCollection([])

        def fingerprint(self) -> dict[str, str]:
            return {"forward": "v1"}

    cfg = PipelineConfig(
        execution=ExecutionConfig(
            runs_dir=str(tmp_path / "runs"),
            artifacts_dir=str(tmp_path / "artifacts"),
            allow_phase_reuse=True,
            allow_artifact_hydration=True,
            project_artifacts_to_graph=False,
        )
    )
    exec_log: list[str] = []
    sink = _WriteOnlySink()
    router = _NestedRouter("strict-v1")
    shared_bundle = _SharedVerificationBundle(router=router, sink=sink)

    stage_formal = _SharedBundleStage("formal_verification", shared_bundle, exec_log)
    stage_empirical = _SharedBundleStage(
        "empirical_operationalization", shared_bundle, exec_log
    )

    engine = ArtifactExecutionEngine(
        workflow=WorkflowDAG(phases=[_NoOpForwardPhase()]),
        config=cfg,
        post_forward_stages=[stage_formal, stage_empirical],
    )

    res1 = await engine.run(PipelineInput(source_paths=[]), run_id="run-1")
    assert exec_log == ["formal_verification", "empirical_operationalization"]
    assert sink.records == [
        "formal_verification:run-1",
        "empirical_operationalization:run-1",
    ]

    # Mutate non-Fingerprintable write-only sink; both stages must reuse cache
    exec_log.clear()
    sink.append("out-of-band-write")
    res2 = await engine.run(
        PipelineInput(source_paths=[]), run_id="run-2", parent_run_id="run-1"
    )
    assert exec_log == []
    assert (
        res2.manifest.post_forward_lineage_fingerprints
        == res1.manifest.post_forward_lineage_fingerprints
    )

    # Mutate nested Fingerprintable collaborator inside the shared frozen bundle;
    # BOTH stages must invalidate post_forward_lineage_fingerprints and re-execute.
    router.routing_policy = "strict-v2"
    res3 = await engine.run(
        PipelineInput(source_paths=[]), run_id="run-3", parent_run_id="run-2"
    )
    assert exec_log == ["formal_verification", "empirical_operationalization"]
    assert (
        res3.manifest.post_forward_lineage_fingerprints["formal_verification"]
        != res2.manifest.post_forward_lineage_fingerprints["formal_verification"]
    )
    assert (
        res3.manifest.post_forward_lineage_fingerprints["empirical_operationalization"]
        != res2.manifest.post_forward_lineage_fingerprints[
            "empirical_operationalization"
        ]
    )
