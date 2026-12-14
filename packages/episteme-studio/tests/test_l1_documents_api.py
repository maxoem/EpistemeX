"""Tests for L1 document grounding endpoints and unified search API in read-only mode."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from httpx import ASGITransport, AsyncClient


def _seed_l1_run(tmp_path: Path) -> tuple[Path, Path]:
    """Create a fixture run with documents, ordered chunks, and L2/L3 backlinks."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    artifacts_dir.mkdir()

    manifest = {
        "run_id": "run_l1_test",
        "status": "completed",
        "created_at": datetime.now(UTC).isoformat(),
        "pipeline_version": "0.1.0",
        "schema_version": "v1",
        "input_sources": ["papers/newton.md"],
        "phase_records": [],
        "config_snapshot": {},
    }
    (runs_dir / "run_l1_test.json").write_text(json.dumps(manifest), encoding="utf-8")

    art_dir = artifacts_dir / "run_l1_test"
    art_dir.mkdir()

    envelopes = [
        {
            "artifact_id": "doc-newton",
            "identity_key": "doc:newton",
            "kind": "document",
            "payload": {
                "document_id": "doc-newton",
                "title": "Principia Excerpt",
                "source_path": "papers/newton.md",
            },
        },
        {
            "artifact_id": "chunk-1",
            "identity_key": "chunk:1",
            "kind": "chunk",
            "payload": {
                "chunk_id": "chunk-1",
                "document_id": "doc-newton",
                "sequence_index": 1,
                "text": "Every body perseveres in its state of rest.",
                "text_anchor": {"char_start": 40, "char_end": 83, "page": 2},
            },
        },
        {
            "artifact_id": "chunk-0",
            "identity_key": "chunk:0",
            "kind": "chunk",
            "payload": {
                "chunk_id": "chunk-0",
                "document_id": "doc-newton",
                "sequence_index": 0,
                "text": "Absolute space remains always similar and immovable.",
                "text_anchor": {"char_start": 0, "char_end": 52, "page": 1},
            },
        },
        {
            "artifact_id": "ent-space",
            "identity_key": "entity:space",
            "kind": "linked_entity",
            "payload": {
                "entity_id": "ent-space",
                "canonical_name": "Absolute space",
                "entity_type": "TheoreticalConstruct",
                "source_chunk_ids": ["chunk-0"],
                "description": "Newtonian spatial frame.",
                "decision_tier": "system_1",
            },
        },
        {
            "artifact_id": "mention-space",
            "identity_key": "mention:space",
            "kind": "entity_mention",
            "payload": {
                "mention_id": "m-1",
                "chunk_id": "chunk-0",
                "entity_id": "ent-space",
                "surface_form": "Absolute space",
                "entity_type": "TheoreticalConstruct",
                "start_char": 0,
                "end_char": 14,
            },
        },
        {
            "artifact_id": "atom-inertia",
            "identity_key": "atom:inertia",
            "kind": "theory_atom",
            "payload": {
                "component_id": "atom-inertia",
                "chunk_id": "chunk-1",
                "component_type": "BasicAxiom",
                "scope_type": "Essentieller Allsatz",
                "text": "Every body perseveres in its state of rest.",
                "decision_tier": "system_2",
            },
        },
    ]
    for idx, env in enumerate(envelopes):
        (art_dir / f"env_{idx}.json").write_text(json.dumps(env), encoding="utf-8")

    return runs_dir, artifacts_dir


@pytest.mark.asyncio
async def test_l1_documents_and_search_endpoints_readonly(tmp_path: Path) -> None:
    """L1 documents, ordered chunks, backlinks, and /api/search work in read-only mode."""
    runs_dir, artifacts_dir = _seed_l1_run(tmp_path)
    settings = StudioSettings(
        runs_dir=runs_dir,
        artifacts_dir=artifacts_dir,
        read_only=True,
    )
    app = create_app(settings)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        docs_resp = await client.get("/api/runs/run_l1_test/documents")
        assert docs_resp.status_code == 200
        docs = docs_resp.json()
        assert len(docs) == 1
        assert docs[0]["doc_id"] == "doc-newton"
        assert docs[0]["format"] == "markdown"
        assert docs[0]["chunk_count"] == 2
        assert docs[0]["l2_count"] == 1
        assert docs[0]["l3_count"] == 1

        detail_resp = await client.get("/api/runs/run_l1_test/documents/doc-newton")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        chunks = detail["chunks"]
        assert [c["chunk_id"] for c in chunks] == ["chunk-0", "chunk-1"]
        assert chunks[0]["page"] == 1
        assert chunks[1]["start_char"] == 40
        assert chunks[0]["backlinks"][0]["target_id"] == "ent-space"
        assert chunks[0]["backlinks"][0]["layer"] == 2
        assert chunks[0]["backlinks"][0]["start_char"] == 0
        assert chunks[0]["backlinks"][0]["end_char"] == 14
        assert chunks[0]["backlinks"][0]["decision_tier"] == "system_1"

        assert chunks[1]["backlinks"][0]["target_id"] == "atom-inertia"
        assert chunks[1]["backlinks"][0]["layer"] == 3
        assert chunks[1]["backlinks"][0]["decision_tier"] == "system_2"

        # Unified search across L1, L2, L3
        search_resp = await client.get(
            "/api/search",
            params={"q": "perseveres", "run_id": "run_l1_test", "layers": "1,3"},
        )
        assert search_resp.status_code == 200
        s_data = search_resp.json()
        assert s_data["total"] >= 2
        hit_ids = {h["id"] for h in s_data["hits"]}
        assert {"chunk-1", "atom-inertia"}.issubset(hit_ids)
        assert any("<mark>" in h["snippet"] for h in s_data["hits"])

        # Missing document returns 404
        missing_doc = await client.get("/api/runs/run_l1_test/documents/missing")
        assert missing_doc.status_code == 404
