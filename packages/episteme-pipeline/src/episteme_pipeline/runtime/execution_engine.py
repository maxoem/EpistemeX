"""Artifact-native workflow execution engine facade (ISSUE-058, ISSUE-117).

Coordinates five single-responsibility runtime services over a declarative
:class:`~episteme_pipeline.runtime.workflow_dag.WorkflowDAG`:
:class:`~episteme_pipeline.runtime.manifest_tracker.ManifestTracker`,
:class:`~episteme_pipeline.runtime.hydration_service.RunHydrationService`,
:class:`~episteme_pipeline.runtime.phase_executor.PhaseExecutor`,
:class:`~episteme_pipeline.runtime.projection_coordinator.ProjectionCoordinator`,
and :class:`~episteme_pipeline.runtime.post_forward_runner.PostForwardRunner`.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from episteme_contracts.protocols.decision import DecisionEngine
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.protocols.quality_gate import QualityGateResult
from episteme_contracts.runs import (
    ArtifactReportEntry,
    ExecutionResult,
    InvalidationDecision,
    ResumePoint,
    RunManifest,
    RunPhaseRecord,
    RunReport,
    RunStatus,
)
from episteme_contracts.schema import SchemaConfig
from pydantic import BaseModel

from episteme_pipeline.artifacts.checkpoint_store import FileSystemCheckpointStore
from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    ArtifactExecutionContext,
    EpistemicStateView,
)
from episteme_pipeline.artifacts.store import JsonArtifactStore
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.events import (
    ContextualEventEmitter,
    EventEmitter,
    NoOpEventEmitter,
    PhaseReused,
    ResettableTelemetry,
    RunCompleted,
    RunStarted,
    SimpleEventEmitter,
    UsageTelemetryObserver,
    use_event_emitter,
)
from episteme_pipeline.graph.validation import GraphValidator
from episteme_pipeline.observability.logging import run_folder_logger
from episteme_pipeline.projection.artifact_projector import ArtifactGraphProjector
from episteme_pipeline.protocols.artifact_store import ArtifactStoreProtocol
from episteme_pipeline.protocols.manifest_store import ManifestStoreProtocol
from episteme_pipeline.protocols.post_forward import (
    PostForwardStage,
    ensure_post_forward_stages,
)
from episteme_pipeline.protocols.refinement import (
    HermeneuticRefinementCoordinator,
    ensure_refinement_coordinator,
)
from episteme_pipeline.refinement.stage import ClosedLoopRefinementStage
from episteme_pipeline.runs.persistence import JsonRunManifestStore
from episteme_pipeline.runtime.hydration_service import RunHydrationService
from episteme_pipeline.runtime.manifest_tracker import (
    ManifestTracker,
    increment_count,
)
from episteme_pipeline.runtime.phase_executor import PhaseExecutor
from episteme_pipeline.runtime.post_forward_runner import PostForwardRunner
from episteme_pipeline.runtime.projection_coordinator import ProjectionCoordinator
from episteme_pipeline.runtime.workflow_dag import WorkflowDAG, WorkflowNode


class ArtifactExecutionEngine:
    """Thin facade orchestrating forward DAG execution and post-forward stages.

    Parameters
    ----------
    workflow : WorkflowDAG
        Declarative workflow topology and bound quality gates.
    config : PipelineConfig
        Pipeline configuration.
    projection_graph : Any, optional
        Target graph store for artifact projection.
    checkpoint_store : Any, optional
        Within-phase checkpoint store.
    event_emitter : EventEmitter or None, optional
        Domain event emitter.
    decision_engine : DecisionEngine or None, optional
        Optional System 1 decision engine for fingerprinting.
    manifest_store : ManifestStoreProtocol or None, optional
        Optional pre-constructed run manifest store.
    artifact_store : ArtifactStoreProtocol or None, optional
        Optional pre-constructed artifact store.
    usage_observer : UsageTelemetryObserver or None, optional
        Optional usage telemetry observer aggregating billed vs. cached token/cost metrics.
    projector : ArtifactGraphProjector or None, optional
        Optional pre-constructed artifact graph projector.
    refinement_coordinator : HermeneuticRefinementCoordinator or None, optional
        Optional bounded top-down refinement coordinator wrapped as a
        :class:`~episteme_pipeline.refinement.stage.ClosedLoopRefinementStage`.
    post_forward_stages : Sequence of PostForwardStage, optional
        Optional additional post-forward stages executed after forward DAG completion.
    extensions : dict of str to Any or None, optional
        Optional extension capability bundles registered via ``PipelineBuilder``.
    """

    def __init__(
        self,
        *,
        workflow: WorkflowDAG,
        config: PipelineConfig,
        projection_graph: Any = None,
        checkpoint_store: Any = None,
        event_emitter: EventEmitter | None = None,
        decision_engine: DecisionEngine | None = None,
        manifest_store: ManifestStoreProtocol | None = None,
        artifact_store: ArtifactStoreProtocol | None = None,
        projector: ArtifactGraphProjector | None = None,
        refinement_coordinator: HermeneuticRefinementCoordinator | None = None,
        post_forward_stages: Sequence[PostForwardStage] = (),
        usage_observer: UsageTelemetryObserver | None = None,
        extensions: dict[str, Any] | None = None,
    ) -> None:
        self.workflow = workflow
        self.config = config
        self.projection_graph = projection_graph
        self.extensions: dict[str, Any] = dict(extensions or {})
        if checkpoint_store is None:
            checkpoint_store = FileSystemCheckpointStore(
                Path(self.config.execution.artifacts_dir) / "_checkpoints"
            )
        self.checkpoint_store = checkpoint_store
        self.event_emitter: EventEmitter = event_emitter or NoOpEventEmitter()
        self.decision_engine = decision_engine
        self.usage_observer: UsageTelemetryObserver | None = usage_observer
        if self.usage_observer is None and isinstance(
            self.event_emitter, SimpleEventEmitter
        ):
            existing_usage = next(
                (
                    obs
                    for obs in self.event_emitter._observers
                    if isinstance(obs, UsageTelemetryObserver)
                ),
                None,
            )
            if existing_usage is not None:
                self.usage_observer = existing_usage
            else:
                self.usage_observer = UsageTelemetryObserver()
                self.event_emitter.register_observer(self.usage_observer)

        resolved_manifest_store = manifest_store or JsonRunManifestStore(
            self.config.execution.runs_dir
        )
        resolved_artifact_store = artifact_store or JsonArtifactStore(
            self.config.execution.artifacts_dir
        )
        resolved_projector = projector or ArtifactGraphProjector(
            projection_graph,
            schema=config.graph_schema,
            t_norm=config.phase6.conjunctive_t_norm,
        )
        validated_coordinator = ensure_refinement_coordinator(refinement_coordinator)
        self._refinement_coordinator: HermeneuticRefinementCoordinator | None = (
            validated_coordinator
        )
        self._extra_post_forward_stages: tuple[PostForwardStage, ...] = (
            ensure_post_forward_stages(post_forward_stages)
        )

        self.manifest_tracker = ManifestTracker(
            workflow=workflow,
            config=config,
            manifest_store=resolved_manifest_store,
            artifact_store=resolved_artifact_store,
            decision_engine=decision_engine,
            post_forward_stages=self._compose_post_forward_stages(),
            extensions=self.extensions,
        )
        self.hydration_service = RunHydrationService(
            workflow=workflow,
            manifest_store=resolved_manifest_store,
            artifact_store=resolved_artifact_store,
        )
        self.projection_coordinator = ProjectionCoordinator(
            config=config,
            projector=resolved_projector,
        )
        self.phase_executor = PhaseExecutor(
            workflow=workflow,
            config=config,
            manifest_store=resolved_manifest_store,
            artifact_store=resolved_artifact_store,
            hydration_service=self.hydration_service,
            projection_coordinator=self.projection_coordinator,
            event_emitter=self.event_emitter,
            decision_engine=decision_engine,
        )
        self.post_forward_runner = PostForwardRunner(
            config=config,
            manifest_store=resolved_manifest_store,
            artifact_store=resolved_artifact_store,
            hydration_service=self.hydration_service,
            projection_coordinator=self.projection_coordinator,
            event_emitter=self.event_emitter,
        )
        self.graph_validator = GraphValidator(schema=config.graph_schema)

    def _compose_post_forward_stages(self) -> list[PostForwardStage]:
        """Build ordered list of registered post-forward stages."""
        stages: list[PostForwardStage] = []
        if self._refinement_coordinator is not None:
            stages.append(
                ClosedLoopRefinementStage(
                    self._refinement_coordinator, config=self.config
                )
            )
        stages.extend(self._extra_post_forward_stages)
        return stages

    @property
    def post_forward_stages(self) -> list[PostForwardStage]:
        """Return ordered registered post-forward stages."""
        return self.manifest_tracker.post_forward_stages

    @property
    def manifest_store(self) -> ManifestStoreProtocol:
        """Return the shared run manifest store."""
        return self.manifest_tracker.manifest_store

    @manifest_store.setter
    def manifest_store(self, value: ManifestStoreProtocol) -> None:
        self.manifest_tracker.manifest_store = value
        self.hydration_service.manifest_store = value
        self.phase_executor.manifest_store = value
        self.post_forward_runner.manifest_store = value

    @property
    def artifact_store(self) -> ArtifactStoreProtocol:
        """Return the shared artifact store."""
        return self.manifest_tracker.artifact_store

    @artifact_store.setter
    def artifact_store(self, value: ArtifactStoreProtocol) -> None:
        self.manifest_tracker.artifact_store = value
        self.hydration_service.artifact_store = value
        self.phase_executor.artifact_store = value
        self.post_forward_runner.artifact_store = value

    @property
    def projector(self) -> ArtifactGraphProjector:
        """Return the shared artifact graph projector."""
        return self.projection_coordinator.projector

    @projector.setter
    def projector(self, value: ArtifactGraphProjector) -> None:
        self.projection_coordinator.projector = value

    @property
    def refinement_coordinator(self) -> HermeneuticRefinementCoordinator | None:
        """Return the configured closed-loop refinement coordinator."""
        return self._refinement_coordinator

    @refinement_coordinator.setter
    def refinement_coordinator(
        self, value: HermeneuticRefinementCoordinator | None
    ) -> None:
        self._refinement_coordinator = ensure_refinement_coordinator(value)
        self.manifest_tracker.post_forward_stages = self._compose_post_forward_stages()

    def fingerprint(self) -> dict[str, Any]:
        """Return a deterministic fingerprint dictionary for the execution engine.

        Returns
        -------
        dict of str to Any
            JSON-serializable representation of the execution engine and workflow.
        """
        payload: dict[str, Any] = {
            "class": self.__class__.__name__,
            "workflow": self.workflow.fingerprint(),
            "allow_phase_reuse": self.config.execution.allow_phase_reuse,
            "allow_artifact_hydration": self.config.execution.allow_artifact_hydration,
            "project_artifacts_to_graph": self.config.execution.project_artifacts_to_graph,
        }
        for stage in self.post_forward_stages:
            if not stage.is_enabled(self.config):
                continue
            payload.setdefault("post_forward_stages", {})[stage.stage_key] = (
                stage.fingerprint()
            )
        return payload

    @contextmanager
    def run_observability_scope(self, run_id: str) -> Iterator[None]:
        """Establish contextual event emission and run-scoped folder logging.

        Parameters
        ----------
        run_id : str
            Unique execution run identifier.

        Yields
        ------
        None
            Yields execution context within active event emitter and logger contexts.
        """
        contextual_emitter = ContextualEventEmitter(
            self.event_emitter, defaults={"run_id": run_id}
        )
        with (
            use_event_emitter(contextual_emitter),
            run_folder_logger(self.config.execution.runs_dir, run_id),
        ):
            yield

    def prompt_fingerprints(
        self, nodes: Sequence[WorkflowNode] | None = None
    ) -> dict[str, dict[str, str]]:
        """Discover and fingerprint prompt bundles across all pipeline phases."""
        return self.manifest_tracker.prompt_fingerprints(nodes)

    def method_fingerprints(
        self,
        nodes: Sequence[WorkflowNode] | None = None,
        prompt_fps: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, str]:
        """Compute method and component fingerprints across all workflow nodes."""
        return self.manifest_tracker.method_fingerprints(nodes, prompt_fps)

    def phase_config(self, entry: WorkflowNode) -> BaseModel | None:
        """Resolve the configuration block for a workflow node from ``phase_key``."""
        return self.manifest_tracker.phase_config(entry)

    def phase_config_fingerprints(
        self, nodes: Sequence[WorkflowNode] | None = None
    ) -> dict[str, str]:
        """Compute configuration fingerprints keyed by semantic ``phase_key``."""
        return self.manifest_tracker.phase_config_fingerprints(nodes)

    def phase_dependencies(self) -> dict[str, set[str]]:
        """Compute direct upstream phase dependencies from the workflow DAG."""
        return self.manifest_tracker.phase_dependencies()

    def build_manifest(
        self,
        *,
        run_id: str,
        pipeline_input: PipelineInput,
        method_fps: dict[str, str] | None = None,
        phase_cfg_fps: dict[str, str] | None = None,
    ) -> RunManifest:
        """Assemble a :class:`RunManifest` with fingerprints and config snapshot."""
        resolved_method_fps = (
            method_fps if method_fps is not None else self.method_fingerprints()
        )
        resolved_phase_cfg_fps = (
            phase_cfg_fps
            if phase_cfg_fps is not None
            else self.phase_config_fingerprints()
        )
        return self.manifest_tracker.build_manifest(
            run_id=run_id,
            pipeline_input=pipeline_input,
            method_fps=resolved_method_fps,
            phase_cfg_fps=resolved_phase_cfg_fps,
        )

    async def choose_reuse_source(
        self,
        current: RunManifest,
        *,
        ignore_decision_engine_before_ordinal: int | None = None,
    ) -> InvalidationDecision:
        """Select a prior run for reuse and compute per-phase invalidation decisions."""
        return await self.manifest_tracker.choose_reuse_source(
            current,
            ignore_decision_engine_before_ordinal=ignore_decision_engine_before_ordinal,
        )

    async def hydrate_previous_collection(
        self,
        phase_number: int = 1,
        source_run_id: str | None = None,
        wanted_phase_names: set[str] | None = None,
    ) -> ArtifactCollection | None:
        """Rebuild the artifact collection expected by ``phase_number``."""
        return await self.hydration_service.hydrate_previous_collection(
            phase_number=phase_number,
            source_run_id=source_run_id,
            wanted_phase_names=wanted_phase_names,
        )

    def evaluate_phase_quality_gates(
        self,
        *,
        entry: WorkflowNode,
        phase_collection: ArtifactCollection,
        cumulative_collection: ArtifactCollection,
        context: ArtifactExecutionContext,
        record: RunPhaseRecord | None = None,
        phase_emitter: EventEmitter | None = None,
    ) -> list[QualityGateResult]:
        """Evaluate all :class:`EpistemicQualityGate` hooks bound to ``entry.phase_key``."""
        return self.phase_executor.evaluate_phase_quality_gates(
            entry=entry,
            phase_collection=phase_collection,
            cumulative_collection=cumulative_collection,
            context=context,
            record=record,
            phase_emitter=phase_emitter,
        )

    async def execute(
        self,
        *,
        run_id: str,
        manifest: RunManifest,
        start_index: int,
        pipeline_input: PipelineInput,
        initial_previous_collection: ArtifactCollection | None,
        invalidation_decision: InvalidationDecision,
    ) -> ExecutionResult:
        """Execute forward workflow phases and enabled post-forward stages.

        Parameters
        ----------
        run_id : str
            Unique execution run identifier.
        manifest : RunManifest
            Run manifest tracking phase records and status.
        start_index : int
            1-based phase ordinal to start execution from.
        pipeline_input : PipelineInput
            Input contract for the run.
        initial_previous_collection : ArtifactCollection or None
            Hydrated upstream artifacts from reused phases.
        invalidation_decision : InvalidationDecision
            Cache reuse and invalidation decision.

        Returns
        -------
        ExecutionResult
            Final manifest and run report.
        """
        if isinstance(self.event_emitter, ResettableTelemetry):
            self.event_emitter.reset_observer_telemetry()
        if isinstance(self.decision_engine, ObservableDecisionEngine):
            self.decision_engine.reset_decision_records()

        if self.config.execution.persist_run_manifests:
            self.manifest_store.write_manifest(manifest)

        report = RunReport(
            manifest=manifest,
            run_id=manifest.run_id,
            status=RunStatus.RUNNING,
            started_at=datetime.now(UTC),
            phase_records=manifest.phase_records,
            reused_phase_ordinals=list(invalidation_decision.reused_phase_ordinals),
            invalidated_phase_ordinals=list(
                invalidation_decision.invalidated_phase_ordinals
            ),
            invalidation_reason=invalidation_decision.reason,
        )

        self.event_emitter.emit(
            RunStarted(
                run_id=run_id,
                parent_run_id=invalidation_decision.resume_point.run_id,
                reused_phase_ordinals=list(invalidation_decision.reused_phase_ordinals),
                invalidated_phase_ordinals=list(
                    invalidation_decision.invalidated_phase_ordinals
                ),
                invalidation_reason=invalidation_decision.reason,
            )
        )

        reused_records = self.reused_phase_records(invalidation_decision)
        reused_by_key: dict[str, RunPhaseRecord] = {
            r.phase_key: r for r in reused_records if r.phase_key
        }
        reused_by_name = {r.phase_name: r for r in reused_records}
        for rec in manifest.phase_records:
            prior_rec = (
                reused_by_key.get(rec.phase_key) if rec.phase_key else None
            ) or reused_by_name.get(rec.phase_name)
            if prior_rec is not None:
                rec.reused = True
                rec.status = prior_rec.status
                rec.started_at = prior_rec.started_at
                rec.completed_at = prior_rec.completed_at
                rec.artifact_ids = prior_rec.artifact_ids
                rec.input_artifact_ids = prior_rec.input_artifact_ids
                rec.output_artifact_ids = prior_rec.output_artifact_ids
                rec.output_fingerprint = prior_rec.output_fingerprint
                rec.config_fingerprint = prior_rec.config_fingerprint
                self.event_emitter.emit(
                    PhaseReused(
                        phase_name=rec.phase_name,
                        source_run_id=invalidation_decision.resume_point.run_id or "",
                        artifact_count=len(prior_rec.artifact_ids or []),
                        run_id=run_id,
                        phase=rec.phase_name,
                    )
                )

        reused_entries = await self.reused_artifact_entries(invalidation_decision)
        report.artifact_entries.extend(reused_entries)
        for entry in reused_entries:
            increment_count(report.artifact_counts_by_kind, entry.kind)
            increment_count(report.artifact_counts_by_phase, entry.phase_name)
            increment_count(report.reused_artifact_counts_by_kind, entry.kind)
            increment_count(report.reused_artifact_counts_by_phase, entry.phase_name)

        await self.projection_coordinator.project_collection(
            initial_previous_collection, batch_size=500
        )

        can_load_prior = self.config.execution.allow_artifact_hydration and (
            self.config.execution.allow_phase_reuse
            or invalidation_decision.reason == "explicit-resume-boundary"
        )
        prior_run_id = (
            (invalidation_decision.resume_point.run_id or manifest.parent_run_id)
            if can_load_prior
            else None
        )
        prior_manifest: RunManifest | None = None
        prior_artifacts: ArtifactCollection | None = None
        if prior_run_id:
            prior_manifest = self.manifest_store.read_manifest(prior_run_id)
            raw_prior = await self.get_run_artifacts_raw(prior_run_id)
            if raw_prior:
                prior_artifacts = ArtifactCollection(raw_prior)

        forward_collection = await self.phase_executor.execute_forward_phases(
            run_id=run_id,
            manifest=manifest,
            report=report,
            start_index=start_index,
            pipeline_input=pipeline_input,
            initial_previous_collection=initial_previous_collection,
            invalidation_decision=invalidation_decision,
            prior_artifacts=prior_artifacts,
            prior_manifest=prior_manifest,
        )

        final_collection = forward_collection
        stages = self.post_forward_stages
        if any(stage.is_enabled(self.config) for stage in stages):
            final_collection = await self.post_forward_runner.run_stages(
                stages=stages,
                run_id=run_id,
                pipeline_input=pipeline_input,
                forward_collection=forward_collection,
                manifest=manifest,
                report=report,
                prior_artifacts=prior_artifacts,
                prior_manifest=prior_manifest,
            )

        final_state_view = EpistemicStateView.from_collection(
            final_collection, schema=self.config.graph_schema
        )
        validation_violations = self.graph_validator.validate_state(
            final_state_view, emit_events=True
        )

        manifest.status = RunStatus.COMPLETED
        manifest.completed_at = datetime.now(UTC)
        report.status = RunStatus.COMPLETED
        report.completed_at = manifest.completed_at

        total_run_duration = (
            (manifest.completed_at - report.started_at).total_seconds()
            if report.started_at and manifest.completed_at
            else 0.0
        )
        total_artifacts = len(report.artifact_entries)

        self.event_emitter.emit(
            RunCompleted(
                duration_seconds=total_run_duration,
                total_artifacts=total_artifacts,
                run_id=run_id,
            )
        )
        self.event_emitter.flush()
        report.observer_telemetry = self.event_emitter.get_observer_telemetry()
        manifest.observer_telemetry = report.observer_telemetry

        if self.usage_observer is not None:
            manifest.usage_summary = self.usage_observer.build_usage_summary()

        conformal_records = (
            self.decision_engine.consume_decision_records()
            if isinstance(self.decision_engine, ObservableDecisionEngine)
            else []
        )
        if not conformal_records and self.usage_observer is not None:
            conformal_records = self.usage_observer.get_conformal_decision_records()

        if conformal_records:
            await self.artifact_store.write_conformal_decisions(
                run_id, conformal_records
            )

        if self.usage_observer is not None:
            decision_summary = self.usage_observer.build_decision_metrics(
                conformal_records if conformal_records else None
            )
            if decision_summary is not None:
                manifest.decision_metrics = decision_summary
        elif conformal_records:
            fast_exits = sum(1 for rec in conformal_records if rec.fast_exit)
            audited = sum(1 for rec in conformal_records if rec.audited)
            escalated = sum(1 for rec in conformal_records if rec.escalated_to_system2)
            set_sizes = [len(rec.prediction_set) for rec in conformal_records]
            singleton_count = sum(1 for sz in set_sizes if sz == 1)
            total = len(conformal_records)
            manifest.decision_metrics = {
                "total_decisions": total,
                "conformal_records_count": total,
                "fast_exit_count": fast_exits,
                "audited_count": audited,
                "escalated_count": escalated,
                "fast_exit_rate": fast_exits / total,
                "singleton_rate": singleton_count / total,
                "mean_prediction_set_size": sum(set_sizes) / total,
            }

        if self.config.execution.persist_run_manifests:
            self.manifest_store.write_manifest(manifest)
            self.manifest_store.write_validation_violations(
                run_id, validation_violations
            )

        return ExecutionResult(manifest=manifest, report=report)

    async def run(
        self,
        input: PipelineInput,
        run_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> ExecutionResult:
        """Execute the workflow DAG with persisted-run caching semantics."""
        resolved_run_id = run_id or f"run-{uuid4()}"
        with self.run_observability_scope(resolved_run_id):
            manifest = self.build_manifest(run_id=resolved_run_id, pipeline_input=input)
            if parent_run_id:
                manifest.parent_run_id = parent_run_id
            decision = await self.choose_reuse_source(manifest)
            effective_start = (
                decision.invalidated_phase_ordinals[0]
                if decision.invalidated_phase_ordinals
                else len(self.workflow.nodes) + 1
            )
            allow_hydration = self.config.execution.allow_artifact_hydration
            wanted_phases = self.reused_phase_names(decision)
            previous_collection = (
                await self.hydrate_previous_collection(
                    effective_start,
                    source_run_id=decision.resume_point.run_id,
                    wanted_phase_names=wanted_phases,
                )
                if allow_hydration and decision.resume_point.run_id and wanted_phases
                else None
            )
            if decision.reused_phase_ordinals:
                manifest.parent_run_id = decision.resume_point.run_id
            return await self.execute(
                run_id=resolved_run_id,
                manifest=manifest,
                start_index=effective_start,
                pipeline_input=input,
                initial_previous_collection=previous_collection,
                invalidation_decision=decision,
            )

    def _resolve_stage_ordinal(self, stage_key: str) -> int:
        """Resolve a canonical ``stage_key`` to its 1-based workflow node ordinal.

        Parameters
        ----------
        stage_key : str
            Canonical stage key registered on ``self.workflow``.

        Returns
        -------
        int
            1-based ordinal index of the matching workflow node.

        Raises
        ------
        ValueError
            If ``stage_key`` is not present in ``self.workflow``.
        """
        node_by_key = {entry.phase_key: entry for entry in self.workflow.nodes}
        if stage_key not in node_by_key:
            valid_keys = list(node_by_key)
            raise ValueError(
                f"Unknown stage_key {stage_key!r}. Valid canonical stage keys: {valid_keys}"
            )
        return node_by_key[stage_key].index

    async def run_from_stage(
        self,
        stage_key: str,
        input: PipelineInput | None = None,
        run_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> ExecutionResult:
        """Execute or resume the workflow starting from a canonical stage key.

        Parameters
        ----------
        stage_key : str
            Canonical machine key of the workflow stage to start from.
        input : PipelineInput or None, optional
            Pipeline input; recovered from the prior manifest when ``None``.
        run_id : str or None, optional
            Explicit run identifier for this execution.
        parent_run_id : str or None, optional
            Optional parent run identifier to reuse/hydrate from.

        Returns
        -------
        ExecutionResult
            Final manifest and run report.

        Raises
        ------
        ValueError
            If ``stage_key`` is unknown or no prior manifest/input is available.
        """
        target_ordinal = self._resolve_stage_ordinal(stage_key)
        latest = (
            (
                self.manifest_store.read_manifest(parent_run_id)
                if parent_run_id
                else None
            )
            or self.manifest_store.latest_manifest()
            or self.manifest_store.latest_manifest(only_completed=False)
        )
        if input is None:
            if latest is None:
                raise ValueError(
                    "No previous run manifest found and no PipelineInput provided."
                )
            input = PipelineInput(
                source_paths=list(
                    latest.input_fingerprint_inputs.get("source_paths", [])
                ),
                bib_paths=list(latest.input_fingerprint_inputs.get("bib_paths", [])),
            )
        resolved_run_id = run_id or f"run-{uuid4()}"

        with self.run_observability_scope(resolved_run_id):
            manifest = self.build_manifest(run_id=resolved_run_id, pipeline_input=input)
            if parent_run_id:
                manifest.parent_run_id = parent_run_id
            decision = await self.choose_reuse_source(
                manifest,
                ignore_decision_engine_before_ordinal=target_ordinal,
            )
            effective_start = target_ordinal
            if (
                target_ordinal in decision.reused_phase_ordinals
                and decision.invalidated_phase_ordinals
            ):
                effective_start = min(
                    target_ordinal, decision.invalidated_phase_ordinals[0]
                )

            forced_reused = [
                ordinal
                for ordinal in decision.reused_phase_ordinals
                if ordinal < target_ordinal
            ]
            forced_invalidated = sorted(
                set(decision.invalidated_phase_ordinals)
                | set(range(target_ordinal, len(self.workflow.nodes) + 1))
            )
            decision = InvalidationDecision(
                resume_point=decision.resume_point,
                reused_phase_ordinals=forced_reused,
                invalidated_phase_ordinals=forced_invalidated,
                reason=(
                    decision.reason
                    if forced_invalidated == decision.invalidated_phase_ordinals
                    else f"run-from-stage:{stage_key}"
                ),
            )
            allow_hydration = self.config.execution.allow_artifact_hydration
            wanted_phases = self.reused_phase_names(decision)
            previous_collection = (
                await self.hydrate_previous_collection(
                    effective_start,
                    source_run_id=decision.resume_point.run_id,
                    wanted_phase_names=wanted_phases,
                )
                if allow_hydration and decision.resume_point.run_id and wanted_phases
                else None
            )
            if decision.reused_phase_ordinals:
                manifest.parent_run_id = decision.resume_point.run_id
            return await self.execute(
                run_id=resolved_run_id,
                manifest=manifest,
                start_index=effective_start,
                pipeline_input=input,
                initial_previous_collection=previous_collection,
                invalidation_decision=decision,
            )

    async def resume_from_run(
        self,
        run_id: str,
        input: PipelineInput,
        from_stage: str | None = None,
    ) -> ExecutionResult:
        """Resume workflow execution from a prior run within observability context.

        Parameters
        ----------
        run_id : str
            Prior run identifier to resume from.
        input : PipelineInput
            Pipeline input contract.
        from_stage : str or None, optional
            Canonical stage key to start execution from; defaults to the first stage.

        Returns
        -------
        ExecutionResult
            Final manifest and run report.

        Raises
        ------
        ValueError
            If ``from_stage`` is provided and not present in ``self.workflow``.
        """
        start_ordinal = (
            1 if from_stage is None else self._resolve_stage_ordinal(from_stage)
        )
        target_run_id = f"run-resume-{run_id}"
        with self.run_observability_scope(target_run_id):
            manifest = self.build_manifest(run_id=target_run_id, pipeline_input=input)
            decision = InvalidationDecision(
                resume_point=ResumePoint(run_id=run_id),
                reused_phase_ordinals=[i for i in range(1, start_ordinal)],
                invalidated_phase_ordinals=[
                    i for i in range(start_ordinal, len(self.workflow.nodes) + 1)
                ],
                reason="explicit-resume-boundary",
            )
            if decision.reused_phase_ordinals:
                manifest.parent_run_id = run_id
            previous_collection = await self.hydrate_previous_collection(
                start_ordinal, source_run_id=run_id
            )
            return await self.execute(
                run_id=target_run_id,
                manifest=manifest,
                start_index=start_ordinal,
                pipeline_input=input,
                initial_previous_collection=previous_collection,
                invalidation_decision=decision,
            )

    @staticmethod
    def fingerprint_collection(collection: ArtifactCollection) -> str:
        """Fingerprint a phase's output collection deterministically."""
        return ManifestTracker.fingerprint_collection(collection)

    @staticmethod
    def build_phase_input(
        *,
        entry: WorkflowNode,
        pipeline_input: PipelineInput,
        previous: ArtifactCollection | None,
        schema: SchemaConfig | None = None,
    ) -> Any:
        """Build the phase-specific input expected by ``entry.runner``."""
        return RunHydrationService.build_phase_input(
            entry=entry,
            pipeline_input=pipeline_input,
            previous=previous,
            schema=schema,
        )

    def reused_phase_names(self, decision: InvalidationDecision) -> set[str]:
        """Resolve names of phases reused under ``decision``."""
        return self.manifest_tracker.reused_phase_names(decision)

    def reused_phase_records(
        self, decision: InvalidationDecision
    ) -> list[RunPhaseRecord]:
        """Retrieve phase records for reused phases from the source manifest."""
        return self.manifest_tracker.reused_phase_records(decision)

    async def reused_artifact_entries(
        self, decision: InvalidationDecision
    ) -> list[ArtifactReportEntry]:
        """Build report entries for artifacts reused from a prior run."""
        return await self.hydration_service.reused_artifact_entries(
            decision,
            reused_phase_names=self.reused_phase_names(decision),
        )

    async def get_run_artifacts_raw(self, run_id: str) -> list[Any]:
        """Retrieve all artifacts visible from ``run_id``, walking parent-run chains."""
        return await self.hydration_service.get_run_artifacts_raw(run_id)

    async def diff_artifacts(
        self, run_id: str, baseline_run_id: str
    ) -> dict[str, list[str]]:
        """Compare artifacts of ``run_id`` against ``baseline_run_id``."""
        return await self.manifest_tracker.diff_artifacts(run_id, baseline_run_id)

    async def get_run_report(self, run_id: str) -> RunReport:
        """Assemble a complete :class:`RunReport` for a persisted run."""
        return await self.manifest_tracker.get_run_report(
            run_id, self.hydration_service
        )

    @staticmethod
    def collect_run_artifact_entries(
        artifacts: list[Any],
        manifest: RunManifest | None,
        run_id: str,
        *,
        phase_name: str | None = None,
        kind: str | None = None,
    ) -> list[ArtifactReportEntry]:
        """Collect and tag :class:`ArtifactReportEntry` items indicating reuse status."""
        return RunHydrationService.collect_run_artifact_entries(
            artifacts,
            manifest,
            run_id,
            phase_name=phase_name,
            kind=kind,
        )

    async def get_run_artifacts(
        self,
        run_id: str,
        *,
        phase_name: str | None = None,
        kind: str | None = None,
    ) -> list[ArtifactReportEntry]:
        """Retrieve all report-level artifact entries associated with a run."""
        return await self.hydration_service.get_run_artifacts(
            run_id, phase_name=phase_name, kind=kind
        )
