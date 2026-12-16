"""File-backed content-addressed ontology revision registry adapter."""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.schema import (
    SchemaConfig,
    SchemaRevision,
    compute_revision_id,
    compute_schema_fingerprint,
)

logger = logging.getLogger(__name__)


def _sanitize_segment(value: str) -> str:
    """Validate that a revision or schema name is a safe single path segment."""
    cleaned = value.strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValueError(f"Invalid ontology identifier: {value!r}")
    return cleaned


def _write_json_atomic(path: Path, payload: str) -> None:
    """Write ``payload`` to ``path`` atomically via temp file + ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(".tmp")
    try:
        temp_path.write_text(payload, encoding="utf-8")
        os.replace(temp_path, path)
    except Exception:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise


class FileOntologyRegistry:
    """Content-addressed file store for immutable ``SchemaRevision`` snapshots.

    Stores revision snapshots under ``<root_dir>/revisions/<revision_id>.json``
    and named stream head pointers under ``<root_dir>/heads/<schema_name>.json``.

    Parameters
    ----------
    root_dir : Path or str or None, optional
        Base directory for ontology storage. Defaults to ``.episteme/ontology``.
    """

    def __init__(self, root_dir: Path | str | None = None) -> None:
        self.root_dir = (
            Path(root_dir) if root_dir is not None else Path(".episteme/ontology")
        )
        self.revisions_dir = self.root_dir / "revisions"
        self.heads_dir = self.root_dir / "heads"

    def _head_path(self, schema_name: str) -> Path:
        return self.heads_dir / f"{_sanitize_segment(schema_name)}.json"

    def _revision_path(self, revision_id: str) -> Path:
        return self.revisions_dir / f"{_sanitize_segment(revision_id)}.json"

    def _read_head_doc(self, schema_name: str) -> dict[str, Any] | None:
        head_path = self._head_path(schema_name)
        if not head_path.is_file():
            return None
        try:
            data = json.loads(head_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to read ontology head %s: %s", head_path, exc)
        return None

    async def get_head(self, schema_name: str = "default") -> SchemaRevision | None:
        """Return the active head revision for ``schema_name``, if initialized."""
        head_doc = self._read_head_doc(schema_name)
        if not head_doc:
            return None
        head_id = head_doc.get("head_revision_id")
        if not isinstance(head_id, str) or not head_id:
            return None
        return await self.get_revision(head_id)

    async def get_revision(self, revision_id: str) -> SchemaRevision | None:
        """Fetch an immutable schema revision snapshot by its identifier."""
        try:
            rev_path = self._revision_path(revision_id)
        except ValueError:
            return None
        if not rev_path.is_file():
            return None
        try:
            return SchemaRevision.model_validate_json(
                rev_path.read_text(encoding="utf-8")
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to deserialize revision %s: %s", rev_path, exc)
            return None

    async def list_revisions(
        self, schema_name: str = "default"
    ) -> list[SchemaRevision]:
        """List all revisions for ``schema_name`` in chronological order."""
        head_doc = self._read_head_doc(schema_name)
        if not head_doc:
            return []
        history = head_doc.get("history", [])
        revisions: list[SchemaRevision] = []
        for rev_id in history:
            if isinstance(rev_id, str):
                rev = await self.get_revision(rev_id)
                if rev is not None:
                    revisions.append(rev)
        return revisions

    async def commit_revision(
        self,
        schema: SchemaConfig,
        *,
        schema_name: str = "default",
        message: str = "",
        source: Literal["studio", "cli", "sdk", "reset"] = "studio",
        parent_revision_id: str | None = None,
    ) -> SchemaRevision:
        """Persist a new immutable schema revision and advance the stream head."""
        head_doc = self._read_head_doc(schema_name) or {}
        history: list[str] = [
            str(item) for item in head_doc.get("history", []) if isinstance(item, str)
        ]
        head_rev = await self.get_head(schema_name)

        schema_fp = compute_schema_fingerprint(schema)
        if (
            head_rev is not None
            and compute_schema_fingerprint(head_rev.schema_config) == schema_fp
        ):
            return head_rev

        resolved_parent = (
            parent_revision_id
            if parent_revision_id is not None
            else (head_rev.revision_id if head_rev is not None else None)
        )

        candidate_id = compute_revision_id(schema)
        rev_id = candidate_id
        if self._revision_path(rev_id).exists():
            # Preserve immutability of existing snapshot files when revisiting
            # a previously seen schema state (e.g. non-destructive rollback).
            rev_id = stable_fingerprint(
                {
                    "schema_fingerprint": schema_fp,
                    "parent_revision_id": resolved_parent,
                    "seq": len(history),
                }
            )[:12]
            counter = len(history)
            while self._revision_path(rev_id).exists():
                counter += 1
                rev_id = stable_fingerprint(
                    {
                        "schema_fingerprint": schema_fp,
                        "parent_revision_id": resolved_parent,
                        "seq": counter,
                    }
                )[:12]

        revision = SchemaRevision(
            revision_id=rev_id,
            parent_revision_id=resolved_parent,
            schema_name=schema_name,
            message=message,
            source=source,
            schema_config=schema,
        )

        _write_json_atomic(
            self._revision_path(rev_id),
            revision.model_dump_json(indent=2),
        )

        updated_history = [*history, rev_id]
        new_head_doc = {
            "schema_name": schema_name,
            "head_revision_id": rev_id,
            "updated_at": datetime.now(UTC).isoformat(),
            "history": updated_history,
        }
        _write_json_atomic(
            self._head_path(schema_name),
            json.dumps(new_head_doc, indent=2),
        )
        return revision

    async def rollback_to_revision(
        self,
        revision_id: str,
        *,
        schema_name: str = "default",
        message: str | None = None,
        source: Literal["studio", "cli", "sdk", "reset"] = "studio",
    ) -> SchemaRevision:
        """Create a new head revision restoring the snapshot of ``revision_id``."""
        target = await self.get_revision(revision_id)
        if target is None:
            raise KeyError(f"Schema revision '{revision_id}' not found")

        head_rev = await self.get_head(schema_name)
        if head_rev is not None and head_rev.revision_id == target.revision_id:
            return head_rev

        return await self.commit_revision(
            target.schema_config,
            schema_name=schema_name,
            message=message or f"Restored revision {target.revision_id}",
            source=source,
            parent_revision_id=head_rev.revision_id if head_rev is not None else None,
        )
