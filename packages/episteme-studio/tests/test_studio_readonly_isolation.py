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
        + """
from fastapi.testclient import TestClient
from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.evaluation import EvaluationJudgment
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.runs import CANONICAL_FORWARD_STAGES
from pydantic import TypeAdapter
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
    report = next(r for r in get("/api/evaluation/reports") if r["evaluation_id"] == "offline-report")
    assert report["run_ids"] == ["offline-run"]
    report_path = "/api/evaluation/reports/offline-report"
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
    saved_board = client.post(leaderboard_path, json={
        "pareto_axes": ["mrr", "cost", "duration", "total_tokens"],
    })
    assert saved_board.status_code == 200, saved_board.text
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
    response = client.post("/api/evaluation/adjudications", json=body)
    assert response.status_code == 200, response.text
    revision = response.json()["curation_export"]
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

    for path, body in (
        ("/api/runs", {}),
        ("/api/runs/offline-run/cancel", {}),
        ("/api/config/invalidation-preview", {}),
        ("/api/evaluation/run", {"run_id": "offline-run"}),
        ("/api/evaluation/manifest", {"manifest_path": "unused.yaml"}),
        ("/api/evaluation/stress-test", {"run_id": "offline-run"}),
        ("/api/evaluation/reports/offline-report/adjudicate-and-recalculate", {"items": []}),
        ("/api/evaluation/jobs/run", {"run_id": "offline-run"}),
        ("/api/evaluation/jobs/ablation", {
            "stage_key": "global_relations",
            "benchmark_id": "stnb_cpm_pilot",
            "source_paths": ["unused.md"],
            "variants": [
                {"name": "enabled", "use_csls": True},
                {"name": "disabled", "use_csls": False},
            ],
        }),
        ("/api/evaluation/jobs/offline-job/cancel", {}),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 501, (path, response.text)
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["type"] == "worker-extra-required"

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
    assert entries["sample"]["splits"]["gold"]["item_count"] == 1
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
