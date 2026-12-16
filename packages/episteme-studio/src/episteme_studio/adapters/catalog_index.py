"""Embedded SQLite WAL + FTS5 read-plane catalog index for Episteme Studio."""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TypeVar

from episteme_contracts.runs import RunUsageSummary
from pydantic import ValidationError

from episteme_studio.domain.runs import (
    ArtifactRef,
    DecisionRunMetrics,
    DocumentBacklink,
    DocumentChunk,
    DocumentDetail,
    DocumentSummary,
    GlobalStructuralAnchor,
    PhaseStatus,
    RunDetail,
    RunStatus,
    RunSummary,
)
from episteme_studio.domain.search import SearchHit
from episteme_studio.security import validate_safe_identifier

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

_SCHEMA_VERSION = "1"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    manifest_path TEXT NOT NULL,
    manifest_mtime_ns INTEGER NOT NULL,
    manifest_size INTEGER NOT NULL,
    parent_run_id TEXT,
    status TEXT NOT NULL,
    created_at TEXT,
    primary_input TEXT,
    summary_json TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    art_dir_path TEXT,
    art_dir_mtime_ns INTEGER NOT NULL DEFAULT -1,
    artifacts_synced INTEGER NOT NULL DEFAULT 0,
    artifact_count INTEGER NOT NULL DEFAULT 0,
    size_bytes INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS artifacts (
    run_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_mtime_ns INTEGER NOT NULL,
    file_size INTEGER NOT NULL,
    identity_key TEXT NOT NULL,
    artifact_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    phase_name TEXT,
    created_at TEXT,
    envelope_json TEXT NOT NULL,
    PRIMARY KEY (run_id, file_path)
);

CREATE INDEX IF NOT EXISTS idx_artifacts_run_key
    ON artifacts (run_id, identity_key);
CREATE INDEX IF NOT EXISTS idx_artifacts_run_kind
    ON artifacts (run_id, kind);

CREATE TABLE IF NOT EXISTS documents (
    run_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    title TEXT NOT NULL,
    format TEXT NOT NULL,
    source_path TEXT,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    l2_count INTEGER NOT NULL DEFAULT 0,
    l3_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id, doc_id)
);

CREATE TABLE IF NOT EXISTS chunks (
    run_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    start_char INTEGER,
    end_char INTEGER,
    page INTEGER,
    PRIMARY KEY (run_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS idx_chunks_run_doc
    ON chunks (run_id, doc_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_chunks_id
    ON chunks (chunk_id);

CREATE TABLE IF NOT EXISTS span_backlinks (
    run_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    layer INTEGER NOT NULL,
    target_type TEXT NOT NULL,
    label TEXT NOT NULL,
    start_char INTEGER,
    end_char INTEGER,
    decision_tier TEXT NOT NULL DEFAULT 'legacy',
    PRIMARY KEY (run_id, chunk_id, target_id, layer)
);

CREATE INDEX IF NOT EXISTS idx_backlinks_run_chunk
    ON span_backlinks (run_id, chunk_id);

CREATE TABLE IF NOT EXISTS entities (
    run_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    label TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '',
    gloss TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, entity_id)
);

CREATE INDEX IF NOT EXISTS idx_entities_id
    ON entities (entity_id);
CREATE INDEX IF NOT EXISTS idx_entities_label
    ON entities (label COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS theory_atoms (
    run_id TEXT NOT NULL,
    atom_id TEXT NOT NULL,
    text TEXT NOT NULL,
    component_type TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT '',
    chunk_id TEXT,
    PRIMARY KEY (run_id, atom_id)
);

CREATE INDEX IF NOT EXISTS idx_atoms_id
    ON theory_atoms (atom_id);

CREATE VIRTUAL TABLE IF NOT EXISTS fts_index USING fts5(
    run_id UNINDEXED,
    layer UNINDEXED,
    item_id UNINDEXED,
    doc_id UNINDEXED,
    kind UNINDEXED,
    title,
    body,
    tokenize='unicode61'
);
"""


def _infer_format(source_path: str | None) -> str:
    """Infer a concise document format label from a source file path."""
    if not source_path:
        return "text"
    suffix = Path(source_path).suffix.lower()
    mapping = {
        ".md": "markdown",
        ".markdown": "markdown",
        ".pdf": "pdf",
        ".txt": "text",
        ".json": "json",
        ".html": "html",
        ".htm": "html",
        ".tex": "latex",
    }
    return mapping.get(suffix, suffix.lstrip(".") or "text")


def _resolve_tier(payload: dict[str, Any]) -> Literal["system_1", "system_2", "legacy"]:
    """Resolve normalized decision tier from an artifact payload."""
    if payload.get("decision_tier") == "system_1" or payload.get("is_fast_exit"):
        return "system_1"
    if payload.get("decision_tier") == "system_2":
        return "system_2"
    return "legacy"


def _infer_kind_from_filename(name: str) -> str:
    """Infer artifact kind from an envelope filename when 'kind' is absent."""
    if name.startswith("artifact::"):
        part = name[len("artifact::") :]
        return part.split("-")[0].split("::")[0].split(".")[0]
    return "unknown"


def _format_yield_summary(counts: dict[str, int]) -> str | None:
    """Format artifact kind counts into a human-readable domain yield summary."""
    if not counts:
        return None
    parts: list[str] = []
    docs = counts.get("document", 0)
    chunks = counts.get("chunk", 0)
    if docs > 0:
        parts.append(f"{docs} {'Doc' if docs == 1 else 'Docs'}")
    if chunks > 0:
        parts.append(f"{chunks} {'Chunk' if chunks == 1 else 'Chunks'}")

    mentions = counts.get("entity_mention", 0)
    entities = (
        counts.get("linked_entity", 0)
        or counts.get("entity", 0)
        or counts.get("mature_entity", 0)
    )
    local_rels = counts.get("local_relation", 0)
    if entities > 0:
        parts.append(f"{entities} Entities")
    elif mentions > 0:
        parts.append(f"{mentions} Mentions")
    if local_rels > 0:
        parts.append(f"{local_rels} Local Rels")

    global_rels = counts.get("global_relation", 0)
    if global_rels > 0:
        parts.append(f"{global_rels} Global Relations")

    canon = counts.get("canonicalization", 0)
    if canon > 0:
        parts.append(f"{canon} Canonicalized")

    atoms = counts.get("theory_atom", 0) or counts.get("argument_component", 0)
    theory_rels = counts.get("theory_relation", 0) or counts.get("argument_relation", 0)
    if atoms > 0:
        parts.append(f"{atoms} ADUs")
    if theory_rels > 0:
        parts.append(f"{theory_rels} Relations")

    fusions = counts.get("fusion_decision", 0) or counts.get("fusion_cluster", 0)
    if fusions > 0:
        parts.append(f"{fusions} {'Cluster' if fusions == 1 else 'Clusters'}")

    theories = counts.get("theoretical_enrichment", 0)
    if theories > 0:
        parts.append(
            f"{theories} {'Theory Model' if theories == 1 else 'Theory Models'}"
        )

    if not parts:
        formatted = [
            f"{v} {k.replace('_', ' ').title()}" for k, v in counts.items() if v > 0
        ]
        return " • ".join(formatted) if formatted else None

    return " • ".join(parts)


def _redact_secrets(data: Any) -> Any:
    """Recursively mask secrets and credentials in configuration payloads."""
    sensitive_substrings = ("key", "secret", "token", "password", "auth", "credential")
    if isinstance(data, dict):
        sanitized = {}
        for k, v in data.items():
            k_lower = str(k).lower()
            if any(sub in k_lower for sub in sensitive_substrings):
                sanitized[k] = "***"
            else:
                sanitized[k] = _redact_secrets(v)
        return sanitized
    if isinstance(data, list):
        return [_redact_secrets(item) for item in data]
    return data


def _extract_models(
    cfg_snapshot: Any, include_defaults: bool = False
) -> dict[str, str]:
    """Extract normalized model metadata from a run's config snapshot."""
    models: dict[str, str] = {}
    if not isinstance(cfg_snapshot, dict):
        return models
    raw_models = cfg_snapshot.get("models")
    if isinstance(raw_models, dict):
        models = {str(k): str(v) for k, v in raw_models.items() if v is not None}
    else:
        if "default_embedding_model" in cfg_snapshot:
            models["embedding_model"] = str(cfg_snapshot["default_embedding_model"])
        if "default_reranker_model" in cfg_snapshot:
            models["reranker_model"] = str(cfg_snapshot["default_reranker_model"])
    if "llm_model" not in models:
        models["llm_model"] = str(cfg_snapshot.get("llm_model") or "openai/gpt-4o-mini")
    if include_defaults:
        if "temperature" not in models:
            models["temperature"] = "0.0"
        p4_cfg = cfg_snapshot.get("phase4")
        if isinstance(p4_cfg, dict) and p4_cfg.get("acc_decoding_strategy"):
            models["decoding_strategy"] = str(p4_cfg["acc_decoding_strategy"])
        p3_cfg = cfg_snapshot.get("phase3")
        if isinstance(p3_cfg, dict) and p3_cfg.get("reranker_threshold") is not None:
            models["reranker_threshold"] = str(p3_cfg["reranker_threshold"])
    return models


def _build_fts_query(raw_query: str) -> str:
    """Convert an arbitrary user query string into a safe FTS5 MATCH expression."""
    tokens = re.findall(r"[\w]+", raw_query.strip())
    if not tokens:
        return ""
    if len(tokens) == 1:
        return f'"{tokens[0]}"*'
    parts = [f'"{tok}"*' for tok in tokens[:-1]]
    parts.append(f'"{tokens[-1]}"*')
    return " AND ".join(parts)


class SqliteCatalogIndex:
    """Self-healing SQLite WAL + FTS5 index over Studio run manifests and artifacts.

    Parameters
    ----------
    db_path : Path
        Path to the SQLite index file (e.g. ``{artifacts_dir}/.studio_index.sqlite``).
    runs_dirs : Sequence of Path
        Ordered run manifest directories (primary first).
    artifacts_dirs : Sequence of Path
        Ordered artifact directories (primary first).
    langfuse_host : str, default 'https://cloud.langfuse.com'
        Base URL for Langfuse trace links.
    """

    def __init__(
        self,
        db_path: Path,
        runs_dirs: Sequence[Path],
        artifacts_dirs: Sequence[Path],
        langfuse_host: str = "https://cloud.langfuse.com",
    ) -> None:
        self.db_path = Path(db_path)
        self.runs_dirs = [Path(d) for d in runs_dirs]
        self.artifacts_dirs = [Path(d) for d in artifacts_dirs]
        self.langfuse_host = str(langfuse_host).rstrip("/")
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._in_memory_fallback = False

    def _connect(self) -> sqlite3.Connection:
        """Open or return the SQLite connection, self-healing if missing or corrupt."""
        if self._conn is not None:
            if not self._in_memory_fallback and not self.db_path.exists():
                self.close()
            else:
                return self._conn

        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.db_path),
                check_same_thread=False,
                timeout=5.0,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA busy_timeout=5000;")
            self._init_schema(conn)
            self._conn = conn
            self._in_memory_fallback = False
            return conn
        except sqlite3.DatabaseError:
            self._unlink_db_files()
            conn = sqlite3.connect(
                str(self.db_path),
                check_same_thread=False,
                timeout=5.0,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA busy_timeout=5000;")
            self._init_schema(conn)
            self._conn = conn
            self._in_memory_fallback = False
            return conn
        except OSError:
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            self._init_schema(conn)
            self._conn = conn
            self._in_memory_fallback = True
            return conn

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        """Initialize tables, indexes, and FTS5 virtual table if absent."""
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()
        if row is not None:
            ver_row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
            if ver_row is not None and ver_row["value"] == _SCHEMA_VERSION:
                return
            # Schema version mismatch: rebuild cleanly
            for tbl in (
                "meta",
                "runs",
                "artifacts",
                "documents",
                "chunks",
                "span_backlinks",
                "entities",
                "theory_atoms",
                "fts_index",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {tbl}")
        conn.executescript(_SCHEMA_SQL)
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
            (_SCHEMA_VERSION,),
        )
        conn.commit()

    def _unlink_db_files(self) -> None:
        """Remove corrupt SQLite database and WAL/SHM sidecar files."""
        self.close()
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(f"{self.db_path}{suffix}")
            try:
                if candidate.exists():
                    candidate.unlink()
            except OSError:
                pass

    def _with_heal(self, fn: Callable[[sqlite3.Connection], _T]) -> _T:
        """Execute a database operation with automatic corruption recovery."""
        with self._lock:
            try:
                conn = self._connect()
                return fn(conn)
            except sqlite3.DatabaseError as err:
                logger.warning(
                    "Catalog index '%s' failed (%s); rebuilding.",
                    self.db_path,
                    err,
                )
                self._unlink_db_files()
                conn = self._connect()
                return fn(conn)

    def close(self) -> None:
        """Close the underlying SQLite connection if open."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:  # noqa: BLE001, S110
                    pass
                self._conn = None

    def _find_run_art_dir(self, run_id: str) -> Path | None:
        """Locate the artifact directory for a run across primary and extra dirs."""
        for a_dir in self.artifacts_dirs:
            candidate = a_dir / run_id
            if candidate.is_dir():
                return candidate
        return None

    def _is_run_alive(self, run_id: str) -> bool:
        """Check whether an OS process is actively executing for a run."""
        for r_dir in self.runs_dirs:
            pid_file = r_dir / run_id / "process.pid"
            if not pid_file.is_file():
                alt_pid = r_dir / f"{run_id}.pid"
                if alt_pid.is_file():
                    pid_file = alt_pid
            if pid_file.is_file():
                try:
                    pid = int(pid_file.read_text(encoding="utf-8").strip())
                    os.kill(pid, 0)
                    return True
                except (OSError, ValueError):
                    pass
        return False

    def _build_run_summary(
        self,
        data: dict[str, Any],
        manifest_path: Path,
        manifest_size: int,
        art_dir: Path | None,
    ) -> tuple[RunSummary, int, int]:
        """Construct a RunSummary from a parsed manifest dictionary."""
        run_id = str(data["run_id"])
        status = RunStatus(data.get("status", "planned"))
        created_at = data.get("created_at") or data.get("started_at")
        if created_at is None:
            try:
                created_at = datetime.fromtimestamp(
                    manifest_path.stat().st_mtime, tz=UTC
                ).isoformat()
            except OSError:
                created_at = datetime.now(UTC).isoformat()
        completed_at = data.get("completed_at")

        if status == RunStatus.RUNNING and not self._is_run_alive(run_id):
            status = RunStatus.FAILED
            if not completed_at:
                completed_at = data.get("started_at") or created_at
            try:
                data["status"] = "failed"
                data["completed_at"] = completed_at
                if not data.get("failure"):
                    data["failure"] = {
                        "type": "run-interrupted",
                        "title": "Run Interrupted",
                        "status": 500,
                        "detail": "Execution process terminated before completion.",
                    }
                manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            except Exception:  # noqa: BLE001, S110
                pass

        pipeline_version = data.get("pipeline_version", "0.1.0")
        schema_version = data.get("schema_version")
        schema_fingerprint = data.get("schema_fingerprint")
        schema_revision_id = data.get("schema_revision_id")
        input_fp_inputs = data.get("input_fingerprint_inputs", {})
        input_sources = (
            data.get("input_sources")
            or (
                input_fp_inputs.get("source_paths")
                if isinstance(input_fp_inputs, dict)
                else None
            )
            or data.get("source_paths")
            or []
        )
        tags = data.get("tags", [])
        parent_run_id = data.get("parent_run_id")

        cfg_snapshot = data.get("config_snapshot", {})
        models = _extract_models(cfg_snapshot, include_defaults=False)

        phase_records = data.get("phase_records", [])
        artifact_count = 0
        for pr in phase_records:
            if isinstance(pr, dict):
                artifact_count += pr.get(
                    "artifact_count", len(pr.get("artifact_ids", []))
                )

        size_bytes = manifest_size
        if art_dir is not None and art_dir.is_dir():
            dir_count = 0
            try:
                with os.scandir(art_dir) as it:
                    for entry in it:
                        if entry.name.endswith(".json") and entry.is_file():
                            dir_count += 1
                            size_bytes += entry.stat().st_size
            except OSError:
                pass
            if artifact_count == 0:
                artifact_count = dir_count

        primary_input = None
        if input_sources:
            first_src = str(input_sources[0])
            base = (
                Path(first_src).name
                if ("/" in first_src or "\\" in first_src)
                else first_src
            )
            primary_input = (
                f"{base} (+{len(input_sources) - 1})"
                if len(input_sources) > 1
                else base
            )

        duration_s = None
        if created_at and completed_at:
            try:
                c_dt = datetime.fromisoformat(str(created_at))
                e_dt = datetime.fromisoformat(str(completed_at))
                duration_s = max(0.0, (e_dt - c_dt).total_seconds())
            except Exception:  # noqa: BLE001, S110
                pass

        reused_phase_count = sum(
            1 for pr in phase_records if isinstance(pr, dict) and pr.get("reused")
        )
        total_phase_count = len(phase_records)

        bib_sources = (
            data.get("bib_sources")
            or (
                input_fp_inputs.get("bib_paths")
                if isinstance(input_fp_inputs, dict)
                else None
            )
            or []
        )
        run_meta = (
            data.get("metadata")
            or (
                input_fp_inputs.get("metadata")
                if isinstance(input_fp_inputs, dict)
                else None
            )
            or {}
        )
        anchor_raw = data.get("structural_anchor") or (
            input_fp_inputs.get("structural_anchor")
            if isinstance(input_fp_inputs, dict)
            else None
        )
        anchor_obj = None
        if anchor_raw and isinstance(anchor_raw, dict):
            try:
                anchor_obj = GlobalStructuralAnchor(**anchor_raw)
            except Exception:  # noqa: BLE001
                anchor_obj = None
        elif isinstance(anchor_raw, GlobalStructuralAnchor):
            anchor_obj = anchor_raw

        decision_metrics_raw = data.get("decision_metrics")
        decision_metrics_obj = None
        if decision_metrics_raw and isinstance(decision_metrics_raw, dict):
            try:
                decision_metrics_obj = DecisionRunMetrics(**decision_metrics_raw)
            except Exception:  # noqa: BLE001
                decision_metrics_obj = None

        summary = RunSummary(
            run_id=run_id,
            status=status,
            created_at=created_at,
            completed_at=completed_at,
            duration_seconds=duration_s,
            pipeline_version=pipeline_version,
            schema_version=schema_version,
            schema_fingerprint=schema_fingerprint,
            schema_revision_id=schema_revision_id,
            input_sources=input_sources,
            bib_sources=bib_sources,
            metadata=run_meta,
            structural_anchor=anchor_obj,
            primary_input=primary_input,
            models=models,
            artifact_count=artifact_count,
            size_bytes=size_bytes,
            reused_phase_count=reused_phase_count,
            total_phase_count=total_phase_count,
            tags=tags,
            parent_run_id=parent_run_id,
            decision_metrics=decision_metrics_obj,
        )
        return summary, artifact_count, size_bytes

    def _scan_manifest_files(self) -> dict[str, tuple[Path, int, int]]:
        """Discover manifest JSON files across run directories using os.scandir."""
        discovered: dict[str, tuple[Path, int, int]] = {}
        for r_dir in self.runs_dirs:
            if not r_dir.is_dir():
                continue
            try:
                with os.scandir(r_dir) as it:
                    entries = sorted(
                        (e for e in it if e.name.endswith(".json") and e.is_file()),
                        key=lambda e: e.name,
                    )
            except OSError:
                continue
            for entry in entries:
                run_id = entry.name[:-5]
                if run_id in discovered:
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                discovered[run_id] = (Path(entry.path), st.st_mtime_ns, st.st_size)
        return discovered

    def _sync_manifests_conn(self, conn: sqlite3.Connection) -> None:
        """Incrementally synchronize run manifests against the runs table."""
        disk_manifests = self._scan_manifest_files()
        db_rows = {
            row["run_id"]: (row["manifest_path"], row["manifest_mtime_ns"])
            for row in conn.execute(
                "SELECT run_id, manifest_path, manifest_mtime_ns FROM runs"
            ).fetchall()
        }

        stale_ids = set(db_rows.keys()) - set(disk_manifests.keys())
        changed = False
        for rid in stale_ids:
            self._delete_run_conn(conn, rid)
            changed = True

        for stem_id, (m_path, mtime_ns, m_size) in disk_manifests.items():
            existing = db_rows.get(stem_id)
            if (
                existing is not None
                and existing[0] == str(m_path)
                and existing[1] == mtime_ns
            ):
                continue

            try:
                raw_text = m_path.read_text(encoding="utf-8")
                data = json.loads(raw_text)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict) or "run_id" not in data:
                continue

            run_id = str(data["run_id"])
            art_dir = self._find_run_art_dir(run_id)
            art_dir_mtime = -1
            if art_dir is not None:
                try:
                    art_dir_mtime = art_dir.stat().st_mtime_ns
                except OSError:
                    art_dir_mtime = -1

            summary, art_count, size_bytes = self._build_run_summary(
                data, m_path, m_size, art_dir
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO runs(
                    run_id, manifest_path, manifest_mtime_ns, manifest_size,
                    parent_run_id, status, created_at, primary_input, summary_json, manifest_json,
                    art_dir_path, art_dir_mtime_ns, artifacts_synced,
                    artifact_count, size_bytes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    run_id,
                    str(m_path),
                    mtime_ns,
                    m_size,
                    summary.parent_run_id,
                    summary.status.value,
                    summary.created_at.isoformat() if summary.created_at else "",
                    summary.primary_input,
                    summary.model_dump_json(),
                    json.dumps(data),
                    str(art_dir) if art_dir is not None else None,
                    art_dir_mtime,
                    art_count,
                    size_bytes,
                ),
            )
            conn.execute(
                "DELETE FROM fts_index WHERE run_id = ? AND layer = 0",
                (run_id,),
            )
            title = summary.primary_input or run_id
            body = " ".join(
                filter(
                    None,
                    [
                        run_id,
                        summary.status.value,
                        summary.primary_input or "",
                        " ".join(summary.tags),
                        " ".join(summary.input_sources),
                    ],
                )
            )
            conn.execute(
                """
                INSERT INTO fts_index(run_id, layer, item_id, doc_id, kind, title, body)
                VALUES (?, 0, ?, NULL, 'run', ?, ?)
                """,
                (run_id, run_id, title, body),
            )
            changed = True

        if changed:
            conn.commit()

    def _delete_run_conn(self, conn: sqlite3.Connection, run_id: str) -> None:
        """Remove all indexed rows for a deleted run."""
        for tbl in (
            "runs",
            "artifacts",
            "documents",
            "chunks",
            "span_backlinks",
            "entities",
            "theory_atoms",
            "fts_index",
        ):
            conn.execute(f"DELETE FROM {tbl} WHERE run_id = ?", (run_id,))

    def _sync_run_artifacts_conn(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        force_scan_files: bool = True,
    ) -> None:
        """Incrementally synchronize artifact envelopes and L1/L2/L3 index rows for a run."""
        art_dir = self._find_run_art_dir(run_id)
        if art_dir is None or not art_dir.is_dir():
            conn.execute(
                "UPDATE runs SET artifacts_synced = 1 WHERE run_id = ?",
                (run_id,),
            )
            conn.commit()
            return

        try:
            dir_mtime_ns = art_dir.stat().st_mtime_ns
        except OSError:
            dir_mtime_ns = -1

        run_row = conn.execute(
            "SELECT art_dir_mtime_ns, artifacts_synced FROM runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()

        if (
            not force_scan_files
            and run_row is not None
            and run_row["artifacts_synced"] == 1
            and run_row["art_dir_mtime_ns"] == dir_mtime_ns
        ):
            return

        disk_files: dict[str, tuple[int, int]] = {}
        try:
            with os.scandir(art_dir) as it:
                for entry in it:
                    if entry.name.endswith(".json") and entry.is_file():
                        try:
                            st = entry.stat()
                            disk_files[entry.path] = (st.st_mtime_ns, st.st_size)
                        except OSError:
                            continue
        except OSError:
            return

        db_files = {
            row["file_path"]: row["file_mtime_ns"]
            for row in conn.execute(
                "SELECT file_path, file_mtime_ns FROM artifacts WHERE run_id = ?",
                (run_id,),
            ).fetchall()
        }

        deleted_paths = set(db_files.keys()) - set(disk_files.keys())
        dirty = bool(deleted_paths)
        for d_path in deleted_paths:
            conn.execute(
                "DELETE FROM artifacts WHERE run_id = ? AND file_path = ?",
                (run_id, d_path),
            )

        for f_path, (mtime_ns, f_size) in disk_files.items():
            if db_files.get(f_path) == mtime_ns:
                continue
            try:
                raw_text = Path(f_path).read_text(encoding="utf-8")
                data = json.loads(raw_text)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue

            stem = Path(f_path).stem
            identity_key = str(
                data.get("identity_key") or data.get("artifact_id") or stem
            )
            artifact_id = str(data.get("artifact_id") or stem)
            kind = str(data.get("kind") or _infer_kind_from_filename(Path(f_path).name))
            phase_name = data.get("phase_name")
            created_at = data.get("created_at")

            conn.execute(
                """
                INSERT OR REPLACE INTO artifacts(
                    run_id, file_path, file_mtime_ns, file_size,
                    identity_key, artifact_id, kind, phase_name, created_at, envelope_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    f_path,
                    mtime_ns,
                    f_size,
                    identity_key,
                    artifact_id,
                    kind,
                    phase_name,
                    str(created_at) if created_at is not None else None,
                    json.dumps(data),
                ),
            )
            dirty = True

        if dirty or (run_row is not None and run_row["artifacts_synced"] == 0):
            self._rebuild_run_derived_conn(conn, run_id)

        conn.execute(
            """
            UPDATE runs
            SET art_dir_path = ?, art_dir_mtime_ns = ?, artifacts_synced = 1
            WHERE run_id = ?
            """,
            (str(art_dir), dir_mtime_ns, run_id),
        )
        conn.commit()

    def _rebuild_run_derived_conn(self, conn: sqlite3.Connection, run_id: str) -> None:
        """Rebuild L1 documents/chunks, L2 entities, L3 atoms, backlinks, and FTS5 for a run."""
        for tbl in (
            "documents",
            "chunks",
            "span_backlinks",
            "entities",
            "theory_atoms",
        ):
            conn.execute(f"DELETE FROM {tbl} WHERE run_id = ?", (run_id,))
        conn.execute(
            "DELETE FROM fts_index WHERE run_id = ? AND layer IN (1, 2, 3)",
            (run_id,),
        )

        rows = conn.execute(
            "SELECT artifact_id, kind, envelope_json FROM artifacts WHERE run_id = ? ORDER BY file_path",
            (run_id,),
        ).fetchall()

        docs: dict[str, dict[str, Any]] = {}
        chunks: dict[str, dict[str, Any]] = {}
        entities: dict[str, dict[str, Any]] = {}
        atoms: dict[str, dict[str, Any]] = {}
        mentions: list[dict[str, Any]] = []

        for row in rows:
            art_id = row["artifact_id"]
            kind = row["kind"]
            data = json.loads(row["envelope_json"])
            payload = data.get("payload", {})
            if not isinstance(payload, dict):
                continue

            if kind == "document":
                doc_id = str(payload.get("document_id") or payload.get("id") or art_id)
                src_path = payload.get("source_path")
                docs[doc_id] = {
                    "doc_id": doc_id,
                    "title": str(payload.get("title") or doc_id),
                    "format": _infer_format(src_path),
                    "source_path": str(src_path) if src_path else None,
                }
            elif kind == "chunk":
                chunk_id = str(payload.get("chunk_id") or payload.get("id") or art_id)
                doc_id = str(payload.get("document_id") or "default")
                seq_idx = payload.get("sequence_index")
                if seq_idx is None:
                    seq_idx = payload.get("chunk_index", 0)
                text_anchor = payload.get("text_anchor") or {}
                if not isinstance(text_anchor, dict):
                    text_anchor = {}
                start_char = payload.get("start_char")
                if start_char is None:
                    start_char = text_anchor.get("char_start")
                end_char = payload.get("end_char")
                if end_char is None:
                    end_char = text_anchor.get("char_end")
                page = payload.get("page")
                if page is None:
                    page = text_anchor.get("page")
                chunks[chunk_id] = {
                    "chunk_id": chunk_id,
                    "doc_id": doc_id,
                    "chunk_index": int(seq_idx or 0),
                    "text": str(payload.get("text") or ""),
                    "start_char": start_char,
                    "end_char": end_char,
                    "page": page,
                }
            elif kind == "entity_mention":
                mentions.append({"envelope": data, "payload": payload})
            elif kind in ("linked_entity", "entity", "mature_entity"):
                entity_id = str(payload.get("entity_id") or payload.get("id") or art_id)
                label = str(
                    payload.get("canonical_name") or payload.get("name") or entity_id
                )
                ent_type = str(
                    payload.get("entity_type") or payload.get("label") or "Concept"
                )
                aliases_list = payload.get("aliases") or []
                conceptions = payload.get("conceptions") or []
                alias_parts = [str(a) for a in aliases_list if a]
                for c in conceptions:
                    if isinstance(c, dict) and c.get("label"):
                        alias_parts.append(str(c["label"]))
                gloss = str(
                    payload.get("description") or payload.get("textual_envelope") or ""
                )
                text_anchor = payload.get("text_anchor") or {}
                if not isinstance(text_anchor, dict):
                    text_anchor = {}
                entities[entity_id] = {
                    "entity_id": entity_id,
                    "label": label,
                    "entity_type": ent_type,
                    "aliases": " ".join(dict.fromkeys(alias_parts)),
                    "gloss": gloss,
                    "source_chunk_ids": [
                        str(cid)
                        for cid in (payload.get("source_chunk_ids") or [])
                        if cid
                    ],
                    "decision_tier": _resolve_tier(payload),
                    "start_char": text_anchor.get("char_start"),
                    "end_char": text_anchor.get("char_end"),
                }
            elif kind in ("theory_atom", "argument_component"):
                atom_id = str(
                    payload.get("component_id") or payload.get("id") or art_id
                )
                text = str(payload.get("text") or "")
                comp_type = str(payload.get("component_type") or "TheoryAtom")
                scope = str(payload.get("scope_type") or "")
                prov = data.get("provenance") or {}
                chunk_id = (
                    payload.get("chunk_id")
                    or payload.get("source_chunk_id")
                    or (prov.get("source_chunk_id") if isinstance(prov, dict) else None)
                )
                text_anchor = payload.get("text_anchor") or {}
                if not isinstance(text_anchor, dict):
                    text_anchor = {}
                start_char = payload.get("start_char")
                if start_char is None:
                    start_char = text_anchor.get("char_start")
                end_char = payload.get("end_char")
                if end_char is None:
                    end_char = text_anchor.get("char_end")
                atoms[atom_id] = {
                    "atom_id": atom_id,
                    "text": text,
                    "component_type": comp_type,
                    "scope": scope,
                    "chunk_id": str(chunk_id) if chunk_id else None,
                    "decision_tier": _resolve_tier(payload),
                    "start_char": start_char,
                    "end_char": end_char,
                }

        # Synthesize documents referenced by chunks if no explicit document envelope existed
        for ch in chunks.values():
            did = ch["doc_id"]
            if did not in docs:
                docs[did] = {
                    "doc_id": did,
                    "title": did,
                    "format": "text",
                    "source_path": None,
                }

        # Insert chunks + FTS5
        for ch in chunks.values():
            conn.execute(
                """
                INSERT INTO chunks(run_id, chunk_id, doc_id, chunk_index, text, start_char, end_char, page)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    ch["chunk_id"],
                    ch["doc_id"],
                    ch["chunk_index"],
                    ch["text"],
                    ch["start_char"],
                    ch["end_char"],
                    ch["page"],
                ),
            )
            conn.execute(
                """
                INSERT INTO fts_index(run_id, layer, item_id, doc_id, kind, title, body)
                VALUES (?, 1, ?, ?, 'chunk', ?, ?)
                """,
                (
                    run_id,
                    ch["chunk_id"],
                    ch["doc_id"],
                    docs[ch["doc_id"]]["title"],
                    ch["text"],
                ),
            )

        # Build L1 -> L2/L3 span backlinks
        backlinks: dict[tuple[str, str, int], dict[str, Any]] = {}
        mention_offsets: dict[tuple[str, str], tuple[int | None, int | None]] = {}
        for m in mentions:
            mpay = m["payload"]
            m_cid = mpay.get("chunk_id")
            m_eid = mpay.get("entity_id")
            if m_cid and m_eid:
                mention_offsets[(str(m_cid), str(m_eid))] = (
                    mpay.get("start_char"),
                    mpay.get("end_char"),
                )

        doc_l2: dict[str, set[str]] = {}
        doc_l3: dict[str, set[str]] = {}

        for ent in entities.values():
            eid = ent["entity_id"]
            conn.execute(
                """
                INSERT INTO entities(run_id, entity_id, label, entity_type, aliases, gloss)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    eid,
                    ent["label"],
                    ent["entity_type"],
                    ent["aliases"],
                    ent["gloss"],
                ),
            )
            fts_body = " ".join(
                filter(None, [ent["entity_type"], ent["aliases"], ent["gloss"]])
            )
            conn.execute(
                """
                INSERT INTO fts_index(run_id, layer, item_id, doc_id, kind, title, body)
                VALUES (?, 2, ?, NULL, 'entity', ?, ?)
                """,
                (run_id, eid, ent["label"], fts_body),
            )
            for cid in ent["source_chunk_ids"]:
                if cid in chunks:
                    did = chunks[cid]["doc_id"]
                    doc_l2.setdefault(did, set()).add(eid)
                s_char, e_char = mention_offsets.get(
                    (cid, eid), (ent["start_char"], ent["end_char"])
                )
                if s_char is None and cid in chunks and ent["label"]:
                    idx = chunks[cid]["text"].find(ent["label"])
                    if idx != -1:
                        s_char = idx
                        e_char = idx + len(ent["label"])
                backlinks[(cid, eid, 2)] = {
                    "chunk_id": cid,
                    "target_id": eid,
                    "layer": 2,
                    "target_type": ent["entity_type"],
                    "label": ent["label"],
                    "start_char": s_char,
                    "end_char": e_char,
                    "decision_tier": ent["decision_tier"],
                }

        for atom in atoms.values():
            aid = atom["atom_id"]
            conn.execute(
                """
                INSERT INTO theory_atoms(run_id, atom_id, text, component_type, scope, chunk_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    aid,
                    atom["text"],
                    atom["component_type"],
                    atom["scope"],
                    atom["chunk_id"],
                ),
            )
            title = (
                atom["text"][:80] + "..."
                if len(atom["text"]) > 80
                else (atom["text"] or aid)
            )
            fts_body = " ".join(
                filter(None, [atom["text"], atom["component_type"], atom["scope"]])
            )
            conn.execute(
                """
                INSERT INTO fts_index(run_id, layer, item_id, doc_id, kind, title, body)
                VALUES (?, 3, ?, NULL, 'theory_atom', ?, ?)
                """,
                (run_id, aid, title, fts_body),
            )
            cid = atom["chunk_id"]
            if cid:
                if cid in chunks:
                    did = chunks[cid]["doc_id"]
                    doc_l3.setdefault(did, set()).add(aid)
                s_char = atom["start_char"]
                e_char = atom["end_char"]
                if s_char is None and cid in chunks and atom["text"]:
                    idx = chunks[cid]["text"].find(atom["text"])
                    if idx != -1:
                        s_char = idx
                        e_char = idx + len(atom["text"])
                backlinks[(cid, aid, 3)] = {
                    "chunk_id": cid,
                    "target_id": aid,
                    "layer": 3,
                    "target_type": atom["component_type"],
                    "label": title,
                    "start_char": s_char,
                    "end_char": e_char,
                    "decision_tier": atom["decision_tier"],
                }

        for bl in backlinks.values():
            conn.execute(
                """
                INSERT INTO span_backlinks(
                    run_id, chunk_id, target_id, layer, target_type, label,
                    start_char, end_char, decision_tier
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    bl["chunk_id"],
                    bl["target_id"],
                    bl["layer"],
                    bl["target_type"],
                    bl["label"],
                    bl["start_char"],
                    bl["end_char"],
                    bl["decision_tier"],
                ),
            )

        # Insert documents with counts
        chunks_per_doc: dict[str, int] = {}
        for ch in chunks.values():
            chunks_per_doc[ch["doc_id"]] = chunks_per_doc.get(ch["doc_id"], 0) + 1

        for did, doc in docs.items():
            conn.execute(
                """
                INSERT INTO documents(
                    run_id, doc_id, title, format, source_path, chunk_count, l2_count, l3_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    did,
                    doc["title"],
                    doc["format"],
                    doc["source_path"],
                    chunks_per_doc.get(did, 0),
                    len(doc_l2.get(did, ())),
                    len(doc_l3.get(did, ())),
                ),
            )

    def _get_lineage_run_ids_conn(
        self, conn: sqlite3.Connection, run_id: str
    ) -> list[str]:
        """Traverse ancestor lineage via indexed parent_run_id pointers."""
        lineage = [run_id]
        visited = {run_id}
        curr = run_id
        while True:
            row = conn.execute(
                "SELECT parent_run_id FROM runs WHERE run_id = ?",
                (curr,),
            ).fetchone()
            if row is None:
                break
            parent = row["parent_run_id"]
            if not parent or parent in visited:
                break
            visited.add(parent)
            lineage.append(parent)
            curr = parent
        return lineage

    def list_runs(self) -> list[RunSummary]:
        """List all indexed pipeline runs sorted by creation time descending."""

        def _op(conn: sqlite3.Connection) -> list[RunSummary]:
            self._sync_manifests_conn(conn)
            rows = conn.execute(
                "SELECT summary_json FROM runs ORDER BY created_at DESC"
            ).fetchall()
            summaries = [
                RunSummary.model_validate_json(r["summary_json"]) for r in rows
            ]
            summaries.sort(key=lambda r: r.created_at, reverse=True)
            return summaries

        return self._with_heal(_op)

    def get_manifest(self, run_id: str) -> dict[str, Any] | None:
        """Read the indexed raw JSON manifest for a run."""
        try:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
        except ValueError:
            return None

        def _op(conn: sqlite3.Connection) -> dict[str, Any] | None:
            self._sync_manifests_conn(conn)
            row = conn.execute(
                "SELECT manifest_json FROM runs WHERE run_id = ?",
                (safe_run_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["manifest_json"])

        return self._with_heal(_op)

    def collect_run_envelopes(self, run_id: str) -> list[tuple[dict[str, Any], Path]]:
        """Collect deduplicated artifact envelopes across a run's lineage."""
        try:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
        except ValueError:
            return []

        def _op(conn: sqlite3.Connection) -> list[tuple[dict[str, Any], Path]]:
            self._sync_manifests_conn(conn)
            lineage = self._get_lineage_run_ids_conn(conn, safe_run_id)
            for rid in lineage:
                self._sync_run_artifacts_conn(conn, rid, force_scan_files=True)

            seen_keys: set[str] = set()
            envelopes: list[tuple[dict[str, Any], Path]] = []
            for rid in lineage:
                rows = conn.execute(
                    """
                    SELECT identity_key, artifact_id, file_path, envelope_json
                    FROM artifacts
                    WHERE run_id = ?
                    ORDER BY file_path
                    """,
                    (rid,),
                ).fetchall()
                for row in rows:
                    key = row["identity_key"] or row["artifact_id"]
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    envelopes.append(
                        (json.loads(row["envelope_json"]), Path(row["file_path"]))
                    )
            return envelopes

        return self._with_heal(_op)

    def get_run(self, run_id: str) -> RunDetail | None:
        """Load full detail for a run manifest using the catalog index."""
        try:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
        except ValueError:
            return None

        def _op(conn: sqlite3.Connection) -> RunDetail | None:
            self._sync_manifests_conn(conn)
            row = conn.execute(
                "SELECT manifest_path, manifest_size, manifest_json FROM runs WHERE run_id = ?",
                (safe_run_id,),
            ).fetchone()
            if row is None:
                return None

            data = json.loads(row["manifest_json"])
            manifest_path = Path(row["manifest_path"])
            status = RunStatus(data.get("status", "planned"))
            created_at = data.get("created_at") or data.get("started_at")
            if created_at is None:
                try:
                    created_at = datetime.fromtimestamp(
                        manifest_path.stat().st_mtime, tz=UTC
                    ).isoformat()
                except OSError:
                    created_at = datetime.now(UTC).isoformat()
            completed_at = data.get("completed_at")

            if status == RunStatus.RUNNING and not self._is_run_alive(safe_run_id):
                status = RunStatus.FAILED
                if not completed_at:
                    completed_at = data.get("started_at") or created_at
                try:
                    data["status"] = "failed"
                    data["completed_at"] = completed_at
                    manifest_path.write_text(
                        json.dumps(data, indent=2), encoding="utf-8"
                    )
                except Exception:  # noqa: BLE001, S110
                    pass

            lineage = self._get_lineage_run_ids_conn(conn, safe_run_id)
            for rid in lineage:
                self._sync_run_artifacts_conn(conn, rid, force_scan_files=True)

            seen_keys: set[str] = set()
            phase_artifact_counts: dict[str, dict[str, int]] = {}
            artifact_id_to_kind: dict[str, str] = {}
            artifact_counts_by_kind: dict[str, int] = {}
            size_bytes = int(row["manifest_size"])

            for rid in lineage:
                art_rows = conn.execute(
                    """
                    SELECT identity_key, artifact_id, kind, phase_name, file_path, file_size
                    FROM artifacts
                    WHERE run_id = ?
                    ORDER BY file_path
                    """,
                    (rid,),
                ).fetchall()
                for ar in art_rows:
                    key = ar["identity_key"] or ar["artifact_id"]
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    art_id = ar["artifact_id"]
                    art_kind = ar["kind"]
                    art_phase = ar["phase_name"]
                    stem = Path(ar["file_path"]).stem
                    artifact_id_to_kind[art_id] = art_kind
                    artifact_id_to_kind[stem] = art_kind
                    artifact_counts_by_kind[art_kind] = (
                        artifact_counts_by_kind.get(art_kind, 0) + 1
                    )
                    size_bytes += int(ar["file_size"])
                    if art_phase:
                        counts_dict = phase_artifact_counts.setdefault(art_phase, {})
                        counts_dict[art_kind] = counts_dict.get(art_kind, 0) + 1

            raw_phase_records = data.get("phase_records", [])
            phase_records: list[PhaseStatus] = []
            for pr in raw_phase_records:
                if not isinstance(pr, dict):
                    continue
                ordinal = pr.get("ordinal", pr.get("phase_ordinal", 0))
                phase_name = pr.get("phase_name", f"Phase {ordinal}")
                p_status = RunStatus(pr.get("status", "planned"))
                reused = bool(pr.get("reused", False))
                art_count = pr.get("artifact_count", len(pr.get("artifact_ids", [])))

                phase_duration_s = None
                started_at_str = pr.get("started_at")
                completed_at_str = pr.get("completed_at")
                if started_at_str and completed_at_str:
                    try:
                        s_dt = datetime.fromisoformat(str(started_at_str))
                        c_dt = datetime.fromisoformat(str(completed_at_str))
                        phase_duration_s = max(0.0, (c_dt - s_dt).total_seconds())
                    except Exception:  # noqa: BLE001, S110
                        pass

                counts_for_phase = dict(phase_artifact_counts.get(phase_name, {}))
                if not counts_for_phase and "artifact_ids" in pr:
                    for aid in pr["artifact_ids"]:
                        kind = artifact_id_to_kind.get(aid, "unknown")
                        counts_for_phase[kind] = counts_for_phase.get(kind, 0) + 1

                phase_records.append(
                    PhaseStatus(
                        phase_name=phase_name,
                        phase_ordinal=ordinal,
                        status=p_status,
                        started_at=started_at_str,
                        completed_at=completed_at_str,
                        duration_seconds=phase_duration_s,
                        reused=reused,
                        artifact_count=art_count,
                        yield_summary=_format_yield_summary(counts_for_phase),
                        artifact_counts_by_kind=counts_for_phase,
                    )
                )

            config_snapshot = data.get("config_snapshot", {})
            graph_schema = (
                config_snapshot.get("graph_schema", {})
                if isinstance(config_snapshot, dict)
                else {}
            )
            sanitized_config = _redact_secrets(config_snapshot)
            artifact_count = sum(artifact_counts_by_kind.values())
            if artifact_count == 0:
                artifact_count = sum(p.artifact_count for p in phase_records)

            models = _extract_models(config_snapshot, include_defaults=True)

            run_duration_s = None
            if created_at and completed_at:
                try:
                    c_dt = datetime.fromisoformat(str(created_at))
                    e_dt = datetime.fromisoformat(str(completed_at))
                    run_duration_s = max(0.0, (e_dt - c_dt).total_seconds())
                except Exception:  # noqa: BLE001, S110
                    pass

            input_fp_inputs = data.get("input_fingerprint_inputs", {})
            input_sources = (
                data.get("input_sources")
                or (
                    input_fp_inputs.get("source_paths")
                    if isinstance(input_fp_inputs, dict)
                    else None
                )
                or data.get("source_paths")
                or []
            )
            primary_input = None
            if input_sources:
                first_src = str(input_sources[0])
                base = (
                    Path(first_src).name
                    if ("/" in first_src or "\\" in first_src)
                    else first_src
                )
                primary_input = (
                    f"{base} (+{len(input_sources) - 1})"
                    if len(input_sources) > 1
                    else base
                )

            bib_sources = (
                data.get("bib_sources")
                or (
                    input_fp_inputs.get("bib_paths")
                    if isinstance(input_fp_inputs, dict)
                    else None
                )
                or []
            )
            run_meta = (
                data.get("metadata")
                or (
                    input_fp_inputs.get("metadata")
                    if isinstance(input_fp_inputs, dict)
                    else None
                )
                or {}
            )
            anchor_raw = data.get("structural_anchor") or (
                input_fp_inputs.get("structural_anchor")
                if isinstance(input_fp_inputs, dict)
                else None
            )
            anchor_obj = None
            if anchor_raw and isinstance(anchor_raw, dict):
                try:
                    anchor_obj = GlobalStructuralAnchor(**anchor_raw)
                except Exception:  # noqa: BLE001
                    anchor_obj = None
            elif isinstance(anchor_raw, GlobalStructuralAnchor):
                anchor_obj = anchor_raw

            decision_metrics_raw = data.get("decision_metrics")
            decision_metrics_obj = None
            if decision_metrics_raw and isinstance(decision_metrics_raw, dict):
                try:
                    decision_metrics_obj = DecisionRunMetrics(**decision_metrics_raw)
                except Exception:  # noqa: BLE001
                    decision_metrics_obj = None

            phase_config_fps = data.get("phase_config_fingerprints") or {}
            norm_phase_config_fps = (
                {str(k): str(v) for k, v in phase_config_fps.items()}
                if isinstance(phase_config_fps, dict)
                else {}
            )
            raw_method_fps = data.get("method_fingerprints") or {}
            norm_method_fps = (
                {str(k): str(v) for k, v in raw_method_fps.items()}
                if isinstance(raw_method_fps, dict)
                else {}
            )
            raw_fps = data.get("fingerprints") or {}
            norm_fps = (
                {str(k): v for k, v in raw_fps.items()}
                if isinstance(raw_fps, dict)
                else {}
            )
            combined_fps = {**norm_phase_config_fps, **norm_method_fps, **norm_fps}

            usage_summary = None
            if data.get("usage_summary") is not None:
                try:
                    usage_summary = RunUsageSummary.model_validate(
                        data["usage_summary"]
                    )
                except ValidationError:
                    logger.warning(
                        "Ignoring invalid usage summary for run %s", safe_run_id
                    )

            return RunDetail(
                usage_summary=usage_summary,
                run_id=safe_run_id,
                status=status,
                created_at=created_at,
                completed_at=completed_at,
                duration_seconds=run_duration_s,
                pipeline_version=data.get("pipeline_version", "0.1.0"),
                schema_version=data.get("schema_version"),
                input_sources=input_sources,
                bib_sources=bib_sources,
                metadata=run_meta,
                structural_anchor=anchor_obj,
                primary_input=primary_input,
                models=models,
                artifact_count=artifact_count,
                size_bytes=size_bytes,
                reused_phase_count=sum(1 for p in phase_records if p.reused),
                total_phase_count=len(phase_records),
                tags=data.get("tags", []),
                parent_run_id=data.get("parent_run_id"),
                phase_records=phase_records,
                artifact_counts_by_kind=artifact_counts_by_kind,
                graph_schema=graph_schema,
                config_snapshot=sanitized_config,
                fingerprints=combined_fps,
                method_fingerprints=norm_method_fps,
                unresolved_count=0,
                failure=data.get("failure"),
                cancellation_reason=data.get("cancellation_reason"),
                langfuse_url=f"{self.langfuse_host}/traces?search={safe_run_id}",
                decision_metrics=decision_metrics_obj,
            )

        return self._with_heal(_op)

    def list_artifacts(self, run_id: str, kind: str | None = None) -> list[ArtifactRef]:
        """List indexed artifact metadata for a run without full payload decoding."""
        try:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
        except ValueError:
            return []

        def _op(conn: sqlite3.Connection) -> list[ArtifactRef]:
            self._sync_manifests_conn(conn)
            lineage = self._get_lineage_run_ids_conn(conn, safe_run_id)
            for rid in lineage:
                self._sync_run_artifacts_conn(conn, rid, force_scan_files=True)

            seen_keys: set[str] = set()
            refs: list[ArtifactRef] = []
            for rid in lineage:
                rows = conn.execute(
                    """
                    SELECT identity_key, artifact_id, kind, phase_name, created_at, file_size
                    FROM artifacts
                    WHERE run_id = ?
                    ORDER BY file_path
                    """,
                    (rid,),
                ).fetchall()
                for row in rows:
                    key = row["identity_key"] or row["artifact_id"]
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    if kind and row["kind"] != kind:
                        continue
                    refs.append(
                        ArtifactRef(
                            artifact_id=row["artifact_id"],
                            identity_key=row["identity_key"],
                            kind=row["kind"],
                            phase_name=row["phase_name"],
                            created_at=row["created_at"],
                            size_bytes=int(row["file_size"]),
                        )
                    )
            return refs

        return self._with_heal(_op)

    def list_documents(self, run_id: str) -> list[DocumentSummary]:
        """List ingested L1 source documents for a run (including inherited lineage)."""
        try:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
        except ValueError:
            return []

        def _op(conn: sqlite3.Connection) -> list[DocumentSummary]:
            self._sync_manifests_conn(conn)
            lineage = self._get_lineage_run_ids_conn(conn, safe_run_id)
            for rid in lineage:
                self._sync_run_artifacts_conn(conn, rid, force_scan_files=True)

            seen_docs: dict[str, DocumentSummary] = {}
            for rid in lineage:
                rows = conn.execute(
                    """
                    SELECT doc_id, title, format, source_path, chunk_count, l2_count, l3_count
                    FROM documents
                    WHERE run_id = ?
                    ORDER BY title, doc_id
                    """,
                    (rid,),
                ).fetchall()
                for row in rows:
                    did = row["doc_id"]
                    if did in seen_docs:
                        continue
                    seen_docs[did] = DocumentSummary(
                        doc_id=did,
                        title=row["title"],
                        format=row["format"],
                        source_path=row["source_path"],
                        chunk_count=int(row["chunk_count"]),
                        l2_count=int(row["l2_count"]),
                        l3_count=int(row["l3_count"]),
                    )
            return list(seen_docs.values())

        return self._with_heal(_op)

    def get_document(self, run_id: str, doc_id: str) -> DocumentDetail | None:
        """Load an L1 document with ordered chunks and L2/L3 span backlink anchors."""
        try:
            safe_run_id = validate_safe_identifier(run_id, "run_id")
        except ValueError:
            return None

        def _op(conn: sqlite3.Connection) -> DocumentDetail | None:
            self._sync_manifests_conn(conn)
            lineage = self._get_lineage_run_ids_conn(conn, safe_run_id)
            for rid in lineage:
                self._sync_run_artifacts_conn(conn, rid, force_scan_files=True)

            doc_row = None
            for rid in lineage:
                doc_row = conn.execute(
                    """
                    SELECT doc_id, title, format, source_path, chunk_count, l2_count, l3_count
                    FROM documents
                    WHERE run_id = ? AND doc_id = ?
                    """,
                    (rid, doc_id),
                ).fetchone()
                if doc_row is not None:
                    break

            if doc_row is None:
                return None

            chunks_by_id: dict[str, DocumentChunk] = {}
            backlinks_by_chunk: dict[str, list[DocumentBacklink]] = {}

            for rid in lineage:
                c_rows = conn.execute(
                    """
                    SELECT chunk_id, chunk_index, text, start_char, end_char, page
                    FROM chunks
                    WHERE run_id = ? AND doc_id = ?
                    ORDER BY chunk_index ASC, chunk_id ASC
                    """,
                    (rid, doc_id),
                ).fetchall()
                for cr in c_rows:
                    cid = cr["chunk_id"]
                    if cid not in chunks_by_id:
                        chunks_by_id[cid] = DocumentChunk(
                            chunk_id=cid,
                            chunk_index=int(cr["chunk_index"]),
                            text=cr["text"],
                            start_char=cr["start_char"],
                            end_char=cr["end_char"],
                            page=cr["page"],
                        )

                b_rows = conn.execute(
                    """
                    SELECT sb.chunk_id, sb.target_id, sb.layer, sb.target_type,
                           sb.label, sb.start_char, sb.end_char, sb.decision_tier
                    FROM span_backlinks sb
                    JOIN chunks c ON c.run_id = sb.run_id AND c.chunk_id = sb.chunk_id
                    WHERE sb.run_id = ? AND c.doc_id = ?
                    ORDER BY sb.layer ASC, sb.start_char ASC, sb.target_id ASC
                    """,
                    (rid, doc_id),
                ).fetchall()
                for br in b_rows:
                    cid = br["chunk_id"]
                    tier = br["decision_tier"]
                    norm_tier: Literal["system_1", "system_2", "legacy"] = (
                        "system_1"
                        if tier == "system_1"
                        else ("system_2" if tier == "system_2" else "legacy")
                    )
                    backlinks_by_chunk.setdefault(cid, []).append(
                        DocumentBacklink(
                            target_id=br["target_id"],
                            layer=int(br["layer"]),
                            target_type=br["target_type"],
                            label=br["label"],
                            start_char=br["start_char"],
                            end_char=br["end_char"],
                            decision_tier=norm_tier,
                        )
                    )

            ordered_chunks = sorted(
                chunks_by_id.values(),
                key=lambda c: (c.chunk_index, c.chunk_id),
            )
            for ch in ordered_chunks:
                ch.backlinks = backlinks_by_chunk.get(ch.chunk_id, [])

            return DocumentDetail(
                doc_id=doc_row["doc_id"],
                title=doc_row["title"],
                format=doc_row["format"],
                source_path=doc_row["source_path"],
                chunk_count=int(doc_row["chunk_count"]),
                l2_count=int(doc_row["l2_count"]),
                l3_count=int(doc_row["l3_count"]),
                chunks=ordered_chunks,
            )

        return self._with_heal(_op)

    def _ensure_all_synced_conn(self, conn: sqlite3.Connection) -> None:
        """Ensure all runs have their artifacts indexed when directory mtimes changed."""
        self._sync_manifests_conn(conn)
        rows = conn.execute(
            "SELECT run_id, art_dir_path, art_dir_mtime_ns, artifacts_synced FROM runs"
        ).fetchall()
        for row in rows:
            rid = row["run_id"]
            if row["artifacts_synced"] == 0:
                self._sync_run_artifacts_conn(conn, rid, force_scan_files=True)
                continue
            art_dir_path = row["art_dir_path"]
            if art_dir_path:
                try:
                    curr_mtime = Path(art_dir_path).stat().st_mtime_ns
                except OSError:
                    curr_mtime = -1
                if curr_mtime != row["art_dir_mtime_ns"]:
                    self._sync_run_artifacts_conn(conn, rid, force_scan_files=True)

    def search(
        self,
        query: str,
        run_id: str | None = None,
        layers: Sequence[int] | None = None,
        limit: int = 50,
    ) -> list[SearchHit]:
        """Search across L1 chunks, L2 entities, L3 atoms, and run manifests."""
        cleaned = query.strip()
        if not cleaned:
            return []
        safe_limit = max(1, min(limit, 200))
        target_layers = (
            {int(layer) for layer in layers} if layers is not None else {0, 1, 2, 3}
        )

        safe_run_id: str | None = None
        if run_id is not None:
            try:
                safe_run_id = validate_safe_identifier(run_id, "run_id")
            except ValueError:
                return []

        def _op(conn: sqlite3.Connection) -> list[SearchHit]:
            if safe_run_id is not None:
                self._sync_manifests_conn(conn)
                self._sync_run_artifacts_conn(conn, safe_run_id, force_scan_files=False)
            else:
                self._ensure_all_synced_conn(conn)

            hits_by_key: dict[tuple[str, int, str], SearchHit] = {}

            # 1. Exact ID / label matches
            if 0 in target_layers:
                run_sql = (
                    "SELECT run_id, status, primary_input FROM runs WHERE run_id = ?"
                )
                run_params: list[Any] = [cleaned]
                if safe_run_id is not None:
                    run_sql += " AND run_id = ?"
                    run_params.append(safe_run_id)
                for r in conn.execute(run_sql, run_params).fetchall():
                    key = (r["run_id"], 0, r["run_id"])
                    hits_by_key[key] = SearchHit(
                        id=r["run_id"],
                        run_id=r["run_id"],
                        layer=0,
                        kind="run",
                        title=r["primary_input"] or r["run_id"],
                        snippet=f"<mark>{r['run_id']}</mark> ({r['status']})",
                        score=1000.0,
                        match_type="exact",
                    )

            if 1 in target_layers:
                c_sql = (
                    "SELECT run_id, chunk_id, doc_id, text FROM chunks "
                    "WHERE chunk_id = ?"
                )
                c_params: list[Any] = [cleaned]
                if safe_run_id is not None:
                    c_sql += " AND run_id = ?"
                    c_params.append(safe_run_id)
                for r in conn.execute(c_sql, c_params).fetchall():
                    key = (r["run_id"], 1, r["chunk_id"])
                    hits_by_key[key] = SearchHit(
                        id=r["chunk_id"],
                        run_id=r["run_id"],
                        layer=1,
                        kind="chunk",
                        title=r["chunk_id"],
                        snippet=r["text"][:160],
                        score=1000.0,
                        doc_id=r["doc_id"],
                        chunk_id=r["chunk_id"],
                        match_type="exact",
                    )

            if 2 in target_layers:
                e_sql = (
                    "SELECT run_id, entity_id, label, entity_type, gloss FROM entities "
                    "WHERE entity_id = ? OR label = ? COLLATE NOCASE"
                )
                e_params: list[Any] = [cleaned, cleaned]
                if safe_run_id is not None:
                    e_sql += " AND run_id = ?"
                    e_params.append(safe_run_id)
                for r in conn.execute(e_sql, e_params).fetchall():
                    key = (r["run_id"], 2, r["entity_id"])
                    hits_by_key[key] = SearchHit(
                        id=r["entity_id"],
                        run_id=r["run_id"],
                        layer=2,
                        kind="entity",
                        title=r["label"],
                        snippet=r["gloss"]
                        or f"<mark>{r['label']}</mark> ({r['entity_type']})",
                        score=1000.0,
                        match_type="exact",
                    )

            if 3 in target_layers:
                a_sql = (
                    "SELECT run_id, atom_id, text, component_type, chunk_id FROM theory_atoms "
                    "WHERE atom_id = ?"
                )
                a_params: list[Any] = [cleaned]
                if safe_run_id is not None:
                    a_sql += " AND run_id = ?"
                    a_params.append(safe_run_id)
                for r in conn.execute(a_sql, a_params).fetchall():
                    key = (r["run_id"], 3, r["atom_id"])
                    title = (
                        r["text"][:80] + "..."
                        if len(r["text"]) > 80
                        else (r["text"] or r["atom_id"])
                    )
                    hits_by_key[key] = SearchHit(
                        id=r["atom_id"],
                        run_id=r["run_id"],
                        layer=3,
                        kind="theory_atom",
                        title=title,
                        snippet=r["text"][:160],
                        score=1000.0,
                        chunk_id=r["chunk_id"],
                        match_type="exact",
                    )

            # 2. FTS5 BM25 ranked search
            fts_query = _build_fts_query(cleaned)
            if fts_query and target_layers:
                sql = (
                    "SELECT run_id, layer, item_id, doc_id, kind, title, "
                    "snippet(fts_index, 6, '<mark>', '</mark>', '...', 24) AS snip, "
                    "bm25(fts_index) AS rank "
                    "FROM fts_index "
                    "WHERE fts_index MATCH ?"
                )
                params: list[Any] = [fts_query]
                if target_layers != {0, 1, 2, 3}:
                    placeholders = ",".join("?" for _ in target_layers)
                    sql += f" AND layer IN ({placeholders})"
                    params.extend(sorted(target_layers))
                if safe_run_id is not None:
                    sql += " AND run_id = ?"
                    params.append(safe_run_id)
                sql += " ORDER BY rank ASC LIMIT ?"
                params.append(safe_limit)

                for r in conn.execute(sql, params).fetchall():
                    key = (r["run_id"], int(r["layer"]), r["item_id"])
                    if key in hits_by_key:
                        continue
                    score = float(-r["rank"]) if r["rank"] is not None else 0.0
                    hits_by_key[key] = SearchHit(
                        id=r["item_id"],
                        run_id=r["run_id"],
                        layer=int(r["layer"]),
                        kind=r["kind"],
                        title=r["title"],
                        snippet=r["snip"] or r["title"],
                        score=score,
                        doc_id=r["doc_id"],
                        chunk_id=r["item_id"] if int(r["layer"]) == 1 else None,
                        match_type="bm25",
                    )

            ranked = sorted(
                hits_by_key.values(),
                key=lambda h: (1 if h.match_type == "exact" else 0, h.score),
                reverse=True,
            )
            return ranked[:safe_limit]

        return self._with_heal(_op)

    def invalidate_run(self, run_id: str) -> None:
        """Mark a run's indexed manifest/artifacts as needing refresh."""

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE runs SET manifest_mtime_ns = -1, artifacts_synced = 0 WHERE run_id = ?",
                (run_id,),
            )
            conn.commit()

        self._with_heal(_op)
