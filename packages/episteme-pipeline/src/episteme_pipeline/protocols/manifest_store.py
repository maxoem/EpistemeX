"""Protocol port for run manifest persistence stores."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from episteme_contracts.events import ValidationViolationDetected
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

    def write_validation_violations(
        self, run_id: str, violations: Sequence[ValidationViolationDetected]
    ) -> Any:
        """Persist ``ValidationViolationDetected`` records for ``run_id``.

        Parameters
        ----------
        run_id : str
            Run identifier owning the validation records.
        violations : Sequence of ValidationViolationDetected
            Violations emitted during graph validation.

        Returns
        -------
        Any
            Implementation-defined persistence handle or path.
        """
        ...

    def read_validation_violations(
        self, run_id: str
    ) -> list[ValidationViolationDetected]:
        """Load persisted ``ValidationViolationDetected`` records for ``run_id``.

        Parameters
        ----------
        run_id : str
            Target run identifier.

        Returns
        -------
        list of ValidationViolationDetected
            Persisted violation records for ``run_id``.
        """
        ...


__all__ = ["ManifestStoreProtocol"]
