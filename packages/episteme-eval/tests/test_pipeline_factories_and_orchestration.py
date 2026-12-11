"""Unit and in-memory integration tests for WP-5 pipeline factories and orchestration runners."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.ablation import AblationArtifact, ablation_artifact_filename
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import EvaluationDomain
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import CANONICAL_FORWARD_STAGES
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from episteme_eval import (
    AblationVariantSpec,
    ComparisonAxis,
    CrossSchemaTransferRunner,
    CuratedSurfaceEquivalencePerturbator,
    DistractorProsePerturbator,
    DomainTransferSplit,
    EndToEndRobustnessRunner,
    EvaluationSuiteBuilder,
    GraphHealthCheck,
    IncrementalIngestionRunner,
    OptimalBipartiteTripleAligner,
    RunSnapshotLoader,
    SentenceShufflePerturbator,
    StageAblationOrchestrator,
    StrictExactTripleEvaluator,
    TypoNoisePerturbator,
    UnverifiedLexicalShiftProbe,
    compute_aupc,
    compute_rdf,
)
from episteme_eval.hydration import SnapshotKnowledgeGraphView
from episteme_eval.pipelines import (
    build_argument_benchmark_pipeline,
    build_kg_benchmark_pipeline,
    build_theorynet_benchmark_pipeline,
)
from episteme_pipeline.artifacts.builders import (
    build_chunk_artifact,
    build_document_artifact,
    build_global_relation_artifact,
    build_linked_entity_artifact,
    build_theory_atom_artifact,
    build_theory_relation_artifact,
)
from episteme_pipeline.artifacts.execution import ArtifactCollection, EpistemicStateView
from episteme_pipeline.artifacts.models import ArtifactKind
from episteme_pipeline.artifacts.store import InMemoryArtifactStore
from episteme_pipeline.config import ExecutionConfig, PipelineConfig
from episteme_pipeline.decision.conformal import ConformalCalibrator
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.runs.persistence import InMemoryRunManifestStore
from episteme_pipeline.runtime.ports import (
    DecisionPorts,
    ModelPorts,
    StoragePorts,
)


class _StubLLM:
    def fingerprint(self) -> dict[str, str]:
        return {"model": "stub-wp5-llm"}

    async def predict_text(self, prompt: Any, **_: Any) -> str:
        return str(prompt)

    async def predict_structured(
        self, output_cls: type[Any], *_: Any, **__: Any
    ) -> Any:
        return output_cls()


class _StubCrossEncoder:
    def predict(self, pairs: Any) -> list[float]:
        return [0.9 for _ in pairs]


class _StubStage1Runner(PhaseRunner[PipelineInput]):
    name = "Stage 1: Span-Grounded Ingestion"
    phase_key = "ingestion"
    input_view = None
    writes_kinds = frozenset({ArtifactKind.DOCUMENT, ArtifactKind.CHUNK})

    def __init__(self) -> None:
        self.call_count = 0

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_StubStage1Runner"}

    async def run(
        self, input: PipelineInput, context: Any = None
    ) -> ArtifactCollection:
        run_id = context.run_id if context is not None else "run-stub"
        self.call_count += 1
        artifacts = []
        for idx, path_str in enumerate(input.source_paths):
            text = Path(path_str).read_text(encoding="utf-8")
            doc_id = f"doc_{idx}_{Path(path_str).stem}"
            artifacts.append(
                build_document_artifact(
                    L1Document(
                        id=doc_id,
                        title=Path(path_str).name,
                        source_path=path_str,
                        chapter_count=1,
                        chunk_count=1,
                    ),
                    run_id=run_id,
                    phase_name=self.name,
                    method="stub_s1",
                )
            )
            artifacts.append(
                build_chunk_artifact(
                    L1Chunk(
                        id=f"chunk_{idx}_{Path(path_str).stem}",
                        text=text,
                        source_doc_id=doc_id,
                        sequence_index=idx,
                        token_count=len(text.split()),
                    ),
                    run_id=run_id,
                    phase_name=self.name,
                    method="stub_s1",
                )
            )
        return ArtifactCollection(artifacts)


class _StubStage2Runner(PhaseRunner[EpistemicStateView]):
    name = "Stage 2: Entity & Local Relation Discovery"
    phase_key = "entity_discovery"
    input_view = EpistemicStateView
    reads_kinds = frozenset({ArtifactKind.CHUNK})
    writes_kinds = frozenset({ArtifactKind.LINKED_ENTITY})

    def __init__(self) -> None:
        self.call_count = 0

    def fingerprint(self) -> dict[str, Any]:
        return {"class": "_StubStage2Runner"}

    async def run(
        self, input: EpistemicStateView, context: Any = None
    ) -> ArtifactCollection:
        run_id = context.run_id if context is not None else "run-stub"
        self.call_count += 1
        artifacts = []
        for chunk in input.chunks:
            low = chunk.text.lower()
            if "inertia" in low:
                artifacts.append(
                    build_linked_entity_artifact(
                        L2Entity(
                            id="ent-inertia",
                            name="Inertia",
                            label="Concept",
                            source_chunk_ids=[chunk.id],
                        ),
                        [],
                        run_id=run_id,
                        phase_name=self.name,
                        method="stub_s2",
                    )
                )
            if "force" in low:
                artifacts.append(
                    build_linked_entity_artifact(
                        L2Entity(
                            id="ent-force",
                            name="Impressed Force",
                            label="Concept",
                            source_chunk_ids=[chunk.id],
                        ),
                        [],
                        run_id=run_id,
                        phase_name=self.name,
                        method="stub_s2",
                    )
                )
            if "momentum" in low:
                artifacts.append(
                    build_linked_entity_artifact(
                        L2Entity(
                            id="ent-momentum",
                            name="Momentum",
                            label="Concept",
                            source_chunk_ids=[chunk.id],
                        ),
                        [],
                        run_id=run_id,
                        phase_name=self.name,
                        method="stub_s2",
                    )
                )
        return ArtifactCollection(artifacts)


class _StubStage3Runner(PhaseRunner[EpistemicStateView]):
    name = "Stage 3: Global Relation Extraction"
    phase_key = "global_relations"
    input_view = EpistemicStateView
    reads_kinds = frozenset({ArtifactKind.LINKED_ENTITY})
    writes_kinds = frozenset({ArtifactKind.GLOBAL_RELATION})

    def __init__(
        self,
        *,
        use_csls: bool = True,
        predicate: str = "IMPLIES",
        emit_theory_atoms: bool = False,
        drop_on_noise: bool = True,
    ) -> None:
        self.use_csls = use_csls
        self.predicate = predicate
        self.emit_theory_atoms = emit_theory_atoms
        self.drop_on_noise = drop_on_noise
        self.call_count = 0

    def fingerprint(self) -> dict[str, Any]:
        return {
            "class": "_StubStage3Runner",
            "use_csls": self.use_csls,
            "predicate": self.predicate,
            "emit_theory_atoms": self.emit_theory_atoms,
        }

    def config_fingerprint(self) -> str:
        return stable_fingerprint(self.fingerprint())

    async def run(
        self, input: EpistemicStateView, context: Any = None
    ) -> ArtifactCollection:
        run_id = context.run_id if context is not None else "run-stub"
        self.call_count += 1
        ent_ids = {e.id for e in input.entities}
        artifacts = []
        if "ent-inertia" in ent_ids and "ent-force" in ent_ids:
            artifacts.append(
                build_global_relation_artifact(
                    L2Triple(
                        subject_id="ent-inertia",
                        predicate=self.predicate,
                        object_id="ent-force",
                        confidence=0.9,
                        scope="global",
                    ),
                    {self.predicate: 1},
                    run_id=run_id,
                    phase_name=self.name,
                    method="stub_s3",
                )
            )
            if self.use_csls:
                artifacts.append(
                    build_global_relation_artifact(
                        L2Triple(
                            subject_id="ent-force",
                            predicate="SUPPORTS",
                            object_id="ent-inertia",
                            confidence=0.88,
                            scope="global",
                        ),
                        {"SUPPORTS": 1},
                        run_id=run_id,
                        phase_name=self.name,
                        method="stub_s3",
                    )
                )
        if "ent-inertia" in ent_ids and "ent-momentum" in ent_ids:
            artifacts.append(
                build_global_relation_artifact(
                    L2Triple(
                        subject_id="ent-inertia",
                        predicate="CONTRADICTS",
                        object_id="ent-momentum",
                        confidence=0.85,
                        scope="global",
                    ),
                    {"CONTRADICTS": 1},
                    run_id=run_id,
                    phase_name=self.name,
                    method="stub_s3",
                )
            )
        if self.emit_theory_atoms and ent_ids:
            a1 = TheoryAtom(
                id="atom-inertia",
                text="Law of Inertia",
                component_type="TheoreticalHypothesis",
                source_chunk_id=input.chunks[0].id if input.chunks else "",
                modal_prior=0.8,
            )
            a2 = TheoryAtom(
                id="atom-force",
                text="Impressed force changes motion",
                component_type="ObservationUnit",
                source_chunk_id=input.chunks[0].id if input.chunks else "",
                modal_prior=0.7,
            )
            artifacts.extend(
                [
                    build_theory_atom_artifact(
                        a1, run_id=run_id, phase_name=self.name, method="stub_s3"
                    ),
                    build_theory_atom_artifact(
                        a2, run_id=run_id, phase_name=self.name, method="stub_s3"
                    ),
                    build_theory_relation_artifact(
                        TheoryRelation(
                            id="rel-s3",
                            source_id=a1.id,
                            target_id=a2.id,
                            relation_type="SUPPORTS_ARG",
                            confidence=0.9,
                            scope="global",
                        ),
                        run_id=run_id,
                        phase_name=self.name,
                        method="stub_s3",
                    ),
                ]
            )
        return ArtifactCollection(artifacts)


def _test_config(tmp_path: Path) -> PipelineConfig:
    return PipelineConfig(
        execution=ExecutionConfig(
            runs_dir=str(tmp_path / "runs"),
            artifacts_dir=str(tmp_path / "artifacts"),
            allow_phase_reuse=True,
            allow_artifact_hydration=True,
            project_artifacts_to_graph=False,
        )
    )


def test_canonical_pipeline_factories_use_pipeline_builder_stages(
    tmp_path: Path, mock_embedding_model: Any
) -> None:
    """Verify build_kg/argument/theorynet factories emit exact 5, 7, and 8 stage DAGs."""
    cfg = _test_config(tmp_path)
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()
    models = ModelPorts(
        llm=_StubLLM(),
        embedding_model=mock_embedding_model,
        cross_encoder=_StubCrossEncoder(),
    )
    storage = StoragePorts(
        manifest_store=manifest_store,
        artifact_store=artifact_store,
    )
    decision = DecisionPorts()

    kg_pipe = build_kg_benchmark_pipeline(
        cfg, models, decision=decision, storage=storage
    )
    assert kg_pipe.workflow.stage_keys() == tuple(
        k for _, k, _ in CANONICAL_FORWARD_STAGES[:5]
    )

    arg_pipe = build_argument_benchmark_pipeline(
        cfg, models, decision=decision, storage=storage
    )
    assert arg_pipe.workflow.stage_keys() == tuple(
        k for _, k, _ in CANONICAL_FORWARD_STAGES[:7]
    )

    tn_pipe = build_theorynet_benchmark_pipeline(
        cfg,
        models,
        decision=decision,
        storage=storage,
        verification={"lean": "stub"},
    )
    assert tn_pipe.workflow.stage_keys()[:8] == tuple(
        k for _, k, _ in CANONICAL_FORWARD_STAGES
    )
    assert tn_pipe.extensions == {"verification": {"lean": "stub"}}


@pytest.mark.asyncio
async def test_stage_ablation_orchestrator_reuses_upstream_and_oracle_vs_compounded(
    tmp_path: Path,
) -> None:
    """Verify StageAblationOrchestrator verifies reused_phase_ordinals and Oracle-vs-Compounded."""
    cfg = _test_config(tmp_path)
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()

    doc_path = tmp_path / "corpus.md"
    doc_path.write_text(
        "Inertia persists unless acted on by impressed force.", encoding="utf-8"
    )
    p_input = PipelineInput(source_paths=[str(doc_path)])

    gold_kg = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", name="Inertia", label="Concept"),
            L2Entity(id="g2", name="Impressed Force", label="Concept"),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="IMPLIES",
                object_id="g2",
                confidence=0.9,
                scope="global",
            ),
            L2Triple(
                subject_id="g2",
                predicate="SUPPORTS",
                object_id="g1",
                confidence=0.9,
                scope="global",
            ),
        ],
    )

    s1_base = _StubStage1Runner()
    s2_base = _StubStage2Runner()
    s3_base = _StubStage3Runner(use_csls=True)
    s3_no_csls = _StubStage3Runner(use_csls=False)

    def _make_pipe(s3: _StubStage3Runner) -> Pipeline:
        return Pipeline(
            phases=[s1_base, s2_base, s3],
            config=cfg,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
        )

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
    )
    suite = (
        EvaluationSuiteBuilder()
        .with_snapshot_loader(loader)
        .with_evaluator(StrictExactTripleEvaluator(schema=DEFAULT_SCHEMA))
        .build()
    )
    reports_dir = tmp_path / "reports"
    orchestrator = StageAblationOrchestrator(
        snapshot_loader=loader, suite=suite, reports_dir=reports_dir
    )

    study = await orchestrator.run_ablation(
        stage_key="global_relations",
        pipeline_input=p_input,
        base_pipeline_factory=lambda _seed: _make_pipe(s3_base),
        variants=[
            AblationVariantSpec(
                name="csls_on",
                axis=ComparisonAxis.CSLS,
                pipeline_factory=lambda _seed: _make_pipe(
                    _StubStage3Runner(use_csls=True)
                ),
                is_baseline=True,
                expected_reused_ordinals=(1, 2),
            ),
            AblationVariantSpec(
                name="csls_off",
                axis=ComparisonAxis.CSLS,
                pipeline_factory=lambda _seed: _make_pipe(s3_no_csls),
                expected_reused_ordinals=(1, 2),
            ),
        ],
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
        dataset_id="inertia_bench",
        seeds=(7,),
        study_id="inertia-csls",
    )

    # Stage 1 and Stage 2 ran ONLY once (for base), never re-executed for variants!
    assert s1_base.call_count == 1
    assert s2_base.call_count == 1
    assert len(study.table) == 2
    row_on = study.table[0]
    row_off = study.table[1]
    assert row_on.reused_phase_ordinals == (1, 2)
    assert row_off.reused_phase_ordinals == (1, 2)
    assert row_off.marginal_deltas_vs_baseline["knowledge_graph.t_f1"] < 0.0
    study_path = reports_dir / ablation_artifact_filename(study.study_id)
    saved_study = AblationArtifact.model_validate_json(study_path.read_bytes())
    assert saved_study == AblationArtifact(schema_version=1, result=study)
    assert study.base_run_ids_by_seed == {7: "inertia-csls-base-s7"}
    assert all(row.upstream_artifacts_verified for row in study.variant_runs)
    assert study.variant_runs[0].telemetry.usage_summary is None
    assert row_on.mean_wall_clock_seconds is not None
    assert row_on.mean_total_cost_usd is None
    assert row_off.marginal_cost_usd_delta is None
    assert (
        study.comparisons_vs_baseline[0].candidate_run_id
        == study.variant_runs[1].run_id
    )

    # Paired Oracle-Upstream vs. End-to-End Compounded error propagation
    oracle_vs_comp = await orchestrator.run_oracle_vs_compounded(
        stage_key="global_relations",
        oracle_pipeline=_make_pipe(_StubStage3Runner(use_csls=True)),
        compounded_pipeline=_make_pipe(_StubStage3Runner(use_csls=False)),
        oracle_input=p_input,
        compounded_input=p_input,
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
        dataset_id="inertia_bench",
    )
    assert oracle_vs_comp.propagation_loss_by_metric["knowledge_graph.t_f1"] > 0.0
    oracle_path = reports_dir / ablation_artifact_filename(oracle_vs_comp.study_id)
    assert AblationArtifact.model_validate_json(oracle_path.read_bytes()) == (
        AblationArtifact(schema_version=1, result=oracle_vs_comp)
    )

    # Also verify additional ComparisonAxis variants (consolidation, conformal_alpha, refinement)
    multi_axis_study = await orchestrator.run_ablation(
        stage_key="global_relations",
        pipeline_input=p_input,
        base_pipeline_factory=lambda _seed: _make_pipe(s3_base),
        variants=[
            AblationVariantSpec(
                name="consolidation_clique",
                axis=ComparisonAxis.CONSOLIDATION,
                pipeline_factory=lambda _seed: _make_pipe(
                    _StubStage3Runner(use_csls=True)
                ),
                is_baseline=True,
                expected_reused_ordinals=(1, 2),
            ),
            AblationVariantSpec(
                name="conformal_alpha_0.05",
                axis=ComparisonAxis.CONFORMAL_ALPHA,
                pipeline_factory=lambda _seed: _make_pipe(
                    _StubStage3Runner(use_csls=False)
                ),
                expected_reused_ordinals=(1, 2),
            ),
            AblationVariantSpec(
                name="refinement_cycle_1",
                axis=ComparisonAxis.REFINEMENT,
                pipeline_factory=lambda _seed: _make_pipe(
                    _StubStage3Runner(use_csls=True)
                ),
                is_post_forward=True,
                expected_reused_ordinals=(1, 2, 3),
            ),
        ],
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
        dataset_id="inertia_bench_axes",
        seeds=(11,),
    )
    assert [r.axis for r in multi_axis_study.table] == [
        ComparisonAxis.CONSOLIDATION,
        ComparisonAxis.CONFORMAL_ALPHA,
        ComparisonAxis.REFINEMENT,
    ]
    assert multi_axis_study.table[2].reused_phase_ordinals == (1, 2, 3)
    assert multi_axis_study.variant_runs[2].is_post_forward

    # Real ConformalCalibrator alpha swap via ObservableDecisionEngine must still reuse Stages 1-2
    class _DummyDecisionInner:
        name = "dummy_decision_engine"

        def fingerprint(self) -> dict[str, str]:
            return {"class": "_DummyDecisionInner"}

        def evaluate(self, *_: Any, **__: Any) -> Any:
            return None

    def _make_conformal_pipe(alpha: float) -> Pipeline:
        cal = ConformalCalibrator(alpha=alpha)
        cal.calibrate([0.2, 0.4, 0.6, 0.8], task_id="p3_rerank", language="en")
        obs_de = ObservableDecisionEngine(
            inner=_DummyDecisionInner(),
            calibrator=cal,
            task_id="p3_rerank",
        )
        return Pipeline(
            phases=[
                _StubStage1Runner(),
                _StubStage2Runner(),
                _StubStage3Runner(use_csls=True),
            ],
            config=cfg,
            decision_engine=obs_de,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
        )

    conformal_study = await orchestrator.run_ablation(
        stage_key="global_relations",
        pipeline_input=p_input,
        base_pipeline_factory=lambda _seed: _make_conformal_pipe(0.05),
        variants=[
            AblationVariantSpec(
                name="alpha_0.05",
                axis=ComparisonAxis.CONFORMAL_ALPHA,
                pipeline_factory=lambda _seed: _make_conformal_pipe(0.05),
                is_baseline=True,
                expected_reused_ordinals=(1, 2),
            ),
            AblationVariantSpec(
                name="alpha_0.10",
                axis=ComparisonAxis.CONFORMAL_ALPHA,
                pipeline_factory=lambda _seed: _make_conformal_pipe(0.10),
                expected_reused_ordinals=(1, 2),
            ),
        ],
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
        dataset_id="inertia_conformal_alpha",
        seeds=(3,),
    )
    assert conformal_study.table[0].reused_phase_ordinals == (1, 2)
    assert conformal_study.table[1].reused_phase_ordinals == (1, 2)

    unverified_orch = StageAblationOrchestrator(
        snapshot_loader=loader,
        suite=suite,
        verify_upstream_reuse=False,
    )
    unverified_study = await unverified_orch.run_ablation(
        stage_key="global_relations",
        pipeline_input=p_input,
        base_pipeline_factory=lambda _seed: _make_pipe(
            _StubStage3Runner(use_csls=True)
        ),
        variants=[
            AblationVariantSpec(
                name="csls_on",
                axis=ComparisonAxis.CSLS,
                pipeline_factory=lambda _seed: _make_pipe(
                    _StubStage3Runner(use_csls=True)
                ),
                is_baseline=True,
            ),
        ],
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
        dataset_id="inertia_unverified",
        seeds=(5,),
    )
    assert unverified_study.variant_runs[0].upstream_artifacts_verified is False


@pytest.mark.asyncio
async def test_incremental_ingestion_runner_in_memory(tmp_path: Path) -> None:
    """Verify IncrementalIngestionRunner measures order-invariance, drift, and S_used."""
    cfg = _test_config(tmp_path)
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()

    d1 = tmp_path / "doc1.md"
    d2 = tmp_path / "doc2.md"
    d1.write_text("Inertia persists in uniform motion.", encoding="utf-8")
    d2.write_text("Impressed force and momentum interact.", encoding="utf-8")

    def _pipe_factory() -> Pipeline:
        return Pipeline(
            phases=[
                _StubStage1Runner(),
                _StubStage2Runner(),
                _StubStage3Runner(use_csls=True, emit_theory_atoms=True),
            ],
            config=cfg,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
        )

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
    )
    runner = IncrementalIngestionRunner(
        snapshot_loader=loader,
        kg_aligner=OptimalBipartiteTripleAligner(
            domain=EvaluationDomain.KNOWLEDGE_GRAPH
        ),
        schema=DEFAULT_SCHEMA,
        health_check=GraphHealthCheck(),
    )
    report = await runner.run_stability_check(
        document_paths=[str(d1), str(d2)],
        pipeline_factory=_pipe_factory,
        num_shuffled_orders=1,
        include_reverse=True,
        seed=11,
    )
    assert "forward" in report.stream_orders
    assert "reverse" in report.stream_orders
    assert len(report.step_snapshots) >= 4
    assert report.mean_node_jaccard == pytest.approx(1.0)
    assert report.mean_edge_jaccard == pytest.approx(1.0)
    assert report.s_used_monotone_by_order["forward"] is True

    # Run-scoped atom UUIDs + order-dependent modal_prior shift must still detect non-zero tau* drift via alignment
    class _OrderSensitiveStage3(PhaseRunner[EpistemicStateView]):
        name = "Stage 3: Global Relation Extraction"
        phase_key = "global_relations"
        input_view = EpistemicStateView
        reads_kinds = frozenset({ArtifactKind.LINKED_ENTITY})
        writes_kinds = frozenset(
            {ArtifactKind.THEORY_ATOM, ArtifactKind.THEORY_RELATION}
        )

        def fingerprint(self) -> dict[str, str]:
            return {"class": "_OrderSensitiveStage3"}

        async def run(
            self, input: EpistemicStateView, context: Any = None
        ) -> ArtifactCollection:
            run_id = context.run_id if context is not None else "run"
            first_is_doc1 = (
                bool(input.chunks) and "inertia" in input.chunks[0].text.lower()
            )
            prior_inertia = 0.85 if first_is_doc1 else 0.45
            a1 = TheoryAtom(
                id=f"{run_id}::atom-inertia",
                text="Law of Inertia",
                component_type="TheoreticalHypothesis",
                source_chunk_id=input.chunks[0].id if input.chunks else "",
                modal_prior=prior_inertia,
            )
            a2 = TheoryAtom(
                id=f"{run_id}::atom-force",
                text="Impressed force changes motion",
                component_type="ObservationUnit",
                source_chunk_id=input.chunks[0].id if input.chunks else "",
                modal_prior=0.70,
            )
            return ArtifactCollection(
                [
                    build_theory_atom_artifact(
                        a1, run_id=run_id, phase_name=self.name, method="stub_s3"
                    ),
                    build_theory_atom_artifact(
                        a2, run_id=run_id, phase_name=self.name, method="stub_s3"
                    ),
                    build_theory_relation_artifact(
                        TheoryRelation(
                            id=f"{run_id}::rel-1",
                            source_id=a1.id,
                            target_id=a2.id,
                            relation_type="SUPPORTS_ARG",
                            confidence=0.9,
                            scope="global",
                        ),
                        run_id=run_id,
                        phase_name=self.name,
                        method="stub_s3",
                    ),
                ]
            )

    def _uuid_pipe_factory() -> Pipeline:
        return Pipeline(
            phases=[
                _StubStage1Runner(),
                _StubStage2Runner(),
                _OrderSensitiveStage3(),
            ],
            config=cfg,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
        )

    drift_report = await runner.run_stability_check(
        document_paths=[str(d1), str(d2)],
        pipeline_factory=_uuid_pipe_factory,
        num_shuffled_orders=0,
        include_reverse=True,
        run_prefix="incr-uuid",
    )
    assert drift_report.max_dqbaf_tau_drift > 0.0
    fwd_vs_rev = next(
        p
        for p in drift_report.order_invariance
        if {p.order_a, p.order_b} == {"forward", "reverse"}
    )
    assert fwd_vs_rev.dqbaf_mean_abs_tau_drift > 0.0


@pytest.mark.asyncio
async def test_cross_schema_transfer_runner_freezes_prompts_and_thresholds(
    tmp_path: Path,
) -> None:
    """Verify CrossSchemaTransferRunner enforces disjoint schemas, frozen prompts/thresholds, and retention."""
    cfg = _test_config(tmp_path)
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()

    src_doc = tmp_path / "src.md"
    tgt_doc = tmp_path / "tgt.md"
    src_doc.write_text("Inertia implies impressed force.", encoding="utf-8")
    tgt_doc.write_text("Inertia implies impressed force.", encoding="utf-8")

    source_schema = SchemaConfig(
        version="source-physics-1.0",
        node_types=["Concept"],
        relation_types=["IMPLIES", "SUPPORTS"],
        argument_relation_types=["SUPPORTS_ARG"],
    )
    target_schema = SchemaConfig(
        version="target-econ-1.0",
        node_types=["Concept"],
        relation_types=["INDUCES", "MODULATES"],
        argument_relation_types=["SUPPORTS_ARG"],
    )

    def _pipe_factory(schema: SchemaConfig) -> Pipeline:
        scfg = cfg.model_copy(deep=True)
        scfg.graph_schema = schema
        return Pipeline(
            phases=[
                _StubStage1Runner(),
                _StubStage2Runner(),
                _StubStage3Runner(use_csls=True, predicate="IMPLIES"),
            ],
            config=scfg,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
        )

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
    )

    def _suite_factory(schema: SchemaConfig, *, node_thresh: float = 0.55) -> Any:
        return (
            EvaluationSuiteBuilder()
            .with_snapshot_loader(loader)
            .with_aligner(
                OptimalBipartiteTripleAligner(
                    domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                    schema=schema,
                    node_sim_threshold=node_thresh,
                )
            )
            .with_evaluator(StrictExactTripleEvaluator(schema=schema))
            .build()
        )

    src_gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="s1", name="Inertia", label="Concept"),
            L2Entity(id="s2", name="Impressed Force", label="Concept"),
        ],
        global_triples=[
            L2Triple(
                subject_id="s1",
                predicate="IMPLIES",
                object_id="s2",
                confidence=0.9,
                scope="global",
            ),
            L2Triple(
                subject_id="s2",
                predicate="SUPPORTS",
                object_id="s1",
                confidence=0.9,
                scope="global",
            ),
        ],
    )
    tgt_gold = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="t1", name="Inertia", label="Concept"),
            L2Entity(id="t2", name="Impressed Force", label="Concept"),
        ],
        global_triples=[
            L2Triple(
                subject_id="t1",
                predicate="INDUCES",
                object_id="t2",
                confidence=0.9,
                scope="global",
            ),
        ],
    )

    runner = CrossSchemaTransferRunner(snapshot_loader=loader)
    report = await runner.run_transfer(
        source=DomainTransferSplit(
            dataset_id="physics_src",
            schema=source_schema,
            pipeline_input=PipelineInput(source_paths=[str(src_doc)]),
            references={EvaluationDomain.KNOWLEDGE_GRAPH: src_gold},
        ),
        target=DomainTransferSplit(
            dataset_id="econ_tgt",
            schema=target_schema,
            pipeline_input=PipelineInput(source_paths=[str(tgt_doc)]),
            references={EvaluationDomain.KNOWLEDGE_GRAPH: tgt_gold},
        ),
        pipeline_factory=_pipe_factory,
        suite_factory=lambda s: _suite_factory(s, node_thresh=0.55),
        primary_metric_name="t_f1",
    )
    assert report.prompts_frozen_verified is True
    assert report.thresholds_frozen_verified is True
    assert report.source_primary_score == pytest.approx(1.0)
    assert report.target_primary_score == pytest.approx(0.0)
    assert report.transfer_retention_ratio == pytest.approx(0.0)

    # Guard: identical schemas must fail when require_disjoint_schemas=True
    with pytest.raises(ValueError, match="distinct source and target"):
        await runner.run_transfer(
            source=DomainTransferSplit(
                dataset_id="a",
                schema=source_schema,
                pipeline_input=PipelineInput(source_paths=[str(src_doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: src_gold},
            ),
            target=DomainTransferSplit(
                dataset_id="b",
                schema=source_schema,
                pipeline_input=PipelineInput(source_paths=[str(tgt_doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: tgt_gold},
            ),
            pipeline_factory=_pipe_factory,
            suite_factory=lambda s: _suite_factory(s),
        )

    # Guard: changing aligner thresholds between source and target must fail
    with pytest.raises(ValueError, match="frozen-threshold"):
        await runner.run_transfer(
            source=DomainTransferSplit(
                dataset_id="a",
                schema=source_schema,
                pipeline_input=PipelineInput(source_paths=[str(src_doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: src_gold},
            ),
            target=DomainTransferSplit(
                dataset_id="b",
                schema=target_schema,
                pipeline_input=PipelineInput(source_paths=[str(tgt_doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: tgt_gold},
            ),
            pipeline_factory=_pipe_factory,
            suite_factory=lambda s: _suite_factory(
                s, node_thresh=(0.55 if s.version == source_schema.version else 0.70)
            ),
        )

    # Guard: mutating prompts between source and target must fail when require_frozen_prompts=True
    def _mutated_prompt_pipe_factory(schema: SchemaConfig) -> Pipeline:
        scfg = cfg.model_copy(deep=True)
        scfg.graph_schema = schema
        if schema.version == target_schema.version:
            scfg.phase3.global_relation_prompts = (
                scfg.phase3.global_relation_prompts.model_copy(
                    update={"direct_template": "MUTATED PROMPT FOR TARGET"}
                )
            )
        return Pipeline(
            phases=[
                _StubStage1Runner(),
                _StubStage2Runner(),
                _StubStage3Runner(use_csls=True, predicate="IMPLIES"),
            ],
            config=scfg,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
        )

    with pytest.raises(ValueError, match="frozen-prompt"):
        await runner.run_transfer(
            source=DomainTransferSplit(
                dataset_id="a_p",
                schema=source_schema,
                pipeline_input=PipelineInput(source_paths=[str(src_doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: src_gold},
            ),
            target=DomainTransferSplit(
                dataset_id="b_p",
                schema=target_schema,
                pipeline_input=PipelineInput(source_paths=[str(tgt_doc)]),
                references={EvaluationDomain.KNOWLEDGE_GRAPH: tgt_gold},
            ),
            pipeline_factory=_mutated_prompt_pipe_factory,
            suite_factory=lambda s: _suite_factory(s),
        )


def test_input_perturbators_and_guarded_rdf_and_aupc() -> None:
    """Verify pre-Stage-1 perturbators, curated equivalence distinction, and zero-baseline RDF guards."""
    text = "Newton's Second Law governs motion. Impressed force accelerates bodies."
    p_typo = TypoNoisePerturbator()
    p_shuf = SentenceShufflePerturbator()
    p_curated = CuratedSurfaceEquivalencePerturbator({"Newton's Second Law": ["N2L"]})
    p_shift = UnverifiedLexicalShiftProbe({"motion": "reason"})
    p_dist = DistractorProsePerturbator()

    assert p_curated.truth_preserving is True
    assert p_shift.truth_preserving is False

    for pert in (p_typo, p_shuf, p_curated, p_shift, p_dist):
        assert pert.perturb_text(text, intensity=0.0, seed=42) == text
        mutated = pert.perturb_text(text, intensity=1.0, seed=42)
        assert mutated != text

    chunk_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    chunk = L1Chunk(
        id="ch-1",
        text=text,
        source_doc_id="doc-1",
        sequence_index=0,
        token_count=len(text.split()),
        metadata={"perturbed_text_sha256": chunk_sha},
    )
    perturbed_chunks = EndToEndRobustnessRunner.perturb_chunks(
        [chunk], perturbator=p_curated, intensity=1.0, seed=7
    )
    assert perturbed_chunks[0].text != chunk.text
    assert perturbed_chunks[0].metadata["perturbed_text_sha256"] != chunk_sha
    assert "N2L" in perturbed_chunks[0].text

    # Guarded RDF tests
    zero_base = compute_rdf(
        metric_name="t_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        intensity=0.2,
        clean_value=0.0,
        perturbed_value=0.1,
        higher_is_better=True,
    )
    assert zero_base.rdf is None
    assert zero_base.guard_reason == "undefined_zero_baseline"
    assert zero_base.raw_delta == pytest.approx(0.1)

    err_rdf = compute_rdf(
        metric_name="ser",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        intensity=0.2,
        clean_value=0.2,
        perturbed_value=0.4,
        higher_is_better=False,
    )
    assert err_rdf.rdf == pytest.approx(0.25)

    aupc = compute_aupc([0.0, 0.5, 1.0], [1.0, 0.8, 0.4], normalize=True)
    assert aupc == pytest.approx(0.75)


@pytest.mark.asyncio
async def test_end_to_end_robustness_runner_mutates_source_fingerprint_on_pipeline_runs(
    tmp_path: Path,
) -> None:
    """Verify pre-Stage-1 EndToEndRobustnessRunner produces distinct source_fingerprints and non-zero RDF."""
    cfg = _test_config(tmp_path)
    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()

    clean_doc = tmp_path / "clean_physics.md"
    clean_doc.write_text(
        "Inertia preserves uniform rectilinear motion. Impressed force acts on bodies.",
        encoding="utf-8",
    )
    p_input = PipelineInput(source_paths=[str(clean_doc)])

    gold_kg = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", name="Inertia", label="Concept"),
            L2Entity(id="g2", name="Impressed Force", label="Concept"),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="IMPLIES",
                object_id="g2",
                confidence=0.9,
                scope="global",
            ),
            L2Triple(
                subject_id="g2",
                predicate="SUPPORTS",
                object_id="g1",
                confidence=0.9,
                scope="global",
            ),
        ],
    )

    def _pipe_factory() -> Pipeline:
        return Pipeline(
            phases=[
                _StubStage1Runner(),
                _StubStage2Runner(),
                _StubStage3Runner(use_csls=True),
            ],
            config=cfg,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
        )

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
    )
    suite = (
        EvaluationSuiteBuilder()
        .with_snapshot_loader(loader)
        .with_evaluator(StrictExactTripleEvaluator(schema=DEFAULT_SCHEMA))
        .build()
    )
    runner = EndToEndRobustnessRunner(snapshot_loader=loader, suite=suite)
    perturbator = CuratedSurfaceEquivalencePerturbator(
        {"Inertia": ["Mass resistance"], "Impressed Force": ["External push"]}
    )

    sweep = await runner.run_sweep(
        pipeline_input=p_input,
        pipeline_factory=_pipe_factory,
        perturbator=perturbator,
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
        dataset_id="physics_robust",
        work_dir=tmp_path / "perturbed_inputs",
        intensities=(0.0, 1.0),
        seed=42,
    )

    assert sweep.all_perturbed_fingerprints_distinct is True
    assert len(sweep.runs) == 2
    clean_run, pert_run = sweep.runs
    assert clean_run.source_fingerprint is not None
    assert pert_run.source_fingerprint is not None
    assert pert_run.source_fingerprint != clean_run.source_fingerprint
    assert pert_run.fingerprint_changed_from_clean is True

    t_f1_rdf = next(p for p in pert_run.rdf_points if p.metric_name == "t_f1")
    assert t_f1_rdf.clean_value == pytest.approx(1.0)
    assert t_f1_rdf.perturbed_value == pytest.approx(0.0)
    assert t_f1_rdf.rdf == pytest.approx(1.0)
    assert sweep.aupc_by_metric["knowledge_graph.t_f1"] == pytest.approx(0.5)

    # Unmatched alias -> text_mutated=False -> fingerprint_changed_from_clean must be False
    noop_perturbator = CuratedSurfaceEquivalencePerturbator(
        {"NonExistentTerm": ["Alias"]}
    )
    noop_sweep = await runner.run_sweep(
        pipeline_input=p_input,
        pipeline_factory=_pipe_factory,
        perturbator=noop_perturbator,
        references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
        dataset_id="physics_robust_noop",
        work_dir=tmp_path / "perturbed_noop",
        intensities=(0.0, 1.0),
        seed=42,
    )
    _, noop_pert_run = noop_sweep.runs
    assert noop_pert_run.text_mutated is False
    assert noop_pert_run.fingerprint_changed_from_clean is False
