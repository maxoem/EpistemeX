"""Verify leaderboard projections of saved canonical and legacy reports."""

from __future__ import annotations

import json
from pathlib import Path

from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationReport,
    EvaluationSliceResult,
    MetricValue,
    ProvenanceBinding,
)
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from fastapi.testclient import TestClient


def test_persisted_metrics_and_telemetry(tmp_path: Path) -> None:
    """Use both artifact shapes and exclude rows with missing objectives."""
    reports = tmp_path / "reports"
    reports.mkdir()
    runs = tmp_path / "runs"
    runs.mkdir()
    domain = EvaluationDomain.KNOWLEDGE_GRAPH
    for run_id, error in (
        ("reference", 0.20),
        ("dominated", 0.30),
        ("tradeoff", 0.15),
        ("untimed", 0.10),
        ("empty", None),
    ):
        report = EvaluationReport(
            evaluation_id=f"eval-{run_id}",
            dataset_id="persisted-benchmark",
            provenance=ProvenanceBinding(run_id=run_id),
            slices=(
                EvaluationSliceResult(
                    evaluator_name="saved",
                    evaluator_fingerprint="saved-fingerprint",
                    domain=domain,
                    metrics=(
                        MetricValue(
                            name="saved_error",
                            domain=domain,
                            value=error,
                            higher_is_better=False,
                        ),
                    ),
                ),
            )
            if error is not None
            else (),
        ).model_dump(mode="json")
        if run_id == "reference":
            report["cost_profile"] = {
                "estimated_total_cost_usd": 0.0,
                "wall_clock_seconds": 4.5,
                "prompt_tokens": 30,
                "completion_tokens": 11,
            }
            report = {
                "evaluation_id": "eval-reference",
                "run_ids": ["reference"],
                "dataset_ref": "persisted-benchmark",
                "key_metrics": {"saved_error": 0.95, "f1": 1.0},
                "contract_report": report,
            }
        if run_id == "dominated":
            (runs / f"{run_id}.json").write_text(
                json.dumps(
                    {
                        "run_id": run_id,
                        "usage_summary": {
                            "estimated_total_cost_usd": 0.50,
                            "estimated_billed_cost_usd": 0.25,
                            "prompt_tokens": 83,
                            "completion_tokens": 29,
                            "stage_latencies_seconds": {"grounding": 5.0},
                        },
                    }
                ),
                encoding="utf-8",
            )
        if run_id == "tradeoff":
            report["cost_profile"] = {
                "estimated_total_cost_usd": 0.50,
                "wall_clock_seconds": 6.0,
            }
        if run_id == "untimed":
            report["cost_profile"] = {"estimated_total_cost_usd": 0.10}
        (reports / f"report_{run_id}.json").write_text(
            json.dumps(report), encoding="utf-8"
        )

    settings = StudioSettings(
        runs_dir=runs, reports_dir=reports, artifacts_dir=tmp_path / "artifacts"
    )
    with TestClient(create_app(settings)) as client:
        endpoint = "/api/evaluation/leaderboard"
        request = {
            "benchmark_id": "persisted-benchmark",
            "pareto_axes": ["saved_error", "cost", "duration"],
            "sort_by": "duration",
            "ascending": True,
        }
        response = client.post(endpoint, json=request)
        assert response.status_code == 200, response.text
        board = response.json()
        assert board["total_runs"] == 5
        rows = {row["run_id"]: row for row in board["entries"]}
        assert list(rows)[:3] == ["reference", "dominated", "tradeoff"]
        assert rows["reference"]["metrics"] == {"saved_error": 0.20}
        assert rows["reference"]["total_cost_usd"] == 0.0
        assert rows["reference"]["total_tokens"] == 41
        assert rows["dominated"]["total_cost_usd"] == 0.50
        assert rows["dominated"]["duration_seconds"] == 5.0
        assert rows["dominated"]["total_tokens"] == 112
        assert not rows["dominated"]["is_pareto_optimal"]
        assert rows["untimed"]["pareto_missing_axes"] == ["duration"]
        assert rows["untimed"]["duration_seconds"] is None
        assert rows["empty"]["metrics"] == {}
        assert rows["empty"]["total_cost_usd"] is None
        assert rows["empty"]["total_tokens"] is None
        assert rows["empty"]["pareto_missing_axes"] == request["pareto_axes"]
        assert {
            point["run_id"]: point["coordinates"] for point in board["pareto_frontier"]
        } == {
            "reference": {"saved_error": 0.20, "cost": 0.0, "duration": 4.5},
            "tradeoff": {"saved_error": 0.15, "cost": 0.50, "duration": 6.0},
        }
        assert "—" in board["summary_markdown"]
        assert client.get(endpoint).json()["pareto_frontier"] == []
        single = client.post(
            endpoint, json={**request, "run_ids": ["reference"]}
        ).json()
        assert single["total_runs"] == 1
        assert (
            client.post(endpoint, json={**request, "run_ids": ["absent"]}).json()[
                "entries"
            ]
            == []
        )
