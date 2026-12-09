"""Composition root factory for pipeline components and workflows (ISSUE-058).

Defines :class:`PipelineFactory` and :class:`ResolvedPipelineComponents`,
isolating Dependency Injection (DI) normalization of LLMs, embedders,
rerankers, :class:`DecisionEngine`, :class:`ModalStrengthResolver`, and
:class:`EpistemicQualityGate` instances from workflow topology and runtime
execution.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from episteme_contracts.fingerprint import Fingerprintable
from episteme_contracts.protocols.decision import (
    DecisionEngine,
    ModalStrengthResolver,
    ensure_decision_engine,
    ensure_modal_strength_resolver,
)
from episteme_contracts.protocols.models import (
    CrossEncoder,
    EmbeddingModel,
    RelationReranker,
)
from episteme_contracts.protocols.quality_gate import (
    EpistemicQualityGate,
    ensure_quality_gates,
)

from episteme_pipeline.artifacts.checkpoint_store import FileSystemCheckpointStore
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.decision.conformal import ConformalCalibrator
from episteme_pipeline.decision.modal_resolver import HybridModalResolver
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.events import (
    EventEmitter,
    NoOpEventEmitter,
    SimpleEventEmitter,
    UsageTelemetryObserver,
)
from episteme_pipeline.llm.cache import DiskCachedStructuredLLM, default_cache_dir
from episteme_pipeline.llm.structured import (
    ensure_structured_llm,
)
from episteme_pipeline.protocols.extraction_strategies import (
    GlobalRelationExtractor,
    ensure_embedding_model,
)
from episteme_pipeline.protocols.graph_store import PhaseCheckpointStore
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.protocols.post_forward import PostForwardStage
from episteme_pipeline.protocols.refinement import (
    EpistemicDeficitDetector,
    HermeneuticRefinementCoordinator,
    ensure_deficit_detector,
    ensure_refinement_coordinator,
)
from episteme_pipeline.runtime.ports import (
    ArgumentMiningPorts,
    DecisionPorts,
    ExtractionPorts,
    ModelPorts,
    RefinementPorts,
    StoragePorts,
)
from episteme_pipeline.runtime.quality_gates import build_default_quality_gates
from episteme_pipeline.runtime.workflow_dag import WorkflowDAG

if TYPE_CHECKING:
    from episteme_pipeline.pipeline import Pipeline
    from episteme_pipeline.projection.theorynet_projector import TheoryNetProjector

#: Tasks ``PipelineFactory`` knows how to build.
SUPPORTED_TASKS: frozenset[str] = frozenset({"knowledge_graph"})


@dataclass(frozen=True)
class ResolvedPipelineComponents:
    """Normalized collaborators wired at the composition root.

    Parameters
    ----------
    llm : Any
        Disk-cached structured LLM adapter.
    embedding_model : EmbeddingModel
        Normalized async embedding model adapter.
    relation_reranker : RelationReranker
        Candidate relation reranker.
    cross_encoder : CrossEncoder or None
        Raw text-pair cross-encoder, if provided.
    decision_engine : DecisionEngine or None
        Observable System 1 decision engine with conformal calibrator, if enabled.
    modal_resolver : ModalStrengthResolver
        Propositional modal strength resolver.
    checkpoint_store : PhaseCheckpointStore
        Within-phase checkpoint store.
    event_emitter : EventEmitter
        Domain event emitter.
    global_extractor : GlobalRelationExtractor
        Global relation extractor strategy.
    quality_gates : tuple of EpistemicQualityGate
        Inter-phase epistemic quality gates.
    deficit_detector : EpistemicDeficitDetector or None, optional
        Top-down epistemic deficit detector wired when hermeneutic refinement
        is enabled (``config.refinement.max_refinement_cycles > 0``).
    refinement_coordinator : HermeneuticRefinementCoordinator or None, optional
        Bounded top-down refinement coordinator wired when hermeneutic
        refinement is enabled (``config.refinement.max_refinement_cycles > 0``).
    enrichment_runner : PhaseRunner or None, optional
        Optional shared theoretical enrichment post-processor instance reused
        across forward execution and localized refinement re-scoring.
    entity_linker : Any or None, optional
        Shared Phase 2 entity linker strategy reused across forward entity linking
        and backward refinement handlers.
    ner_extractor : Any or None, optional
        Shared Phase 2 NER extractor reused by localized axiom grounding.
    arc_classifier : Any or None, optional
        Shared Phase 4 ARC classifier reused across forward argument mining and
        theory-guided premise recovery.
    extensions : dict of str to Any, optional
        Optional extension capability bundles forwarded from ``PipelineBuilder``.
    """

    llm: Any
    embedding_model: EmbeddingModel
    relation_reranker: RelationReranker
    cross_encoder: CrossEncoder | None
    decision_engine: DecisionEngine | None
    modal_resolver: ModalStrengthResolver
    checkpoint_store: PhaseCheckpointStore
    event_emitter: EventEmitter
    global_extractor: GlobalRelationExtractor
    quality_gates: tuple[EpistemicQualityGate, ...]
    deficit_detector: EpistemicDeficitDetector | None = None
    refinement_coordinator: HermeneuticRefinementCoordinator | None = None
    enrichment_runner: PhaseRunner[Any] | None = None
    entity_linker: Any | None = None
    ner_extractor: Any | None = None
    arc_classifier: Any | None = None
    usage_observer: UsageTelemetryObserver | None = None
    extensions: dict[str, Any] = field(default_factory=dict)


class PipelineFactory(Fingerprintable):
    """Composition root factory wiring domain collaborators and workflow topologies.

    Parameters
    ----------
    config : PipelineConfig
        Top-level pipeline configuration.
    """

    def __init__(self, config: PipelineConfig) -> None:
        self.config = config

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic representation of the factory configuration.

        Returns
        -------
        dict of str to Any
            JSON-serializable configuration snapshot.
        """
        payload: dict[str, Any] = {
            "class": self.__class__.__name__,
            "schema_version": self.config.graph_schema.version,
            "quality_gates": self.config.quality_gates.model_dump(mode="json"),
        }
        if self.config.refinement.max_refinement_cycles > 0:
            payload["refinement"] = self.config.refinement.model_dump(mode="json")
        return payload

    @classmethod
    def _build_theorynet_projector(
        cls,
        config: PipelineConfig,
        modal_resolver: ModalStrengthResolver,
    ) -> TheoryNetProjector:
        """Instantiate a ``TheoryNetProjector`` configured from ``config.phase6``."""
        from episteme_pipeline.projection.theorynet_projector import (
            TheoryNetProjector,
        )

        p6_cfg = config.phase6
        return TheoryNetProjector(
            schema=config.graph_schema,
            admissibility_threshold=p6_cfg.admissibility_threshold,
            admissibility_mode=p6_cfg.admissibility_mode,
            tau_p=p6_cfg.tau_p,
            tau_c=p6_cfg.tau_c,
            prune_inadmissible=p6_cfg.prune_inadmissible,
            iterations=p6_cfg.iterations,
            tolerance=p6_cfg.tolerance,
            semantics_model=p6_cfg.semantics_model,
            modal_resolver=modal_resolver,
            use_continuous=p6_cfg.use_continuous,
            perspective=p6_cfg.perspective,
            isolate_suppositional=p6_cfg.isolate_suppositional,
            isolate_attributed=p6_cfg.isolate_attributed,
            t_norm=p6_cfg.conjunctive_t_norm,
        )

    @classmethod
    def _build_entity_linker(
        cls,
        *,
        config: PipelineConfig,
        embedding_model: EmbeddingModel | None,
        cross_encoder: CrossEncoder | None,
        decision_engine: DecisionEngine | None,
    ) -> Any:
        """Construct the default Phase 2 / refinement ``EntityLinker`` strategy."""
        from episteme_pipeline.phases.phase2_entity_discovery.entity_linker import (
            NameEntityLinker,
        )
        from episteme_pipeline.phases.phase2_entity_discovery.jev_entity_linker import (
            CascadingEntityLinker,
            JevEntityLinker,
        )
        from episteme_pipeline.phases.phase2_entity_discovery.sota_entity_linker import (
            DenseEntityLinker,
        )

        p2_cfg = config.phase2
        if embedding_model is None:
            return NameEntityLinker()
        dense_linker = DenseEntityLinker(
            embedding_model=embedding_model,
            cross_encoder=cross_encoder,
            tau=p2_cfg.linking_confidence_threshold,
            top_k=p2_cfg.top_k_linking_candidates,
        )
        if decision_engine is not None:
            fast_linker = JevEntityLinker(
                decision_engine=decision_engine,
                embedding_model=embedding_model,
                alpha=p2_cfg.conformal_linking_alpha,
                top_k=p2_cfg.top_k_linking_candidates,
                ooo_threshold=p2_cfg.jev_ooo_threshold,
            )
            return CascadingEntityLinker(
                primary=fast_linker,
                fallback=dense_linker,
            )
        return dense_linker

    @classmethod
    def _build_arc_classifier(
        cls,
        *,
        config: PipelineConfig,
        llm: Any,
        embedding_model: EmbeddingModel | None,
        decision_engine: DecisionEngine | None,
        checkpoint_store: PhaseCheckpointStore | None = None,
    ) -> Any:
        """Construct the default Phase 4 / refinement ``ARCClassifier`` strategy."""
        from episteme_pipeline.phases.phase4_argument_mining.arc_classifier import (
            TAGARCClassifier,
        )
        from episteme_pipeline.phases.phase4_argument_mining.classifiers import (
            CascadingARCClassifier,
            JevARCClassifier,
        )

        p4_cfg = config.phase4
        default_tag_arc = TAGARCClassifier(
            llm=llm,
            embedding_model=embedding_model,
            prompts=p4_cfg.arc_prompts,
            strategy=p4_cfg.arc_decoding_strategy,
            confidence_threshold=p4_cfg.arc_confidence_threshold,
            subgraph_depth=p4_cfg.arc_subgraph_depth,
            max_candidates_per_component=p4_cfg.arc_max_candidates_per_component,
            use_priority_rank=p4_cfg.arc_use_priority_rank,
            use_csls=p4_cfg.arc_use_csls,
            csls_k_nearest=p4_cfg.arc_csls_k_nearest,
            use_adaptive_k=p4_cfg.arc_use_adaptive_k,
            adaptive_k_gamma=p4_cfg.arc_adaptive_k_gamma,
            adaptive_k_min=p4_cfg.arc_adaptive_k_min,
            z_score_threshold=p4_cfg.arc_z_score_threshold,
            checkpoint_store=checkpoint_store,
        )
        if decision_engine is not None:
            return CascadingARCClassifier(
                fast_classifier=JevARCClassifier(
                    decision_engine=decision_engine,
                    prompts=p4_cfg.arc_prompts,
                    embedding_model=embedding_model,
                    confidence_threshold=p4_cfg.arc_confidence_threshold,
                    max_candidates_per_component=p4_cfg.arc_max_candidates_per_component,
                    conformal_alpha=p4_cfg.conformal_alpha,
                    use_priority_rank=p4_cfg.arc_use_priority_rank,
                    use_csls=p4_cfg.arc_use_csls,
                    csls_k_nearest=p4_cfg.arc_csls_k_nearest,
                    use_adaptive_k=p4_cfg.arc_use_adaptive_k,
                    adaptive_k_gamma=p4_cfg.arc_adaptive_k_gamma,
                    adaptive_k_min=p4_cfg.arc_adaptive_k_min,
                    z_score_threshold=p4_cfg.arc_z_score_threshold,
                ),
                llm_classifier=default_tag_arc,
                config=p4_cfg,
            )
        return default_tag_arc

    @classmethod
    def build_standalone_refinement(
        cls,
        *,
        config: PipelineConfig,
        decision_engine: DecisionEngine | None = None,
        modal_resolver: ModalStrengthResolver | None = None,
        detector: EpistemicDeficitDetector | None = None,
        llm: Any | None = None,
        arc_classifier: Any | None = None,
        global_extractor: Any | None = None,
        entity_linker: Any | None = None,
        ner_extractor: Any | None = None,
        embedding_model: Any | None = None,
        enrichment_runner: Any | None = None,
    ) -> tuple[EpistemicDeficitDetector, HermeneuticRefinementCoordinator]:
        """Construct default refinement detector and coordinator for standalone ``Pipeline``.

        Parameters
        ----------
        config : PipelineConfig
            Pipeline configuration providing schema, Phase 6, and refinement settings.
        decision_engine : DecisionEngine or None, optional
            Optional System 1 decision engine shared with refinement triage gates.
        modal_resolver : ModalStrengthResolver or None, optional
            Optional modal strength resolver for TheoryNet projection and atom priors.
        detector : EpistemicDeficitDetector or None, optional
            Optional pre-constructed deficit detector.
        llm : Any or None, optional
            Optional LLM facade used by premise recovery, splitting, and grounding.
        arc_classifier : Any or None, optional
            Optional Phase 4 ARC classifier reused during premise recovery.
        global_extractor : Any or None, optional
            Optional Phase 3 global relation extractor reused during recovery/splitting.
        entity_linker : Any or None, optional
            Optional Phase 2 entity linker reused during recovery/grounding.
        ner_extractor : Any or None, optional
            Optional Phase 2 NER extractor reused during localized axiom grounding.
        embedding_model : Any or None, optional
            Optional embedding model reused during splitting/grounding.
        enrichment_runner : Any or None, optional
            Optional shared theoretical enrichment runner supplying a projector.

        Returns
        -------
        tuple of (EpistemicDeficitDetector, HermeneuticRefinementCoordinator)
            Configured deficit detector and coordinator.
        """
        from episteme_pipeline.post_processing.theoretical_enrichment import (
            TheoreticalEnrichmentRunner,
        )
        from episteme_pipeline.post_processing.theoretical_enrichment.projectors import (
            GenericTheoryProjector,
            LLMTheoryProjector,
            TheoryProjector,
        )
        from episteme_pipeline.refinement import (
            ClosedLoopRefinementCoordinator,
            ConceptionConceptSplitter,
            LLMTheoryGuidedPremiseRecoverer,
            TheoryGuidedAxiomGrounder,
            TheoryNetDeficitDetector,
        )

        resolved_llm: Any = llm
        resolved_arc: Any = arc_classifier
        resolved_global: Any = global_extractor
        resolved_linker: Any = entity_linker
        resolved_ner: Any = ner_extractor
        resolved_embedding: Any = embedding_model
        resolved_enrichment: TheoreticalEnrichmentRunner | None = (
            enrichment_runner
            if isinstance(enrichment_runner, TheoreticalEnrichmentRunner)
            else None
        )

        resolved_modal = ensure_modal_strength_resolver(
            modal_resolver
        ) or HybridModalResolver.create(
            config=config.modal_resolver,
            decision_engine=decision_engine,
        )
        default_theorynet_projector = cls._build_theorynet_projector(
            config, resolved_modal
        )
        resolved_detector = ensure_deficit_detector(
            detector
        ) or TheoryNetDeficitDetector(
            config=config.refinement,
            schema=config.graph_schema,
        )
        shared_theory_projector: TheoryProjector
        if resolved_enrichment is not None:
            shared_theory_projector = resolved_enrichment.projector
        elif resolved_llm is not None:
            enr_cfg = config.theoretical_enrichment
            shared_theory_projector = LLMTheoryProjector(
                llm=resolved_llm,
                prompts=enr_cfg.projection_prompts if enr_cfg is not None else None,
                strategy=(
                    enr_cfg.decoding_strategy
                    if enr_cfg is not None
                    else "direct_constrained"
                ),
            )
        else:
            shared_theory_projector = GenericTheoryProjector()

        premise_recoverer = LLMTheoryGuidedPremiseRecoverer(
            llm=resolved_llm,
            arc_classifier=resolved_arc,
            global_extractor=resolved_global,
            entity_linker=resolved_linker,
            modal_resolver=resolved_modal,
            decision_engine=decision_engine,
            config=config.refinement,
            schema=config.graph_schema,
            confidence_threshold=config.phase4.arc_confidence_threshold,
        )
        coordinator = ClosedLoopRefinementCoordinator(
            detector=resolved_detector,
            premise_recoverer=premise_recoverer,
            concept_splitter=ConceptionConceptSplitter(
                global_extractor=resolved_global,
                llm=resolved_llm,
                embedding_model=resolved_embedding,
                decision_engine=decision_engine,
                config=config.refinement,
                schema=config.graph_schema,
            ),
            axiom_grounder=TheoryGuidedAxiomGrounder(
                ner_extractor=resolved_ner,
                llm=resolved_llm,
                theory_projector=shared_theory_projector,
                embedding_model=resolved_embedding,
                entity_linker=resolved_linker,
                modal_resolver=resolved_modal,
                decision_engine=decision_engine,
                config=config.refinement,
                schema=config.graph_schema,
            ),
            theorynet_projector=default_theorynet_projector,
            enrichment_runner=resolved_enrichment,
            modal_resolver=resolved_modal,
            config=config.refinement,
            schema=config.graph_schema,
        )
        return resolved_detector, coordinator

    @classmethod
    def resolve_components(
        cls,
        *,
        config: PipelineConfig,
        models: ModelPorts,
        extraction: ExtractionPorts | None = None,
        argument_mining: ArgumentMiningPorts | None = None,
        decision: DecisionPorts | None = None,
        refinement: RefinementPorts | None = None,
        storage: StoragePorts | None = None,
        extensions: dict[str, Any] | None = None,
    ) -> ResolvedPipelineComponents:
        """Resolve and normalize all pipeline collaborators from typed port bundles.

        Parameters
        ----------
        config : PipelineConfig
            Pipeline configuration.
        models : ModelPorts
            Foundational generative, embedding, and reranking model collaborators.
        extraction : ExtractionPorts or None, optional
            Optional Phase 2 entity/working-memory overrides.
        argument_mining : ArgumentMiningPorts or None, optional
            Optional Phase 4 classifier and modal strength resolver overrides.
        decision : DecisionPorts or None, optional
            Optional System-1 decision engine and quality-gate overrides.
        refinement : RefinementPorts or None, optional
            Optional closed-loop refinement and workflow extension overrides.
        storage : StoragePorts or None, optional
            Optional graph storage, checkpointing, and event emitter ports.
        extensions : dict of str to Any or None, optional
            Optional extension capability bundles (e.g., ``'verification'``).

        Returns
        -------
        ResolvedPipelineComponents
            Normalized collaborators ready for phase injection.
        """
        ext = extraction or ExtractionPorts()
        arg = argument_mining or ArgumentMiningPorts()
        dec = decision or DecisionPorts()
        ref = refinement or RefinementPorts()
        stor = storage or StoragePorts()

        llm = models.llm
        relation_reranker = models.relation_reranker
        cross_encoder = models.cross_encoder
        embedding_model = models.embedding_model
        projection_graph = stor.projection_graph
        checkpoint_store = stor.checkpoint_store
        event_emitter = stor.event_emitter
        decision_engine = dec.decision_engine
        modal_resolver = arg.modal_resolver
        quality_gates = dec.quality_gates
        entity_linker = ext.entity_linker
        ner_extractor = ext.ner_extractor
        arc_classifier = arg.arc_classifier
        deficit_detector = ref.deficit_detector
        refinement_coordinator = ref.refinement_coordinator
        enrichment_runner: PhaseRunner[Any] | None = None

        emitter: EventEmitter
        usage_observer: UsageTelemetryObserver | None = None
        if event_emitter is None:
            emitter = SimpleEventEmitter()
            usage_observer = UsageTelemetryObserver()
            emitter.register_observer(usage_observer)
        else:
            emitter = event_emitter
            if not isinstance(emitter, NoOpEventEmitter):
                if isinstance(emitter, SimpleEventEmitter):
                    existing_usage = next(
                        (
                            obs
                            for obs in emitter._observers
                            if isinstance(obs, UsageTelemetryObserver)
                        ),
                        None,
                    )
                    if existing_usage is not None:
                        usage_observer = existing_usage
                    else:
                        usage_observer = UsageTelemetryObserver()
                        emitter.register_observer(usage_observer)
                else:
                    usage_observer = UsageTelemetryObserver()
                    emitter.register_observer(usage_observer)
        normalized_embedding = ensure_embedding_model(embedding_model)

        resolved_checkpoint_store: PhaseCheckpointStore = (
            checkpoint_store
            if (
                isinstance(checkpoint_store, PhaseCheckpointStore)
                and checkpoint_store is not projection_graph
            )
            else FileSystemCheckpointStore(
                Path(config.execution.artifacts_dir) / "_checkpoints"
            )
        )

        if config.decision_engine is not None:
            config.sync_allocated_risk_budgets()

        if decision_engine is None and config.decision_engine is not None:
            from episteme_pipeline.decision.jev_client import resolve_decision_engine

            decision_engine = resolve_decision_engine(config.decision_engine)

        decision_engine = ensure_decision_engine(decision_engine)
        if decision_engine is not None and not isinstance(
            decision_engine, ObservableDecisionEngine
        ):
            stochastic_rate = (
                config.decision_engine.stochastic_audit_rate
                if config.decision_engine
                else 0.0
            )
            conformal_alpha = (
                config.decision_engine.conformal_alpha
                if config.decision_engine
                else 0.05
            )
            calibrator = ConformalCalibrator(
                alpha=conformal_alpha,
                global_alpha=(
                    config.decision_engine.global_alpha
                    if config.decision_engine
                    else None
                ),
                risk_budget_weights=(
                    config.decision_engine.risk_budget_weights
                    if config.decision_engine
                    else None
                ),
            )
            seed = (
                config.models.seed
                if config.models and config.models.seed is not None
                else 42
            )
            observable_engine = ObservableDecisionEngine(
                inner=decision_engine,
                stochastic_audit_rate=stochastic_rate,
                seed=seed,
                task_id=(
                    config.decision_engine.default_task_id
                    if config.decision_engine
                    else None
                ),
                language=(
                    config.decision_engine.language if config.decision_engine else None
                ),
                calibrator=calibrator,
            )
            decision_engine = observable_engine

        resolved_modal_resolver = ensure_modal_strength_resolver(
            modal_resolver
        ) or HybridModalResolver.create(
            config=config.modal_resolver,
            decision_engine=decision_engine,
        )

        if not isinstance(llm, DiskCachedStructuredLLM):
            llm = DiskCachedStructuredLLM(
                cast(Any, ensure_structured_llm(llm, use_cache=False)),
                cache_dir=default_cache_dir(config.execution.runs_dir),
            )

        from episteme_pipeline.phases.phase3_global_relations.dense_retrieval_extractor import (
            DenseRetrievalGlobalRelationExtractor,
        )
        from episteme_pipeline.phases.phase3_global_relations.rerankers import (
            CrossEncoderRelationReranker,
            JevRelationReranker,
        )

        if config.phase3.use_jev_reranker and decision_engine is not None:
            relation_reranker = JevRelationReranker(
                decision_engine,
                prompts=config.phase3.global_relation_prompts,
            )
        elif relation_reranker is None and cross_encoder is not None:
            relation_reranker = CrossEncoderRelationReranker(cross_encoder)

        if relation_reranker is None:
            raise ValueError(
                "A relation_reranker or cross_encoder must be supplied. "
                "The previous DummyReranker fallback has been removed (issue D-05) "
                "because scoring every pair 1.0 leads to catastrophic O(n^2) LLM calls."
            )

        global_extractor = DenseRetrievalGlobalRelationExtractor(
            llm,
            normalized_embedding,
            relation_reranker,
            config.phase3,
            decision_engine=decision_engine,
        )

        resolved_gates = (
            ensure_quality_gates(quality_gates)
            if quality_gates is not None
            else build_default_quality_gates(config, decision_engine=decision_engine)
        )

        resolved_detector = ensure_deficit_detector(deficit_detector)
        resolved_coordinator = ensure_refinement_coordinator(refinement_coordinator)

        enrichment_enabled = (
            config.theoretical_enrichment is not None
            and config.theoretical_enrichment.enabled
        )
        shared_projector: TheoryNetProjector | None = None
        if enrichment_enabled or config.refinement.max_refinement_cycles > 0:
            shared_projector = cls._build_theorynet_projector(
                config, resolved_modal_resolver
            )

        resolved_enrichment_runner: PhaseRunner[Any] | None = enrichment_runner
        if resolved_enrichment_runner is None and enrichment_enabled:
            from episteme_pipeline.post_processing.theoretical_enrichment import (
                TheoreticalEnrichmentRunner,
            )

            assert config.theoretical_enrichment is not None
            resolved_enrichment_runner = TheoreticalEnrichmentRunner(
                config=config.theoretical_enrichment,
                schema=config.graph_schema,
                checkpoint_store=resolved_checkpoint_store,
                llm=llm,
                theorynet_projector=shared_projector,
            )

        from episteme_pipeline.phases.phase2_entity_discovery.ner_extractor import (
            LLMNERExtractor,
        )

        resolved_entity_linker = entity_linker or cls._build_entity_linker(
            config=config,
            embedding_model=normalized_embedding,
            cross_encoder=cross_encoder,
            decision_engine=decision_engine,
        )
        resolved_ner = ner_extractor or LLMNERExtractor.from_config(
            llm=llm,
            config=config.phase2,
            decision_engine=decision_engine,
        )
        resolved_arc_classifier = arc_classifier or cls._build_arc_classifier(
            config=config,
            llm=llm,
            embedding_model=normalized_embedding,
            decision_engine=decision_engine,
            checkpoint_store=resolved_checkpoint_store,
        )

        if config.refinement.max_refinement_cycles > 0:
            from episteme_pipeline.post_processing.theoretical_enrichment import (
                TheoreticalEnrichmentRunner,
            )
            from episteme_pipeline.post_processing.theoretical_enrichment.projectors import (
                CompositeTheoryProjector,
                LLMTheoryProjector,
                TheoryProjector,
            )
            from episteme_pipeline.refinement import (
                ClosedLoopRefinementCoordinator,
                ConceptionConceptSplitter,
                LLMTheoryGuidedPremiseRecoverer,
                TheoryGuidedAxiomGrounder,
                TheoryNetDeficitDetector,
            )

            if resolved_detector is None:
                resolved_detector = TheoryNetDeficitDetector(
                    config=config.refinement,
                    schema=config.graph_schema,
                )
            if resolved_coordinator is None:
                enrichment_for_coord = (
                    resolved_enrichment_runner
                    if isinstance(
                        resolved_enrichment_runner, TheoreticalEnrichmentRunner
                    )
                    else None
                )
                shared_theory_projector: TheoryProjector
                if enrichment_for_coord is not None:
                    shared_theory_projector = enrichment_for_coord.projector
                elif llm is not None:
                    enr_cfg = config.theoretical_enrichment
                    shared_theory_projector = LLMTheoryProjector(
                        llm=llm,
                        prompts=enr_cfg.projection_prompts
                        if enr_cfg is not None
                        else None,
                        strategy=(
                            enr_cfg.decoding_strategy
                            if enr_cfg is not None
                            else "direct_constrained"
                        ),
                    )
                else:
                    shared_theory_projector = CompositeTheoryProjector()

                premise_recoverer = LLMTheoryGuidedPremiseRecoverer(
                    llm=llm,
                    arc_classifier=resolved_arc_classifier,
                    global_extractor=global_extractor,
                    entity_linker=resolved_entity_linker,
                    modal_resolver=resolved_modal_resolver,
                    decision_engine=decision_engine,
                    config=config.refinement,
                    schema=config.graph_schema,
                    confidence_threshold=config.phase4.arc_confidence_threshold,
                )
                concept_splitter = ConceptionConceptSplitter(
                    global_extractor=global_extractor,
                    llm=llm,
                    embedding_model=normalized_embedding,
                    decision_engine=decision_engine,
                    config=config.refinement,
                    schema=config.graph_schema,
                )
                axiom_grounder = TheoryGuidedAxiomGrounder(
                    ner_extractor=resolved_ner,
                    llm=llm,
                    theory_projector=shared_theory_projector,
                    embedding_model=normalized_embedding,
                    entity_linker=resolved_entity_linker,
                    modal_resolver=resolved_modal_resolver,
                    decision_engine=decision_engine,
                    config=config.refinement,
                    schema=config.graph_schema,
                )
                resolved_coordinator = ClosedLoopRefinementCoordinator(
                    detector=resolved_detector,
                    premise_recoverer=premise_recoverer,
                    concept_splitter=concept_splitter,
                    axiom_grounder=axiom_grounder,
                    theorynet_projector=shared_projector,
                    enrichment_runner=enrichment_for_coord,
                    modal_resolver=resolved_modal_resolver,
                    config=config.refinement,
                    schema=config.graph_schema,
                )

        return ResolvedPipelineComponents(
            llm=llm,
            embedding_model=normalized_embedding,
            relation_reranker=relation_reranker,
            cross_encoder=cross_encoder,
            decision_engine=decision_engine,
            modal_resolver=resolved_modal_resolver,
            checkpoint_store=resolved_checkpoint_store,
            event_emitter=emitter,
            global_extractor=global_extractor,
            quality_gates=resolved_gates,
            deficit_detector=resolved_detector,
            refinement_coordinator=resolved_coordinator,
            enrichment_runner=resolved_enrichment_runner,
            entity_linker=resolved_entity_linker,
            ner_extractor=resolved_ner,
            arc_classifier=resolved_arc_classifier,
            usage_observer=usage_observer,
            extensions=dict(extensions or {}),
        )

    @staticmethod
    def _stage1_requires_llm(config: Any) -> bool:
        """Return whether Stage 1 ingestion requires an LLM collaborator.

        Deterministic parsing, ToC extraction, and chunking do not require an
        LLM; returning ``False`` keeps Stage 1 ``method_fingerprints`` isolated
        from LLM model and temperature edits.
        """
        del config
        return False

    @classmethod
    def build_phases(
        cls,
        *,
        task: str = "knowledge_graph",
        config: PipelineConfig,
        components: ResolvedPipelineComponents,
        extraction: ExtractionPorts | None = None,
        argument_mining: ArgumentMiningPorts | None = None,
        dag_stages: Sequence[PhaseRunner[Any]] = (),
        until_stage: str | None = None,
    ) -> list[PhaseRunner[Any]]:
        """Assemble the ordered list of phase runners for ``task``.

        Parameters
        ----------
        task : str, default "knowledge_graph"
            Workflow task identifier.
        config : PipelineConfig
            Pipeline configuration.
        components : ResolvedPipelineComponents
            Normalized collaborators from :meth:`resolve_components`.
        extraction : ExtractionPorts or None, optional
            Optional Phase 2 entity/working-memory overrides.
        argument_mining : ArgumentMiningPorts or None, optional
            Optional Phase 4 classifier overrides.
        dag_stages : Sequence of PhaseRunner, optional
            Optional acyclic DAG stages appended to the forward workflow.
        until_stage : str or None, optional
            Optional canonical ``phase_key`` at which to truncate the forward
            stage list (inclusive) before appending ``dag_stages``.

        Returns
        -------
        list of PhaseRunner
            Instantiated phase runners.
        """
        if task not in SUPPORTED_TASKS:
            raise ValueError(
                f"Unknown task {task!r}. Supported: {sorted(SUPPORTED_TASKS)}."
            )

        ext = extraction or ExtractionPorts()
        arg = argument_mining or ArgumentMiningPorts()
        entity_linker = ext.entity_linker
        working_memory_manager = ext.working_memory_manager
        acc_classifier = arg.acc_classifier
        arc_classifier = arg.arc_classifier
        ner_extractor = ext.ner_extractor

        from episteme_pipeline.phases.phase1_foundation import Phase1Runner
        from episteme_pipeline.phases.phase2_entity_discovery import Phase2Runner
        from episteme_pipeline.phases.phase3_global_relations import Phase3Runner
        from episteme_pipeline.phases.phase3b_consolidation import (
            Phase3bLatentConsolidationRunner,
        )
        from episteme_pipeline.phases.phase4_argument_mining import Phase4Runner
        from episteme_pipeline.phases.phase4_entity_maturation import (
            Phase4EntityMaturationRunner,
        )
        from episteme_pipeline.phases.phase5_fusion.argument_web import (
            Phase5ArgumentWebRunner,
        )
        from episteme_pipeline.phases.phase6_theorynet import Phase6Runner

        phases: list[PhaseRunner[Any]] = [
            Phase1Runner(
                config.phase1,
                llm=(
                    components.llm if cls._stage1_requires_llm(config.phase1) else None
                ),
                embedding_model=components.embedding_model,
            ),
            Phase2Runner(
                config.phase2,
                config.graph_schema,
                llm=components.llm,
                embedding_model=components.embedding_model,
                checkpoint_store=components.checkpoint_store,
                cross_encoder=components.cross_encoder,
                working_memory_manager=working_memory_manager,
                decision_engine=components.decision_engine,
                entity_linker=entity_linker or components.entity_linker,
                ner_extractor=ner_extractor or components.ner_extractor,
            ),
            Phase3Runner(
                config.phase3,
                config.graph_schema,
                llm=components.llm,
                embedding_model=components.embedding_model,
                checkpoint_store=components.checkpoint_store,
                global_extractor=components.global_extractor,
            ),
            Phase3bLatentConsolidationRunner(
                config.phase3b,
                embedding_model=components.embedding_model,
                decision_engine=components.decision_engine,
            ),
            Phase4EntityMaturationRunner(
                config.phase4_maturation,
                llm=components.llm,
                checkpoint_store=components.checkpoint_store,
                embedding_model=components.embedding_model,
            ),
            Phase4Runner(
                config.phase4,
                config.graph_schema,
                llm=components.llm,
                embedding_model=components.embedding_model,
                checkpoint_store=components.checkpoint_store,
                global_extractor=components.global_extractor,
                acc_classifier=acc_classifier,
                arc_classifier=arc_classifier or components.arc_classifier,
                decision_engine=components.decision_engine,
                modal_resolver=components.modal_resolver,
            ),
            Phase5ArgumentWebRunner(
                config.phase5,
                embedding_model=components.embedding_model,
                decision_engine=components.decision_engine,
            ),
            Phase6Runner(
                cast(Any, config.phase6),
                config.graph_schema,
                decision_engine=components.decision_engine,
                modal_resolver=components.modal_resolver,
            ),
        ]

        if (
            config.theoretical_enrichment is not None
            and config.theoretical_enrichment.enabled
        ):
            if components.enrichment_runner is not None:
                phases.append(components.enrichment_runner)
            else:
                from episteme_pipeline.post_processing.theoretical_enrichment import (
                    TheoreticalEnrichmentRunner,
                )

                enrichment_projector = cls._build_theorynet_projector(
                    config, components.modal_resolver
                )
                phases.append(
                    TheoreticalEnrichmentRunner(
                        config=config.theoretical_enrichment,
                        schema=config.graph_schema,
                        checkpoint_store=components.checkpoint_store,
                        llm=components.llm,
                        theorynet_projector=enrichment_projector,
                    )
                )

        if until_stage is not None:
            match_idx = next(
                (i for i, phase in enumerate(phases) if phase.phase_key == until_stage),
                None,
            )
            if match_idx is None:
                valid_keys = [phase.phase_key for phase in phases]
                raise ValueError(
                    f"Unknown until_stage {until_stage!r}. Valid stage keys: {valid_keys}."
                )
            phases = phases[: match_idx + 1]

        if dag_stages:
            phases.extend(dag_stages)

        return phases

    @classmethod
    def build_workflow(
        cls,
        *,
        task: str = "knowledge_graph",
        phases: list[PhaseRunner[Any]],
        quality_gates: Iterable[EpistemicQualityGate] | None = None,
    ) -> WorkflowDAG:
        """Build a validated :class:`WorkflowDAG` from phase runners and quality gates.

        Parameters
        ----------
        task : str, default "knowledge_graph"
            Workflow task identifier.
        phases : list of PhaseRunner
            Phase runners forming the workflow.
        quality_gates : Iterable of EpistemicQualityGate or None, optional
            Quality gates to attach.

        Returns
        -------
        WorkflowDAG
            Validated declarative workflow DAG.
        """
        return WorkflowDAG(
            phases=phases,
            quality_gates=quality_gates,
            task=task,
        )

    @classmethod
    def from_bundles(
        cls,
        *,
        pipeline_cls: type[Pipeline],
        config: PipelineConfig,
        models: ModelPorts,
        extraction: ExtractionPorts | None = None,
        argument_mining: ArgumentMiningPorts | None = None,
        decision: DecisionPorts | None = None,
        refinement: RefinementPorts | None = None,
        storage: StoragePorts | None = None,
        dag_stages: Sequence[PhaseRunner[Any]] = (),
        post_forward_stages: Sequence[PostForwardStage] = (),
        extensions: dict[str, Any] | None = None,
        task: str = "knowledge_graph",
        until_stage: str | None = None,
    ) -> Pipeline:
        """Create a fully wired :class:`Pipeline` from typed port bundles.

        Parameters
        ----------
        pipeline_cls : type of Pipeline
            Target ``Pipeline`` class to instantiate.
        config : PipelineConfig
            Pipeline configuration.
        models : ModelPorts
            Foundational generative, embedding, and reranking model collaborators.
        extraction : ExtractionPorts or None, optional
            Optional Phase 2 entity/working-memory overrides.
        argument_mining : ArgumentMiningPorts or None, optional
            Optional Phase 4 classifier and modal strength resolver overrides.
        decision : DecisionPorts or None, optional
            Optional System-1 decision engine and quality-gate overrides.
        refinement : RefinementPorts or None, optional
            Optional closed-loop refinement collaborator overrides.
        storage : StoragePorts or None, optional
            Optional graph storage, checkpointing, and event emitter ports.
        dag_stages : Sequence of PhaseRunner, optional
            Optional acyclic DAG stages appended to the forward workflow.
        post_forward_stages : Sequence of PostForwardStage, optional
            Optional ordered post-forward stages executed after forward DAG completion.
        extensions : dict of str to Any or None, optional
            Optional extension capability bundles (e.g., ``'verification'``).
        task : str, default "knowledge_graph"
            Workflow task identifier.
        until_stage : str or None, optional
            Optional canonical ``phase_key`` at which to truncate the forward
            stage list (inclusive) before appending ``dag_stages``.

        Returns
        -------
        Pipeline
            Constructed and validated pipeline orchestrator.
        """
        ext = extraction or ExtractionPorts()
        arg = argument_mining or ArgumentMiningPorts()
        dec = decision or DecisionPorts()
        ref = refinement or RefinementPorts()
        stor = storage or StoragePorts()

        components = cls.resolve_components(
            config=config,
            models=models,
            extraction=ext,
            argument_mining=arg,
            decision=dec,
            refinement=ref,
            storage=stor,
            extensions=extensions,
        )
        phases = cls.build_phases(
            task=task,
            config=config,
            components=components,
            extraction=ext,
            argument_mining=arg,
            dag_stages=dag_stages,
            until_stage=until_stage,
        )
        workflow = cls.build_workflow(
            task=task,
            phases=phases,
            quality_gates=components.quality_gates,
        )
        extra_pipeline_kwargs: dict[str, Any] = {}
        if components.deficit_detector is not None:
            extra_pipeline_kwargs["deficit_detector"] = components.deficit_detector
        if components.refinement_coordinator is not None:
            extra_pipeline_kwargs["refinement_coordinator"] = (
                components.refinement_coordinator
            )
        return pipeline_cls(
            phases=phases,
            config=config,
            llm=components.llm,
            graph_reader=stor.graph_reader,
            projection_graph=stor.projection_graph,
            checkpoint_store=components.checkpoint_store,
            event_emitter=components.event_emitter,
            decision_engine=components.decision_engine,
            modal_resolver=components.modal_resolver,
            quality_gates=components.quality_gates,
            workflow=workflow,
            post_forward_stages=post_forward_stages,
            manifest_store=stor.manifest_store,
            artifact_store=stor.artifact_store,
            usage_observer=components.usage_observer,
            extensions=components.extensions,
            **extra_pipeline_kwargs,
        )
