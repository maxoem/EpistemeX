"""Forward WorkflowDAG phase execution, quality gates, and telemetry service."""

from __future__ import annotations

import logging
import warnings
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.protocols.quality_gate import (
    QualityGateResult,
    QualityGateViolationError,
    QualityGateWarning,
)
from episteme_contracts.runs import (
    InvalidationDecision,
    RunManifest,
    RunPhaseRecord,
    RunReport,
    RunStatus,
)

from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    ArtifactExecutionContext,
    EpistemicStateView,
)
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.events import (
    ComponentCompleted,
    ComponentStarted,
    ContextualEventEmitter,
    EventEmitter,
    PhaseCompleted,
    PhaseFailed,
    QualityGateEvaluated,
    RunFailed,
    use_event_emitter,
)
from episteme_pipeline.protocols.graph_store import PhaseCheckpointStore
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.runtime.manifest_tracker import ManifestTracker

if TYPE_CHECKING:
    from episteme_pipeline.protocols.artifact_store import ArtifactStoreProtocol
    from episteme_pipeline.protocols.manifest_store import ManifestStoreProtocol
    from episteme_pipeline.runtime.hydration_service import RunHydrationService
    from episteme_pipeline.runtime.projection_coordinator import ProjectionCoordinator
    from episteme_pipeline.runtime.workflow_dag import WorkflowDAG, WorkflowNode

logger = logging.getLogger(__name__)


class PhaseExecutor:
    """Single-responsibility service executing forward ``WorkflowDAG`` phases.

    Handles topological traversal, checkpoint clearing on invalidated runs,
    inter-phase quality gates, artifact persistence, graph projection dispatch,
    and symmetric phase lifecycle telemetry.

    Parameters
    ----------
    workflow : WorkflowDAG
        Declarative forward workflow DAG.
    config : PipelineConfig
        Pipeline configuration.
    manifest_store : ManifestStoreProtocol
        Run manifest persistence store.
    artifact_store : ArtifactStoreProtocol
        Artifact persistence store.
    hydration_service : RunHydrationService
        Service building phase inputs from upstream collections.
    projection_coordinator : ProjectionCoordinator
        Service dispatching batched graph projections.
    event_emitter : EventEmitter
        Domain event emitter.
    decision_engine : Any, optional
        Optional System 1 decision engine notified at phase boundaries.
    """

    def __init__(
        self,
        *,
        workflow: WorkflowDAG,
        config: PipelineConfig,
        manifest_store: ManifestStoreProtocol,
        artifact_store: ArtifactStoreProtocol,
        hydration_service: RunHydrationService,
        projection_coordinator: ProjectionCoordinator,
        event_emitter: EventEmitter,
        decision_engine: Any = None,
    ) -> None:
        self.workflow = workflow
        self.config = config
        self.manifest_store = manifest_store
        self.artifact_store = artifact_store
        self.hydration_service = hydration_service
        self.projection_coordinator = projection_coordinator
        self.event_emitter = event_emitter
        self.decision_engine = decision_engine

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
        """Evaluate all :class:`EpistemicQualityGate` hooks bound to ``entry.phase_key``.

        Parameters
        ----------
        entry : WorkflowNode
            Completed workflow phase node.
        phase_collection : ArtifactCollection
            Artifacts produced by the completed phase.
        cumulative_collection : ArtifactCollection
            Cumulative artifacts across all completed/hydrated phases up to ``entry``.
        context : ArtifactExecutionContext
            Active execution context.
        record : RunPhaseRecord or None, optional
            Phase manifest record to annotate with gate evaluation summaries.
        phase_emitter : EventEmitter or None, optional
            Contextual phase emitter used to publish ``QualityGateEvaluated``.

        Returns
        -------
        list of QualityGateResult
            Evaluation outcomes for all gates attached to ``entry.phase_key``.

        Raises
        ------
        QualityGateViolationError
            If any gate fails with ``severity == "halt"``.
        """
        gates = self.workflow.gates_for_phase(entry.phase_key)
        if not gates:
            return []

        results: list[QualityGateResult] = []
        for gate in gates:
            try:
                gate_result = gate.evaluate(
                    entry.phase_key,
                    phase_collection,
                    cumulative_collection,
                    context,
                )
            except QualityGateViolationError as qg_exc:
                if record is not None:
                    record.notes[f"quality_gate.{qg_exc.result.gate_name}"] = (
                        qg_exc.result.message
                    )
                if phase_emitter is not None:
                    phase_emitter.emit(
                        QualityGateEvaluated(
                            gate_name=qg_exc.result.gate_name,
                            phase_key=qg_exc.result.phase_key,
                            passed=False,
                            severity=qg_exc.result.severity,
                            metrics=dict(qg_exc.result.metrics),
                            message=qg_exc.result.message,
                            phase=entry.name,
                            run_id=context.run_id,
                        )
                    )
                raise

            if record is not None:
                record.notes[f"quality_gate.{gate_result.gate_name}"] = (
                    gate_result.message
                )
            if phase_emitter is not None:
                phase_emitter.emit(
                    QualityGateEvaluated(
                        gate_name=gate_result.gate_name,
                        phase_key=gate_result.phase_key,
                        passed=gate_result.passed,
                        severity=gate_result.severity,
                        metrics=dict(gate_result.metrics),
                        message=gate_result.message,
                        phase=entry.name,
                        run_id=context.run_id,
                    )
                )
            if not gate_result.passed:
                if gate_result.severity == "halt":
                    raise QualityGateViolationError(gate_result)
                warnings.warn(
                    gate_result.message,
                    QualityGateWarning,
                    stacklevel=2,
                )
            results.append(gate_result)

        return results

    async def execute_forward_phases(
        self,
        *,
        run_id: str,
        manifest: RunManifest,
        report: RunReport,
        start_index: int,
        pipeline_input: PipelineInput,
        initial_previous_collection: ArtifactCollection | None,
        invalidation_decision: InvalidationDecision,
        prior_artifacts: ArtifactCollection | None,
        prior_manifest: RunManifest | None,
    ) -> ArtifactCollection:
        """Execute invalidated forward phases in topological order.

        Parameters
        ----------
        run_id : str
            Active run identifier.
        manifest : RunManifest
            Mutable run manifest.
        report : RunReport
            Mutable run report.
        start_index : int
            1-based phase ordinal boundary to start from.
        pipeline_input : PipelineInput
            Pipeline input contract.
        initial_previous_collection : ArtifactCollection or None
            Hydrated upstream artifacts from reused phases.
        invalidation_decision : InvalidationDecision
            Cache reuse and invalidation decision.
        prior_artifacts : ArtifactCollection or None
            Optional prior-run artifact collection for within-phase hydration.
        prior_manifest : RunManifest or None
            Optional prior-run manifest for within-phase hydration.

        Returns
        -------
        ArtifactCollection
            Combined forward artifact collection across reused and newly executed nodes.
        """
        records_by_ordinal = {rec.phase_ordinal: rec for rec in manifest.phase_records}
        ordered_nodes = self.workflow.topological_order()
        transitive_deps = self.workflow.transitive_dependencies()
        key_by_name = {node.name: node.phase_key for node in ordered_nodes}
        artifacts_by_key: dict[str, list[Any]] = {}
        untagged_initial_artifacts: list[Any] = []
        if initial_previous_collection is not None:
            for art in initial_previous_collection.artifacts:
                mapped_key = key_by_name.get(art.phase_name)
                if mapped_key is not None:
                    artifacts_by_key.setdefault(mapped_key, []).append(art)
                else:
                    untagged_initial_artifacts.append(art)

        previous = initial_previous_collection
        for entry in ordered_nodes:
            ordinal = entry.index
            if ordinal < start_index:
                continue
            if ordinal in invalidation_decision.reused_phase_ordinals:
                continue
            phase_name = entry.name

            upstream_keys = transitive_deps.get(entry.phase_key, set())
            if upstream_keys:
                scoped_artifacts: list[Any] = list(untagged_initial_artifacts)
                for topo_node in ordered_nodes:
                    if (
                        topo_node.phase_key in upstream_keys
                        and topo_node.phase_key in artifacts_by_key
                    ):
                        scoped_artifacts.extend(artifacts_by_key[topo_node.phase_key])
                branch_previous: ArtifactCollection | None = (
                    ArtifactCollection(scoped_artifacts)
                    if scoped_artifacts
                    else (initial_previous_collection if not artifacts_by_key else None)
                )
            else:
                branch_previous = (
                    initial_previous_collection
                    if ordinal > 1 and not artifacts_by_key
                    else None
                )

            upstream_artifact_ids = (
                [a.artifact_id for a in branch_previous.artifacts]
                if branch_previous is not None
                else []
            )
            phase_input = self.hydration_service.build_phase_input(
                entry=entry,
                pipeline_input=pipeline_input,
                previous=branch_previous,
                schema=self.config.graph_schema,
            )

            lineage_fp = stable_fingerprint(
                {
                    "phase_key": entry.phase_key,
                    "input_fingerprint": manifest.input_fingerprint,
                    "config_fingerprint": manifest.phase_config_fingerprints.get(
                        entry.phase_key
                    ),
                    "method_fingerprints": {
                        k: v
                        for k, v in sorted(manifest.method_fingerprints.items())
                        if k.startswith(
                            (
                                f"{entry.name}.",
                                f"{entry.phase_key}.",
                                "decision_engine.",
                            )
                        )
                        or k == "decision_engine"
                    },
                    "upstream_fingerprint": (
                        ManifestTracker.fingerprint_collection(branch_previous)
                        if branch_previous is not None
                        else ""
                    ),
                }
            )

            context = ArtifactExecutionContext(
                run_id=run_id,
                manifest=manifest,
                pipeline_input=pipeline_input,
                previous=branch_previous,
                lineage_fingerprint=lineage_fp,
                prior_artifacts=prior_artifacts,
                prior_manifest=prior_manifest,
            )

            if ordinal in invalidation_decision.invalidated_phase_ordinals and not (
                invalidation_decision.reason
                and invalidation_decision.reason.startswith("prior-phase-incomplete")
            ):
                chk_store = (
                    entry.runner.checkpoint_store
                    if isinstance(entry.runner, PhaseRunner)
                    else None
                )
                if isinstance(chk_store, PhaseCheckpointStore):
                    await chk_store.clear_phase_checkpoints(entry.phase_key)
                    await chk_store.clear_phase_checkpoints(
                        f"{entry.phase_key}:{lineage_fp}"
                    )
                    if entry.phase_key == "argument_mining":
                        await chk_store.clear_phase_checkpoints("argument_mining_arc")
                        await chk_store.clear_phase_checkpoints(
                            f"argument_mining_arc:{lineage_fp}"
                        )

            record = records_by_ordinal.get(ordinal)
            if record is not None:
                record.status = RunStatus.RUNNING
                record.started_at = datetime.now(UTC)
                if isinstance(phase_input, EpistemicStateView):
                    record.input_artifact_ids = list(
                        phase_input.consumed_artifact_ids or upstream_artifact_ids
                    )
                elif entry.input_view is None:
                    record.input_artifact_ids = []
                else:
                    record.input_artifact_ids = list(upstream_artifact_ids)

            phase_emitter = ContextualEventEmitter(
                self.event_emitter,
                defaults={"run_id": run_id, "phase": phase_name},
            )
            phase_emitter.emit(
                ComponentStarted(
                    component_name=phase_name,
                    phase=phase_name,
                    run_id=run_id,
                )
            )
            if self.config.execution.persist_run_manifests:
                self.manifest_store.write_manifest(manifest)

            if isinstance(self.decision_engine, ObservableDecisionEngine):
                self.decision_engine.start_phase(entry.phase_key)

            try:
                with use_event_emitter(phase_emitter):
                    collection: ArtifactCollection = await entry.runner.run(
                        phase_input, context
                    )
                    cumulative_collection = (
                        collection
                        if branch_previous is None
                        else ArtifactCollection(
                            branch_previous.artifacts + collection.artifacts
                        )
                    )
                    self.evaluate_phase_quality_gates(
                        entry=entry,
                        phase_collection=collection,
                        cumulative_collection=cumulative_collection,
                        context=context,
                        record=record,
                        phase_emitter=phase_emitter,
                    )
                    if self.config.execution.should_persist_artifacts(entry.phase_key):
                        for art in collection.artifacts:
                            await self.artifact_store.write_artifact(art)

                    await self.projection_coordinator.project_collection(
                        collection, batch_size=500
                    )
            except Exception as exc:
                logger.exception("Phase %s failed", phase_name)
                fail_time = datetime.now(UTC)
                duration_sec = (
                    (fail_time - record.started_at).total_seconds()
                    if record and record.started_at
                    else 0.0
                )
                if record is not None:
                    record.status = RunStatus.FAILED
                    record.completed_at = fail_time
                    record.notes["error"] = f"{type(exc).__name__}: {exc}"
                manifest.status = RunStatus.FAILED
                manifest.completed_at = fail_time
                report.status = RunStatus.FAILED
                report.completed_at = manifest.completed_at

                total_run_duration = (
                    (manifest.completed_at - report.started_at).total_seconds()
                    if report.started_at and manifest.completed_at
                    else duration_sec
                )

                phase_emitter.emit(
                    ComponentCompleted(
                        component_name=phase_name,
                        duration_seconds=duration_sec,
                        success=False,
                        error_message=str(exc),
                        phase=phase_name,
                        run_id=run_id,
                    )
                )
                phase_emitter.emit(
                    PhaseCompleted(
                        phase_name=phase_name,
                        duration_seconds=duration_sec,
                        artifact_count=0,
                        success=False,
                        error_message=str(exc),
                        phase=phase_name,
                        run_id=run_id,
                    )
                )
                phase_emitter.emit(
                    PhaseFailed(
                        phase_name=phase_name,
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                        duration_seconds=duration_sec,
                        phase=phase_name,
                        run_id=run_id,
                    )
                )
                self.event_emitter.emit(
                    RunFailed(
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                        duration_seconds=total_run_duration,
                        run_id=run_id,
                    )
                )
                self.event_emitter.flush()
                report.observer_telemetry = self.event_emitter.get_observer_telemetry()
                manifest.observer_telemetry = report.observer_telemetry
                if self.config.execution.persist_run_manifests:
                    self.manifest_store.write_manifest(manifest)
                raise

            produced_ids = [a.artifact_id for a in collection.artifacts]
            if record is not None:
                record.status = RunStatus.COMPLETED
                record.completed_at = datetime.now(UTC)
                record.artifact_ids = produced_ids
                record.output_artifact_ids = produced_ids
                record.config_fingerprint = cast(
                    str,
                    manifest.phase_config_fingerprints.get(entry.phase_key),
                )
                record.output_fingerprint = ManifestTracker.fingerprint_collection(
                    collection
                )

            duration_sec = (
                (record.completed_at - record.started_at).total_seconds()
                if record and record.started_at and record.completed_at
                else 0.0
            )

            phase_emitter.emit(
                ComponentCompleted(
                    component_name=phase_name,
                    duration_seconds=duration_sec,
                    success=True,
                    phase=phase_name,
                    run_id=run_id,
                )
            )
            phase_emitter.emit(
                PhaseCompleted(
                    phase_name=phase_name,
                    duration_seconds=duration_sec,
                    artifact_count=len(produced_ids),
                    success=True,
                    phase=phase_name,
                    run_id=run_id,
                )
            )

            if self.config.execution.persist_run_manifests:
                self.manifest_store.write_manifest(manifest)

            ManifestTracker.record_new_artifacts_in_report(
                report,
                collection.artifacts,
                phase_name_override=phase_name,
            )

            artifacts_by_key[entry.phase_key] = list(collection.artifacts)
            previous = cumulative_collection

        forward_artifacts: list[Any] = list(untagged_initial_artifacts)
        for topo_node in ordered_nodes:
            if topo_node.phase_key in artifacts_by_key:
                forward_artifacts.extend(artifacts_by_key[topo_node.phase_key])
        if not forward_artifacts and previous is not None:
            return previous
        return ArtifactCollection(forward_artifacts)
