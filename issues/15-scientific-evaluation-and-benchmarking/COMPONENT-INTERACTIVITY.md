# Component, Role-View & Port Interactivity Architecture (`Suite 15`)

- **Governing Index:** [Suite Index](index.md)
- **Governing ADR:** [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md)
- **Execution Plan:** [Execution Plan](EXECUTION-PLAN.md)
- **Related Suites:** [Suite 13 Architecture](../archived/13-core-architecture-and-docs-refactoring/COMPONENT-INTERACTIVITY.md) | [Suite 12 World Models & Lean 4](../12-neuro-symbolic-world-models-and-lean/index.md) | [Suite 14 CI/CD (`ISSUE-121`)](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) | [Suite 16 Deferred Studio](../16-episteme-studio-deferred/index.md)

---

## 1. Workspace Package Topology & Downward Dependency Inversion

Extracting pure evaluation contracts and read-only persistence ports (`RunManifestReader`, `ArtifactReader`, `ContextRetriever`) into `packages/episteme-contracts/` and concrete aligners, evaluators, baselines, Graph-QA retrievers, statistical inference, and orchestration into `packages/episteme-eval/` creates a **strictly acyclic downward DAG**:

- `episteme-eval` core scores any persisted run or external JSON/JSON-LD prediction **without** installing `episteme-pipeline`, `neo4j`, or LLM SDKs; live ablations, same-backbone baselines, Graph-QA readers, and Suite 12 benchmarks activate via optional extras (`[pipeline]`, `[formal]`, `[worldmodel]`, `[perf]`).
- `episteme-studio` read-plane decoupling (`ISSUE-133`) is deferred to [Suite 16](../16-episteme-studio-deferred/index.md) while `ISSUE-127` keeps Studio tests green via a minimal mechanical import repoint.

```mermaid
flowchart TD
    subgraph Contracts ["packages/episteme-contracts (Pure Pydantic v2 + Narrow Protocols)"]
        C_Dom["domain.py, schema.py, fingerprint.py, curation.py, signatures.py"]
        C_Run["runs.py, artifacts.py, events.py"]
        C_Eval["evaluation.py (EvaluationReport, GraphAlignment, ConfusionMatrixResult, CostLatencyProfile)"]
        C_EvalPorts["protocols/evaluation.py (RunManifestReader, ArtifactReader, Role Views x7, Evaluator, GraphAligner, ContextRetriever)"]
    end

    subgraph Metrics ["packages/epistemetrics (Standalone Formal Graph Math & D-QBAF)"]
        M_Core["Model Subsumption (component_completeness, AOR, PFS), Poset, Dynamics, Virtues, D-QBAF Solvers"]
        M_Bridge["adapters/contracts.py (epistemetrics[contracts])"]
    end

    subgraph Pipeline ["packages/episteme-pipeline (8-Stage Runtime & Extraction Engine)"]
        P_Build["PipelineBuilder + StoragePorts (manifest_store, artifact_store)"]
        P_Views["EpistemicStateView (Phase1..Phase4ArtifactsView) + ArtifactSubgraphReader"]
        P_Stores["ManifestStoreProtocol (Json / InMemory) + ArtifactStoreProtocol (Json / InMemory)"]
    end

    subgraph Plugins ["Opt-In Suite 12 Plugins"]
        PL_Formal["packages/episteme-formal (Lean 4 / Pantograph / comparator)"]
        PL_WM["packages/episteme-worldmodel (Tier-1 Triage / TransitionGraphIR)"]
    end

    subgraph Eval ["packages/episteme-eval (Sovereign Evaluation & Benchmarking Engine)"]
        EV_Hyd["hydration/ (RunSnapshotLoader injecting RunManifestReader + ArtifactReader -> RunSnapshot)"]
        EV_Align["alignment/ (OptimalBipartiteAligner -> cached GraphAlignment)"]
        EV_Score["evaluators/ (Grounding, KG, Argument, Confusion, TheoryNet, Calibration, SubgraphIR, GraphQA, Verification)"]
        EV_Ret["retrievers/ (ContextRetriever: ClosedBook, DenseChunk, L2 KG, L3/L4 TheoryGraph)"]
        EV_Stats["statistics/ (Paired Bootstrap CI, Permutation Tests, Krippendorff alpha, Pareto)"]
        EV_Orch["orchestration/ (EvaluationSuiteBuilder.from_json_dirs, StageAblationOrchestrator, EndToEndRobustnessRunner)"]
        EV_Base["baselines/ (Tier-0 Heuristic Floors + Tier-1 Same-Backbone LLM/RAG Baselines)"]
    end

    subgraph StudioDeferred ["packages/episteme-studio (Full Decoupling Deferred to Suite 16 / ISSUE-133)"]
        ST_Note["Mechanical import repoint in ISSUE-127; full Read/Worker split deferred in Suite 16"]
    end

    Metrics -.->|"Optional [contracts]"| Contracts
    Pipeline --> Contracts
    Pipeline --> Metrics
    PL_Formal --> Contracts
    PL_WM --> Contracts

    Eval --> Contracts
    Eval --> Metrics
    Eval -.->|"Optional [pipeline]"| Pipeline
    Eval -.->|"Optional [formal]"| PL_Formal
    Eval -.->|"Optional [worldmodel]"| PL_WM

    StudioDeferred --> Contracts
    StudioDeferred --> Metrics
    StudioDeferred -.->|"Optional [worker] / Repoint"| Eval
```

---

## 2. Hexagonal Store Injection, Role-View `RunSnapshot` & Shared `GraphAlignment`

Evaluators never depend on filesystem directories, `Any`, or concrete JSON store classes. The composition root (`EvaluationSuiteBuilder.from_json_dirs(...)` or tests injecting `InMemoryRunManifestStore` + `InMemoryArtifactStore`) injects `RunManifestReader` and `ArtifactReader` into `RunSnapshotLoader`. `RunSnapshotLoader` projects artifacts through `EpistemicStateView` into an immutable **`RunSnapshot`** exposing SRP role-view protocols (while evaluators also accept plain domain value objects in unit tests):

```mermaid
flowchart LR
    subgraph Ports ["Injected Persistence Ports (Hexagonal DIP)"]
        P_Man["RunManifestReader<br/>(JsonRunManifestStore / InMemoryRunManifestStore)"]
        P_Art["ArtifactReader<br/>(JsonArtifactStore / InMemoryArtifactStore)"]
        P_Mem["In-Memory / External JSON-LD Adapters"]
    end

    Loader["RunSnapshotLoader<br/>(__init__ injects ports; validates ProvenanceBinding)"]

    P_Man --> Loader
    P_Art --> Loader
    P_Mem --> Loader

    subgraph Snapshot ["RunSnapshot (Immutable Read Model + SRP Role Views)"]
        V1["GroundingView (L1 <-> L2/L3 Anchors)"]
        V2["KnowledgeGraphView (Canonical L2 Entities, Conceptions, Triples)"]
        V3["ArgumentGraphView (Canonical L3 Atoms, Hyperedges, Modes)"]
        V4["TheoryNetView (Bourbaki Models, Poset, D-QBAF tau*, TS)"]
        V5["CascadeView (Conformal C(X), Lean Verdicts, IR)"]
        V6["RetrievalView (GraphReader + Real EmbeddingModel)"]
        V7["TemporalTrajectoryView + CostLatencyProfile"]
    end

    Loader --> Snapshot

    Gold["BenchmarkDatasetAdapter<br/>(Gold Reference + Anchor Map + QA Queries)"]
    Aligner["OptimalBipartiteAligner<br/>(1-to-1 linear_sum_assignment + Curation Overrides)"]
    Align["GraphAlignment<br/>(Cached by Fingerprint; NodeMatch & EdgeMatch)"]

    V2 --> Aligner
    V3 --> Aligner
    V4 --> Aligner
    Gold --> Aligner
    Aligner --> Align

    subgraph Evaluators ["Pure Fingerprintable Evaluator Implementations"]
        E1["MultiModalGroundingEvaluator"]
        E2["ContextualTripleBERTScorer & GraphEditRateScorer"]
        E3["ArgumentHypergraphEvaluator & ClassificationConfusionEvaluator"]
        E4["StructuralistSubsumption & Poset Evaluators"]
        E5["CalibrationEvaluator (Alignment-Backed Labels)"]
        E6["SubgraphRetrievalEvaluator & GraphQAReasoningEvaluator"]
        E7["ConformalCascade, FormalVerification & WorldModel Evaluators"]
    end

    V1 --> E1
    V2 --> E2
    V3 --> E3
    V4 --> E4
    V5 --> E7
    V6 --> E6
    Align --> E2
    Align --> E3
    Align --> E4
    Align --> E5
    Align --> E6
```

---

## 3. Runtime & Evaluation Sequence Flows

### 3.1 Controlled Stage Ablation via `PipelineBuilder` & `run_from_stage()`

```mermaid
sequenceDiagram
    autonumber
    participant Researcher as CLI or CI Benchmark Suite
    participant Ablation as StageAblationOrchestrator (episteme-eval[pipeline])
    participant Builder as PipelineBuilder (episteme-pipeline)
    participant Engine as ArtifactExecutionEngine
    participant Loader as RunSnapshotLoader
    participant Aligner as OptimalBipartiteAligner
    participant Stats as StatisticalComparisonEngine

    Researcher->>Ablation: run_ablation(dataset, base_config, stage_key="argument_mining", variants=[vA, vB], seeds=[1,2,3])
    loop For each deterministic seed s
        Ablation->>Builder: build base pipeline (Stages 1..5) with shared DiskCachedStructuredLLM
        Builder->>Engine: run(PipelineInput) -> base_run_id (via injected StoragePorts)
        loop For each variant v in [vA, vB]
            Ablation->>Builder: build variant pipeline with port/config override v
            Builder->>Engine: run_from_stage("argument_mining", parent_run_id=base_run_id)
            Engine-->>Ablation: ExecutionResult(manifest_v, report_v) with reused Stages 1..5
            Ablation->>Loader: load_snapshot(manifest_v.run_id)
            Loader-->>Ablation: RunSnapshot (with real CostLatencyProfile & Manifest Hashes)
            Ablation->>Aligner: align(snapshot.theory_net, gold_ref)
            Aligner-->>Ablation: GraphAlignment (cached in GraphAlignmentCache)
            Ablation->>Ablation: run observable Evaluators -> EvaluationResults
        end
    end
    Ablation->>Stats: compare_paired_runs(results_vA, results_vB, B=10000)
    Stats-->>Researcher: EvaluationComparison (Mean +/- SD, 95% Bootstrap CI, Permutation p-value, Pareto Delta)
```

### 3.2 Controlled 4-Condition Schema-Agnostic Graph-QA Reasoning Lift (`ISSUE-134`)

```mermaid
sequenceDiagram
    autonumber
    participant Suite as GraphQAReasoningEvaluator
    participant R0 as ClosedBookZeroContextRetriever
    participant R1 as DenseChunkContextRetriever
    participant R2 as KnowledgeGraphSubgraphRetriever
    participant R3 as TheoryGraphSubgraphRetriever
    participant Reader as Frozen Reader LLM (temperature=0, DiskCached)
    participant Stats as StatisticalComparisonEngine

    loop For each multi-hop competency query q in QA Benchmark
        Suite->>R0: retrieve_context(q, max_tokens=B_ctx)
        R0-->>Suite: Empty context (0 tokens; isolates parametric memorization)
        Suite->>R1: retrieve_context(q, max_tokens=B_ctx)
        R1-->>Suite: Top-k L1Chunks (<= B_ctx tokens)
        Suite->>R2: retrieve_context(q, max_tokens=B_ctx)
        R2-->>Suite: Linearized L2 Entity/Triple subgraph (<= B_ctx tokens)
        Suite->>R3: retrieve_context(q, max_tokens=B_ctx)
        R3-->>Suite: TheorySubgraphQuery cone + IntensionalMode + D-QBAF tau* (<= B_ctx tokens)
        Suite->>Reader: answer_and_justify(q, ctx_k) for k in {0, 1, 2, 3}
        Reader-->>Suite: Verdict + Answer + Cited Supporting Facts
        Suite->>Suite: Score EM/F1, Verdict ConfusionMatrix, 2x2 Faithfulness & RAG Triad
    end
    Suite->>Stats: compute paired Delta_mem, Delta_RAG, Delta_L3_L2 + 95% Bootstrap CIs
    Stats-->>Suite: Graph-QA Reasoning Lift Report
```
