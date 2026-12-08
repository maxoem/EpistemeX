"""Read-only JSON disk readers implementing ``RunManifestReader`` and ``ArtifactReader``.

Concrete filesystem adapters live strictly in ``episteme_eval.hydration.readers``
and are instantiated only at outer composition roots (e.g.,
:meth:`~episteme_eval.orchestration.EvaluationSuiteBuilder.from_json_dirs`) with
zero ``episteme-pipeline`` dependencies.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from episteme_contracts.artifact_payloads import (
    PAYLOAD_CLASS_BY_KIND,
    ReadOnlyArtifactEnvelope,
    ReadOnlyArtifactPayload,
)
from episteme_contracts.artifacts import (
    ArtifactEnvelope,
    ArtifactKind,
    ArtifactProvenance,
)
from episteme_contracts.evaluation import ConformalDecisionRecord
from episteme_contracts.runs import RunManifest
from pydantic import ValidationError


class SnapshotHydrationError(ValueError):
    """Raised when run manifests or artifacts are missing, corrupt, or inconsistent."""


class JsonRunManifestReader:
    """Read-only JSON disk reader implementing :class:`RunManifestReader`.

    Memoizes validated manifests by ``(mtime_ns, size)`` to avoid repeated disk
    parsing across evaluations without mutating or creating directories.

    Parameters
    ----------
    runs_dir : str or Path
        Directory containing ``{run_id}.json`` run manifest files.
    """

    def __init__(self, runs_dir: str | Path) -> None:
        """Initialize the read-only JSON run manifest reader."""
        self.runs_dir = Path(runs_dir)
        self._cache: dict[Path, tuple[tuple[int, int], RunManifest]] = {}

    def _load(self, path: Path) -> RunManifest | None:
        """Load and validate a manifest file using an ``(mtime_ns, size)`` cache."""
        try:
            stat = path.stat()
        except OSError:
            self._cache.pop(path, None)
            return None
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self._cache.get(path)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        try:
            manifest = RunManifest.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError) as exc:
            raise SnapshotHydrationError(
                f"Failed to parse RunManifest at '{path}': {exc}"
            ) from exc
        self._cache[path] = (stamp, manifest)
        return manifest

    def read_manifest(self, run_id: str) -> RunManifest | None:
        """Load the run manifest for ``run_id``, or ``None`` if not found.

        Parameters
        ----------
        run_id : str
            Unique pipeline run identifier.

        Returns
        -------
        RunManifest or None
            Hydrated run manifest, or ``None`` when absent.
        """
        return self._load(self.runs_dir / f"{run_id}.json")

    def list_manifests(self) -> list[RunManifest]:
        """List all persisted run manifests under ``runs_dir``.

        Returns
        -------
        list of RunManifest
            Available run manifests ordered by filename.
        """
        if not self.runs_dir.exists():
            return []
        manifests: list[RunManifest] = []
        for path in sorted(self.runs_dir.glob("*.json")):
            if path.name.endswith(".tmp"):
                continue
            manifest = self._load(path)
            if manifest is not None:
                manifests.append(manifest)
        return manifests


class JsonArtifactReader:
    """Read-only JSON disk reader implementing :class:`ArtifactReader`.

    Parses envelopes via ``PAYLOAD_CLASS_BY_KIND[ArtifactKind(raw["kind"])]``
    rather than untagged union validation so structurally overlapping payload
    schemas (such as ``LocalRelationPayload`` vs. ``GlobalRelationPayload``)
    never collide.

    Parameters
    ----------
    artifacts_dir : str or Path
        Root directory containing ``{run_id}/{artifact_id}.json`` artifact files
        and optional ``{run_id}/conformal_decisions.jsonl`` logs.
    """

    def __init__(self, artifacts_dir: str | Path) -> None:
        """Initialize the read-only JSON artifact envelope reader."""
        self.artifacts_dir = Path(artifacts_dir)
        self._path_index: dict[str, Path] = {}

    @staticmethod
    def _load_envelope(path: Path) -> ReadOnlyArtifactEnvelope:
        """Parse and validate a single artifact envelope JSON file by ``kind``."""
        try:
            raw: Any = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SnapshotHydrationError(
                f"Malformed artifact JSON at '{path}': {exc}"
            ) from exc
        if not isinstance(raw, dict):
            raise SnapshotHydrationError(
                f"Expected JSON object in artifact file '{path}', got {type(raw).__name__}"
            )

        raw_kind = raw.get("kind")
        try:
            kind = ArtifactKind(raw_kind)
        except ValueError as exc:
            raise SnapshotHydrationError(
                f"Unknown artifact kind {raw_kind!r} in '{path}'"
            ) from exc

        payload_cls = PAYLOAD_CLASS_BY_KIND.get(kind)
        if payload_cls is None:
            raise SnapshotHydrationError(
                f"No payload schema registered for kind {kind.value!r} in '{path}'"
            )

        raw_payload = raw.get("payload")
        if not isinstance(raw_payload, dict):
            raise SnapshotHydrationError(
                f"Expected object payload for artifact '{path}' ({kind.value})"
            )

        try:
            typed_payload: ReadOnlyArtifactPayload = payload_cls.model_validate(
                raw_payload
            )  # type: ignore[assignment]
            raw_prov = raw.get("provenance")
            provenance = (
                ArtifactProvenance.model_validate(raw_prov)
                if raw_prov is not None
                else ArtifactProvenance()
            )
            envelope_kwargs: dict[str, Any] = {
                "artifact_id": raw["artifact_id"],
                "identity_key": raw.get("identity_key"),
                "kind": kind,
                "run_id": raw["run_id"],
                "phase_name": raw["phase_name"],
                "method": raw["method"],
                "method_version": raw.get("method_version", "v1"),
                "config_fingerprint": raw.get("config_fingerprint"),
                "dependency_fingerprint": raw.get("dependency_fingerprint"),
                "provenance": provenance,
                "payload": typed_payload,
                "metadata": raw.get("metadata") or {},
            }
            if raw.get("created_at") is not None:
                envelope_kwargs["created_at"] = raw["created_at"]
            return ArtifactEnvelope[ReadOnlyArtifactPayload].model_validate(
                envelope_kwargs
            )
        except (KeyError, ValidationError, ValueError) as exc:
            raise SnapshotHydrationError(
                f"Failed to validate artifact envelope '{path}' ({kind.value}): {exc}"
            ) from exc

    async def get_artifact(self, artifact_id: str) -> ReadOnlyArtifactEnvelope | None:
        """Retrieve a single artifact envelope by ``artifact_id``.

        Parameters
        ----------
        artifact_id : str
            Unique artifact identifier.

        Returns
        -------
        ReadOnlyArtifactEnvelope or None
            Validated artifact envelope if present, else ``None``.
        """
        cached = self._path_index.get(artifact_id)
        if cached is not None and cached.exists():
            return self._load_envelope(cached)

        if not self.artifacts_dir.exists():
            return None

        for run_dir in sorted(self.artifacts_dir.iterdir()):
            if not run_dir.is_dir():
                continue
            candidate = run_dir / f"{artifact_id}.json"
            if candidate.exists():
                self._path_index[artifact_id] = candidate
                return self._load_envelope(candidate)
        return None

    async def list_run_artifacts(self, run_id: str) -> list[ReadOnlyArtifactEnvelope]:
        """List all persisted artifact envelopes for ``run_id``.

        Parameters
        ----------
        run_id : str
            Target pipeline run identifier.

        Returns
        -------
        list of ReadOnlyArtifactEnvelope
            Validated artifact envelopes ordered by filename.
        """
        run_dir = self.artifacts_dir / run_id
        if not run_dir.exists() or not run_dir.is_dir():
            return []

        envelopes: list[ReadOnlyArtifactEnvelope] = []
        for path in sorted(run_dir.glob("*.json")):
            if path.name.endswith(".tmp"):
                continue
            envelope = self._load_envelope(path)
            self._path_index[envelope.artifact_id] = path
            envelopes.append(envelope)
        return envelopes

    async def list_conformal_decisions(
        self, run_id: str
    ) -> list[ConformalDecisionRecord]:
        """Load persisted per-item conformal triage records for ``run_id``.

        Parameters
        ----------
        run_id : str
            Target pipeline run identifier.

        Returns
        -------
        list of ConformalDecisionRecord
            Persisted conformal decision records from ``conformal_decisions.jsonl``.
        """
        path = self.artifacts_dir / run_id / "conformal_decisions.jsonl"
        if not path.exists():
            return []
        records: list[ConformalDecisionRecord] = []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    continue
                records.append(ConformalDecisionRecord.model_validate_json(stripped))
        except (OSError, ValidationError, ValueError) as exc:
            raise SnapshotHydrationError(
                f"Failed to parse conformal decisions at '{path}': {exc}"
            ) from exc
        return records


__all__ = [
    "JsonArtifactReader",
    "JsonRunManifestReader",
    "SnapshotHydrationError",
]
