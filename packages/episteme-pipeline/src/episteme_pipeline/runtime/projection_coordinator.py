"""Graph projection coordination service for artifact collections and overlays."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from episteme_pipeline.artifacts.execution import ArtifactCollection

if TYPE_CHECKING:
    from episteme_pipeline.config import PipelineConfig
    from episteme_pipeline.projection.artifact_projector import ArtifactGraphProjector


class ProjectionCoordinator:
    """Single-responsibility service dispatching batched artifact graph projections.

    Parameters
    ----------
    config : PipelineConfig
        Pipeline configuration controlling ``project_artifacts_to_graph``.
    projector : ArtifactGraphProjector
        Graph projector converting artifact collections into Neo4j/in-memory writes.
    """

    def __init__(
        self,
        *,
        config: PipelineConfig,
        projector: ArtifactGraphProjector,
    ) -> None:
        self.config = config
        self.projector = projector

    async def project_collection(
        self,
        collection: ArtifactCollection | None,
        *,
        batch_size: int = 500,
    ) -> None:
        """Project ``collection`` into the projection graph when enabled.

        Parameters
        ----------
        collection : ArtifactCollection or None
            Artifact collection to project.
        batch_size : int, default 500
            Maximum Cypher/store batch size per write.
        """
        if (
            not self.config.execution.project_artifacts_to_graph
            or collection is None
            or not collection.artifacts
        ):
            return
        await self.projector.project_collection(collection, batch_size=batch_size)

    async def project_latest_overlays(
        self,
        artifacts: Iterable[Any],
        *,
        exclude_ids: set[str] | None = None,
        batch_size: int = 500,
    ) -> None:
        """Project latest-by-identity overlays from post-forward delta artifacts.

        Parameters
        ----------
        artifacts : Iterable of Any
            Artifact envelopes from which ``latest_by_identity`` overlays are resolved.
        exclude_ids : set of str or None, optional
            Optional set of upstream ``artifact_id`` values to skip (so only new
            post-forward delta overlays are projected).
        batch_size : int, default 500
            Maximum batch size per projection write.
        """
        if not self.config.execution.project_artifacts_to_graph:
            return
        collection = ArtifactCollection(list(artifacts))
        if exclude_ids is None:
            latest = list(collection.latest_by_identity.values())
        else:
            latest = [
                art
                for art in collection.latest_by_identity.values()
                if art.artifact_id not in exclude_ids
            ]
        if latest:
            await self.projector.project_collection(
                ArtifactCollection(latest), batch_size=batch_size
            )
