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
    """

    system_id: str
    label: str
    kind: Literal["pipeline", "tier0_floor", "tier1_baseline", "external", "custom"]
    executor: DocumentExecutor
    is_baseline: bool = False
    prompt_fingerprint: str | None = None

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
    ) -> BenchmarkSystemSpec:
        """Wrap an async callable as a :class:`BenchmarkSystemSpec`."""
        return cls(
            system_id=system_id,
            label=label or system_id,
            kind=kind,
            executor=fn,
            is_baseline=is_baseline,
            prompt_fingerprint=prompt_fingerprint,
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
        if resolved_prompt_fp is None and isinstance(baseline, _HasPromptFingerprint):
            resolved_prompt_fp = baseline.prompt_fingerprint

        return cls(
            system_id=system_id,
            label=label or system_id,
            kind=kind,
            executor=_run_baseline,
            is_baseline=is_baseline,
            prompt_fingerprint=resolved_prompt_fp,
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

    def _resolve_and_validate_prompt_lock(
        self,
        doc_ids: Sequence[str],
        systems: Sequence[BenchmarkSystemSpec],
    ) -> tuple[str | None, str | None, PromptLockManifest | None]:
        """Validate leakage and baseline parity before executing any test document."""
        self.manifest_config.validate_no_test_leakage(doc_ids)

        ep_fp = (
            (self.prompt_lock.episteme_prompt_fp if self.prompt_lock else None)
            or self.manifest_config.episteme_prompt_fp
            or next(
                (
                    s.prompt_fingerprint
                    for s in systems
                    if s.kind == "pipeline" and s.prompt_fingerprint
                ),
                None,
            )
        )
        bl_fp = (
            (self.prompt_lock.baseline_prompt_fp if self.prompt_lock else None)
            or self.manifest_config.baseline_prompt_fp
            or next(
                (
                    s.prompt_fingerprint
                    for s in systems
                    if s.is_baseline and s.prompt_fingerprint
                ),
                None,
            )
        )

        resolved_lock: PromptLockManifest | None = self.prompt_lock
        if resolved_lock is not None:
            if resolved_lock.prompt_regime != self.manifest_config.prompt_regime:
                raise ValueError(
                    f"PromptLockManifest regime {resolved_lock.prompt_regime!r} does not "
                    f"match BenchmarkRunManifestConfig regime {self.manifest_config.prompt_regime!r}."
                )
            resolved_lock.validate_against_test_split(doc_ids)
        elif ep_fp is not None or self.manifest_config.episteme_task_framing:
            resolved_lock = self.manifest_config.build_prompt_lock(
                episteme_prompt_fp=ep_fp,
                baseline_prompt_fp=bl_fp,
            )
            resolved_lock.validate_against_test_split(doc_ids)
            ep_fp = resolved_lock.episteme_prompt_fp
            bl_fp = resolved_lock.baseline_prompt_fp
        elif self.manifest_config.prompt_regime == "dev_adapted_prompt":
            if not bl_fp and (
                self.manifest_config.baseline_task_framing
                or self.manifest_config.baseline_few_shot_exemplars
            ):
                bl_fp = stable_fingerprint(
                    {
                        "task_framing": self.manifest_config.baseline_task_framing,
                        "few_shots": [
                            e.model_dump(mode="json")
                            for e in self.manifest_config.baseline_few_shot_exemplars
                        ],
                    }
                )
            if not bl_fp:
                raise ValueError(
                    "dev_adapted_prompt regime requires a resolved baseline_prompt_fp before execution."
                )

        return ep_fp, bl_fp, resolved_lock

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

        ep_fp, bl_fp, resolved_lock = self._resolve_and_validate_prompt_lock(
            doc_ids, systems
        )

        if self.checkpoint_dir is not None:
            _atomic_write_text(
                self.checkpoint_dir / "manifest.json",
                self.manifest_config.model_dump_json(indent=2),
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


__all__ = [
    "BaselineRunnerLike",
    "BenchmarkSystemSpec",
    "DocumentCheckpointRecord",
    "DocumentExecutionOutput",
    "DocumentExecutor",
    "PerDocumentBenchmarkReport",
    "PerDocumentBenchmarkRunner",
    "PerDocumentSystemSummary",
]
