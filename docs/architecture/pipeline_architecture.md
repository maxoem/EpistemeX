# Pipeline Architecture

This document provides the **C4 Level 3** runtime orchestration specification for `episteme-pipeline`: the composition root (`PipelineBuilder` / `PipelineFactory`), the five-service `ArtifactExecutionEngine`, the declarative `WorkflowDAG` (Stages 1–8), inter-stage `EpistemicQualityGate`s, the generic `PostForwardRunner` plugin loop, and the three-level extensibility model.

*For stage-by-stage NLP algorithms and inputs/outputs, see the [Pipeline Workflow Guides](../workflow/index.md). For hyperparameter defaults, see [Configuration Reference](../reference/config.md). For persistence, overlays, and caching internals, see [Artifact and Run Model](artifact_run_model.md) and [Invalidation and Resume](invalidation_and_resume.md).*

---

## Composition Root & Five-Service Runtime

The pipeline separates **dependency wiring** (`PipelineBuilder` -> `PipelineFactory`) from **runtime orchestration** (`ArtifactExecutionEngine` delegating to five single-responsibility services):

- **Typed Frozen Port Bundles (`episteme_pipeline/runtime/ports.py`)**:
  - `ModelPorts(llm, embedding_model=None, cross_encoder=None, relation_reranker=None)`
  - `ExtractionPorts(entity_linker=None, ner_extractor=None, working_memory_manager=None)`
  - `ArgumentMiningPorts(acc_classifier=None, arc_classifier=None, modal_resolver=None)`
  - `DecisionPorts(decision_engine=None, quality_gates=None)`
  - `RefinementPorts(deficit_detector=None, refinement_coordinator=None)`
  - `StoragePorts(graph_reader=None, projection_graph=None, checkpoint_store=None, event_emitter=None)`
- **Fluent Builder (`PipelineBuilder` in `episteme_pipeline/runtime/builder.py`)**:
  - `Pipeline.builder(config=cfg, models=ModelPorts(...))` chains `.with_extraction(...)`, `.with_argument_mining(...)`, `.with_decision(...)`, `.with_refinement(...)`, `.with_storage(...)`, `.with_dag_stages(Sequence[PhaseRunner])`, `.with_post_forward_stages(Sequence[PostForwardStage])`, and `.with_extension(key, bundle)` before calling `.build(task="knowledge_graph")`.
  - `PipelineFactory.from_bundles(...)` normalizes ports with idempotent caching/telemetry decorators (`DiskCachedStructuredLLM`, `ObservableDecisionEngine`, etc.), computes Bonferroni risk budgets (`sync_allocated_risk_budgets()`), assembles the `WorkflowDAG`, and constructs `Pipeline`.
- **Five-Service `ArtifactExecutionEngine` (`episteme_pipeline/runtime/`)**:
  1. `ManifestTracker` (`manifest_tracker.py`): manifest assembly, config/method/prompt/ledger fingerprinting, `choose_reuse_source()`, and `RunReport` generation.
  2. `RunHydrationService` (`hydration_service.py`): parent-run chain traversal, deterministic artifact deduplication, and `EpistemicStateView` input building.
  3. `PhaseExecutor` (`phase_executor.py`): topological `WorkflowDAG` traversal, checkpoint clearing on invalidated stages, `EpistemicQualityGate` evaluation, and lifecycle telemetry.
  4. `ProjectionCoordinator` (`projection_coordinator.py`): `latest_by_identity` overlay resolution and batched `ArtifactGraphProjector` writes.
  5. `PostForwardRunner` (`post_forward_runner.py`): ordered execution, self-contained lineage hashing (`post_forward_lineage_fingerprints`), and caching for `PostForwardStage` plugins.

---

## Layer Promotion & Quality Gate DAG (Stages 1–8)

`WorkflowDAG` (`episteme_pipeline/runtime/workflow_dag.py`) validates every `PhaseRunner`, resolves dataflow dependencies in two passes over `reads_kinds` and `writes_kinds` (origin producers first, transform/enrichment producers second), checks acyclicity via Kahn's algorithm, and binds `EpistemicQualityGate`s by canonical `phase_key`:

```mermaid
flowchart TD
    IN["PipelineInput (Documents, BibTeX, Curation Ledger)"] --> S1

    subgraph L1 ["Layer 1: Provenance Foundation"]
        S1["Stage 1: Span-Grounded Ingestion (ingestion)"]
    end

    subgraph L2 ["Layer 2: Entity & Relation Graph"]
        S2["Stage 2: Entity & Local Relation Discovery (entity_discovery)"]
        G_ENT{"OntologyEntropyGate & ConformalCalibrationGate"}
        S3["Stage 3: Global Relation Extraction (global_relations)"]
        G_REL{"ConformalCalibrationGate"}
        S4["Stage 4: Latent Entity Consolidation (entity_consolidation)"]
        G_PERC1{"PercolationQualityGate & ConformalCalibrationGate"}
        S5["Stage 5: Entity & Sense Maturation (entity_maturation)"]
        S2 --> G_ENT --> S3 --> G_REL --> S4 --> G_PERC1 --> S5
    end

    subgraph L3 ["Layer 3: Argument Hypergraph & TheoryNet"]
        S6["Stage 6: Argument Hypergraph Mining (argument_mining)"]
        G_ARG{"ConformalCalibrationGate"}
        S7["Stage 7: Cross-Document Argument Fusion (cross_doc_fusion)"]
        G_PERC2{"PercolationQualityGate & ConformalCalibrationGate"}
        S8["Stage 8: TheoryNet Equilibrium & Projection (theorynet_equilibrium)"]
        S6 --> G_ARG --> S7 --> G_PERC2 --> S8
    end

    subgraph OptDAG ["Optional Forward DAG Extension"]
        ENRICH["Theoretical Enrichment (theoretical_enrichment)"]
    end

    subgraph RuntimeState ["Offline State & Checkpoint Services"]
        COLL["ArtifactCollection & EpistemicStateView"]
        SUB["ArtifactSubgraphReader (In-Memory GraphReader)"]
        CKPT["FileSystemCheckpointStore (_checkpoints/)"]
    end

    S1 --> S2
    S5 --> S6
    S8 -.->|"Registered via with_dag_stages()"| ENRICH
    L1 <-->|"Emit / Hydrate"| COLL
    L2 <-->|"Emit / Hydrate"| COLL
    L3 <-->|"Emit / Hydrate"| COLL
    COLL --> SUB
    S2 & S3 & S5 -.->|"Atomic WAL Batches"| CKPT
```

### Canonical Forward Stages & Quality Gates

All eight core forward stages are defined in `episteme_contracts.runs.CANONICAL_FORWARD_STAGES`. Each stage consumes either `PipelineInput` (Stage 1) or an `EpistemicStateView` and queries graph neighborhoods offline through `view.to_graph_reader()` (`ArtifactSubgraphReader`) and intra-stage working memory (RAM context + `FileSystemCheckpointStore`—never Neo4j):

| Ordinal | Canonical `stage_key` | Runner Class | Primary Output Artifacts | Attached Quality Gates | Workflow Guide |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Stage 1** | `ingestion` | `Phase1Runner` | `DocumentArtifact`, `ChunkArtifact` | — | [Stage 1](../workflow/1_data_foundation/index.md) |
| **Stage 2** | `entity_discovery` | `Phase2Runner` | `EntityMentionArtifact`, `LinkedEntityArtifact`, `LocalRelationArtifact` | `OntologyEntropyGate`, `ConformalCalibrationGate` | [Stage 2](../workflow/2_entity_discovery/index.md) |
| **Stage 3** | `global_relations` | `Phase3Runner` | `GlobalRelationArtifact` | `ConformalCalibrationGate` | [Stage 3](../workflow/3_relation_extraction/index.md) |
| **Stage 4** | `entity_consolidation` | `Phase3bLatentConsolidationRunner` | `CanonicalizationArtifact` | `PercolationQualityGate`, `ConformalCalibrationGate` | [Stage 4](../workflow/3b_consolidation/index.md) |
| **Stage 5** | `entity_maturation` | `Phase4EntityMaturationRunner` | Updated `LinkedEntityArtifact` (`is_mature=True`) | — | [Stage 5](../workflow/4_entity_maturation/index.md) |
| **Stage 6** | `argument_mining` | `Phase4Runner` | `TheoryAtomArtifact`, `TheoryRelationArtifact` | `ConformalCalibrationGate` | [Stage 6](../workflow/4_argument_mining/index.md) |
| **Stage 7** | `cross_doc_fusion` | `Phase5ArgumentWebRunner` | `FusionDecisionArtifact` | `PercolationQualityGate`, `ConformalCalibrationGate` | [Stage 7](../workflow/5_inter_document_argument_web/index.md) |
| **Stage 8** | `theorynet_equilibrium` | `Phase6Runner` | Updated `TheoryAtomArtifact`, `TheoryRelationArtifact` | — | [Stage 8](../workflow/6_theorynet/index.md) |
| **DAG Ext.** | `theoretical_enrichment` | `TheoreticalEnrichmentRunner` | `TheoreticalEnrichmentArtifact`, updated L3 equilibrium envelopes | — | [Theoretical Enrichment](../workflow/post_processing/theoretical_enrichment.md) |

---

## Post-Forward Overlay & Sidecar Loop (`PostForwardRunner`)

`WorkflowDAG` strictly forbids cycles (`ValueError` on cycle detection). Top-down feedback and external verification passes therefore execute *after* the forward DAG inside `PostForwardRunner.run_stages()` (`episteme_pipeline/runtime/post_forward_runner.py`), implementing the `PostForwardStage` protocol (`episteme_pipeline/protocols/post_forward.py`):

```python
@runtime_checkable
class PostForwardStage(Fingerprintable, Protocol):
    @property
    def stage_key(self) -> str: ...
    def is_enabled(self, config: PipelineConfig) -> bool: ...
    def config_fingerprint(self, config: PipelineConfig) -> str | None: ...
    async def run(
        self, collection: ArtifactCollection, context: ArtifactExecutionContext
    ) -> ArtifactCollection: ...
```

```mermaid
flowchart LR
    FWD["Forward WorkflowDAG Complete<br/>(Stages 1-8 + Optional DAG Stages)"] --> LOOP["PostForwardRunner: For Each Enabled PostForwardStage"]
    LOOP --> HASH["Compute Self-Contained Lineage Hash<br/>(stage.fingerprint + find_components + config_fingerprint)"]
    HASH --> HIT{"Cache Hit in Prior<br/>post_forward_lineage_fingerprints?"}
    HIT -->|"Yes"| REUSE["RunHydrationService: Hydrate Stage Delta Envelopes"]
    HIT -->|"No"| EXEC["Execute stage.run(collection, context)"]

    subgraph Refinement ["Default PostForwardStage: ClosedLoopRefinementStage (stage_key='refinement')"]
        EXEC --> DET["TheoryNetDeficitDetector -> EpistemicDeficitArtifact"]
        DET -->|"No deficits or pass >= max_refinement_cycles"| OUT["Updated ArtifactCollection"]
        DET -->|"ENTHYMEME_GAP"| H1["LLMTheoryGuidedPremiseRecoverer"]
        DET -->|"POLYSEMY_COLLISION"| H2["ConceptionConceptSplitter"]
        DET -->|"UNGROUNDED_AXIOM"| H3["TheoryGuidedAxiomGrounder"]
        H1 & H2 & H3 --> OVL["Build Pass-Scoped Envelopes (::pass&lt;r&gt;) + Re-Converge Slice"]
        OVL --> DET
    end

    REUSE --> PROJ["ProjectionCoordinator.project_latest_overlays()<br/>(latest_by_identity + Sidecar Projection)"]
    OUT --> PROJ
```

- **Built-In Stage (`ClosedLoopRefinementStage`)**: Registered automatically by `PipelineFactory` when `config.refinement.max_refinement_cycles > 0` (`stage_key="refinement"`). When `max_refinement_cycles == 0`, `is_enabled(config)` is `False` and forward manifest fingerprints remain untouched. See [Deficit Analysis & Recovery](../workflow/post_processing/hermeneutic_refinement.md) and [ADR-0024](../adr/0024-closed-loop-hermeneutic-refinement.md).
- **Opt-In Plugin Stages**: Additional `PostForwardStage` implementations (such as symbolic formal verification or operationalization stages from `episteme-formal` / `episteme-worldmodel`) register cleanly via `PipelineBuilder.with_post_forward_stages([...])` and `with_extension("verification", bundle)`.
- **Overlay & Sidecar Semantics**: Delta envelopes update `ArtifactCollection.latest_by_identity` without mutating pass-0 artifacts in `collection.history`. See [Artifact and Run Model](artifact_run_model.md) for the Dual-ID and sidecar overlay specification.

---

## Three-Level Extensibility Model

| Level | Extension Mechanism | Registration Point | Contract & Guarantee |
| :--- | :--- | :--- | :--- |
| **Level 1: Macro Workflow Stages** | Acyclic `PhaseRunner` stages (`WorkflowDAG`) & cyclic/overlay `PostForwardStage` plugins | `PipelineBuilder.with_dag_stages(...)` & `PipelineBuilder.with_post_forward_stages(...)` | Topological dependency inference via `reads_kinds` / `writes_kinds`; uniform manifest lineage, hydration, and projection |
| **Level 2: Subsystem Port DI** | Pure protocols in `episteme_contracts.protocols.*` & runtime protocols in `episteme_pipeline.protocols.*` | `PipelineBuilder` port bundles (`ModelPorts`..`StoragePorts`, `with_extension(...)`) | Swappable retrieval, reranking, linking, decision triage, modal resolution, and refinement strategies; `find_components()` hashes nested `Fingerprintable` ports |
| **Level 3: Intra-Stage Strategy** | `BaseSubgraphFormatter` (`JsonSubgraphFormatter`, `YamlSubgraphFormatter`, `TextSubgraphFormatter`) in `prompts/input_formatters.py`; decoding handlers in `llm/structured.py` | Constructor injection & `PipelineConfig` strategy enums | Controls prompt serialization and LLM decoding strategy without altering stage control flow |

---

## Related Documentation

- **Platform & Workspace Overview**: [System Architecture Overview](overview.md)
- **State, Ledgers & Overlays**: [Artifact and Run Model](artifact_run_model.md)
- **Caching, Fingerprinting & Resume**: [Invalidation and Resume](invalidation_and_resume.md)
- **Asymptotic Scaling**: [Pipeline Runtime Analysis](runtime_analysis.md)
- **Engineering Standards**: [Design Patterns & Standards](design_patterns_and_standards.md)
- **Configuration & Stages**: [Configuration Reference](../reference/config.md) | [Workflow Guides](../workflow/index.md)
