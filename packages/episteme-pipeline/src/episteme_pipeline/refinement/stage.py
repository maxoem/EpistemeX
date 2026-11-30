"""Post-forward stage adapter wrapping closed-loop hermeneutic refinement."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from episteme_contracts.fingerprint import find_components

from episteme_pipeline.protocols.refinement import (
    HermeneuticRefinementCoordinator,
    ensure_refinement_coordinator,
)
from episteme_pipeline.runs.fingerprints import (
    fingerprint_method,
    fingerprint_phase_config,
)

if TYPE_CHECKING:
    from episteme_pipeline.artifacts.execution import (
        ArtifactCollection,
        ArtifactExecutionContext,
    )
    from episteme_pipeline.config import PipelineConfig


class ClosedLoopRefinementStage:
    """Adapter exposing :class:`HermeneuticRefinementCoordinator` as a ``PostForwardStage``.

    Parameters
    ----------
    coordinator : HermeneuticRefinementCoordinator
        Configured closed-loop refinement coordinator.
    config : PipelineConfig
        Pipeline configuration providing ``config.refinement``.
    """

    stage_key: str = "refinement"
    phase_display_name: str = "Hermeneutic Refinement"

    def __init__(
        self,
        coordinator: HermeneuticRefinementCoordinator,
        *,
        config: PipelineConfig,
    ) -> None:
        validated = ensure_refinement_coordinator(coordinator)
        if validated is None:
            raise ValueError(
                "ClosedLoopRefinementStage requires a non-None coordinator."
            )
        self.coordinator: HermeneuticRefinementCoordinator = validated
        self.config = config

    def is_enabled(self, config: PipelineConfig) -> bool:
        """Return ``True`` when closed-loop refinement cycles are enabled.

        Parameters
        ----------
        config : PipelineConfig
            Active pipeline configuration.

        Returns
        -------
        bool
            ``True`` if ``config.refinement.max_refinement_cycles > 0``.
        """
        return config.refinement.max_refinement_cycles > 0

    def config_fingerprint(self, config: PipelineConfig) -> str | None:
        """Return deterministic fingerprint of ``config.refinement``.

        Parameters
        ----------
        config : PipelineConfig
            Active pipeline configuration.

        Returns
        -------
        str or None
            SHA-256 fingerprint of ``config.refinement``.
        """
        return fingerprint_phase_config(config.refinement)

    def fingerprint(self) -> Any:
        """Return deterministic fingerprint of the wrapped refinement coordinator.

        Returns
        -------
        Any
            JSON-serializable fingerprint payload including ``max_refinement_cycles``.
        """
        return {
            "max_refinement_cycles": self.config.refinement.max_refinement_cycles,
            "coordinator": self.coordinator.fingerprint(),
        }

    def method_fingerprints(self) -> dict[str, str]:
        """Return component and coordinator method fingerprints under ``refinement``.

        Returns
        -------
        dict of str to str
            Mapping of dotted ``refinement.*`` keys to SHA-256 method hashes.
        """
        fps: dict[str, str] = {}
        for comp_name, comp_obj in find_components(self.coordinator).items():
            fp = fingerprint_method(comp_obj)
            if fp:
                fps[f"refinement.{comp_name}"] = fp
        coord_fp = fingerprint_method(self.coordinator)
        if coord_fp:
            fps["refinement"] = coord_fp
        return fps

    async def run(
        self,
        collection: ArtifactCollection,
        context: ArtifactExecutionContext,
    ) -> ArtifactCollection:
        """Execute bounded hermeneutic refinement over ``collection``.

        Parameters
        ----------
        collection : ArtifactCollection
            Cumulative artifact collection from forward DAG execution.
        context : ArtifactExecutionContext
            Execution context carrying manifest, input, and prior lineage.

        Returns
        -------
        ArtifactCollection
            Refined artifact collection including emitted delta artifacts.
        """
        return await self.coordinator.refine(
            collection,
            context,
            config=self.config.refinement,
        )
