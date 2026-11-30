"""Typed frozen port-bundle dataclasses for pipeline composition-root injection."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from episteme_contracts.protocols.decision import (
        DecisionEngine,
        ModalStrengthResolver,
    )
    from episteme_contracts.protocols.extractors import (
        EmbeddingModel,
        RelationReranker,
    )
    from episteme_contracts.protocols.quality_gate import EpistemicQualityGate

    from episteme_pipeline.events.bus import EventEmitter
    from episteme_pipeline.protocols.phase_runner import PhaseRunner
    from episteme_pipeline.protocols.post_forward import PostForwardStage
    from episteme_pipeline.protocols.refinement import (
        EpistemicDeficitDetector,
        HermeneuticRefinementCoordinator,
    )


@dataclass(frozen=True, slots=True)
class ModelPorts:
    """Foundational generative, embedding, and candidate-reranking model collaborators.

    Parameters
    ----------
    llm : Any
        Primary structured-output LLM instance.
    embedding_model : EmbeddingModel or Any or None, default None
        Optional embedding model normalized via ``ensure_embedding_model``.
    cross_encoder : Any or None, default None
        Optional text-pair cross-encoder for entity linking or reranking fallback.
    relation_reranker : RelationReranker or None, default None
        Optional structural/textual candidate relation reranker.
    """

    llm: Any
    embedding_model: EmbeddingModel | Any | None = None
    cross_encoder: Any | None = None
    relation_reranker: RelationReranker | None = None


@dataclass(frozen=True, slots=True)
class ExtractionPorts:
    """Phase 2 entity discovery, linking, and working-memory collaborator ports.

    Parameters
    ----------
    entity_linker : Any or None, default None
        Optional custom Phase 2 entity linker.
    ner_extractor : Any or None, default None
        Optional custom Phase 2 NER extractor.
    working_memory_manager : Any or None, default None
        Optional Phase 2 episodic working memory manager.
    """

    entity_linker: Any | None = None
    ner_extractor: Any | None = None
    working_memory_manager: Any | None = None


@dataclass(frozen=True, slots=True)
class ArgumentMiningPorts:
    """Phase 4 argument component/relation classifiers and modal strength ports.

    Parameters
    ----------
    acc_classifier : Any or None, default None
        Optional custom Phase 4 argument component classifier.
    arc_classifier : Any or None, default None
        Optional custom Phase 4 argument relation classifier.
    modal_resolver : ModalStrengthResolver or None, default None
        Optional propositional modal strength resolver.
    """

    acc_classifier: Any | None = None
    arc_classifier: Any | None = None
    modal_resolver: ModalStrengthResolver | None = None


@dataclass(frozen=True, slots=True)
class DecisionPorts:
    """System-1 decision engine and inter-phase epistemic quality-gate ports.

    Parameters
    ----------
    decision_engine : DecisionEngine or None, default None
        Optional System 1 calibrated decision engine.
    quality_gates : Sequence of EpistemicQualityGate or None, default None
        Optional explicit quality-gate sequence overriding defaults.
    """

    decision_engine: DecisionEngine | None = None
    quality_gates: Sequence[EpistemicQualityGate] | None = None


@dataclass(frozen=True, slots=True)
class RefinementPorts:
    """Top-down closed-loop refinement collaborators and workflow extensions.

    Parameters
    ----------
    deficit_detector : EpistemicDeficitDetector or None, default None
        Optional override for epistemic deficit detection.
    refinement_coordinator : HermeneuticRefinementCoordinator or None, default None
        Optional override for closed-loop refinement coordination.
    extra_phases : Sequence of PhaseRunner, default ()
        Additional forward phases appended before post-processors.
    post_processors : Sequence of PhaseRunner, default ()
        Optional forward post-processor phases.
    post_forward_stages : Sequence of PostForwardStage, default ()
        Additional post-forward stages executed after forward DAG completion.
    """

    deficit_detector: EpistemicDeficitDetector | None = None
    refinement_coordinator: HermeneuticRefinementCoordinator | None = None
    extra_phases: Sequence[PhaseRunner[Any]] = ()
    post_processors: Sequence[PhaseRunner[Any]] = ()
    post_forward_stages: Sequence[PostForwardStage] = ()


@dataclass(frozen=True, slots=True)
class StoragePorts:
    """Graph stores, within-phase checkpointing, and domain telemetry ports.

    Parameters
    ----------
    graph_reader : Any or None, default None
        Optional graph reader instance.
    projection_graph : Any or None, default None
        Optional projection graph store.
    checkpoint_store : Any or None, default None
        Optional within-phase checkpoint store.
    event_emitter : EventEmitter or None, default None
        Optional domain event emitter.
    """

    graph_reader: Any | None = None
    projection_graph: Any | None = None
    checkpoint_store: Any | None = None
    event_emitter: EventEmitter | None = None
