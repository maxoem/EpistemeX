"""Protocol port for run manifest persistence stores."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from episteme_contracts.protocols.evaluation import RunManifestReader
from episteme_contracts.runs import RunManifest


@runtime_checkable
class ManifestStoreProtocol(RunManifestReader, Protocol):
    """Durable read/write port for :class:`RunManifest` persistence."""

    def write_manifest(self, manifest: RunManifest) -> Any:
        """Persist or update ``manifest`` in the store.

        Parameters
        ----------
        manifest : RunManifest
            Run manifest to persist.

        Returns
        -------
        Any
            Implementation-defined persistence handle or path.
        """
        ...

    def latest_manifest(self, *, only_completed: bool = True) -> RunManifest | None:
        """Return the most recent run manifest.

        Parameters
        ----------
        only_completed : bool, default True
            When ``True``, restrict selection to completed runs.

        Returns
        -------
        RunManifest or None
            Latest matching run manifest, or ``None`` if none exist.
        """
        ...


__all__ = ["ManifestStoreProtocol"]
