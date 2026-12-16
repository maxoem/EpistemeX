"""Tests for Studio TBox validation and ABox violation aggregation endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from episteme_studio.adapters.artifact_reader import ArtifactReader
from episteme_studio.adapters.engine_storage import FileEngineSettingsStorage
from episteme_studio.api.deps import get_engine_settings_service
from episteme_studio.app import create_app
from episteme_studio.services.engine_settings_service import EngineSettingsService
from episteme_studio.settings import StudioSettings
from fastapi.testclient import TestClient


def _build_client(tmp_path: Path) -> tuple[TestClient, Path]:
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    storage_path = tmp_path / "engine_settings.json"
    reader = ArtifactReader(runs_dir=runs_dir, artifacts_dir=artifacts_dir)
    service = EngineSettingsService(
        storage=FileEngineSettingsStorage(storage_path),
        reader=reader,
        settings=StudioSettings(runs_dir=runs_dir, artifacts_dir=artifacts_dir),
    )
    app = create_app(StudioSettings(runs_dir=runs_dir, artifacts_dir=artifacts_dir))
    app.dependency_overrides[get_engine_settings_service] = lambda: service
    return TestClient(app), runs_dir


def test_post_ontology_validate_returns_tbox_diagnostics(tmp_path: Path) -> None:
    """POST /api/engine/ontology/validate runs pure validate_schema on draft schemas."""
    client, _ = _build_client(tmp_path)
    draft = {
        "node_types": ["Concept"],
        "node_definitions": {},
        "relation_types": ["SUPPORTS"],
        "relation_definitions": {"SUPPORTS": "Support"},
        "component_types": ["Claim"],
        "component_definitions": {"Claim": "Claim"},
        "component_partitions": {},
        "argument_relation_types": [],
        "argument_relation_definitions": {},
        "symmetric_relations": [],
        "relation_polarities": {"SUPPORTS": 1},
        "inverse_relations": {},
    }
    resp = client.post("/api/engine/ontology/validate", json={"schema_config": draft})
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is True
    assert body["warning_count"] == 2
    codes = {d["code"] for d in body["diagnostics"]}
    assert codes == {"MISSING_DEFINITION", "MISSING_COMPONENT_PARTITION"}

    bad_resp = client.post(
        "/api/engine/ontology/validate",
        json={"schema_config": {"node_types": "not-a-list"}},
    )
    assert bad_resp.status_code == 422


def test_get_ontology_violations_aggregates_from_run_artifacts(
    tmp_path: Path,
) -> None:
    """GET /api/engine/ontology/violations aggregates validation_violations.json and events.jsonl."""
    client, runs_dir = _build_client(tmp_path)
    run_a = runs_dir / "run_a"
    run_a.mkdir()
    (runs_dir / "run_a.json").write_text(
        json.dumps(
            {
                "run_id": "run_a",
                "status": "completed",
                "created_at": "2026-12-16T08:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    (run_a / "validation_violations.json").write_text(
        json.dumps(
            {
                "run_id": "run_a",
                "total": 2,
                "violations": [
                    {
                        "rule_name": "direct_disjointness",
                        "source_id": "a1",
                        "target_id": "a2",
                        "description": "Conflict",
                        "severity": "error",
                        "item_type": "arg_relation",
                        "schema_fingerprint": "fp_1",
                    },
                    {
                        "rule_name": "type_constraints",
                        "source_id": "a3",
                        "target_id": "a3",
                        "description": "Bad type",
                        "severity": "warning",
                        "item_type": "component",
                        "schema_fingerprint": "fp_1",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    run_b = runs_dir / "run_b"
    run_b.mkdir()
    (runs_dir / "run_b.json").write_text(
        json.dumps(
            {
                "run_id": "run_b",
                "status": "completed",
                "created_at": "2026-12-16T09:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    (run_b / "events.jsonl").write_text(
        json.dumps(
            {
                "event_type": "ValidationViolationDetected",
                "rule_name": "direct_disjointness",
                "source_id": "b1",
                "target_id": "b2",
                "description": "Conflict B",
                "severity": "error",
                "item_type": "arg_relation",
                "schema_fingerprint": "fp_2",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    resp = client.get("/api/engine/ontology/violations")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_violations"] == 3
    assert data["runs_inspected"] == 2
    assert data["by_severity"] == {"error": 2, "warning": 1}
    assert data["by_rule"][0]["rule_name"] == "direct_disjointness"
    assert data["by_rule"][0]["count"] == 2

    filtered = client.get(
        "/api/engine/ontology/violations", params={"schema_fingerprint": "fp_2"}
    )
    assert filtered.status_code == 200
    assert filtered.json()["total_violations"] == 1


def test_demo_mode_exposes_festinger_revisions_diagnostics_and_violations(
    tmp_path: Path,
) -> None:
    """Demo mode seeds Festinger ontology revision history, constraints, diagnostics, and violations."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    app = create_app(
        StudioSettings(
            demo_mode=True,
            runs_dir=runs_dir,
            artifacts_dir=artifacts_dir,
        )
    )
    with TestClient(app) as client:
        revs_resp = client.get("/api/engine/ontology/revisions")
        assert revs_resp.status_code == 200
        revs = revs_resp.json()
        assert len(revs) == 3
        revisions_have_diffs = [r for r in revs[1:] if r["diffs"]]
        assert len(revisions_have_diffs) == 2
        head_rev = revs[-1]
        assert head_rev["run_count"] == 1
        head_fp = head_rev["schema_fingerprint"]

        settings_resp = client.get("/api/engine/settings")
        assert settings_resp.status_code == 200
        settings_body = settings_resp.json()
        assert settings_body["schema_revision_id"] == head_rev["revision_id"]
        schema_cfg = settings_body["schema_config"]
        assert "INDUCES_DISSONANCE" in schema_cfg["domain_range_constraints"]
        assert schema_cfg["disjoint_relations"] == [
            ["SUPPORTS", "REFUTES"],
            ["SUPPORTS_ARG", "ATTACKS"],
        ]
        assert "MEASURED_BY" in schema_cfg["functional_relations"]
        assert "GENERATES_DISSONANCE" in schema_cfg["predicate_aliases"]

        val_resp = client.post(
            "/api/engine/ontology/validate",
            json={"schema_config": schema_cfg},
        )
        assert val_resp.status_code == 200
        val_body = val_resp.json()
        assert val_body["valid"] is True
        assert val_body["error_count"] == 0
        assert val_body["warning_count"] == 2
        assert {(d["code"], d["item_id"]) for d in val_body["diagnostics"]} == {
            ("MISSING_DEFINITION", "CognitiveState"),
            ("MISSING_COMPONENT_PARTITION", "Hypothesis"),
        }

        viol_resp = client.get(
            "/api/engine/ontology/violations",
            params={"schema_fingerprint": head_fp},
        )
        assert viol_resp.status_code == 200
        viol_body = viol_resp.json()
        assert viol_body["total_violations"] == 5
        assert viol_body["by_severity"] == {"error": 4, "warning": 1}
        assert {r["rule_name"] for r in viol_body["by_rule"]} == {
            "direct_disjointness",
            "transitive_disjointness",
            "domain_range_conformance",
            "type_constraints",
            "functional_cardinality",
        }
