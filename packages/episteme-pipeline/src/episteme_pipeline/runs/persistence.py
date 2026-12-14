"""Minimal run manifest persistence helpers."""

from __future__ import annotations

import json
from pathlib import Path

from episteme_contracts.runs import RunManifest, RunStatus


class JsonRunManifestStore:
    """One JSON file per run under ``root_dir``.

    Reads are memoised on (path, mtime_ns, size) because ``latest_manifest`` is
    called several times per run and each call otherwise re-reads and
    re-validates every manifest on disk (O-16). A manifest rewritten in place
    invalidates its own entry.
    """

    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir)
        # Create runs directory eagerly so code that expects its presence
        # (and tests that assert it) behaves deterministically.
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self._cache: dict[Path, tuple[tuple[int, int], RunManifest]] = {}

    def _load(self, path: Path) -> RunManifest | None:
        try:
            stat = path.stat()
        except OSError:
            self._cache.pop(path, None)
            return None
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self._cache.get(path)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        manifest = RunManifest.model_validate_json(path.read_text(encoding="utf-8"))
        self._cache[path] = (stamp, manifest)
        return manifest

    def write_manifest(self, manifest: RunManifest) -> Path:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        path = self.root_dir / f"{manifest.run_id}.json"
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(manifest.model_dump(mode="json"), indent=2),
            encoding="utf-8",
        )
        tmp.replace(path)
        self._cache.pop(path, None)
        return path

    def read_manifest(self, run_id: str) -> RunManifest | None:
        return self._load(self.root_dir / f"{run_id}.json")

    def list_manifests(self) -> list[RunManifest]:
        manifests: list[RunManifest] = []
        for path in sorted(self.root_dir.glob("*.json")):
            manifest = self._load(path)
            if manifest is not None:
                manifests.append(manifest)
        return manifests

    def latest_manifest(self, *, only_completed: bool = True) -> RunManifest | None:
        """The most recent run, by default the most recent **completed** one.

        A crashed run leaves a ``RUNNING`` manifest on disk that is newer than
        the last good one. Returning it made it the next run's reuse parent, so
        the next run copied phase records from a run that never finished and
        hydrated from its partial artifacts (O-04). Pass
        ``only_completed=False`` to inspect the true latest, crashes included.
        """
        manifests = self.list_manifests()
        if only_completed:
            manifests = [m for m in manifests if m.status == RunStatus.COMPLETED]
        if not manifests:
            return None
        manifests.sort(key=lambda manifest: manifest.created_at)
        return manifests[-1]


class InMemoryRunManifestStore:
    """In-memory :class:`ManifestStoreProtocol` implementation for unit tests and ephemeral runs."""

    def __init__(self) -> None:
        self._manifests: dict[str, RunManifest] = {}

    def write_manifest(self, manifest: RunManifest) -> str:
        """Persist a deep copy of ``manifest`` in memory keyed by ``run_id``.

        Parameters
        ----------
        manifest : RunManifest
            Run manifest to store.

        Returns
        -------
        str
            Stored ``run_id``.
        """
        self._manifests[manifest.run_id] = manifest.model_copy(deep=True)
        return manifest.run_id

    def read_manifest(self, run_id: str) -> RunManifest | None:
        """Return a copy of the stored manifest for ``run_id``, if present."""
        found = self._manifests.get(run_id)
        return found.model_copy(deep=True) if found is not None else None

    def list_manifests(self) -> list[RunManifest]:
        """Return copies of all stored run manifests ordered by ``run_id``."""
        return [
            self._manifests[rid].model_copy(deep=True)
            for rid in sorted(self._manifests)
        ]

    def latest_manifest(self, *, only_completed: bool = True) -> RunManifest | None:
        """Return the most recent stored manifest, optionally restricted to completed runs."""
        manifests = self.list_manifests()
        if only_completed:
            manifests = [m for m in manifests if m.status == RunStatus.COMPLETED]
        if not manifests:
            return None
        manifests.sort(key=lambda manifest: manifest.created_at)
        return manifests[-1]


__all__ = ["InMemoryRunManifestStore", "JsonRunManifestStore"]
