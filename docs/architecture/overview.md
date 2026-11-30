# System Architecture Overview

This document provides the **C4 Level 1 & Level 2** architectural view of **Episteme**: a contract-first Python (`>=3.13`) **Language-to-Argument-Graph Engine** compiling unstructured scientific and technical literature into span-grounded property graphs, defeasible argument hypergraphs, and formally verifiable theory networks.

*For the C4 Level 3 runtime internals (`PipelineBuilder`, `WorkflowDAG`, `PostForwardRunner`), see [Pipeline Architecture](pipeline_architecture.md). For domain theory and mathematical semantics, see [Conceptual Foundations](../concepts/index.md) and [Formal Graph Schema (TheoryNet)](../concepts/formal_graph_model.md).*

---

## C4 Level 1: Workspace Package Topology & Dependency Inversion

Episteme enforces strict **downward dependency inversion** across four core workspace packages and two opt-in neuro-symbolic plugin slots (verified continuously by `tests/architecture/test_package_boundaries.py`):

| Package | Path (`src/` Layout) | Core Dependencies | Optional Extras | Architectural Role |
| :--- | :--- | :--- | :--- | :--- |
| **`episteme-contracts`** | `packages/episteme-contracts/src/episteme_contracts/` | Python stdlib + `pydantic>=2.0` | — | **Pure Contract Foundation.** Domain models (`domain.py`), taxonomies (`schema.py`), SHA-256 fingerprinting (`fingerprint.py`), curation/signature ledgers (`curation.py`, `signatures.py`), run/artifact/event schemas (`runs.py`, `artifacts.py`, `events.py`), and narrow `Protocol` ports (`protocols/`). Zero ML/DB/HTTP imports. |
| **`epistemetrics`** | `packages/epistemetrics/src/epistemetrics/` | `networkx`, `numpy`, `pydantic` | `[contracts]` (`episteme-contracts`) | **Standalone Graph Math & D-QBAF Solvers.** Topology, centrality, virtue metrics, and continuous D-QBAF equilibrium solvers (`QBAFGradualSemanticsSolver`, `WeightedQuadraticEnergySolver`) with an optional contract adapter bridge. |
| **`episteme-pipeline`** | `packages/episteme-pipeline/src/episteme_pipeline/` | `episteme-contracts`, `epistemetrics[contracts]`, LlamaIndex/LLM adapters, `igraph`, `networkx`, `numpy` | `[neo4j]`, `[langfuse]`, `[local-rerank]`, `[eval]`, `[full]` | **Core Extraction & Execution Engine.** Composition root (`PipelineBuilder`), 5-service `ArtifactExecutionEngine`, 8-stage `WorkflowDAG`, `PostForwardRunner`, constrained structured decoding, conformal cascades, and offline JSON stores. |
| **`episteme-studio`** | `packages/episteme-studio/src/episteme_studio/` | `episteme-contracts`, `epistemetrics`, `fastapi`, `sse-starlette`, `uvicorn` | `[worker]` (`episteme-pipeline`) | **Run-Oriented Workbench API & UI.** Read endpoints and event mappers import strictly from `episteme-contracts` and `epistemetrics`; pipeline execution runs via the optional `[worker]` extra. |
| **`episteme-formal`** *(Opt-In)* | `packages/episteme-formal/` *(Plugin slot)* | `episteme-contracts` | Lean 4 / Pantograph / SMT backends | **Symbolic Verification Plugin.** Excluded from root dependencies; injects formal proof/consistency evaluators implementing `EpistemicEvaluator` into `VerificationPorts`. |
| **`episteme-worldmodel`** *(Opt-In)* | `packages/episteme-worldmodel/` *(Plugin slot)* | `episteme-contracts` | `[train]` (JEPA / GPU stack) | **World-Model Plugin.** Excluded from root dependencies; injects Tier-1 triage / `TransitionGraphIR` / JEPA components into `VerificationPorts`. |

---

## C4 Level 2: Component, Module & Hexagonal Port Interactivity

All runtime modules (`episteme-pipeline`, `episteme-studio`, and opt-in Suite 12 plugins) depend downward on pure `episteme-contracts`. Neither `episteme-contracts` nor `episteme-pipeline` imports optional symbolic or world-model plugin packages.

```mermaid
flowchart TD
    subgraph Contracts ["packages/episteme-contracts (Pure Pydantic v2 + Protocols)"]
        C_FP["fingerprint.py (Fingerprintable, NonFingerprintable, stable_fingerprint, find_components)"]
        C_Schema["schema.py (SchemaConfig, DEFAULT_SCHEMA)"]
        C_Domain["domain.py, curation.py & signatures.py (L1-L3 Models, RefinementDelta, Ledgers)"]
        C_Run["runs.py, artifacts.py & events.py (RunManifest, ArtifactEnvelope, BaseEvent)"]
        C_Ports["protocols/* (PhaseRunner, DecisionEngine, Query, Models, QualityGate)"]
    end

    subgraph Pipeline ["packages/episteme-pipeline (Runtime & Extraction Engine)"]
        subgraph CompRoot ["Composition Root"]
            P_Bundles["Frozen Port Bundles (Model, Extraction, ArgumentMining, Decision, Refinement, Storage)"]
            P_Builder["PipelineBuilder -> PipelineFactory"]
            P_Facade["Pipeline Facade"]
            P_Bundles --> P_Builder --> P_Facade
        end

        subgraph ExecEngine ["ArtifactExecutionEngine (5-Service Runtime)"]
            E_Man["ManifestTracker (Fingerprints, Reuse, RunReport)"]
            E_Hyd["RunHydrationService (Parent-Chain Dedup & Hydration)"]
            E_Fwd["PhaseExecutor (WorkflowDAG Stages 1-8 + Quality Gates)"]
            E_Post["PostForwardRunner (Ordered PostForwardStage Loop)"]
            E_Proj["ProjectionCoordinator (latest_by_identity + Sidecar Overlays)"]
            P_Facade --> E_Man
            P_Facade --> E_Hyd
            P_Facade --> E_Fwd
            P_Facade --> E_Post
            E_Fwd --> E_Proj
            E_Post --> E_Proj
        end

        subgraph Adapters ["Persistence, Offline Query & Telemetry Adapters"]
            A_Art["JsonArtifactStore, JsonRunManifestStore & FileSystemCheckpointStore"]
            A_Sub["ArtifactSubgraphReader (Offline In-Memory GraphReader)"]
            A_Neo["ArtifactGraphProjector -> Optional Neo4jGraphWriter [neo4j]"]
            A_Evt["EventEmitter -> Observers / LangfuseObserver [langfuse]"]
            E_Hyd --> A_Art
            E_Man --> A_Art
            E_Fwd --> A_Sub
            E_Proj --> A_Neo
            E_Fwd -.-> A_Evt
            E_Post -.-> A_Evt
        end
    end

    subgraph Metrics ["packages/epistemetrics (Standalone Graph Math & D-QBAF)"]
        M_Solvers["QBAFGradualSemanticsSolver & WeightedQuadraticEnergySolver"]
        M_Top["Topology, Centrality & Scientific Virtue Analyzers"]
    end

    subgraph Studio ["packages/episteme-studio (Workbench UI & API)"]
        S_API["FastAPI Read Plane (Manifest, Artifact & Event Views)"]
        S_Jobs["Async Job Runner via [worker] Extra (sse-starlette Streams & HITL)"]
        S_API --> C_Domain
        S_API --> C_Run
        S_API --> M_Top
        S_Jobs -.->|"episteme-studio[worker]"| P_Builder
        S_Jobs --> M_Solvers
    end

    subgraph Plugins ["Opt-In Suite 12 Plugins (Excluded from Root Deps)"]
        PL_Formal["episteme-formal (Lean 4 / Pantograph / SMT)"]
        PL_WM["episteme-worldmodel (Triage / TransitionGraphIR / JEPA)"]
    end

    Pipeline --> Contracts
    Pipeline --> Metrics
    Metrics -.->|"epistemetrics[contracts]"| Contracts
    Studio --> Contracts
    Studio --> Metrics
    PL_Formal --> Contracts
    PL_WM --> Contracts
    PL_Formal -.->|"Injected via with_extension('verification', ...)"| P_Builder
    PL_WM -.->|"Injected via with_extension('verification', ...)"| P_Builder
```

---

## End-to-End Runtime Execution Flow

A single pipeline execution flows from typed port-bundle assembly through manifest invalidation, parent-chain artifact hydration, topological `WorkflowDAG` execution (Stages 1–8), ordered `PostForwardStage` execution, and batched projection:

```mermaid
sequenceDiagram
    autonumber
    participant Caller as Caller or Studio Job Runner
    participant Builder as PipelineBuilder and Port Bundles
    participant Engine as ArtifactExecutionEngine
    participant Manifest as ManifestTracker
    participant Hydrate as RunHydrationService
    participant PhaseExec as PhaseExecutor
    participant PostRun as PostForwardRunner
    participant Proj as ProjectionCoordinator
    participant Store as JsonStore and Optional Neo4j

    Caller->>Builder: bind Model, Extraction, ArgumentMining, Decision, Refinement, Storage Ports
    Builder->>Engine: build() -> wired WorkflowDAG and PostForwardStages
    Caller->>Engine: run(PipelineInput, run_id, parent_run_id)
    Engine->>Manifest: build_manifest(input, curation_ledger)
    Manifest->>Store: read prior manifests and compute lineage hashes
    Manifest-->>Engine: InvalidationDecision (reused vs invalidated stages)
    Engine->>Hydrate: hydrate_previous_collection(parent_run_id, reused_stages)
    Hydrate->>Store: load and deduplicate parent-chain artifacts
    Hydrate-->>Engine: cumulative ArtifactCollection

    loop For each invalidated WorkflowNode in WorkflowDAG (Stages 1 to 8)
        Engine->>PhaseExec: execute node over EpistemicStateView / ArtifactSubgraphReader
        PhaseExec->>PhaseExec: evaluate EpistemicQualityGate and emit Telemetry
        PhaseExec->>Store: persist stage artifacts to JsonArtifactStore
        PhaseExec->>Proj: project_collection(latest_by_identity batch=500)
        Proj->>Store: write bulk Cypher UNWIND batch if Neo4j projection enabled
    end

    Engine->>PostRun: run_stages(forward_collection, manifest, context)
    loop For each enabled PostForwardStage (e.g. ClosedLoopRefinementStage)
        PostRun->>Manifest: check post_forward_lineage_fingerprints[stage_key]
        alt Stage cache hit in parent_manifest
            PostRun->>Hydrate: load reused stage delta artifacts
        else Stage invalidated or first run
            PostRun->>PostRun: stage.run(collection, context) -> delta artifacts and sidecars
            PostRun->>Store: write delta artifacts to JsonArtifactStore
        end
        PostRun->>Proj: project_latest_overlays(exclude_ids=upstream_ids)
        Proj->>Store: project latest overlays and sidecar metadata if enabled
    end

    Engine->>Manifest: finalize RunManifest and assemble RunReport
    Manifest-->>Caller: ExecutionResult(manifest, report)
```

---

## Hexagonal Ports & Pluggable Subsystems

Every external capability is decoupled from domain logic through narrow `Protocol` and `ABC` interfaces split cleanly between `episteme_contracts.protocols` (pure read-only and cross-package ports) and `episteme_pipeline.protocols` (runtime orchestration and storage ports):

| Subsystem | Core Protocol & Owner Module | Default Reference Implementation | Capabilities & Role |
| :--- | :--- | :--- | :--- |
| **Offline Subgraph Query** | `GraphReader` / `TheorySubgraphQuery` (`episteme_contracts.protocols.query`) | `ArtifactSubgraphReader` (`episteme_pipeline.artifacts.subgraph_reader`) | Deterministic in-memory 1-hop/k-hop neighborhood, entity, and vector lookups over `EpistemicStateView` (zero DB required) |
| **Target Graph Projection** | `GraphWriter` (`episteme_pipeline.protocols.graph_store`) | `ArtifactGraphProjector` + `Neo4jGraphWriter` (`[neo4j]`) | Topological batched Cypher `UNWIND` materialization of latest-by-identity envelopes and sidecars |
| **Within-Phase Checkpointing** | `PhaseCheckpointStore` (`episteme_pipeline.protocols.graph_store`) | `FileSystemCheckpointStore` (`episteme_pipeline.artifacts.checkpoint_store`) | Atomic JSON WAL checkpoints scoped by `(phase_key, lineage_fingerprint)` under `_checkpoints/` |
| **LLM Inference** | `StructuredLLM` / `StructuredPredictable` (`episteme_pipeline.llm.structured`) | `DiskCachedStructuredLLM(LlamaIndexStructuredLLMAdapter)` | Strategy-routed structured Pydantic decoding (`DIRECT`, `NL_TO_FORMAT`, `TRIGGER_TOKEN`), disk caching, and JSON sanitization fallback |
| **Embedding & Reranking** | `EmbeddingModel` / `CrossEncoder` / `RelationReranker` (`episteme_contracts.protocols.models`) | `LiteLLMEmbedding` / `SentenceTransformerCrossEncoderReranker` (`[local-rerank]`) | Normalized async batch vector embeddings and joint-attention candidate relation scoring |
| **System 1 Decision Engine** | `DecisionEngine` / `ModalStrengthResolver` (`episteme_contracts.protocols.decision`) | `LayaDecisionEngine` / `MockJevDecisionEngine` / `HybridModalResolver` | Sub-second System 1 gating, conformal prediction sets, and modal prior resolution |
| **Epistemic Quality Gates** | `EpistemicQualityGate` (`episteme_contracts.protocols.quality_gate`) | `OntologyEntropyGate`, `PercolationQualityGate`, `ConformalCalibrationGate` | Inter-stage circuit breakers guarding ontology diversity, cluster percolation, and conformal calibration drift |
| **Post-Forward Stages** | `PostForwardStage` (`episteme_pipeline.protocols.post_forward`) | `ClosedLoopRefinementStage` (`episteme_pipeline.refinement.stage`) | Uniform artifact-to-artifact post-forward loop with self-contained SHA-256 lineage hashing |
| **Observability & Prompts** | `EventEmitter` (`episteme_pipeline.events.bus`), `PromptProvider` (`episteme_pipeline.prompts.providers`) | `SimpleEventEmitter` + `LangfuseObserver` (`[langfuse]`), `DefaultPromptProvider` | Contextvar-bound domain telemetry and versioned `StructuredPromptBundle` resolution |

---

## Offline Execution & Decoupled Persistence

Episteme runs **100% offline from graph databases** by default:

- **Artifact & Manifest Persistence**: `JsonArtifactStore` (`.pipeline_artifacts/<run_id>/<kind>/<id>.json`) and `JsonRunManifestStore` (`.pipeline_runs/<run_id>/manifest.json`) hold the complete execution state.
- **Checkpointing**: `FileSystemCheckpointStore` provides atomic intra-stage WAL checkpoints (`.json.tmp` + `Path.replace`) without requiring Neo4j.
- **In-Memory Graph Queries**: Stages 2–8 and post-forward stages query `view.to_graph_reader()` (`ArtifactSubgraphReader`) directly in memory.
- **Optional Neo4j Materialization**: When `config.execution.project_artifacts_to_graph = True` and `episteme-pipeline[neo4j]` is installed, `ProjectionCoordinator` materializes the canonicalized `latest_by_identity` projection graph through `ArtifactGraphProjector` -> `Neo4jGraphWriter`. Individual stage runners never receive `projection_graph`.

---

## Systems ↔ Epistemology Rosetta Stone

Episteme separates **Tier-1 Systems Infrastructure** (runtime, contracts, orchestration) from **Tier-2 Formal Epistemology & Graph Math** (Layer-3 semantics and `epistemetrics` metrics):

| Systems / NLP Concept (Runtime & Front Door) | Formal Epistemology Concept (Layer-3 & `epistemetrics`) |
| :--- | :--- |
| **Content-Addressed Artifact DAG & Lineage Caching** | Immutable run provenance & structural lineage (`ManifestTracker`) |
| **Calibrated System-1 / System-2 LLM Cascade** | Neuro-symbolic perception gating (`DecisionEngine`, conformal prediction sets) |
| **Context-Scoped Entity & Sense Disambiguation** | `EntityConception` stratification & `POLYSEMY_COLLISION` splitting |
| **Perspective & Conditional Scope Isolation** | Intensional scoping (`ScopeType`, `IntensionalMode`) |
| **Argument Hypergraph & Continuous Equilibrium Solver** | Sneed/Balzer `TheoryNet` & `D-QBAF` gradual semantics ($\tau^*$) |
| **Closed-Loop Post-Forward Recovery (`PostForwardStage`)** | Top-down Hermeneutic Refinement ($L_4/L_3 \to L_2/L_1$) |

---

## Architecture Specifications Index (C4 Navigation)

| C4 / Spec Layer | Document | Scope |
| :--- | :--- | :--- |
| **C4 L1 & L2** | **System Architecture Overview** *(this page)* | Workspace package DAG, hexagonal port wiring, runtime sequence, Rosetta Stone |
| **C4 L3** | [Pipeline Architecture](pipeline_architecture.md) | `PipelineBuilder`, `WorkflowDAG` (Stages 1–8), `EpistemicQualityGate`s, `PostForwardRunner`, 3-level extensibility |
| **State & Persistence** | [Artifact and Run Model](artifact_run_model.md) | `RunManifest`, `ArtifactEnvelope`, pass overlays, `EpistemicCurationLedger`, `FormalSignatureLedger`, projection |
| **Caching & Resume** | [Invalidation and Resume](invalidation_and_resume.md) | `ManifestTracker`, `fingerprint.py`, self-contained `PostForwardStage` lineage, `run_from_stage`, `ArtifactHydrator` |
| **Deep Dive 1** | [Conformal Prediction & Routing](conformal_prediction.md) | Split conformal sets, Mondrian strata, HMAC-SHA256 stochastic auditing, Bonferroni risk budget |
| **Deep Dive 2** | [Constrained Decoding Engine](constrained_decoding.md) | `StructuredLLM`, `StructuredPromptBundle`, `DIRECT` / `NL_TO_FORMAT` handlers, `DiskCachedStructuredLLM`, JSON recovery |
| **Deep Dive 3** | [Pipeline Runtime Analysis](runtime_analysis.md) | Stage 1–8 asymptotic complexity, CSLS + adaptive $K_{\text{eff}}(n)$, bounded refinement $O(R_{\max} \cdot |\Delta|)$ |
| **Observability & Standards** | [Event System Architecture](event-system.md) \| [Design Patterns & Standards](design_patterns_and_standards.md) | `contextvars` event bus, lifecycle brackets, SOLID/hexagonal invariants, stdlib logging, zero-`getattr` |
| **Decisions** | [Architecture Decision Records (ADRs)](../adr/index.md) | Full historical register including [ADR-0026](../adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md) |
