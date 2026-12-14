"""Port for launching and cancelling pipeline execution."""

from __future__ import annotations

from typing import Any, Protocol

from episteme_studio.runtime.broker import EventBroker
from episteme_studio.runtime.registry import RunHandle


class PipelineExecutionPort(Protocol):
    """Manage a Studio pipeline run and its telemetry."""

    @property
    def broker(self) -> EventBroker:
        """Return the event broker used for the execution lifecycle."""
        ...

    def start_run(
        self,
        run_id: str | None = None,
        config_dict: dict[str, Any] | None = None,
        source_paths: list[str] | None = None,
        bib_paths: list[str] | None = None,
        metadata: dict[str, str] | None = None,
        structural_anchor: Any | None = None,
        demo_mode: bool = False,
        worker_target: Any = None,
        parent_run_id: str | None = None,
    ) -> RunHandle:
        """Launch a pipeline execution in a dedicated spawned subprocess."""
        ...

    async def cancel(self, run_id: str) -> RunHandle:
        """Cancel an in-flight run by terminating its subprocess."""
        ...
