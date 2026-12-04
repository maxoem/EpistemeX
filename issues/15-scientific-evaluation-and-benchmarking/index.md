# 15 — Scientific Evaluation Architecture, Role Views & Rigorous Benchmarking (`episteme-eval`)

This directory specifies the **contract-driven, hexagonal evaluation and benchmarking overhaul** transforming Episteme's legacy `episteme_pipeline/evaluation/` module into a publication-grade scientific validation platform (`episteme_contracts.evaluation` + standalone **`packages/episteme-eval/`**).

It resolves the architectural drift left after Suite 13, enforces hexagonal store-port injection (`RunManifestReader` + `ArtifactReader`), repairs critical alignment/baseline/calibration defects, adds multiclass confusion matrices, reasoning-faithfulness checks, schema-agnostic **Graph-QA reasoning lift** (`ISSUE-134`), empirical performance profiling, and native evaluators for Knowledge Graphs, Argument Hypergraphs, Theory-Nets, and [Suite 12](../12-neuro-symbolic-world-models-and-lean/index.md) Neuro-Symbolic Cascades. `episteme-studio` architectural decoupling is intentionally isolated and deferred to [Suite 16 (`16-episteme-studio-deferred/`)](../16-episteme-studio-deferred/index.md).

---

## 1. Strategic Architectural Shift

1. **Inverted Package Ownership & Store-Port Debt:** Pure evaluation schemas lived inside `episteme-pipeline` (blocking `episteme-formal` / `episteme-worldmodel` plugin evaluators), while core pipeline `persistence.py` lacked a `ManifestStoreProtocol` / `InMemoryRunManifestStore` and `StoragePorts` omitted manifest/artifact store injection.
2. **Untyped `Any` Dispatch & Broken `build_graph=True` Wiring:** `evaluate(predicted: Any, gold: Any)` relied on `isinstance` cascades, bypassed `PipelineBuilder` and `RunManifest` telemetry (`token_cost = 0.0`), and silently scored an empty `ArtifactCollection` when `build_graph=True` because [`harness.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L348-L373) read a disconnected `InMemoryGraphStore`.
3. **Missing Shared Bipartite Alignment (`GraphAlignment`):** Without a canonical 1-to-1 correspondence map ($\pi_V, \pi_E$) separating *correspondence* from *scoring*, GM-GBS matched bare edge labels while ignoring subject/object entities, `CalibrationScorer` marked valid runtime UUID predictions as false positives, and extrinsic retrieval failed to map runtime `TheoryAtom` IDs to gold query targets.
4. **Missing Classification Confusion Matrices & Schema-Agnostic Graph-QA Lift:** No evaluator produced $K \times K$ confusion matrices (`matthews_corrcoef`, Cohen's $\kappa$) or $2 \times 2$ reasoning-faithfulness diagnostics across classification/triage tasks, nor measured schema-agnostic downstream **Graph-QA reasoning lift** ($\Delta_{\text{RAG}}$, $\Delta_{\text{mem}}$) at fixed context token budgets.
5. **Methodological Invalidity in Baselines, Robustness, Stats & Corpora:** `BaselineZeroShotLLM` ran Newtonian regexes instead of an LLM, `NoiseRobustnessStrategy` dropped edges from already-extracted outputs (`RDF = 0.0` on `ArtifactCollection`), STNB fed pre-sliced oracle chunks without full-document haystack mode, German gold benchmarks were absent, and statistical/scaling suites were missing.

---

## 2. Evaluator Domain & Role-View Matrix (Hexagonal Design)

Evaluators are pure, `Fingerprintable` components implementing `Evaluator[TargetT, RefT]` or `UnsupervisedEvaluator[TargetT]` with dependencies injected via `__init__` (`AGENTS.md` §2, [`design_patterns_and_standards.md`](../../docs/architecture/design_patterns_and_standards.md)). `RunSnapshotLoader` injects `RunManifestReader` and `ArtifactReader` ports to project artifacts into an immutable **`RunSnapshot`** exposing SRP role-view protocols (while unit tests may pass plain domain objects directly):

| Narrow Role-View Protocol (`episteme_contracts.protocols.evaluation`) | Target Epistemic Domain | Hydrated Data Surface (Zero-DB Default) | Canonical Evaluators (`packages/episteme-eval/`) |
| :--- | :--- | :--- | :--- |
| **`GroundingView`** | L1 $\leftrightarrow$ L2/L3 Multi-Modal Provenance | `L1Document`s, `L1Chunk`s, character spans, 2D bboxes, table/formula anchors, chunk boundaries | `MultiModalGroundingEvaluator` ($AG_{\text{IoU}}$, Verbatim Quote Faithfulness, Boundary-Split Error) |
| **`KnowledgeGraphView`** | L2 Property Graph & Consolidation | Stage-4 canonicalized `L2Entity`s ($\pi_{L2}$), `EntityConception`s, `L2Triple`s (`local`/`global`), alias clusters, `Measurement` literals | `ContextualTripleBERTScorer` (Hungarian Soft P/R/$F_1$), `GraphEditRateScorer` ($SER$ + 3-stage `core_only_owa` PCA sieve), `LiteralMeasurementEvaluator`, `PolarityConcordanceEvaluator`, `ConsolidationClusterEvaluator` (B-Cubed $F_1$, V-Measure), `ClassificationConfusionEvaluator`, `ErrorPatternDiagnoser` |
| **`ArgumentGraphView`** | L3 Bipolar Argument Hypergraph | Stage-7 canonicalized `TheoryAtom`s ($\pi_{L3}$), `TheoryRelation`s, reified `TheoryInference` hyperedges, `IntensionalMode`, `perspective` | `ArgumentHypergraphEvaluator` (ADU $F_1$, Hyperedge Jaccard $F_1$, Perspectival Scope), `ClassificationConfusionEvaluator` (`ACC`/`ARC` + $2 \times 2$ faithfulness), `CalibrationEvaluator` |
| **`TheoryNetView`** | L3/L4 Sneed/Balzer Metatheory & Equilibrium | `TheoryNet`, `epistemetrics.TheoryGraph`, `TheorySubgraphQuery`, D-QBAF $\tau^*$, `TheoreticalEnrichment` ($TS_{\text{local}}, TS_{\text{edge}}$) | `StructuralistSubsumptionEvaluator` (`component_completeness`, $AOR$, $PFS$), `SpecializationPosetEvaluator`, `ReferenceFreeVirtueEvaluator` (D-QBAF, $Z_1$, MDL/Unification via `ISSUE-138`), `ClassificationConfusionEvaluator` |
| **`CascadeView`** | Conformal Cascades, Lean 4 & World Models ([Suite 12](../12-neuro-symbolic-world-models-and-lean/index.md)) | Stage/Mondrian prediction sets $C(X)$, fast-exit/audit logs, `VerificationVerdictArtifact` sidecars, `FormalSignatureLedger`, `TransitionGraphIR` | `ConformalCascadeEvaluator` (uncensored marginal & stratum coverage), `FormalVerificationEvaluator` (anti-skeleton AST, Blind Read-Back, `comparator`), `EmpiricalWorldModelEvaluator`, `ClassificationConfusionEvaluator` (Router/Mode-1) |
| **`RetrievalView`** | Extrinsic IR & Schema-Agnostic Graph-QA | `GraphReader` (`ArtifactSubgraphReader` w/ real `EmbeddingModel` or Neo4j) & 4 `ContextRetriever` adapters at fixed $B_{\text{ctx}}$ | `SubgraphRetrievalEvaluator` (alignment-mapped MRR, nDCG@$k$, Hits@$k$), `GraphQAReasoningEvaluator` ($\Delta_{\text{mem}}$, $\Delta_{\text{RAG}}$, $\Delta_{\text{L3-L2}}$, RAG Triad, Dialectical Conflict & Noise-Transfer Slices) |
| **`TemporalTrajectoryView`** | Diachronic Evolution & Cost/Perf | Multi-epoch `TheoryNetView` snapshots, `CostLatencyProfile` | `DiachronicDynamicsEvaluator` (Degeneration Index, Kuhn-Loss), `ParetoEfficiencyEvaluator` |

---

## 3. Specification Suite Registry

| Artifact / Issue | Category | Title & Scope | Target Package(s) / Paths | Horizon | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| [**ADR-0027 Proposal**](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) | **Architecture Decision** | **Contract-Driven Hexagonal Evaluation Architecture, Role Views & Standalone `episteme-eval` Package** | Workspace-wide | Horizon 1 & 2 | Critical | `Proposed` |
| [**COMPONENT-INTERACTIVITY**](COMPONENT-INTERACTIVITY.md) | **Architecture Diagrams** | **Package DAG, Store-Injected `RunSnapshotLoader`, `GraphAlignment` Dataflow & Ablation/Graph-QA Sequences** | Workspace-wide | Horizon 1 & 2 | High | `Proposed` |
| [**EXECUTION-PLAN**](EXECUTION-PLAN.md) | **Implementation Roadmap** | **Work Packages (`WP-1`–`WP-6`, `WP-4B`), Critical Path, Codebase Pitfalls & Verification Gates** | Workspace-wide | Horizon 1 & 2 | High | `Proposed` |
| [**ISSUE-127**](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md) | **Contracts & Packaging** | **Pure Evaluation Contracts, Role Views, Store Ports & `packages/episteme-eval/` Extraction** | `episteme-contracts`, `episteme-eval`, `episteme-pipeline`, `tests/architecture/` | Horizon 1 | Critical | `Open` |
| [**ISSUE-128**](ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md) | **Loading & Alignment** | **Port-Injected `RunSnapshotLoader`, `OptimalBipartiteAligner` (`GraphAlignment`), Caching & Observable Hooks** | `episteme-eval`, `episteme-contracts`, `episteme-pipeline` | Horizon 1 | Critical | `Open` |
| [**ISSUE-129**](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md) | **Core Domain Evaluators** | **Evaluators for Grounding, KG, Argument Hypergraphs, Confusion Matrices, Theory-Nets, Calibration & IR** | `episteme-eval`, `epistemetrics` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-147**](ISSUE-147-unsupervised-property-graph-profiling-conciseness-and-reference-free-completeness.md) | **Profiling & Reference-Free QA** | **Unsupervised Property-Graph Profiling, Conciseness, `RIDE` Recovery, `ABECTO` Diffing & 7-Subtype Completeness** | `episteme-eval`, `episteme-contracts` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-130**](ISSUE-130-neuro-symbolic-cascade-world-model-and-lean4-evaluators.md) | **Neuro-Symbolic Evaluators** | **Conformal Cascade Coverage, Opt-In Lean 4 Verification & World-Model Evaluators ([Suite 12](../12-neuro-symbolic-world-models-and-lean/index.md))** | `episteme-eval`, `episteme-contracts`, `episteme-formal`, `episteme-worldmodel` | Horizon 2 | High | `Open` |
| [**ISSUE-134**](ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) | **Schema-Agnostic Graph-QA** | **Schema-Agnostic Downstream Graph-QA & Multi-Hop Reasoning Lift (`ContextRetriever` x4 & RAG Triad)** | `episteme-contracts`, `episteme-eval` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-131**](ISSUE-131-controlled-baselines-stage-ablation-and-end-to-end-robustness.md) | **Baselines & Ablations** | **Same-Backbone Controlled Baselines, `run_from_stage()` Ablation Engine & Pre-Stage-1 Input Robustness** | `episteme-eval[pipeline]`, `episteme-pipeline` | Horizon 1 & 2 | High | `Open` |
| [**ISSUE-132**](ISSUE-132-statistical-rigor-bilingual-benchmarks-and-performance-profiling.md) | **Stats, Corpora & Perf** | **Paired Bootstrap CIs, Krippendorff's $\alpha$, Unabridged DE/EN Benchmarks & Asymptotic Performance Suite** | `episteme-eval`, `datasets/`, `docs/research/` | Horizon 1 & 2 | High | `Open` |

---

## 4. Relationship to Prior & Deferred Suites (`07`, `09`, `16`)

- **Supersedes `07-evaluation-harness/` (`ISSUE-018`–`ISSUE-021`, `ISSUE-024`):** Replaces those early `episteme-pipeline`-coupled drafts under `[NO LEGACY]`.
- **Defers Studio Architectural Changes to [Suite 16 (`16-episteme-studio-deferred/`)](../16-episteme-studio-deferred/index.md):** [`ISSUE-133`](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) and Studio workbench enhancements (`09-evaluation-workbench/`) wait until backend evaluation contracts and Studio's own architecture stabilize.
