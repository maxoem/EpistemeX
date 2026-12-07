"""Main pipeline orchestration facade (ISSUE-058).

Delegates dependency injection and component normalization to
:class:`~episteme_pipeline.runtime.pipeline_factory.PipelineFactory`,
declarative phase topology and quality gate binding to
:class:`~episteme_pipeline.runtime.workflow_dag.WorkflowDAG`, and artifact-native
execution, caching, hydration, and observability to
:class:`~episteme_pipeline.runtime.execution_engine.ArtifactExecutionEngine`.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from episteme_contracts.protocols.decision import DecisionEngine, ModalStrengthResolver
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.protocols.quality_gate import EpistemicQualityGate
from episteme_contracts.runs import (
    ArtifactReportEntry,
    ExecutionResult,
    RunReport,
)

from episteme_pipeline.artifacts.checkpoint_store import FileSystemCheckpointStore
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.events import (
    EventEmitter,
    NoOpEventEmitter,
    UsageTelemetryObserver,
)
from episteme_pipeline.projection.artifact_projector import ArtifactGraphProjector
from episteme_pipeline.protocols.artifact_store import ArtifactStoreProtocol
from episteme_pipeline.protocols.manifest_store import ManifestStoreProtocol
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.protocols.post_forward import PostForwardStage
from episteme_pipeline.protocols.refinement import (
    EpistemicDeficitDetector,
    HermeneuticRefinementCoordinator,
    ensure_deficit_detector,
    ensure_refinement_coordinator,
)
from episteme_pipeline.runtime.builder import PipelineBuilder
from episteme_pipeline.runtime.execution_engine import ArtifactExecutionEngine
from episteme_pipeline.runtime.manifest_tracker import (
    artifact_kind_str as _artifact_kind_str,
)
from episteme_pipeline.runtime.pipeline_factory import (
    SUPPORTED_TASKS,
    PipelineFactory,
)
from episteme_pipeline.runtime.ports import ModelPorts
from episteme_pipeline.runtime.quality_gates import build_default_quality_gates
from episteme_pipeline.runtime.workflow_dag import WorkflowDAG, WorkflowNode

_SUPPORTED_TASKS = SUPPORTED_TASKS
_PhaseEntry = WorkflowNode


class Pipeline:
    """High-level pipeline orchestrator facade.

    Coordinates :class:`PipelineFactory` (composition root), :class:`WorkflowDAG`
    (declarative phase topology and epistemic quality gates), and
    :class:`ArtifactExecutionEngine` (manifest fingerprinting, DAG cache reuse,
    artifact hydration, graph projection, and event lifecycle management).

    Parameters
    ----------
    phases : list of PhaseRunner, optional
        Ordered phase runners. Ignored when ``workflow`` is explicitly provided.
    config : PipelineConfig
        Top-level pipeline configuration.
    graph_reader : Any, optional
        Graph reader implementation.
    projection_graph : Any, optional
        Projection graph implementation.
    checkpoint_store : Any, optional
        Within-phase checkpoint store.
    event_emitter : EventEmitter or None, optional
        Domain event emitter.
    decision_engine : DecisionEngine or None, optional
        Optional System 1 decision engine.
    modal_resolver : ModalStrengthResolver or None, optional
        Optional modal strength resolver.
    quality_gates : Sequence of EpistemicQualityGate or None, optional
        Explicit inter-phase quality gates. When None and
        ``config.quality_gates.enabled`` is True, default quality gates are
        constructed via :func:`build_default_quality_gates`.
    workflow : WorkflowDAG or None, optional
        Pre-constructed declarative workflow DAG.
    engine : ArtifactExecutionEngine or None, optional
        Pre-constructed artifact execution engine.
    deficit_detector : EpistemicDeficitDetector or None, optional
        Optional top-down epistemic deficit detector used when constructing a
        default :class:`ClosedLoopRefinementCoordinator`.
    refinement_coordinator : HermeneuticRefinementCoordinator or None, optional
        Optional closed-loop hermeneutic refinement coordinator invoked after
        the forward workflow when ``config.refinement.max_refinement_cycles > 0``.
    """

    def __init__(
        self,
        *,
        phases: list[PhaseRunner[Any]] | None = None,
        config: PipelineConfig,
        llm: Any = None,
        graph_reader: Any = None,
        projection_graph: Any = None,
        checkpoint_store: Any = None,
        event_emitter: EventEmitter | None = None,
        decision_engine: DecisionEngine | None = None,
        modal_resolver: ModalStrengthResolver | None = None,
        quality_gates: Sequence[EpistemicQualityGate] | None = None,
        workflow: WorkflowDAG | None = None,
        engine: ArtifactExecutionEngine | None = None,
        deficit_detector: EpistemicDeficitDetector | None = None,
        refinement_coordinator: HermeneuticRefinementCoordinator | None = None,
        post_forward_stages: Sequence[PostForwardStage] = (),
        manifest_store: ManifestStoreProtocol | None = None,
        artifact_store: ArtifactStoreProtocol | None = None,
        usage_observer: UsageTelemetryObserver | None = None,
        extensions: dict[str, Any] | None = None,
    ) -> None:
        self.config = config
        self.extensions: dict[str, Any] = dict(extensions or {})
        self.graph_reader = graph_reader
        self.projection_graph = projection_graph
        if checkpoint_store is None:
            checkpoint_store = FileSystemCheckpointStore(
                Path(self.config.execution.artifacts_dir) / "_checkpoints"
            )
        self.checkpoint_store = checkpoint_store
        self.event_emitter: EventEmitter = event_emitter or NoOpEventEmitter()
        self.decision_engine = decision_engine
        self.modal_resolver = modal_resolver

        resolved_detector = ensure_deficit_detector(deficit_detector)
        resolved_coordinator = ensure_refinement_coordinator(refinement_coordinator)
        self.deficit_detector = resolved_detector

        resolved_gates: Sequence[EpistemicQualityGate] = (
            quality_gates
            if quality_gates is not None
            else build_default_quality_gates(config, decision_engine=decision_engine)
        )

        if workflow is not None:
            self.workflow = workflow
            self.phases = list(workflow.phases)
        else:
            resolved_phases = list(phases or [])
            self.phases = resolved_phases
            self.workflow = WorkflowDAG(
                phases=resolved_phases,
                quality_gates=resolved_gates,
            )

        if (
            engine is None
            and resolved_coordinator is None
            and config.refinement.max_refinement_cycles > 0
        ):
            from episteme_pipeline.runtime.pipeline_factory import PipelineFactory

            resolved_detector, resolved_coordinator = (
                PipelineFactory.build_standalone_refinement(
                    config=config,
                    decision_engine=self.decision_engine,
                    modal_resolver=self.modal_resolver,
                    detector=resolved_detector,
                    llm=llm,
                )
            )
            self.deficit_detector = resolved_detector

        self.engine = engine or ArtifactExecutionEngine(
            workflow=self.workflow,
            config=self.config,
            projection_graph=self.projection_graph,
            checkpoint_store=self.checkpoint_store,
            event_emitter=self.event_emitter,
            decision_engine=self.decision_engine,
            manifest_store=manifest_store,
            artifact_store=artifact_store,
            usage_observer=usage_observer,
            refinement_coordinator=resolved_coordinator,
            post_forward_stages=post_forward_stages,
            extensions=self.extensions,
        )

    def fingerprint(self) -> dict[str, Any]:
        """Return a deterministic fingerprint dictionary for the pipeline.

        Returns
        -------
        dict of str to Any
            JSON-serializable representation of the pipeline's workflow and engine.
        """
        return {
            "class": self.__class__.__name__,
            "workflow": self.workflow.fingerprint(),
            "engine": self.engine.fingerprint(),
        }

    @property
    def quality_gates(self) -> tuple[EpistemicQualityGate, ...]:
        """Return the epistemic quality gates attached to the workflow DAG."""
        return self.workflow.quality_gates

    @property
    def manifest_store(self) -> ManifestStoreProtocol:
        """Return the underlying run manifest store."""
        return self.engine.manifest_store

    @manifest_store.setter
    def manifest_store(self, value: ManifestStoreProtocol) -> None:
        self.engine.manifest_store = value

    @property
    def artifact_store(self) -> ArtifactStoreProtocol:
        """Return the underlying artifact store."""
        return self.engine.artifact_store

    @artifact_store.setter
    def artifact_store(self, value: ArtifactStoreProtocol) -> None:
        self.engine.artifact_store = value

    @property
    def projector(self) -> ArtifactGraphProjector:
        """Return the underlying artifact graph projector."""
        return self.engine.projector

    @projector.setter
    def projector(self, value: ArtifactGraphProjector) -> None:
        self.engine.projector = value

    @property
    def refinement_coordinator(
        self,
    ) -> HermeneuticRefinementCoordinator | None:
        """Return the configured closed-loop refinement coordinator."""
        return self.engine.refinement_coordinator

    @refinement_coordinator.setter
    def refinement_coordinator(
        self, value: HermeneuticRefinementCoordinator | None
    ) -> None:
        self.engine.refinement_coordinator = ensure_refinement_coordinator(value)

    @classmethod
    def builder(
        cls,
        *,
        config: PipelineConfig,
        models: ModelPorts,
    ) -> PipelineBuilder:
        """Create a fluent :class:`PipelineBuilder` bound to ``config`` and ``models``.

        Parameters
        ----------
        config : PipelineConfig
            Pipeline configuration.
        models : ModelPorts
            Foundational generative, embedding, and reranking model collaborators.

        Returns
        -------
        PipelineBuilder
            Fluent composition-root builder.
        """
        return PipelineBuilder(config=config, models=models)

    def phase_boundaries(self) -> list[tuple[int, str]]:
        """Return ``(ordinal, phase_name)`` boundaries for all workflow nodes.

        Returns
        -------
        list of tuple of (int, str)
            Ordered list of ``(ordinal, phase_name)`` pairs.
        """
        return self.workflow.phase_boundaries()

    async def run(
        self,
        input: PipelineInput,
        run_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> ExecutionResult:
        """Execute the pipeline with the given input using persisted-run semantics.

        Parameters
        ----------
        input : PipelineInput
            Pipeline input holding source documents, bib paths, and metadata.
        run_id : str or None, optional
            Explicit identifier for this execution run.
        parent_run_id : str or None, optional
            Optional identifier of parent run to fork or resume from.

        Returns
        -------
        ExecutionResult
            Execution result containing the run manifest and report.
        """
        return await self.engine.run(
            input=input, run_id=run_id, parent_run_id=parent_run_id
        )

    async def run_from_stage(
        self,
        stage_key: str,
        input: PipelineInput | None = None,
        run_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> ExecutionResult:
        """Execute or resume the pipeline starting from a canonical stage key.

        Parameters
        ----------
        stage_key : str
            Canonical stage machine key registered on the workflow DAG
            (e.g., ``'ingestion'``, ``'entity_discovery'``, ``'argument_mining'``).
        input : PipelineInput or None, optional
            The pipeline input. If None, input paths are recovered from the latest
            manifest.
        run_id : str or None, optional
            Explicit identifier for this execution run.
        parent_run_id : str or None, optional
            Optional identifier of parent run to fork or resume from.

        Returns
        -------
        ExecutionResult
            Execution result containing the run manifest and report.

        Raises
        ------
        ValueError
            If ``stage_key`` does not match any stage in ``self.workflow``.
        """
        return await self.engine.run_from_stage(
            stage_key=stage_key,
            input=input,
            run_id=run_id,
            parent_run_id=parent_run_id,
        )

    async def resume_from_run(
        self,
        run_id: str,
        input: PipelineInput,
        from_stage: str | None = None,
    ) -> ExecutionResult:
        """Resume pipeline execution from a prior run within observability context.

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
            Execution result containing the run manifest and report.
        """
        return await self.engine.resume_from_run(
            run_id=run_id, input=input, from_stage=from_stage
        )

    async def diff_artifacts(
        self, run_id: str, baseline_run_id: str
    ) -> dict[str, list[str]]:
        """Compare artifacts of ``run_id`` against ``baseline_run_id``."""
        return await self.engine.diff_artifacts(run_id, baseline_run_id)

    async def get_run_report(self, run_id: str) -> RunReport:
        """Assemble a :class:`RunReport` for ``run_id``."""
        return await self.engine.get_run_report(run_id)

    async def get_run_artifacts(
        self,
        run_id: str,
        *,
        phase_name: str | None = None,
        kind: str | None = None,
    ) -> list[ArtifactReportEntry]:
        """Retrieve all report-level artifact entries associated with a run."""
        return await self.engine.get_run_artifacts(
            run_id, phase_name=phase_name, kind=kind
        )


__all__ = [
    "_SUPPORTED_TASKS",
    "ArtifactExecutionEngine",
    "Pipeline",
    "PipelineFactory",
    "WorkflowDAG",
    "WorkflowNode",
    "_PhaseEntry",
    "_artifact_kind_str",
]
