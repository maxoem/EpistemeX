"""Protocol and normalization helpers for pluggable post-forward workflow stages."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from episteme_contracts.fingerprint import Fingerprintable

if TYPE_CHECKING:
    from episteme_pipeline.artifacts.execution import (
        ArtifactCollection,
        ArtifactExecutionContext,
    )
    from episteme_pipeline.config import PipelineConfig


@runtime_checkable
class PostForwardStage(Fingerprintable, Protocol):
    """Uniform stage contract for post-forward transformations over ``ArtifactCollection``.

    Replaces bespoke post-forward stage branches inside
    :class:`~episteme_pipeline.runtime.execution_engine.ArtifactExecutionEngine`
    so closed-loop refinement, formal verification, empirical operationalization,
    and custom post-forward stages share identical lineage hashing, caching,
    hydration, persistence, and projection guarantees.
    """

    @property
    def stage_key(self) -> str:
        """Return unique manifest key identifying this stage (e.g., ``'refinement'``).

        Returns
        -------
        str
            Unique machine identifier for manifest lineage and reuse lookups.
        """
        ...

    def is_enabled(self, config: PipelineConfig) -> bool:
        """Return whether this stage is active under ``config``.

        Parameters
        ----------
        config : PipelineConfig
            Active pipeline configuration.

        Returns
        -------
        bool
            ``True`` when the stage should execute and contribute to lineage hashes.
        """
        ...

    def config_fingerprint(self, config: PipelineConfig) -> str | None:
        """Return deterministic hash of the config section(s) governing this stage.

        Parameters
        ----------
        config : PipelineConfig
            Active pipeline configuration.

        Returns
        -------
        str or None
            Deterministic configuration fingerprint, or ``None`` if the stage has
            no governing configuration section.
        """
        ...

    async def run(
        self,
        collection: ArtifactCollection,
        context: ArtifactExecutionContext,
    ) -> ArtifactCollection:
        """Execute post-forward logic on ``collection`` and return updated artifacts.

        Parameters
        ----------
        collection : ArtifactCollection
            Cumulative artifact collection produced by upstream stages.
        context : ArtifactExecutionContext
            Stage execution context with run manifest, lineage hash, and prior lineage.

        Returns
        -------
        ArtifactCollection
            Updated artifact collection including any delta artifacts emitted.
        """
        ...


@runtime_checkable
class PostForwardMethodProvider(Protocol):
    """Optional protocol for stages exposing custom component method fingerprints."""

    def method_fingerprints(self) -> dict[str, str]:
        """Return component method fingerprints keyed under this stage's prefix.

        Returns
        -------
        dict of str to str
            Mapping of dotted component keys to SHA-256 method hashes.
        """
        ...


def ensure_post_forward_stage(stage: Any) -> PostForwardStage:
    """Validate and return a candidate :class:`PostForwardStage` implementation.

    Parameters
    ----------
    stage : Any
        Object expected to conform to :class:`PostForwardStage`.

    Returns
    -------
    PostForwardStage
        Validated post-forward stage instance.

    Raises
    ------
    TypeError
        If ``stage`` does not satisfy the :class:`PostForwardStage` protocol.
    """
    if isinstance(stage, PostForwardStage):
        return stage
    raise TypeError(
        f"{type(stage).__name__} does not satisfy the PostForwardStage protocol: "
        "it must define 'stage_key', 'is_enabled', 'config_fingerprint', 'run', and 'fingerprint'."
    )


def ensure_post_forward_stages(
    stages: Iterable[Any] | None,
) -> tuple[PostForwardStage, ...]:
    """Validate and normalize an optional sequence of post-forward stages.

    Parameters
    ----------
    stages : Iterable of Any or None
        Candidate post-forward stage objects.

    Returns
    -------
    tuple of PostForwardStage
        Validated stages in execution order.
    """
    if stages is None:
        return ()
    return tuple(ensure_post_forward_stage(stage) for stage in stages)
