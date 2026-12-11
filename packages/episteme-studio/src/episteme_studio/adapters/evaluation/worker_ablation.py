"""Compose the Suite 15 stage-ablation runner for Studio jobs."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path

from episteme_contracts.ablation import ComparisonAxis
from episteme_contracts.evaluation import EvaluationDomain
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import CANONICAL_FORWARD_STAGES
from episteme_eval import (
    AblationVariantSpec,
    EvaluationSuiteBuilder,
    OptimalBipartiteTripleAligner,
    OptimalStructuralistAligner,
    RunSnapshotLoader,
    StageAblationOrchestrator,
    StrictExactTripleEvaluator,
)
from episteme_eval.evaluators.theory_net import (
    SpecializationPosetEvaluator,
    StructuralistSubsumptionEvaluator,
)
from episteme_eval.pipelines import (
    build_kg_benchmark_pipeline,
    build_theorynet_benchmark_pipeline,
)
from episteme_pipeline.artifacts.store import JsonArtifactStore
from episteme_pipeline.config import ExecutionConfig, PipelineConfig
from episteme_pipeline.events.bus import SimpleEventEmitter
from episteme_pipeline.llm.cache import DiskCachedStructuredLLM, default_cache_dir
from episteme_pipeline.llm.structured import ensure_structured_llm
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.runs.persistence import JsonRunManifestStore
from episteme_pipeline.runtime.ports import StoragePorts
from episteme_pipeline.runtime.runner import build_model_ports

from episteme_studio.adapters.evaluation.worker_benchmarks import _load_benchmark_bundle
from episteme_studio.domain.evaluation import StageAblationRequest
from episteme_studio.ports.evaluation import BenchmarkCatalogPort
from episteme_studio.settings import StudioSettings


async def run_stage_ablation(
    request: StageAblationRequest,
    study_id: str,
    benchmarks: BenchmarkCatalogPort,
    settings: StudioSettings,
) -> None:
    """Resolve references and run same-backbone variants with verified upstream reuse."""
    benchmark = next(
        (b for b in benchmarks.discover_benchmarks() if b.id == request.benchmark_id),
        None,
    )
    if benchmark is None or not benchmark.available or not benchmark.gold_standard_path:
        raise ValueError(f"Gold benchmark '{request.benchmark_id}' is unavailable.")

    gold_path = Path(benchmark.gold_standard_path)
    if benchmark.task_type == "structuralist":
        dataset_type = "structuralist"
    elif benchmark.id == "scierc_scientific_ie":
        dataset_type = "scierc"
        if request.stage_key == "argument_mining":
            raise ValueError("The SciERC KG pipeline ends before argument mining.")
    else:
        raise ValueError(
            f"Benchmark '{benchmark.id}' has no supported stage-ablation reference."
        )
    paths = [Path(path).resolve() for path in request.source_paths]
    for path in paths:
        if not path.is_file():
            raise ValueError(f"Corpus file '{path}' does not exist.")

    gold = _load_benchmark_bundle(gold_path, dataset_type=dataset_type)
    schema = gold.schema_config
    emitter = SimpleEventEmitter()
    manifests = JsonRunManifestStore(settings.runs_dir)
    artifacts = JsonArtifactStore(settings.artifacts_dir)
    storage = StoragePorts(
        manifest_store=manifests, artifact_store=artifacts, event_emitter=emitter
    )
    loader = RunSnapshotLoader(
        manifest_reader=manifests, artifact_reader=artifacts, schema=schema
    )
    suite = (
        EvaluationSuiteBuilder()
        .with_snapshot_loader(loader)
        .with_event_emitter(emitter)
    )
    if dataset_type == "structuralist":
        build_pipeline = build_theorynet_benchmark_pipeline
        references = {EvaluationDomain.THEORY_NET: gold.to_theory_net_view()}
        aligner = OptimalStructuralistAligner(schema=schema)
        suite.with_aligner(aligner)
        suite.with_evaluator(
            StructuralistSubsumptionEvaluator(schema=schema, aligner=aligner)
        )
        suite.with_evaluator(
            SpecializationPosetEvaluator(schema=schema, aligner=aligner)
        )
    else:
        build_pipeline = build_kg_benchmark_pipeline
        references = {EvaluationDomain.KNOWLEDGE_GRAPH: gold.to_knowledge_graph_view()}
        suite.with_aligner(OptimalBipartiteTripleAligner(schema=schema))
        suite.with_evaluator(StrictExactTripleEvaluator(schema=schema))

    config = PipelineConfig.from_env(
        graph_schema=schema,
        execution=ExecutionConfig(
            runs_dir=str(settings.runs_dir),
            artifacts_dir=str(settings.artifacts_dir),
        ),
    )

    models_by_seed = {
        seed: await asyncio.to_thread(build_model_ports, config, seed=seed)
        for seed in request.seeds
    }

    def make_pipeline(seed: int, *, name: str, use_csls: bool) -> Pipeline:
        """Build a pipeline with one stage-local change and shared run storage."""
        cfg = config.model_copy(deep=True)
        cfg.models.seed = seed
        cfg.execution.allow_phase_reuse = name != "base"
        if request.stage_key == "global_relations":
            cfg.phase3.use_csls = use_csls
        elif request.stage_key == "entity_consolidation":
            cfg.phase3b.use_csls = use_csls
        else:
            cfg.phase4.arc_use_csls = use_csls
        models = models_by_seed[seed]
        structured_llm = ensure_structured_llm(models.llm, use_cache=False)
        if structured_llm is None:
            raise ValueError("Stage ablations require a generation model.")
        cached_llm = DiskCachedStructuredLLM(
            structured_llm,
            cache_dir=default_cache_dir(settings.runs_dir)
            / study_id
            / f"s{seed}"
            / name,
        )
        return build_pipeline(cfg, replace(models, llm=cached_llm), storage=storage)

    stages = [key for _, key, _ in CANONICAL_FORWARD_STAGES]
    expected_reuse = tuple(range(1, stages.index(request.stage_key) + 1))
    variants = [
        AblationVariantSpec(
            name=variant.name,
            axis=ComparisonAxis.CSLS,
            pipeline_factory=partial(
                make_pipeline, name=variant.name, use_csls=variant.use_csls
            ),
            is_baseline=index == 0,
            expected_reused_ordinals=expected_reuse,
            metadata={"use_csls": variant.use_csls},
        )
        for index, variant in enumerate(request.variants)
    ]
    base_factory: Callable[[int], Pipeline] = partial(
        make_pipeline, name="base", use_csls=request.variants[0].use_csls
    )
    await StageAblationOrchestrator(
        snapshot_loader=loader, suite=suite.build(), reports_dir=settings.reports_dir
    ).run_ablation(
        stage_key=request.stage_key,
        pipeline_input=PipelineInput(source_paths=[str(path) for path in paths]),
        base_pipeline_factory=base_factory,
        variants=variants,
        references=references,
        dataset_id=benchmark.id,
        seeds=request.seeds,
        study_id=study_id,
    )
