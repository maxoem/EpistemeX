"""Exercise Studio's measured pipeline experiments with the optional worker loaded."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from episteme_contracts.ablation import AblationArtifact, AblationStudyResult
from episteme_contracts.robustness import (
    RobustnessArtifact,
    robustness_artifact_filename,
)
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.phases.phase4_argument_mining.adu_segmenter import (
    ADUSegmentationOutput,
)
from episteme_pipeline.runs.persistence import JsonRunManifestStore
from episteme_pipeline.runtime.ports import ModelPorts
from episteme_studio.adapters.evaluation import worker_ablation, worker_robustness
from episteme_studio.app import create_app
from episteme_studio.settings import StudioSettings
from llama_index.core.embeddings import MockEmbedding


class DeterministicLLM:
    """Return empty, schema-valid structured predictions for the pipeline."""

    def fingerprint(self) -> dict[str, str]:
        """Describe the fixed test model."""
        return {"model": "empty-structured-predictions"}

    async def predict_text(self, prompt: Any, **_: Any) -> str:
        """Provide an empty unstructured response."""
        return ""

    async def predict_structured(
        self, output_cls: type[Any], *_: Any, **prompt_args: Any
    ) -> Any:
        """Instantiate the requested output schema with default values."""
        if output_cls is ADUSegmentationOutput:
            return output_cls(tagged_text=prompt_args["chunk_text"], adu_ids=[])
        return output_cls()


class ConstantReranker:
    """Score candidates deterministically without a downloaded model."""

    def predict(self, pairs: list[Any]) -> list[float]:
        """Return a constant score per pair."""
        return [0.9] * len(pairs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("benchmark_id", "stage_key", "expected_reuse"),
    [
        ("scierc_scientific_ie", "global_relations", (1, 2)),
        ("stnb_cpm_pilot", "entity_consolidation", (1, 2, 3)),
        ("stnb_cpm_pilot", "argument_mining", (1, 2, 3, 4, 5)),
    ],
)
async def test_worker_job_persists_readable_stage_ablation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    benchmark_id: str,
    stage_key: str,
    expected_reuse: tuple[int, ...],
) -> None:
    """Run the real pipeline factory, orchestrator, stores and Studio routes."""
    monkeypatch.chdir(tmp_path)
    datasets = tmp_path / "datasets"
    datasets.mkdir()
    (datasets / "scierc_test.json").write_text(
        json.dumps(
            {
                "doc_key": "corpus",
                "sentences": [["Models", "use", "data", "."]],
                "ner": [[[0, 0, "Method"], [2, 2, "Material"]]],
                "relations": [[[0, 0, 2, 2, "USED-FOR"]]],
            }
        ),
        encoding="utf-8",
    )
    source = tmp_path / "corpus.md"
    source.write_text("# Corpus\n\nModels use data.\n", encoding="utf-8")
    seeds_seen = []

    def models_for_seed(config: PipelineConfig, *, seed: int) -> ModelPorts:
        """Supply deterministic model ports at the worker composition seam."""
        seeds_seen.append(seed)
        return ModelPorts(
            llm=DeterministicLLM(),
            embedding_model=MockEmbedding(embed_dim=8),
            cross_encoder=ConstantReranker(),
        )

    monkeypatch.setattr(worker_ablation, "build_model_ports", models_for_seed)
    app = create_app(
        StudioSettings(
            runs_dir=tmp_path / "runs",
            artifacts_dir=tmp_path / "artifacts",
            reports_dir=tmp_path / "reports",
            execution_enabled=True,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/evaluation/jobs/ablation",
            json={
                "stage_key": stage_key,
                "benchmark_id": benchmark_id,
                "source_paths": [str(source)],
                "variants": [
                    {"name": "enabled", "use_csls": True},
                    {"name": "disabled", "use_csls": False},
                ],
                "seeds": [11, 23],
            },
        )
        assert response.status_code == 202, response.text
        job = response.json()
        assert job["request_type"] == "ablation"
        status_url = f"/api/evaluation/jobs/{job['job_id']}"
        study_url = f"/api/evaluation/ablations/{job['study_id']}"

        async with asyncio.timeout(10):
            while job["status"] in {"pending", "running"}:
                await asyncio.sleep(0.01)
                job = (await client.get(status_url)).json()
        assert job["status"] == "completed", job
        assert job["report_id"] is None
        response = await client.get(study_url)
        assert response.status_code == 200, response.text

    study = AblationArtifact.model_validate_json(response.content).result
    assert isinstance(study, AblationStudyResult)
    assert study.study_id == job["study_id"]
    assert study.seeds == (11, 23)
    assert seeds_seen == [11, 23]
    assert [row.variant_metadata for row in study.table] == [
        {"use_csls": True},
        {"use_csls": False},
    ]
    assert study.table[0].is_baseline
    assert len(study.comparisons_vs_baseline) == 2
    manifests = JsonRunManifestStore(tmp_path / "runs")
    for seed, run_id in study.base_run_ids_by_seed.items():
        base_manifest = manifests.read_manifest(run_id)
        assert base_manifest is not None
        assert base_manifest.parent_run_id is None
        assert base_manifest.config_snapshot["models"]["seed"] == seed
    for run in study.variant_runs:
        assert run.parent_run_id == study.base_run_ids_by_seed[run.seed]
        assert run.reused_phase_ordinals == expected_reuse
        assert run.upstream_artifacts_verified
        variant_manifest = manifests.read_manifest(run.run_id)
        assert variant_manifest is not None
        cfg = PipelineConfig.model_validate(variant_manifest.config_snapshot)
        stage_config = cfg.get_phase_config(stage_key)
        option = "arc_use_csls" if stage_key == "argument_mining" else "use_csls"
        assert stage_config is not None
        assert stage_config.model_dump()[option] == (run.variant_name == "enabled")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("benchmark_id", "operators", "noise_levels", "metric"),
    [
        (
            "scierc_scientific_ie",
            ["typo_insertion", "sentence_shuffle"],
            [0.50001, 0.50002],
            "knowledge_graph.t_f1",
        ),
        (
            "stnb_cpm_pilot",
            ["typo_insertion"],
            [0.5],
            "theory_net.component_completeness",
        ),
    ],
)
async def test_worker_persists_measured_robustness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    benchmark_id: str,
    operators: list[str],
    noise_levels: list[float],
    metric: str,
) -> None:
    """Run real pipeline and scorer composition with deterministic model ports."""
    monkeypatch.chdir(tmp_path)
    datasets = tmp_path / "datasets"
    datasets.mkdir()
    (datasets / "scierc_test.json").write_text(
        json.dumps(
            {
                "doc_key": "corpus",
                "sentences": [["Models", "use", "data", "."]],
                "ner": [[[0, 0, "Method"], [2, 2, "Material"]]],
                "relations": [[[0, 0, 2, 2, "USED-FOR"]]],
            }
        ),
        encoding="utf-8",
    )
    source = tmp_path / "corpus.md"
    text = "Models use data. Evidence supports models. Predictions guide experiments."
    source.write_text(text, encoding="utf-8")
    seeds_seen = []

    def models_for_seed(config: PipelineConfig, *, seed: int) -> ModelPorts:
        """Supply deterministic local ports with the requested seed."""
        assert config.models.seed == seed
        seeds_seen.append(seed)
        return ModelPorts(
            llm=DeterministicLLM(),
            embedding_model=MockEmbedding(embed_dim=8),
            cross_encoder=ConstantReranker(),
        )

    monkeypatch.setattr(worker_robustness, "build_model_ports", models_for_seed)
    settings = StudioSettings(
        runs_dir=tmp_path / "runs",
        artifacts_dir=tmp_path / "artifacts",
        reports_dir=tmp_path / "reports",
        execution_enabled=True,
    )
    app = create_app(settings)
    payload = {
        "source_paths": [str(source)],
        "benchmark_id": benchmark_id,
        "perturbation_types": operators,
        "noise_levels": noise_levels,
        "seed": 17,
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for invalid in (
            dict(payload, benchmark_id="missing"),
            dict(payload, source_paths=[str(tmp_path / "missing.md")]),
        ):
            response = await client.post("/api/evaluation/stress-test", json=invalid)
            assert response.status_code == 422, response.text
            assert response.json()["type"] == "invalid-stress-test"
        assert not list(settings.reports_dir.glob("robustness_*.json"))
        response = await client.post("/api/evaluation/stress-test", json=payload)
        assert response.status_code == 201, response.text
        artifact = RobustnessArtifact.model_validate_json(response.content)
        read_path = f"/api/evaluation/reports/{artifact.evaluation_id}/robustness"
        reopened = create_app(settings.model_copy(update={"read_only": True}))
        reopened.state.evaluation_service.worker = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=reopened), base_url="http://test"
        ) as read_client:
            response = await read_client.get(read_path)
            assert response.status_code == 200
            assert RobustnessArtifact.model_validate_json(response.content) == artifact

    saved_path = settings.reports_dir / robustness_artifact_filename(
        artifact.evaluation_id
    )
    assert RobustnessArtifact.model_validate_json(saved_path.read_bytes()) == artifact
    assert seeds_seen == [17]
    assert source.read_text(encoding="utf-8") == text
    assert [sweep.perturbator_name for sweep in artifact.sweeps] == operators
    run_ids = [run.run_id for sweep in artifact.sweeps for run in sweep.runs]
    assert len(run_ids) == len(set(run_ids))
    manifests = JsonRunManifestStore(settings.runs_dir)
    for sweep in artifact.sweeps:
        assert sweep.dataset_id == benchmark_id and sweep.seed == 17
        assert sweep.intensities == (0.0, *noise_levels)
        assert metric in sweep.aupc_by_metric
        assert sweep.clean_run_id == sweep.runs[0].run_id
        assert sweep.clean_source_fingerprint == sweep.runs[0].source_fingerprint
        for result in sweep.runs:
            manifest = manifests.read_manifest(result.run_id)
            assert (
                manifest is not None
                and manifest.source_fingerprint == result.source_fingerprint
            )
            assert manifest.config_snapshot["models"]["seed"] == 17
            assert result.report.provenance.run_id == result.run_id
            assert result.report.dataset_id == benchmark_id
            assert result.rdf_points
        if sweep.perturbator_name == "typo_insertion":
            for perturbed in sweep.runs[1:]:
                assert (
                    perturbed.text_mutated and perturbed.fingerprint_changed_from_clean
                )
