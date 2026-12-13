"""Tests for scalable GraphView projection budgets and deterministic ranking."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from httpx import ASGITransport, AsyncClient


def _seed_large_graph_run(tmp_path: Path, node_count: int = 2600) -> tuple[Path, Path]:
    """Create a run with > 2500 L2 entities and degree-differentiated edges."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    artifacts_dir.mkdir()

    manifest = {
        "run_id": "run_large",
        "status": "completed",
        "created_at": datetime.now(UTC).isoformat(),
        "pipeline_version": "0.1.0",
        "schema_version": "v1",
        "phase_records": [],
        "config_snapshot": {},
    }
    (runs_dir / "run_large.json").write_text(json.dumps(manifest), encoding="utf-8")

    art_dir = artifacts_dir / "run_large"
    art_dir.mkdir()

    for i in range(node_count):
        env = {
            "artifact_id": f"ent-{i:04d}",
            "identity_key": f"entity:{i:04d}",
            "kind": "linked_entity",
            "payload": {
                "entity_id": f"ent-{i:04d}",
                "canonical_name": f"Entity {i:04d}",
                "entity_type": "Concept",
            },
        }
        (art_dir / f"ent_{i:04d}.json").write_text(json.dumps(env), encoding="utf-8")

    # Give ent-0000 high degree so it is always retained under salience_degree
    for j in range(1, 20):
        rel = {
            "artifact_id": f"rel-{j:04d}",
            "identity_key": f"rel:{j:04d}",
            "kind": "global_relation",
            "payload": {
                "relation_id": f"rel-{j:04d}",
                "subject_entity_id": "ent-0000",
                "object_entity_id": f"ent-{j:04d}",
                "predicate": "SUPPORTS",
                "confidence": 0.9,
            },
        }
        (art_dir / f"rel_{j:04d}.json").write_text(json.dumps(rel), encoding="utf-8")

    return runs_dir, artifacts_dir


@pytest.mark.asyncio
async def test_graph_projection_default_2500_budget_and_deterministic_truncation(
    tmp_path: Path,
) -> None:
    """Default budget is 2500, reports total_nodes/total_edges, and truncates deterministically."""
    assert StudioSettings().node_budget == 2500

    runs_dir, artifacts_dir = _seed_large_graph_run(tmp_path, node_count=2600)
    app = create_app(StudioSettings(runs_dir=runs_dir, artifacts_dir=artifacts_dir))

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp1 = await client.get("/api/runs/run_large/graph")
        assert resp1.status_code == 200
        g1 = resp1.json()
        assert len(g1["nodes"]) == 2500
        assert g1["total_nodes"] == 2600
        assert g1["total_edges"] == 19
        assert g1["truncated"] is True
        assert g1["dropped_count"] == 100
        assert g1["ranking_strategy"] == "salience_degree"
        assert g1["nodes"][0]["id"] == "ent-0000"

        # Deterministic ordering on repeated call
        resp2 = await client.get("/api/runs/run_large/graph")
        g2 = resp2.json()
        assert [n["id"] for n in g1["nodes"]] == [n["id"] for n in g2["nodes"]]

        # Configurable up to 10000 without truncation
        resp_full = await client.get(
            "/api/runs/run_large/graph",
            params={"budget": 3000, "ranking_strategy": "layer_balanced"},
        )
        assert resp_full.status_code == 200
        g_full = resp_full.json()
        assert len(g_full["nodes"]) == 2600
        assert g_full["truncated"] is False
        assert g_full["dropped_count"] == 0
        assert g_full["ranking_strategy"] == "layer_balanced"
