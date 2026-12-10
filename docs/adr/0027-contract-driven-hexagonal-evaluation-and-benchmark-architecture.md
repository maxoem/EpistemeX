# ADR-0027: Contract-Driven Hexagonal Evaluation Architecture, SRP Role Views & Standalone `episteme-eval` Package

- **Status:** Accepted
- **Date:** 2026-12-09
- **Extends:** [ADR-0011](0011-declarative-graph-metrics-and-qbaf-semantics.md) (Declarative Graph Metrics & QBAF), [ADR-0014](0014-deterministic-identity-diffing-and-progression-workbench.md) (Deterministic Identity Diffing), [ADR-0018](0018-decision-engine-architecture-and-contracts.md) (Decision Engine & Conformal Cascades), [ADR-0021](0021-incremental-corpus-evolution-and-persistent-hitl-constraint-ledger.md) (Curation Ledgers), [ADR-0026](0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md) (Contract-First Workspace & Modular Runtime)

---

## Context

Following the Suite 13 refactoring ([ADR-0026](0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md)), Episteme's core runtime cleanly separated pure contracts (`episteme-contracts`), standalone formal graph math (`epistemetrics`), 8-stage + post-forward execution (`episteme-pipeline`), and the workbench API (`episteme-studio`).

An architectural and methodological audit of the legacy `episteme_pipeline/evaluation/` module and `episteme-studio` adapter layer revealed five structural and scientific defects blocking publication-grade benchmarking:

1. **Inverted Package Ownership & Coupled Read Planes:**
   - Pure evaluation schemas (`EvaluationReport`, `EvaluationResult`, `RunComparison`, `EvaluationRubric`) lived inside `episteme_pipeline/evaluation/`, forcing `episteme-studio` to import `episteme_pipeline.*` unconditionally at module import time.
   - Artifact payload schemas, bidirectional `*Codec`s, and canonicalization/fusion projection (`EpistemicStateView`) resided inside `episteme-pipeline` rather than `episteme-contracts`, and `CompositeObserver.get_observer_telemetry()` lacked token counts or USD telemetry.
   - Opt-in plugins (`episteme-formal`, `episteme-worldmodel`) depend exclusively on `episteme-contracts` and could not implement domain evaluators while evaluation protocols lived in `episteme-pipeline`.
2. **Untyped `Any` Signatures & Disconnected Runtime Hydration:**
   - Legacy `EvaluationHarness.evaluate_in_memory(predicted: Any, gold: Any)` and `EvaluationStrategy.evaluate(predicted: Any, gold: Any)` relied on cascading `isinstance` dispatch and string-heuristic auto-inference.
   - Legacy `evaluate_manifest(build_graph=True)` read an empty `InMemoryGraphStore()` and hardcoded `token_cost = 0.0`, bypassing `Pipeline.builder(...)` and `RunManifest` lineage.
3. **Conflated Graph Alignment, Mislabeled "GM-GBS", & Metric Calculation:**
   - Legacy `GraphBERTScoreEvaluator` embedded bare edge predicate strings with greedy many-to-one matching at an uncalibrated `0.95` bi-encoder cosine threshold, mislabeling it as "GM-GBS" (whereas Saha et al., 2021, Han et al., 2023, and Ghanem & Cruz, 2025 define G-BS as token-level BERTScore and GM-GBS as graph-level fraction > 0.95), while `oep.py` returned `hallucination_rate = 0.0` on empty predicted graphs.
   - Legacy `CalibrationScorer` compared raw runtime UUIDs against benchmark IDs, and `ExtrinsicRetrievalEvaluator` defaulted to MD5 token hashes without mapping runtime `TheoryAtom` IDs to gold targets.
4. **Tautological Robustness & Regex Stubs Named as LLM Baselines:**
   - Legacy `NoiseRobustnessStrategy` mutated already-extracted predictions rather than perturbing source documents prior to Stage 1, and `BaselineZeroShotLLM` ran 11 Newtonian regexes with hardcoded gold IDs instead of calling `StructuredLLM`.
5. **Missing Statistical Inference & Performance Profiling:**
   - Pairwise comparisons lacked document/query-level cluster block paired bootstrap confidence intervals (Efron & Tibshirani, 1993), randomization $p$-values (Yeh, 2000), Holm-Bonferroni multiplicity control (Holm, 1979), and Krippendorff's $\alpha$ (Krippendorff, 2011).
   - No empirical latency/RAM scaling suite verified the asymptotic bounds in [Runtime & Complexity Analysis](../architecture/runtime_analysis.md).

---

## Decision

We adopt a **five-part Hexagonal Evaluation & Benchmarking Architecture** with direct `[NO LEGACY]` cutover:

### 1. Two-Tier Package Stratification: Pure Contracts & Read-Model DTOs in `episteme-contracts` + Sovereign Engine in `packages/episteme-eval/`
- **Pure Schemas, Read-Only Artifact Projection & Narrow Scope Protocols (`packages/episteme-contracts/`):**
  `episteme_contracts/evaluation.py`, `episteme_contracts/protocols/evaluation.py`, `episteme_contracts/events_bus.py` (`contextvars`), `episteme_contracts/artifact_payloads.py`, `episteme_contracts/artifact_codecs.py`, `episteme_contracts/artifact_projection.py` (`ArtifactStateProjector`, `TheorySubgraphQuery`), `StructuredLLM` (`protocols/models.py`), `SchemaConfig` alignment/closure fields (`symmetric_relations`, `inverse_relations`, `functional_relations`), `ConformalDecisionRecord`, and `RunUsageSummary` (billed vs. cached tokens/USD) in `episteme_contracts/runs.py` (stdlib + `pydantic>=2.0` only).
  - First-class higher-order **`GraphAlignment`** (`NodeAlignment`, `EdgeAlignment` with `pred_premise_ids`, `pred_target_id`, `target_kind`, `AlignmentStatus`) decouples correspondence from downstream scoring.
  - Typed, variance-correct `Evaluator[ViewT_contra, RefT_contra]`, `UnsupervisedEvaluator[ViewT_contra]`, `GraphAligner[ViewT_contra, RefT_contra]`, 3-class `NLIVerifier`, `ContextRetriever`, and seven narrow read-only SRP role-view protocols (`GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, `RetrievalView`, `TemporalTrajectoryView`).
- **Shared Vector & $Z_1$ Math in `packages/epistemetrics/`:**
  Pure numpy vector similarity (`epistemetrics.core.similarity`) and `TheoryGraph` $Z_1$ grounding math (`epistemetrics.epistemic.grounding` + `epistemetrics.adapters.contracts`), preserving zero-sibling leaf isolation.
- **Standalone Evaluation & Benchmarking Package (`packages/episteme-eval/`):**
  - Core dependencies: `episteme-contracts`, `epistemetrics[contracts]`, `networkx`, `numpy`, `scipy`, `pyyaml`, and `tiktoken` — **zero mandatory `episteme-pipeline`, LLM, or Neo4j dependencies**.
  - Explicit optional extras: `[pipeline]`, `[nli]`, `[bertscore]`, `[perf]`, `[external-benchmarks]`, plus Phase-B slots `[formal]`, `[worldmodel]`, `[measurements]`.
  - Legacy `episteme_pipeline/evaluation/` and the `episteme-pipeline[eval]` extra are retired in `WP-6`, paired with `episteme-studio` migration onto `episteme-eval`.

### 2. Seven Narrow, Read-Only SRP Role Views & Port-Injected `RunSnapshotLoader`
Evaluators never accept `Any`, file paths, or mutable `ProcessingGraph` handles, and never call `getattr`/`hasattr` ([Design Patterns & Standards](../architecture/design_patterns_and_standards.md)). `RunSnapshotLoader(manifest_reader=..., artifact_reader=...)` (`episteme_eval/hydration/`) hydrates an immutable **`RunSnapshot`** via `ArtifactStateProjector` (with `JsonRunManifestReader` / `JsonArtifactReader` instantiated strictly at `EvaluationSuiteBuilder.from_json_dirs(...)`), exposing `GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, `RetrievalView` (`InMemoryEmbeddingGraphReader`), and `TemporalTrajectoryView`.

### 3. Explicit Algebraic Pipeline, Honest Metrics & Anti-Circularity
Every reference-based evaluation executes as a pure, cacheable functional pipeline:
$$\text{Hydrate}(\text{Run}) \xrightarrow{\text{View}} \text{Align}(\text{View}, \text{Gold}) \xrightarrow{\mathcal{A}} \text{Score}(\text{View}, \text{Gold}, \mathcal{A}) \xrightarrow{\text{Slices}} \text{ClusterBootstrapCI}(\text{Runs}) \longrightarrow \text{EvaluationReport}$$
- **Dual-Mode 3-Pass 1-to-1 Bipartite `GraphAlignment` ($\mathcal{A}$):** Computed via cardinality-prioritized `scipy.optimize.linear_sum_assignment` (Kuhn, 1955) across three passes ($\pi_V \to \pi_E \to \pi_{E^{(2)}}$ for hyperedges/`UNDERCUTS`), plus unthresholded continuous assignment, honoring `EpistemicCurationLedger` overrides and cached by `stable_fingerprint`.
- **Exact-Match Anchors, Calibrated `SemanticTripleAlignScorer`, Structural Health & Edit Rates:** `StrictExactTripleEvaluator` (`T-F1`, `G-F1`), `TokenOverlapTripleScorer`, `SemanticTripleAlignScorer`, optional `LiteratureGBSEvaluator` (`[bertscore]`), `GraphHealthCheck`, `SchemaDefaultCollapseCheck`, and `GraphEditRateScorer` (`SER`/`OR`, `empty_prediction_rate`, `schema_parse_failure_rate`, `directionality_inversion_rate`, non-circular external `NLIVerifier` `core_only_owa` sieve, functional-only PCA).
- **Alignment-Backed Downstream Scoring:** `CalibrationEvaluator`, `ClassificationConfusionEvaluator` ($(K+2)\times(K+2)$ `OMITTED`/`SPURIOUS` margins + Gorodkin MCC), and `SubgraphRetrievalEvaluator` (span-containment parity) consume `GraphAlignment` directly.

### 4. Mandatory System Hooks, Provenance Binding & Controlled Experimentation
- `UsageTelemetryObserver` persists `RunUsageSummary` (billed vs. cached tokens/USD) onto `RunManifest.usage_summary`, and `ArtifactExecutionEngine` persists `ConformalDecisionRecord` logs for `CascadeView`.
- `EvaluationSuiteBuilder` wraps aligners and evaluators via `ensure_observable_aligner` / `ensure_observable_evaluator` (`Fingerprintable`) and binds `ProvenanceBinding` + `CostLatencyProfile` onto every `EvaluationReport`.
- Controlled experimentation separates Tier-0 floors (`HeuristicClauseTripleFloor`, `LexicalBM25RetrievalFloor`) from Tier-1 same-`ModelPorts` baselines (`SinglePassStructuredLLMBaseline`, `FlatLLMOpenIEBaseline`, `DenseChunkRAGBaseline`) and external adapters (`KGGen`/`GT2KG`), runs `StageAblationOrchestrator` via `pipeline.run_from_stage()`, `IncrementalIngestionRunner`, `CrossSchemaTransferRunner`, and pre-Stage-1 `EndToEndRobustnessRunner`.

### 5. Three-Tiered Benchmark Credibility, Cluster Statistics & Phase A / Phase B Boundary
- **Three-Tiered Benchmark Portfolio:** Tier 1 (`SciERC`, `Re-DocRED`, `Text2KGBench`, `Arg-Microtexts` DE/EN XML, `AbstRCT`, `SciFact`), Tier 2 (5-condition schema-agnostic Graph-QA over `ClosedBook`-stratified `QASPER`/`MuSiQue` + post-cutoff/counterfactual splits with `GoldGraphOrOracleRetriever` upper bound), and Tier 3 (unabridged DE/EN STNB with `BOURBAKI_STNB_SCHEMA` and pre-adjudication scholar IAA ceiling).
- **Cluster-Level Statistical Rigor (`StatisticalComparisonEngine`):** Document/query-level cluster block paired bootstrap 95% CIs ($B = 10{,}000$, pooling sufficient statistics for micro-metrics; Efron & Tibshirani, 1993), paired approximate randomization tests (Yeh, 2000), Holm-Bonferroni correction (Holm, 1979), Krippendorff's $\alpha$ / $\alpha_U$ (`InterAnnotatorAgreement`), and explicit $N < 20$ low-power guards (`low_power = True`, disabling BCa).
- **Phase A vs. Phase B Boundary:** Core foundation, evaluators, conformal cascade evaluation, 5-condition Graph-QA, controlled baselines/ablations, cluster statistics, 3-tier benchmarks, and asymptotic scaling benchmarks land in Phase A; unsupervised profiling (`GraphDataProfiler`, `ConcisenessEvaluator`, `CompletenessProfileEvaluator`, `RIDE`, `ABECTO`), `LiteralMeasurementEvaluator`, Data X-Ray, and Suite 12/20 evaluators are scoped to Phase B.

---

## Alternatives Considered

1. **Keep `evaluation/` Inside `episteme-pipeline` and Patch Individual Scorers:**
   - *Rejected:* Leaves `episteme-pipeline` coupled to benchmark/stats dependencies, prevents `episteme-formal` / `episteme-worldmodel` evaluator plugins without circular imports, and couples `episteme-studio` to `episteme-pipeline`.
2. **Place Scorers Inside `epistemetrics` Instead of Creating `packages/episteme-eval/`:**
   - *Rejected:* `epistemetrics` is a pure mathematical theory-graph and D-QBAF solver library guarded by leaf-package isolation.
3. **Keep `evaluate(predicted: Any, gold: Any)` with Runtime Type Inference:**
   - *Rejected:* Violates static typing and zero-`getattr` invariants and hides scope mismatches until runtime.

---

## Consequences

### Positive
- **100% Acyclic Workspace DAG:** `episteme-eval` core scores persisted runs or external JSON/JSON-LD predictions using only `episteme-contracts` + `epistemetrics[contracts]`.
- **Publication-Grade Validity:** Eliminates silent empty-graph runs, raw-ID calibration corruption, uncalibrated predicate matching, oracle-only chunk leakage, and naive triple-level bootstrapping.

### Negative / Trade-offs
- Adds a fifth core workspace package (`packages/episteme-eval/`) governed by `tests/architecture/test_package_boundaries.py`.
- Exact Hungarian assignment (`scipy.optimize.linear_sum_assignment`) scales as $O(\max(|E_{\text{pred}}|, |E_{\text{ref}}|)^3)$ worst-case on dense matrices; mitigated by entity-neighborhood blocking and fingerprint-keyed `GraphAlignmentCache`.

---

## References

- See [Evaluation Methodology](../research/evaluation_methodology.md), [Evaluation Harness](../research/evaluation_harness.md), [Datasets Strategy](../research/datasets.md), and [Empirical Metrics & Validation](../research/metrics.md) for the complete bibliography (Balzer et al., 1987; Dror et al., 2018; Efron & Tibshirani, 1993; Ghanem & Cruz, 2025; Han et al., 2023; Haurel et al., 2026; Holm, 1979; Kabal et al., 2026; Krippendorff, 2011; Kuhn, 1955; Saha et al., 2021; Wu et al., 2026; Yeh, 2000; Yuan et al., 2026).
