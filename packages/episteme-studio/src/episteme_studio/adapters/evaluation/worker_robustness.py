"""Run and publish Suite 15 pre-Stage-1 robustness experiments."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.robustness import (
    RobustnessArtifact,
    robustness_artifact_filename,
)
from episteme_eval.orchestration.robustness import (
    EndToEndRobustnessRunner,
    SentenceShufflePerturbator,
    TypoNoisePerturbator,
)
from episteme_pipeline.llm.cache import DiskCachedStructuredLLM, default_cache_dir
from episteme_pipeline.llm.structured import ensure_structured_llm
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.runtime.runner import build_model_ports

from episteme_studio.adapters.evaluation.worker_benchmark_experiment import (
    prepare_benchmark_experiment,
    resolve_experiment_benchmark,
)
from episteme_studio.domain.errors import InvalidStressTestError
from episteme_studio.domain.evaluation import StressTestRequest
from episteme_studio.ports.evaluation import BenchmarkCatalogPort
from episteme_studio.settings import StudioSettings


async def execute_stress_test(
    request: StressTestRequest,
    evaluation_id: str,
    benchmarks: BenchmarkCatalogPort,
    settings: StudioSettings,
) -> RobustnessArtifact:
    """Run a fixed pipeline backbone on clean and perturbed copies of the same input."""
    try:
        gold_path, dataset_type = resolve_experiment_benchmark(
            benchmarks, request.benchmark_id
        )
        paths = [Path(path).resolve() for path in request.source_paths]
        raw_sources = []
        for path in paths:
            if not path.is_file():
                raise ValueError(f"Corpus file '{path}' does not exist.")
            raw_sources.append(path.read_text(encoding="utf-8"))
        experiment = prepare_benchmark_experiment(gold_path, dataset_type, settings)
    except (OSError, ValueError) as exc:
        raise InvalidStressTestError(str(exc)) from exc

    config = experiment.config
    config.models.seed = request.seed
    config.execution.allow_phase_reuse = False
    models = await asyncio.to_thread(build_model_ports, config, seed=request.seed)
    llm = ensure_structured_llm(models.llm, use_cache=False)
    if llm is None:
        raise ValueError("Robustness sweeps require a generation model.")
    cached = DiskCachedStructuredLLM(
        llm, cache_dir=default_cache_dir(settings.runs_dir) / evaluation_id
    )
    models = replace(models, llm=cached)

    def make_pipeline() -> Pipeline:
        """Build an independent pipeline for the next intensity."""
        return experiment.build_pipeline(
            config.model_copy(deep=True), models, storage=experiment.storage
        )

    runner = EndToEndRobustnessRunner(
        snapshot_loader=experiment.loader, suite=experiment.suite
    )
    work_root = settings.artifacts_dir / ".robustness_inputs" / evaluation_id
    source_paths = []
    for index, (path, text) in enumerate(zip(paths, raw_sources, strict=True)):
        snapshot = work_root / "source" / str(index) / path.name
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_text(text, encoding="utf-8")
        source_paths.append(str(snapshot))
    pipeline_input = PipelineInput(source_paths=source_paths)
    sweeps = []
    for kind in request.perturbation_types:
        perturbator = (
            TypoNoisePerturbator(name=kind)
            if kind == "typo_insertion"
            else SentenceShufflePerturbator()
        )
        sweeps.append(
            await runner.run_sweep(
                pipeline_input=pipeline_input,
                pipeline_factory=make_pipeline,
                perturbator=perturbator,
                references=experiment.references,
                dataset_id=request.benchmark_id,
                work_dir=work_root / kind,
                intensities=request.noise_levels,
                seed=request.seed,
                run_prefix=evaluation_id,
            )
        )
    artifact = RobustnessArtifact(
        schema_version=1, evaluation_id=evaluation_id, sweeps=tuple(sweeps)
    )
    _publish_artifact(settings.reports_dir, artifact)
    return artifact


def _publish_artifact(reports_dir: Path, artifact: RobustnessArtifact) -> None:
    """Atomically publish a complete study after every sweep succeeds."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / robustness_artifact_filename(artifact.evaluation_id)
    with NamedTemporaryFile(
        dir=reports_dir, mode="w", encoding="utf-8", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(artifact.model_dump_json(indent=2))
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
