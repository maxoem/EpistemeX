"""Unit and integration tests for Suite 13 contracts, runtime services, and builder."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from episteme_contracts.domain import (
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.protocols.phase import PhaseRunner as ContractPhaseRunner
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.protocols.query import TheorySubgraphQuery
from episteme_contracts.runs import CANONICAL_FORWARD_STAGES
from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    ArtifactExecutionContext,
    EpistemicStateView,
)
from episteme_pipeline.artifacts.models import (
    ArtifactEnvelope,
    ArtifactKind,
    ArtifactProvenance,
    ChunkArtifact,
)
from episteme_pipeline.config import ExecutionConfig, PipelineConfig
from episteme_pipeline.phases.phase1_foundation import Phase1Runner
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.protocols.post_forward import PostForwardStage
from episteme_pipeline.runtime.execution_engine import ArtifactExecutionEngine
from episteme_pipeline.runtime.ports import (
    ArgumentMiningPorts,
    DecisionPorts,
    ExtractionPorts,
    ModelPorts,
    StoragePorts,
)
from episteme_pipeline.runtime.projection_coordinator import ProjectionCoordinator
from episteme_pipeline.runtime.workflow_dag import WorkflowDAG


class _StubLLM:
    def fingerprint(self) -> dict[str, str]:
        return {"model": "stub-llm"}

    async def acomplete(self, *_args: Any, **_kwargs: Any) -> Any:
        return None


class _StubEmbedder:
    async def aget_text_embedding(self, text: str) -> list[float]:
        return [0.1, 0.2]

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2] for _ in texts]


class _StubCrossEncoder:
    def predict(self, pairs: Any) -> list[float]:
        return [0.9 for _ in pairs]


class _StubDecisionEngine:
    @property
    def name(self) -> str:
        return "stub-de"

    def fingerprint(self) -> dict[str, str]:
        return {"engine": "stub-de"}

    async def evaluate(self, *_args: Any, **_kwargs: Any) -> Any:
        return None

    async def evaluate_noul(self, *_args: Any, **_kwargs: Any) -> Any:
        return None

    async def evaluate_choice(self, *_args: Any, **_kwargs: Any) -> Any:
        return None

    async def evaluate_score(self, *_args: Any, **_kwargs: Any) -> Any:
        return None

    async def evaluate_batch(self, *_args: Any, **_kwargs: Any) -> list[Any]:
        return []


def _make_atom(
    atom_id: str,
    *,
    mode: str = "asserted",
    attributed_to: str | None = None,
    entity_ids: list[str] | None = None,
) -> TheoryAtom:
    return TheoryAtom(
        id=atom_id,
        text=f"Claim {atom_id}",
        component_type="TheoreticalHypothesis",
        source_chunk_id="chunk-1",
        intensional_mode=mode,
        attributed_to=attributed_to,
        entity_ids=entity_ids or [],
    )


def test_epistemic_state_view_implements_theory_subgraph_query() -> None:
    """Verify ``EpistemicStateView`` satisfies ``TheorySubgraphQuery`` semantics."""
    t0 = _make_atom("T0", entity_ids=["e_force"])
    t1 = _make_atom("T1", entity_ids=["e_force"])
    t2 = _make_atom("T2", entity_ids=["e_force"])
    alt_author = _make_atom("A_alt", entity_ids=["e_force"])
    supp = _make_atom("S_cf", mode="suppositional", entity_ids=["e_force"])
    school = _make_atom(
        "A_school",
        mode="attributed",
        attributed_to="Empiricist",
        entity_ids=["e_force"],
    )
    unrelated = _make_atom("A_other", entity_ids=["e_other"])

    relations = [
        TheoryRelation(
            source_id="T0",
            target_id="T1",
            relation_type="SPECIALIZES",
            confidence=0.9,
            scope="global",
        ),
        TheoryRelation(
            source_id="T1",
            target_id="T2",
            relation_type="SPECIALIZES",
            confidence=0.9,
            scope="global",
        ),
        TheoryRelation(
            source_id="T0",
            target_id="T2",
            relation_type="SPECIALIZES",
            confidence=0.85,
            scope="global",
        ),
        TheoryRelation(
            source_id="T2",
            target_id="T0",
            relation_type="SPECIALIZES",
            confidence=0.5,
            scope="global",
        ),  # Cycle edge to ensure termination without looping
        TheoryRelation(
            source_id="T2",
            target_id="S_cf",
            relation_type="ENTAILS",
            confidence=0.8,
            scope="local",
        ),
        TheoryRelation(
            source_id="T2",
            target_id="A_school",
            relation_type="ATTACKS",
            confidence=0.8,
            scope="global",
        ),
        TheoryRelation(
            source_id="A_alt",
            target_id="T1",
            relation_type="ATTACKS",
            confidence=0.9,
            scope="global",
        ),
        TheoryRelation(
            source_id="T0",
            target_id="A_other",
            relation_type="SUPPORTS_ARG",
            confidence=0.9,
            scope="local",
        ),
    ]

    view = EpistemicStateView(
        canonical_theory_atoms=[t0, t1, t2, alt_author, supp, school, unrelated],
        canonical_theory_relations=relations,
    )
    assert isinstance(view, TheorySubgraphQuery)

    # 1. poset_ancestors returns root T0 first, then T1, and terminates cleanly on cycles
    ancestors = view.poset_ancestors(("T2",))
    assert [a.id for a in ancestors] == ["T0", "T1"]

    # 2. k_hop_cone filters by perspective & depth and records excluded suppositional IDs
    cone_atoms, cone_rels, excluded_supp = view.k_hop_cone(
        ("T2",), perspective="author", depth=1
    )
    assert {a.id for a in cone_atoms} == {"T0", "T1", "T2"}
    assert excluded_supp == ("S_cf",)
    assert all(
        r.target_id in {"T0", "T1", "T2"}
        and all(p in {"T0", "T1", "T2"} for p in r.effective_premise_ids)
        for r in cone_rels
    )

    cone_all, _, excluded_all = view.k_hop_cone(("T2",), perspective="all", depth=1)
    assert {"T0", "T1", "T2", "S_cf", "A_school"}.issubset({a.id for a in cone_all})
    assert excluded_all == ()

    # 3. contrastive_anchors returns polarity-opposed asserted atoms sharing e_force
    #    (excludes attributed A_school, suppositional S_cf, and unrelated A_other)
    anchors = view.contrastive_anchors(("e_force",), perspective="author")
    assert [a.id for a in anchors] == ["A_alt", "T0", "T1", "T2"]


def test_phase_runner_satisfies_contracts_protocol() -> None:
    """Verify concrete pipeline ``PhaseRunner`` satisfies ``episteme_contracts.PhaseRunner``."""
    runner = Phase1Runner(PipelineConfig().phase1)
    assert isinstance(runner, ContractPhaseRunner)


class _DummyForwardPhase(PhaseRunner[PipelineInput]):
    name = "Phase 1: Stub"
    phase_key = "phase1"
    input_view = None
    reads_kinds = frozenset()
    writes_kinds = frozenset({ArtifactKind.CHUNK})

    def __init__(self) -> None:
        self.run_count = 0

    def fingerprint(self) -> dict[str, str]:
        return {"phase": "stub-p1"}

    async def run(
        self, input: PipelineInput, context: ArtifactExecutionContext
    ) -> ArtifactCollection:
        self.run_count += 1
        return ArtifactCollection(
            [
                ArtifactEnvelope[ChunkArtifact](
                    artifact_id=f"art-c1-{context.run_id}",
                    identity_key="chunk::c1",
                    kind=ArtifactKind.CHUNK,
                    run_id=context.run_id,
                    phase_name=self.name,
                    method="stub",
                    payload=ChunkArtifact(
                        chunk_id="c1",
                        document_id="d1",
                        text="hello",
                        sequence_index=0,
                        token_count=1,
                    ),
                )
            ]
        )


class _RecordingPostStage:
    def __init__(
        self,
        key: str,
        *,
        enabled: bool = True,
        version: str = "v1",
        execution_log: list[str],
    ) -> None:
        self._key = key
        self._enabled = enabled
        self.version = version
        self._log = execution_log
        self.seen_identities: list[set[str]] = []

    @property
    def stage_key(self) -> str:
        return self._key

    def is_enabled(self, config: PipelineConfig) -> bool:
        return self._enabled

    def config_fingerprint(self, config: PipelineConfig) -> str | None:
        return None

    def fingerprint(self) -> dict[str, str]:
        return {"stage": self._key, "version": self.version}

    async def run(
        self,
        collection: ArtifactCollection,
        context: ArtifactExecutionContext,
    ) -> ArtifactCollection:
        self._log.append(self._key)
        self.seen_identities.append(set(collection.latest_by_identity))
        env = ArtifactEnvelope[ChunkArtifact](
            artifact_id=f"art-{self._key}-{context.run_id}-{self.version}",
            identity_key=f"chunk::post-{self._key}",
            kind=ArtifactKind.CHUNK,
            run_id=context.run_id,
            phase_name=self._key,
            method=self._key,
            provenance=ArtifactProvenance(
                run_id=context.run_id,
                phase_name=self._key,
                method=self._key,
                refinement_pass=1,
            ),
            payload=ChunkArtifact(
                chunk_id=f"post-{self._key}",
                document_id="d1",
                text=f"post {self._key}",
                sequence_index=1,
                token_count=2,
            ),
        )
        return ArtifactCollection([*collection.history, env])


@pytest.mark.asyncio
async def test_post_forward_runner_multi_stage_ordering_and_selective_reuse(
    tmp_path: Path,
) -> None:
    """Verify multi-stage ``PostForwardStage`` execution, caching, and selective invalidation."""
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
    stage_a = _RecordingPostStage("stage_a", version="v1", execution_log=exec_log)
    stage_disabled = _RecordingPostStage(
        "stage_disabled", enabled=False, execution_log=exec_log
    )
    stage_b = _RecordingPostStage("stage_b", version="v1", execution_log=exec_log)
    assert isinstance(stage_a, PostForwardStage)

    forward = _DummyForwardPhase()
    engine = ArtifactExecutionEngine(
        workflow=WorkflowDAG(phases=[forward]),
        config=cfg,
        post_forward_stages=[stage_a, stage_disabled, stage_b],
    )

    res1 = await engine.run(PipelineInput(source_paths=[]), run_id="run-1")
    assert exec_log == ["stage_a", "stage_b"]
    assert set(res1.manifest.post_forward_lineage_fingerprints) == {
        "stage_a",
        "stage_b",
    }

    # Run 2: identical fingerprints -> both post-forward stages are reused from cache
    exec_log.clear()
    res2 = await engine.run(
        PipelineInput(source_paths=[]), run_id="run-2", parent_run_id="run-1"
    )
    assert exec_log == []
    assert (
        res2.manifest.post_forward_lineage_fingerprints
        == res1.manifest.post_forward_lineage_fingerprints
    )

    # Run 3: only stage_b fingerprint changes -> stage_a reuses, stage_b re-runs
    exec_log.clear()
    stage_b.version = "v2"
    res3 = await engine.run(
        PipelineInput(source_paths=[]), run_id="run-3", parent_run_id="run-2"
    )
    assert exec_log == ["stage_b"]
    assert "chunk::post-stage_a" in stage_b.seen_identities[-1]
    assert (
        res3.manifest.post_forward_lineage_fingerprints["stage_a"]
        == res2.manifest.post_forward_lineage_fingerprints["stage_a"]
    )
    assert (
        res3.manifest.post_forward_lineage_fingerprints["stage_b"]
        != res2.manifest.post_forward_lineage_fingerprints["stage_b"]
    )


def test_pipeline_builder_fluent_ports_and_extensions(tmp_path: Path) -> None:
    """Verify ``Pipeline.builder`` wires all port bundles and preserves extensions."""

    @dataclass(frozen=True, slots=True)
    class _VerificationBundle:
        solver_name: str = "lean4"

    cfg = PipelineConfig(
        execution=ExecutionConfig(
            runs_dir=str(tmp_path / "runs"),
            artifacts_dir=str(tmp_path / "artifacts"),
            project_artifacts_to_graph=False,
        )
    )
    ext_bundle = _VerificationBundle()
    custom_stage = _RecordingPostStage("verifier", execution_log=[])
    decision_engine = _StubDecisionEngine()

    pipeline = (
        Pipeline.builder(
            config=cfg,
            models=ModelPorts(
                llm=_StubLLM(),
                embedding_model=_StubEmbedder(),
                cross_encoder=_StubCrossEncoder(),
            ),
        )
        .with_extraction(ExtractionPorts())
        .with_argument_mining(ArgumentMiningPorts())
        .with_decision(DecisionPorts(decision_engine=decision_engine, quality_gates=()))
        .with_post_forward_stages((custom_stage,))
        .with_storage(StoragePorts())
        .with_extension("verification", ext_bundle)
        .build(task="knowledge_graph")
    )

    assert isinstance(pipeline, Pipeline)
    assert pipeline.extensions["verification"] is ext_bundle
    assert any(s.stage_key == "verifier" for s in pipeline.engine.post_forward_stages)
    assert pipeline.quality_gates == ()


@pytest.mark.asyncio
async def test_projection_coordinator_filters_excluded_ids_and_respects_toggle(
    tmp_path: Path,
) -> None:
    """Verify ``ProjectionCoordinator.project_latest_overlays`` respects config and exclusions."""
    projector = AsyncMock()
    env_a = ArtifactEnvelope[ChunkArtifact](
        artifact_id="art-a",
        identity_key="chunk::ca",
        kind=ArtifactKind.CHUNK,
        run_id="r1",
        phase_name="p1",
        method="m",
        payload=ChunkArtifact(
            chunk_id="ca", document_id="d1", text="a", sequence_index=0, token_count=1
        ),
    )
    env_b = ArtifactEnvelope[ChunkArtifact](
        artifact_id="art-b",
        identity_key="chunk::cb",
        kind=ArtifactKind.CHUNK,
        run_id="r1",
        phase_name="p1",
        method="m",
        payload=ChunkArtifact(
            chunk_id="cb", document_id="d1", text="b", sequence_index=1, token_count=1
        ),
    )

    cfg_off = PipelineConfig(
        execution=ExecutionConfig(
            runs_dir=str(tmp_path / "runs"),
            artifacts_dir=str(tmp_path / "artifacts"),
            project_artifacts_to_graph=False,
        )
    )
    coord_off = ProjectionCoordinator(config=cfg_off, projector=projector)
    await coord_off.project_latest_overlays([env_a, env_b])
    projector.project_collection.assert_not_awaited()

    cfg_on = PipelineConfig(
        execution=ExecutionConfig(
            runs_dir=str(tmp_path / "runs"),
            artifacts_dir=str(tmp_path / "artifacts"),
            project_artifacts_to_graph=True,
        )
    )
    coord_on = ProjectionCoordinator(config=cfg_on, projector=projector)
    await coord_on.project_latest_overlays([env_a, env_b], exclude_ids={"art-a"})
    projector.project_collection.assert_awaited_once()
    projected_coll = projector.project_collection.await_args.args[0]
    assert [a.artifact_id for a in projected_coll.history] == ["art-b"]


def test_canonical_eight_forward_stages_keys_and_labels(tmp_path: Path) -> None:
    """Verify ``Pipeline.builder`` registers canonical ``Stage 1``-``Stage 8`` ordinals, keys, and labels."""
    from unittest.mock import MagicMock

    cfg = PipelineConfig(
        execution=ExecutionConfig(
            runs_dir=str(tmp_path / "runs"),
            artifacts_dir=str(tmp_path / "artifacts"),
        )
    )
    emb = MagicMock()
    emb.aget_text_embedding = AsyncMock(return_value=[0.0])
    emb.aget_text_embedding_batch = AsyncMock(return_value=[[0.0]])
    reranker = MagicMock()
    reranker.score_relation = AsyncMock(return_value=0.5)

    pipeline = Pipeline.builder(
        config=cfg,
        models=ModelPorts(
            llm=MagicMock(),
            embedding_model=emb,
            relation_reranker=reranker,
        ),
    ).build()

    actual = [
        (node.index, node.phase_key, node.name) for node in pipeline.workflow.nodes
    ]
    assert actual[:8] == list(CANONICAL_FORWARD_STAGES)
    assert pipeline.workflow.stage_keys()[:8] == tuple(
        stage_key for _, stage_key, _ in CANONICAL_FORWARD_STAGES
    )


class _StubStageRunner(PhaseRunner[Any]):
    """Minimal configurable stage runner for resumption tests."""

    def __init__(
        self,
        *,
        name: str,
        phase_key: str,
        reads_kinds: frozenset[ArtifactKind] = frozenset(),
        writes_kinds: frozenset[ArtifactKind] = frozenset(),
    ) -> None:
        self.name = name
        self.phase_key = phase_key
        self.input_view = None
        self.reads_kinds = reads_kinds
        self.writes_kinds = writes_kinds
        self.run_count = 0

    def fingerprint(self) -> dict[str, str]:
        return {"stage": self.phase_key}

    async def run(
        self, input: Any, context: ArtifactExecutionContext
    ) -> ArtifactCollection:
        self.run_count += 1
        return ArtifactCollection([])


@pytest.mark.asyncio
async def test_run_from_stage_and_resume_from_run_stage_key_validation(
    tmp_path: Path,
) -> None:
    """Verify ``run_from_stage`` and ``resume_from_run`` resume by canonical key and reject unknown keys."""
    cfg = PipelineConfig(
        execution=ExecutionConfig(
            runs_dir=str(tmp_path / "runs"),
            artifacts_dir=str(tmp_path / "artifacts"),
            allow_phase_reuse=True,
            allow_artifact_hydration=True,
            project_artifacts_to_graph=False,
        )
    )
    stage1 = _StubStageRunner(
        name="Stage 1: Span-Grounded Ingestion",
        phase_key="ingestion",
        writes_kinds=frozenset({ArtifactKind.CHUNK}),
    )
    stage2 = _StubStageRunner(
        name="Stage 2: Entity & Local Relation Discovery",
        phase_key="entity_discovery",
        reads_kinds=frozenset({ArtifactKind.CHUNK}),
        writes_kinds=frozenset({ArtifactKind.LINKED_ENTITY}),
    )
    stage3 = _StubStageRunner(
        name="Stage 3: Global Relation Extraction",
        phase_key="global_relations",
        reads_kinds=frozenset({ArtifactKind.LINKED_ENTITY}),
        writes_kinds=frozenset({ArtifactKind.GLOBAL_RELATION}),
    )
    pipeline = Pipeline(phases=[stage1, stage2, stage3], config=cfg)

    doc_path = tmp_path / "sample.md"
    doc_path.write_text("# Title\nText.", encoding="utf-8")
    p_input = PipelineInput(source_paths=[str(doc_path)])

    res1 = await pipeline.run(p_input, run_id="run-1")
    assert res1.manifest.status.value == "completed"
    assert (stage1.run_count, stage2.run_count, stage3.run_count) == (1, 1, 1)

    res2 = await pipeline.run_from_stage("entity_discovery", p_input, run_id="run-2")
    assert res2.manifest.status.value == "completed"
    assert res2.report.reused_phase_ordinals == [1]
    assert res2.report.invalidated_phase_ordinals == [2, 3]
    assert (stage1.run_count, stage2.run_count, stage3.run_count) == (1, 2, 2)

    res3 = await pipeline.resume_from_run(
        "run-2", p_input, from_stage="global_relations"
    )
    assert res3.manifest.status.value == "completed"
    assert res3.report.reused_phase_ordinals == [1, 2]
    assert res3.report.invalidated_phase_ordinals == [3]
    assert (stage1.run_count, stage2.run_count, stage3.run_count) == (1, 2, 3)

    with pytest.raises(
        ValueError,
        match=r"Unknown stage_key 'nonexistent_stage'.*ingestion.*entity_discovery.*global_relations",
    ):
        await pipeline.run_from_stage("nonexistent_stage", p_input)

    with pytest.raises(
        ValueError,
        match=r"Unknown stage_key 'phase4'.*ingestion.*entity_discovery.*global_relations",
    ):
        await pipeline.resume_from_run("run-2", p_input, from_stage="phase4")


def test_phase_runner_constructor_hygiene_and_checkpoint_store_contract() -> None:
    """Verify dead ``graph_store`` parameters are absent and ``checkpoint_store`` is explicit."""
    import inspect

    from episteme_pipeline.phases.phase1_foundation import Phase1Runner
    from episteme_pipeline.phases.phase2_entity_discovery import Phase2Runner
    from episteme_pipeline.phases.phase3_global_relations import Phase3Runner
    from episteme_pipeline.phases.phase3b_consolidation import (
        Phase3bLatentConsolidationRunner,
    )
    from episteme_pipeline.phases.phase4_argument_mining import Phase4Runner
    from episteme_pipeline.phases.phase4_entity_maturation import (
        Phase4EntityMaturationRunner,
    )
    from episteme_pipeline.phases.phase5_fusion import Phase5ArgumentWebRunner
    from episteme_pipeline.phases.phase6_theorynet.runner import Phase6Runner
    from episteme_pipeline.post_processing.theoretical_enrichment.runner import (
        TheoreticalEnrichmentRunner,
    )

    checkpointing = {
        Phase2Runner,
        Phase3Runner,
        Phase4EntityMaturationRunner,
        Phase4Runner,
        TheoreticalEnrichmentRunner,
    }
    non_checkpointing = {
        Phase1Runner,
        Phase3bLatentConsolidationRunner,
        Phase5ArgumentWebRunner,
        Phase6Runner,
    }

    for runner_cls in checkpointing | non_checkpointing:
        params = inspect.signature(runner_cls.__init__).parameters
        assert "graph_store" not in params, f"{runner_cls.__name__} retains graph_store"
        if runner_cls in checkpointing:
            assert "checkpoint_store" in params, (
                f"{runner_cls.__name__} must declare explicit checkpoint_store"
            )
        else:
            assert "checkpoint_store" not in params, (
                f"{runner_cls.__name__} must not declare checkpoint_store"
            )


@pytest.mark.asyncio
async def test_stage1_ingestion_omits_llm_and_preserves_fingerprint_across_llm_changes(
    tmp_path: Path,
) -> None:
    """Verify Stage 1 ignores LLM config changes during deterministic ingestion."""

    class _ParameterizedLLM:
        def __init__(self, model_name: str, temperature: float) -> None:
            self.model_name = model_name
            self.temperature = temperature

        def fingerprint(self) -> dict[str, str]:
            return {
                "model": self.model_name,
                "temperature": str(self.temperature),
            }

        async def acomplete(self, *_args: Any, **_kwargs: Any) -> Any:
            return None

    doc_path = tmp_path / "kant.md"
    doc_path.write_text("# Chapter 1\nSpace and time are pure forms.", encoding="utf-8")

    def _build_stage1_pipeline(llm_obj: _ParameterizedLLM) -> Pipeline:
        cfg = PipelineConfig(
            execution=ExecutionConfig(
                runs_dir=str(tmp_path / "runs"),
                artifacts_dir=str(tmp_path / "artifacts"),
                allow_phase_reuse=True,
                allow_artifact_hydration=True,
                project_artifacts_to_graph=False,
            )
        )
        return Pipeline.builder(
            config=cfg,
            models=ModelPorts(
                llm=llm_obj,
                embedding_model=_StubEmbedder(),
                cross_encoder=_StubCrossEncoder(),
            ),
        ).build()

    pipeline_a = _build_stage1_pipeline(_ParameterizedLLM("gpt-4o-mini", 0.0))
    pipeline_b = _build_stage1_pipeline(_ParameterizedLLM("gpt-5", 0.7))

    stage1_a = pipeline_a.phases[0]
    stage1_b = pipeline_b.phases[0]
    assert isinstance(stage1_a, Phase1Runner)
    assert isinstance(stage1_b, Phase1Runner)
    assert "llm" not in vars(stage1_a)
    assert "llm" not in vars(stage1_b)

    fps_a = pipeline_a.engine.method_fingerprints()
    fps_b = pipeline_b.engine.method_fingerprints()
    stage1_fps_a = {k: v for k, v in fps_a.items() if k.startswith("Stage 1:")}
    stage1_fps_b = {k: v for k, v in fps_b.items() if k.startswith("Stage 1:")}
    assert "Stage 1: Span-Grounded Ingestion.llm" not in stage1_fps_a
    assert stage1_fps_a == stage1_fps_b

    # Replace downstream runners with stubs so Stage 1 runs inside Pipeline cleanly
    downstream = [
        _StubStageRunner(
            name="Stage 2: Entity & Local Relation Discovery",
            phase_key="entity_discovery",
            reads_kinds=frozenset({ArtifactKind.CHUNK}),
            writes_kinds=frozenset({ArtifactKind.LINKED_ENTITY}),
        )
    ]
    p_input = PipelineInput(source_paths=[str(doc_path)])
    runner_pipe_a = Pipeline(phases=[stage1_a, *downstream], config=pipeline_a.config)
    runner_pipe_b = Pipeline(phases=[stage1_b, *downstream], config=pipeline_b.config)

    await runner_pipe_a.run(p_input, run_id="run-s1-a")
    res_b = await runner_pipe_b.run(p_input, run_id="run-s1-b")
    assert res_b.report is not None
    assert 1 in res_b.report.reused_phase_ordinals
