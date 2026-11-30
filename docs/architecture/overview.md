# System Architecture Overview

This document provides an architectural perspective on the **Episteme** codebase. It details the
technical stack, core software layers, subsystem interactions, and cross-cutting concerns.

*For domain concepts, scientific rationale, and phase-by-phase functional breakdowns,
see [Pipeline Architecture](pipeline_architecture.md), [Formal Graph Schema (TheoryNet)](../concepts/formal_graph_model.md), and the [Documentation Index](../index.md).*

---

## Technical Stack & Runtime Specifications

Episteme is built on a **contract-driven, backend-agnostic architecture**. The core construction engine inside `episteme_pipeline/` has zero hard dependencies on specific database vendors, LLM providers, or telemetry platforms. Instead, it relies on **Dependency Injection (DI)** across strictly defined Python `Protocol` interfaces and Pydantic data contracts.

The technologies below are organized into the **agnostic core engine** and the **default reference adapters** provided out-of-the-box for production deployments:

### Core Engine (Agnostic Runtime)

| Component | Technology | Version / Spec | Architectural Role |
|:---|:---|:---|:---|
| **Language & Runtime** | Python | `>= 3.13` | Core execution environment, strict typing, and async protocols |
| **Pure Domain Contracts** | `episteme-contracts` | Pydantic `v2.x` | Zero-heavy-dependency schemas, `SchemaConfig`, `Fingerprintable`, and narrow `Protocol` ports |
| **Package Management** | `uv` | SOTA Cargo-like | Fast dependency resolution & reproducible virtual environments |
| **Testing & Quality** | Pytest + Ruff | Standard suite | Non-LLM deterministic test harness, linting, and formatting |
| **Documentation** | Zensical / MkDocs | Material Theme | Static documentation build & API reference generation |

### Pluggable Subsystems & Reference Adapters (Dependency Injection)

Every external capability is decoupled from business logic via abstract protocols. While Episteme ships with production-grade reference adapters, any component can be swapped by providing a class implementing the respective protocol:

| Subsystem | Core Protocol (Agnostic Contract) | Default Reference Adapter | Capabilities & Role |
|:---|:---|:---|:---|
| **Property Graph** | `GraphReader` / `GraphWriter` / `TheorySubgraphQuery` | `Neo4jGraphReader` / `Neo4jGraphWriter` / `EpistemicStateView` | Async Cypher driver, APOC, GDS Leiden clustering, native vector indexing, L3 cone queries |
| **LLM Inference** | `StructuredLLM` / `BaseLLM` | `LiteLLM` / `LlamaIndex` | Multi-provider router supporting OpenAI, Anthropic, Ollama, vLLM |
| **Embedding Model** | `EmbeddingModel` | `LiteLLMEmbedding` / LlamaIndex | Normalized async text and batch vector embeddings |
| **Reranking & Scoring** | `CrossEncoder` / `RelationReranker` | `SentenceTransformerCrossEncoderReranker` | PyTorch / HuggingFace joint-attention candidate relation scoring |
| **Decision Engine** | `DecisionEngine` | `LayaDecisionEngine` / `MockJevDecisionEngine` | Sub-second System 1 classification, calibrated confidence scoring, conformal prediction sets, and categorical decision gating |
| **Epistemic Quality Gates** | `EpistemicQualityGate` | `OntologyEntropyGate`, `PercolationQualityGate`, `ConformalCalibrationGate` | Inter-phase homeostatic circuit breakers checking entity type entropy, cluster percolation, and conformal OOD rates |
| **Prompt Management** | `PromptProvider` | `LangfusePromptProvider` | Remote prompt versioning, label resolution (`production`), auto-sync (with `DefaultPromptProvider` fallback) |
| **Observability & Tracing** | `EventEmitter` / `Observer` | `LangfuseObserver` | Distributed LLM call tracing, token/cost analysis, latency tracking |


---

## Subsystem & Layered Architecture

The codebase separates pure contracts (`episteme_contracts/`) from runtime orchestration, persistence, and telemetry adapters (`episteme_pipeline/`):

```mermaid
flowchart TD
    subgraph Contracts ["0. Pure Contracts Layer (episteme_contracts/)"]
        Schemas["Domain Contracts, SchemaConfig, Fingerprinting & Protocols"]
    end

    subgraph L1 ["1. Composition Root & 5-Service Runtime"]
        Builder["PipelineBuilder & Typed Port Bundles<br/>(episteme_pipeline/runtime/builder.py, ports.py)"]
        Engine["ArtifactExecutionEngine Facade<br/>(ManifestTracker, RunHydrationService, PhaseExecutor, ProjectionCoordinator, PostForwardRunner)"]
        Stages["Pluggable PostForwardStage Plugins<br/>(ClosedLoopRefinementStage, Verification/Operationalization)"]
        Builder --> Engine
        Engine --> Stages
    end

    subgraph L2 ["2. Core Subsystems"]
        GraphStore["Graph Persistence & Projection<br/>(episteme_pipeline/graph/, projection/)"]
        Events["Domain Event Bus<br/>(episteme_pipeline/events/)"]
    end

    subgraph L3 ["3. Backends & Observers"]
        LLM["LLM Inference<br/>(LlamaIndex / LiteLLM)"]
        Neo4j["Neo4j Database<br/>(Async Cypher Driver)"]
        Observers["Telemetry Observers<br/>(Langfuse Observer)"]
    end

    L1 --> Contracts
    L1 --> L2
    L2 --> Contracts
    LLM --- L1
    GraphStore --> Neo4j
    Events --> Observers
```

### Composition Root & 5-Service Execution Runtime (`pipeline.py`, `runtime/`, `refinement/`)

- **`PipelineBuilder` & Frozen Port Bundles (`runtime/builder.py`, `runtime/ports.py`)**: Fluent composition-root builder grouping collaborators into `ModelPorts`, `ExtractionPorts`, `ArgumentMiningPorts`, `DecisionPorts`, `RefinementPorts`, `StoragePorts`, and optional extension bundles.
- **`PipelineFactory` (`runtime/pipeline_factory.py`)**: Wires LLMs, embedders, rerankers, `DecisionEngine`, `ModalStrengthResolver`, `EpistemicQualityGate` instances, and post-forward stages cleanly via `from_bundles(...)`.
- **`WorkflowDAG` (`runtime/workflow_dag.py`)**: Declarative dataflow topology defining `WorkflowNode`s, data dependencies (`reads_kinds`/`writes_kinds`), topological ordering, and bound `EpistemicQualityGate`s across all **8 forward stages** (`1, 2, 3, 3b, 4, 4b, 5, 6`).
- **`ArtifactExecutionEngine` (`runtime/execution_engine.py`)**: Thin coordinator delegating to five single-responsibility services:
  - `ManifestTracker` (`manifest_tracker.py`): manifest assembly, prompt/method/config fingerprinting, DAG reuse invalidation, and `RunReport` generation.
  - `RunHydrationService` (`hydration_service.py`): parent-run chain walking and deterministic envelope deduplication.
  - `PhaseExecutor` (`phase_executor.py`): topological forward `WorkflowDAG` traversal, checkpoint clearing, quality gates, and symmetric lifecycle telemetry.
  - `ProjectionCoordinator` (`projection_coordinator.py`): `latest_by_identity` overlay resolution and batched `ArtifactGraphProjector` writes.
  - `PostForwardRunner` (`post_forward_runner.py`): uniform execution, lineage hashing (`RunManifest.post_forward_lineage_fingerprints`), and caching for any ordered `PostForwardStage` sequence.
- **`PhaseRunner`**: Abstract base class enforcing a uniform async contract `run(input, context) -> ArtifactCollection` across all pipeline phases.
- **Closed-Loop Post-Forward Recovery (`refinement/stage.py`, `refinement/`)**: Implements top-down $\text{L4/L3} \to \text{L2/L1}$ feedback ([ADR 0024](../adr/0024-closed-loop-hermeneutic-refinement.md)) via `ClosedLoopRefinementStage` (`PostForwardStage` with `stage_key = "refinement"`), `TheoryNetDeficitDetector`, `ClosedLoopRefinementCoordinator`, and localized recovery handlers (`LLMTheoryGuidedPremiseRecoverer`, `ConceptionConceptSplitter`, `TheoryGuidedAxiomGrounder`).

### Pure Domain Contracts & Schema Layer (`episteme_contracts/`)

- Pure Pydantic v2 models (`L1Document`, `L1Chunk`, `L2Entity`, `L2Triple`, `TheoryAtom`, `TheoryRelation`, `TheoryNet`, `EpistemicDeficit`, `RefinementDelta`), `EpistemicCurationLedger`, `FormalSignatureLedger`, `SchemaConfig`, `stable_fingerprint`, dataclass-safe `find_components()`, and narrow read-only `Protocol` ports (`TheorySubgraphQuery`, `DecisionEngine`, `EpistemicQualityGate`, `GraphReader`, `PipelineInput`).
- Guarantees zero heavyweight ML/DB dependencies at the bottom of the workspace DAG.

### Persistence & Graph Layer (`episteme_pipeline/graph/`)

- **`GraphReader` / `GraphWriter`**: Abstract interfaces isolating pipeline business logic from direct database drivers.
- **`Neo4jGraphWriter` / `Neo4jGraphReader`**: Concrete implementations executing parameterised Cypher queries using
  async connections.
- **Dual-Graph Strategy**:
    - *Processing Graph*: Temporary operational nodes tracking chunking state, intermediate extraction status, and
      provenance.
    - *Projection Graph*: Final canonicalized nodes and relationships forming the clean theory graph.

### Domain Event & Telemetry System (`episteme_pipeline/events/`)

- Decouples observability from pipeline execution logic.
- Components emit semantic domain events (e.g., `PhaseCompleted`, `EntityProcessed`, `EpistemicDeficitDetected`, `RefinementCycleStarted`, `RefinementCycleCompleted`, `RunCompleted`)
  via an `EventEmitter`.
- Registered observers (such as `LangfuseObserver`) handle event delivery asynchronously without blocking pipeline
  progress.

### Schema & Vocabulary (`episteme_contracts/schema.py`)

- Enforces entity types, relationship taxonomy, property constraints, and validation rules applied during extraction and
  alignment fusion via `SchemaConfig` and `DEFAULT_SCHEMA`.

### System 1 Decision Engine Subsystem (`episteme_contracts/protocols/decision.py`, `episteme_pipeline/decision/`)

- Implements a Dual-Process Neuro-Symbolic Architecture (System 1 fast gating + System 2 generative synthesis).
- Encapsulated via the abstract `DecisionEngine` protocol providing three core primitives: `evaluate_noul` (binary gating), `evaluate_choice` (categorical selection with conformal prediction sets), and `evaluate_score` (ordered scale evaluation).
- Returns strictly typed `DecisionScore` and `DecisionNoulResult` contracts decoupling softmax class probabilities from empirical accuracy calibration.
- Normalized at the composition root (`PipelineBuilder` / `PipelineFactory.from_bundles`) via `ensure_decision_engine`, providing an optional, zero-regression dependency.

---

## Integration Topology

```mermaid
flowchart TD
    User[CLI / Script] -->|uv run pipeline.py| Core[Pipeline Orchestrator]
    
    subgraph Execution & Phases
        Core --> PhaseFlow["Phases 1–6, Enrichment & Refinement Loop<br/><i>(See Pipeline Architecture)</i>"]
    end
    
    subgraph Data & Storage
        PhaseFlow <--> Artifacts[Artifact Store .pipeline_artifacts]
        PhaseFlow <--> Neo4j[(Neo4j Graph Database)]
    end
    
    subgraph Inference & Observability
        PhaseFlow -->|Async Requests| LLM[LiteLLM / Ollama Gateway]
        Core -->|Domain Events| EventBus[EventEmitter]
        EventBus -->|Async Traces| Langfuse[Langfuse Server]
    end
```

---

## Cross-Cutting Concerns

- **Configuration Management**: Hierarchical parameters configured in `episteme_pipeline/config.py` with CLI overrides.
- **Fault Recovery**: Automatic retry handlers for transient database connections and rate-limited LLM endpoints.
- **LLM Prompt Caching**: Integrated structured prompt responses to optimize execution time and API costs.

---

## Architectural Governance & Engineering Standards

Engineering and architectural decisions made over the evolution of this project are documented in detail in our architecture guides and ADR repository:

- **[Design Patterns, Clean Code & Architectural Standards](design_patterns_and_standards.md)** — Canonical pattern catalog (Hexagonal Ports, Template Method & Batch Executor, Decorator, Calibrated Cascade, Bidirectional Artifact Codec, Stateful Reducers), SOLID rules, and forbidden anti-patterns.
- **[Cross-Cutting Concerns & System Hooks](cross_cutting_concerns.md)** — Caching, fingerprinting, structured logging, event publishing, and observability invariants.
- **[Architecture Decision Records (ADRs)](../adr/index.md)** — Full historical decision index, including:
    - **[ADR 0001](../adr/0001-neo4j-async-graph-backend.md)**: Neo4j Async Graph Backend
    - **[ADR 0005](../adr/0005-two-pass-fusion-strategy.md)**: Two-Pass Fusion Strategy
    - **[ADR 0008](../adr/0008-diataxis-documentation-framework.md)**: Diátaxis Documentation Framework
    - **[ADR 0015](../adr/0015-theoretical-enrichment-and-tenability-evaluation.md)**: Theoretical Enrichment and Tenability Evaluation
    - **[ADR 0016](../adr/0016-phase-3-within-phase-checkpointing-and-atomicity.md)**: Within-Phase Checkpointing and Atomicity
    - **[ADR 0017](../adr/0017-explicit-batch-contracts-and-bulk-io.md)**: Artifact-Native Execution and Explicit Batch Contracts
    - **[ADR 0018](../adr/0018-decision-engine-architecture-and-contracts.md)**: System 1 Calibrated Decision Engine
    - **[ADR 0019](../adr/0019-typesafe-jev-client-and-decision-observability.md)**: TypeSafe Jev Client Implementation and Decision Observability
    - **[ADR 0020](../adr/0020-propositional-modal-strength-resolver.md)**: Propositional Modal Strength Resolver
    - **[ADR 0021](../adr/0021-incremental-corpus-evolution-and-persistent-hitl-constraint-ledger.md)**: Incremental Corpus Evolution & Persistent HITL Constraint Ledger
    - **[ADR 0022](../adr/0022-unified-stratified-epistemic-metamodel.md)**: Unified Stratified Epistemic Metamodel
    - **[ADR 0023](../adr/0023-intensional-perspectival-scoping-and-conception-stratification.md)**: Intensional & Perspectival Scoping and Conception Stratification
    - **[ADR 0024](../adr/0024-closed-loop-hermeneutic-refinement.md)**: Closed-Loop Hermeneutic Refinement
    - **[ADR 0026](../adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md)**: Contract-First Workspace Dependency Inversion, Decomposed Runtime & Systems-First Documentation Framing

