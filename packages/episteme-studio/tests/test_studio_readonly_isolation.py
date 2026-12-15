"""Verify the Studio read plane in a fresh interpreter without worker imports."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from episteme_contracts.ablation import (
    AblationArtifact,
    AblationRunTelemetry,
    AblationStudyResult,
    AblationTableRow,
    AblationVariantResult,
    ComparisonAxis,
    OracleVsCompoundedResult,
    ablation_artifact_filename,
)
from episteme_contracts.evaluation import (
    AlignmentStatus,
    ConfidenceInterval,
    ConfusionMatrixResult,
    EdgeAlignment,
    EvaluationComparison,
    EvaluationDomain,
    EvaluationReport,
    EvaluationSliceResult,
    GraphAlignment,
    MetricValue,
    NodeAlignment,
    ProvenanceBinding,
)
from episteme_contracts.runs import RunManifest, RunUsageSummary

_WORKER_IMPORT_GUARD = """
import sys
from importlib.abc import MetaPathFinder
from pathlib import Path

blocked = {"episteme_pipeline", "episteme_eval", "episteme_formal", "episteme_worldmodel"}


class BlockWorkers(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in blocked:
            raise ModuleNotFoundError(fullname, name=fullname)
        if fullname.startswith("episteme_studio.adapters.evaluation.") and (
            fullname.rsplit(".", 1)[-1].startswith("worker_") or fullname.endswith(".job_worker")
        ):
            raise AssertionError(f"Read plane imported {fullname}")
        return None


sys.meta_path.insert(0, BlockWorkers())
"""


def _run_worker_free(script: str, base_dir: Path) -> None:
    """Run route checks in a fresh interpreter that blocks worker imports."""
    result = subprocess.run(
        [sys.executable, "-c", script, str(base_dir)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _save_ablation_fixtures(
    reports: Path, report: EvaluationReport, usage: RunUsageSummary | None
) -> None:
    """Write both study kinds using shared contracts and no worker code."""
    candidate = EvaluationReport(
        evaluation_id="candidate-report",
        dataset_id=report.dataset_id,
        provenance=ProvenanceBinding(run_id="candidate-run"),
    )
    comparison = EvaluationComparison(
        comparison_id="saved-pair",
        baseline_run_id=report.provenance.run_id,
        candidate_run_id=candidate.provenance.run_id,
        dataset_id=report.dataset_id,
        axis="csls",
    )
    baseline = AblationVariantResult(
        variant_name="baseline",
        axis=ComparisonAxis.CSLS,
        seed=7,
        run_id=report.provenance.run_id,
        parent_run_id="base-run",
        reused_phase_ordinals=(1, 2),
        invalidated_phase_ordinals=(3,),
        upstream_artifacts_verified=True,
        telemetry=AblationRunTelemetry(usage_summary=usage, wall_clock_seconds=3.0),
        report=report,
    )
    variant = AblationVariantResult(
        variant_name="without-csls",
        axis=ComparisonAxis.CSLS,
        seed=7,
        run_id=candidate.provenance.run_id,
        parent_run_id="base-run",
        reused_phase_ordinals=(1, 2),
        upstream_artifacts_verified=False,
        telemetry=AblationRunTelemetry(),
        report=candidate,
    )
    study = AblationStudyResult(
        study_id="saved-study",
        stage_key="global_relations",
        dataset_id=report.dataset_id,
        seeds=(7,),
        base_run_ids_by_seed={7: "base-run"},
        variant_runs=(baseline, variant),
        table=(
            AblationTableRow(
                variant_name=baseline.variant_name,
                axis=baseline.axis,
                is_baseline=True,
                num_seeds=1,
                mean_total_cost_usd=0.02,
            ),
            AblationTableRow(
                variant_name=variant.variant_name,
                axis=variant.axis,
                num_seeds=1,
                marginal_deltas_vs_baseline={"knowledge_graph.t_f1": -0.25},
            ),
        ),
        comparisons_vs_baseline=(comparison,),
    )
    oracle = OracleVsCompoundedResult(
        study_id="saved-oracle",
        stage_key=study.stage_key,
        dataset_id=study.dataset_id,
        oracle_run_id=baseline.run_id,
        compounded_run_id=variant.run_id,
        oracle_report=report,
        compounded_report=candidate,
        oracle_telemetry=baseline.telemetry,
        compounded_telemetry=variant.telemetry,
        comparison=comparison.model_copy(update={"axis": "oracle_vs_compounded"}),
        propagation_loss_by_metric={"knowledge_graph.t_f1": 0.25},
    )
    for result in (study, oracle):
        artifact = AblationArtifact(schema_version=1, result=result)
        (reports / ablation_artifact_filename(result.study_id)).write_text(
            artifact.model_dump_json(), encoding="utf-8"
        )
    (reports / ablation_artifact_filename("unsupported-version")).write_text(
        json.dumps({"schema_version": 2, "result": oracle.model_dump(mode="json")}),
        encoding="utf-8",
    )


def test_read_plane_without_workers(tmp_path: Path) -> None:
    """Verify every evaluation route and the read-plane startup without workers.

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
        usage_summary=RunUsageSummary(
            billed_prompt_tokens=12,
            prompt_tokens=12,
            completion_tokens=3,
            estimated_total_cost_usd=0.02,
            stage_latencies_seconds={"grounding": 3.0},
        ),
        config_snapshot={"models": {"llm_api_key": "private"}},
        config_schema={"type": "object", "properties": {"models": {"type": "object"}}},
    )
    (runs / "offline-run.json").write_text(manifest.model_dump_json(), encoding="utf-8")
    (runs / "candidate-run.json").write_text(
        RunManifest(run_id="candidate-run").model_dump_json(), encoding="utf-8"
    )
    alignment = GraphAlignment(
        alignment_id="offline-alignment",
        run_id="offline-run",
        dataset_id="offline-dataset",
        domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
        aligner_fingerprint="saved-aligner",
        node_alignments=(
            NodeAlignment(pred_id="p", ref_id="r", status=AlignmentStatus.EXACT),
            NodeAlignment(pred_id="q", ref_id="s", status=AlignmentStatus.BORDERLINE),
            NodeAlignment(pred_id="z", status=AlignmentStatus.SPURIOUS),
            NodeAlignment(ref_id="omitted", status=AlignmentStatus.OMITTED),
        ),
        edge_alignments=(
            EdgeAlignment(
                pred_edge_key="supports",
                ref_edge_key="attacks",
                pred_premise_ids=("p", "q"),
                pred_target_id="z",
                pred_relation="SUPPORTS",
                ref_relation="ATTACKS",
                status=AlignmentStatus.SOFT_MATCH,
                polarity_concordant=False,
                similarity=0.87,
            ),
            EdgeAlignment(
                pred_edge_key="undercuts",
                pred_premise_ids=("p",),
                pred_target_id="supports",
                pred_relation="UNDERCUTS",
                target_kind="edge",
                status=AlignmentStatus.SPURIOUS,
            ),
            EdgeAlignment(
                pred_edge_key="candidate",
                pred_premise_ids=("q",),
                pred_target_id="z",
                pred_relation="SUPPORTS",
                status=AlignmentStatus.BORDERLINE,
                similarity=0.83,
            ),
            EdgeAlignment(
                ref_edge_key="omission",
                ref_premise_ids=("r",),
                ref_target_id="omitted",
                ref_relation="SUPPORTS",
                status=AlignmentStatus.OMITTED,
            ),
        ),
    )
    report = EvaluationReport(
        evaluation_id="offline-report",
        dataset_id="offline-dataset",
        provenance=ProvenanceBinding(run_id="offline-run"),
        alignments=(alignment,),
        slices=(
            EvaluationSliceResult(
                evaluator_name="saved_calibration",
                evaluator_fingerprint="calibration-fingerprint",
                domain=EvaluationDomain.VERIFICATION_CASCADE,
                metrics=tuple(
                    MetricValue(
                        name=name,
                        domain=EvaluationDomain.VERIFICATION_CASCADE,
                        value=value,
                        sample_size=4,
                    )
                    for name, value in (
                        ("ece", 0.14),
                        ("mce", 0.23),
                        ("brier_score", 0.19),
                    )
                ),
                metadata={
                    "reliability_bins": [
                        {
                            "bin_index": 0,
                            "lower": 0.0,
                            "upper": 1.0,
                            "count": 4,
                            "mean_confidence": 0.64,
                            "empirical_accuracy": 0.5,
                            "gap": 0.14,
                        }
                    ]
                },
            ),
            EvaluationSliceResult(
                evaluator_name="saved_retrieval",
                evaluator_fingerprint="retrieval-fingerprint",
                domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                metrics=(
                    MetricValue(
                        name="mrr",
                        domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                        value=0.25,
                    ),
                ),
                metadata={
                    "per_query": [
                        {
                            "query_id": "saved-hit",
                            "query_text": "Saved question",
                            "gold_target_ids": ["r"],
                            "rr": 0.5,
                            "first_hit_rank": 2,
                            "candidates": [
                                {
                                    "node_id": "q",
                                    "node_name": "Unmatched",
                                    "node_label": "claim",
                                    "score": 0.9,
                                    "is_relevant": False,
                                },
                                {
                                    "node_id": "p",
                                    "node_name": "Matched",
                                    "node_label": "claim",
                                    "score": 0.8,
                                    "is_relevant": True,
                                },
                            ],
                        },
                        {"query_id": "saved-miss", "rr": 0.0},
                    ]
                },
            ),
            EvaluationSliceResult(
                evaluator_name="saved_graph_qa",
                evaluator_fingerprint="graph-qa-fingerprint",
                domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                confusion_matrices=(
                    ConfusionMatrixResult(
                        task_name="verdict",
                        labels=("supported",),
                        matrix=((5,),),
                        unconditioned_labels=("supported", "OMITTED", "SPURIOUS"),
                        unconditioned_matrix=((5, 1, 0), (0, 0, 0), (2, 0, 0)),
                    ),
                ),
                metrics=(
                    MetricValue(
                        name="delta_rag",
                        domain=EvaluationDomain.EXTRINSIC_RETRIEVAL,
                        value=0.23,
                        ci=ConfidenceInterval(lower=0.02, upper=0.37, low_power=True),
                        sample_size=12,
                        low_power=True,
                    ),
                ),
                alignment_id=alignment.alignment_id,
            ),
        ),
    )
    (reports / "report_offline-run.json").write_text(
        report.model_dump_json(), encoding="utf-8"
    )
    (reports / "report_offline-run.md").write_text(
        "# Offline report\n", encoding="utf-8"
    )
    _save_ablation_fixtures(reports, report, manifest.usage_summary)

    summary_only = report.model_copy(
        update={
            "evaluation_id": "summary-only",
            "alignments": (alignment.model_copy(update={"run_id": "different-run"}),),
            "slices": (),
        }
    )
    (reports / "report_summary-only.json").write_text(
        summary_only.model_dump_json(), encoding="utf-8"
    )

    script = (
        _WORKER_IMPORT_GUARD
        + r"""
import json
from unittest.mock import create_autospec

from fastapi.testclient import TestClient
from starlette.routing import Match
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.evaluation import (
    EvaluationJudgment, EvaluationReport, EvaluationRubric, ProvenanceBinding,
    RubricCriterion, RubricRatingLevel,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.robustness import (
    RobustnessArtifact, RobustnessIntensityRun, RobustnessSweepReport, robustness_artifact_filename,
)
from episteme_contracts.runs import CANONICAL_FORWARD_STAGES
from pydantic import TypeAdapter
from episteme_studio.adapters.evaluation.benchmark_catalog import BenchmarkCatalogReader
from episteme_studio.api.evaluation import router
from episteme_studio.app import create_app
from episteme_studio.domain.evaluation import EvaluationJobDescriptor, NoiseRobustnessReportDetail, StressTestRequest
from episteme_studio.ports.evaluation import EvaluationExecutionPort
from episteme_studio.ports.read import EvaluationArtifactPort
from episteme_studio.settings import StudioSettings

root = Path(sys.argv[1])
settings = StudioSettings(
    runs_dir=root / "runs",
    reports_dir=root / "reports",
    artifacts_dir=root / "artifacts",
    execution_enabled=True,
    neo4j_url=None,
    demo_mode=False,
    read_only=False,
    token=None,
)
catalog_dir = root / "catalog"
manifest_dir = catalog_dir / "manifests"
manifest_dir.mkdir(parents=True)
gold = json.dumps({"@graph": [{"@id": "str:law", "rdfs:label": "Fixture law"}]})
source = root / "source.md"
source.write_text("A synthetic reference source.", encoding="utf-8")
manifest_file = manifest_dir / "offline-reference.yaml"
manifest_file.write_text(json.dumps({
    "run_id": "offline-run",
    "corpus": {"dataset_type": "structuralist", "gold_standard_path": "offline-reference.jsonld"},
}), encoding="utf-8")
(catalog_dir / "offline-reference.jsonld").write_text(gold, encoding="utf-8")
robustness = RobustnessArtifact(
    schema_version=1, evaluation_id="offline-report", sweeps=(RobustnessSweepReport(
        dataset_id="offline-reference", perturbator_name="typo_insertion",
        perturbator_fingerprint="fixture-operator", truth_preserving=True, seed=42,
        intensities=(0.0,), clean_run_id="offline-run", clean_source_fingerprint="clean-fixture",
        runs=(RobustnessIntensityRun(
            intensity=0.0, run_id="offline-run", source_fingerprint="clean-fixture",
            report=EvaluationReport.model_validate_json(
                (settings.reports_dir / "report_offline-run.json").read_bytes()
            ),
        ),),
    ),),
)
(settings.reports_dir / robustness_artifact_filename("offline-report")).write_text(
    robustness.model_dump_json(), encoding="utf-8"
)
legacy_robustness = NoiseRobustnessReportDetail(
    evaluation_id="legacy", run_id="legacy", overall_rdf=0.1, is_resilient=True,
    baseline_f1=0.8, worst_case_f1=0.7,
)
(settings.reports_dir / "robustness_legacy.json").write_text(legacy_robustness.model_dump_json())
(settings.reports_dir / robustness_artifact_filename("mismatched")).write_text(robustness.model_dump_json())
(settings.reports_dir / robustness_artifact_filename("unsupported")).write_text(
    json.dumps(dict(robustness.model_dump(mode="json"), schema_version=99))
)
jobs = root / ".evaluation_jobs"
jobs.mkdir()
for job in (
    EvaluationJobDescriptor(job_id="offline-job", status="completed", report_id="offline-report"),
    EvaluationJobDescriptor(job_id="uncancelled-job", status="running", request_type="run"),
):
    (jobs / f"{job.job_id}.json").write_text(job.model_dump_json(), encoding="utf-8")

app = create_app(settings)
service = app.state.evaluation_service
assert service.worker is None
service.benchmarks = BenchmarkCatalogReader(catalog_dir)
reader = create_autospec(EvaluationArtifactPort, instance=True, spec_set=True)
service.reader = reader

covered = set()
registered = {(method, route.path) for route in router.routes for method in route.methods}
with TestClient(app, follow_redirects=False) as client:
    def check(method, path, status=200, **kwargs):
        response = client.request(method, path, **kwargs)
        assert response.status_code == status, (method, path, response.text)
        scope = {"type": "http", "method": method, "path": response.request.url.path}
        for route in router.routes:
            if route.matches(scope)[0] == Match.FULL:
                covered.add((method, route.path))
                break
        return response

    def get(path):
        return check("GET", path).json()

    def problem(response, status, kind):
        assert response.status_code == status, (response.request.url, response.text)
        assert response.headers["content-type"] == "application/problem+json"
        payload = response.json()
        assert payload["type"] == kind and payload["status"] == status
        assert payload["title"] and payload["detail"]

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
    report = next(r for r in get("/api/evaluation/reports") if r["evaluation_id"] == "offline-report")
    assert report["run_ids"] == ["offline-run"]
    report_path = "/api/evaluation/reports/offline-report"
    markdown = check("GET", report_path + "/markdown")
    assert markdown.headers["content-type"].startswith("text/plain")
    assert markdown.text == "# Offline report\n"
    for format, mime, expected in (
        ("latex", "text/x-tex", r"\begin{table}"),
        ("csv", "text/csv", "mrr,0.25"),
        ("jsonld", "application/ld+json", '"evaluation_id": "offline-report"'),
    ):
        exported = check("GET", report_path + "/export", params={"format": format})
        assert exported.headers["content-type"].startswith(mime)
        assert expected in exported.text
    for suffix in ("", "/markdown", "/export"):
        problem(client.get("/api/evaluation/reports/missing-report" + suffix),
                404, "evaluation-report-not-found")

    # The current component evidence response is backed by Studio's demo anchors.
    evidence = get(report_path + "/evidence/str:M_DissF6_RatioLaw")
    assert evidence["component_id"] == "str:M_DissF6_RatioLaw"
    assert evidence["reference_anchor"]["doc_id"] == "festinger_carlsmith_1959.md"
    assert get(report_path + "/robustness") == robustness.model_dump(mode="json")
    unsaved_report_path = "/api/evaluation/reports/summary-only"
    problem(client.get(unsaved_report_path + "/robustness"), 404, "robustness-report-not-found")
    problem(client.get("/api/evaluation/reports/legacy/robustness"), 404, "robustness-report-not-found")
    for invalid_study in ("mismatched", "unsupported"):
        problem(client.get(f"/api/evaluation/reports/{invalid_study}/robustness"),
                500, "robustness-report-unreadable")

    benchmarks_path = "/api/evaluation/benchmarks"
    benchmarks = {row["id"]: row for row in get(benchmarks_path)}
    assert benchmarks["offline-reference"]["available"]
    preview = get(benchmarks_path + "/offline-reference/preview?limit=1")
    assert preview["records"][0]["label_or_text"] == "Fixture law"
    assert client.get(benchmarks_path + "/missing-benchmark/preview").status_code == 404
    assert any(row["resolved_gold_path"] == str(catalog_dir / "offline-reference.jsonld")
               for row in get("/api/evaluation/manifests"))
    assert check("POST", benchmarks_path + "/validate", json={"content": gold}).json()["is_valid"]
    registration = {
        "id": "registered-offline", "name": "Offline registration",
        "description": "Synthetic benchmark", "gold_standard_jsonld": gold,
    }
    registered_benchmark = check("POST", benchmarks_path, 201, json=registration).json()
    assert registered_benchmark["id"] == "registered-offline"
    assert (catalog_dir / "registered-offline.jsonld").read_text(encoding="utf-8") == gold
    assert get(benchmarks_path + "/registered-offline/preview")["total_records"] == 1

    job_path = "/api/evaluation/jobs/offline-job"
    job = get(job_path)
    assert job["status"] == "completed" and job["report_id"] == "offline-report"
    assert client.get("/api/evaluation/jobs/missing-job").status_code == 404
    problem(client.get("/api/evaluation/jobs/missing-job/stream"), 404, "evaluation-job-not-found")
    empty_stream = check("GET", job_path + "/stream")
    assert empty_stream.headers["content-type"].startswith("text/event-stream")
    assert empty_stream.text == ""
    for kind in ("evaluation.job.started", "evaluation.job.completed"):
        app.state.broker.publish("offline-job", {"run_id": "offline-job", "kind": kind})
    stream = check("GET", job_path + "/stream?since=0", headers={"Last-Event-ID": "1"})
    assert "id: 2" in stream.text and "evaluation.job.completed" in stream.text
    assert "evaluation.job.started" not in stream.text

    contract_report = get(report_path)["contract_report"]
    assert contract_report["dataset_id"] == "offline-dataset"
    graph_qa = contract_report["slices"][2]
    assert graph_qa["alignment_id"] == "offline-alignment"
    assert graph_qa["confusion_matrices"][0]["unconditioned_labels"] == ["supported", "OMITTED", "SPURIOUS"]
    assert graph_qa["confusion_matrices"][0]["unconditioned_matrix"][2][0] == 2
    assert graph_qa["metrics"][0]["name"] == "delta_rag"
    assert graph_qa["metrics"][0]["sample_size"] == 12
    assert graph_qa["metrics"][0]["ci"]["low_power"]
    assert get("/api/runs/offline-run/evaluation")["evaluation_id"] == "offline-report"
    leaderboard_path = "/api/evaluation/leaderboard"
    assert get(leaderboard_path)["total_runs"] == 2
    saved_board = check("POST", leaderboard_path, json={
        "pareto_axes": ["mrr", "cost", "duration", "total_tokens"],
    })
    board = saved_board.json()
    assert len(board["pareto_frontier"]) == 1
    point = board["pareto_frontier"][0]
    assert point["evaluation_id"] == "offline-report"
    assert point["coordinates"] == {"mrr": 0.25, "cost": 0.02, "duration": 3.0, "total_tokens": 15}
    for row in board["entries"]:
        assert row["pareto_missing_axes"] == ([] if row["is_pareto_optimal"] else ["mrr"])
    ablation_path = "/api/evaluation/ablations/"
    saved = get(ablation_path + "saved-study")
    assert saved["schema_version"] == 1
    study = saved["result"]
    assert study["kind"] == "stage_ablation"
    assert study["stage_key"] == "global_relations"
    assert study["seeds"] == [7] and study["base_run_ids_by_seed"] == {"7": "base-run"}
    baseline, candidate = study["variant_runs"]
    assert baseline["seed"] == 7 and baseline["axis"] == "csls"
    assert baseline["parent_run_id"] == "base-run"
    assert baseline["reused_phase_ordinals"] == [1, 2]
    assert baseline["invalidated_phase_ordinals"] == [3]
    assert baseline["upstream_artifacts_verified"]
    assert baseline["telemetry"]["usage_summary"]["estimated_total_cost_usd"] == 0.02
    assert baseline["telemetry"]["wall_clock_seconds"] == 3.0
    assert candidate["telemetry"] == {"usage_summary": None, "wall_clock_seconds": None}
    assert study["table"][1]["mean_total_cost_usd"] is None
    assert study["table"][1]["marginal_cost_usd_delta"] is None
    assert study["table"][1]["marginal_deltas_vs_baseline"] == {"knowledge_graph.t_f1": -0.25}
    assert study["comparisons_vs_baseline"][0]["candidate_run_id"] == candidate["run_id"]
    oracle = get(ablation_path + "saved-oracle")["result"]
    assert oracle["kind"] == "oracle_vs_compounded"
    assert oracle["comparison"]["baseline_run_id"] == oracle["oracle_run_id"]
    assert oracle["comparison"]["candidate_run_id"] == oracle["compounded_run_id"]
    assert oracle["propagation_loss_by_metric"] == {"knowledge_graph.t_f1": 0.25}
    assert oracle["compounded_telemetry"] == candidate["telemetry"]
    for study_id, code, kind in (
        ("offline-report", 404, "not-found"),
        ("unsupported-version", 500, "unreadable"),
    ):
        response = client.get(ablation_path + study_id)
        assert response.status_code == code, response.text
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["type"] == f"ablation-study-{kind}"
    calibration = get(report_path + "/calibration")
    assert calibration["expected_calibration_error"] == 0.14
    assert calibration["brier_score"] == 0.19
    assert calibration["is_well_calibrated"] is None
    assert calibration["chart_series"]["counts"] == [4]
    assert calibration["high_confidence_hallucinations"] == []
    assert get("/api/runs/offline-run/evaluation/calibration")["bins"] == calibration["bins"]
    retrieval = get(report_path + "/retrieval-diagnostics")
    assert retrieval["total_queries"] == 2 and retrieval["mrr"] == 0.25
    assert retrieval["hits_at_1"] == 0.0 and retrieval["hits_at_10"] == 0.5
    assert retrieval["queries"][0]["retrieved_candidates"][1]["node_id"] == "p"
    assert retrieval["queries"][0]["retrieved_candidates"][1]["is_gold_target"]
    failures = get(report_path + "/retrieval-diagnostics?failed_only=true&limit=1")
    assert failures["total_queries"] == 2
    assert [item["query_id"] for item in failures["queries"]] == ["saved-miss"]
    for endpoint, kind in (("calibration", "calibration"), ("retrieval-diagnostics", "retrieval")):
        unavailable = client.get("/api/evaluation/reports/summary-only/" + endpoint)
        assert unavailable.status_code == 404, unavailable.text
        assert unavailable.headers["content-type"] == "application/problem+json"
        assert unavailable.json()["type"] == f"evaluation-{kind}-unavailable"

    overlay_path = "/api/evaluation/reports/offline-report/graph-overlay"
    overlay = get(overlay_path)
    assert overlay["alignment_id"] == "offline-alignment"
    assert overlay["alignment_domain"] == "argument_hypergraph"
    assert overlay == get("/api/runs/offline-run/evaluation/graph-overlay")
    nodes = {node["id"]: node for node in overlay["nodes"]}
    edges = {edge["id"]: edge for edge in overlay["edges"]}
    assert nodes["p"]["gold_id"] == "r"
    assert nodes["q"]["alignment_status"] == "borderline"
    assert nodes["z"]["alignment_status"] == "false_positive"
    assert edges["supports"]["alignment_status"] == "polarity_conflict"
    assert edges["supports"]["gold_predicate"] == "ATTACKS"
    assert edges["undercuts"]["target"] == edges["supports"]["source"]
    assert edges["gold:omission"]["source"] == "p"
    assert nodes[edges["gold:omission"]["target"]]["is_ghost"]
    assert overlay["summary_counts"]["conflict_edges"] == 1
    assert overlay["summary_counts"]["fn_edges"] == 1
    assert not any(n["is_ghost"] for n in get(overlay_path + "?include_ghosts=false")["nodes"])
    filtered = get(overlay_path + "?filter_status=false_negative")
    assert [edge["id"] for edge in filtered["edges"]] == ["gold:omission"]
    assert {node["id"] for node in filtered["nodes"]} == {"p", "gold:omitted"}
    missing = client.get("/api/evaluation/reports/summary-only/graph-overlay")
    assert missing.status_code == 404, missing.text
    assert missing.headers["content-type"] == "application/problem+json"
    assert missing.json()["type"] == "evaluation-overlay-unavailable"

    assert get("/api/evaluation/adjudications") == []
    queue_path = "/api/evaluation/reports/offline-report/adjudication-queue"
    queue = get(queue_path)
    assert queue["total_candidates"] == 1
    assert queue["pending_count"] == 1
    candidate = queue["candidates"][0]
    assert candidate["predicted_edge"]["edge_key"] == "candidate"
    assert candidate["reference_edge"] is None
    body = {"items": [{
        "adjudication_id": "offline-review",
        "predicted_edge": candidate["predicted_edge"],
        "evaluation_id": "offline-report",
        "decision": "false_positive",
        "adjudicated_by": "reviewer",
        "run_id": "offline-run",
    }]}
    response = check("POST", "/api/evaluation/adjudications", json=body)
    revision = response.json()["curation_export"]
    assert revision["krippendorff_alpha"] is None
    ledger = EpistemicCurationLedger.model_validate_json(Path(revision["ledger_path"]).read_bytes())
    assert ledger.get_relation_override("q", "z").relation_type == "REJECTED"
    assert revision["curation_ledger_fingerprint"] == stable_fingerprint(ledger.model_dump(mode="json"))
    judgments = TypeAdapter(list[EvaluationJudgment]).validate_json(Path(revision["judgments_path"]).read_bytes())
    assert len(judgments) == 1
    assert judgments[0].reviewer_id == "reviewer"
    assert judgments[0].run_id == "offline-run"
    retry = client.post("/api/evaluation/adjudications", json=body).json()["curation_export"]
    assert retry == revision
    assert get(queue_path)["pending_count"] == 0
    reviewed = get(queue_path + "?status=adjudicated")["candidates"]
    assert reviewed[0]["current_decision"] == "false_positive"
    assert reviewed[0]["candidate_id"] == candidate["candidate_id"]
    assert get("/api/evaluation/adjudications")[0]["adjudication_id"] == "offline-review"

    nodes_path = "/api/evaluation/adjudications/nodes"
    assert get(nodes_path) == []
    node_review = {
        "adjudication_id": "node-review", "run_id": "offline-run", "entity_ids": ["q", "p"],
        "decision": "must_link", "adjudicated_by": "node-reviewer", "rationale": "Same entity",
    }
    for invalid in (
        dict(node_review, entity_ids=["p", " p "]),
        dict(node_review, entity_ids=["p", " "]),
        dict(node_review, adjudicated_by=" "),
        dict(node_review, decision="true_positive"),
    ):
        assert client.post(nodes_path, json={"items": [invalid]}).status_code == 422
    assert get(nodes_path) == []
    node_request = {"items": [
        node_review,
        dict(node_review, adjudication_id="second-link", entity_ids=["z", "y"]),
        dict(node_review, adjudication_id="different-entities", entity_ids=["q", "x"],
             decision="cannot_link", rationale="Different entities"),
    ]}
    saved_nodes = check("POST", nodes_path, json=node_request).json()
    assert saved_nodes["adjudicated_count"] == 3
    assert saved_nodes["stored_items"][0]["entity_ids"] == ["p", "q"]
    assert get(nodes_path) == saved_nodes["stored_items"]
    node_revision = saved_nodes["curation_export"]
    assert node_revision["krippendorff_alpha"] is None
    node_ledger_path = Path(node_revision["ledger_path"])
    node_ledger_data = json.loads(node_ledger_path.read_bytes())
    assert node_ledger_data["must_link_entities"] == [["p", "q"], ["y", "z"]]
    assert node_ledger_data["cannot_link_entities"] == [["q", "x"]]
    assert node_revision["curation_ledger_fingerprint"] == stable_fingerprint(node_ledger_data)
    node_ledger = EpistemicCurationLedger.model_validate(node_ledger_data)
    assert node_ledger.is_must_link("q", "p") and node_ledger.is_cannot_link("x", "q")
    assert node_ledger.get_relation_override("q", "z").relation_type == "REJECTED"
    retry_node = dict(node_review, entity_ids=["p", "q"])
    assert check("POST", nodes_path, json={"items": [retry_node]}).json()["curation_export"] == node_revision
    conflicting_batch = {"items": [
        dict(node_review, adjudication_id="uncommitted-review"),
        dict(node_review, adjudicated_by="different-reviewer"),
    ]}
    problem(client.post(nodes_path, json=conflicting_batch), 409, "node-adjudication-conflict")
    assert get(nodes_path) == saved_nodes["stored_items"]

    rubric_path = "/api/evaluation/adjudications/rubrics"
    rubric_defs_path = "/api/evaluation/adjudications/rubrics/definitions"
    assert get(rubric_path) == []
    assert get(rubric_defs_path) == []
    rubric_dir = root / "adjudications" / "rubrics"
    rubric_dir.mkdir()
    levels = (
        RubricRatingLevel(level="complete", label="Complete", description="All evidence", score=0.9),
        RubricRatingLevel(level="partial", label="Partial", description="Some evidence", score=0.4),
    )
    rubric = EvaluationRubric(rubric_id="evidence", name="Evidence review", criteria=(
        RubricCriterion(name="grounding", description="Source grounding", levels=levels),
        RubricCriterion(name="node_alignment", description="Label quality", levels=levels),
    ))

    def define_rubric(definition):
        (rubric_dir / f"{definition.rubric_id}.json").write_text(
            definition.model_dump_json(exclude={"created_at"}), encoding="utf-8"
        )

    define_rubric(rubric)
    (rubric_dir / "corrupt.json").write_text("{not-json", encoding="utf-8")
    loaded_defs = get(rubric_defs_path)
    assert len(loaded_defs) == 1
    assert EvaluationRubric.model_validate(loaded_defs[0]).rubric_id == "evidence"
    rating = {
        "adjudication_id": "rubric-review", "artifact_ref": "artifact:offline-source",
        "reviewer_id": "rubric-reviewer", "level": "complete", "notes": "Source checked",
    }
    rubric_request = {
        "rubric_id": "evidence", "criterion": "grounding", "run_id": "offline-run",
        "items": [rating],
    }
    for invalid in (
        dict(rubric_request, rubric_id="undefined"),
        dict(rubric_request, criterion="undefined"),
        dict(rubric_request, items=[rating, dict(rating, level="undefined")]),
    ):
        problem(client.post(rubric_path, json=invalid), 422, "invalid-rubric-adjudication")
    for malformed in (
        rubric.model_copy(update={"criteria": (rubric.criteria[0], rubric.criteria[0])}),
        rubric.model_copy(update={"criteria": (rubric.criteria[0].model_copy(
            update={"levels": (levels[0], levels[0])}
        ),)}),
    ):
        define_rubric(malformed)
        problem(client.post(rubric_path, json=rubric_request), 422, "invalid-rubric-adjudication")
    define_rubric(rubric)
    for invalid in (
        dict(rubric_request, rubric_id="../evidence"),
        dict(rubric_request, rubric_id="studio.node-alignment"),
        dict(rubric_request, run_id=" "),
        dict(rubric_request, items=[dict(rating, reviewer_id=" ")]),
        dict(rubric_request, items=[dict(rating, artifact_ref=" ")]),
        dict(rubric_request, items=[dict(rating, score=1)]),
    ):
        assert client.post(rubric_path, json=invalid).status_code == 422
    assert get(rubric_path) == []

    saved_rubric = check("POST", rubric_path, json=rubric_request).json()
    assert saved_rubric["adjudicated_count"] == 1
    assert get(rubric_path) == saved_rubric["stored_items"]
    rubric_record = saved_rubric["stored_items"][0]
    assert rubric_record["adjudication_id"] == rating["adjudication_id"]
    assert rubric_record["rubric_fingerprint"] == stable_fingerprint(
        rubric.model_dump(mode="json", exclude={"created_at"})
    )
    judgment = EvaluationJudgment.model_validate(rubric_record["judgment"])
    assert (judgment.rubric_id, judgment.criterion, judgment.level, judgment.score) == (
        "evidence", "grounding", "complete", 0.9,
    )
    assert (judgment.reviewer_id, judgment.run_id, judgment.artifact_ref, judgment.notes) == (
        "rubric-reviewer", "offline-run", "artifact:offline-source", "Source checked",
    )
    rubric_revision = saved_rubric["curation_export"]
    assert rubric_revision["krippendorff_alpha"] is None
    assert rubric_revision["ledger_path"] == node_revision["ledger_path"]
    assert rubric_revision["curation_ledger_fingerprint"] == node_revision["curation_ledger_fingerprint"]
    assert json.loads(node_ledger_path.read_bytes()) == node_ledger_data
    rubric_judgments_path = Path(rubric_revision["judgments_path"])
    rubric_snapshot = rubric_judgments_path.read_bytes()
    mixed_judgments = TypeAdapter(list[EvaluationJudgment]).validate_json(rubric_snapshot)
    assert judgment in mixed_judgments
    assert {j.criterion for j in mixed_judgments} == {"grounding", "node_alignment", "edge_alignment"}
    assert len(mixed_judgments) == 5
    assert check("POST", rubric_path, json=rubric_request).json() == saved_rubric
    conflicting_ratings = dict(rubric_request, items=[
        dict(rating, adjudication_id="uncommitted-rubric-review"),
        dict(rating, level="partial"),
    ])
    curation_directory = rubric_dir.parent
    before_conflict = {p.name: p.read_bytes() for p in curation_directory.glob("*.json")}
    problem(client.post(rubric_path, json=conflicting_ratings), 409, "rubric-adjudication-conflict")
    assert {p.name: p.read_bytes() for p in curation_directory.glob("*.json")} == before_conflict
    assert get(rubric_path) == [rubric_record]
    assert get(nodes_path) == saved_nodes["stored_items"]
    assert get("/api/evaluation/adjudications")[0]["adjudication_id"] == "offline-review"

    # Populate neighboring scopes using the same artifact and overlapping labels.
    define_rubric(rubric.model_copy(update={"rubric_id": "other-rubric"}))
    for suffix, scope in (
        ("rubric", {"rubric_id": "other-rubric"}),
        ("criterion", {"criterion": "node_alignment"}),
        ("run", {"run_id": "other-run"}),
    ):
        outside = dict(rating, adjudication_id=f"other-{suffix}", reviewer_id=f"other-{suffix}")
        check("POST", rubric_path, json=dict(rubric_request, items=[outside], **scope))
    define_rubric(rubric.model_copy(update={"description": "Revised rubric"}))
    outside = dict(rating, adjudication_id="other-version", reviewer_id="other-version")
    check("POST", rubric_path, json=dict(rubric_request, items=[outside]))
    define_rubric(rubric)

    comparison_report = EvaluationReport(
        evaluation_id="candidate-report", dataset_id="offline-dataset",
        provenance=ProvenanceBinding(run_id="candidate-run"),
    )
    (settings.reports_dir / "report_candidate-run.json").write_text(
        comparison_report.model_dump_json(), encoding="utf-8",
    )
    # Replayable STNB reports publish their Markdown with the JSON metrics.
    stnb_report_path = "/api/evaluation/reports/eval_stnb-run"
    stnb_markdown = "# Saved STNB\n- PFS: 0.5\n"
    stnb_report = EvaluationReport(
        evaluation_id="eval_stnb-run", dataset_id="reference.jsonld",
        provenance=ProvenanceBinding(run_id="stnb-run", evaluation_regime="oracle_span"),
        summary=stnb_markdown,
    )
    (settings.reports_dir / "report_stnb-run.json").write_text(json.dumps({
        "evaluation_id": stnb_report.evaluation_id, "run_ids": ["stnb-run"],
        "dataset_ref": stnb_report.dataset_id, "dataset_type": "structuralist",
        "outcome": "fail", "key_metrics": {"pfs": 0.5},
        "contract_report": stnb_report.model_dump(mode="json"),
        "structuralist_replay": {"sim_threshold": 0.5, "min_mcc": 1.0, "min_pfs": 0.8},
        "summary_markdown": stnb_markdown,
    }), encoding="utf-8")
    (settings.reports_dir / "report_stnb-run.md").write_text("Historical Markdown", encoding="utf-8")
    assert get(stnb_report_path)["key_metrics"]["pfs"] == 0.5
    assert check("GET", stnb_report_path + "/markdown").text == stnb_markdown
    run_request = {"run_id": "offline-run", "benchmark_id": "offline-reference"}
    stress_request = {"benchmark_id": "offline-reference", "source_paths": [str(source)]}
    manifest_request = {"manifest_path": str(manifest_file)}
    snapshot = {"core_axioms": {"str:law": "Synthetic law"}, "auxiliary_hypotheses": [], "anomalies": []}
    trajectory_request = {"snapshots": [
        dict(snapshot, empirical_content=["observation-1"]),
        dict(snapshot, empirical_content=["observation-1", "observation-2"]),
    ]}
    for path, payload in (
        ("/api/runs", {}),
        ("/api/runs/offline-run/cancel", {}),
        ("/api/config/invalidation-preview", {}),
        ("/api/evaluation/run", run_request),
        ("/api/evaluation/manifest", manifest_request),
        ("/api/evaluation/compare", {"run_id_a": "offline-run", "run_id_b": "candidate-run"}),
        ("/api/evaluation/dynamics/trajectory", trajectory_request),
        ("/api/evaluation/stress-test", stress_request),
        (report_path + "/adjudicate-and-recalculate", body),
        (stnb_report_path + "/adjudicate-and-recalculate", body),
        ("/api/evaluation/jobs/run", run_request),
        ("/api/evaluation/jobs/manifest", manifest_request),
        ("/api/evaluation/jobs/ablation", {
            "stage_key": "global_relations",
            "benchmark_id": "offline-reference",
            "source_paths": [str(source)],
            "variants": [
                {"name": "enabled", "use_csls": True},
                {"name": "disabled", "use_csls": False},
            ],
        }),
        ("/api/evaluation/jobs/uncancelled-job/cancel", {}),
    ):
        problem(check("POST", path, 501, json=payload), 501, "worker-extra-required")
    assert get("/api/evaluation/jobs/uncancelled-job")["status"] == "running"
    assert reader.mock_calls == []
    assert covered == registered, {"unverified": registered - covered}

    # Optional execution is represented only by its port; the service still chooses the mode.
    worker = create_autospec(EvaluationExecutionPort, instance=True, spec_set=True)
    service.worker = worker
    assert get(overlay_path) == overlay
    assert get(report_path + "/robustness") == robustness.model_dump(mode="json")
    assert worker.mock_calls == []
    for path in (
        unsaved_report_path + "/graph-overlay",
        "/api/evaluation/reports/missing-report/graph-overlay",
        "/api/runs/missing-run/evaluation/graph-overlay",
    ):
        problem(client.get(path), 404, "evaluation-overlay-unavailable")
    assert worker.mock_calls == []
    saved_robustness_paths = set(settings.reports_dir.glob("robustness_*.json"))
    problem(client.get(unsaved_report_path + "/robustness"), 404, "robustness-report-not-found")
    assert set(settings.reports_dir.glob("robustness_*.json")) == saved_robustness_paths
    worker.execute_stress_test.assert_not_called()
    worker.can_run_stage_ablation = False
    stress_path = "/api/evaluation/stress-test"
    problem(client.post(stress_path, json=stress_request), 501, "worker-extra-required")
    worker.can_run_stage_ablation = True
    settings.execution_enabled = False
    problem(client.post(stress_path, json=stress_request), 403, "execution-disabled")
    settings.execution_enabled = True
    settings.read_only = True
    problem(client.post(stress_path, json=stress_request), 403, "read-only-mode")
    settings.read_only = False
    worker.execute_stress_test.assert_not_awaited()

    def complete_stress(request, evaluation_id):
        assert evaluation_id.startswith("stress-")
        assert request == StressTestRequest.model_validate(stress_request)
        return robustness.model_copy(update={"evaluation_id": evaluation_id})

    worker.execute_stress_test.side_effect = complete_stress
    result = check("POST", stress_path, 201, json=stress_request).json()
    assert result["sweeps"] == robustness.model_dump(mode="json")["sweeps"]
    worker.execute_stress_test.assert_awaited_once()

    overlapping = {"items": [dict(body["items"][0],
        adjudication_id="overlapping-review", adjudicated_by="second-reviewer")]}
    worker.compute_agreement.return_value = 0.75
    reviewed = check("POST", "/api/evaluation/adjudications", json=overlapping).json()
    assert reviewed["curation_export"]["krippendorff_alpha"] == 0.75
    worker.compute_agreement.assert_called_once()
    assert {judgment.reviewer_id for judgment in worker.compute_agreement.call_args.args[0]} == {
        "reviewer", "second-reviewer",
    }

    conflict = dict(node_review, adjudication_id="conflicting-review", adjudicated_by="another-node-reviewer",
                    decision="cannot_link", rationale="Different referents")
    worker.compute_agreement.reset_mock()
    worker.compute_agreement.return_value = 0.25
    revised_nodes = check("POST", nodes_path, json={"items": [conflict]}).json()
    revised_export = revised_nodes["curation_export"]
    assert revised_export["krippendorff_alpha"] == 0.25
    worker.compute_agreement.assert_called_once()
    node_judgments = worker.compute_agreement.call_args.args[0]
    assert {judgment.criterion for judgment in node_judgments} == {"node_alignment"}
    pair_ref = stable_fingerprint(["offline-run", ["p", "q"]])
    pair_judgments = [judgment for judgment in node_judgments if judgment.artifact_ref == pair_ref]
    assert [(j.level, j.reviewer_id, j.notes, j.run_id) for j in pair_judgments] == [
        ("must_link", "node-reviewer", "Same entity", "offline-run"),
        ("cannot_link", "another-node-reviewer", "Different referents", "offline-run"),
    ]
    revised_ledger = EpistemicCurationLedger.model_validate_json(Path(revised_export["ledger_path"]).read_bytes())
    assert revised_ledger.is_cannot_link("p", "q") and not revised_ledger.is_must_link("p", "q")
    assert revised_ledger.is_must_link("z", "y")
    assert revised_ledger.get_relation_override("q", "z").relation_type == "REJECTED"
    assert revised_export["curation_ledger_fingerprint"] != node_revision["curation_ledger_fingerprint"]
    assert json.loads(node_ledger_path.read_bytes()) == node_ledger_data

    worker.compute_agreement.reset_mock()
    worker.compute_agreement.return_value = 0.5
    second_rating = dict(
        rating, adjudication_id="second-rubric-review", reviewer_id="second-rubric-reviewer",
        level="partial", judged_at="2025-11-01T12:00:00Z",
    )
    overlapping_ratings = dict(rubric_request, items=[second_rating])
    revised_rubric = check("POST", rubric_path, json=overlapping_ratings).json()
    rubric_export = revised_rubric["curation_export"]
    assert rubric_export["krippendorff_alpha"] == 0.5
    assert rubric_export["curation_ledger_fingerprint"] == revised_export["curation_ledger_fingerprint"]
    worker.compute_agreement.assert_called_once()
    rubric_judgments = worker.compute_agreement.call_args.args[0]
    assert len(rubric_judgments) == 2
    assert {j.reviewer_id: j.score for j in rubric_judgments} == {
        "rubric-reviewer": 0.9, "second-rubric-reviewer": 0.4,
    }
    assert {(j.rubric_id, j.criterion, j.run_id, j.artifact_ref) for j in rubric_judgments} == {
        ("evidence", "grounding", "offline-run", "artifact:offline-source"),
    }
    assert rubric_judgments_path.read_bytes() == rubric_snapshot
    worker.compute_agreement.reset_mock()
    assert check("POST", rubric_path, json=overlapping_ratings).json() == revised_rubric
    worker.compute_agreement.assert_called_once()
    saved_ratings = get(rubric_path)
    assert len(saved_ratings) == 6

    service.worker = None
    settings.read_only = True
    denied_benchmark = dict(registration, id="denied-offline")
    denied_review = {"items": [dict(body["items"][0], adjudication_id="denied-review")]}
    problem(client.post(benchmarks_path, json=denied_benchmark), 403, "read-only-mode")
    problem(client.post("/api/evaluation/adjudications", json=denied_review), 403, "read-only-mode")
    denied_node = dict(node_review, adjudication_id="denied-node-review")
    problem(client.post(nodes_path, json={"items": [denied_node]}), 403, "read-only-mode")
    denied_rating = dict(rating, adjudication_id="denied-rubric-review")
    before_denial = {p.name: p.read_bytes() for p in curation_directory.glob("*.json")}
    problem(client.post(rubric_path, json=dict(rubric_request, items=[denied_rating])), 403, "read-only-mode")
    assert {p.name: p.read_bytes() for p in curation_directory.glob("*.json")} == before_denial
    assert get(rubric_path) == saved_ratings
    assert get(nodes_path) == revised_nodes["stored_items"]
    assert not (catalog_dir / "denied-offline.jsonld").exists()
    assert {item["adjudication_id"] for item in get("/api/evaluation/adjudications")} == {
        "offline-review", "overlapping-review",
    }

with TestClient(create_app(settings)) as reopened:
    assert reopened.get(nodes_path).json() == revised_nodes["stored_items"]
    assert reopened.get(rubric_path).json() == saved_ratings
    assert reopened.get("/api/evaluation/reports/eval_run-demo-festinger1959/graph-overlay").status_code == 404
    assert reopened.get(report_path + "/robustness").json() == robustness.model_dump(mode="json")

demo_settings = settings.model_copy(update={"demo_mode": True})
demo_run = "run-demo-festinger1959"
demo_id = f"eval_{demo_run}"
demo_path = f"/api/evaluation/reports/{demo_id}/graph-overlay"
with TestClient(create_app(demo_settings)) as demo:
    demo_robustness = demo.get(f"/api/evaluation/reports/{demo_id}/robustness")
    assert demo_robustness.status_code == 200 and "baseline_f1" in demo_robustness.json()
    response = demo.get(demo_path, params={"include_ghosts": "false"})
    assert response.status_code == 200, response.text
    demo_overlay = response.json()
    assert demo_overlay["evaluation_id"] == demo_id and demo_overlay["run_id"] == demo_run
    assert demo_overlay["benchmark_id"] == "stnb_festinger_carlsmith_1959"
    assert len(demo_overlay["nodes"]) == 9 and len(demo_overlay["edges"]) == 8
    assert sum(edge["predicate"] == "attacks" for edge in demo_overlay["edges"]) == 2
    assert demo.get(f"/api/runs/{demo_run}/evaluation/graph-overlay").json() == demo_overlay
    filtered = demo.get(demo_path, params={"filter_status": "false_negative"}).json()
    assert filtered["nodes"] == filtered["edges"] == []
    assert filtered["summary_counts"] == demo_overlay["summary_counts"]
    psychology_path = "/api/evaluation/reports/eval_run-demo-psychology/graph-overlay"
    assert demo.get(psychology_path).status_code == 404

    local_report = EvaluationReport(
        evaluation_id=demo_id, dataset_id="local",
        provenance=ProvenanceBinding(run_id=demo_run),
    )
    (demo_settings.reports_dir / f"report_{demo_run}.json").write_text(
        local_report.model_dump_json(), encoding="utf-8",
    )
    assert demo.get(demo_path).status_code == 404

assert not blocked.intersection(sys.modules)
"""
    )
    _run_worker_free(script, tmp_path)


def test_benchmark_catalog_without_workers(tmp_path: Path) -> None:
    """Verify the catalog routes against checked-in gold and temporary splits."""
    script = (
        _WORKER_IMPORT_GUARD
        + r"""
import json

from fastapi.testclient import TestClient
from episteme_contracts.evaluation import GraphQABenchmarkReference, GraphQAItem
from episteme_studio.adapters.evaluation.benchmark_catalog import BenchmarkCatalogReader
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings

root = Path(sys.argv[1])
with TestClient(create_app(StudioSettings(
    runs_dir=root / "runs",
    reports_dir=root / "reports",
    artifacts_dir=root / "artifacts",
))) as client:
    def get(path):
        response = client.get(path)
        assert response.status_code == 200, response.text
        return response.json()

    benchmarks = {row["id"]: row for row in get("/api/evaluation/benchmarks")}

    def preview(benchmark_id, limit=1):
        return get(f"/api/evaluation/benchmarks/{benchmark_id}/preview?limit={limit}")

    def validate(content):
        response = client.post("/api/evaluation/benchmarks/validate", json={"content": content})
        assert response.status_code == 200, response.text
        return response.json()

    manifests = {row["id"]: row for row in get("/api/evaluation/manifests")}
    assert manifests["eval_stnb"]["gold_available"]
    scierc_manifest = manifests["eval_scierc"]
    assert scierc_manifest["gold_path"] == "datasets/scierc/test.json"
    scierc = benchmarks["scierc_scientific_ie"]
    assert scierc["tier"] == "tier1_external"
    if not Path(scierc["gold_standard_path"]).is_file():
        assert not scierc["available"]
        assert not scierc["splits"]

    # Use checked-in STNB gold and their existing source/sidecar conventions.
    for benchmark_id in (
        "stnb_cpm_pilot", "stnb_festinger_carlsmith_1959", "stnb_cognitive_dissonance",
        "stnb_freud_unbewusste_1915_de", "stnb_wundt_grundriss_1896_de",
    ):
        entry = benchmarks[benchmark_id]
        assert entry["tier"] == "tier3_stnb"
        assert entry["available"]
        content = Path(entry["gold_standard_path"]).read_text(encoding="utf-8")
        outcome = validate(content)
        assert outcome["is_valid"], outcome
        assert outcome["total_triples"] > 0 and outcome["root_element"]
        result = preview(benchmark_id, limit=8)
        assert result["total_records"] == outcome["total_entities"]
        assert result["records"][0]["class_or_category"] == "TheoryElement"
        assert result["records"][0]["label_or_text"] != result["records"][0]["record_id"]
        assert any(row["source_doc"] for row in result["records"])
        details = entry["structuralist_details"]
        assert details["poset_preview"]["edges"]
        assert details["invariants"]["specialization_depth"] > 0

    cpm_queries = benchmarks["stnb_competency_queries"]
    assert validate(Path(cpm_queries["queries_path"]).read_text())["is_valid"]
    target_ids = ["str:M_CPM_Newton2"]
    assert preview("stnb_competency_queries")["records"][0]["extra"]["target_nodes"] == target_ids
    assert cpm_queries["retrieval_details"]["sample_queries"][0]["target_nodes"] == target_ids
    fc_queries = benchmarks["stnb_festinger_carlsmith_1959"]["queries_path"]
    assert validate(Path(fc_queries).read_text())["is_valid"]

    # Seed temporary local fixtures in the same shapes produced by Suite 15.
    data = root / "catalog"
    manifest_dir = data / "manifests"
    manifest_dir.mkdir(parents=True)
    (data / "scierc").mkdir()
    (manifest_dir / "eval_local_scierc.yml").write_text(
        "run_id: local-scierc\ncorpus:\n  dataset_type: scierc\n"
        "  gold_standard_path: scierc/local.json\n"
    )
    (manifest_dir / "malformed.yaml").write_text("corpus: [")
    (manifest_dir / "escape.yaml").write_text(
        "corpus:\n  dataset_type: scierc\n  gold_standard_path: ../../outside.json\n"
    )
    (root / "outside.json").write_text("{}")
    doc = {
        "doc_key": "paper-one",
        "sentences": [["Models", "use"], ["data", "."]],
        "ner": [[[0, 0, "Method"]], [[2, 2, "Material"]]],
        "relations": [[[0, 0, 2, 2, "USED-FOR"]], []],
        "clusters": [[[0, 0], [2, 2]]],
    }
    jsonl = json.dumps(doc) + "\n" + json.dumps({**doc, "doc_key": "paper-two"})
    (data / "scierc" / "local.json").write_text(jsonl)
    qa = GraphQABenchmarkReference(
        dataset_id="sample",
        corpus_regime="counterfactual",
        upper_bound_kind="gold_passages",
        canonical_closed_book_mask={"q1": False},
        canonical_mask_reader_fingerprint="reader-sha256-abc",
        items=(GraphQAItem(
            query_id="q1", query="Where did Alice study?", gold_answer="ETH Zurich",
            gold_passages=("Alice attended ETH Zurich.",), document_id="paper-one",
        ),),
    ).model_dump_json()
    (data / "sample.graphqa.json").write_text(qa)
    client.app.state.evaluation_service.benchmarks = BenchmarkCatalogReader(data)
    entries = {row["id"]: row for row in get("/api/evaluation/benchmarks")}
    local = {row["id"]: row for row in get("/api/evaluation/manifests")}
    assert "malformed" not in local and not local["escape"]["gold_available"]
    scierc = entries["scierc_scientific_ie"]
    assert scierc["gold_standard_path"] == local["eval_local_scierc"]["resolved_gold_path"]
    assert scierc["splits"]["gold"]["item_count"] == 2
    assert "Generic" in scierc["extraction_details"]["entity_types"]
    assert scierc["extraction_details"]["sentence_count"] == 4
    result = preview("scierc_scientific_ie")
    assert result["format"] == "jsonl" and result["total_records"] == 2
    assert len(result["records"]) == 1
    assert result["records"][0]["label_or_text"] == "Models use data ."
    assert result["records"][0]["extra"]["relations"][0][0] == [0, 0, 2, 2, "USED-FOR"]
    assert validate(jsonl)["total_triples"] == 2
    assert validate(jsonl)["total_entities"] == 4
    assert not validate(json.dumps(doc) + "\n" + json.dumps(doc))["is_valid"]
    assert not validate(json.dumps({**doc, "ner": [[[0, 9, "Method"]]]}))["is_valid"]
    assert not validate(json.dumps({**doc, "relations": [[[0, 0, 3, 3, "USED-FOR"]]]}))["is_valid"]

    assert entries["sample"]["tier"] == "tier2_graph_qa"
    assert entries["sample"]["dataset_type"] == "graph_qa"
    assert entries["sample"]["splits"]["gold"]["item_count"] == 1
    assert entries["sample"]["graph_qa_details"] == {
        "dataset_id": "sample",
        "corpus_regime": "counterfactual",
        "upper_bound_kind": "gold_passages",
        "has_canonical_closed_book_mask": True,
        "canonical_closed_book_mask_size": 1,
        "canonical_mask_reader_fingerprint": "reader-sha256-abc",
        "item_count": 1,
    }
    result = preview("sample")
    assert result["records"][0]["extra"]["gold_answer"] == "ETH Zurich"
    assert result["records"][0]["class_or_category"] == "counterfactual"
    assert validate(qa)["is_valid"]
    assert not validate(qa.replace('"reasoning_hop_count":1', '"reasoning_hop_count":0'))["is_valid"]
    invalid_mask = {**json.loads(qa), "canonical_closed_book_mask": {"unknown": True}}
    assert not validate(json.dumps(invalid_mask))["is_valid"]
    assert not validate('{"items":[]}')['is_valid']
    response = client.post("/api/evaluation/benchmarks/validate", json={"content": []})
    assert response.status_code == 422, response.text
    assert not validate('[{"id": 8, "claim": "Two documents disagree"}]')["is_valid"]
    assert not validate('{"@graph": [null]}')["is_valid"]
    cycle = validate(json.dumps({"@graph": [
        {"@id": "a", "str:specializes": "b"},
        {"@id": "b", "str:specializes": "a"},
    ]}))
    assert not cycle["is_valid"]
    assert {issue["rule_id"] for issue in cycle["issues"]} == {"DAG_CYCLE_DETECTED"}
    assert validate(json.dumps({"@graph": [
        {"@id": "a", "str:attacks": "b"},
        {"@id": "b", "str:attacks": "a"},
    ]}))["is_valid"]

assert not blocked.intersection(sys.modules)
"""
    )
    _run_worker_free(script, tmp_path)


def test_external_kg_catalog_without_workers(tmp_path: Path) -> None:
    """Exercise declared KG resources, preview caps, and annotation errors."""
    script = (
        _WORKER_IMPORT_GUARD
        + r"""
import json

from fastapi.testclient import TestClient
from episteme_studio.adapters.evaluation.benchmark_catalog import BenchmarkCatalogReader
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings

root = Path(sys.argv[1])
data = root / "catalog"
manifests = data / "manifests"
manifests.mkdir(parents=True)

def declare(name, kind, gold, companion_key, companion=None):
    # JSON is also valid YAML and keeps the temporary manifest fields explicit.
    corpus = {"dataset_type": kind, "gold_standard_path": gold}
    if companion is not None:
        corpus[companion_key] = companion
    (manifests / f"{name}.yaml").write_text(json.dumps({"corpus": corpus}))

def write(name, payload):
    content = json.dumps(payload)
    (data / name).write_text(content)
    return content

redocred = {
    "title": "Acme",
    "sents": [["Alice", "founded", "Acme"], ["Acme", "is", "in", "Berlin"]],
    "vertexSet": [
        [{"name": "Alice", "type": "PER", "sent_id": 0, "pos": [0, 1]}],
        [{"name": "Acme", "type": "ORG", "sent_id": 0, "pos": [2, 3]},
         {"name": "Acme", "type": "ORG", "sent_id": 1, "pos": [0, 1]}],
        [{"name": "Berlin", "type": "LOC", "sent_id": 1, "pos": [3, 4]}],
    ],
    "labels": [
        {"h": 1, "t": 2, "r": "P17", "evidence": [1]},
        {"h": 0, "t": 2, "r": "P571", "evidence": [0, 1]},
    ],
}
gold = write("revised.json", [redocred] * 102)
relations = write("rel_info.json", {"P17": "country", "P571": "inception"})
declare("eval_revision", "redocred", "revised.json", "rel_info_path", "rel_info.json")
declare("eval_no_relations", "redocred", "revised.json", "rel_info_path")

text2kg = {
    "id": "london",
    "sent": "Ada Lovelace was born in London.",
    "triples": [{"sub": "Ada Lovelace", "rel": "bornIn", "obj": "London"}],
}
other = {
    "sentence": "Grace Hopper was born in New York.",
    "triples": [["Grace Hopper", "P19", "New York"]],
}
text_gold = "\n".join(map(json.dumps, [text2kg, other]))
(data / "samples.jsonl").write_text(text_gold)
write("unlisted.json", [text2kg])
ontology = write("ontology.json", {
    "concepts": [{"qid": "Q5"}, "City"],
    "relations": [{"label": "bornIn", "pid": "P19"}],
})
declare("eval_ontology", "text2kgbench", "samples.jsonl", "ontology_path", "ontology.json")
declare("eval_missing_ontology", "text2kgbench", "samples.jsonl", "ontology_path", "gone.json")
(root / "external.json").write_text(ontology)
(data / "symlink.json").symlink_to(root / "external.json")
declare("eval_escape", "text2kgbench", "samples.jsonl", "ontology_path", "symlink.json")
declare("eval_missing_gold", "text2kgbench", "gone.jsonl", "ontology_path", "ontology.json")

with TestClient(create_app(StudioSettings(
    runs_dir=root / "runs", reports_dir=root / "reports", artifacts_dir=root / "artifacts",
))) as client:
    client.app.state.evaluation_service.benchmarks = BenchmarkCatalogReader(data)
    base = "/api/evaluation"

    def get(path):
        response = client.get(f"{base}/{path}")
        assert response.status_code == 200, response.text
        return response.json()

    def validate(content, companion=None):
        payload = {"content": content}
        if companion is not None:
            payload["companion_content"] = companion
        response = client.post(f"{base}/benchmarks/validate", json=payload)
        assert response.status_code == 200, response.text
        return response.json()

    def invalid(content, companion, message):
        outcome = validate(content, companion)
        assert not outcome["is_valid"], outcome
        assert outcome["issues"][0]["rule_id"] == "INVALID_RECORDS", outcome
        assert message in outcome["issues"][0]["message"], outcome

    entries = {
        row["id"]: row for row in get("benchmarks") if row["dataset_type"] is not None
    }
    assert set(entries) == {
        "eval_revision", "eval_ontology", "eval_no_relations",
        "eval_missing_ontology", "eval_escape", "eval_missing_gold",
    }
    for name, companion in (("eval_revision", "rel_info"), ("eval_ontology", "ontology")):
        entry = entries[name]
        assert entry["available"] and entry["tier"] == "tier1_external", entry
        assert entry["task_type"] == "extraction"
        assert set(entry["splits"]) == {"gold", companion}
        assert Path(entry["splits"][companion]["path"]).parent == data

    for name, field in (
        ("eval_no_relations", "rel_info_path"),
        ("eval_missing_ontology", "ontology_path"),
        ("eval_escape", "ontology_path"),
        ("eval_missing_gold", "gold_standard_path"),
    ):
        assert not entries[name]["available"], name
        response = client.get(f"{base}/benchmarks/{name}/preview")
        assert response.status_code == 404 and field in response.text, response.text
    manifest_entries = {row["id"]: row for row in get("manifests")}
    assert manifest_entries["eval_ontology"]["companion_available"]
    assert not manifest_entries["eval_escape"]["companion_available"]

    revision_path = "benchmarks/eval_revision/preview"
    result = get(f"{revision_path}?limit=1")
    assert result["format"] == "json" and result["total_records"] == 102, result
    assert len(result["records"]) == 1
    row = result["records"][0]
    assert row["record_id"] == "redocred::0::Acme"
    assert row["label_or_text"] == "Alice founded Acme Acme is in Berlin"
    assert row["extra"]["vertexSet"][1][1]["pos"] == [0, 1]
    assert row["extra"]["labels"][1]["evidence"] == [0, 1]
    assert row["extra"]["relation_names"]["P17"] == "country"
    assert len(get(revision_path)["records"]) == 50
    assert len(get(f"{revision_path}?limit=10000")["records"]) == 100
    assert get(f"{revision_path}?limit=0")["total_records"] == 102
    assert get(f"{revision_path}?limit=-1")["records"] == []

    result = get("benchmarks/eval_ontology/preview?limit=1")
    assert result["format"] == "jsonl" and result["total_records"] == 2, result
    assert len(result["records"]) == 1
    assert result["records"][0]["extra"]["triples"] == [["Ada Lovelace", "bornIn", "London"]]
    assert get("benchmarks/eval_ontology/preview")["records"][1]["record_id"] == "text2kgbench_item_1"

    outcome = validate(gold, relations)
    assert outcome["is_valid"] and outcome["total_entities"] == 306
    assert outcome["total_triples"] == 204
    outcome = validate(text_gold, ontology)
    assert outcome["is_valid"] and outcome["total_entities"] == 4
    assert outcome["total_triples"] == 2
    assert validate(json.dumps([text2kg, other]), ontology)["is_valid"]
    assert validate(text_gold)["is_valid"]

    for changes, location in (
        ({"sent_id": 9}, "vertexSet[0][0].sent_id"),
        ({"pos": [1, 1]}, "vertexSet[0][0].pos"),
        ({"pos": [0, 4]}, "vertexSet[0][0].pos"),
    ):
        mention = {**redocred["vertexSet"][0][0], **changes}
        invalid(
            json.dumps([{**redocred, "vertexSet": [[mention], *redocred["vertexSet"][1:]]}]),
            relations, location,
        )
    for changes, location in (
        ({"h": 3}, "labels[0].h/t"),
        ({"evidence": [2]}, "labels[0].evidence"),
        ({"r": "P999"}, "missing from rel_info"),
    ):
        invalid(
            json.dumps([{**redocred, "labels": [{**redocred["labels"][0], **changes}]}]),
            relations, location,
        )
    invalid(gold, '["P17"]', "Invalid rel_info companion")
    invalid(text_gold, '{"concepts": [null], "relations": ["bornIn"]}', "ontology.concepts[0]")
    invalid(text_gold, '{"concepts": ["Person"], "relations": [null]}', "ontology.relations[0]")
    invalid(
        json.dumps({**text2kg, "triples": [["Ada Lovelace", "unknown", "London"]]}),
        ontology, "missing from ontology.relations",
    )
    invalid(json.dumps({**text2kg, "triples": [{"sub": "Ada"}]}), ontology, "triples")
    invalid(json.dumps([text2kg, text2kg]), ontology, "duplicate id")

    (data / "ontology.json").write_text('{"concepts": [], "relations": []}')
    response = client.get(f"{base}/benchmarks/eval_ontology/preview")
    assert response.status_code == 404 and "ontology.concepts" in response.text, response.text

assert not blocked.intersection(sys.modules)
"""
    )
    _run_worker_free(script, tmp_path)


def test_scifact_catalog_without_workers(tmp_path: Path) -> None:
    """Verify worker-free SciFact discovery, rationale previews, and validation."""
    script = (
        _WORKER_IMPORT_GUARD
        + r"""
import json

from fastapi.testclient import TestClient
from episteme_studio.adapters.evaluation.benchmark_catalog import BenchmarkCatalogReader
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings

root = Path(sys.argv[1])
data = root / "catalog"
manifests = data / "manifests"
manifests.mkdir(parents=True)

def jsonl(*rows):
    return "\n".join(map(json.dumps, rows))

doc = {"doc_id": 101, "title": "Cell Study", "abstract": ["Background.", "Gene X drives Y."]}
support = {
    "id": 0, "claim": "Gene X drives Y.",
    "evidence": {"101": [{"sentences": [1], "label": "SUPPORT"}]}, "cited_doc_ids": [101],
}
refute = {**support, "id": 1, "evidence": {"101": [{"sentences": [0], "label": "CONTRADICT"}]}}
nei = {**support, "id": 2, "evidence": {}}
unlabeled = {key: value for key, value in {**support, "id": 3}.items() if key != "evidence"}
claims = jsonl(support, refute, nei, unlabeled, *({**nei, "id": n} for n in range(4, 102)))
(data / "claims_dev.jsonl").write_text(claims)
(data / "corpus.jsonl").write_text(jsonl(doc))
(data / "unlisted-claims.jsonl").write_text(claims)

for manifest_id, path in (("eval_scifact_dev", "corpus.jsonl"), ("eval_scifact_missing", "missing.jsonl")):
    (manifests / f"{manifest_id}.yaml").write_text(json.dumps({"corpus": {
        "dataset_type": "scifact", "gold_standard_path": "claims_dev.jsonl", "corpus_path": path,
    }}))

with TestClient(create_app(StudioSettings(
    runs_dir=root / "runs", reports_dir=root / "reports", artifacts_dir=root / "artifacts",
))) as client:
    client.app.state.evaluation_service.benchmarks = BenchmarkCatalogReader(data)
    base = "/api/evaluation"

    def get(path):
        response = client.get(f"{base}/{path}")
        assert response.status_code == 200, response.text
        return response.json()

    entries = {entry["id"]: entry for entry in get("benchmarks") if entry["dataset_type"] == "scifact"}
    assert set(entries) == {"eval_scifact_dev", "eval_scifact_missing"}
    ready = entries["eval_scifact_dev"]
    assert ready["available"] and ready["tier"] == "tier1_external"
    assert ready["task_type"] == "claim_verification"
    assert set(ready["splits"]) == {"gold", "corpus"}
    assert not entries["eval_scifact_missing"]["available"]
    missing = client.get(f"{base}/benchmarks/eval_scifact_missing/preview")
    assert missing.status_code == 404 and "corpus.corpus_path" in missing.text

    path = "benchmarks/eval_scifact_dev/preview"
    preview = get(f"{path}?limit=4")
    assert preview["total_records"] == 102 and preview["format"] == "jsonl"
    assert [row["class_or_category"] for row in preview["records"]] == [
        "Supported", "Refuted", "Insufficient Evidence", "Unlabeled",
    ]
    first = preview["records"][0]
    assert first["record_id"] == "0" and first["label_or_text"] == "Gene X drives Y."
    assert first["extra"]["cited_doc_ids"] == [101]
    assert first["extra"]["evidence"]["101"][0]["sentence_text"] == ["Gene X drives Y."]
    assert len(get(path)["records"]) == 50
    assert len(get(f"{path}?limit=1000")["records"]) == 100
    assert get(f"{path}?limit=0")["records"] == []

    def validate(raw, corpus=None, error=None):
        payload = {"content": raw}
        if corpus is not None:
            payload["companion_content"] = corpus
        response = client.post(f"{base}/benchmarks/validate", json=payload)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["is_valid"] == (error is None), result
        if error is not None:
            assert result["issues"][0]["rule_id"] == "INVALID_RECORDS", result
            assert error in result["issues"][0]["message"], result

    validate(claims)
    validate(claims, jsonl(doc))
    validate(jsonl(support, support), error="duplicate id 0")
    validate(claims, jsonl(doc, doc), "duplicate doc_id 101")
    validate(claims, json.dumps({"doc_id": 9}), "corpus line 1")
    validate(
        jsonl({**support, "cited_doc_ids": [999]}), jsonl(doc), "cites missing corpus doc_id 999",
    )
    validate(
        jsonl({**support, "evidence": {"999": support["evidence"]["101"]}}),
        jsonl(doc), "evidence references missing corpus doc_id 999",
    )
    for sentence, label, message in (
        (2, "SUPPORT", "evidence sentence index 2"),
        (-1, "SUPPORT", "sentences.0"),
        (1, "UNKNOWN", "Unknown SciFact evidence label"),
    ):
        invalid = {**support, "evidence": {"101": [{"sentences": [sentence], "label": label}]}}
        validate(jsonl(refute, invalid), jsonl(doc), message)

    # Validation includes claims beyond the displayed preview.
    (data / "claims_dev.jsonl").write_text(jsonl(support, {**refute, "cited_doc_ids": [999]}))
    malformed = client.get(f"{base}/{path}?limit=1")
    assert malformed.status_code == 404 and "cites missing corpus doc_id 999" in malformed.text

assert not blocked.intersection(sys.modules)
"""
    )
    _run_worker_free(script, tmp_path)


def test_argument_catalog_with_stubbed_dependencies(tmp_path: Path) -> None:
    """Exercise both argument formats with external evaluation ports stubbed."""
    script = (
        _WORKER_IMPORT_GUARD
        + r"""
import json
from unittest.mock import create_autospec

from fastapi import FastAPI
from fastapi.testclient import TestClient
from episteme_studio.adapters.evaluation.benchmark_catalog import BenchmarkCatalogReader
from episteme_studio.api.evaluation import router
from episteme_studio.ports.evaluation import (
    CurationLedgerPort, EvaluationExecutionPort, EvaluationReadPort,
)
from episteme_studio.ports.read import EvaluationArtifactPort
from episteme_studio.services.evaluation_service import EvaluationService

root = Path(sys.argv[1])
data = root / "catalog"
manifests = data / "manifests"
manifests.mkdir(parents=True)

xml = '''<arggraph id="micro_de">
  <edu id="e1">Ein Deckel hilft.</edu>
  <edu id="e2">Mieten steigen stark.</edu>
  <edu id="e3">Der Bau sinkt jedoch.</edu>
  <adu id="a1" type="pro"/><adu id="a2" type="pro"/><adu id="a3" type="opp"/>
  <edge id="c1" src="e1" trg="a1" type="seg"/>
  <edge id="c2" src="e2" trg="a2" type="seg"/>
  <edge id="c3" src="e3" trg="a3" type="seg"/>
  <edge id="r1" src="a2" trg="a1" type="sup"/>
  <edge id="r2" src="a3" trg="a1" type="reb"/>
  <edge id="r3" src="a3" trg="r1" type="und"/>
  <edge id="r4" src="a2" trg="r1" type="add"/>
</arggraph>'''
text = "Drug A was effective.\r\nControl mortality declined."
start = text.index("Control")
middle = text.index("declined")
brat = (
    "T1\tMajorClaim 0 20\tDrug A was effective\n"
    f"T2\tPremise {start} {start + 7};{middle} {middle + 8}\tControl declined\n"
    "R1\tPartial-Attack Arg2:T1 Arg1:T2\n"
)
(data / "micro_de.xml").write_text(xml, encoding="utf-8")
(data / "micro_en.xml").write_text(
    xml.replace("micro_de", "micro_en").replace("Ein Deckel hilft.", "A cap helps."),
    encoding="utf-8",
)
(data / "trial.ann").write_text(brat, encoding="utf-8")
(data / "trial.txt").write_bytes(text.encode("utf-8"))

def declare(name, kind, gold, companion=None):
    corpus = {"dataset_type": kind, "gold_standard_path": gold}
    if companion is not None:
        corpus["text_path"] = companion
    (manifests / f"{name}.yaml").write_text(json.dumps({"corpus": corpus}))

declare("micro_de", "arg_microtexts", "micro_de.xml")
declare("micro_en", "arg_microtexts", "micro_en.xml")
declare("micro_missing", "arg_microtexts", "missing.xml")
declare("trial", "abstrct", "trial.ann", "trial.txt")
declare("trial_missing", "abstrct", "trial.ann", "missing.txt")
(root / "outside.txt").write_text(text)
(data / "escape.txt").symlink_to(root / "outside.txt")
declare("trial_escape", "abstrct", "trial.ann", "escape.txt")

reports = create_autospec(EvaluationReadPort, instance=True, spec_set=True)
ledger = create_autospec(CurationLedgerPort, instance=True, spec_set=True)
reader = create_autospec(EvaluationArtifactPort, instance=True, spec_set=True)
worker = create_autospec(EvaluationExecutionPort, instance=True, spec_set=True)
app = FastAPI()
app.include_router(router)
app.state.evaluation_service = EvaluationService(
    reports=reports, ledger=ledger, reader=reader, worker=worker,
    benchmarks=BenchmarkCatalogReader(data), reports_dir=root / "reports",
)

with TestClient(app) as client:
    def get(path):
        response = client.get(f"/api/evaluation/{path}")
        assert response.status_code == 200, response.text
        return response.json()

    def validate(content, companion=None, error=None):
        payload = {"content": content}
        if companion is not None:
            payload["companion_content"] = companion
        response = client.post("/api/evaluation/benchmarks/validate", json=payload)
        assert response.status_code == 200, response.text
        outcome = response.json()
        assert outcome["is_valid"] == (error is None), outcome
        if error is not None:
            assert error in outcome["issues"][0]["message"], outcome
        return outcome

    entries = {
        entry["id"]: entry for entry in get("benchmarks")
        if entry["dataset_type"] in {"arg_microtexts", "abstrct"}
    }
    for identifier in ("micro_de", "micro_en", "trial"):
        assert entries[identifier]["available"]
        assert entries[identifier]["tier"] == "tier1_external"
        assert entries[identifier]["task_type"] == "argumentation"
    assert set(entries["micro_de"]["splits"]) == {"gold"}
    assert set(entries["trial"]["splits"]) == {"gold", "text"}
    for identifier, field in (
        ("micro_missing", "gold_standard_path"),
        ("trial_missing", "text_path"),
        ("trial_escape", "text_path"),
    ):
        assert not entries[identifier]["available"]
        response = client.get(f"/api/evaluation/benchmarks/{identifier}/preview")
        assert response.status_code == 404 and field in response.text, response.text

    preview = get("benchmarks/micro_de/preview?limit=4")
    assert preview["total_records"] == 7 and preview["format"] == "xml"
    assert len(preview["records"]) == 4
    assert preview["records"][0]["label_or_text"] == "Ein Deckel hilft."
    assert preview["records"][0]["extra"]["edu_ids"] == ["e1"]
    edges = get("benchmarks/micro_de/preview")["records"][3:]
    assert [(r["class_or_category"], r["extra"]["target"]) for r in edges] == [
        ("sup", "a1"), ("reb", "a1"), ("und", "r1"), ("add", "r1"),
    ]
    assert get("benchmarks/micro_en/preview?limit=1")["records"][0]["label_or_text"] == "A cap helps."
    assert get("benchmarks/micro_de/preview?limit=0")["records"] == []

    preview = get("benchmarks/trial/preview")
    assert preview["total_records"] == 3 and preview["format"] == "ann"
    assert preview["records"][1]["extra"]["spans"] == [[start, start + 7], [middle, middle + 8]]
    assert preview["records"][2]["class_or_category"] == "ATTACKS"
    assert preview["records"][2]["extra"]["source"] == "T2"
    assert len(get("benchmarks/trial/preview?limit=2")["records"]) == 2

    assert validate(xml)["total_entities"] == 3
    assert validate(xml)["total_triples"] == 4
    validate(xml.replace('trg="r1" type="add"', 'trg="r4" type="add"'), error="invalid endpoints")
    validate(xml.replace('src="e1" trg="a1"', 'src="a1" trg="a1"'), error="connect an EDU")
    validate(xml.replace('id="a3" type="opp"', 'id="a2" type="opp"'), error="duplicate ID")
    validate(xml.removesuffix("</arggraph>"), error="Invalid GraPat XML")

    assert validate(brat)["total_triples"] == 1
    assert validate(brat, text)["total_entities"] == 2
    validate(brat.replace("20\tDrug", "200\tDrug"), text, "out-of-bounds")
    validate(brat.replace("Control declined", "Control increased"), text, "quote does not match")
    validate(brat.replace("Arg2:T1", "Arg2:T9"), text, "missing T annotation")
    validate(brat.replace("Arg1:T2", "Arg2:T2"), text, "must name Arg1 and Arg2")
    validate(brat.replace("Arg1:T2", "Arg1:T1").replace("R1", "T1"), text, "duplicate ID")

for stub in (reports, ledger, reader, worker):
    assert stub.mock_calls == [], stub.mock_calls
assert not blocked.intersection(sys.modules)
"""
    )
    _run_worker_free(script, tmp_path)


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
