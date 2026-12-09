"""Unit tests for pure evaluation contracts, events bus, schemas, and role-view protocols."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

import pytest
from episteme_contracts import (
    AlignmentCompleted,
    AlignmentStatus,
    AnchoredAssertion,
    ArgumentGraphView,
    ArtifactReader,
    AttributeAgreementMatrix,
    AttributeFieldAgreement,
    CascadeView,
    ConfidenceInterval,
    ConformalDecisionRecord,
    ConfusionMatrixResult,
    ContextRetriever,
    CostLatencyProfile,
    EdgeAlignment,
    EvaluationComparison,
    EvaluationCompleted,
    EvaluationDomain,
    EvaluationJudgment,
    EvaluationReport,
    EvaluationRubric,
    EvaluationSliceResult,
    EvaluationStarted,
    Evaluator,
    EvaluatorSliceCompleted,
    FormalSignatureLedger,
    GraphAligner,
    GraphAlignment,
    GraphReader,
    GroundingView,
    KnowledgeGraphView,
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    MetricValue,
    MondrianStratumCoverage,
    NLIVerifier,
    NodeAlignment,
    NoOpEventEmitter,
    PairedMetricDelta,
    ProjectedTheorySubgraphQuery,
    ProvenanceBinding,
    ReadOnlyArtifactEnvelope,
    ReasoningFaithfulnessMatrix,
    ReifiedInferenceView,
    RetrievalView,
    RetrievedContext,
    RubricCriterion,
    RubricRatingLevel,
    RunManifest,
    RunManifestReader,
    RunUsageSummary,
    ScenarioSummary,
    SchemaConfig,
    StructuredLLM,
    StructuredPredictable,
    TemporalTrajectoryView,
    TenabilitySummary,
    TextAnchor,
    TheoryAtom,
    TheoryNet,
    TheoryNetView,
    TheoryRelation,
    TheorySubgraphQuery,
    UncensoredCascadeItem,
    UncensoredCascadeReference,
    UnsupervisedEvaluator,
    VerificationVerdictSummary,
    get_event_emitter,
    stable_fingerprint,
    use_event_emitter,
)
from pydantic import ValidationError


def test_evaluation_models_are_frozen_and_support_higher_order_alignment() -> None:
    """Verify evaluation DTOs are immutable and GraphAlignment resolves higher-order edges."""
    node_align = NodeAlignment(
        pred_id="p_n1",
        ref_id="r_n1",
        similarity=0.95,
        status=AlignmentStatus.EXACT,
        grounding_status="grounded",
    )
    edge_align = EdgeAlignment(
        pred_edge_key="e_undercut",
        ref_edge_key="ref_undercut",
        pred_premise_ids=("p_n1", "p_n2"),
        pred_target_id="e_base",
        ref_premise_ids=("r_n1", "r_n2"),
        ref_target_id="ref_base",
        target_kind="edge",
        pred_relation="UNDERCUTS",
        ref_relation="UNDERCUTS",
        similarity=0.91,
        polarity_concordant=True,
        status=AlignmentStatus.SOFT_MATCH,
    )
    attr_matrix = AttributeAgreementMatrix(
        aligned_coverage_recall=0.92,
        node_fields={
            "intensional_mode": AttributeFieldAgreement(
                field_name="intensional_mode",
                exact_agreement_rate=0.9,
                matched_count=9,
                total_compared=10,
                residual_counts={"asserted->attributed": 1},
            )
        },
        overall_agreement=0.9,
    )
    unthresholded_edge = EdgeAlignment(
        pred_edge_key="e_soft",
        ref_edge_key="ref_soft",
        pred_premise_ids=("p_n1",),
        pred_target_id="p_n2",
        ref_premise_ids=("r_n1",),
        ref_target_id="r_n2",
        similarity=0.42,
        status=AlignmentStatus.SOFT_MATCH,
    )
    alignment = GraphAlignment(
        alignment_id="align-1",
        run_id="run-1",
        dataset_id="scierc",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        aligner_fingerprint="fp-align",
        node_alignments=(node_align,),
        edge_alignments=(edge_align,),
        unthresholded_edge_alignments=(unthresholded_edge,),
        unthresholded_standalone_edge_alignments=(unthresholded_edge,),
        attribute_agreement=attr_matrix,
    )
    assert alignment.ref_id_for_pred("p_n1") == "r_n1"
    assert alignment.pred_id_for_ref("r_n1") == "p_n1"
    assert alignment.is_matched_pred_node("p_n1") is True
    assert alignment.is_matched_pred_edge("e_undercut") is True
    assert alignment.is_matched_pred_edge("missing") is False
    assert alignment.node_status_for_pred("p_n1") == AlignmentStatus.EXACT
    assert alignment.node_status_for_pred("missing") is None
    assert alignment.edge_status_for_pred("e_undercut") == AlignmentStatus.SOFT_MATCH
    assert alignment.edge_status_for_pred("missing") is None
    assert len(alignment.unthresholded_edge_alignments) == 1
    assert len(alignment.unthresholded_standalone_edge_alignments) == 1
    assert alignment.attribute_agreement is not None
    assert alignment.attribute_agreement.aligned_coverage_recall == pytest.approx(0.92)

    reloaded_align = GraphAlignment.model_validate_json(alignment.model_dump_json())
    assert reloaded_align == alignment

    with pytest.raises(ValidationError):
        alignment.run_id = "mutated"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        attr_matrix.overall_agreement = 0.0  # type: ignore[misc]


def test_cost_latency_profile_from_usage_summary_separates_billed_and_cached() -> None:
    """Verify CostLatencyProfile preserves billed vs. cached token/USD breakdown."""
    usage = RunUsageSummary(
        billed_prompt_tokens=1000,
        billed_completion_tokens=200,
        cached_prompt_tokens=500,
        cached_completion_tokens=100,
        prompt_tokens=1500,
        completion_tokens=300,
        cached_llm_hits=3,
        stage_latencies_seconds={"stage1": 0.4, "stage2": 1.6},
        estimated_billed_cost_usd=0.0027,
        estimated_total_cost_usd=0.00405,
        model_pricing_metadata={"gpt-4o-mini": {"prompt": 0.15, "completion": 0.60}},
    )
    manifest = RunManifest(run_id="run-u1", usage_summary=usage)
    assert manifest.usage_summary is not None

    profile = CostLatencyProfile.from_usage_summary(
        manifest.usage_summary,
        system1_fast_exit_rate=0.75,
    )
    assert profile.wall_clock_seconds == pytest.approx(2.0)
    assert profile.billed_prompt_tokens == 1000
    assert profile.cached_prompt_tokens == 500
    assert profile.prompt_tokens == 1500
    assert profile.estimated_billed_cost_usd < profile.estimated_total_cost_usd
    assert profile.system1_fast_exit_rate == pytest.approx(0.75)


def test_report_comparison_confusion_rubric_and_conformal_contracts() -> None:
    """Verify EvaluationReport, EvaluationComparison, ConfusionMatrixResult, and rubrics."""
    ci = ConfidenceInterval(lower=0.05, upper=0.15, low_power=True)
    metric = MetricValue(
        name="strict_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        value=0.82,
        ci=ci,
        low_power=True,
    )
    cm = ConfusionMatrixResult(
        task_name="entity_type",
        labels=("Concept", "Person"),
        matrix=((10, 1), (0, 9)),
        unconditioned_labels=("Concept", "Person", "OMITTED", "SPURIOUS"),
        unconditioned_matrix=(
            (10, 1, 2, 0),
            (0, 9, 1, 0),
            (0, 0, 0, 0),
            (1, 0, 0, 0),
        ),
        aligned_recall_coverage=0.87,
        macro_f1=0.95,
        matthews_corrcoef=0.90,
    )
    faith = ReasoningFaithfulnessMatrix(
        task_name="graph_qa",
        correct_and_grounded=8,
        correct_and_ungrounded=2,
        incorrect_and_grounded=1,
        incorrect_and_ungrounded=1,
        unfaithful_shortcut_rate=0.2,
        grounded_accuracy=8 / 12,
    )
    sl = EvaluationSliceResult(
        evaluator_name="ExactEval",
        evaluator_fingerprint="fp-eval",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        metrics=(metric,),
        confusion_matrices=(cm,),
        faithfulness_matrices=(faith,),
    )
    prov = ProvenanceBinding(
        run_id="run-1",
        evaluator_fingerprints={"ExactEval": "fp-eval"},
    )
    report = EvaluationReport(
        evaluation_id="eval-1",
        dataset_id="scierc",
        provenance=prov,
        slices=(sl,),
        outcome="pass",
    )
    found = report.metric_by_name("strict_f1", domain=EvaluationDomain.KNOWLEDGE_GRAPH)
    assert found is not None
    assert found.value == pytest.approx(0.82)

    delta = PairedMetricDelta(
        metric_name="strict_f1",
        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        baseline_value=0.72,
        candidate_value=0.82,
        delta=0.10,
        ci=ci,
        low_power=True,
        winner="candidate",
    )
    cmp = EvaluationComparison(
        comparison_id="cmp-1",
        baseline_run_id="run-0",
        candidate_run_id="run-1",
        dataset_id="scierc",
        deltas=(delta,),
    )
    assert cmp.deltas[0].winner == "candidate"

    rubric = EvaluationRubric(
        rubric_id="r-1",
        name="L3 Quality",
        criteria=(
            RubricCriterion(
                name="soundness",
                description="Logical validity",
                levels=(
                    RubricRatingLevel(
                        level="high", label="High", description="Valid", score=1.0
                    ),
                ),
            ),
        ),
    )
    judgment = EvaluationJudgment(
        artifact_ref="atom-1",
        rubric_id=rubric.rubric_id,
        criterion="soundness",
        level="high",
        score=1.0,
    )
    rec = ConformalDecisionRecord(
        record_id="rec-1",
        phase_key="argument_mining",
        task_id="p4_arc",
        document_id="doc-42",
        language="en",
        item_id="item-1",
        prediction_set=("SUPPORTS_ARG",),
        selected_value="SUPPORTS_ARG",
        class_probability=0.92,
        empirical_accuracy=0.95,
        fast_exit=True,
    )
    reloaded_rec = ConformalDecisionRecord.model_validate_json(rec.model_dump_json())
    assert reloaded_rec == rec
    assert reloaded_rec.document_id == "doc-42"
    with pytest.raises(ValidationError):
        rec.document_id = "mutated"  # type: ignore[misc]
    ctx = RetrievedContext(
        query="What causes X?",
        serialized_context="A supports B.",
        token_count=4,
        retrieved_item_ids=("a1",),
        retrieved_text_spans=("A supports B.",),
        retriever_kind="theory_graph",
    )
    assert judgment.score == 1.0
    assert rec.fast_exit is True
    assert ctx.token_count == 4


def test_events_bus_contextvars_and_reconciled_evaluation_events() -> None:
    """Verify contextvars event bus and extended EvaluationCompleted contract."""
    assert isinstance(get_event_emitter(), NoOpEventEmitter)
    captured: list[object] = []

    class _Recorder:
        def on_event(self, event: object) -> None:
            captured.append(event)

        def flush(self) -> None:
            return

    class _SimpleBus:
        def __init__(self) -> None:
            self._obs: list[object] = []

        def emit(self, event: object) -> None:
            for obs in self._obs:
                obs.on_event(event)  # type: ignore[attr-defined]

        def register_observer(self, observer: object) -> None:
            self._obs.append(observer)

        def unregister_observer(self, observer: object) -> None:
            self._obs.remove(observer)

        def flush(self) -> None:
            for obs in self._obs:
                obs.flush()  # type: ignore[attr-defined]

        def get_observer_telemetry(self) -> dict[str, object]:
            return {"events_delivered": {}, "observer_errors": {}}

    bus = _SimpleBus()
    bus.register_observer(_Recorder())

    with use_event_emitter(bus):
        emitter = get_event_emitter()
        emitter.emit(
            EvaluationStarted(
                evaluation_id="ev-1",
                run_id="run-1",
                dataset_id="scierc",
                domains=["knowledge_graph"],
                evaluator_names=["ExactEval"],
            )
        )
        emitter.emit(
            AlignmentCompleted(
                alignment_id="al-1",
                run_id="run-1",
                dataset_id="scierc",
                domain="knowledge_graph",
                aligner_fingerprint="fp-al",
                matched_nodes=5,
                matched_edges=4,
            )
        )
        emitter.emit(
            EvaluatorSliceCompleted(
                evaluation_id="ev-1",
                run_id="run-1",
                evaluator_name="ExactEval",
                domain="knowledge_graph",
                metrics={"strict_f1": 0.8},
            )
        )
        emitter.emit(
            EvaluationCompleted(
                evaluation_id="ev-1",
                run_id="run-1",
                metrics={"strict_f1": 0.8},
                outcome="pass",
                dataset_id="scierc",
                domain="knowledge_graph",
                duration_seconds=0.25,
                authoritative=True,
                evaluator_fingerprints={"ExactEval": "fp-eval"},
            )
        )

    assert isinstance(get_event_emitter(), NoOpEventEmitter)
    assert len(captured) == 4
    assert isinstance(captured[-1], EvaluationCompleted)
    assert captured[-1].authoritative is True


def test_schema_config_alignment_fields_and_text_anchor_table_coords() -> None:
    """Verify SchemaConfig symmetric/inverse/functional helpers and deterministic serialization."""
    schema = SchemaConfig(
        functional_relations=frozenset({"INSTANCE_OF", "SUBCLASS_OF"})
    )
    assert schema.is_symmetric_relation("contradicts") is True
    assert schema.get_inverse_relation("PART_OF") == "HAS_PART"
    assert schema.get_inverse_relation("has_part") == "PART_OF"
    assert schema.is_functional_relation("INSTANCE_OF") is True

    dumped = schema.model_dump(mode="json")
    assert dumped["functional_relations"] == ["INSTANCE_OF", "SUBCLASS_OF"]
    assert dumped["symmetric_relations"] == sorted(schema.symmetric_relations)
    assert stable_fingerprint(dumped) == stable_fingerprint(
        SchemaConfig(
            functional_relations=frozenset({"SUBCLASS_OF", "INSTANCE_OF"})
        ).model_dump(mode="json")
    )

    anchor = TextAnchor(table_id="t1", table_row=2, table_col=3)
    assert anchor.table_row == 2
    assert anchor.table_col == 3


def test_role_view_and_eval_protocols_structural_subtyping() -> None:
    """Verify structural protocol conformance for NLI, StructuredLLM, and role views."""

    class _DummyNLI:
        def fingerprint(self) -> str:
            return "nli-fp"

        def predict_nli(
            self, pairs: Sequence[tuple[str, str]]
        ) -> Sequence[tuple[float, float, float]]:
            return [(0.8, 0.1, 0.1) for _ in pairs]

    class _DummyRetriever:
        def fingerprint(self) -> str:
            return "ret-fp"

        async def retrieve_context(
            self, query: str, *, max_tokens: int
        ) -> RetrievedContext:
            return RetrievedContext(
                query=query,
                serialized_context="",
                token_count=0,
                retriever_kind="dummy",
            )

    class _DummyLLM:
        async def predict_structured(
            self,
            output_cls: type[object],
            prompt_bundle: object,
            strategy: object = "direct_constrained",
            fallback_behavior: object = "retry_then_omit",
            llm_kwargs: dict[str, object] | None = None,
            **prompt_args: object,
        ) -> object:
            return output_cls()

        async def predict_text(
            self,
            prompt: object,
            llm_kwargs: dict[str, object] | None = None,
            **prompt_args: object,
        ) -> str:
            return "ok"

    class _DummyManifestReader:
        def read_manifest(self, run_id: str) -> RunManifest | None:
            return None

        def list_manifests(self) -> list[RunManifest]:
            return []

    class _DummyArtifactReader:
        async def get_artifact(
            self, artifact_id: str
        ) -> ReadOnlyArtifactEnvelope | None:
            return None

        async def list_run_artifacts(
            self, run_id: str
        ) -> Sequence[ReadOnlyArtifactEnvelope]:
            return []

        async def list_conformal_decisions(
            self, run_id: str
        ) -> Sequence[ConformalDecisionRecord]:
            return []

    class _DummyGroundingView:
        def documents(self) -> Sequence[L1Document]:
            return ()

        def chunks(self) -> Sequence[L1Chunk]:
            return ()

        def anchored_spans(self) -> Sequence[AnchoredAssertion]:
            return ()

    class _DummyKGView:
        def entities(self) -> Sequence[L2Entity]:
            return ()

        def conceptions(self) -> Sequence[object]:
            return ()

        def triples(
            self, scope: Literal["local", "global", "all"] = "all"
        ) -> Sequence[L2Triple]:
            return ()

        def equivalence_clusters(self) -> Mapping[str, frozenset[str]]:
            return {}

    class _DummyArgView:
        def atoms(self) -> Sequence[TheoryAtom]:
            return ()

        def relations(self) -> Sequence[TheoryRelation]:
            return ()

        def reified_inferences(self) -> Sequence[ReifiedInferenceView]:
            return ()

        def atoms_by_perspective(self, perspective: str) -> Sequence[TheoryAtom]:
            return ()

        def fusion_clusters(self) -> Mapping[str, frozenset[str]]:
            return {}

    class _DummyTheoryNetView:
        def theory_net(self) -> TheoryNet:
            return TheoryNet()

        def subgraph_query(self) -> TheorySubgraphQuery:
            return ProjectedTheorySubgraphQuery()

        def enrichments(self) -> Sequence[TenabilitySummary]:
            return ()

    class _DummyCascadeView:
        @property
        def decision_metrics(self) -> dict[str, object]:
            return {}

        def conformal_records(
            self, stage_key: str | None = None
        ) -> Sequence[ConformalDecisionRecord]:
            return ()

        def verification_verdicts(self) -> Sequence[VerificationVerdictSummary]:
            return ()

        def signature_ledger(self) -> FormalSignatureLedger | None:
            return None

        def operationalized_scenarios(self) -> Sequence[ScenarioSummary]:
            return ()

    class _DummyRetrievalView:
        def graph_reader(self) -> GraphReader:
            raise NotImplementedError

        def cost_profile(self) -> CostLatencyProfile:
            return CostLatencyProfile()

    class _DummyTrajectoryView:
        def epoch_snapshots(self) -> Sequence[TheoryNetView]:
            return ()

        def cost_profile(self) -> CostLatencyProfile:
            return CostLatencyProfile()

    class _DummyAligner:
        domain = EvaluationDomain.KNOWLEDGE_GRAPH

        def fingerprint(self) -> str:
            return "al-fp"

        async def align(
            self,
            predicted: KnowledgeGraphView,
            reference: KnowledgeGraphView,
            *,
            run_id: str = "",
            dataset_id: str = "",
        ) -> GraphAlignment:
            return GraphAlignment(
                alignment_id="a1",
                run_id=run_id,
                dataset_id=dataset_id,
                domain=self.domain,
                aligner_fingerprint=self.fingerprint(),
            )

    class _DummyEvaluator:
        name = "dummy_eval"
        domain = EvaluationDomain.KNOWLEDGE_GRAPH

        def fingerprint(self) -> str:
            return "ev-fp"

        async def evaluate(
            self,
            predicted: KnowledgeGraphView,
            reference: KnowledgeGraphView,
            *,
            alignment: GraphAlignment | None = None,
        ) -> EvaluationSliceResult:
            return EvaluationSliceResult(
                evaluator_name=self.name,
                evaluator_fingerprint=self.fingerprint(),
                domain=self.domain,
            )

    class _DummyUnsupEvaluator:
        name = "dummy_unsup"
        domain = EvaluationDomain.THEORY_NET

        def fingerprint(self) -> str:
            return "un-fp"

        def evaluate_unsupervised(
            self, predicted: TheoryNetView
        ) -> EvaluationSliceResult:
            return EvaluationSliceResult(
                evaluator_name=self.name,
                evaluator_fingerprint=self.fingerprint(),
                domain=self.domain,
            )

    assert isinstance(_DummyNLI(), NLIVerifier)
    assert isinstance(_DummyRetriever(), ContextRetriever)
    assert isinstance(_DummyLLM(), StructuredPredictable)
    assert isinstance(_DummyLLM(), StructuredLLM)
    assert isinstance(_DummyManifestReader(), RunManifestReader)
    assert isinstance(_DummyArtifactReader(), ArtifactReader)
    assert isinstance(_DummyGroundingView(), GroundingView)
    assert isinstance(_DummyKGView(), KnowledgeGraphView)
    assert isinstance(_DummyArgView(), ArgumentGraphView)
    assert isinstance(_DummyTheoryNetView(), TheoryNetView)
    assert isinstance(_DummyCascadeView(), CascadeView)
    assert isinstance(_DummyRetrievalView(), RetrievalView)
    assert isinstance(_DummyTrajectoryView(), TemporalTrajectoryView)
    assert isinstance(_DummyAligner(), GraphAligner)
    assert isinstance(_DummyEvaluator(), Evaluator)
    assert isinstance(_DummyUnsupEvaluator(), UnsupervisedEvaluator)


def test_uncensored_cascade_and_mondrian_contracts_validation_and_round_trip() -> None:
    """Verify WP-4A cascade reference contracts enforce bounds, immutability, and JSON round-trip."""
    ci_cluster = ConfidenceInterval(
        lower=0.02,
        upper=0.14,
        method="cluster_bootstrap",
        resamples=10_000,
        low_power=False,
    )
    ci_cp = ConfidenceInterval(
        lower=0.01,
        upper=0.18,
        method="clopper_pearson",
        resamples=0,
        low_power=True,
    )
    stratum = MondrianStratumCoverage(
        stratum_key="task=p4_arc|lang=de",
        axis="task_language",
        sample_size=25,
        document_count=12,
        target_alpha=0.05,
        empirical_miscoverage=0.08,
        coverage_gap=0.03,
        singleton_fast_exit_rate=0.8,
        false_accept_rate=0.05,
        cluster_ci=ci_cluster,
        clopper_pearson_ci=ci_cp,
        low_power=True,
        calibration_variance={"n_cal": 100, "beta_a": 96, "beta_b": 5},
    )
    reloaded_stratum = MondrianStratumCoverage.model_validate_json(
        stratum.model_dump_json()
    )
    assert reloaded_stratum == stratum

    item = UncensoredCascadeItem(
        item_id="item-1",
        true_label="SUPPORTS_ARG",
        document_id="doc-1",
        topic_id="mechanics",
        phase_key="argument_mining",
        task_id="p4_arc",
        language="de",
        expected_route="fast_exit",
        evidence_grounded=True,
    )
    ref = UncensoredCascadeReference(
        items=(item,),
        calibration_document_ids=frozenset({"cal-1"}),
        calibration_topic_ids=frozenset({"optics"}),
        calibration_size=200,
        stratum_calibration_sizes={"lang=de": 100},
        target_alpha=0.05,
        stage_alphas={"argument_mining": 0.04},
        stratum_alphas={"lang=de": 0.05},
        router_labels=("FORMAL_CASCADE", "DQBAF_ONLY"),
    )
    reloaded_ref = UncensoredCascadeReference.model_validate_json(ref.model_dump_json())
    assert reloaded_ref == ref
    with pytest.raises(ValidationError):
        ref.target_alpha = 0.1  # type: ignore[misc]
    with pytest.raises(ValidationError):
        UncensoredCascadeReference(target_alpha=1.0)
    with pytest.raises(ValidationError):
        UncensoredCascadeReference(stage_alphas={"p4_arc": 0.0})
    with pytest.raises(ValidationError):
        UncensoredCascadeReference(stratum_calibration_sizes={"lang=de": -1})
    with pytest.raises(ValidationError):
        ConformalDecisionRecord(
            record_id="r-0",
            phase_key="argument_mining",
            task_id="p4_arc",
            item_id="i-0",
            propensity_score=0.0,
        )
