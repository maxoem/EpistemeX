"""Verify the Studio read plane in a fresh interpreter without worker imports."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from episteme_contracts.evaluation import EvaluationReport, ProvenanceBinding
from episteme_contracts.runs import RunManifest, RunUsageSummary


def test_read_plane_without_workers(tmp_path: Path) -> None:
    """Serve saved runs, schemas, and reports with optional packages blocked.

    Parameters
    ----------
    tmp_path : Path
        Directory for the independent subprocess's saved artifacts.
    """
    runs = tmp_path / "runs"
    runs.mkdir()
    reports = tmp_path / "reports"
    reports.mkdir()
    manifest = RunManifest(
        run_id="offline-run",
        usage_summary=RunUsageSummary(billed_prompt_tokens=12),
        config_snapshot={"models": {"llm_api_key": "private"}},
        config_schema={"type": "object", "properties": {"models": {"type": "object"}}},
    )
    (runs / "offline-run.json").write_text(manifest.model_dump_json(), encoding="utf-8")
    report = EvaluationReport(
        evaluation_id="offline-report",
        dataset_id="offline-dataset",
        provenance=ProvenanceBinding(run_id="offline-run"),
    )
    (reports / "report_offline-report.json").write_text(
        report.model_dump_json(), encoding="utf-8"
    )

    script = """
import sys
from importlib.abc import MetaPathFinder
from pathlib import Path

blocked = {"episteme_pipeline", "episteme_eval", "episteme_formal", "episteme_worldmodel"}


class BlockWorkers(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in blocked:
            raise ModuleNotFoundError(fullname, name=fullname)
        return None


sys.meta_path.insert(0, BlockWorkers())
from fastapi.testclient import TestClient
from episteme_contracts.runs import CANONICAL_FORWARD_STAGES
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings

root = Path(sys.argv[1])
with TestClient(create_app(StudioSettings(
    runs_dir=root / "runs",
    reports_dir=root / "reports",
    artifacts_dir=root / "artifacts",
    execution_enabled=True,
))) as client:
    def get(path):
        response = client.get(path)
        assert response.status_code == 200, response.text
        return response.json()

    capabilities = get("/api/capabilities")
    assert not capabilities["execution"]
    assert not capabilities["packages"]["pipeline_worker"]["available"]
    assert not capabilities["packages"]["eval_worker"]["available"]
    manifest = get("/api/contracts/manifest")
    assert "modal_strength" in manifest["overlays"]
    assert set(manifest["overlays"]) == set(capabilities["overlays"])
    assert [row["key"] for row in manifest["stages"]] == [
        key for _, key, _ in CANONICAL_FORWARD_STAGES
    ]
    assert manifest["schema"]["version"]
    assert manifest["metrics"]
    assert manifest["evaluation"]["role_views"]
    assert "GraphAlignment" in manifest["sidecar_schemas"]

    assert any(run["run_id"] == "offline-run" for run in get("/api/runs"))
    assert get("/api/runs/offline-run")["usage_summary"]["billed_prompt_tokens"] == 12
    assert get("/api/config/schema")["properties"]["models"]["type"] == "object"
    assert get("/api/config/effective?run_id=offline-run")["values"]["models.llm_api_key"] == "***"
    report = get("/api/evaluation/reports")[0]
    assert report["run_ids"] == ["offline-run"]
    assert get("/api/evaluation/reports/offline-report")["contract_report"]["dataset_id"] == "offline-dataset"
    assert get("/api/runs/offline-run/evaluation")["evaluation_id"] == "offline-report"

    for path, body in (
        ("/api/runs", {}),
        ("/api/runs/offline-run/cancel", {}),
        ("/api/config/invalidation-preview", {}),
        ("/api/evaluation/run", {"run_id": "offline-run"}),
        ("/api/evaluation/jobs/run", {"run_id": "offline-run"}),
        ("/api/evaluation/jobs/offline-job/cancel", {}),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 501, (path, response.text)
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["type"] == "worker-extra-required"

assert not blocked.intersection(sys.modules)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_worker_manifest_exposes_live_schema_and_evaluation_registry(
    tmp_path: Path,
) -> None:
    """Expose the worker model's schema and discovery metadata through Studio.

    Parameters
    ----------
    tmp_path : Path
        Isolated directory for Studio runtime state.
    """
    from episteme_studio.app import create_app
    from episteme_studio.settings import StudioSettings
    from fastapi.testclient import TestClient

    settings = StudioSettings(
        runs_dir=tmp_path / "runs",
        reports_dir=tmp_path / "reports",
        artifacts_dir=tmp_path / "artifacts",
    )
    with TestClient(create_app(settings)) as client:
        config = client.get("/api/config/schema")
        assert config.status_code == 200, config.text
        assert (
            config.json()["properties"]["phase4"]["x-episteme-stage"]
            == "argument_mining"
        )
        assert "$defs" in config.json()

        response = client.get("/api/contracts/manifest")
        assert response.status_code == 200, response.text
        assert response.json()["pipeline_config_schema"] == config.json()
        catalog = response.json()["evaluation"]
        assert "heuristic_clause_triple_floor" in catalog["baseline_ids"]
        assert {"id": "strict_exact_triple", "domain": "knowledge_graph"} in catalog[
            "evaluators"
        ]
        assert "stnb_cpm_pilot" in catalog["benchmark_ids"]
