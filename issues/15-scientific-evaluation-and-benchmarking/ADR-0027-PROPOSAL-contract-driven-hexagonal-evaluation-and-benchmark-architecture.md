
# [ADR-0027 Proposal] Contract-Driven Hexagonal Evaluation Architecture, SRP Role Views & Standalone `episteme-eval` Package

- **Status:** Proposed
- **Date:** 2026-12-01
- **Extends:** [ADR-0011](../../docs/adr/0011-declarative-graph-metrics-and-qbaf-semantics.md) (Declarative Graph Metrics & QBAF), [ADR-0014](../../docs/adr/0014-deterministic-identity-diffing-and-progression-workbench.md) (Deterministic Identity Diffing), [ADR-0018](../../docs/adr/0018-decision-engine-architecture-and-contracts.md) (Decision Engine & Conformal Cascades), [ADR-0021](../../docs/adr/0021-incremental-corpus-evolution-and-persistent-hitl-constraint-ledger.md) (Curation Ledgers), [ADR-0026](../../docs/adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md) (Contract-First Workspace & Modular Runtime)
- **Coordinates With:** [ADR-0025 Proposal](../12-neuro-symbolic-world-models-and-lean/ADR-0025-PROPOSAL-epistemic-commit-cascade-and-world-models.md) (Opt-In Lean 4 & World Models), [ISSUE-121](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) (Monorepo CI/CD Leaf Isolation)
- **Companion Specifications:** [Suite Index](index.md) | [Component Interactivity](COMPONENT-INTERACTIVITY.md) | [Execution Plan](EXECUTION-PLAN.md) | [ISSUE-127](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md)–[ISSUE-133](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md)

---

## Context

Following the Suite 13 refactoring ([ADR-0026](../../docs/adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md)), Episteme's core runtime cleanly separates pure contracts (`episteme-contracts`), standalone formal graph math (`epistemetrics`), 8-stage + post-forward execution (`episteme-pipeline`), and the workbench API (`episteme-studio`), preparing plugin slots for Suite 12 (`episteme-formal`, `episteme-worldmodel`).

An architectural and methodological audit of `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` and `packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py` revealed six structural and scientific defects blocking publication-grade benchmarking:

1. **Inverted Package Ownership & Broken Studio Read-Plane Isolation:**
   - Pure evaluation schemas (`EvaluationReport`, `EvaluationResult`, `RunComparison`, `EvaluationRubric`) live inside `episteme_pipeline/evaluation/`, forcing [`evaluation_service.py`](../../packages/episteme-studio/src/episteme_studio/services/evaluation_service.py#L18) and the 3,671-line [`evaluation_adapter.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py#L31-L52) to import `episteme_pipeline.*` unconditionally at module import time. Deploying `episteme-studio` without the optional `[worker]` extra crashes read-only `/api/evaluation/*` endpoints with `ModuleNotFoundError`.
   - Opt-in plugins (`episteme-formal`, `episteme-worldmodel`) depend exclusively on `episteme-contracts` and cannot implement or register domain evaluators while evaluation protocols reside inside `episteme-pipeline`.
2. **Untyped `Any` Signatures & Disconnected Runtime Hydration:**
   - `EvaluationHarness.evaluate_in_memory(predicted: Any, gold: Any)` ([`harness.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L140-L151)) and `EvaluationStrategy.evaluate(predicted: Any, gold: Any)` ([`strategies.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L60-L66)) rely on cascading `isinstance` dispatch and string-heuristic auto-inference (`StrategyRegistry.infer`).
   - In [`harness.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L348-L373), `evaluate_manifest(build_graph=True)` inspects `exec_result.artifacts` on `ExecutionResult(manifest, report)` (which has no `.artifacts` attribute) and falls back to `self.graph_store` while [`evaluation/pipelines.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/pipelines.py#L165-L170) writes to a separate private `InMemoryGraphStore()`—silently evaluating an empty `ArtifactCollection(artifacts=[])`.
   - `evaluation/pipelines.py` bypasses `Pipeline.builder(...)`, omits Stage 7 (`cross_doc_fusion`) and `DecisionEngine`, and ignores `RunManifest` lineage and telemetry (`token_cost` is hardcoded to `0.0`).
3. **Conflated Graph Alignment & Metric Calculation:**
   - Because node/edge correspondence is not separated into a reusable first-class artifact, `GraphBERTScoreEvaluator` ([`gm_gbs.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/gm_gbs.py#L68-L92)) embeds *only* edge predicate strings (ignoring subject/object entities) with greedy many-to-one matching, `CalibrationScorer` ([`calibration.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/calibration.py#L190-L218)) compares raw runtime IDs against benchmark IDs (scoring valid pipeline extractions as false positives), and `ExtrinsicRetrievalEvaluator` ([`retrieval.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/retrieval.py#L20-L56)) defaults to MD5 token hashes without mapping runtime `TheoryAtom` IDs to gold targets.
4. **Tautological Robustness & Regex Stubs Named as LLM Baselines:**
   - `NoiseRobustnessStrategy` ([`strategies.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L1087-L1123)) mutates *already-extracted predictions* (and returns `ArtifactCollection` unmodified, yielding `RDF = 0.0` by construction) rather than perturbing source documents prior to Stage 1.
   - `BaselineZeroShotLLM` ([`zero_shot.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/baselines/zero_shot.py#L34-L78)) runs 11 Newtonian regexes with hardcoded gold IDs rather than calling a `StructuredLLM`, and `harness.py` aliases `poset_f1` and `relation_f1` to `"f1"` for apples-to-oranges comparison.
5. **Missing Statistical Inference, Performance Profiling & Suite 12 Coverage:**
   - Pairwise comparisons lack paired bootstrap confidence intervals (Efron & Tibshirani, 1993), randomization $p$-values (Yeh, 2000), and Krippendorff's $\alpha$ (Krippendorff, 2011).
   - No empirical latency/memory scaling suite verifies the asymptotic bounds in [`docs/architecture/runtime_analysis.md`](../../docs/architecture/runtime_analysis.md), and no evaluation contracts exist yet for Suite 12's Lean 4 verification or conformal/world-model cascades.

---

## Decision

We adopt a **five-part Hexagonal Evaluation & Benchmarking Architecture** with direct cutover (`AGENTS.md` §2 `[NO LEGACY]`):

### 1. Two-Tier Package Stratification: Pure Contracts in `episteme-contracts` + Sovereign Engine in `packages/episteme-eval/`
- **Pure Schemas & Narrow Scope Protocols (`packages/episteme-contracts/`):**
  Add `episteme_contracts/evaluation.py` and `episteme_contracts/protocols/evaluation.py` (stdlib + `pydantic>=2.0` only) owning:
  - Immutable report, metric, confidence-interval, provenance-binding, cost/latency, rubric/judgment, and comparison contracts (`EvaluationReport`, `EvaluationSliceResult`, `MetricValue`, `ConfidenceInterval`, `ProvenanceBinding`, `CostLatencyProfile`, `RunComparison`, `EvaluationRubric`, `EvaluationJudgment`).
  - First-class **`GraphAlignment`** schemas (`NodeAlignment`, `EdgeAlignment`, `AlignmentStatus`) decoupling graph correspondence from downstream metric computation and Studio visualization.
  - Typed, variance-correct `Evaluator[ViewT_contra, RefT_contra]`, `UnsupervisedEvaluator[ViewT_contra]`, `GraphAligner[ViewT_contra, RefT_contra]`, and seven narrow read-only SRP role-view protocols (`GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, `RetrievalView`, `TemporalTrajectoryView`).
- **Standalone Evaluation & Benchmarking Package (`packages/episteme-eval/`):**
  Extract all scorers, aligners, benchmark dataset adapters, statistical comparators, ablation/perturbation runners, and performance benchmarks out of `episteme-pipeline` into `packages/episteme-eval/src/episteme_eval/`:
  - Core dependencies: `episteme-contracts`, `epistemetrics[contracts]`, `networkx`, `numpy`, `scipy` (for exact Hungarian matching `linear_sum_assignment` and statistical bootstrap/permutation tests), `pyyaml`. **Zero mandatory LLM, Neo4j, or LlamaIndex dependencies**—allowing offline scoring of any run directory or external competitor JSON-LD/JSON output in milliseconds.
  - Explicit optional extras:
    - `episteme-eval[pipeline] = ["episteme-pipeline"]` (live pipeline execution, `PipelineBuilder` factories, `run_from_stage` ablation orchestrator, end-to-end input perturbation runner, and same-backbone LLM/RAG baselines),
    - `episteme-eval[formal] = ["episteme-formal"]` (Suite 12 Lean 4 / Pantograph verification benchmarks),
    - `episteme-eval[worldmodel] = ["episteme-worldmodel"]` (Suite 12 World-Model / `TransitionGraphIR` benchmarks),
    - `episteme-eval[perf] = ["pytest-benchmark>=5.0"]` (empirical asymptotic scaling & memory profiling).
  - Delete `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` and remove the `[eval]` extra (`mteb`, `ogb`, `pyvis`, `ipykernel`) from `episteme-pipeline/pyproject.toml`.

### 2. Seven Narrow, Read-Only SRP Role Views & Port-Injected `RunSnapshotLoader`
Evaluators never accept `Any`, file paths, or mutable `ProcessingGraph` handles, and never call `getattr`/`hasattr`. Instead, a single port-injected adapter (`RunSnapshotLoader(manifest_reader=..., artifact_reader=...)` in `episteme_eval/hydration/`) hydrates an immutable **`RunSnapshot`** from `RunManifestReader` + `ArtifactReader` (with concrete JSON store defaults instantiated strictly at the outer composition root `EvaluationSuiteBuilder.from_json_dirs(...)`), in-memory `(ExecutionResult, ArtifactCollection)`, or an external JSON/JSON-LD prediction, exposing seven canonical read-only SRP role views:

1. **`GroundingView` (L1 $\leftrightarrow$ L2/L3):** Documents, chunks, character offsets, 2D bounding boxes, table/formula anchors, and chunk-boundary metadata.
2. **`KnowledgeGraphView` (L2 Property Graph):** Canonicalized `L2Entity` nodes (post-Stage 4 $\pi_{L2}$), `EntityConception` senses, `L2Triple`s (`local`, `global`, `all`), and consolidation equivalence classes.
3. **`ArgumentGraphView` (L3 Bipolar Hypergraph):** Canonicalized `TheoryAtom`s (post-Stage 7 $\pi_{L3}$), `TheoryRelation`s, reified multi-premise `TheoryInference` hyperedges, `IntensionalMode`, and `perspective` partitions.
4. **`TheoryNetView` (L3/L4 Metatheory & Equilibrium):** `TheoryNet`, `epistemetrics.TheoryGraph` (via `epistemetrics.adapters.contracts`), `TheorySubgraphQuery`, D-QBAF $\tau^*$ equilibria, and `TheoreticalEnrichment` ($TS_{\text{local}}, TS_{\text{edge}}$).
5. **`CascadeView` (Conformal System-1/2 & Suite 12 Neuro-Symbolic):** Stage/Mondrian-stratum conformal prediction sets $C(X)$, `DecisionEngine` fast-exit/audit telemetry, sidecar `VerificationVerdictArtifact`s, `FormalSignatureLedger`, and `OperationalizedScenarioArtifact` (`TransitionGraphIR`).
6. **`RetrievalView` (Extrinsic IR & Graph-QA):** `GraphReader` (`ArtifactSubgraphReader` backed by the run's actual `EmbeddingModel`, or `Neo4jGraphReader`) and `ContextRetriever` adapters.
7. **`TemporalTrajectoryView` (Diachronic Evolution & Cost/Perf):** Ordered multi-epoch `TheoryNetView` snapshots and `CostLatencyProfile` harvested from `RunManifest`.

### 3. Explicit Algebraic Pipeline: `Hydrate -> Align -> Score -> Infer -> Certify`
Every reference-based evaluation executes as a pure, cacheable functional pipeline:
$$\text{Hydrate}(\text{Run}) \xrightarrow{\text{View}} \text{Align}(\text{View}, \text{Gold}) \xrightarrow{\mathcal{A}} \text{Score}(\text{View}, \text{Gold}, \mathcal{A}) \xrightarrow{\text{Slices}} \text{BootstrapCI}(\text{Runs}) \longrightarrow \text{EvaluationReport}$$
- **1-to-1 Bipartite `GraphAlignment` ($\mathcal{A}$):** Computed once via Kuhn-Munkres Hungarian assignment (`scipy.optimize.linear_sum_assignment`; Kuhn, 1955) over entity-contextualized triple embeddings or structuralist model-component similarities, honoring human `EpistemicCurationLedger` overrides. Cached on disk by `stable_fingerprint((view_output_fp, gold_fp, aligner.fingerprint()))`.
- **Alignment-Backed Downstream Scoring:** `ContextualTripleBERTScorer`, `GraphEditRateScorer`, `CalibrationEvaluator`, and `SubgraphRetrievalEvaluator` consume $\mathcal{A}$ directly, eliminating raw runtime-ID false negatives and `DenseChunkRAGBaseline` anchor-metadata asymmetries.

### 4. Mandatory System Hooks, Provenance Binding & Controlled Experimentation
- **`Fingerprintable` Evaluators & Decorator Observability:** Every `GraphAligner` and `Evaluator` binds all collaborators in `__init__`, implements `Fingerprintable.fingerprint()`, and is wrapped at `EvaluationSuiteBuilder` via `ensure_observable_evaluator()` (`design_patterns_and_standards.md` §3.3) to emit `EvaluationStarted`, `AlignmentCompleted`, `EvaluatorSliceCompleted`, and `EvaluationCompleted` events, log structured timings, cache expensive alignments, and link scores to Langfuse `run_id` traces.
- **Strict Provenance & Cost Binding:** `EvaluationReport.provenance` embeds the evaluated `RunManifest` fingerprints (`input_fingerprint`, `config_fingerprint`, `method_fingerprints`, `prompts_fingerprints`, `evaluator_fingerprints`, `code_version`) and real token/USD/wall-clock/memory metrics (`CostLatencyProfile`). Unlinked reports are marked `authoritative = False`.
- **Honest Same-Backbone Baselines, `run_from_stage` Ablations & Pre-Stage-1 Perturbations:**
  - Separate Tier-0 heuristic floors (`HeuristicRegexBaseline`, `LexicalBM25Baseline`) from Tier-1 controlled baselines (`SinglePassStructuredLLMBaseline`, `FlatLLMOpenIEBaseline`, `DenseChunkRAGBaseline`) injected with the **exact same `ModelPorts`**.
  - Execute stage ablations through `PipelineBuilder` + `pipeline.run_from_stage(stage_key)` so upstream stages reuse identical content-addressed artifacts.
  - Perturb raw `L1Document`/`L1Chunk` text *before* Stage 1 for `EndToEndRobustnessRunner`, and evaluate STNB in both **Oracle-Span Mode** and **Full-Document Haystack Mode**.

### 5. Statistical & Bilingual Scientific Rigor
- Every comparative report (`StatisticalComparisonEngine`) computes paired bootstrap 95% confidence intervals ($B = 10{,}000$; Efron & Tibshirani, 1993), paired approximate randomization $p$-values (Yeh, 2000) with Holm-Bonferroni correction across metric families, and multi-seed ($k \ge 3$) mean $\pm$ SD summaries.
- Human review rubrics compute nominal, interval, and character-span unitizing Krippendorff's $\alpha$ (Krippendorff, 2011).
- Suite 12 neuro-symbolic cascades are evaluated on **uncensored 100%-audited holdout splits** (running Mode 2 + scholar audit on every item regardless of Mode-1 fast-exit) alongside IPW diagnostics.

---

## Alternatives Considered

1. **Keep `evaluation/` Inside `episteme-pipeline` and Only Patch Individual Scorer Bugs:**
   - *Rejected:* Leaves `episteme-pipeline` bloated with benchmark datasets and `scipy`/eval dependencies, prevents `episteme-formal` and `episteme-worldmodel` from implementing evaluator plugins without circular dependencies, and keeps `episteme-studio` read endpoints coupled to `episteme-pipeline`.
2. **Place Scorers Inside `epistemetrics` Instead of Creating `packages/episteme-eval/`:**
   - *Rejected:* `epistemetrics` is a pure mathematical theory-graph and D-QBAF solver library (`networkx`, `numpy`, `pydantic`) guarded by [`ISSUE-121`](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) leaf-package isolation. Embedding dataset loaders (SciERC, Peldszus & Stede XML, STNB JSON-LD), embedding-based GM-GBS aligners, `PipelineBuilder` ablation runners, and LLM baselines into `epistemetrics` would violate its single responsibility and leaf purity.
3. **Keep `evaluate(predicted: Any, gold: Any)` with Improved Runtime Type Inference:**
   - *Rejected:* Violates `AGENTS.md` §2 and `design_patterns_and_standards.md` §5 (explicit narrow protocols over ad-hoc `isinstance`/duck-typing dispatch) and hides scope mismatches (such as evaluating uncanonicalized L2 triples instead of Stage-4 canonicalized triples, or comparing `poset_f1` against `relation_f1`) until runtime.

---

## Consequences

### Positive
- **100% Acyclic Workspace DAG:** `episteme-studio` read endpoints inspect reports, leaderboards, calibration diagrams, and canvas `GraphAlignment` overlays using only `episteme-contracts` + `epistemetrics`.
- **Standalone External Benchmarkability:** External researchers can install `episteme-eval` without LLM/DB stacks to score arbitrary JSON/JSON-LD Knowledge Graph or Theory-Net predictions with identical Hungarian GM-GBS, Bourbaki subsumption, calibration, and bootstrap significance tests.
- **Publication-Grade Validity:** Eliminates silent empty-graph runs, raw-ID calibration corruption, edge-only greedy matching, oracle-only chunking leakage, and zero-LLM baseline comparisons ahead of Suite 12's Stage-0 validation spike.

### Negative / Trade-offs
- Adds a fifth core workspace package (`packages/episteme-eval/`), requiring `Dockerfile`, root `pyproject.toml`, `zensical.toml`, and `ISSUE-121` CI path filters to include `packages/episteme-eval/`.
- **Negative / Trade-offs & Schema Alignment:** Computing exact Hungarian assignment (`scipy.optimize.linear_sum_assignment`) costs $O(\max(|E_{\text{pred}}|, |E_{\text{ref}}|)^3)$ worst-case on dense similarity matrices; mitigated by blocking candidate matches by entity-neighborhood / cosine threshold sparsity and caching `GraphAlignment` artifacts by fingerprint.

---

## References

- Balzer, W., Moulines, C. U., & Sneed, J. D. (1987). *An Architectonic for Science: The Structuralist Program*. D. Reidel.
- Bourigault, C., et al. (2026). *Faithfulness and Degeneracy in LLM Autoformalization*. (Referenced in Suite 12 `ADR-0025`).
- Efron, B., & Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall/CRC.
- Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On Calibration of Modern Neural Networks. *ICML*, 1321–1330.
- Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability. *Annenberg School for Communication Departmental Papers*.
- Kuhn, H. W. (1955). The Hungarian Method for the Assignment Problem. *Naval Research Logistics Quarterly*, 2(1–2), 83–97.
- Luan, Y., He, L., Ostendorf, M., & Hajishirzi, H. (2018). Multi-Task Identification of Entities, Relations, and Coreference for Scientific Knowledge Graph Construction. *EMNLP*, 3219–3232.
- Peldszus, A., & Stede, M. (2015). Joint Prediction in MST-Style Discourse Parsing for Argumentation Mining. *EMNLP*, 938–948.
- Vovk, V., Gammerman, A., & Shafer, G. (2005). *Algorithmic Learning in a Random World*. Springer.
- Yeh, A. (2000). More Accurate Tests for the Statistical Significance of Result Differences. *COLING*, 947–953.
