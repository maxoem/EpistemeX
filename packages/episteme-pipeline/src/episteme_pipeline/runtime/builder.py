"""Fluent composition-root builder using typed port bundles (ISSUE-118)."""

from __future__ import annotations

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
        self._extensions: dict[str, Any] = {}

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
        """Bind closed-loop refinement and custom post-forward stage overrides.

        Parameters
        ----------
        ports : RefinementPorts
            Refinement coordinator, deficit detector, and workflow extension overrides.

        Returns
        -------
        PipelineBuilder
            This builder instance for fluent chaining.
        """
        self._refinement = ports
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
            extensions=dict(self._extensions),
        )
