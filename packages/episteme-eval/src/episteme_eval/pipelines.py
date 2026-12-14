"""Canonical benchmark pipeline factories built on ``Pipeline.builder(...)``.

Belongs exclusively to the optional ``episteme-eval[pipeline]`` extra and must
never be imported by ``episteme_eval`` core modules.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

try:
    from episteme_pipeline.config import PipelineConfig
    from episteme_pipeline.pipeline import Pipeline
    from episteme_pipeline.protocols.phase_runner import PhaseRunner
    from episteme_pipeline.protocols.post_forward import PostForwardStage
    from episteme_pipeline.runtime.ports import (
        ArgumentMiningPorts,
        DecisionPorts,
        ExtractionPorts,
        ModelPorts,
        RefinementPorts,
        StoragePorts,
    )
except ImportError as exc:  # pragma: no cover - optional extra guard
    raise ImportError(
        "episteme_eval.pipelines requires the optional 'pipeline' extra "
        "(install 'episteme-eval[pipeline]')."
    ) from exc

if TYPE_CHECKING:
    from episteme_pipeline.runtime.builder import PipelineBuilder

KG_BENCHMARK_FINAL_STAGE = "entity_maturation"
ARGUMENT_BENCHMARK_FINAL_STAGE = "cross_doc_fusion"
THEORYNET_BENCHMARK_FINAL_STAGE = "theorynet_equilibrium"


def _strip_theorynet_post_processing(config: PipelineConfig) -> PipelineConfig:
    """Return a deep copy of ``config`` with enrichment and refinement disabled.

    Parameters
    ----------
    config : PipelineConfig
        Source pipeline configuration.

    Returns
    -------
    PipelineConfig
        Cloned configuration scoped to forward KG/argument benchmark execution.
    """
    cloned = config.model_copy(deep=True)
    cloned.theoretical_enrichment.enabled = False
    cloned.refinement.max_refinement_cycles = 0
    return cloned


def _apply_common_builder_ports(
    builder: PipelineBuilder,
    *,
    decision: DecisionPorts | None = None,
    extraction: ExtractionPorts | None = None,
    argument_mining: ArgumentMiningPorts | None = None,
    refinement: RefinementPorts | None = None,
    storage: StoragePorts | None = None,
    verification: Any | None = None,
    dag_stages: Sequence[PhaseRunner[Any]] = (),
    post_forward: Sequence[PostForwardStage] = (),
) -> PipelineBuilder:
    """Bind optional typed port bundles onto a :class:`PipelineBuilder`."""
    if extraction is not None:
        builder.with_extraction(extraction)
    if argument_mining is not None:
        builder.with_argument_mining(argument_mining)
    if decision is not None:
        builder.with_decision(decision)
    if refinement is not None:
        builder.with_refinement(refinement)
    if storage is not None:
        builder.with_storage(storage)
    if dag_stages:
        builder.with_dag_stages(dag_stages)
    if post_forward:
        builder.with_post_forward_stages(post_forward)
    if verification is not None:
        builder.with_extension("verification", verification)
    return builder


def build_kg_benchmark_pipeline(
    config: PipelineConfig,
    models: ModelPorts,
    *,
    decision: DecisionPorts | None = None,
    extraction: ExtractionPorts | None = None,
    storage: StoragePorts | None = None,
    verification: Any | None = None,
    dag_stages: Sequence[PhaseRunner[Any]] = (),
) -> Pipeline:
    """Build a canonical Stages 1–5 Knowledge Graph benchmark pipeline.

    Wires ``ingestion`` -> ``entity_discovery`` -> ``global_relations`` ->
    ``entity_consolidation`` -> ``entity_maturation`` exclusively via
    :meth:`Pipeline.builder` with explicit port injection and always-on usage
    telemetry.

    Parameters
    ----------
    config : PipelineConfig
        Pipeline configuration (deep-copied with TheoryNet post-processing disabled).
    models : ModelPorts
        Foundational generative, embedding, and reranking model ports.
    decision : DecisionPorts or None, optional
        Optional System-1 conformal decision engine and quality-gate ports.
    extraction : ExtractionPorts or None, optional
        Optional Stage-2 extraction/linking overrides.
    storage : StoragePorts or None, optional
        Optional manifest, artifact, checkpoint, and event emitter ports.
    verification : Any or None, optional
        Optional verification extension port bundle registered under ``"verification"``.
    dag_stages : Sequence of PhaseRunner, optional
        Optional additional acyclic DAG stages appended after Stage 5.

    Returns
    -------
    Pipeline
        Configured 5-stage Knowledge Graph benchmark pipeline.
    """
    stage_cfg = _strip_theorynet_post_processing(config)
    builder = Pipeline.builder(config=stage_cfg, models=models).until_stage(
        KG_BENCHMARK_FINAL_STAGE
    )
    _apply_common_builder_ports(
        builder,
        decision=decision,
        extraction=extraction,
        storage=storage,
        verification=verification,
        dag_stages=dag_stages,
    )
    return builder.build()


def build_argument_benchmark_pipeline(
    config: PipelineConfig,
    models: ModelPorts,
    *,
    decision: DecisionPorts | None = None,
    extraction: ExtractionPorts | None = None,
    argument_mining: ArgumentMiningPorts | None = None,
    storage: StoragePorts | None = None,
    verification: Any | None = None,
    dag_stages: Sequence[PhaseRunner[Any]] = (),
) -> Pipeline:
    """Build a canonical Stages 1–7 Argument Hypergraph benchmark pipeline.

    Wires ``ingestion`` through ``cross_doc_fusion`` (including Stage 6
    ``argument_mining`` and Stage 7 ``cross_doc_fusion``) via
    :meth:`Pipeline.builder`.

    Parameters
    ----------
    config : PipelineConfig
        Pipeline configuration (deep-copied with TheoryNet post-processing disabled).
    models : ModelPorts
        Foundational generative, embedding, and reranking model ports.
    decision : DecisionPorts or None, optional
        Optional System-1 conformal decision engine and quality-gate ports.
    extraction : ExtractionPorts or None, optional
        Optional Stage-2 extraction/linking overrides.
    argument_mining : ArgumentMiningPorts or None, optional
        Optional Stage-6 ACC/ARC classifier and modal resolver overrides.
    storage : StoragePorts or None, optional
        Optional manifest, artifact, checkpoint, and event emitter ports.
    verification : Any or None, optional
        Optional verification extension port bundle registered under ``"verification"``.
    dag_stages : Sequence of PhaseRunner, optional
        Optional additional acyclic DAG stages appended after Stage 7.

    Returns
    -------
    Pipeline
        Configured 7-stage Argument Hypergraph benchmark pipeline.
    """
    stage_cfg = _strip_theorynet_post_processing(config)
    builder = Pipeline.builder(config=stage_cfg, models=models).until_stage(
        ARGUMENT_BENCHMARK_FINAL_STAGE
    )
    _apply_common_builder_ports(
        builder,
        decision=decision,
        extraction=extraction,
        argument_mining=argument_mining,
        storage=storage,
        verification=verification,
        dag_stages=dag_stages,
    )
    return builder.build()


def build_theorynet_benchmark_pipeline(
    config: PipelineConfig,
    models: ModelPorts,
    *,
    decision: DecisionPorts | None = None,
    extraction: ExtractionPorts | None = None,
    argument_mining: ArgumentMiningPorts | None = None,
    refinement: RefinementPorts | None = None,
    storage: StoragePorts | None = None,
    verification: Any | None = None,
    dag_stages: Sequence[PhaseRunner[Any]] = (),
    post_forward: Sequence[PostForwardStage] = (),
) -> Pipeline:
    """Build the canonical full 8-stage TheoryNet benchmark pipeline.

    Wires ``ingestion`` through ``theorynet_equilibrium`` (plus optional
    ``theoretical_enrichment``, closed-loop refinement, and ``post_forward``
    stages such as Suite 12 formal verification) via :meth:`Pipeline.builder`.

    Parameters
    ----------
    config : PipelineConfig
        Top-level pipeline configuration.
    models : ModelPorts
        Foundational generative, embedding, and reranking model ports.
    decision : DecisionPorts or None, optional
        Optional System-1 conformal decision engine and quality-gate ports.
    extraction : ExtractionPorts or None, optional
        Optional Stage-2 extraction/linking overrides.
    argument_mining : ArgumentMiningPorts or None, optional
        Optional Stage-6 ACC/ARC classifier and modal resolver overrides.
    refinement : RefinementPorts or None, optional
        Optional closed-loop refinement coordinator and detector overrides.
    storage : StoragePorts or None, optional
        Optional manifest, artifact, checkpoint, and event emitter ports.
    verification : Any or None, optional
        Optional verification extension port bundle registered under ``"verification"``.
    dag_stages : Sequence of PhaseRunner, optional
        Optional additional acyclic forward DAG stages.
    post_forward : Sequence of PostForwardStage, optional
        Optional ordered post-forward stages (e.g., ``FormalVerificationStage``).

    Returns
    -------
    Pipeline
        Configured full TheoryNet benchmark pipeline.
    """
    builder = Pipeline.builder(config=config, models=models)
    _apply_common_builder_ports(
        builder,
        decision=decision,
        extraction=extraction,
        argument_mining=argument_mining,
        refinement=refinement,
        storage=storage,
        verification=verification,
        dag_stages=dag_stages,
        post_forward=post_forward,
    )
    return builder.build()


__all__ = [
    "ARGUMENT_BENCHMARK_FINAL_STAGE",
    "KG_BENCHMARK_FINAL_STAGE",
    "THEORYNET_BENCHMARK_FINAL_STAGE",
    "build_argument_benchmark_pipeline",
    "build_kg_benchmark_pipeline",
    "build_theorynet_benchmark_pipeline",
]
