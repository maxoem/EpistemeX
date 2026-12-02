# Component, Module & Port Interactivity Architecture

- **Governing Index:** [Suite Index](index.md)
- **Governing ADR:** [ADR-0026 Proposal](ADR-0026-PROPOSAL-contract-first-workspace-modular-runtime-and-systems-first-framing.md)
- **Execution Plan:** [Execution Plan](EXECUTION-PLAN.md)
- **Downstream Neuro-Symbolic Plugins:** [Suite 12 Index](../../12-neuro-symbolic-world-models-and-lean/index.md)

---

## 1. Static Component, Module & Hexagonal Port Interactivity (`flowchart TD`)

All workspace runtime packages (`episteme-pipeline`, `episteme-studio`, and opt-in Suite 12 plugins `episteme-formal` and `episteme-worldmodel`) depend strictly **downward** on pure `packages/episteme-contracts/`. Neither `episteme-contracts` nor `episteme-pipeline` imports optional symbolic or ML/GPU plugin code.

```mermaid
flowchart TD
    subgraph Contracts ["packages/episteme-contracts (Pure Pydantic v2 + Protocols)"]
        C_FP["fingerprint.py (Fingerprintable, stable_fingerprint, dataclass find_components)"]
        C_Schema["schema.py (SchemaConfig, DEFAULT_SCHEMA)"]
        C_Domain["domain.py, curation.py & signatures.py (L1-L3 Models, RefinementDelta, Ledgers)"]
        C_Run["runs.py, artifacts.py & events.py (Pure Manifest, Envelope & Event Schemas - ISSUE-122)"]
        C_Ports["protocols/* (PhaseRunner, DecisionEngine, Query, Models)"]
    end

    subgraph Pipeline ["packages/episteme-pipeline (Runtime & Extraction Engine)"]
        subgraph CompRoot ["Composition Root"]
            P_Bundles["Frozen Port Bundles (Model, Extraction, Decision, Refinement, Storage, VerificationPorts)"]
            P_Builder["PipelineBuilder -> PipelineFactory"]
            P_Facade["Pipeline Facade"]
            P_Bundles --> P_Builder --> P_Facade
        end

        subgraph ExecEngine ["ArtifactExecutionEngine (5-Service Runtime)"]
            E_Man["ManifestTracker (Fingerprints, Reuse, RunReport)"]
            E_Hyd["RunHydrationService (Parent-Chain Dedup & Hydration)"]
            E_Fwd["PhaseExecutor (WorkflowDAG Phases 1-6 + Quality Gates)"]
            E_Post["PostForwardRunner (Ordered PostForwardStage Loop)"]
            E_Proj["ProjectionCoordinator (latest_by_identity + Sidecar Joins)"]
            P_Facade --> E_Man
            P_Facade --> E_Hyd
            P_Facade --> E_Fwd
            P_Facade --> E_Post
            E_Fwd --> E_Proj
            E_Post --> E_Proj
        end

        subgraph Adapters ["Persistence & Telemetry Adapters"]
            A_Art["JsonArtifactStore & JsonRunManifestStore"]
            A_Neo["ArtifactGraphProjector -> Neo4jGraphStore"]
            A_Evt["EventEmitter -> LangfuseObserver (Telemetry Only)"]
            E_Hyd --> A_Art
            E_Man --> A_Art
            E_Proj --> A_Neo
            E_Fwd -.-> A_Evt
            E_Post -.-> A_Evt
        end
    end

    subgraph Metrics ["packages/epistemetrics (Standalone Formal & Graph Math)"]
        M_Solvers["QBAFGradualSemanticsSolver & WeightedQuadraticEnergySolver"]
        M_Top["Topology, Centrality & Scientific Virtue Analyzers"]
    end

    subgraph Studio ["packages/episteme-studio (Workbench UI & API)"]
        S_API["FastAPI Read API (Contract Views & Manifest Reports)"]
        S_Jobs["Async Job Runner (sse-starlette Streams & HITL Jobs)"]
        S_API --> C_Domain
        S_API --> E_Man
        S_Jobs --> P_Builder
        S_Jobs --> M_Solvers
    end

    subgraph Plugins ["Opt-In Suite 12 Plugins (Excluded from Root Deps)"]
        PL_Formal["episteme-formal (Pantograph Lean 4, SMT, comparator)"]
        PL_WM["episteme-worldmodel (Tier-1 Triage, TransitionGraphIR, JEPA[train])"]
    end

    Pipeline --> Contracts
    Pipeline --> Metrics
    Studio --> Contracts
    Studio --> Pipeline
    Studio --> Metrics
    PL_Formal -.->|"Implements EpistemicEvaluator"| C_Ports
    PL_WM -.->|"Implements DomainWorldModelPort / Router"| C_Ports
    PL_Formal -.->|"Injected into VerificationPorts"| P_Bundles
    PL_WM -.->|"Injected into VerificationPorts"| P_Bundles
```

---

## 2. End-to-End Runtime Execution & Dataflow Interactivity (`sequenceDiagram`)

Trace of a single execution across `PipelineBuilder`, the decomposed `ArtifactExecutionEngine` services, ordered `PostForwardStage` plugins, and bulk persistence/projection:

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
    participant Store as JsonStore and Neo4j

    Caller->>Builder: bind Model, Extraction, Decision, Refinement, Storage, optional VerificationPorts
    Builder->>Engine: build() -> wired WorkflowDAG and PostForwardStages
    Caller->>Engine: run(PipelineInput, run_id, parent_run_id)
    Engine->>Manifest: build_manifest(input, curation_ledger, signature_ledger)
    Manifest->>Store: read prior manifests and compute lineage hashes
    Manifest-->>Engine: InvalidationDecision (reused vs invalidated phases)
    Engine->>Hydrate: hydrate_previous_collection(parent_run_id, reused_phases)
    Hydrate->>Store: load and deduplicate parent-chain artifacts
    Hydrate-->>Engine: cumulative ArtifactCollection

    loop For each invalidated WorkflowNode in WorkflowDAG (Phases 1 to 6)
        Engine->>PhaseExec: run_node(entry, cumulative_collection, context)
        PhaseExec->>PhaseExec: evaluate EpistemicQualityGate and emit Telemetry
        PhaseExec->>Store: persist phase artifacts to JsonArtifactStore
        PhaseExec->>Proj: project_collection(latest_by_identity batch=500)
        Proj->>Store: write bulk Cypher UNWIND batch to Neo4j
    end

    Engine->>PostRun: run_stages(forward_collection, manifest, context)
    loop For each enabled PostForwardStage (Refinement, Verification, Operationalization)
        PostRun->>Manifest: check post_forward_lineage_fingerprints[stage_key]
        alt Stage cache hit in parent_manifest
            PostRun->>Hydrate: load reused stage delta artifacts
        else Stage invalidated or first run
            PostRun->>PostRun: stage.run(collection, context) -> delta artifacts and sidecars
            PostRun->>Store: write delta artifacts (VERIFICATION_VERDICT / OPERATIONALIZED_SCENARIO)
        end
        PostRun->>Proj: project_latest_overlays_and_sidecars()
        Proj->>Store: join sidecars onto Neo4j TheoryAtom / TheoryRelation
    end

    Engine->>Manifest: finalize RunManifest and assemble RunReport
    Manifest-->>Caller: ExecutionResult(manifest, report)
```

---

## 3. Module Interaction Matrix & Architectural Invariants

| Caller Module | Target Port / Service | Interaction Mode | Enforced Architectural Guardrail |
| :--- | :--- | :--- | :--- |
| **`episteme-contracts`** | Python stdlib + `pydantic>=2.0` | Pure data models & ABC/Protocols | **Zero upward imports** (`test_package_boundaries.py` AST check); owns `stable_fingerprint` and dataclass-safe `find_components()`. |
| **`PipelineBuilder`** | Frozen Port Bundles (`ModelPorts`..`VerificationPorts`) | Constructor / builder DI | Replaces 23-kwarg `Pipeline.for_task` and reflective scraping in `PipelineFactory.build_standalone_refinement`. |
| **`PhaseExecutor`** | `PhaseRunner` & `EpistemicQualityGate` | Async batch over `EpistemicStateView` | Passes immutable views; emits telemetry only via `EventEmitter` (never control flow). |
| **`PostForwardRunner`** | Ordered `PostForwardStage` sequence | Async artifact-to-artifact transform | Self-contained lineage hashing via `stage.fingerprint()` + `find_components(stage)` + `stage.config_fingerprint(config)` (`ISSUE-123`); zero prefix scraping or special-case `_run_refinement_stage()` code. |
| **`ProjectionCoordinator`** | `ArtifactGraphProjector` (`Neo4j`) | Batched `latest_by_identity` overlays | Sidecar `ArtifactKind.VERIFICATION_VERDICT` envelopes join at projection time without churning `TheoryAtomArtifact` IDs. |
| **`ManifestTracker`** | `Fingerprintable` components + ledgers | Synchronous deterministic SHA-256 | Traverses dataclass bundles; **explicitly ignores write-only sinks** (`VerificationTrajectorySink`) so replay writes never bust caches. |
| **`episteme-studio`** | `episteme-contracts` + `ManifestTracker` / `Async Job Runner` | Sync reads / `sse-starlette` async jobs | Read endpoints use pure contract models; multi-second refinement/Lean verification never blocks FastAPI event loops. |

---

## 4. Recommended Execution Sequencing: Suite 13 (Wave 1 $\to$ Wave 2) $\to$ Suite 14 & Suite 12 (`flowchart LR`)

Always complete **Suite 13 Wave 2 (`WP-7`–`WP-12`)** before locking [`ISSUE-121`](../../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) PR CI gates and wiring Suite 12 runtime stages (`ISSUE-111`–`ISSUE-115`), because Suite 12 relies on self-contained `PostForwardStage` lineage hashing (`ISSUE-123`), slim `episteme-contracts` run/event schemas (`ISSUE-122`), and `epistemetrics[contracts]` (`ISSUE-122`). Suite 12's **Stage 0 validation spike** and standalone `episteme-formal` / `episteme-worldmodel` package skeletons can continue offline in parallel.

```mermaid
flowchart LR
    W1["Suite 13 Wave 1 (WP-1..WP-6): Implemented"] --> WP7["WP-7 (ISSUE-122): Run/Event Contracts, Extras, src/ Layout & Studio Split"]
    W1 --> WP8["WP-8 (ISSUE-123): Self-Contained PostForwardStage & Builder Split"]
    WP7 --> WP9["WP-9 (ISSUE-124): Stage 1-8 Keys, run_from_stage & Protocol Split"]
    WP8 --> WP9
    WP9 --> WP10["WP-10 (ISSUE-125): Constructor Hygiene & Workspace Zero-getattr"]
    WP10 --> WP11["WP-11 (ISSUE-126): docs/architecture/ C4 Overhaul"]
    WP11 --> WP12["WP-12: pytest + ruff + zensical --strict"]
    WP12 --> I121["Suite 14 (ISSUE-121): Leaf-Isolation & PR Strict-Docs CI"]
    WP12 --> P1C["Suite 12 Phase 1C (ISSUE-111..ISSUE-115): Verification, World Models & Studio Async Jobs"]
    W1 -.->|"Unblocked Since WP-1"| P23["Suite 12 Phase 2 & 3B: episteme-formal / episteme-worldmodel Skeletons"]
    P23 --> P1C
```
