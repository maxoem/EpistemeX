"""Tests for composition-root observability, ``find_components()``, and ``EvaluationSuiteBuilder``."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

import pytest
from episteme_contracts.domain import L2Entity, L2Triple
from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationReport,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
    ProvenanceBinding,
    RetrievedContext,
)
from episteme_contracts.events import (
    AlignmentCompleted,
    EvaluationCompleted,
    EvaluationStarted,
    EvaluatorSliceCompleted,
    PipelineEvent,
)
from episteme_contracts.events_bus import EventObserver
from episteme_contracts.fingerprint import find_components
from episteme_contracts.protocols.evaluation import KnowledgeGraphView
from episteme_contracts.runs import (
    RunManifest,
    RunPhaseRecord,
    RunStatus,
    RunUsageSummary,
)
from episteme_eval.alignment import OptimalBipartiteTripleAligner
from episteme_eval.observability import (
    ObservableAlignerDecorator,
    ObservableEvaluatorDecorator,
    ObservableRetrieverDecorator,
    ensure_observable_aligner,
    ensure_observable_evaluator,
)
from episteme_eval.orchestration import EvaluationSuiteBuilder
from episteme_pipeline.artifacts.builders import (
    build_global_relation_artifact,
    build_linked_entity_artifact,
)
from episteme_pipeline.artifacts.store import JsonArtifactStore
from episteme_pipeline.events import LangfuseObserver, SimpleEventEmitter
from episteme_pipeline.runs.observability import LangfusePublisher
from episteme_pipeline.runs.persistence import JsonRunManifestStore


@dataclass(slots=True)
class _NestedBundle:
    """Slotted nested bundle verifying find_components() discovery."""

    sub_scorer: Any

    def fingerprint(self) -> dict[str, Any]:
        return {"bundle": "nested", "sub": self.sub_scorer.fingerprint()}


class _SubScorer:
    def fingerprint(self) -> str:
        return "sub-scorer-v1"


class _DummyKGEvaluator:
    name = "dummy_kg_eval"
    domain = EvaluationDomain.KNOWLEDGE_GRAPH

    def __init__(self) -> None:
        self.bundle = _NestedBundle(sub_scorer=_SubScorer())

    def fingerprint(self) -> dict[str, Any]:
        return {"name": self.name, "bundle": self.bundle.fingerprint()}

    async def evaluate(
        self,
        predicted: KnowledgeGraphView,
        reference: KnowledgeGraphView,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        del predicted, reference
        matched = (
            sum(
                1
                for e in alignment.edge_alignments
                if e.pred_edge_key and e.ref_edge_key
            )
            if alignment is not None
            else 0
        )
        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint="ev-fp",
            domain=self.domain,
            slice_name="overall",
            metrics=(
                MetricValue(
                    name="matched_edges",
                    domain=self.domain,
                    value=float(matched),
                    threshold=1.0,
                    passes_threshold=(matched >= 1),
                ),
            ),
            alignment_id=(alignment.alignment_id if alignment is not None else None),
        )


class _DummyRetriever:
    def fingerprint(self) -> str:
        return "dummy-ret-v1"

    async def retrieve_context(
        self, query: str, *, max_tokens: int
    ) -> RetrievedContext:
        return RetrievedContext(
            query=query,
            serialized_context=query[:max_tokens],
            token_count=min(len(query), max_tokens),
            retriever_kind="dummy",
        )


class _RecordingObserver(EventObserver):
    def __init__(self) -> None:
        self.events: list[PipelineEvent] = []

    def on_event(self, event: PipelineEvent) -> None:
        self.events.append(event)

    def flush(self) -> None:
        return


def test_ensure_observable_evaluator_is_idempotent_and_discovers_nested() -> None:
    """Verify idempotent wrapping, NonFingerprintable rejection, and find_components() discovery."""
    ev = _DummyKGEvaluator()
    wrapped1 = ensure_observable_evaluator(ev)
    wrapped2 = ensure_observable_evaluator(wrapped1)
    assert isinstance(wrapped1, ObservableEvaluatorDecorator)
    assert wrapped1 is wrapped2

    discovered = find_components(wrapped1)
    assert "inner" in discovered
    assert "inner.bundle" in discovered
    assert "inner.bundle.sub_scorer" in discovered

    ret_wrapped = ensure_observable_evaluator(_DummyRetriever())
    assert isinstance(ret_wrapped, ObservableRetrieverDecorator)

    aligner_wrapped = ensure_observable_aligner(OptimalBipartiteTripleAligner())
    assert isinstance(aligner_wrapped, ObservableAlignerDecorator)

    class _BadNonFingerprintable:
        name = "bad"

    with pytest.raises(TypeError, match="Fingerprintable"):
        ensure_observable_evaluator(_BadNonFingerprintable())


@pytest.mark.asyncio
async def test_suite_builder_from_json_dirs_emits_lifecycle_events_and_records_fingerprints(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify EvaluationSuiteBuilder.from_json_dirs emits lifecycle events, logs timings, and populates ProvenanceBinding."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    reports_dir = tmp_path / "reports"

    manifest_store = JsonRunManifestStore(runs_dir)
    artifact_store = JsonArtifactStore(artifacts_dir)
    run_id = "run-suite-1"

    ent1 = L2Entity(id="e1", label="Concept", name="Mass")
    ent2 = L2Entity(id="e2", label="Concept", name="Acceleration")
    triple = L2Triple(
        subject_id="e1",
        predicate="IMPLIES",
        object_id="e2",
        confidence=1.0,
        scope="global",
    )
    a1 = build_linked_entity_artifact(
        ent1, [], run_id=run_id, phase_name="Stage 2", method="m2"
    )
    a2 = build_linked_entity_artifact(
        ent2, [], run_id=run_id, phase_name="Stage 2", method="m2"
    )
    a3 = build_global_relation_artifact(
        triple, {"IMPLIES": 1}, run_id=run_id, phase_name="Stage 3", method="m3"
    )
    for art in (a1, a2, a3):
        await artifact_store.write_artifact(art)

    manifest_store.write_manifest(
        RunManifest(
            run_id=run_id,
            status=RunStatus.COMPLETED,
            input_fingerprint="inp-1",
            config_fingerprint="cfg-1",
            phase_records=[
                RunPhaseRecord(
                    phase_name="Stage 2",
                    ordinal=2,
                    phase_key="entity_discovery",
                    status=RunStatus.COMPLETED,
                    output_artifact_ids=[
                        a1.artifact_id,
                        a2.artifact_id,
                        a3.artifact_id,
                    ],
                )
            ],
            usage_summary=RunUsageSummary(billed_prompt_tokens=80, prompt_tokens=80),
        )
    )

    rec_obs = _RecordingObserver()
    emitter = SimpleEventEmitter()
    emitter.register_observer(rec_obs)

    suite = (
        EvaluationSuiteBuilder.from_json_dirs(
            runs_dir=runs_dir,
            artifacts_dir=artifacts_dir,
            reports_dir=reports_dir,
            event_emitter=emitter,
        )
        .with_aligner(
            OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
        )
        .with_evaluator(_DummyKGEvaluator())
        .with_retriever(_DummyRetriever())
        .build()
    )

    from episteme_eval.hydration.views import SnapshotKnowledgeGraphView

    gold_kg = SnapshotKnowledgeGraphView(
        entities=[ent1, ent2],
        global_triples=[triple],
    )

    with caplog.at_level(logging.INFO, logger="episteme_eval.observability.decorators"):
        report1 = await suite.evaluate_run(
            run_id,
            references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
            dataset_id="toy-kg",
            evaluation_id="eval-1",
        )
        # Run twice to verify cache_hit=True on second AlignmentCompleted event
        report2 = await suite.evaluate_run(
            run_id,
            references={EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg},
            dataset_id="toy-kg",
            evaluation_id="eval-2",
        )

    assert report1.outcome == "pass"
    assert report1.provenance.authoritative is True
    assert report1.cost_profile.billed_prompt_tokens == 80
    assert "evaluator.dummy_kg_eval" in report1.provenance.evaluator_fingerprints
    assert (
        "evaluator.dummy_kg_eval.inner.bundle.sub_scorer"
        in report1.provenance.evaluator_fingerprints
    )
    assert (
        "aligner.knowledge_graph.OptimalBipartiteTripleAligner"
        in report1.provenance.evaluator_fingerprints
    )
    assert "retriever.0._DummyRetriever" in report1.provenance.evaluator_fingerprints

    started_events = [e for e in rec_obs.events if isinstance(e, EvaluationStarted)]
    align_events = [e for e in rec_obs.events if isinstance(e, AlignmentCompleted)]
    slice_events = [e for e in rec_obs.events if isinstance(e, EvaluatorSliceCompleted)]
    completed_events = [e for e in rec_obs.events if isinstance(e, EvaluationCompleted)]
    assert len(started_events) == 2
    assert len(align_events) == 2
    assert align_events[0].cache_hit is False
    assert align_events[1].cache_hit is True
    assert len(slice_events) == 2
    assert len(completed_events) == 2
    assert (
        completed_events[0].evaluator_fingerprints
        == report1.provenance.evaluator_fingerprints
    )
    assert report2.outcome == "pass"
    assert any("Alignment completed" in rec.message for rec in caplog.records)
    assert any("Evaluator slice completed" in rec.message for rec in caplog.records)


def test_langfuse_observer_and_publisher_link_evaluation_scores() -> None:
    """Verify LangfuseObserver & LangfusePublisher attach evaluation scores to run trace IDs."""

    class _MockSpan:
        def __init__(self) -> None:
            self.updated: list[Any] = []
            self.ended = False

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def update(self, **kwargs: Any) -> None:
            self.updated.append(kwargs)

        def end(self) -> None:
            self.ended = True

    class _MockLangfuseClient:
        def __init__(self) -> None:
            self.scores: list[dict[str, Any]] = []
            self.observations: list[str] = []

        def get_current_trace_id(self) -> str | None:
            return None

        def get_current_observation_id(self) -> str | None:
            return None

        def start_observation(self, *, name: str, **kwargs: Any) -> _MockSpan:
            self.observations.append(name)
            return _MockSpan()

        def start_as_current_observation(
            self, *, name: str, **kwargs: Any
        ) -> _MockSpan:
            self.observations.append(name)
            return _MockSpan()

        def create_score(self, **kwargs: Any) -> None:
            self.scores.append(kwargs)

        def flush(self) -> None:
            return None

    client = _MockLangfuseClient()
    obs = LangfuseObserver(client=client)
    obs.on_event(
        EvaluationStarted(
            evaluation_id="eval-lf",
            run_id="run-lf",
            dataset_id="ds-1",
            domains=["knowledge_graph"],
            evaluator_names=["dummy"],
        )
    )
    obs.on_event(
        AlignmentCompleted(
            alignment_id="al-1",
            run_id="run-lf",
            dataset_id="ds-1",
            domain="knowledge_graph",
            aligner_fingerprint="fp-1",
            matched_nodes=2,
            matched_edges=1,
        )
    )
    obs.on_event(
        EvaluatorSliceCompleted(
            evaluation_id="eval-lf",
            run_id="run-lf",
            evaluator_name="dummy",
            domain="knowledge_graph",
            slice_name="overall",
            metrics={"strict_f1": 0.91},
        )
    )
    obs.on_event(
        EvaluationCompleted(
            evaluation_id="eval-lf",
            run_id="run-lf",
            metrics={"knowledge_graph.strict_f1": 0.91},
            outcome="pass",
        )
    )
    assert len(client.scores) >= 2
    assert len(client.observations) == 4

    pub_client = _MockLangfuseClient()
    publisher = LangfusePublisher(client=pub_client)
    report = EvaluationReport(
        evaluation_id="eval-lf",
        dataset_id="ds-1",
        provenance=ProvenanceBinding(run_id="run-lf"),
        slices=(
            EvaluationSliceResult(
                evaluator_name="dummy",
                evaluator_fingerprint="fp",
                domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                metrics=(
                    MetricValue(
                        name="strict_f1",
                        domain=EvaluationDomain.KNOWLEDGE_GRAPH,
                        value=0.91,
                    ),
                ),
            ),
        ),
        outcome="pass",
    )
    publisher.publish_evaluation(report)
    assert len(pub_client.scores) == 1
    assert pub_client.scores[0]["value"] == pytest.approx(0.91)


@pytest.mark.asyncio
async def test_suite_determinism_curation_propagation_cache_and_cross_domain_alignment(
    tmp_path: Path,
) -> None:
    """Verify deterministic dataset_fingerprint, curation_ledger enforcement, cache propagation, and cross-domain routing."""
    from episteme_contracts.curation import EpistemicCurationLedger
    from episteme_contracts.domain import L1Document, TheoryNet
    from episteme_contracts.evaluation import CostLatencyProfile
    from episteme_eval.alignment import GraphAlignmentCache
    from episteme_eval.hydration import RunSnapshot
    from episteme_eval.hydration.graph_reader import InMemoryEmbeddingGraphReader
    from episteme_eval.hydration.views import (
        SnapshotArgumentGraphView,
        SnapshotCascadeView,
        SnapshotGroundingView,
        SnapshotKnowledgeGraphView,
        SnapshotRetrievalView,
        SnapshotTemporalTrajectoryView,
        SnapshotTheoryNetView,
    )

    # 1. ensure_observable_evaluator propagates cache into inner aligner even when already wrapped
    cache = GraphAlignmentCache(tmp_path / "reports")
    wrapped_once = ensure_observable_aligner(
        OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
    )
    assert wrapped_once.inner.cache is None
    ensure_observable_evaluator(wrapped_once, cache=cache)
    assert wrapped_once.cache is cache
    assert wrapped_once.inner.cache is cache

    # 2. dataset_fingerprint is identical across distinct SnapshotKnowledgeGraphView instances
    from episteme_eval.orchestration.suite_builder import _compute_reference_fingerprint

    gold_kg_1 = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Concept", name="Mass"),
            L2Entity(id="g2", label="Concept", name="Acceleration"),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="IMPLIES",
                object_id="g2",
                confidence=1.0,
                scope="global",
            )
        ],
    )
    gold_kg_2 = SnapshotKnowledgeGraphView(
        entities=[
            L2Entity(id="g1", label="Concept", name="Mass"),
            L2Entity(id="g2", label="Concept", name="Acceleration"),
        ],
        global_triples=[
            L2Triple(
                subject_id="g1",
                predicate="IMPLIES",
                object_id="g2",
                confidence=1.0,
                scope="global",
            )
        ],
    )
    assert _compute_reference_fingerprint(
        {EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg_1}
    ) == _compute_reference_fingerprint({EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg_2})

    # 3. Cross-domain alignment routing for SPAN_GROUNDING evaluator + curation_ledger enforcement
    class _CrossDomainGroundingEval:
        name = "grounding_with_align"
        domain = EvaluationDomain.SPAN_GROUNDING

        def fingerprint(self) -> str:
            return "grounding-with-align-v1"

        async def evaluate(
            self,
            predicted: Any,
            reference: Any,
            *,
            alignment: GraphAlignment | None = None,
        ) -> EvaluationSliceResult:
            del predicted, reference
            assert alignment is not None
            assert alignment.domain == EvaluationDomain.KNOWLEDGE_GRAPH
            matched = sum(1 for n in alignment.node_alignments if n.ref_id is not None)
            return EvaluationSliceResult(
                evaluator_name=self.name,
                evaluator_fingerprint="g-fp",
                domain=self.domain,
                slice_name="overall",
                metrics=(
                    MetricValue(
                        name="aligned_nodes",
                        domain=self.domain,
                        value=float(matched),
                    ),
                ),
                alignment_id=alignment.alignment_id,
            )

    snap = RunSnapshot(
        run_id="r-suite-check",
        manifest=None,
        provenance=ProvenanceBinding(run_id="r-suite-check"),
        cost_profile=CostLatencyProfile(),
        schema=OptimalBipartiteTripleAligner().schema,
        grounding=SnapshotGroundingView(
            documents=[
                L1Document(
                    id="d1",
                    title="Doc",
                    source_path="doc.md",
                    chapter_count=1,
                    chunk_count=1,
                )
            ]
        ),
        knowledge_graph=gold_kg_1,
        argument_graph=SnapshotArgumentGraphView(),
        theory_net=SnapshotTheoryNetView(theory_net=TheoryNet(atoms=[], relations=[])),
        cascade=SnapshotCascadeView(),
        retrieval=SnapshotRetrievalView(
            graph_reader=InMemoryEmbeddingGraphReader(),
            cost_profile=CostLatencyProfile(),
        ),
        temporal_trajectory=SnapshotTemporalTrajectoryView(),
    )

    ledger = EpistemicCurationLedger(must_link_entities={("g1", "g1")})
    other_ledger = EpistemicCurationLedger(cannot_link_entities={("g1", "g2")})

    # Mismatch between evaluate_snapshot(curation_ledger=...) and unconfigured aligner must fail loudly
    suite_no_ledger = (
        EvaluationSuiteBuilder()
        .with_aligner(
            OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
        )
        .with_evaluator(_CrossDomainGroundingEval())
        .build()
    )
    with pytest.raises(ValueError, match="curation_ledger"):
        await suite_no_ledger.evaluate_snapshot(
            snap,
            references={
                EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg_2,
                EvaluationDomain.SPAN_GROUNDING: snap.grounding,
            },
            curation_ledger=other_ledger,
        )

    # Binding via with_curation_ledger() propagates to aligners and records truthful fingerprint
    suite_with_ledger = (
        EvaluationSuiteBuilder()
        .with_curation_ledger(ledger)
        .with_alignment_cache(cache)
        .with_aligner(
            OptimalBipartiteTripleAligner(domain=EvaluationDomain.KNOWLEDGE_GRAPH)
        )
        .with_evaluator(
            _CrossDomainGroundingEval(),
            alignment_domain=EvaluationDomain.KNOWLEDGE_GRAPH,
        )
        .build()
    )
    report = await suite_with_ledger.evaluate_snapshot(
        snap,
        references={
            EvaluationDomain.KNOWLEDGE_GRAPH: gold_kg_2,
            EvaluationDomain.SPAN_GROUNDING: snap.grounding,
        },
        dataset_id="kg-ground-ds",
    )
    assert report.provenance.curation_ledger_fingerprint is not None
    assert report.slices[0].alignment_id is not None
    assert report.slices[0].metrics[0].value == pytest.approx(2.0)
