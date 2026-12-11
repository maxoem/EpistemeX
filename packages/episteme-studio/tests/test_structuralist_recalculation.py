"""Exercise local STNB edge adjudication through Studio's worker routes."""

import asyncio
import json
from pathlib import Path

import pytest
from episteme_contracts.evaluation import AlignmentStatus, EvaluationReport
from episteme_eval.benchmarks.structuralist import load_structuralist_benchmark
from episteme_eval.evaluators.theory_net import StructuralistSubsumptionEvaluator
from episteme_eval.hydration.views import SnapshotTheoryNetView
from episteme_studio.adapters.artifact_reader import ArtifactReader
from episteme_studio.adapters.evaluation import worker_curation
from episteme_studio.adapters.evaluation.worker_targets import (
    _load_run_evaluation_target,
)
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from starlette.testclient import TestClient


@pytest.fixture
def stnb_evaluation(tmp_path: Path):
    """Save a one-edge TheoryNet and evaluate it against a local STNB reference."""
    settings = StudioSettings(
        runs_dir=tmp_path / "runs",
        artifacts_dir=tmp_path / "artifacts",
        reports_dir=tmp_path / "reports",
        neo4j_url=None,
    )
    run_id = "stnb-run"
    settings.runs_dir.mkdir()
    (settings.runs_dir / f"{run_id}.json").write_text(
        json.dumps({"run_id": run_id, "status": "completed"}), encoding="utf-8"
    )
    artifacts = settings.artifacts_dir / run_id
    artifacts.mkdir(parents=True)
    graph = []
    for name in ("parent", "child"):
        label = f"{name.title()} theory"
        graph.append(
            {"@id": f"gold-{name}", "@type": "TheoryElement", "rdfs:label": label}
        )
        (artifacts / f"{name}.json").write_text(
            json.dumps(
                {
                    "kind": "theory_atom",
                    "payload": {
                        "id": f"pred-{name}",
                        "text": label,
                        "component_type": "theory_element",
                    },
                }
            ),
            encoding="utf-8",
        )
    graph[1]["str:specializes"] = "gold-parent"
    gold = tmp_path / "stnb.jsonld"
    gold.write_text(json.dumps({"@graph": graph}), encoding="utf-8")
    relation = artifacts / "relation.json"
    relation.write_text(
        json.dumps(
            {
                "kind": "theory_relation",
                "payload": {
                    "source_id": "pred-parent",
                    "target_id": "pred-child",
                    "relation_type": "SPECIALIZES",
                    "confidence": 1.0,
                },
            }
        ),
        encoding="utf-8",
    )
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/evaluation/run",
            json={
                "run_id": run_id,
                "gold_standard_path": str(gold),
                "strategy": "structuralist",
                "sim_threshold": 0.73,
                "min_mcc": 0.95,
                "min_pfs": 0.6,
                "persist": True,
            },
        )
        assert response.status_code == 201, response.text
    original = response.json()
    alignment = original["contract_report"]["alignments"][0]
    (edge,) = alignment["edge_alignments"]
    review = {
        "adjudication_id": "stnb-edge-rejection",
        "adjudicated_by": "reviewer",
        "adjudicated_at": "2026-01-01T00:00:00Z",
        "decision": "false_positive",
        "predicted_edge": {
            "edge_key": edge["pred_edge_key"],
            "source": edge["pred_premise_ids"][0],
            "target": edge["pred_target_id"],
            "predicate": edge["pred_relation"],
        },
        "reference_edge": {"edge_key": edge["ref_edge_key"]},
    }
    return settings, original, gold, relation, review


def test_structuralist_edge_recalculation(stnb_evaluation) -> None:
    """Reject, retry, and accept the same pair using the saved scorer settings."""
    settings, original, gold, _, review = stnb_evaluation
    run_id = original["run_ids"][0]
    report_file = settings.reports_dir / f"report_{run_id}.json"
    report_path = f"/api/evaluation/reports/{original['evaluation_id']}"
    recalculate = report_path + "/adjudicate-and-recalculate"
    assert original["structuralist_replay"] == {
        "sim_threshold": 0.73,
        "min_mcc": 0.95,
        "min_pfs": 0.6,
    }
    before = EvaluationReport.model_validate(original["contract_report"])
    assert before.provenance.evaluation_regime == "oracle_span"
    assert before.provenance.dataset_fingerprint
    assert before.provenance.input_fingerprint
    assert before.dataset_id == str(gold.resolve())
    assert original["key_metrics"]["pfs"] == 1.0
    assert original["outcome"] == "pass"

    with TestClient(create_app(settings)) as client:
        response = client.post(recalculate, json={"items": [review]})
        assert response.status_code == 200, response.text
        result = response.json()
        changed = result["updated_report"]
        assert client.get(report_path).json() == changed
        assert (
            "**Property Fidelity Score (PFS):** 0.5000"
            in client.get(report_path + "/markdown").text
        )
        assert changed["outcome"] == "fail"
        assert {
            name: delta for name, delta in result["metric_deltas"].items() if delta
        } == {"edge_fidelity": -1.0, "pfs": -0.5, "is_subsumed": -1.0}
        assert changed["poset_detail"] == original["poset_detail"]
        assert changed["model_decomposition"] == original["model_decomposition"]

    canonical = EvaluationReport.model_validate(changed["contract_report"])
    (alignment,) = canonical.alignments
    assert (
        alignment.curation_ledger_fingerprint
        == canonical.provenance.curation_ledger_fingerprint
    )
    assert alignment.curation_ledger_fingerprint
    assert alignment.node_alignments == before.alignments[0].node_alignments
    assert {edge.status for edge in alignment.edge_alignments} == {
        AlignmentStatus.SPURIOUS,
        AlignmentStatus.OMITTED,
    }
    assert all(
        result.alignment_id == alignment.alignment_id for result in canonical.slices
    )
    assert canonical.slices[1].metrics == before.slices[1].metrics
    bundle = load_structuralist_benchmark(gold, regime="oracle_span")
    reader = ArtifactReader(
        runs_dir=settings.runs_dir, artifacts_dir=settings.artifacts_dir
    )
    target = _load_run_evaluation_target(run_id, reader)
    assert len(target.relations) == 1
    measured = asyncio.run(
        StructuralistSubsumptionEvaluator(
            schema=bundle.schema_config, min_component_completeness=0.95, min_pfs=0.6
        ).evaluate(
            SnapshotTheoryNetView(theory_net=target, schema=bundle.schema_config),
            bundle.to_theory_net_view(),
            alignment=alignment,
        )
    )
    assert measured.metrics == canonical.slices[0].metrics
    assert measured.error_buckets == canonical.slices[0].error_buckets

    saved = report_file.read_bytes()
    with TestClient(create_app(settings)) as client:
        retry = client.post(recalculate, json={"items": [review]})
        assert retry.status_code == 200, retry.text
        assert set(retry.json()["metric_deltas"].values()) == {0.0}
        assert retry.json()["curation_export"] == result["curation_export"]
        assert report_file.read_bytes() == saved
        assert len(client.get("/api/evaluation/adjudications").json()) == 1
        accept = dict(
            review,
            adjudication_id="stnb-edge-acceptance",
            adjudicated_at="2026-01-02T00:00:00Z",
            decision="true_positive",
        )
        response = client.post(recalculate, json={"items": [accept]})
        assert response.status_code == 200, response.text
        accepted = response.json()["updated_report"]
        assert accepted["key_metrics"] == original["key_metrics"]
        assert accepted["outcome"] == "pass"
        alignment = accepted["contract_report"]["alignments"][0]
        assert alignment["edge_alignments"][0]["status"] == "curated_match"


@pytest.mark.parametrize(
    "failure",
    [
        "settings",
        "provenance",
        "missing-gold",
        "changed-gold",
        "missing-run-edge",
        "changed-run-edge",
        "scoring",
        "publication",
    ],
)
def test_structuralist_recalculation_failure(
    stnb_evaluation, failure, monkeypatch
) -> None:
    """Preserve the saved report and retain judgments only after curation commits."""
    settings, original, gold, relation, review = stnb_evaluation
    report_file = settings.reports_dir / f"report_{original['run_ids'][0]}.json"
    report_path = f"/api/evaluation/reports/{original['evaluation_id']}"
    recalculate = report_path + "/adjudicate-and-recalculate"
    request = {"items": [review]}
    if failure == "settings":
        original["structuralist_replay"]["min_pfs"] = 0.9
        report_file.write_text(json.dumps(original), encoding="utf-8")
    elif failure == "provenance":
        original.pop("structuralist_replay")
        report_file.write_text(json.dumps(original), encoding="utf-8")
    elif failure == "missing-gold":
        gold.unlink()
    elif failure == "changed-gold":
        data = json.loads(gold.read_text(encoding="utf-8"))
        del data["@graph"][1]["str:specializes"]
        gold.write_text(json.dumps(data), encoding="utf-8")
    elif failure == "missing-run-edge":
        relation.unlink()
    elif failure == "changed-run-edge":
        data = json.loads(relation.read_text(encoding="utf-8"))
        data["payload"]["confidence"] = 0.8
        relation.write_text(json.dumps(data), encoding="utf-8")

    async def fail_scoring(*args, **kwargs):
        """Simulate a scorer failure after the ledger write."""
        raise RuntimeError("Injected STNB scorer failure")

    def fail_publication(*args, **kwargs):
        """Simulate a failed atomic report write after the ledger write."""
        raise OSError("Injected report publication failure")

    saved = report_file.read_bytes()
    judgments_saved = failure in {"scoring", "publication"}
    with monkeypatch.context() as patches:
        if failure == "scoring":
            patches.setattr(worker_curation, "score_structuralist", fail_scoring)
        elif failure == "publication":
            patches.setattr(worker_curation, "_write_json", fail_publication)
        with TestClient(create_app(settings)) as client:
            response = client.post(recalculate, json=request)
            assert response.status_code == 422, response.text
            assert response.headers["content-type"] == "application/problem+json"
            assert response.json()["type"] == "evaluation-recalculation-unavailable"
            assert response.json()["extra"]["judgments_saved"] is judgments_saved
            assert (
                client.get(report_path).json()["key_metrics"] == original["key_metrics"]
            )
            assert (
                client.get(report_path + "/markdown").text
                == original["summary_markdown"]
            )
            judgments = client.get("/api/evaluation/adjudications").json()
            assert len(judgments) == int(judgments_saved)
    assert report_file.read_bytes() == saved
    if judgments_saved:
        with TestClient(create_app(settings)) as client:
            retry = client.post(recalculate, json=request)
            assert retry.status_code == 200, retry.text
            assert retry.json()["updated_report"]["key_metrics"]["pfs"] == 0.5
            assert client.get("/api/evaluation/adjudications").json() == judgments
