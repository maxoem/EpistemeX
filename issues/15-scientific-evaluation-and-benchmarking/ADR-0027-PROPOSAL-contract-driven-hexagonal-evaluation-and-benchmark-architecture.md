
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
   - Furthermore, artifact payload schemas (`DocumentArtifact`, `CanonicalizationArtifact`, `FusionDecisionArtifact`) and canonicalization/fusion projection (`EpistemicStateView`) currently reside inside `episteme-pipeline` rather than `episteme-contracts`, and `CompositeObserver.get_observer_telemetry()` records only `events_delivered`/`observer_errors` without token counts or USD telemetry.
   - Opt-in plugins (`episteme-formal`, `episteme-worldmodel`) depend exclusively on `episteme-contracts` and cannot implement or register domain evaluators while evaluation protocols reside inside `episteme-pipeline`.
2. **Untyped `Any` Signatures & Disconnected Runtime Hydration:**
   - `EvaluationHarness.evaluate_in_memory(predicted: Any, gold: Any)` ([`harness.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L140-L151)) and `EvaluationStrategy.evaluate(predicted: Any, gold: Any)` ([`strategies.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L60-L66)) rely on cascading `isinstance` dispatch and string-heuristic auto-inference (`StrategyRegistry.infer`).
   - In [`harness.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L348-L373), `evaluate_manifest(build_graph=True)` inspects `exec_result.artifacts` on `ExecutionResult(manifest, report)` (which has no `.artifacts` attribute) and falls back to `self.graph_store` while [`evaluation/pipelines.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/pipelines.py#L165-L170) writes to a separate private `InMemoryGraphStore()`—silently evaluating an empty `ArtifactCollection(artifacts=[])`.
   - `evaluation/pipelines.py` bypasses `Pipeline.builder(...)`, omits Stage 7 (`cross_doc_fusion`) and `DecisionEngine`, and ignores `RunManifest` lineage and telemetry (`token_cost` is hardcoded to `0.0`).
3. **Conflated Graph Alignment, Mislabeled "GM-GBS", & Metric Calculation:**
   - Because node/edge correspondence is not separated into a reusable first-class artifact, `GraphBERTScoreEvaluator` ([`gm_gbs.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/gm_gbs.py#L68-L92)) embeds *only* edge predicate strings (ignoring subject/object entities) with greedy many-to-one matching and mislabels bi-encoder cosine matching at an uncalibrated `0.95` threshold as "GM-GBS" (whereas Saha et al., 2021, Han et al., 2023, and Ghanem & Cruz, 2025 define G-BS as token-level BERTScore and GM-GBS as the graph-level fraction $> 0.95$). Meanwhile `oep.py` returns `hallucination_rate = 0.0` on empty predicted graphs (`|E_pred| == 0`).
   - `CalibrationScorer` ([`calibration.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/calibration.py#L190-L218)) compares raw runtime IDs against benchmark IDs (scoring valid pipeline extractions as false positives), and `ExtrinsicRetrievalEvaluator` ([`retrieval.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/retrieval.py#L20-L56)) defaults to MD5 token hashes without mapping runtime `TheoryAtom` IDs to gold targets.
4. **Tautological Robustness & Regex Stubs Named as LLM Baselines:**
   - `NoiseRobustnessStrategy` ([`strategies.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L1087-L1123)) mutates *already-extracted predictions* (and returns `ArtifactCollection` unmodified, yielding `RDF = 0.0` by construction) rather than perturbing source documents prior to Stage 1.
   - `BaselineZeroShotLLM` ([`zero_shot.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/baselines/zero_shot.py#L34-L78)) runs 11 Newtonian regexes with hardcoded gold IDs rather than calling a `StructuredLLM`, and `harness.py` aliases `poset_f1` and `relation_f1` to `"f1"` for apples-to-oranges comparison.
5. **Missing Statistical Inference, Performance Profiling & Suite 12 Coverage:**
   - Pairwise comparisons lack paired bootstrap confidence intervals (Efron & Tibshirani, 1993), randomization $p$-values (Yeh, 2000), and Krippendorff's $\alpha$ (Krippendorff, 2011).
   - No empirical latency/memory scaling suite verifies the asymptotic bounds in [`docs/architecture/runtime_analysis.md`](../../docs/architecture/runtime_analysis.md), and no evaluation contracts exist yet for Suite 12's Lean 4 verification or conformal/world-model cascades.

---

## Decision

We adopt a **five-part Hexagonal Evaluation & Benchmarking Architecture** with direct cutover (`AGENTS.md` §2 `[NO LEGACY]`):

### 1. Two-Tier Package Stratification: Pure Contracts & Read-Model DTOs in `episteme-contracts` + Sovereign Engine in `packages/episteme-eval/`
- **Pure Schemas, Read-Only Artifact Projection & Narrow Scope Protocols (`packages/episteme-contracts/`):**
  Add `episteme_contracts/evaluation.py`, `episteme_contracts/protocols/evaluation.py`, `episteme_contracts/artifact_payloads.py`, `episteme_contracts/artifact_projection.py`, and `RunUsageSummary` in `episteme_contracts/runs.py` (stdlib + `pydantic>=2.0` only) owning:
  - Immutable report, metric, confidence-interval (with `low_power: bool`), provenance-binding, cost/latency, rubric/judgment, and comparison contracts (`EvaluationReport`, `EvaluationSliceResult`, `MetricValue`, `ConfidenceInterval`, `ProvenanceBinding`, `CostLatencyProfile`, `RunUsageSummary`, `RunComparison`, `EvaluationRubric`, `EvaluationJudgment`).
  - Pure read-only artifact payload DTOs (`DocumentPayload`..`EpistemicDeficitPayload` with zero Neo4j/projection methods, composed/subclassed by polymorphic `*Artifact` classes in `episteme-pipeline`) and pure stateless `ReadOnlyArtifactCollection` + `ArtifactStateProjector` (resolving Stage-4 $\pi_{L2}$ canonicalization and Stage-7 $\pi_{L3}$ fusion as a single source of truth shared by `episteme-pipeline`, `episteme-eval`, and `episteme-studio`), keeping concrete disk JSON readers (`JsonRunManifestReader`, `JsonArtifactReader`) strictly out of `episteme-contracts` and inside `episteme-eval/hydration/`.
  - First-class higher-order **`GraphAlignment`** schemas (`NodeAlignment`, `EdgeAlignment` with `pred_premise_ids`, `pred_target_id`, `target_kind: Literal["node", "edge"]`, `AlignmentStatus`) decoupling graph correspondence from downstream metric computation and Studio visualization.
  - Typed, variance-correct `Evaluator[ViewT_contra, RefT_contra]`, `UnsupervisedEvaluator[ViewT_contra]`, `GraphAligner[ViewT_contra, RefT_contra]`, 3-class `NLIVerifier`, `ContextRetriever`, and seven narrow read-only SRP role-view protocols (`GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, `RetrievalView`, `TemporalTrajectoryView`).
- **Standalone Evaluation & Benchmarking Package (`packages/episteme-eval/`):**
  Extract all scorers, aligners, disk hydration adapters, benchmark dataset adapters, statistical comparators, ablation/perturbation/incremental runners, and performance benchmarks out of `episteme-pipeline` into `packages/episteme-eval/src/episteme_eval/`:
  - Core dependencies: `episteme-contracts`, `epistemetrics[contracts]`, `networkx`, `numpy`, `scipy` (for exact Hungarian matching `linear_sum_assignment` and statistical bootstrap/permutation tests), `pyyaml`, `tiktoken` (for strict `ContextRetriever` token-budget parity). **Zero mandatory `episteme-pipeline`, LLM, Neo4j, or LlamaIndex dependencies**—allowing offline scoring of any persisted run directory or external competitor JSON-LD/JSON output in milliseconds.
  - Explicit optional extras:
    - `episteme-eval[pipeline] = ["episteme-pipeline"]` (live pipeline execution, `PipelineBuilder` factories, `run_from_stage` ablation orchestrator, incremental ingestion & end-to-end input perturbation runners, and same-backbone LLM/RAG baselines),
    - `episteme-eval[nli] = ["transformers>=4.46", "torch>=2.5"]` (frozen external 3-class `NLIVerifier` backend for `core_only_owa` grounding sieves and Graph-QA entailment/groundedness),
    - `episteme-eval[bertscore] = ["bert-score>=0.3.13"]` (optional exact ExplaGraphs / PiVe / Ghanem & Cruz token-level `G-BS` and `GM-GBS` comparison),
    - `episteme-eval[formal] = ["episteme-formal"]` *(Phase B / Horizon 2 — Suite 12 Lean 4 / Pantograph benchmarks)*,
    - `episteme-eval[worldmodel] = ["episteme-worldmodel"]` *(Phase B / Horizon 2 — Suite 12 World-Model / `TransitionGraphIR` benchmarks)*,
    - `episteme-eval[perf] = ["pytest-benchmark>=5.0"]` (empirical asymptotic scaling & memory profiling),
    - `episteme-eval[measurements] = ["pint>=0.24"]` *(Phase B — `LiteralMeasurementEvaluator`)*.
  - Delete `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` and remove the `[eval]` extra (`mteb`, `ogb`, `pyvis`, `ipykernel`) from `episteme-pipeline/pyproject.toml`.

### 2. Seven Narrow, Read-Only SRP Role Views & Port-Injected `RunSnapshotLoader`
Evaluators never accept `Any`, file paths, or mutable `ProcessingGraph` handles, and never call `getattr`/`hasattr`. Instead, a single port-injected adapter (`RunSnapshotLoader(manifest_reader=..., artifact_reader=...)` in `episteme_eval/hydration/`) hydrates an immutable **`RunSnapshot`** from `RunManifestReader` + `ArtifactReader` using `episteme-contracts`'s pure `ArtifactStateProjector` (with `episteme-eval/hydration/`'s stdlib `JsonRunManifestReader` / `JsonArtifactReader` instantiated strictly at the outer composition root `EvaluationSuiteBuilder.from_json_dirs(...)`, zero `episteme-pipeline` import), in-memory `(ExecutionResult, ArtifactCollection)`, or an external JSON/JSON-LD prediction, exposing seven canonical read-only SRP role views:

1. **`GroundingView` (L1 $\leftrightarrow$ L2/L3):** Documents, chunks, character offsets, 2D bounding boxes, table/formula anchors, and chunk-boundary metadata.
2. **`KnowledgeGraphView` (L2 Property Graph):** Canonicalized `L2Entity` nodes (post-Stage 4 $\pi_{L2}$), `EntityConception` senses, `L2Triple`s (`local`, `global`, `all`), and consolidation equivalence classes.
3. **`ArgumentGraphView` (L3 Bipolar Hypergraph):** Canonicalized `TheoryAtom`s (post-Stage 7 $\pi_{L3}$), `TheoryRelation`s, reified multi-premise `TheoryInference` hyperedges, `IntensionalMode`, and `perspective` partitions.
4. **`TheoryNetView` (L3/L4 Metatheory & Equilibrium):** `TheoryNet`, `epistemetrics.TheoryGraph` (via `epistemetrics.adapters.contracts`), `TheorySubgraphQuery`, D-QBAF $\tau^*$ equilibria, and `TheoreticalEnrichment` ($TS_{\text{local}}, TS_{\text{edge}}$).
5. **`CascadeView` (Conformal System-1/2 & Suite 12 Neuro-Symbolic):** Stage/Mondrian-stratum conformal prediction sets $C(X)$, `DecisionEngine` fast-exit/audit telemetry, and optional Phase B Suite 12 sidecars (`VerificationVerdictArtifact`, `FormalSignatureLedger`, `OperationalizedScenarioArtifact` / `TransitionGraphIR`).
6. **`RetrievalView` (Extrinsic IR & Graph-QA):** `GraphReader` (`InMemoryEmbeddingGraphReader` in core over hydrated entities/atoms with an injected `EmbeddingModel`, or `ArtifactSubgraphReader` / `Neo4jGraphReader` when `[pipeline]`/`[neo4j]` are active) and `ContextRetriever` adapters.
7. **`TemporalTrajectoryView` (Diachronic Evolution & Cost/Perf):** Ordered multi-epoch `TheoryNetView` snapshots and `CostLatencyProfile` harvested from `RunManifest.usage_summary` + `phase_records`.

### 3. Explicit Algebraic Pipeline, Honest Metrics & Anti-Circularity
Every reference-based evaluation executes as a pure, cacheable functional pipeline:
$$\text{Hydrate}(\text{Run}) \xrightarrow{\text{View}} \text{Align}(\text{View}, \text{Gold}) \xrightarrow{\mathcal{A}} \text{Score}(\text{View}, \text{Gold}, \mathcal{A}) \xrightarrow{\text{Slices}} \text{ClusterBootstrapCI}(\text{Runs}) \longrightarrow \text{EvaluationReport}$$
- **Dual-Mode 3-Pass 1-to-1 Bipartite `GraphAlignment` ($\mathcal{A}$):** Computed once via Kuhn-Munkres Hungarian assignment (`scipy.optimize.linear_sum_assignment`; Kuhn, 1955) maximizing threshold-shifted surplus weights $W_{ij} = \max(0, S_{ij} - \tau_{\min})$ across three hierarchical passes ($\pi_V$ nodes $\to$ $\pi_E$ first-order edges/hyperedges $\to$ $\pi_{E^{(2)}}$ higher-order `UNDERCUTS`/`BACKS`), honoring human `EpistemicCurationLedger` overrides and cached on disk by `stable_fingerprint((view_output_fp, gold_fp, aligner.fingerprint()))`. Emits **both** (a) *Graph-Consistent Edge Alignment* ($\pi_V$/$\pi_E$-gated) and (b) *Standalone Contextualized Triple Alignment* (direct 1-to-1 matching over verbalized `(premises, r, target)` tuples), deduplicating *only* schema-declared symmetric/inverse pairs while surfacing `directionality_inversion_rate` on reversed asymmetric edges. `GraphAlignment` and `SPLIT_PARTITION` (plus implicit-enthymeme 2-hop equivalence) are **100% deterministic and non-LLM** (`TextAnchor` span containment + optional frozen external `NLIVerifier`).
- **Exact-Match Anchors, Calibrated `SemanticTripleAlignScorer`, Structural Health & OEP Rejection:**
  - `StrictExactTripleEvaluator` (`T-F1`, `G-F1`, strict span NER/RE $F_1$ under closed `SchemaConfig`) and deterministic `TokenOverlapTripleScorer` (full + $\ge 50\%$ overlap) anchor every benchmark alongside `SemanticTripleAlignScorer` (continuous similarity-weighted Soft $F_1$ + topic-disjoint ROC-AUC-calibrated thresholded $F_1$, retiring uncalibrated `0.95` bi-encoder `"GM-GBS"`; true token-level `G-BS`/`GM-GBS` lives in optional `LiteratureGBSEvaluator` under `[bertscore]`).
  - Phase A includes lightweight `GraphHealthCheck` (`connected_components`, `largest_component_ratio`, `isolated_node_rate`, `self_loop_rate`, `distinct_predicate_count`, `generic_relation_rate`, and `S_used` reachability), `SchemaDefaultCollapseCheck`, ASPIC+ attack decomposition (`Undermining`/`Rebuttal`/`Undercutting`), and aligned `D-QBAF` $\tau^*$ equilibrium concordance.
  - `GraphEditRateScorer` rejects Ghanem & Cruz (2025)'s `Hall_Rate = h/n` mixed-denominator formula and $O(n!)$ exact-string NetworkX OEP, reports mandatory `empty_prediction_rate`, `schema_parse_failure_rate`, and `directionality_inversion_rate` next to `SER`/`OR`, and forbids using the evaluated pipeline's `DecisionEngine` inside the `core_only_owa` Stage-A grounding sieve (requiring deterministic substring verification + an external frozen `NLIVerifier` or strictly cross-family verifier).
- **Alignment-Backed Downstream Scoring & Conditioned Coverage Guards:** `SemanticTripleAlignScorer`, `StrictExactTripleEvaluator`, `GraphEditRateScorer`, `CalibrationEvaluator`, `ClassificationConfusionEvaluator` (mandating `aligned_recall_coverage` + $(K+2) \times (K+2)$ `OMITTED`/`SPURIOUS` margins), and `SubgraphRetrievalEvaluator` (using span containment recall rather than raw IoU for chunk baselines) consume $\mathcal{A}$ directly, eliminating raw runtime-ID false negatives and granularity/selection biases.

### 4. Mandatory System Hooks, Provenance Binding & Controlled Experimentation
- **Always-On Telemetry Producer (`UsageTelemetryObserver`):** `episteme-pipeline` registers `UsageTelemetryObserver` by default in `PipelineBuilder` to persist `RunUsageSummary` (`prompt_tokens`, `completion_tokens`, `cached_llm_hits`, per-stage wall-clock latency, model pricing metadata) onto `RunManifest.usage_summary` (remediating `CompositeObserver`'s event-count-only telemetry).
- **`Fingerprintable` Evaluators & Decorator Observability:** Every `GraphAligner` and `Evaluator` binds all collaborators in `__init__`, implements `Fingerprintable.fingerprint()`, and is wrapped at `EvaluationSuiteBuilder` via `ensure_observable_evaluator()` (`design_patterns_and_standards.md` §3.3) to emit `EvaluationStarted`, `AlignmentCompleted`, `EvaluatorSliceCompleted`, and `EvaluationCompleted` events, log structured timings, cache expensive alignments, and link scores to Langfuse `run_id` traces.
- **Strict Provenance & Cost Binding:** `EvaluationReport.provenance` embeds the evaluated `RunManifest` fingerprints (`input_fingerprint`, `config_fingerprint`, `method_fingerprints`, `prompts_fingerprints`, `evaluator_fingerprints`, `code_version`) and real token/USD/wall-clock/memory metrics (`CostLatencyProfile`). Unlinked runs or runs missing `usage_summary` are marked `authoritative = False`.
- **Honest Same-Backbone Baselines, External Baselines, `run_from_stage` Ablations, Incremental & Cross-Schema Transfer & Pre-Stage-1 Perturbations:**
  - Separate Tier-0 heuristic floors (`HeuristicClauseTripleFloor`, `LexicalBM25RetrievalFloor`) from Tier-1 controlled baselines (`SinglePassStructuredLLMBaseline`, `FlatLLMOpenIEBaseline`, `DenseChunkRAGBaseline`) injected with the **exact same `ModelPorts`**, and ingest at least one external published baseline (`KGGen` / `GT2KG`) via `load_from_external_prediction`.
  - Execute stage ablations through `PipelineBuilder` + `pipeline.run_from_stage(stage_key)` (reporting paired Oracle-Upstream vs. End-to-End Compounded scores), test **Incremental Document-Stream vs. Batch Ingestion** stability, and evaluate **Cross-Schema / Out-of-Domain Transfer** (addressing Ghanem & Cruz, 2025's WebNLG→KELM-sub domain-shift collapse) with frozen prompts/thresholds.
  - Perturb raw `L1Document`/`L1Chunk` text *before* Stage 1 for `EndToEndRobustnessRunner`, and evaluate STNB in both **Oracle-Span Mode** and **Full-Document Haystack Mode**.

### 5. Three-Tiered Benchmark Credibility, Cluster Statistics & Phase A / Phase B Boundary
- **Three-Tiered Benchmark Portfolio:**
  1. *Tier 1 — Component-Isolated External Public Benchmarks ($N \ge 100$, closed `SchemaConfig`, exact + soft metrics):* Full **SciERC** test split, **Re-DocRED** (general-domain cross-sentence), **Text2KGBench / KELM-sub** (Stage-2 micro-benchmark + cross-schema transfer), full bilingual **Arg-Microtexts** (DE+EN), **AbstRCT** (biomedical argument graphs), and full **SciFact** dev split (claim verification).
  2. *Tier 2 — End-to-End Schema-Agnostic Graph-QA (`ISSUE-134`):* 5-condition evaluation (including `GoldGraphOrOracleRetriever` $G_{\text{ref}}$ upper bound and Symbolic-to-Reader Consistency $S_{\text{con}}$) over `ClosedBook`-stratified **QASPER** / **MuSiQue** plus **post-cutoff (2025–2026) or entity-anonymized counterfactual splits** for true zero-memorization claims, measuring full L1→L4 lift ($\Delta_{\text{mem}}, \Delta_{\text{RAG}}, \Delta_{\text{L3-L2}}, \Delta_{\text{extract\_loss}}$) despite upstream error propagation.
  3. *Tier 3 — Specialized L4 Unabridged STNB (DE/EN):* Explicitly scoped as a specialized structuralist Theory-Net case-study benchmark (not primary proof of L2/L3 SOTA) using genuinely unabridged primary texts and reporting pre-adjudication nominal $\alpha$ ($\ge 0.80$ / $0.67$–$0.80$ adjudicated) + span $\alpha_U$ as the Human Performance Ceiling (decoupling Phase A code merge from external scholar annotation turnaround).
- **Cluster-Level Statistical Rigor (`StatisticalComparisonEngine`):** Computes **document/query-level cluster block** paired bootstrap 95% confidence intervals ($B = 10{,}000$; Efron & Tibshirani, 1993 — never naive triple-level resampling), paired approximate randomization $p$-values (Yeh, 2000) with Holm-Bonferroni correction across metric families, multi-seed ($k \ge 3$) mean $\pm$ SD summaries, and an explicit **$N < 20$ low-power guardrail** (`low_power = True`, disabling BCa bootstrap).
- **Human Agreement & Uncensored Cascades:** Human review rubrics compute nominal, interval, and character-span unitizing Krippendorff's $\alpha$ (Krippendorff, 2011). Conformal cascades are evaluated on **uncensored 100%-audited holdout splits** alongside IPW diagnostics.
- **Explicit Phase A (Horizon 1 Core Foundation) vs. Phase B (Horizon 2 Deferred Diagnostics):**
  - **Phase A delivers** `WP-1`, `WP-2`, core `WP-3` (plus `GraphHealthCheck`, `SchemaDefaultCollapseCheck`, ASPIC+ stratification, `D-QBAF` $\tau^*$ concordance, and implemented $Z_1$ virtues), `WP-4A` (`ConformalCascadeEvaluator` only), `WP-4B` (5-condition `GraphQAReasoningEvaluator` + $S_{\text{con}}$ without `ISSUE-144` dependency), `WP-5`, and `WP-6` (with synthetic `pytest-benchmark` scaling tracked as a parallel engineering track).
  - *Phase B (Deferred)* holds `ISSUE-147` (`GraphDataProfiler` full Seo et al. suite, `ConcisenessEvaluator`, `CompletenessProfileEvaluator`, `RIDE`, `ABECTO`, `VersionEvolutionEvaluator`), `LiteralMeasurementEvaluator` (`pint`), `ErrorPatternDiagnoser` (Data X-Ray), unimplemented virtues (`ISSUE-138`/`081`/`090`), Suite 12 `FormalVerificationEvaluator` & `EmpiricalWorldModelEvaluator` (`ISSUE-130`), and `ISSUE-144` `ExtensionPartition` / Process-Consistency slices (`ISSUE-134`).

---

## Alternatives Considered

1. **Keep `evaluation/` Inside `episteme-pipeline` and Only Patch Individual Scorer Bugs:**
   - *Rejected:* Leaves `episteme-pipeline` bloated with benchmark datasets and `scipy`/eval dependencies, prevents `episteme-formal` and `episteme-worldmodel` from implementing evaluator plugins without circular dependencies, and keeps `episteme-studio` read endpoints coupled to `episteme-pipeline`.
2. **Place Scorers Inside `epistemetrics` Instead of Creating `packages/episteme-eval/`:**
   - *Rejected:* `epistemetrics` is a pure mathematical theory-graph and D-QBAF solver library (`networkx`, `numpy`, `pydantic`) guarded by [`ISSUE-121`](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) leaf-package isolation. Embedding dataset loaders (SciERC, Peldszus & Stede XML, STNB JSON-LD), embedding-based triple aligners, `PipelineBuilder` ablation runners, and LLM baselines into `epistemetrics` would violate its single responsibility and leaf purity.
3. **Keep `evaluate(predicted: Any, gold: Any)` with Improved Runtime Type Inference:**
   - *Rejected:* Violates `AGENTS.md` §2 and `design_patterns_and_standards.md` §5 (explicit narrow protocols over ad-hoc `isinstance`/duck-typing dispatch) and hides scope mismatches (such as evaluating uncanonicalized L2 triples instead of Stage-4 canonicalized triples, or comparing `poset_f1` against `relation_f1`) until runtime.

---

## Consequences

### Positive
- **100% Acyclic Workspace DAG:** `episteme-studio` read endpoints inspect reports, leaderboards, calibration diagrams, and canvas `GraphAlignment` overlays using only `episteme-contracts` + `epistemetrics`.
- **Standalone External Benchmarkability:** External researchers can install `episteme-eval` without `episteme-pipeline`, LLM, or DB stacks to score arbitrary persisted run directories or external JSON/JSON-LD Knowledge Graph or Theory-Net predictions with identical `StrictExactTripleEvaluator`, calibrated Hungarian `SemanticTripleAlignScorer`, optional `LiteratureGBSEvaluator`, Bourbaki subsumption, calibration, and cluster-bootstrap significance tests.
- **Publication-Grade Validity:** Eliminates silent empty-graph runs, raw-ID calibration corruption, edge-only greedy matching, oracle-only chunking leakage, and zero-LLM baseline comparisons ahead of Suite 12's Stage-0 validation spike.

### Negative / Trade-offs
- Adds a fifth core workspace package (`packages/episteme-eval/`), requiring `Dockerfile`, root `pyproject.toml`, `zensical.toml`, and `ISSUE-121` CI path filters to include `packages/episteme-eval/`.
- **Negative / Trade-offs & Schema Alignment:** Computing exact Hungarian assignment (`scipy.optimize.linear_sum_assignment`) costs $O(\max(|E_{\text{pred}}|, |E_{\text{ref}}|)^3)$ worst-case on dense similarity matrices; mitigated by blocking candidate matches by entity-neighborhood / cosine threshold sparsity and caching `GraphAlignment` artifacts by fingerprint.

---

## References

- Al-Khatib, K., Hou, Y., Wachsmuth, H., Jochim, C., Bonin, F., & Stein, B. (2020). End-to-End Argumentation Knowledge Graph Construction. *AAAI*, 7367–7374.
- Balzer, W., Moulines, C. U., & Sneed, J. D. (1987). *An Architectonic for Science: The Structuralist Program*. D. Reidel.
- Bhattacharjee, D., & Anand, A. (2025). From Argumentative Text to Argument Knowledge Graph: A New Framework for Structured Argumentation. *arXiv:2506.00713*.
- Bourigault, C., et al. (2026). *Faithfulness and Degeneracy in LLM Autoformalization*. (Referenced in Suite 12 `ADR-0025`).
- Efron, B., & Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall/CRC.
- Ghanem, H., & Cruz, C. (2025). *Enhancing Knowledge Graph Construction: Evaluating with Emphasis on Hallucination, Omission, and Graph Similarity Metrics*. arXiv:2502.05239.
- Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On Calibration of Modern Neural Networks. *ICML*, 1321–1330.
- Han, J., Collier, N., Buntine, W., & Shareghi, E. (2023). PiVe: Prompting with Iterative Verification Improving Graph-Based Generative Capability of LLMs. *arXiv:2305.12392*.
- Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework for Generated Formal Knowledge. *ESWC 2026 Workshop on Evaluation of Language Models in Knowledge Engineering* (CEUR-WS Vol. 4246).
- Kabal, O., Harzallah, M., Guillet, F., Takeda, H., & Ichise, R. (2026). A Unified Benchmark for Evaluating Knowledge Graph Construction Methods and Graph Neural Networks. *arXiv:2605.05476*.
- Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability. *Annenberg School for Communication Departmental Papers*.
- Kuhn, H. W. (1955). The Hungarian Method for the Assignment Problem. *Naval Research Logistics Quarterly*, 2(1–2), 83–97.
- Luan, Y., He, L., Ostendorf, M., & Hajishirzi, H. (2018). Multi-Task Identification of Entities, Relations, and Coreference for Scientific Knowledge Graph Construction. *EMNLP*, 3219–3232.
- Mayer, T., Cabrio, E., & Villata, S. (2020). Transformer-based Argument Mining for Healthcare Applications (*AbstRCT*). *ECAI*, 2108–2115.
- Peldszus, A., & Stede, M. (2015). Joint Prediction in MST-Style Discourse Parsing for Argumentation Mining. *EMNLP*, 938–948.
- Saha, S., Yadav, P., Bauer, L., & Bansal, M. (2021). ExplaGraphs: An Explanation Graph Generation Task for Structured Commonsense Reasoning. *EMNLP*.
- Vovk, V., Gammerman, A., & Shafer, G. (2005). *Algorithmic Learning in a Random World*. Springer.
- Yeh, A. (2000). More Accurate Tests for the Statistical Significance of Result Differences. *COLING*, 947–953.
