"""Tests for SQLite WAL + FTS5 catalog index, incremental invalidation, and warm latency."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from episteme_studio.adapters.artifact_reader import ArtifactReader


def _write_run(
    runs_dir: Path,
    artifacts_dir: Path,
    run_id: str,
    created_at: datetime,
    envelopes: list[dict],
    parent_run_id: str | None = None,
) -> Path:
    """Write a synthetic run manifest and its artifact envelopes."""
    manifest = {
        "run_id": run_id,
        "status": "completed",
        "created_at": created_at.isoformat(),
        "completed_at": (created_at + timedelta(seconds=5)).isoformat(),
        "pipeline_version": "0.1.0",
        "schema_version": "v1",
        "parent_run_id": parent_run_id,
        "input_sources": [f"corpus/{run_id}.md"],
        "phase_records": [
            {
                "ordinal": 1,
                "phase_name": "Ingestion",
                "status": "completed",
                "artifact_count": len(envelopes),
            }
        ],
        "config_snapshot": {"llm_model": "gpt-4o-mini"},
    }
    manifest_path = runs_dir / f"{run_id}.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    run_art_dir = artifacts_dir / run_id
    run_art_dir.mkdir(parents=True, exist_ok=True)
    for idx, env in enumerate(envelopes):
        art_path = run_art_dir / f"artifact_{idx:04d}.json"
        art_path.write_text(json.dumps(env), encoding="utf-8")
    return manifest_path


def test_catalog_index_cold_build_and_incremental_invalidation(tmp_path: Path) -> None:
    """Cold build creates WAL SQLite index and incremental mtime updates refresh entries."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    artifacts_dir.mkdir()

    now = datetime.now(UTC)
    _write_run(
        runs_dir,
        artifacts_dir,
        "run_alpha",
        now,
        [
            {
                "artifact_id": "chunk-1",
                "identity_key": "chunk:1",
                "kind": "chunk",
                "payload": {
                    "chunk_id": "chunk-1",
                    "document_id": "doc-1",
                    "sequence_index": 0,
                    "text": "Epistemic justification requires coherent evidence.",
                },
            }
        ],
    )

    reader = ArtifactReader(runs_dir=runs_dir, artifacts_dir=artifacts_dir)
    try:
        runs = reader.list_runs()
        assert len(runs) == 1
        assert runs[0].run_id == "run_alpha"

        db_path = artifacts_dir / ".studio_index.sqlite"
        assert db_path.is_file()

        # Verify WAL mode is active
        conn = sqlite3.connect(str(db_path))
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        conn.close()
        assert mode.lower() == "wal"

        # Modify artifact file mtime/content in place and verify incremental refresh
        art_file = artifacts_dir / "run_alpha" / "artifact_0000.json"
        updated_env = {
            "artifact_id": "chunk-1",
            "identity_key": "chunk:1",
            "kind": "chunk",
            "payload": {
                "chunk_id": "chunk-1",
                "document_id": "doc-1",
                "sequence_index": 0,
                "text": "Updated hermeneutic coherence claim.",
            },
        }
        art_file.write_text(json.dumps(updated_env), encoding="utf-8")
        future_ns = time.time_ns() + 1_000_000_000
        os.utime(art_file, ns=(future_ns, future_ns))

        envelopes = reader._collect_run_envelopes("run_alpha")
        assert len(envelopes) == 1
        assert (
            envelopes[0][0]["payload"]["text"] == "Updated hermeneutic coherence claim."
        )
    finally:
        reader.close()


def test_catalog_index_lineage_resolution_and_bm25_ranking(tmp_path: Path) -> None:
    """Lineage deduplicates nearest-first and BM25 + exact-ID search ranks hits."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    artifacts_dir.mkdir()

    now = datetime.now(UTC)
    _write_run(
        runs_dir,
        artifacts_dir,
        "run_parent",
        now,
        [
            {
                "artifact_id": "ent-parent",
                "identity_key": "entity:shared",
                "kind": "linked_entity",
                "payload": {
                    "entity_id": "ent-shared",
                    "canonical_name": "Old Label",
                    "entity_type": "Concept",
                    "description": "Parent description",
                },
            },
            {
                "artifact_id": "atom-1",
                "identity_key": "atom:1",
                "kind": "theory_atom",
                "payload": {
                    "component_id": "atom-1",
                    "chunk_id": "chunk-1",
                    "component_type": "BasicAxiom",
                    "text": "Conservation of energy holds in closed systems.",
                },
            },
        ],
    )
    _write_run(
        runs_dir,
        artifacts_dir,
        "run_child",
        now + timedelta(seconds=10),
        [
            {
                "artifact_id": "ent-child",
                "identity_key": "entity:shared",
                "kind": "linked_entity",
                "payload": {
                    "entity_id": "ent-shared",
                    "canonical_name": "Thermodynamic Equilibrium",
                    "entity_type": "TheoreticalConstruct",
                    "description": "Child override description",
                },
            }
        ],
        parent_run_id="run_parent",
    )

    reader = ArtifactReader(runs_dir=runs_dir, artifacts_dir=artifacts_dir)
    try:
        child_envelopes = reader._collect_run_envelopes("run_child")
        keys = {env["identity_key"]: env for env, _ in child_envelopes}
        assert set(keys.keys()) == {"entity:shared", "atom:1"}
        assert (
            keys["entity:shared"]["payload"]["canonical_name"]
            == "Thermodynamic Equilibrium"
        )

        # Exact ID search ranks first
        exact_hits = reader.search("ent-shared", run_id="run_child")
        assert exact_hits
        assert exact_hits[0].id == "ent-shared"
        assert exact_hits[0].match_type == "exact"

        # BM25 search across L3 atoms
        bm25_hits = reader.search("Conservation energy", layers=[3])
        assert bm25_hits
        assert bm25_hits[0].id == "atom-1"
        assert bm25_hits[0].layer == 3
        assert "<mark>" in bm25_hits[0].snippet
    finally:
        reader.close()


def test_catalog_index_self_healing_on_corrupt_and_missing_db(tmp_path: Path) -> None:
    """Missing or corrupt .studio_index.sqlite rebuilds transparently without error."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    artifacts_dir.mkdir()

    _write_run(
        runs_dir,
        artifacts_dir,
        "run_heal",
        datetime.now(UTC),
        [
            {
                "artifact_id": "chunk-heal",
                "identity_key": "chunk:heal",
                "kind": "chunk",
                "payload": {
                    "chunk_id": "chunk-heal",
                    "document_id": "doc-heal",
                    "sequence_index": 0,
                    "text": "Self-healing database verification.",
                },
            }
        ],
    )

    reader = ArtifactReader(runs_dir=runs_dir, artifacts_dir=artifacts_dir)
    try:
        assert len(reader.list_runs()) == 1
        db_path = artifacts_dir / ".studio_index.sqlite"

        # Corrupt the SQLite file on disk
        reader.close()
        db_path.write_bytes(b"NOT A VALID SQLITE DATABASE FILE")

        runs = reader.list_runs()
        assert len(runs) == 1
        assert runs[0].run_id == "run_heal"

        # Delete the SQLite file on disk
        reader.close()
        db_path.unlink()

        hits = reader.search("verification")
        assert len(hits) == 1
        assert hits[0].id == "chunk-heal"
    finally:
        reader.close()


def test_catalog_index_warm_read_benchmark_50_runs_10k_envelopes(
    tmp_path: Path,
) -> None:
    """Warm list_runs() and search() complete in < 25 ms on 50 runs / 10,000 envelopes."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    artifacts_dir.mkdir()

    base_time = datetime.now(UTC)
    for r_idx in range(50):
        run_id = f"run_{r_idx:03d}"
        envelopes = [
            {
                "artifact_id": f"{run_id}-c-{e_idx}",
                "identity_key": f"chunk:{run_id}:{e_idx}",
                "kind": "chunk",
                "payload": {
                    "chunk_id": f"{run_id}-c-{e_idx}",
                    "document_id": f"doc-{r_idx}",
                    "sequence_index": e_idx,
                    "text": f"Paragraph {e_idx} discussing epistemology and defeasible logic in run {r_idx}.",
                },
            }
            for e_idx in range(200)
        ]
        _write_run(
            runs_dir,
            artifacts_dir,
            run_id,
            base_time + timedelta(seconds=r_idx),
            envelopes,
        )

    reader = ArtifactReader(runs_dir=runs_dir, artifacts_dir=artifacts_dir)
    try:
        # Cold build
        cold_runs = reader.list_runs()
        assert len(cold_runs) == 50
        _ = reader.search("defeasible", limit=20)

        # Warm list_runs()
        t0 = time.perf_counter()
        warm_runs = reader.list_runs()
        list_ms = (time.perf_counter() - t0) * 1000.0
        assert len(warm_runs) == 50
        assert list_ms < 25.0, (
            f"Warm list_runs() took {list_ms:.2f} ms (target < 25 ms)"
        )

        # Warm search()
        t1 = time.perf_counter()
        hits = reader.search("defeasible", limit=20)
        search_ms = (time.perf_counter() - t1) * 1000.0
        assert len(hits) == 20
        assert search_ms < 25.0, (
            f"Warm search() took {search_ms:.2f} ms (target < 25 ms)"
        )
    finally:
        reader.close()
