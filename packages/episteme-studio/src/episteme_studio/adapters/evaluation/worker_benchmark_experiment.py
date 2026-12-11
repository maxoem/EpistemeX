"""Compose the benchmark, evaluation suite, and storage for pipeline experiments."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from episteme_contracts.evaluation import EvaluationDomain
from episteme_contracts.protocols.evaluation import KnowledgeGraphView, TheoryNetView
from episteme_eval import (
    EvaluationSuiteBuilder,
    OptimalBipartiteTripleAligner,
    OptimalStructuralistAligner,
    RunSnapshotLoader,
    StrictExactTripleEvaluator,
)
from episteme_eval.evaluators.theory_net import (
    SpecializationPosetEvaluator,
    StructuralistSubsumptionEvaluator,
)
from episteme_eval.orchestration.suite_builder import EvaluationSuite
from episteme_eval.pipelines import (
    build_kg_benchmark_pipeline,
    build_theorynet_benchmark_pipeline,
)
from episteme_pipeline.artifacts.store import JsonArtifactStore
from episteme_pipeline.config import ExecutionConfig, PipelineConfig
from episteme_pipeline.events.bus import SimpleEventEmitter
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.runs.persistence import JsonRunManifestStore
from episteme_pipeline.runtime.ports import StoragePorts

from episteme_studio.adapters.evaluation.worker_benchmarks import _load_benchmark_bundle
from episteme_studio.ports.evaluation import BenchmarkCatalogPort
from episteme_studio.settings import StudioSettings


@dataclass(frozen=True)
class BenchmarkExperiment:
    """Pipeline and scorer composition shared by measured benchmark experiments."""

    config: PipelineConfig
    build_pipeline: Callable[..., Pipeline]
    storage: StoragePorts
    loader: RunSnapshotLoader
    suite: EvaluationSuite
    references: dict[EvaluationDomain, KnowledgeGraphView | TheoryNetView]


def resolve_experiment_benchmark(
    benchmarks: BenchmarkCatalogPort, benchmark_id: str
) -> tuple[Path, Literal["structuralist", "scierc"]]:
    """Resolve a catalog benchmark supported by the pipeline experiment factories."""
    benchmark = next(
        (
            entry
            for entry in benchmarks.discover_benchmarks()
            if entry.id == benchmark_id
        ),
        None,
    )
    if benchmark is None or not benchmark.available or not benchmark.gold_standard_path:
        raise ValueError(f"Gold benchmark '{benchmark_id}' is unavailable.")
    if benchmark.task_type == "structuralist":
        return Path(benchmark.gold_standard_path), "structuralist"
    if benchmark_id == "scierc_scientific_ie":
        return Path(benchmark.gold_standard_path), "scierc"
    raise ValueError(
        f"Benchmark '{benchmark_id}' has no supported pipeline experiment reference."
    )


def prepare_benchmark_experiment(
    gold_path: Path,
    dataset_type: Literal["structuralist", "scierc"],
    settings: StudioSettings,
) -> BenchmarkExperiment:
    """Build the same gold views, pipeline factories, and stores for both experiment types."""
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
    references: dict[EvaluationDomain, KnowledgeGraphView | TheoryNetView]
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
            runs_dir=str(settings.runs_dir), artifacts_dir=str(settings.artifacts_dir)
        ),
    )
    return BenchmarkExperiment(
        config, build_pipeline, storage, loader, suite.build(), references
    )
