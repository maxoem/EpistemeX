"""Resumable per-document benchmark runner with statistical & Pareto aggregation.

Executes Episteme pipelines, Tier-0 sanity floors, Tier-1 same-backbone
baselines, and hydrated external predictions isolated strictly per ``doc_id``
(preventing cross-document entity merging and edge leakage), enforces
:class:`BenchmarkRunManifestConfig` and :class:`PromptLockManifest` test-split
leakage checks before execution, checkpoints every ``(system_id, doc_id)``
atomically on disk, aggregates sufficient statistics into
:class:`ClusterMetricSeries`, and emits paired
:class:`StatisticalComparisonEngine` reports plus
:class:`ParetoEfficiencyEvaluator` frontiers.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from episteme_contracts.domain import L1Chunk, L1Document, TextAnchor
from episteme_contracts.evaluation import (
    AlignmentStatus,
    BenchmarkRunManifestConfig,
    CostLatencyProfile,
    EvaluationComparison,
    EvaluationDomain,
    EvaluationReport,
    GraphAlignment,
    MetricValue,
    PromptLockManifest,
    PromptRegime,
    ProvenanceBinding,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.schema import SchemaConfig
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.baselines.base import BaselineExecutionResult
from episteme_eval.baselines.external import (
    ExternalPredictionFormat,
    ingest_external_baseline,
    ingest_external_baseline_bundle,
)
from episteme_eval.benchmarks.base import BenchmarkBundle
from episteme_eval.hydration.loader import RunSnapshotLoader
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
)
from episteme_eval.orchestration.ablation import RunnablePipeline
from episteme_eval.orchestration.prompt_governance import (
    load_canonical_domain_neutral_bundle,
    resolve_prompt_governance,
    validate_prompt_lock_preflight,
)
from episteme_eval.orchestration.suite_builder import EvaluationSuite

if TYPE_CHECKING:
    from episteme_eval.statistics.bootstrap import (
        ClusterMetricSeries,
        PRFClusterStats,
        StatisticalComparisonEngine,
    )
    from episteme_eval.statistics.pareto import (
        ParetoEfficiencyEvaluator,
        ParetoFrontierReport,
        ParetoRunPoint,
    )

logger = logging.getLogger(__name__)

_STATS_MODELS_REBUILT = False


def _ensure_stats_models_rebuilt() -> None:
    """Resolve deferred ``episteme_eval.statistics`` Pydantic annotations once."""
    global _STATS_MODELS_REBUILT
    if _STATS_MODELS_REBUILT:
        return
    from episteme_eval.statistics.bootstrap import (
        ClusterMetricSeries as _ClusterMetricSeries,
    )
    from episteme_eval.statistics.pareto import (
        ParetoFrontierReport as _ParetoFrontierReport,
    )

    namespace = {
        "ClusterMetricSeries": _ClusterMetricSeries,
        "ParetoFrontierReport": _ParetoFrontierReport,
    }
    PerDocumentSystemSummary.model_rebuild(_types_namespace=namespace)
    PerDocumentBenchmarkReport.model_rebuild(_types_namespace=namespace)
    PromptArchitectureAblationReport.model_rebuild(_types_namespace=namespace)
    _STATS_MODELS_REBUILT = True


_MATCHED_STATUSES = frozenset(
    {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
)


def _atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text to ``path`` via sibling temporary file replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    tmp_path.replace(path)


def _is_snapshot_empty(snapshot: RunSnapshot) -> bool:
    """Return ``True`` when a snapshot contains zero predicted L2/L3 items."""
    kg = snapshot.knowledge_graph
    arg = snapshot.argument_graph
    return (
        len(kg.entities()) == 0
        and len(kg.triples("all")) == 0
        and len(arg.atoms()) == 0
        and len(arg.relations()) == 0
    )


def _default_references_for_bundle(
    doc_bundle: BenchmarkBundle,
) -> dict[EvaluationDomain, Any]:
    """Project a single-document :class:`BenchmarkBundle` into evaluation role views."""
    refs: dict[EvaluationDomain, Any] = {
        EvaluationDomain.SPAN_GROUNDING: doc_bundle.to_grounding_view(),
    }
    if doc_bundle.entities or doc_bundle.triples:
        refs[EvaluationDomain.KNOWLEDGE_GRAPH] = doc_bundle.to_knowledge_graph_view()
    if doc_bundle.atoms or doc_bundle.relations:
        refs[EvaluationDomain.ARGUMENT_HYPERGRAPH] = doc_bundle.to_argument_graph_view()
    if doc_bundle.theory_net is not None or doc_bundle.atoms or doc_bundle.relations:
        refs[EvaluationDomain.THEORY_NET] = doc_bundle.to_theory_net_view()
    return refs


def _aggregate_cost_profiles(
    profiles: Sequence[CostLatencyProfile],
) -> CostLatencyProfile:
    """Sum token, cost, latency, and peak-memory telemetry across per-doc profiles."""
    if not profiles:
        return CostLatencyProfile()
    stage_latencies: dict[str, float] = {}
    mem_values: list[float] = []
    fast_exit_values: list[float] = []
    lean_values: list[float] = []
    for prof in profiles:
        for stage, val in prof.stage_latencies_seconds.items():
            stage_latencies[stage] = round(stage_latencies.get(stage, 0.0) + val, 6)
        if prof.peak_memory_mb is not None:
            mem_values.append(prof.peak_memory_mb)
        if prof.system1_fast_exit_rate is not None:
            fast_exit_values.append(prof.system1_fast_exit_rate)
        if prof.lean_kernel_seconds is not None:
            lean_values.append(prof.lean_kernel_seconds)
    return CostLatencyProfile(
        wall_clock_seconds=round(sum(p.wall_clock_seconds for p in profiles), 6),
        stage_latencies_seconds=stage_latencies,
        billed_prompt_tokens=sum(p.billed_prompt_tokens for p in profiles),
        billed_completion_tokens=sum(p.billed_completion_tokens for p in profiles),
        cached_prompt_tokens=sum(p.cached_prompt_tokens for p in profiles),
        cached_completion_tokens=sum(p.cached_completion_tokens for p in profiles),
        prompt_tokens=sum(p.prompt_tokens for p in profiles),
        completion_tokens=sum(p.completion_tokens for p in profiles),
        cached_llm_hits=sum(p.cached_llm_hits for p in profiles),
        estimated_billed_cost_usd=round(
            sum(p.estimated_billed_cost_usd for p in profiles), 8
        ),
        estimated_total_cost_usd=round(
            sum(p.estimated_total_cost_usd for p in profiles), 8
        ),
        peak_memory_mb=max(mem_values) if mem_values else None,
        system1_fast_exit_rate=(
            round(sum(fast_exit_values) / len(fast_exit_values), 6)
            if fast_exit_values
            else None
        ),
        lean_kernel_seconds=round(sum(lean_values), 6) if lean_values else None,
    )


def _node_prf_counts(alignment: GraphAlignment) -> tuple[int, int, int]:
    """Compute exact 1-to-1 ``(tp, fp, fn)`` counts from Pass-1 node alignments."""
    pred_ids = {e.pred_id for e in alignment.node_alignments if e.pred_id is not None}
    ref_ids = {e.ref_id for e in alignment.node_alignments if e.ref_id is not None}
    matched_refs = {
        e.ref_id
        for e in alignment.node_alignments
        if e.pred_id is not None
        and e.ref_id is not None
        and e.status in _MATCHED_STATUSES
    }
    tp = len(matched_refs)
    fp = max(0, len(pred_ids) - tp)
    fn = max(0, len(ref_ids) - tp)
    return tp, fp, fn


def _edge_prf_counts(alignment: GraphAlignment) -> tuple[int, int, int]:
    """Compute exact 1-to-1 ``(tp, fp, fn)`` counts from Pass-2 edge alignments."""
    pred_keys = {
        e.pred_edge_key
        for e in alignment.edge_alignments
        if e.pred_edge_key is not None
    }
    ref_keys = {
        e.ref_edge_key for e in alignment.edge_alignments if e.ref_edge_key is not None
    }
    matched_refs = {
        e.ref_edge_key
        for e in alignment.edge_alignments
        if e.pred_edge_key is not None
        and e.ref_edge_key is not None
        and e.status in _MATCHED_STATUSES
    }
    tp = len(matched_refs)
    fp = max(0, len(pred_keys) - tp)
    fn = max(0, len(ref_keys) - tp)
    return tp, fp, fn


def _harmonize_confusion_matrix(
    labels: Sequence[str],
    matrix: Sequence[Sequence[int]],
    union_labels: Sequence[str],
) -> tuple[tuple[int, ...], ...]:
    """Embed a document confusion matrix into a shared ``union_labels`` vocabulary."""
    index_by_label = {lbl: idx for idx, lbl in enumerate(labels)}
    out: list[tuple[int, ...]] = []
    for gold_lbl in union_labels:
        g_idx = index_by_label.get(gold_lbl)
        row: list[int] = []
        for pred_lbl in union_labels:
            p_idx = index_by_label.get(pred_lbl)
            if g_idx is None or p_idx is None:
                row.append(0)
            else:
                row.append(int(matrix[g_idx][p_idx]))
        out.append(tuple(row))
    return tuple(out)


def _extract_cluster_series(
    records: Sequence[DocumentCheckpointRecord],
) -> tuple[ClusterMetricSeries, ...]:
    """Aggregate per-document checkpoint records into :class:`ClusterMetricSeries`."""
    from episteme_eval.statistics.bootstrap import (
        ClusterMetricSeries,
        ConfusionClusterStats,
        PRFClusterStats,
    )

    ordered = sorted(records, key=lambda rec: rec.doc_id)
    node_prf_by_domain: dict[EvaluationDomain, list[PRFClusterStats]] = {}
    edge_prf_by_domain: dict[EvaluationDomain, list[PRFClusterStats]] = {}
    macro_by_key: dict[tuple[EvaluationDomain, str, bool, str], dict[str, float]] = {}
    cm_by_key: dict[
        tuple[EvaluationDomain, str],
        list[tuple[str, tuple[str, ...], tuple[tuple[int, ...], ...]]],
    ] = {}

    for rec in ordered:
        for alignment in rec.report.alignments:
            ntp, nfp, nfn = _node_prf_counts(alignment)
            node_prf_by_domain.setdefault(alignment.domain, []).append(
                PRFClusterStats(cluster_id=rec.doc_id, tp=ntp, fp=nfp, fn=nfn)
            )
            etp, efp, efn = _edge_prf_counts(alignment)
            edge_prf_by_domain.setdefault(alignment.domain, []).append(
                PRFClusterStats(cluster_id=rec.doc_id, tp=etp, fp=efp, fn=efn)
            )
        for sl in rec.report.slices:
            for metric in sl.metrics:
                key = (metric.domain, metric.name, metric.higher_is_better, metric.unit)
                macro_by_key.setdefault(key, {})[rec.doc_id] = float(metric.value)
            for cm in sl.confusion_matrices:
                cm_by_key.setdefault((sl.domain, cm.task_name), []).append(
                    (rec.doc_id, cm.labels, cm.matrix)
                )

    series_list: list[ClusterMetricSeries] = []
    for domain, stats_list in sorted(
        node_prf_by_domain.items(), key=lambda item: item[0].value
    ):
        prf_tuple = tuple(stats_list)
        for name, stat_kind, higher in (
            ("node_micro_f1", "micro_f1", True),
            ("node_micro_precision", "micro_precision", True),
            ("node_micro_recall", "micro_recall", True),
            ("node_ser", "ser", False),
            ("node_omission_rate", "omission_rate", False),
        ):
            series_list.append(
                ClusterMetricSeries(
                    metric_name=name,
                    domain=domain,
                    higher_is_better=higher,
                    unit="ratio",
                    stat_kind=stat_kind,
                    prf_clusters=prf_tuple,
                )
            )

    for domain, stats_list in sorted(
        edge_prf_by_domain.items(), key=lambda item: item[0].value
    ):
        prf_tuple = tuple(stats_list)
        for name, stat_kind, higher in (
            ("edge_micro_f1", "micro_f1", True),
            ("edge_micro_precision", "micro_precision", True),
            ("edge_micro_recall", "micro_recall", True),
            ("edge_ser", "ser", False),
            ("edge_omission_rate", "omission_rate", False),
        ):
            series_list.append(
                ClusterMetricSeries(
                    metric_name=name,
                    domain=domain,
                    higher_is_better=higher,
                    unit="ratio",
                    stat_kind=stat_kind,
                    prf_clusters=prf_tuple,
                )
            )

    for (domain, task_name), entries in sorted(
        cm_by_key.items(), key=lambda item: (item[0][0].value, item[0][1])
    ):
        union_labels = tuple(sorted({lbl for _, lbls, _ in entries for lbl in lbls}))
        if not union_labels:
            continue
        cm_clusters = tuple(
            ConfusionClusterStats(
                cluster_id=doc_id,
                labels=union_labels,
                matrix=_harmonize_confusion_matrix(lbls, mat, union_labels),
            )
            for doc_id, lbls, mat in entries
        )
        for suffix, stat_kind in (("mcc", "mcc"), ("accuracy", "accuracy")):
            series_list.append(
                ClusterMetricSeries(
                    metric_name=f"{task_name}_{suffix}",
                    domain=domain,
                    higher_is_better=True,
                    unit="ratio",
                    stat_kind=stat_kind,
                    confusion_clusters=cm_clusters,
                )
            )

    for (domain, name, higher, unit), score_map in sorted(
        macro_by_key.items(), key=lambda item: (item[0][0].value, item[0][1])
    ):
        series_list.append(
            ClusterMetricSeries(
                metric_name=name,
                domain=domain,
                higher_is_better=higher,
                unit=unit,
                stat_kind="macro_mean",
                macro_scores=dict(sorted(score_map.items())),
            )
        )

    return tuple(series_list)


@runtime_checkable
class _AsyncBaselineRunner(Protocol):
    """Structural protocol for async Tier-1 baselines exposing ``run()``."""

    async def run(
        self,
        chunks: Sequence[L1Chunk],
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Execute baseline extraction across ``chunks``."""
        ...


@runtime_checkable
class _SyncChunkFloorRunner(Protocol):
    """Structural protocol for sync Tier-0 chunk floors exposing ``extract_chunks()``."""

    def extract_chunks(
        self,
        chunks: Sequence[L1Chunk],
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Execute deterministic chunk-level floor extraction."""
        ...


@runtime_checkable
class _SyncDocumentFloorRunner(Protocol):
    """Structural protocol for sync Tier-0 floors exposing ``build_result()``."""

    def build_result(
        self,
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Build deterministic floor execution result for ``documents``."""
        ...


@runtime_checkable
class _HasPromptFingerprint(Protocol):
    """Structural protocol for baselines exposing a ``prompt_fingerprint`` string."""

    prompt_fingerprint: str


@runtime_checkable
class _HasPromptGovernance(Protocol):
    """Structural protocol for baselines exposing full prompt governance metadata."""

    prompt_fingerprint: str
    prompt_regime: PromptRegime
    few_shot_doc_ids: tuple[str, ...]


BaselineRunnerLike = (
    _AsyncBaselineRunner | _SyncChunkFloorRunner | _SyncDocumentFloorRunner
)


def _rebind_single_doc_anchors(
    snapshot: RunSnapshot, target_doc_id: str
) -> RunSnapshot:
    """Rebind single-document snapshot ``source_doc_id`` fields to ``target_doc_id``.

    Staged temporary files executed by Phase 1 receive path-hashed IDs
    (``doc_<sha>``), which would otherwise cause span IoU checks to return
    ``0.0`` against gold anchors carrying the benchmark ``doc_id``.

    Parameters
    ----------
    snapshot : RunSnapshot
        Hydrated run snapshot returned from a single-document pipeline run.
    target_doc_id : str
        Canonical benchmark document identifier from the sliced bundle.

    Returns
    -------
    RunSnapshot
        Snapshot with ``source_doc_id`` (and the sole document ID) aligned to
        ``target_doc_id``. Returned unchanged when multiple documents exist.
    """
    orig_docs = snapshot.grounding.documents()
    if len(orig_docs) > 1:
        return snapshot

    def _rebind_anchor(anchor: TextAnchor | None) -> TextAnchor | None:
        """Copy ``anchor`` with ``source_doc_id=target_doc_id`` when different."""
        if anchor is not None and anchor.source_doc_id != target_doc_id:
            return anchor.model_copy(update={"source_doc_id": target_doc_id})
        return anchor

    new_docs = tuple(
        doc.model_copy(update={"id": target_doc_id}) if len(orig_docs) == 1 else doc
        for doc in orig_docs
    )
    new_chunks = tuple(
        chunk.model_copy(
            update={
                "source_doc_id": target_doc_id,
                "text_anchor": _rebind_anchor(chunk.text_anchor),
            }
        )
        for chunk in snapshot.grounding.chunks()
    )
    new_spans = tuple(
        span.model_copy(update={"text_anchor": _rebind_anchor(span.text_anchor)})
        for span in snapshot.grounding.anchored_spans()
    )
    new_grounding = SnapshotGroundingView(
        documents=new_docs,
        chunks=new_chunks,
        anchored_spans=new_spans,
    )

    new_entities = tuple(
        ent.model_copy(update={"text_anchor": _rebind_anchor(ent.text_anchor)})
        for ent in snapshot.knowledge_graph.entities()
    )
    new_kg = SnapshotKnowledgeGraphView(
        entities=new_entities,
        local_triples=snapshot.knowledge_graph.triples("local"),
        global_triples=snapshot.knowledge_graph.triples("global"),
        equivalence_clusters=snapshot.knowledge_graph.equivalence_clusters(),
    )

    new_atoms = tuple(
        atom.model_copy(update={"text_anchor": _rebind_anchor(atom.text_anchor)})
        for atom in snapshot.argument_graph.atoms()
    )
    new_arg = SnapshotArgumentGraphView(
        atoms=new_atoms,
        relations=snapshot.argument_graph.relations(),
        fusion_clusters=snapshot.argument_graph.fusion_clusters(),
        schema=snapshot.schema,
    )

    return replace(
        snapshot,
        grounding=new_grounding,
        knowledge_graph=new_kg,
        argument_graph=new_arg,
    )


@dataclass(frozen=True, slots=True)
class DocumentExecutionOutput:
    """Output emitted by a per-document system executor.

    Attributes
    ----------
    snapshot : RunSnapshot
        Hydrated immutable snapshot for the single evaluated document.
    cost_profile : CostLatencyProfile or None, optional
        Optional cost/latency profile overriding ``snapshot.cost_profile``.
    is_empty_prediction : bool or None, optional
        Explicit empty-prediction indicator; auto-detected when ``None``.
    schema_parse_failed : bool, default False
        Whether structured schema decoding failed on this document.
    metadata : dict of str to Any, optional
        Optional execution diagnostics for the document.
    """

    snapshot: RunSnapshot
    cost_profile: CostLatencyProfile | None = None
    is_empty_prediction: bool | None = None
    schema_parse_failed: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class DocumentExecutor(Protocol):
    """Protocol for isolated single-document system executors."""

    async def __call__(
        self,
        doc_bundle: BenchmarkBundle,
        run_id: str,
    ) -> DocumentExecutionOutput:
        """Execute the system on a single-document :class:`BenchmarkBundle`."""
        ...


@dataclass(frozen=True, slots=True)
class BenchmarkSystemSpec:
    """Specification binding a runnable system into :class:`PerDocumentBenchmarkRunner`.

    Attributes
    ----------
    system_id : str
        Unique machine identifier for this system/baseline.
    label : str
        Human-readable label emitted in reports and Pareto tables.
    kind : {"pipeline", "tier0_floor", "tier1_baseline", "external", "custom"}
        System category distinguishing Episteme pipelines from baselines.
    executor : DocumentExecutor
        Async single-document executor producing :class:`DocumentExecutionOutput`.
    is_baseline : bool, default False
        Marks this system as a comparison reference baseline.
    prompt_fingerprint : str or None, optional
        Optional explicit SHA-256 fingerprint of this system's prompt bundle.
    prompt_regime : PromptRegime or None, optional
        Optional declared prompting regime of this system instance.
    few_shot_doc_ids : tuple of str, optional
        Sorted unique document IDs injected as few-shot exemplars into this system.
    baseline_class : str or None, optional
        Optional class name of the wrapped baseline (e.g.,
        ``"SinglePassStructuredLLMBaseline"``) used for per-class lock checks.
    """

    system_id: str
    label: str
    kind: Literal["pipeline", "tier0_floor", "tier1_baseline", "external", "custom"]
    executor: DocumentExecutor
    is_baseline: bool = False
    prompt_fingerprint: str | None = None
    prompt_regime: PromptRegime | None = None
    few_shot_doc_ids: tuple[str, ...] = ()
    baseline_class: str | None = None

    @classmethod
    def from_callable(
        cls,
        system_id: str,
        fn: Callable[[BenchmarkBundle, str], Awaitable[DocumentExecutionOutput]],
        *,
        label: str | None = None,
        kind: Literal[
            "pipeline", "tier0_floor", "tier1_baseline", "external", "custom"
        ] = "custom",
        is_baseline: bool = False,
        prompt_fingerprint: str | None = None,
        prompt_regime: PromptRegime | None = None,
        few_shot_doc_ids: Sequence[str] = (),
    ) -> BenchmarkSystemSpec:
        """Wrap an async callable as a :class:`BenchmarkSystemSpec`."""
        return cls(
            system_id=system_id,
            label=label or system_id,
            kind=kind,
            executor=fn,
            is_baseline=is_baseline,
            prompt_fingerprint=prompt_fingerprint,
            prompt_regime=prompt_regime,
            few_shot_doc_ids=tuple(sorted(set(few_shot_doc_ids))),
        )

    @classmethod
    def from_pipeline(
        cls,
        system_id: str,
        pipeline_factory: Callable[[BenchmarkBundle], RunnablePipeline],
        snapshot_loader: RunSnapshotLoader,
        *,
        staging_dir: Path,
        input_builder: Callable[[BenchmarkBundle, Path], PipelineInput] | None = None,
        label: str | None = None,
        is_baseline: bool = False,
        prompt_fingerprint: str | None = None,
        prompt_regime: PromptRegime | None = None,
        few_shot_doc_ids: Sequence[str] = (),
    ) -> BenchmarkSystemSpec:
        """Build a spec executing an isolated :class:`RunnablePipeline` per document."""

        async def _run_pipeline(
            doc_bundle: BenchmarkBundle, run_id: str
        ) -> DocumentExecutionOutput:
            """Stage single-document text, execute pipeline, and hydrate snapshot."""
            doc_id = doc_bundle.document_ids[0]
            doc_slug = stable_fingerprint({"doc_id": doc_id})[:16]
            doc_dir = staging_dir / system_id / doc_slug
            doc_dir.mkdir(parents=True, exist_ok=True)
            text_path = doc_dir / f"{doc_slug}.txt"
            doc_text = "\n\n".join(c.text for c in doc_bundle.chunks)
            text_path.write_text(doc_text, encoding="utf-8")

            pipe_input = (
                input_builder(doc_bundle, text_path)
                if input_builder is not None
                else PipelineInput(
                    source_paths=[str(text_path)],
                    metadata={"doc_id": doc_id, "dataset_id": doc_bundle.dataset_id},
                )
            )
            pipeline = pipeline_factory(doc_bundle)
            exec_result = await pipeline.run(input=pipe_input, run_id=run_id)
            snapshot = await snapshot_loader.load_snapshot(
                exec_result.manifest.run_id,
                execution_result=exec_result,
                schema=doc_bundle.schema_config,
            )
            snapshot = _rebind_single_doc_anchors(snapshot, doc_id)
            return DocumentExecutionOutput(
                snapshot=snapshot,
                cost_profile=snapshot.cost_profile,
                metadata={"staged_text_path": str(text_path)},
            )

        return cls(
            system_id=system_id,
            label=label or system_id,
            kind="pipeline",
            executor=_run_pipeline,
            is_baseline=is_baseline,
            prompt_fingerprint=prompt_fingerprint,
            prompt_regime=prompt_regime,
            few_shot_doc_ids=tuple(sorted(set(few_shot_doc_ids))),
        )

    @classmethod
    def from_baseline(
        cls,
        system_id: str,
        baseline: BaselineRunnerLike,
        *,
        label: str | None = None,
        kind: Literal["tier0_floor", "tier1_baseline"] = "tier1_baseline",
        is_baseline: bool = True,
        prompt_fingerprint: str | None = None,
        prompt_regime: PromptRegime | None = None,
        few_shot_doc_ids: Sequence[str] | None = None,
    ) -> BenchmarkSystemSpec:
        """Build a spec wrapping any Tier-0 floor or Tier-1 baseline object.

        Parameters
        ----------
        system_id : str
            Unique identifier for the baseline system.
        baseline : BaselineRunnerLike
            Async Tier-1 baseline exposing ``run(chunks, *, documents, run_id)``
            or sync Tier-0 floor exposing ``extract_chunks(...)`` /
            ``build_result(...)``.
        label : str or None, optional
            Optional human-readable label.
        kind : {"tier0_floor", "tier1_baseline"}, default "tier1_baseline"
            System classification tag.
        is_baseline : bool, default True
            Whether this system serves as a baseline comparator.
        prompt_fingerprint : str or None, optional
            Optional explicit SHA-256 fingerprint of the baseline prompt bundle.
        prompt_regime : PromptRegime or None, optional
            Optional declared prompting regime overriding auto-detected metadata.
        few_shot_doc_ids : Sequence of str or None, optional
            Optional explicit few-shot document IDs overriding auto-detected
            metadata from the wrapped baseline.

        Returns
        -------
        BenchmarkSystemSpec
            Runnable single-document specification for the baseline.
        """

        async def _run_baseline(
            doc_bundle: BenchmarkBundle, run_id: str
        ) -> DocumentExecutionOutput:
            """Execute the baseline on a single document bundle via typed protocol."""
            res: BaselineExecutionResult
            if isinstance(baseline, _AsyncBaselineRunner):
                res = await baseline.run(
                    list(doc_bundle.chunks),
                    documents=list(doc_bundle.documents),
                    run_id=run_id,
                )
            elif isinstance(baseline, _SyncChunkFloorRunner):
                res = baseline.extract_chunks(
                    list(doc_bundle.chunks),
                    documents=list(doc_bundle.documents),
                    run_id=run_id,
                )
            elif isinstance(baseline, _SyncDocumentFloorRunner):
                res = baseline.build_result(
                    documents=list(doc_bundle.documents),
                    run_id=run_id,
                )
            else:
                raise TypeError(
                    f"Unsupported baseline runner {type(baseline).__name__}; expected "
                    "async .run(), sync .extract_chunks(), or sync .build_result()."
                )
            return DocumentExecutionOutput(
                snapshot=res.snapshot,
                cost_profile=res.cost_profile,
                is_empty_prediction=res.empty_units > 0
                or _is_snapshot_empty(res.snapshot),
                schema_parse_failed=res.parse_failure_units > 0,
                metadata={"baseline_fingerprint": res.baseline_fingerprint},
            )

        resolved_prompt_fp = prompt_fingerprint
        resolved_regime = prompt_regime
        resolved_few_shot_ids: tuple[str, ...] = (
            tuple(sorted(set(few_shot_doc_ids))) if few_shot_doc_ids is not None else ()
        )
        if isinstance(baseline, _HasPromptGovernance):
            if resolved_prompt_fp is None:
                resolved_prompt_fp = baseline.prompt_fingerprint
            if resolved_regime is None:
                resolved_regime = baseline.prompt_regime
            if few_shot_doc_ids is None:
                resolved_few_shot_ids = tuple(sorted(set(baseline.few_shot_doc_ids)))
        elif resolved_prompt_fp is None and isinstance(baseline, _HasPromptFingerprint):
            resolved_prompt_fp = baseline.prompt_fingerprint

        return cls(
            system_id=system_id,
            label=label or system_id,
            kind=kind,
            executor=_run_baseline,
            is_baseline=is_baseline,
            prompt_fingerprint=resolved_prompt_fp,
            prompt_regime=resolved_regime,
            few_shot_doc_ids=resolved_few_shot_ids,
            baseline_class=type(baseline).__name__,
        )

    @classmethod
    def from_external_predictions(
        cls,
        system_id: str,
        predictions_by_doc_id: Mapping[
            str, RunSnapshot | BaselineExecutionResult | Mapping[str, Any] | Path
        ],
        *,
        fmt: ExternalPredictionFormat = "auto",
        loader: RunSnapshotLoader | None = None,
        label: str | None = None,
        is_baseline: bool = False,
    ) -> BenchmarkSystemSpec:
        """Build a spec hydrating pre-computed external predictions per ``doc_id``.

        Parameters
        ----------
        system_id : str
            Unique identifier for the external system.
        predictions_by_doc_id : Mapping
            Mapping from document ID to hydrated snapshot, baseline result,
            JSON/JSON-LD mapping, or file path (including BRAT ``.ann``, GraPat
            ``.xml``, and JSONL files).
        fmt : ExternalPredictionFormat, default "auto"
            External payload serialization format passed to
            :func:`ingest_external_baseline`.
        loader : RunSnapshotLoader or None, optional
            Optional port-injected snapshot loader forwarded to
            :func:`ingest_external_baseline`.
        label : str or None, optional
            Optional human-readable label.
        is_baseline : bool, default False
            Whether this external system acts as a reference baseline.

        Returns
        -------
        BenchmarkSystemSpec
            Runnable single-document specification for external predictions.
        """

        async def _load_external(
            doc_bundle: BenchmarkBundle, run_id: str
        ) -> DocumentExecutionOutput:
            """Hydrate the external prediction payload for ``doc_bundle``."""
            doc_id = doc_bundle.document_ids[0]
            if doc_id not in predictions_by_doc_id:
                raise KeyError(
                    f"External system {system_id!r} missing prediction for doc_id {doc_id!r}."
                )
            payload = predictions_by_doc_id[doc_id]
            if isinstance(payload, RunSnapshot):
                return DocumentExecutionOutput(
                    snapshot=payload,
                    cost_profile=payload.cost_profile,
                )
            if isinstance(payload, BaselineExecutionResult):
                return DocumentExecutionOutput(
                    snapshot=payload.snapshot,
                    cost_profile=payload.cost_profile,
                    is_empty_prediction=payload.empty_units > 0
                    or _is_snapshot_empty(payload.snapshot),
                    schema_parse_failed=payload.parse_failure_units > 0,
                )
            res = ingest_external_baseline(
                payload,
                loader=loader,
                baseline_name=system_id,
                schema=doc_bundle.schema_config,
                format=fmt,
                run_id=run_id,
                doc_id=doc_id,
            )
            return DocumentExecutionOutput(
                snapshot=res.snapshot,
                cost_profile=res.cost_profile,
                is_empty_prediction=res.empty_units > 0
                or _is_snapshot_empty(res.snapshot),
                schema_parse_failed=res.parse_failure_units > 0,
            )

        return cls(
            system_id=system_id,
            label=label or system_id,
            kind="external",
            executor=_load_external,
            is_baseline=is_baseline,
        )

    @classmethod
    def from_external_bundle(
        cls,
        system_id: str,
        bundle_source: str | Path | Mapping[str, Any],
        *,
        fmt: ExternalPredictionFormat = "auto",
        loader: RunSnapshotLoader | None = None,
        schema: SchemaConfig | None = None,
        provenance_hashes: Mapping[str, str] | None = None,
        doc_id_resolver: Callable[[Path], str] | None = None,
        label: str | None = None,
        is_baseline: bool = False,
    ) -> BenchmarkSystemSpec:
        """Build a spec from a directory, JSON/JSONL file, or keyed external bundle.

        Hydrates every document prediction via
        :func:`ingest_external_baseline_bundle` and delegates execution to
        :meth:`from_external_predictions`. When ``schema`` is ``None``,
        hydration is deferred until the first document bundle arrives so
        ``doc_bundle.schema_config`` is used instead of silently falling back
        to ``DEFAULT_SCHEMA``.

        Parameters
        ----------
        system_id : str
            Unique identifier for the external system.
        bundle_source : str or Path or Mapping of str to Any
            Path to a per-document prediction directory, JSON/JSONL bundle file,
            or in-memory ``doc_id -> payload`` mapping.
        fmt : ExternalPredictionFormat, default "auto"
            External payload serialization format.
        loader : RunSnapshotLoader or None, optional
            Optional port-injected snapshot loader.
        schema : SchemaConfig or None, optional
            Optional schema forwarded to :func:`ingest_external_baseline_bundle`.
        provenance_hashes : Mapping of str to str or None, optional
            Optional provenance hashes forwarded to hydration.
        doc_id_resolver : Callable[[Path], str] or None, optional
            Optional callback mapping file paths to canonical benchmark ``doc_id``s.
        label : str or None, optional
            Optional human-readable label.
        is_baseline : bool, default False
            Whether this external system acts as a reference baseline.

        Returns
        -------
        BenchmarkSystemSpec
            Runnable single-document specification for external bundle predictions.
        """
        if schema is not None:
            hydrated = ingest_external_baseline_bundle(
                bundle_source,
                loader=loader,
                format=fmt,
                baseline_name=system_id,
                schema=schema,
                provenance_hashes=provenance_hashes,
                doc_id_resolver=doc_id_resolver,
            )
            return cls.from_external_predictions(
                system_id,
                hydrated,
                fmt=fmt,
                loader=loader,
                label=label,
                is_baseline=is_baseline,
            )

        cached_bundle: dict[str, BaselineExecutionResult] | None = None

        async def _load_lazy_bundle(
            doc_bundle: BenchmarkBundle, run_id: str
        ) -> DocumentExecutionOutput:
            """Hydrate the external bundle once using ``doc_bundle.schema_config``."""
            nonlocal cached_bundle
            del run_id
            if cached_bundle is None:
                cached_bundle = ingest_external_baseline_bundle(
                    bundle_source,
                    loader=loader,
                    format=fmt,
                    baseline_name=system_id,
                    schema=doc_bundle.schema_config,
                    provenance_hashes=provenance_hashes,
                    doc_id_resolver=doc_id_resolver,
                )
            doc_id = doc_bundle.document_ids[0]
            if doc_id not in cached_bundle:
                raise KeyError(
                    f"External system {system_id!r} missing prediction for doc_id {doc_id!r}."
                )
            res = cached_bundle[doc_id]
            return DocumentExecutionOutput(
                snapshot=res.snapshot,
                cost_profile=res.cost_profile,
                is_empty_prediction=res.empty_units > 0
                or _is_snapshot_empty(res.snapshot),
                schema_parse_failed=res.parse_failure_units > 0,
            )

        return cls(
            system_id=system_id,
            label=label or system_id,
            kind="external",
            executor=_load_lazy_bundle,
            is_baseline=is_baseline,
        )


class DocumentCheckpointRecord(BaseModel):
    """Immutable on-disk checkpoint record for one ``(system_id, doc_id)`` evaluation."""

    model_config = ConfigDict(frozen=True)

    doc_id: str
    system_id: str
    dataset_fingerprint: str
    suite_fingerprint: str
    prompt_regime: PromptRegime
    system_prompt_fp: str | None = None
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    report: EvaluationReport
    cost_profile: CostLatencyProfile = Field(default_factory=CostLatencyProfile)
    is_empty_prediction: bool = False
    schema_parse_failed: bool = False


class PerDocumentSystemSummary(BaseModel):
    """Aggregated per-document evaluation summary for one system/baseline."""

    model_config = ConfigDict(frozen=True)

    system_id: str
    label: str
    kind: Literal["pipeline", "tier0_floor", "tier1_baseline", "external", "custom"]
    is_baseline: bool = False
    completed_doc_ids: tuple[str, ...] = ()
    executed_doc_count: int = 0
    resumed_doc_count: int = 0
    empty_prediction_rate: float = 0.0
    schema_parse_failure_rate: float = 0.0
    cost_profile: CostLatencyProfile = Field(default_factory=CostLatencyProfile)
    cluster_series: tuple[ClusterMetricSeries, ...] = ()
    aggregated_metrics: tuple[MetricValue, ...] = ()
    provenance: ProvenanceBinding

    def series_by_key(
        self,
    ) -> dict[tuple[EvaluationDomain, str, str], ClusterMetricSeries]:
        """Index cluster series by ``(domain, metric_name, stat_kind)``."""
        return {(s.domain, s.metric_name, s.stat_kind): s for s in self.cluster_series}

    def metric_by_name(
        self,
        name: str,
        *,
        domain: EvaluationDomain | None = None,
    ) -> MetricValue | None:
        """Return first aggregated :class:`MetricValue` matching ``name``."""
        for metric in self.aggregated_metrics:
            if metric.name != name:
                continue
            if domain is not None and metric.domain != domain:
                continue
            return metric
        return None


class BenchmarkSummaryTableRow(BaseModel):
    """Single row of a governed benchmark summary table carrying prompt provenance."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    dataset_id: str
    system_id: str
    label: str
    kind: Literal["pipeline", "tier0_floor", "tier1_baseline", "external", "custom"]
    is_baseline: bool = False
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    primary_metric_name: str | None = None
    primary_metric_value: float | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    empty_prediction_rate: float = 0.0
    schema_parse_failure_rate: float = 0.0
    estimated_total_cost_usd: float = 0.0
    wall_clock_seconds: float = 0.0
    document_count: int = 0


def _format_fingerprint_cell(fp: str | None, width: int | None) -> str:
    """Format a SHA-256 fingerprint cell for Markdown tables."""
    if not fp:
        return "N/A"
    if width is not None and width > 0:
        return f"`{fp[:width]}`"
    return f"`{fp}`"


def render_benchmark_summary_markdown(
    reports: Sequence[PerDocumentBenchmarkReport],
    *,
    primary_metric_name: str | None = None,
    extra_metrics: Sequence[str] = (),
    fingerprint_width: int | None = None,
) -> str:
    """Render one or more benchmark reports as a provenance-tagged Markdown table.

    Every row explicitly carries ``prompt_regime``, ``episteme_prompt_fp``,
    and ``baseline_prompt_fp`` so ``zero_tuning_schema_only`` and
    ``dev_adapted_prompt`` runs are never conflated.

    Parameters
    ----------
    reports : Sequence of PerDocumentBenchmarkReport
        Benchmark reports to flatten into summary rows.
    primary_metric_name : str or None, optional
        Optional primary metric name displayed in the primary score column.
    extra_metrics : Sequence of str, optional
        Additional metric names appended as explicit numeric columns.
    fingerprint_width : int or None, optional
        Optional prefix length for SHA-256 digests; ``None`` prints full digests.

    Returns
    -------
    str
        GitHub-Flavored Markdown table summarizing all system rows.
    """
    all_rows: list[BenchmarkSummaryTableRow] = []
    for report in reports:
        all_rows.extend(
            report.summary_table_rows(primary_metric_name=primary_metric_name)
        )

    metric_col = primary_metric_name or (
        next((r.primary_metric_name for r in all_rows if r.primary_metric_name), None)
        or "primary_score"
    )
    headers = [
        "benchmark_id",
        "system_id",
        "label",
        "kind",
        "prompt_regime",
        "episteme_prompt_fp",
        "baseline_prompt_fp",
        metric_col,
        *extra_metrics,
        "empty_rate",
        "parse_fail_rate",
        "cost_usd",
        "latency_s",
    ]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in all_rows:
        primary_val = (
            f"{row.primary_metric_value:.4f}"
            if row.primary_metric_value is not None
            else "N/A"
        )
        extra_vals = [
            f"{row.metrics[m]:.4f}" if m in row.metrics else "N/A"
            for m in extra_metrics
        ]
        cells = [
            row.benchmark_id,
            row.system_id,
            row.label,
            row.kind,
            row.prompt_regime,
            _format_fingerprint_cell(row.episteme_prompt_fp, fingerprint_width),
            _format_fingerprint_cell(row.baseline_prompt_fp, fingerprint_width),
            primary_val,
            *extra_vals,
            f"{row.empty_prediction_rate:.4f}",
            f"{row.schema_parse_failure_rate:.4f}",
            f"{row.estimated_total_cost_usd:.6f}",
            f"{row.wall_clock_seconds:.4f}",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


class PerDocumentBenchmarkReport(BaseModel):
    """Top-level report emitted by :class:`PerDocumentBenchmarkRunner`."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    dataset_id: str
    dataset_fingerprint: str
    document_count: int
    document_ids: tuple[str, ...] = ()
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    prompt_lock: PromptLockManifest | None = None
    systems: dict[str, PerDocumentSystemSummary] = Field(default_factory=dict)
    comparisons: tuple[EvaluationComparison, ...] = ()
    pareto_frontier: ParetoFrontierReport | None = None

    def summary_table_rows(
        self,
        *,
        primary_metric_name: str | None = None,
    ) -> tuple[BenchmarkSummaryTableRow, ...]:
        """Build typed summary table rows with prompt provenance on every row.

        Parameters
        ----------
        primary_metric_name : str or None, optional
            Optional override for the primary metric name. Defaults to
            ``self.pareto_frontier.primary_metric_name`` when available.

        Returns
        -------
        tuple of BenchmarkSummaryTableRow
            Ordered summary rows covering every system in ``self.systems``.
        """
        resolved_primary = primary_metric_name or (
            self.pareto_frontier.primary_metric_name
            if self.pareto_frontier is not None
            else None
        )
        rows: list[BenchmarkSummaryTableRow] = []
        for summary in self.systems.values():
            metric_map: dict[str, float] = {}
            for m in summary.aggregated_metrics:
                metric_map.setdefault(m.name, float(m.value))
                metric_map[f"{m.domain.value}.{m.name}"] = float(m.value)
            primary_val: float | None = None
            if resolved_primary is not None:
                found = summary.metric_by_name(resolved_primary)
                if found is not None:
                    primary_val = float(found.value)
            rows.append(
                BenchmarkSummaryTableRow(
                    benchmark_id=self.benchmark_id,
                    dataset_id=self.dataset_id,
                    system_id=summary.system_id,
                    label=summary.label,
                    kind=summary.kind,
                    is_baseline=summary.is_baseline,
                    prompt_regime=summary.provenance.prompt_regime
                    or self.prompt_regime,
                    episteme_prompt_fp=(
                        summary.provenance.episteme_prompt_fp or self.episteme_prompt_fp
                    ),
                    baseline_prompt_fp=(
                        summary.provenance.baseline_prompt_fp or self.baseline_prompt_fp
                    ),
                    primary_metric_name=resolved_primary,
                    primary_metric_value=primary_val,
                    metrics=metric_map,
                    empty_prediction_rate=summary.empty_prediction_rate,
                    schema_parse_failure_rate=summary.schema_parse_failure_rate,
                    estimated_total_cost_usd=summary.cost_profile.estimated_total_cost_usd,
                    wall_clock_seconds=summary.cost_profile.wall_clock_seconds,
                    document_count=self.document_count,
                )
            )
        return tuple(rows)

    def to_markdown_table(
        self,
        *,
        primary_metric_name: str | None = None,
        extra_metrics: Sequence[str] = (),
        fingerprint_width: int | None = None,
    ) -> str:
        """Render this benchmark report as a provenance-tagged Markdown table."""
        return render_benchmark_summary_markdown(
            [self],
            primary_metric_name=primary_metric_name,
            extra_metrics=extra_metrics,
            fingerprint_width=fingerprint_width,
        )


@dataclass(frozen=True, slots=True)
class PromptArchitectureCellSpec:
    """Four system specs defining a 2x2 ``System × PromptRegime`` ablation matrix.

    Attributes
    ----------
    tier1_zero_tuning : BenchmarkSystemSpec
        Tier-1 single-pass baseline configured for ``zero_tuning_schema_only``.
    tier1_dev_adapted : BenchmarkSystemSpec
        Tier-1 single-pass baseline with equivalent framing and dev few-shots.
    episteme_zero_tuning : BenchmarkSystemSpec
        Episteme pipeline configured with frozen domain-neutral prompts.
    episteme_dev_adapted : BenchmarkSystemSpec
        Episteme pipeline configured with dev-adapted prompts and few-shots.
    """

    tier1_zero_tuning: BenchmarkSystemSpec
    tier1_dev_adapted: BenchmarkSystemSpec
    episteme_zero_tuning: BenchmarkSystemSpec
    episteme_dev_adapted: BenchmarkSystemSpec


class PromptArchitectureAblationRow(BaseModel):
    """Single cell row from a 2x2 ``System × PromptRegime`` ablation report."""

    model_config = ConfigDict(frozen=True)

    cell_id: Literal[
        "tier1_zero_tuning",
        "tier1_dev_adapted",
        "episteme_zero_tuning",
        "episteme_dev_adapted",
    ]
    system_family: Literal["tier1_single_pass", "episteme_pipeline"]
    system_id: str
    label: str
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    primary_metric_name: str | None = None
    primary_metric_value: float | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    empty_prediction_rate: float = 0.0
    schema_parse_failure_rate: float = 0.0
    estimated_total_cost_usd: float = 0.0
    wall_clock_seconds: float = 0.0


class PromptArchitectureLiftDecomposition(BaseModel):
    """Exact 2x2 additive/interaction lift decomposition for one shared metric."""

    model_config = ConfigDict(frozen=True)

    metric_name: str
    domain: EvaluationDomain
    higher_is_better: bool = True
    tier1_zero_tuning: float
    tier1_dev_adapted: float
    episteme_zero_tuning: float
    episteme_dev_adapted: float
    prompt_lift_tier1: float
    prompt_lift_episteme: float
    architecture_lift_zero_tuning: float
    architecture_lift_dev_adapted: float
    interaction_effect: float
    total_lift: float


class PromptArchitectureAblationReport(BaseModel):
    """Report for the 2x2 ``{Tier-1 Single-Pass, Episteme} × {zero_tuning, dev_adapted}`` study."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    dataset_id: str
    dataset_fingerprint: str
    document_count: int
    document_ids: tuple[str, ...] = ()
    primary_metric_name: str | None = None
    primary_domain: EvaluationDomain | None = None
    zero_tuning_report: PerDocumentBenchmarkReport
    dev_adapted_report: PerDocumentBenchmarkReport
    rows: tuple[PromptArchitectureAblationRow, ...] = ()
    lift_decompositions: tuple[PromptArchitectureLiftDecomposition, ...] = ()
    primary_lift: PromptArchitectureLiftDecomposition | None = None
    comparisons: tuple[EvaluationComparison, ...] = ()

    def lift_for_metric(
        self,
        metric_name: str,
        *,
        domain: EvaluationDomain | None = None,
    ) -> PromptArchitectureLiftDecomposition | None:
        """Look up lift decomposition for ``metric_name`` and optional ``domain``."""
        for item in self.lift_decompositions:
            if item.metric_name != metric_name:
                continue
            if domain is not None and item.domain != domain:
                continue
            return item
        return None

    def to_markdown_table(self, *, fingerprint_width: int | None = None) -> str:
        """Render the 2x2 matrix table and lift decomposition as Markdown."""
        metric_col = self.primary_metric_name or "primary_score"
        headers = [
            "cell_id",
            "system_family",
            "system_id",
            "prompt_regime",
            "episteme_prompt_fp",
            "baseline_prompt_fp",
            metric_col,
            "empty_rate",
            "parse_fail_rate",
            "cost_usd",
            "latency_s",
        ]
        lines = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        for row in self.rows:
            p_val = (
                f"{row.primary_metric_value:.4f}"
                if row.primary_metric_value is not None
                else "N/A"
            )
            lines.append(
                "| "
                + " | ".join(
                    [
                        row.cell_id,
                        row.system_family,
                        row.system_id,
                        row.prompt_regime,
                        _format_fingerprint_cell(
                            row.episteme_prompt_fp, fingerprint_width
                        ),
                        _format_fingerprint_cell(
                            row.baseline_prompt_fp, fingerprint_width
                        ),
                        p_val,
                        f"{row.empty_prediction_rate:.4f}",
                        f"{row.schema_parse_failure_rate:.4f}",
                        f"{row.estimated_total_cost_usd:.6f}",
                        f"{row.wall_clock_seconds:.4f}",
                    ]
                )
                + " |"
            )
        if self.primary_lift is not None:
            pl = self.primary_lift
            lines.extend(
                [
                    "",
                    f"### Lift Decomposition (`{pl.domain.value}.{pl.metric_name}`)",
                    "",
                    "| component | delta |",
                    "| --- | --- |",
                    f"| prompt_lift_tier1 | {pl.prompt_lift_tier1:+.6f} |",
                    f"| prompt_lift_episteme | {pl.prompt_lift_episteme:+.6f} |",
                    f"| architecture_lift_zero_tuning | {pl.architecture_lift_zero_tuning:+.6f} |",
                    f"| architecture_lift_dev_adapted | {pl.architecture_lift_dev_adapted:+.6f} |",
                    f"| interaction_effect | {pl.interaction_effect:+.6f} |",
                    f"| total_lift | {pl.total_lift:+.6f} |",
                ]
            )
        return "\n".join(lines)


class PerDocumentBenchmarkRunner:
    """Resumable per-document benchmark runner enforcing prompt-regime provenance.

    Parameters
    ----------
    manifest_config : BenchmarkRunManifestConfig
        Required run manifest declaring ``prompt_regime``, Tier-1 baseline parity,
        and optional dev/train few-shot exemplars.
    suite : EvaluationSuite
        Shared evaluation suite executed identically on every ``(system, doc)``.
    prompt_lock : PromptLockManifest or None, optional
        Optional pre-test prompt lock validated against the target document IDs.
    stats_engine : StatisticalComparisonEngine or None, optional
        Statistical inference engine; defaults to ``StatisticalComparisonEngine()``.
    pareto_evaluator : ParetoEfficiencyEvaluator or None, optional
        Multi-objective Pareto evaluator; defaults to ``ParetoEfficiencyEvaluator()``.
    checkpoint_dir : Path or None, optional
        Optional directory storing atomic per-document JSON checkpoints for resume.
    primary_metric_name : str or None, optional
        Optional explicit primary metric name used for Pareto frontier ranking.
    reference_builder : Callable[[BenchmarkBundle], Mapping[EvaluationDomain, Any]] or None, optional
        Optional override constructing gold role-view references per document.
    base_dir : Path or None, optional
        Optional base directory used to resolve relative bundle and few-shot paths.
    canonical_neutral_bundle_path : Path or None, optional
        Optional override path to ``benchmarks/shared/prompts_domain_neutral.yaml``.
    """

    def __init__(
        self,
        *,
        manifest_config: BenchmarkRunManifestConfig,
        suite: EvaluationSuite,
        prompt_lock: PromptLockManifest | None = None,
        stats_engine: StatisticalComparisonEngine | None = None,
        pareto_evaluator: ParetoEfficiencyEvaluator | None = None,
        checkpoint_dir: Path | None = None,
        primary_metric_name: str | None = None,
        reference_builder: Callable[[BenchmarkBundle], Mapping[EvaluationDomain, Any]]
        | None = None,
        base_dir: Path | None = None,
        canonical_neutral_bundle_path: Path | None = None,
    ) -> None:
        """Initialize the resumable per-document benchmark runner."""
        _ensure_stats_models_rebuilt()
        from episteme_eval.statistics.bootstrap import StatisticalComparisonEngine
        from episteme_eval.statistics.pareto import ParetoEfficiencyEvaluator

        self.manifest_config = manifest_config
        self.suite = suite
        self.prompt_lock = prompt_lock
        self.stats_engine = stats_engine or StatisticalComparisonEngine()
        self.pareto_evaluator = pareto_evaluator or ParetoEfficiencyEvaluator()
        self.checkpoint_dir = (
            Path(checkpoint_dir) if checkpoint_dir is not None else None
        )
        self.primary_metric_name = primary_metric_name
        self.reference_builder = reference_builder
        self.base_dir = Path(base_dir) if base_dir is not None else None
        self.canonical_neutral_bundle_path = (
            Path(canonical_neutral_bundle_path)
            if canonical_neutral_bundle_path is not None
            else None
        )

    def _resolve_and_validate_prompt_lock(
        self,
        doc_ids: Sequence[str],
        systems: Sequence[BenchmarkSystemSpec],
    ) -> tuple[
        BenchmarkRunManifestConfig,
        str | None,
        str | None,
        PromptLockManifest | None,
    ]:
        """Validate regime invariants, leakage, baseline parity, and prompt lock."""
        hydrated_manifest = self.manifest_config
        hydrated_manifest.validate_no_test_leakage(doc_ids)

        fallback_ep_fp = next(
            (
                s.prompt_fingerprint
                for s in systems
                if s.kind == "pipeline" and s.prompt_fingerprint
            ),
            None,
        )
        fallback_bl_fp = next(
            (
                s.prompt_fingerprint
                for s in systems
                if s.is_baseline and s.prompt_fingerprint
            ),
            None,
        )

        has_paths = any(
            bool(val and val.strip())
            for val in (
                hydrated_manifest.prompt_bundle_path,
                hydrated_manifest.baseline_prompt_bundle_path,
                hydrated_manifest.few_shots_path,
            )
        )
        ep_fp: str | None
        bl_fp: str | None
        resolved_lock: PromptLockManifest | None

        if has_paths:
            gov = resolve_prompt_governance(
                hydrated_manifest,
                base_dir=self.base_dir,
                prompt_lock=self.prompt_lock,
                canonical_neutral_bundle_path=self.canonical_neutral_bundle_path,
                test_doc_ids=doc_ids,
                fallback_episteme_prompt_fp=fallback_ep_fp,
                fallback_baseline_prompt_fp=fallback_bl_fp,
            )
            hydrated_manifest = gov.manifest_config
            ep_fp = gov.episteme_prompt_fp
            bl_fp = gov.baseline_prompt_fp
            resolved_lock = gov.prompt_lock
        else:
            ep_fp = (
                self.prompt_lock.episteme_prompt_fp if self.prompt_lock else None
            ) or hydrated_manifest.episteme_prompt_fp
            if (
                ep_fp is None
                and hydrated_manifest.prompt_regime == "zero_tuning_schema_only"
            ):
                try:
                    canonical_bundle = load_canonical_domain_neutral_bundle(
                        base_dir=self.base_dir,
                        explicit_path=self.canonical_neutral_bundle_path,
                    )
                except FileNotFoundError:
                    canonical_bundle = None
                if canonical_bundle is not None:
                    ep_fp = canonical_bundle.bundle_fingerprint
            if ep_fp is None:
                ep_fp = fallback_ep_fp
            bl_fp = (
                (self.prompt_lock.baseline_prompt_fp if self.prompt_lock else None)
                or hydrated_manifest.baseline_prompt_fp
                or fallback_bl_fp
            )
            resolved_lock = self.prompt_lock
            if resolved_lock is not None:
                validate_prompt_lock_preflight(
                    resolved_lock,
                    hydrated_manifest,
                    doc_ids,
                )
            elif ep_fp is not None or hydrated_manifest.episteme_task_framing:
                resolved_lock = hydrated_manifest.build_prompt_lock(
                    episteme_prompt_fp=ep_fp,
                    baseline_prompt_fp=bl_fp,
                    baseline_prompt_fps={
                        s.system_id: s.prompt_fingerprint
                        for s in systems
                        if s.is_baseline and s.prompt_fingerprint
                    },
                )
                resolved_lock.validate_against_test_split(doc_ids)
                ep_fp = resolved_lock.episteme_prompt_fp
                bl_fp = resolved_lock.baseline_prompt_fp
            elif hydrated_manifest.prompt_regime == "dev_adapted_prompt":
                if not bl_fp and (
                    hydrated_manifest.baseline_task_framing
                    or hydrated_manifest.baseline_few_shot_exemplars
                ):
                    bl_fp = stable_fingerprint(
                        {
                            "task_framing": hydrated_manifest.baseline_task_framing,
                            "few_shots": [
                                e.model_dump(mode="json")
                                for e in hydrated_manifest.baseline_few_shot_exemplars
                            ],
                        }
                    )
                if not bl_fp:
                    raise ValueError(
                        "dev_adapted_prompt regime requires a resolved "
                        "baseline_prompt_fp before execution."
                    )

        # Enforce per-system regime parity and few-shot test-split disjointness.
        expected_ep_ids = {e.doc_id for e in hydrated_manifest.few_shot_exemplars}
        expected_bl_ids = {
            e.doc_id for e in hydrated_manifest.baseline_few_shot_exemplars
        }
        doc_id_set = set(doc_ids)
        system_ep_fps: dict[str, str] = {}
        system_bl_fps: dict[str, str] = {}
        system_bl_classes: dict[str, str] = {}
        for system in systems:
            if (
                system.prompt_regime is not None
                and system.prompt_regime != hydrated_manifest.prompt_regime
            ):
                raise ValueError(
                    f"System {system.system_id!r} prompt_regime "
                    f"{system.prompt_regime!r} does not match manifest regime "
                    f"{hydrated_manifest.prompt_regime!r}."
                )
            if system.few_shot_doc_ids:
                overlap = sorted(set(system.few_shot_doc_ids) & doc_id_set)
                if overlap:
                    raise ValueError(
                        f"Test-split leakage detected: system {system.system_id!r} "
                        f"few_shot_doc_ids overlap test split: {overlap}"
                    )
            if (
                hydrated_manifest.prompt_regime == "dev_adapted_prompt"
                and system.kind == "tier1_baseline"
                and expected_bl_ids
                and set(system.few_shot_doc_ids) != expected_bl_ids
            ):
                raise ValueError(
                    f"Tier-1 baseline {system.system_id!r} few_shot_doc_ids "
                    f"{sorted(system.few_shot_doc_ids)} do not match required "
                    f"manifest dev/train exemplars {sorted(expected_bl_ids)}."
                )
            if (
                hydrated_manifest.prompt_regime == "dev_adapted_prompt"
                and system.kind == "pipeline"
                and expected_ep_ids
                and system.few_shot_doc_ids
                and set(system.few_shot_doc_ids) != expected_ep_ids
            ):
                raise ValueError(
                    f"Pipeline system {system.system_id!r} few_shot_doc_ids "
                    f"{sorted(system.few_shot_doc_ids)} do not match required "
                    f"manifest dev/train exemplars {sorted(expected_ep_ids)}."
                )
            if system.kind == "pipeline" and system.prompt_fingerprint:
                system_ep_fps[system.system_id] = system.prompt_fingerprint
            if system.is_baseline and system.prompt_fingerprint:
                system_bl_fps[system.system_id] = system.prompt_fingerprint
                if system.baseline_class is not None:
                    system_bl_classes[system.system_id] = system.baseline_class

        active_lock = self.prompt_lock or resolved_lock
        if active_lock is not None:
            validate_prompt_lock_preflight(
                active_lock,
                hydrated_manifest,
                doc_ids,
                system_episteme_fps=system_ep_fps,
                system_baseline_fps=system_bl_fps,
                system_baseline_classes=system_bl_classes,
            )

        manifest_with_fps = hydrated_manifest.model_copy(
            update={
                "episteme_prompt_fp": ep_fp,
                "baseline_prompt_fp": bl_fp,
            }
        )
        return manifest_with_fps, ep_fp, bl_fp, resolved_lock

    def _checkpoint_path(self, system_id: str, doc_id: str) -> Path | None:
        """Return deterministic checkpoint file path for ``(system_id, doc_id)``."""
        if self.checkpoint_dir is None:
            return None
        doc_hash = stable_fingerprint({"doc_id": doc_id})[:24]
        return self.checkpoint_dir / "docs" / system_id / f"{doc_hash}.json"

    def _try_load_checkpoint(
        self,
        path: Path | None,
        *,
        doc_id: str,
        system_id: str,
        dataset_fingerprint: str,
        suite_fingerprint: str,
        system_prompt_fp: str | None,
        episteme_prompt_fp: str | None,
        baseline_prompt_fp: str | None,
    ) -> DocumentCheckpointRecord | None:
        """Load and validate an existing per-document checkpoint record if compatible."""
        if path is None or not path.is_file():
            return None
        try:
            record = DocumentCheckpointRecord.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Ignoring corrupt checkpoint %s: %s", path, exc)
            return None
        if (
            record.doc_id == doc_id
            and record.system_id == system_id
            and record.dataset_fingerprint == dataset_fingerprint
            and record.suite_fingerprint == suite_fingerprint
            and record.prompt_regime == self.manifest_config.prompt_regime
            and record.system_prompt_fp == system_prompt_fp
            and record.episteme_prompt_fp == episteme_prompt_fp
            and record.baseline_prompt_fp == baseline_prompt_fp
        ):
            return record
        return None

    def _select_primary_metric(
        self,
        summaries: Sequence[PerDocumentSystemSummary],
    ) -> tuple[EvaluationDomain, str] | None:
        """Choose the primary metric for Pareto frontier construction."""
        if not summaries:
            return None
        common_keys: set[tuple[EvaluationDomain, str]] | None = None
        for summary in summaries:
            keys = {(m.domain, m.name) for m in summary.aggregated_metrics}
            common_keys = keys if common_keys is None else (common_keys & keys)
        if not common_keys:
            return None
        if self.primary_metric_name is not None:
            matches = sorted(
                (k for k in common_keys if k[1] == self.primary_metric_name),
                key=lambda k: k[0].value,
            )
            if matches:
                return matches[0]
        for preferred in ("edge_micro_f1", "t_f1", "node_micro_f1", "g_f1"):
            matches = sorted(
                (k for k in common_keys if k[1] == preferred),
                key=lambda k: k[0].value,
            )
            if matches:
                return matches[0]
        return min(common_keys, key=lambda k: (k[0].value, k[1]))

    async def run(
        self,
        bundle: BenchmarkBundle,
        systems: Sequence[BenchmarkSystemSpec],
    ) -> PerDocumentBenchmarkReport:
        """Execute and statistically aggregate ``systems`` per document on ``bundle``.

        Parameters
        ----------
        bundle : BenchmarkBundle
            Single- or multi-document benchmark bundle to partition per ``doc_id``.
        systems : Sequence of BenchmarkSystemSpec
            Systems and baselines evaluated identically on every document slice.

        Returns
        -------
        PerDocumentBenchmarkReport
            Aggregated per-system cluster series, paired statistical comparisons,
            Pareto frontier, reliability rates, and prompt-regime provenance.
        """
        from episteme_eval.statistics.pareto import ParetoRunPoint

        if not systems:
            raise ValueError(
                "PerDocumentBenchmarkRunner.run requires at least one system."
            )
        system_ids = [s.system_id for s in systems]
        if len(system_ids) != len(set(system_ids)):
            raise ValueError(f"Duplicate system_id entries detected: {system_ids}")

        doc_bundles = list(bundle.iter_document_bundles())
        if not doc_bundles:
            raise ValueError(
                f"BenchmarkBundle {bundle.dataset_id!r} contains zero documents."
            )
        doc_ids = tuple(b.document_ids[0] for b in doc_bundles)

        resolved_manifest, ep_fp, bl_fp, resolved_lock = (
            self._resolve_and_validate_prompt_lock(doc_ids, systems)
        )

        if self.checkpoint_dir is not None:
            _atomic_write_text(
                self.checkpoint_dir / "manifest.json",
                resolved_manifest.model_dump_json(indent=2),
            )
            if resolved_lock is not None:
                _atomic_write_text(
                    self.checkpoint_dir / "prompt_lock.json",
                    resolved_lock.model_dump_json(indent=2),
                )

        suite_fps = self.suite.component_fingerprints()
        suite_fp = stable_fingerprint(suite_fps)
        summaries: dict[str, PerDocumentSystemSummary] = {}

        for system in systems:
            records: list[DocumentCheckpointRecord] = []
            executed_count = 0
            resumed_count = 0
            sys_ep_fp = (
                system.prompt_fingerprint
                if (system.kind == "pipeline" and system.prompt_fingerprint)
                else ep_fp
            )
            sys_bl_fp = (
                system.prompt_fingerprint
                if (system.is_baseline and system.prompt_fingerprint)
                else bl_fp
            )

            for doc_bundle in doc_bundles:
                doc_id = doc_bundle.document_ids[0]
                ckpt_path = self._checkpoint_path(system.system_id, doc_id)
                cached = self._try_load_checkpoint(
                    ckpt_path,
                    doc_id=doc_id,
                    system_id=system.system_id,
                    dataset_fingerprint=doc_bundle.dataset_fingerprint,
                    suite_fingerprint=suite_fp,
                    system_prompt_fp=system.prompt_fingerprint,
                    episteme_prompt_fp=sys_ep_fp,
                    baseline_prompt_fp=sys_bl_fp,
                )
                if cached is not None:
                    records.append(cached)
                    resumed_count += 1
                    continue

                run_id = (
                    f"{self.manifest_config.benchmark_id}::{system.system_id}::{doc_id}"
                )
                out = await system.executor(doc_bundle, run_id)
                refs = (
                    dict(self.reference_builder(doc_bundle))
                    if self.reference_builder is not None
                    else _default_references_for_bundle(doc_bundle)
                )
                raw_report = await self.suite.evaluate_snapshot(
                    out.snapshot,
                    references=refs,
                    dataset_id=bundle.dataset_id,
                    evaluation_id=f"eval::{run_id}",
                )
                stamped_prov = raw_report.provenance.model_copy(
                    update={
                        "dataset_fingerprint": doc_bundle.dataset_fingerprint,
                        "prompt_regime": self.manifest_config.prompt_regime,
                        "episteme_prompt_fp": sys_ep_fp,
                        "baseline_prompt_fp": sys_bl_fp,
                    }
                )
                stamped_report = raw_report.model_copy(
                    update={"provenance": stamped_prov}
                )
                cost = (
                    out.cost_profile
                    if out.cost_profile is not None
                    else out.snapshot.cost_profile
                )
                is_empty = (
                    out.is_empty_prediction
                    if out.is_empty_prediction is not None
                    else _is_snapshot_empty(out.snapshot)
                )
                record = DocumentCheckpointRecord(
                    doc_id=doc_id,
                    system_id=system.system_id,
                    dataset_fingerprint=doc_bundle.dataset_fingerprint,
                    suite_fingerprint=suite_fp,
                    prompt_regime=self.manifest_config.prompt_regime,
                    system_prompt_fp=system.prompt_fingerprint,
                    episteme_prompt_fp=sys_ep_fp,
                    baseline_prompt_fp=sys_bl_fp,
                    report=stamped_report,
                    cost_profile=cost,
                    is_empty_prediction=is_empty,
                    schema_parse_failed=out.schema_parse_failed,
                )
                if ckpt_path is not None:
                    _atomic_write_text(ckpt_path, record.model_dump_json(indent=2))
                records.append(record)
                executed_count += 1

            n_docs = len(records)
            empty_rate = (
                round(sum(1 for r in records if r.is_empty_prediction) / n_docs, 6)
                if n_docs
                else 0.0
            )
            parse_fail_rate = (
                round(sum(1 for r in records if r.schema_parse_failed) / n_docs, 6)
                if n_docs
                else 0.0
            )
            agg_cost = _aggregate_cost_profiles([r.cost_profile for r in records])
            cluster_series = _extract_cluster_series(records)
            agg_metrics = tuple(
                self.stats_engine.estimate_metric_ci(s) for s in cluster_series
            )
            sys_prov = ProvenanceBinding(
                run_id=f"{self.manifest_config.benchmark_id}::{system.system_id}",
                schema_version=bundle.schema_config.version,
                dataset_fingerprint=bundle.dataset_fingerprint,
                evaluator_fingerprints=suite_fps,
                evaluation_regime=bundle.evaluation_regime,
                prompt_regime=self.manifest_config.prompt_regime,
                episteme_prompt_fp=sys_ep_fp,
                baseline_prompt_fp=sys_bl_fp,
            )
            summaries[system.system_id] = PerDocumentSystemSummary(
                system_id=system.system_id,
                label=system.label,
                kind=system.kind,
                is_baseline=system.is_baseline,
                completed_doc_ids=tuple(r.doc_id for r in records),
                executed_doc_count=executed_count,
                resumed_doc_count=resumed_count,
                empty_prediction_rate=empty_rate,
                schema_parse_failure_rate=parse_fail_rate,
                cost_profile=agg_cost,
                cluster_series=cluster_series,
                aggregated_metrics=agg_metrics,
                provenance=sys_prov,
            )

        ordered_summaries = [summaries[s.system_id] for s in systems]
        baselines = [s for s in ordered_summaries if s.is_baseline]
        candidates = [s for s in ordered_summaries if not s.is_baseline]
        if not baselines and len(ordered_summaries) >= 2:
            baselines = [ordered_summaries[0]]
            candidates = ordered_summaries[1:]

        comparisons: list[EvaluationComparison] = []
        for base in baselines:
            base_map = base.series_by_key()
            for cand in candidates:
                cand_map = cand.series_by_key()
                shared_keys = sorted(
                    set(base_map.keys()) & set(cand_map.keys()),
                    key=lambda k: (k[0].value, k[1], k[2]),
                )
                if not shared_keys:
                    continue
                comp = self.stats_engine.compare_cluster_series(
                    [base_map[k] for k in shared_keys],
                    [cand_map[k] for k in shared_keys],
                    baseline_run_id=base.system_id,
                    candidate_run_id=cand.system_id,
                    dataset_id=bundle.dataset_id,
                    baseline_cost=base.cost_profile,
                    candidate_cost=cand.cost_profile,
                    comparison_id=(
                        f"cmp::{self.manifest_config.benchmark_id}::"
                        f"{base.system_id}__vs__{cand.system_id}"
                    ),
                )
                comparisons.append(comp)

        pareto_report: ParetoFrontierReport | None = None
        primary_key = self._select_primary_metric(ordered_summaries)
        if primary_key is not None:
            primary_domain, primary_name = primary_key
            points: list[ParetoRunPoint] = []
            for summary in ordered_summaries:
                metric = summary.metric_by_name(primary_name, domain=primary_domain)
                if metric is None:
                    continue
                points.append(
                    ParetoRunPoint(
                        run_id=summary.system_id,
                        label=summary.label,
                        primary_metric_name=metric.name,
                        primary_score=metric.value,
                        higher_is_better=metric.higher_is_better,
                        estimated_cost_usd=summary.cost_profile.estimated_total_cost_usd,
                        wall_clock_seconds=summary.cost_profile.wall_clock_seconds,
                        peak_memory_mb=summary.cost_profile.peak_memory_mb,
                        metadata={
                            "kind": summary.kind,
                            "empty_prediction_rate": summary.empty_prediction_rate,
                            "schema_parse_failure_rate": summary.schema_parse_failure_rate,
                            "prompt_regime": self.manifest_config.prompt_regime,
                            "episteme_prompt_fp": summary.provenance.episteme_prompt_fp,
                            "baseline_prompt_fp": summary.provenance.baseline_prompt_fp,
                        },
                    )
                )
            if points:
                pareto_report = self.pareto_evaluator.evaluate_points(
                    points, domain=primary_domain
                )

        return PerDocumentBenchmarkReport(
            benchmark_id=self.manifest_config.benchmark_id,
            dataset_id=bundle.dataset_id,
            dataset_fingerprint=bundle.dataset_fingerprint,
            document_count=len(doc_ids),
            document_ids=doc_ids,
            prompt_regime=self.manifest_config.prompt_regime,
            episteme_prompt_fp=ep_fp,
            baseline_prompt_fp=bl_fp,
            prompt_lock=resolved_lock,
            systems=summaries,
            comparisons=tuple(comparisons),
            pareto_frontier=pareto_report,
        )

    @classmethod
    async def run_prompt_architecture_ablation(
        cls,
        *,
        bundle: BenchmarkBundle,
        suite: EvaluationSuite,
        zero_tuning_manifest: BenchmarkRunManifestConfig,
        dev_adapted_manifest: BenchmarkRunManifestConfig,
        cells: PromptArchitectureCellSpec,
        zero_tuning_prompt_lock: PromptLockManifest | None = None,
        dev_adapted_prompt_lock: PromptLockManifest | None = None,
        stats_engine: StatisticalComparisonEngine | None = None,
        pareto_evaluator: ParetoEfficiencyEvaluator | None = None,
        checkpoint_dir: Path | None = None,
        primary_metric_name: str | None = None,
        reference_builder: Callable[[BenchmarkBundle], Mapping[EvaluationDomain, Any]]
        | None = None,
        base_dir: Path | None = None,
        canonical_neutral_bundle_path: Path | None = None,
    ) -> PromptArchitectureAblationReport:
        """Execute the 2x2 ``{Tier-1 Single-Pass, Episteme} × {zero_tuning, dev_adapted}`` study.

        Cleanly isolates prompt adaptation lift from architectural pipeline lift
        under identical document slices, evaluator suite, and pre-flight lock
        validation.

        Parameters
        ----------
        bundle : BenchmarkBundle
            Target benchmark bundle partitioned per document.
        suite : EvaluationSuite
            Shared evaluation suite applied identically across all four cells.
        zero_tuning_manifest : BenchmarkRunManifestConfig
            Manifest declaring ``prompt_regime="zero_tuning_schema_only"``.
        dev_adapted_manifest : BenchmarkRunManifestConfig
            Manifest declaring ``prompt_regime="dev_adapted_prompt"`` with
            declared Tier-1 baseline parity.
        cells : PromptArchitectureCellSpec
            Four system specifications covering the 2x2 factorial matrix.
        zero_tuning_prompt_lock : PromptLockManifest or None, optional
            Optional lock manifest verified for the ``zero_tuning_schema_only`` cell pair.
        dev_adapted_prompt_lock : PromptLockManifest or None, optional
            Optional lock manifest verified for the ``dev_adapted_prompt`` cell pair.
        stats_engine : StatisticalComparisonEngine or None, optional
            Shared statistical comparison engine; defaults to a fresh instance.
        pareto_evaluator : ParetoEfficiencyEvaluator or None, optional
            Shared Pareto evaluator; defaults to a fresh instance.
        checkpoint_dir : Path or None, optional
            Optional root directory storing per-regime checkpoint subdirectories.
        primary_metric_name : str or None, optional
            Optional primary metric name highlighted in rows and lift summary.
        reference_builder : Callable or None, optional
            Optional custom gold role-view builder per document slice.
        base_dir : Path or None, optional
            Base directory for resolving relative bundle/few-shot paths.
        canonical_neutral_bundle_path : Path or None, optional
            Optional override path to ``prompts_domain_neutral.yaml``.

        Returns
        -------
        PromptArchitectureAblationReport
            Four-row matrix, exact lift decompositions, and four paired
            statistical comparisons.

        Raises
        ------
        ValueError
            If manifest prompt regimes do not match the 2x2 study design or
            any pre-flight parity/leakage/lock invariant fails.
        """
        _ensure_stats_models_rebuilt()
        from episteme_eval.statistics.bootstrap import StatisticalComparisonEngine
        from episteme_eval.statistics.pareto import ParetoEfficiencyEvaluator

        if zero_tuning_manifest.prompt_regime != "zero_tuning_schema_only":
            raise ValueError(
                "zero_tuning_manifest must declare "
                f"prompt_regime='zero_tuning_schema_only', got "
                f"{zero_tuning_manifest.prompt_regime!r}."
            )
        if dev_adapted_manifest.prompt_regime != "dev_adapted_prompt":
            raise ValueError(
                "dev_adapted_manifest must declare "
                f"prompt_regime='dev_adapted_prompt', got "
                f"{dev_adapted_manifest.prompt_regime!r}."
            )

        engine = stats_engine or StatisticalComparisonEngine()
        pareto = pareto_evaluator or ParetoEfficiencyEvaluator()
        zt_ckpt = (
            checkpoint_dir / "zero_tuning_schema_only"
            if checkpoint_dir is not None
            else None
        )
        da_ckpt = (
            checkpoint_dir / "dev_adapted_prompt"
            if checkpoint_dir is not None
            else None
        )

        zt_runner = cls(
            manifest_config=zero_tuning_manifest,
            suite=suite,
            prompt_lock=zero_tuning_prompt_lock,
            stats_engine=engine,
            pareto_evaluator=pareto,
            checkpoint_dir=zt_ckpt,
            primary_metric_name=primary_metric_name,
            reference_builder=reference_builder,
            base_dir=base_dir,
            canonical_neutral_bundle_path=canonical_neutral_bundle_path,
        )
        da_runner = cls(
            manifest_config=dev_adapted_manifest,
            suite=suite,
            prompt_lock=dev_adapted_prompt_lock,
            stats_engine=engine,
            pareto_evaluator=pareto,
            checkpoint_dir=da_ckpt,
            primary_metric_name=primary_metric_name,
            reference_builder=reference_builder,
            base_dir=base_dir,
            canonical_neutral_bundle_path=canonical_neutral_bundle_path,
        )

        zt_report = await zt_runner.run(
            bundle,
            [cells.tier1_zero_tuning, cells.episteme_zero_tuning],
        )
        da_report = await da_runner.run(
            bundle,
            [cells.tier1_dev_adapted, cells.episteme_dev_adapted],
        )

        cell_summaries: dict[str, PerDocumentSystemSummary] = {
            "tier1_zero_tuning": zt_report.systems[cells.tier1_zero_tuning.system_id],
            "episteme_zero_tuning": zt_report.systems[
                cells.episteme_zero_tuning.system_id
            ],
            "tier1_dev_adapted": da_report.systems[cells.tier1_dev_adapted.system_id],
            "episteme_dev_adapted": da_report.systems[
                cells.episteme_dev_adapted.system_id
            ],
        }

        primary_key = zt_runner._select_primary_metric(list(cell_summaries.values()))
        primary_domain: EvaluationDomain | None = (
            primary_key[0] if primary_key is not None else None
        )
        resolved_primary_name: str | None = (
            primary_key[1] if primary_key is not None else primary_metric_name
        )

        def _make_row(
            cell_id: Literal[
                "tier1_zero_tuning",
                "tier1_dev_adapted",
                "episteme_zero_tuning",
                "episteme_dev_adapted",
            ],
            family: Literal["tier1_single_pass", "episteme_pipeline"],
            parent: PerDocumentBenchmarkReport,
        ) -> PromptArchitectureAblationRow:
            """Construct one provenance-tagged row of the 2x2 ablation matrix."""
            summary = cell_summaries[cell_id]
            metric_map: dict[str, float] = {}
            for m in summary.aggregated_metrics:
                metric_map.setdefault(m.name, float(m.value))
                metric_map[f"{m.domain.value}.{m.name}"] = float(m.value)
            primary_val: float | None = None
            if primary_key is not None:
                found = summary.metric_by_name(primary_key[1], domain=primary_key[0])
                if found is not None:
                    primary_val = float(found.value)
            return PromptArchitectureAblationRow(
                cell_id=cell_id,
                system_family=family,
                system_id=summary.system_id,
                label=summary.label,
                prompt_regime=summary.provenance.prompt_regime or parent.prompt_regime,
                episteme_prompt_fp=(
                    summary.provenance.episteme_prompt_fp or parent.episteme_prompt_fp
                ),
                baseline_prompt_fp=(
                    summary.provenance.baseline_prompt_fp or parent.baseline_prompt_fp
                ),
                primary_metric_name=resolved_primary_name,
                primary_metric_value=primary_val,
                metrics=metric_map,
                empty_prediction_rate=summary.empty_prediction_rate,
                schema_parse_failure_rate=summary.schema_parse_failure_rate,
                estimated_total_cost_usd=summary.cost_profile.estimated_total_cost_usd,
                wall_clock_seconds=summary.cost_profile.wall_clock_seconds,
            )

        rows = (
            _make_row("tier1_zero_tuning", "tier1_single_pass", zt_report),
            _make_row("tier1_dev_adapted", "tier1_single_pass", da_report),
            _make_row("episteme_zero_tuning", "episteme_pipeline", zt_report),
            _make_row("episteme_dev_adapted", "episteme_pipeline", da_report),
        )

        # Compute exact 2x2 lift decomposition over all metrics shared by all 4 cells.
        metric_maps = [
            {(m.domain, m.name): m for m in s.aggregated_metrics}
            for s in cell_summaries.values()
        ]
        shared_metric_keys = sorted(
            set.intersection(*(set(mm.keys()) for mm in metric_maps)),
            key=lambda k: (k[0].value, k[1]),
        )
        decompositions: list[PromptArchitectureLiftDecomposition] = []
        for dom, name in shared_metric_keys:
            t_zt = float(metric_maps[0][(dom, name)].value)
            e_zt = float(metric_maps[1][(dom, name)].value)
            t_da = float(metric_maps[2][(dom, name)].value)
            e_da = float(metric_maps[3][(dom, name)].value)
            p_lift_t1 = round(t_da - t_zt, 6)
            p_lift_ep = round(e_da - e_zt, 6)
            a_lift_zt = round(e_zt - t_zt, 6)
            a_lift_da = round(e_da - t_da, 6)
            decompositions.append(
                PromptArchitectureLiftDecomposition(
                    metric_name=name,
                    domain=dom,
                    higher_is_better=metric_maps[0][(dom, name)].higher_is_better,
                    tier1_zero_tuning=round(t_zt, 6),
                    tier1_dev_adapted=round(t_da, 6),
                    episteme_zero_tuning=round(e_zt, 6),
                    episteme_dev_adapted=round(e_da, 6),
                    prompt_lift_tier1=p_lift_t1,
                    prompt_lift_episteme=p_lift_ep,
                    architecture_lift_zero_tuning=a_lift_zt,
                    architecture_lift_dev_adapted=a_lift_da,
                    interaction_effect=round(p_lift_ep - p_lift_t1, 6),
                    total_lift=round(e_da - t_zt, 6),
                )
            )

        primary_lift: PromptArchitectureLiftDecomposition | None = None
        if primary_key is not None:
            for item in decompositions:
                if item.domain == primary_key[0] and item.metric_name == primary_key[1]:
                    primary_lift = item
                    break

        benchmark_id = (
            zero_tuning_manifest.benchmark_id
            if zero_tuning_manifest.benchmark_id == dev_adapted_manifest.benchmark_id
            else f"{zero_tuning_manifest.benchmark_id}__2x2"
        )
        comparisons: list[EvaluationComparison] = []
        for base_cell, cand_cell, axis in (
            ("tier1_zero_tuning", "episteme_zero_tuning", "architecture_zero_tuning"),
            ("tier1_dev_adapted", "episteme_dev_adapted", "architecture_dev_adapted"),
            ("tier1_zero_tuning", "tier1_dev_adapted", "prompt_adaptation_tier1"),
            (
                "episteme_zero_tuning",
                "episteme_dev_adapted",
                "prompt_adaptation_episteme",
            ),
        ):
            base_s = cell_summaries[base_cell]
            cand_s = cell_summaries[cand_cell]
            base_map = base_s.series_by_key()
            cand_map = cand_s.series_by_key()
            shared_series = sorted(
                set(base_map.keys()) & set(cand_map.keys()),
                key=lambda k: (k[0].value, k[1], k[2]),
            )
            if not shared_series:
                continue
            comparisons.append(
                engine.compare_cluster_series(
                    [base_map[k] for k in shared_series],
                    [cand_map[k] for k in shared_series],
                    baseline_run_id=base_s.system_id,
                    candidate_run_id=cand_s.system_id,
                    dataset_id=bundle.dataset_id,
                    axis=axis,
                    baseline_cost=base_s.cost_profile,
                    candidate_cost=cand_s.cost_profile,
                    comparison_id=f"cmp::{benchmark_id}::{axis}",
                )
            )

        return PromptArchitectureAblationReport(
            benchmark_id=benchmark_id,
            dataset_id=bundle.dataset_id,
            dataset_fingerprint=bundle.dataset_fingerprint,
            document_count=zt_report.document_count,
            document_ids=zt_report.document_ids,
            primary_metric_name=resolved_primary_name,
            primary_domain=primary_domain,
            zero_tuning_report=zt_report,
            dev_adapted_report=da_report,
            rows=rows,
            lift_decompositions=tuple(decompositions),
            primary_lift=primary_lift,
            comparisons=tuple(comparisons),
        )


__all__ = [
    "BaselineRunnerLike",
    "BenchmarkSummaryTableRow",
    "BenchmarkSystemSpec",
    "DocumentCheckpointRecord",
    "DocumentExecutionOutput",
    "DocumentExecutor",
    "PerDocumentBenchmarkReport",
    "PerDocumentBenchmarkRunner",
    "PerDocumentSystemSummary",
    "PromptArchitectureAblationReport",
    "PromptArchitectureAblationRow",
    "PromptArchitectureCellSpec",
    "PromptArchitectureLiftDecomposition",
    "render_benchmark_summary_markdown",
]
