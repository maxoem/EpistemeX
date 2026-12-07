# Component, Role-View & Port Interactivity Architecture (`Suite 15`)

- **Governing Index:** [Suite Index](index.md)
- **Governing ADR:** [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md)
- **Execution Plan:** [Execution Plan](EXECUTION-PLAN.md)
- **Related Suites:** Suite 13 Architecture | [Suite 12 World Models & Lean 4](../12-neuro-symbolic-world-models-and-lean/index.md) | [Suite 14 CI/CD (`ISSUE-121`)](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) | [Suite 16 Deferred Studio](../16-episteme-studio-deferred/index.md)

---

## 1. Workspace Package Topology & Downward Dependency Inversion

Extracting pure evaluation contracts, read-only artifact payload DTOs/`*Codec`s/`ArtifactStateProjector`/`TheorySubgraphQuery`, `EventEmitter`/`contextvars` bus, `StructuredLLM` protocol, `RunUsageSummary`/`ConformalDecisionRecord`, and read-only persistence/NLI ports (`RunManifestReader`, `ArtifactReader`, `NLIVerifier`, `ContextRetriever`) into `packages/episteme-contracts/` (with shared numpy similarity and pure `TheoryGraph` $Z_1$ grounding in `packages/epistemetrics/`), and concrete hydration disk readers, 3-pass aligners, evaluators, baselines, Graph-QA retrievers, statistical inference, and orchestration into `packages/episteme-eval/` creates a **strictly acyclic downward DAG**:

- `episteme-eval` core scores any persisted run directory or external JSON/JSON-LD prediction **without** installing `episteme-pipeline`, `neo4j`, or LLM SDKs; live ablations, same-backbone baselines, frozen 3-class `NLIVerifier`, `[bertscore]` G-BS, and Horizon-2 Phase B Suite 12/measurement benchmarks activate via optional extras (`[pipeline]`, `[nli]`, `[bertscore]`, `[formal]`, `[worldmodel]`, `[perf]`, `[measurements]`).
- `episteme-studio` read-plane decoupling (`ISSUE-133`) is deferred to [Suite 16](../16-episteme-studio-deferred/index.md); final deletion of `episteme_pipeline/evaluation/` is paired with Studio's adapter cutover at the end of `WP-6` rather than breaking Studio in `WP-1`.

```mermaid
flowchart TD
    subgraph Contracts ["packages/episteme-contracts (Pure Pydantic v2 + Stdlib + Narrow Protocols)"]
        C_Dom["domain.py, schema.py (+symmetric/inverse/functional), fingerprint.py, curation.py, signatures.py"]
        C_Run["runs.py (RunManifest + RunUsageSummary), artifacts.py, events.py, events_bus.py (contextvars)"]
        C_Art["artifact_payloads.py, artifact_codecs.py, artifact_projection.py (ArtifactStateProjector + TheorySubgraphQuery)"]
        C_Eval["evaluation.py (EvaluationReport, Higher-Order GraphAlignment, ConformalDecisionRecord, ConfusionMatrixResult, CostLatencyProfile)"]
        C_EvalPorts["protocols/evaluation.py + models.py (RunManifestReader, ArtifactReader, NLIVerifier, StructuredLLM, Role Views x7, Evaluator, GraphAligner, ContextRetriever)"]
    end

    subgraph Metrics ["packages/epistemetrics (Standalone Formal Graph Math & D-QBAF)"]
        M_Core["Model Subsumption, Poset, Dynamics, D-QBAF tau*, core/similarity.py, epistemic/grounding.py (Z1)"]
        M_Bridge["adapters/contracts.py (epistemetrics[contracts])"]
    end

    subgraph Pipeline ["packages/episteme-pipeline (8-Stage Runtime & Extraction Engine)"]
        P_Build["PipelineBuilder + StoragePorts (manifest_store, artifact_store) + UsageTelemetryObserver + ConformalDecision Persistence"]
        P_Views["EpistemicStateView (delegating projection/query to contracts) + ArtifactSubgraphReader"]
        P_Stores["ManifestStoreProtocol (Json / InMemory) + ArtifactStoreProtocol (Json / InMemory)"]
    end

    subgraph Plugins ["Opt-In Suite 12 Plugins (Phase B / Horizon 2)"]
        PL_Formal["packages/episteme-formal (Lean 4 / Pantograph / comparator)"]
        PL_WM["packages/episteme-worldmodel (Tier-1 Triage / TransitionGraphIR)"]
    end

    subgraph Eval ["packages/episteme-eval (Sovereign Evaluation & Benchmarking Engine)"]
        EV_Hyd["hydration/ (Disk JSON Readers + Zero-Pipeline RunSnapshotLoader + InMemoryEmbeddingGraphReader)"]
        EV_Align["alignment/ (Dual-Mode 3-Pass OptimalBipartiteAligner -> cached GraphAlignment)"]
        EV_Score["evaluators/ (Phase A: StrictExact, TokenOverlap, SemanticTripleAlign, GraphEditRate+NLIVerifier, GraphHealth, Grounding, Argument+tau*, TheoryNet, Calibration, SubgraphIR, GraphQA+S_con, Conformal | Phase B: BertScore/Suite12/ISSUE-147)"]
        EV_Ret["retrievers/ (ContextRetriever x5: ClosedBook, DenseChunk, L2 KG, L3/L4 TheoryGraph, GoldGraphOrOracle)"]
        EV_Stats["statistics/ (Cluster Paired Bootstrap CI + N<20 Guard, Permutation Tests, Krippendorff alpha, Pareto)"]
        EV_Orch["orchestration/ (EvaluationSuiteBuilder.from_json_dirs, StageAblationOrchestrator, IncrementalIngestion, CrossSchemaTransfer, EndToEndRobustnessRunner)"]
        EV_Base["baselines/ (Tier-0 Heuristic Floors + Tier-1 Same-Backbone LLM/RAG + External Predictions)"]
    end

    subgraph StudioDeferred ["packages/episteme-studio (Full Decoupling Deferred to Suite 16 / ISSUE-133)"]
        ST_Note["Adapts to episteme-eval at WP-6 cutover; full Read/Worker split deferred in Suite 16"]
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

Evaluators never depend on filesystem directories, `Any`, or concrete JSON store classes. The composition root (`EvaluationSuiteBuilder.from_json_dirs(...)` or tests injecting `InMemoryRunManifestStore` + `InMemoryArtifactStore`) injects `RunManifestReader` and `ArtifactReader` into `RunSnapshotLoader`. `RunSnapshotLoader` projects pure artifact payloads through `episteme-contracts`'s `ArtifactStateProjector` (zero `episteme-pipeline` import!) into an immutable **`RunSnapshot`** exposing SRP role-view protocols (while evaluators also accept plain domain value objects in unit tests):

```mermaid
flowchart LR
    subgraph Ports ["Injected Persistence Ports (Hexagonal DIP)"]
        P_Man["RunManifestReader<br/>(JsonRunManifestReader / InMemory)"]
        P_Art["ArtifactReader<br/>(JsonArtifactReader / InMemory)"]
        P_Mem["In-Memory / External JSON-LD Adapters"]
    end

    Loader["RunSnapshotLoader<br/>(__init__ injects ports; ArtifactStateProjector; validates ProvenanceBinding)"]

    P_Man --> Loader
    P_Art --> Loader
    P_Mem --> Loader

    subgraph Snapshot ["RunSnapshot (Immutable Read Model + SRP Role Views)"]
        V1["GroundingView (L1 <-> L2/L3 Anchors)"]
        V2["KnowledgeGraphView (Canonical L2 Entities, Conceptions, Triples)"]
        V3["ArgumentGraphView (Canonical L3 Atoms, Hyperedges, Modes)"]
        V4["TheoryNetView (Bourbaki Models, Poset, D-QBAF tau*, TS)"]
        V5["CascadeView (Conformal C(X); Phase B Lean/IR Sidecars)"]
        V6["RetrievalView (InMemoryEmbeddingGraphReader / Optional Neo4j)"]
        V7["TemporalTrajectoryView + CostLatencyProfile (RunUsageSummary)"]
    end

    Loader --> Snapshot

    Gold["BenchmarkDatasetAdapter<br/>(Gold Reference + Anchor Map + QA Queries)"]
    Aligner["OptimalBipartiteAligner<br/>(3-Pass Cardinality-Weighted linear_sum_assignment + SPLIT_PARTITION + Curation Overrides)"]
    Align["GraphAlignment<br/>(Cached by Fingerprint; NodeAlignment & EdgeAlignment)"]

    V2 --> Aligner
    V3 --> Aligner
    V4 --> Aligner
    Gold --> Aligner
    Aligner --> Align

    subgraph Evaluators ["Pure Fingerprintable Evaluator Implementations"]
        E1["MultiModalGroundingEvaluator"]
        E2["StrictExactTripleEvaluator, SemanticTripleAlignScorer & GraphEditRateScorer"]
        E3["ArgumentHypergraphEvaluator & ClassificationConfusionEvaluator"]
        E4["StructuralistSubsumption & Poset Evaluators"]
        E5["CalibrationEvaluator (Alignment-Backed Labels)"]
        E6["SubgraphRetrievalEvaluator & GraphQAReasoningEvaluator"]
        E7["ConformalCascadeEvaluator (Phase A); Formal/WorldModel (Phase B)"]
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
        Ablation->>Builder: build base pipeline (Stages 1..5, UsageTelemetryObserver active) with shared DiskCachedStructuredLLM
        Builder->>Engine: run(PipelineInput) -> base_run_id (via injected StoragePorts)
        loop For each variant v in [vA, vB]
            Ablation->>Builder: build variant pipeline with port/config override v
            Builder->>Engine: run_from_stage("argument_mining", parent_run_id=base_run_id)
            Engine-->>Ablation: ExecutionResult(manifest_v, report_v) with reused Stages 1..5 & RunUsageSummary
            Ablation->>Loader: load_snapshot(manifest_v.run_id)
            Loader-->>Ablation: RunSnapshot (with real CostLatencyProfile & Manifest Hashes)
            Ablation->>Aligner: align(snapshot.theory_net, gold_ref)
            Aligner-->>Ablation: GraphAlignment (cached in GraphAlignmentCache)
            Ablation->>Ablation: run observable Evaluators -> EvaluationResults
        end
    end
    Ablation->>Stats: compare_paired_runs(results_vA, results_vB, cluster_by="doc", B=10000)
    Stats-->>Researcher: EvaluationComparison (Mean +/- SD, Cluster 95% Bootstrap CI, Permutation p-value, Pareto Delta)
```

### 3.2 Controlled 5-Condition Schema-Agnostic Graph-QA Reasoning Lift (`ISSUE-134`, `ClosedBook`-Stratified + Post-Cutoff Corpora)

```mermaid
sequenceDiagram
    autonumber
    participant Suite as GraphQAReasoningEvaluator
    participant R0 as ClosedBookZeroContextRetriever
    participant R1 as DenseChunkContextRetriever
    participant R2 as KnowledgeGraphSubgraphRetriever
    participant R3 as TheoryGraphSubgraphRetriever
    participant R4 as GoldGraphOrOracleRetriever
    participant Reader as "Frozen Reader LLM (temperature=0, DiskCached)"
    participant Stats as StatisticalComparisonEngine

    loop For each multi-hop query q in ClosedBook-Stratified QASPER/MuSiQue or Post-Cutoff Corpus
        Suite->>R0: retrieve_context(q, max_tokens=B_ctx)
        R0-->>Suite: Empty context (0 tokens - empirical memorization stratification)
        Suite->>R1: retrieve_context(q, max_tokens=B_ctx)
        R1-->>Suite: Top-k L1Chunks (<= B_ctx tiktoken tokens)
        Suite->>R2: retrieve_context(q, max_tokens=B_ctx)
        R2-->>Suite: Linearized L2 Entity/Triple subgraph (<= B_ctx tiktoken tokens)
        Suite->>R3: retrieve_context(q, max_tokens=B_ctx)
        R3-->>Suite: Existing L3/L4 TheorySubgraphQuery cone + IntensionalMode + perspective + D-QBAF tau* (<= B_ctx tokens)
        Suite->>R4: retrieve_context(q, max_tokens=B_ctx)
        R4-->>Suite: Clean G_ref or gold supporting passages (<= B_ctx tokens - upper bound)
        Suite->>Reader: answer_and_justify(q, ctx_k) for k in [0, 1, 2, 3, 4]
        Reader-->>Suite: Verdict + Answer + Cited Supporting Facts
        Suite->>Suite: Score EM/F1, NLIVerifier Entailment, S_con, Verdict ConfusionMatrix, 2x2 Faithfulness & RAG Triad
    end
    Suite->>Stats: compute cluster-paired Delta_mem, Delta_RAG, Delta_L3_L2, graph_extraction_loss / oracle_passage_gap + 95% Bootstrap CIs
    Stats-->>Suite: Graph-QA Reasoning Lift & Upper-Bound Gap Report
```
