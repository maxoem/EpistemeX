"""Fluent composition-root builder using typed port bundles (ISSUE-118)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from episteme_pipeline.runtime.ports import (
    ArgumentMiningPorts,
    DecisionPorts,
    ExtractionPorts,
    ModelPorts,
    RefinementPorts,
    StoragePorts,
)

if TYPE_CHECKING:
    from episteme_pipeline.config import PipelineConfig
    from episteme_pipeline.pipeline import Pipeline
    from episteme_pipeline.protocols.phase_runner import PhaseRunner
    from episteme_pipeline.protocols.post_forward import PostForwardStage


class PipelineBuilder:
    """Fluent composition-root builder replacing the 23-parameter ``Pipeline.for_task``.

    Groups optional subsystem overrides into typed frozen port bundles while
    keeping mandatory configuration and primary model collaborators explicit.

    Parameters
    ----------
    config : PipelineConfig
        Pipeline configuration.
    models : ModelPorts
        Foundational generative, embedding, and reranking model collaborators.
    """

    def __init__(self, *, config: PipelineConfig, models: ModelPorts) -> None:
        self._config = config
        self._models = models
        self._extraction = ExtractionPorts()
        self._argument_mining = ArgumentMiningPorts()
        self._decision = DecisionPorts()
        self._refinement = RefinementPorts()
        self._storage = StoragePorts()
        self._dag_stages: list[PhaseRunner[Any]] = []
        self._post_forward_stages: list[PostForwardStage] = []
        self._extensions: dict[str, Any] = {}
        self._until_stage: str | None = None

    def until_stage(self, stage_key: str | None) -> PipelineBuilder:
        """Truncate the canonical forward workflow after ``stage_key``.

        Parameters
        ----------
        stage_key : str or None
            Canonical stage machine key (e.g., ``"entity_maturation"``,
            ``"cross_doc_fusion"``) after which forward stages are omitted, or
            ``None`` to retain all stages.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._until_stage = stage_key
        return self

    def with_extraction(self, ports: ExtractionPorts) -> PipelineBuilder:
        """Bind Phase 2/3 entity discovery, linking, and working-memory overrides.

        Parameters
        ----------
        ports : ExtractionPorts
            Entity extraction and linking overrides.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._extraction = ports
        return self

    def with_argument_mining(self, ports: ArgumentMiningPorts) -> PipelineBuilder:
        """Bind Phase 4 ACC/ARC and modal strength overrides.

        Parameters
        ----------
        ports : ArgumentMiningPorts
            Argument classification and modal strength resolver overrides.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._argument_mining = ports
        return self

    def with_decision(self, ports: DecisionPorts) -> PipelineBuilder:
        """Bind System-1 ``DecisionEngine`` and quality-gate overrides.

        Parameters
        ----------
        ports : DecisionPorts
            Decision engine and quality gate overrides.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._decision = ports
        return self

    def with_refinement(self, ports: RefinementPorts) -> PipelineBuilder:
        """Bind closed-loop refinement collaborator overrides.

        Parameters
        ----------
        ports : RefinementPorts
            Refinement coordinator and deficit detector overrides.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._refinement = ports
        return self

    def with_dag_stages(self, stages: Sequence[PhaseRunner[Any]]) -> PipelineBuilder:
        """Append acyclic ``PhaseRunner`` stages to the forward ``WorkflowDAG``.

        Stages registered here are topologically ordered by ``reads_kinds`` and
        ``writes_kinds`` alongside the core forward phases.

        Parameters
        ----------
        stages : Sequence of PhaseRunner
            Ordered acyclic phase runners to append to the forward DAG.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._dag_stages = list(stages)
        return self

    def with_post_forward_stages(
        self, stages: Sequence[PostForwardStage]
    ) -> PipelineBuilder:
        """Register ordered ``PostForwardStage`` plugins executed after the forward DAG.

        Parameters
        ----------
        stages : Sequence of PostForwardStage
            Ordered post-forward stages executed by ``PostForwardRunner``.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._post_forward_stages = list(stages)
        return self

    def with_storage(self, ports: StoragePorts) -> PipelineBuilder:
        """Bind graph persistence, checkpointing, and observability ports.

        Parameters
        ----------
        ports : StoragePorts
            Storage, projection, checkpoint, and telemetry ports.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._storage = ports
        return self

    def with_extension(self, key: str, bundle: Any) -> PipelineBuilder:
        """Register an optional capability bundle (e.g., ``'verification'`` ports).

        Parameters
        ----------
        key : str
            Unique extension slot identifier.
        bundle : Any
            Extension port bundle instance.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._extensions[key] = bundle
        return self

    def build(self, *, task: str = "knowledge_graph") -> Pipeline:
        """Construct and wire a complete :class:`Pipeline` via :class:`PipelineFactory`.

        Parameters
        ----------
        task : str, default "knowledge_graph"
            Workflow task identifier.

        Returns
        -------
        Pipeline
            Fully wired pipeline orchestrator.
        """
        from episteme_pipeline.pipeline import Pipeline
        from episteme_pipeline.runtime.pipeline_factory import PipelineFactory

        return PipelineFactory.from_bundles(
            pipeline_cls=Pipeline,
            task=task,
            config=self._config,
            models=self._models,
            extraction=self._extraction,
            argument_mining=self._argument_mining,
            decision=self._decision,
            refinement=self._refinement,
            storage=self._storage,
            dag_stages=tuple(self._dag_stages),
            post_forward_stages=tuple(self._post_forward_stages),
            extensions=dict(self._extensions),
            until_stage=self._until_stage,
        )
