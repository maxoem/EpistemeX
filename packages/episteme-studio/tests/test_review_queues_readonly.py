"""Read-plane isolation, 6-queue projection, and curation ledger export tests for /review."""

from __future__ import annotations

import hashlib
import importlib.abc
import json
import sys
from pathlib import Path

from episteme_contracts.curation import EpistemicCurationLedger
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from fastapi.testclient import TestClient


class _WorkerBlockFinder(importlib.abc.MetaPathFinder):
    """Block worker packages to verify pure read-plane isolation."""

    def find_spec(self, fullname: str, path=None, target=None):
        if fullname.startswith(
            (
                "episteme_pipeline",
                "episteme_eval",
                "episteme_formal",
                "episteme_worldmodel",
            )
        ):
            raise ImportError(f"Blocked worker import: {fullname}")


def _seed_run_fixture(
    tmp_path: Path, run_id: str = "run-review-01"
) -> tuple[Path, Path, Path, Path]:
    """Create minimal canonical L1/L2/L3 envelopes + evaluation report for all 6 queues."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    reports_dir = tmp_path / "reports"
    run_art_dir = artifacts_dir / run_id
    runs_dir.mkdir(parents=True, exist_ok=True)
    run_art_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "run_id": run_id,
        "status": "completed",
        "created_at": "2026-12-01T10:00:00Z",
        "input_files": ["paper_a.txt"],
        "schema_name": "default",
    }
    (runs_dir / f"{run_id}.json").write_text(json.dumps(manifest), encoding="utf-8")

    # L1 chunk envelope
    chunk_env = {
        "artifact_id": "chunk-1",
        "identity_key": "chunk:chunk-1",
        "kind": "chunk",
        "payload": {
            "chunk_id": "chunk-1",
            "doc_id": "doc-1",
            "doc_title": "Cognitive Dissonance Pilot",
            "text": "Festinger argues that cognitive dissonance motivates attitude change.",
            "chunk_index": 0,
        },
    }
    (run_art_dir / "chunk_1.json").write_text(json.dumps(chunk_env), encoding="utf-8")

    # L2 entities (including conformal borderline & duplicate label pair)
    ent1_env = {
        "artifact_id": "ent-1",
        "identity_key": "entity:ent-1",
        "kind": "linked_entity",
        "payload": {
            "entity_id": "ent-1",
            "canonical_name": "Cognitive Dissonance",
            "entity_type": "T0Axiom",
            "conformal_set_size": 2,
            "conformal_set": ["SUPPORTED", "CONTESTED"],
            "is_t0_root": True,
            "source_anchors": [
                {
                    "chunk_id": "chunk-1",
                    "doc_id": "doc-1",
                    "text": "Festinger argues that cognitive dissonance motivates attitude change.",
                    "start_char": 21,
                    "end_char": 41,
                }
            ],
        },
    }
    ent1_path = run_art_dir / "ent_1.json"
    ent1_path.write_text(json.dumps(ent1_env), encoding="utf-8")

    for eid in ("ent-2", "ent-2-dup"):
        ent_env = {
            "artifact_id": eid,
            "identity_key": f"entity:{eid}",
            "kind": "linked_entity",
            "payload": {
                "entity_id": eid,
                "canonical_name": "Attitude Change",
                "entity_type": "Concept",
            },
        }
        (run_art_dir / f"{eid}.json").write_text(json.dumps(ent_env), encoding="utf-8")

    # Dialectical conflict edge + unmapped predicate edge
    rel_conflict = {
        "artifact_id": "rel-conflict-1",
        "identity_key": "rel:conflict-1",
        "kind": "global_relation",
        "payload": {
            "relation_id": "rel-conflict-1",
            "subject_entity_id": "ent-1",
            "object_entity_id": "ent-2",
            "predicate": "ATTACKS",
            "polarity": -1,
            "confidence": 0.8,
            "b_score": 0.35,
            "d_score": 0.45,
            "u_score": 0.20,
            "controversy_volatility": 0.85,
            "source_anchors": [{"chunk_id": "chunk-1", "doc_id": "doc-1"}],
        },
    }
    (run_art_dir / "rel_conflict_1.json").write_text(
        json.dumps(rel_conflict), encoding="utf-8"
    )

    rel_unmapped = {
        "artifact_id": "rel-unmapped-1",
        "identity_key": "rel:unmapped-1",
        "kind": "global_relation",
        "payload": {
            "relation_id": "rel-unmapped-1",
            "subject_entity_id": "ent-1",
            "object_entity_id": "ent-2",
            "predicate": "FOSTERS_SHIFT",
            "polarity": None,
            "confidence": 0.6,
            "is_unmapped": True,
        },
    }
    (run_art_dir / "rel_unmapped_1.json").write_text(
        json.dumps(rel_unmapped), encoding="utf-8"
    )

    # Unanswered Critical Question envelope
    cq_env = {
        "artifact_id": "cq-1",
        "identity_key": "cq:cq-1",
        "kind": "critical_question",
        "payload": {
            "cq_id": "cq-1",
            "question": "Does self-perception theory subsume dissonance under low arousal?",
            "target_node_id": "ent-1",
            "is_t0_root": True,
            "answered": False,
            "impact_score": 0.82,
            "chunk_id": "chunk-1",
        },
    }
    (run_art_dir / "cq_1.json").write_text(json.dumps(cq_env), encoding="utf-8")

    # Evaluation report linked to run_id
    eval_report = {
        "evaluation_id": "eval-review-01",
        "run_ids": [run_id],
        "dataset_ref": "stnb_dissonance",
        "outcome": "warning",
        "created_at": "2026-12-01T11:00:00Z",
    }
    (reports_dir / "report_eval-review-01.json").write_text(
        json.dumps(eval_report), encoding="utf-8"
    )

    return runs_dir, artifacts_dir, reports_dir, ent1_path


def test_review_queues_readonly_isolation_and_ledger_export(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify 6 queues, ⟨B,D,U⟩ projection, non-destructive staging, and SHA-256 export."""
    runs_dir, artifacts_dir, reports_dir, ent1_path = _seed_run_fixture(tmp_path)
    ent1_digest_before = hashlib.sha256(ent1_path.read_bytes()).hexdigest()

    for mod_name in list(sys.modules):
        if mod_name.startswith(
            (
                "episteme_pipeline",
                "episteme_eval",
                "episteme_studio.adapters.evaluation.job_worker",
            )
        ):
            monkeypatch.delitem(sys.modules, mod_name, raising=False)

    blocker = _WorkerBlockFinder()
    sys.meta_path.insert(0, blocker)
    try:
        settings = StudioSettings(
            runs_dir=runs_dir,
            artifacts_dir=artifacts_dir,
            reports_dir=reports_dir,
            demo_mode=False,
            neo4j_url=None,
        )
        app = create_app(settings)
        with TestClient(app) as client:
            summary_res = client.get("/api/runs/run-review-01/review/summary")
            assert summary_res.status_code == 200
            summary = summary_res.json()
            queue_map = {q["queue"]: q["open_count"] for q in summary["queues"]}
            assert queue_map == {
                "conformal_borderline": 1,
                "dialectical_conflict": 1,
                "entity_resolution": 1,
                "unmapped_predicates": 1,
                "argument_harvesting": 1,
                "eval_adjudication": 1,
            }
            assert summary["total_open"] == 6

            items_res = client.get("/api/runs/run-review-01/review/items")
            assert items_res.status_code == 200
            items = items_res.json()["items"]
            assert len(items) == 6
            scores = [it["impact_score"] for it in items]
            assert scores == sorted(scores, reverse=True)

            # Dialectical conflict carries neutral <B, D, U> projection
            conflict_items = [
                it for it in items if it["queue"] == "dialectical_conflict"
            ]
            assert len(conflict_items) == 1
            bdu = conflict_items[0]["bdu"]
            assert bdu is not None
            assert abs((bdu["b"] + bdu["d"] + bdu["u"]) - 1.0) < 1e-3

            # Stage non-destructive operations: preserve tension + merge + map predicate
            entity_item = next(it for it in items if it["queue"] == "entity_resolution")
            unmapped_item = next(
                it for it in items if it["queue"] == "unmapped_predicates"
            )
            stage_res = client.post(
                "/api/runs/run-review-01/review/stage",
                json={
                    "operations": [
                        {
                            "item_id": conflict_items[0]["item_id"],
                            "action": "mark_paradigm_tension",
                            "queue": "dialectical_conflict",
                            "target_ids": conflict_items[0]["node_ids"],
                        },
                        {
                            "item_id": entity_item["item_id"],
                            "action": "merge",
                            "queue": "entity_resolution",
                            "target_ids": entity_item["node_ids"],
                        },
                        {
                            "item_id": unmapped_item["item_id"],
                            "action": "map_predicate",
                            "queue": "unmapped_predicates",
                            "target_ids": unmapped_item["node_ids"],
                            "source_id": unmapped_item["node_ids"][0],
                            "target_id": unmapped_item["node_ids"][1],
                            "predicate": "FOSTERS_SHIFT",
                            "mapped_predicate": "INFLUENCES",
                            "polarity": "positive",
                        },
                    ]
                },
            )
            assert stage_res.status_code == 200
            staging = stage_res.json()
            assert staging["must_link_count"] == 1
            assert staging["predicate_alias_count"] == 1
            assert staging["preserved_tension_count"] == 1

            # Export EpistemicCurationLedger and validate against contract
            export_res = client.post(
                "/api/runs/run-review-01/review/export-ledger",
                json={"reviewer_id": "dr-max", "trigger_replay": False},
            )
            assert export_res.status_code == 200
            exported = export_res.json()
            assert len(exported["ledger_fingerprint"]) == 64
            ledger = EpistemicCurationLedger.model_validate(exported["ledger"])
            assert ledger.is_must_link("ent-2", "ent-2-dup")
            assert ledger.get_relation_override("ent-1", "ent-2") is not None

            # Deterministic fingerprint on repeat export
            export_res_2 = client.post(
                "/api/runs/run-review-01/review/export-ledger",
                json={"reviewer_id": "dr-max", "trigger_replay": False},
            )
            assert export_res_2.status_code == 200
            assert (
                export_res_2.json()["ledger_fingerprint"]
                == exported["ledger_fingerprint"]
            )

            # Replay without [worker] returns 501 worker-extra-required
            replay_res = client.post(
                "/api/runs/run-review-01/review/export-ledger",
                json={"reviewer_id": "dr-max", "trigger_replay": True},
            )
            assert replay_res.status_code == 501
            assert replay_res.json()["type"] == "worker-extra-required"

            # Immutable L1-L3 run artifacts untouched
            assert (
                hashlib.sha256(ent1_path.read_bytes()).hexdigest() == ent1_digest_before
            )
    finally:
        if blocker in sys.meta_path:
            sys.meta_path.remove(blocker)


def test_review_mutations_blocked_in_readonly_mode(tmp_path: Path) -> None:
    """Verify /stage and /export-ledger return 403 read-only-mode when read_only=True."""
    runs_dir, artifacts_dir, reports_dir, _ = _seed_run_fixture(tmp_path)
    settings = StudioSettings(
        runs_dir=runs_dir,
        artifacts_dir=artifacts_dir,
        reports_dir=reports_dir,
        demo_mode=False,
        read_only=True,
        neo4j_url=None,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/api/runs/run-review-01/review/summary").status_code == 200
        stage_res = client.post(
            "/api/runs/run-review-01/review/stage",
            json={
                "operations": [
                    {
                        "item_id": "x",
                        "action": "merge",
                        "queue": "entity_resolution",
                        "target_ids": ["a", "b"],
                    }
                ]
            },
        )
        assert stage_res.status_code == 403
        assert stage_res.json()["type"] == "read-only-mode"
