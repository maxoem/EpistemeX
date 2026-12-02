# [ADR-0027 Proposal] Contract-Driven Hexagonal Evaluation Architecture, Role Views & Standalone `episteme-eval` Package

- **Status:** Proposed
- **Date:** 2026-12-01
- **Extends:** [ADR-0011](../../docs/adr/0011-declarative-graph-metrics-and-qbaf-semantics.md) (Declarative Graph Metrics & QBAF), [ADR-0014](../../docs/adr/0014-deterministic-identity-diffing-and-progression-workbench.md) (Deterministic Identity Diffing), [ADR-0018](../../docs/adr/0018-decision-engine-architecture-and-contracts.md) (Decision Engine & Conformal Cascades), [ADR-0021](../../docs/adr/0021-incremental-corpus-evolution-and-persistent-hitl-constraint-ledger.md) (Curation Ledgers), [ADR-0026](../../docs/adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md) (Contract-First Workspace & Modular Runtime)
- **Coordinates With:** [ADR-0025 Proposal](../12-neuro-symbolic-world-models-and-lean/ADR-0025-PROPOSAL-epistemic-commit-cascade-and-world-models.md) (Opt-In Lean 4 & World Models), [ISSUE-121](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) (Monorepo CI/CD Leaf Isolation), [Suite 16 Deferred Studio](../16-episteme-studio-deferred/index.md) (`ISSUE-133`)
- **Companion Specifications:** [Suite Index](index.md) | [Component Interactivity](COMPONENT-INTERACTIVITY.md) | [Execution Plan](EXECUTION-PLAN.md) | [ISSUE-127](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md)–[ISSUE-132](ISSUE-132-statistical-rigor-bilingual-benchmarks-and-performance-profiling.md), [ISSUE-134](ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md)

---

## Context

Following the Suite 13 refactoring ([ADR-0026](../../docs/adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md)), Episteme's core runtime cleanly separates pure contracts (`episteme-contracts`), standalone formal graph math (`epistemetrics`), 8-stage + post-forward execution (`episteme-pipeline`), and the workbench API (`episteme-studio`), preparing plugin slots for Suite 12 (`episteme-formal`, `episteme-worldmodel`).

An architectural and methodological audit of `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` and its supporting infrastructure uncovered seven structural and scientific defects blocking publication-grade benchmarking:

1. **Inverted Package Ownership & Plugin Isolation:**
   - Pure evaluation schemas (`EvaluationReport`, `EvaluationResult`, `RunComparison`, `EvaluationRubric`) live inside `episteme_pipeline/evaluation/`. Opt-in plugins (`episteme-formal`, `episteme-worldmodel`) depend exclusively on `episteme-contracts` and cannot implement or register domain evaluators while evaluation protocols reside inside `episteme-pipeline`.
   - Meanwhile, `episteme-studio`'s evaluation adapter imports `episteme_pipeline.evaluation.*` (its full architectural decoupling is tracked separately in [Suite 16 / ISSUE-133](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) to avoid churn while Studio undergoes redesign).
2. **Untyped `Any` Signatures & Disconnected Runtime Hydration:**
   - `EvaluationHarness.evaluate_in_memory(predicted: Any, gold: Any)` ([`harness.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L140-L151)) and `EvaluationStrategy.evaluate(predicted: Any, gold: Any)` ([`strategies.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L60-L66)) rely on cascading `isinstance` dispatch and string-heuristic auto-inference (`StrategyRegistry.infer`).
   - In [`harness.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L348-L373), `evaluate_manifest(build_graph=True)` inspects `exec_result.artifacts` on `ExecutionResult(manifest, report)` (which has no `.artifacts` attribute) and falls back to `self.graph_store` while [`evaluation/pipelines.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/pipelines.py#L165-L170) writes to a separate private `InMemoryGraphStore()`—silently evaluating an empty `ArtifactCollection(artifacts=[])`.
   - `evaluation/pipelines.py` bypasses `Pipeline.builder(...)`, omits Stage 7 (`cross_doc_fusion`) and `DecisionEngine`, and ignores `RunManifest` lineage and telemetry (`token_cost` is hardcoded to `0.0`).
3. **Hexagonal Store-Port Debt:**
   - Core pipeline runtime services (`RunHydrationService`) inject `manifest_store` and `artifact_store` via `__init__` (with JSON directory defaults encapsulated at the outer `ArtifactExecutionEngine` facade), **but** [`persistence.py`](../../packages/episteme-pipeline/src/episteme_pipeline/runs/persistence.py#L11) lacks a `ManifestStoreProtocol` / `InMemoryRunManifestStore`, [`StoragePorts`](../../packages/episteme-pipeline/src/episteme_pipeline/runtime/ports.py#L120-L138) omits `manifest_store` and `artifact_store`, and `episteme-contracts` defines no narrow read-only `RunManifestReader` / `ArtifactReader` ports.
4. **Conflated Graph Alignment & Metric Calculation:**
   - Because 1-to-1 node/edge correspondence is not separated into a reusable artifact (`GraphAlignment`), `GraphBERTScoreEvaluator` ([`gm_gbs.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/gm_gbs.py#L68-L92)) embeds *only* edge predicate strings (ignoring subject/object entities) with greedy many-to-one matching, `CalibrationScorer` ([`calibration.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/calibration.py#L190-L218)) compares raw runtime IDs against benchmark IDs (scoring valid pipeline extractions as false positives), and `ExtrinsicRetrievalEvaluator` ([`retrieval.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/scorers/retrieval.py#L20-L56)) defaults to MD5 token hashes without mapping runtime `TheoryAtom` IDs to gold targets.
5. **Missing Classification Confusion Matrices & Schema-Agnostic Graph-QA Reasoning Lift:**
   - Pipeline stages perform rich multi-class classification and reasoning (entity/relation typing, `ACC`/`ARC`, `IntensionalMode`, Bourbaki classes, Suite 12 `EpistemicNodeRouter` / Mode-1 triage), yet no evaluator computes multiclass confusion matrices, `matthews_corrcoef`, or `(Label Correct/Wrong) x (Reasoning Grounded/Ungrounded)` faithfulness matrices.
   - Nor is there a schema-agnostic downstream **Graph-QA Reasoning Lift** evaluator measuring how well a frozen reader LLM reasons with vs. without the constructed Knowledge/Theory Graph at equal token budgets.
6. **Tautological Robustness & Regex Stubs Named as LLM Baselines:**
   - `NoiseRobustnessStrategy` ([`strategies.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L1087-L1123)) mutates *already-extracted predictions* (and returns `ArtifactCollection` unmodified, yielding `RDF = 0.0` by construction) rather than perturbing source documents prior to Stage 1.
   - `BaselineZeroShotLLM` ([`zero_shot.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/baselines/zero_shot.py#L34-L78)) runs 11 Newtonian regexes with hardcoded gold IDs rather than calling a `StructuredLLM`, and `harness.py` aliases `poset_f1` and `relation_f1` to `"f1"`.
7. **Missing Statistical Inference, Performance Profiling & Suite 12 Coverage:**
   - Pairwise comparisons lack paired bootstrap confidence intervals (Efron & Tibshirani, 1993), randomization $p$-values (Yeh, 2000), and Krippendorff's $\alpha$ (Krippendorff, 2011).
   - No empirical latency/memory scaling suite verifies the asymptotic bounds in [`docs/architecture/runtime_analysis.md`](../../docs/architecture/runtime_analysis.md), and no evaluation contracts exist yet for Suite 12's Lean 4 verification or conformal/world-model cascades.

---

## Decision

We adopt a **six-part Hexagonal Evaluation & Benchmarking Architecture** with direct cutover (`AGENTS.md` §2 `[NO LEGACY]`):

### 1. Two-Tier Package Stratification: Pure Contracts in `episteme-contracts` + Sovereign Engine in `packages/episteme-eval/`
- **Pure Schemas & Narrow Protocols (`packages/episteme-contracts/`):**
  Add `episteme_contracts/evaluation.py` and `episteme_contracts/protocols/evaluation.py` (stdlib + `pydantic>=2.0` only) owning:
  - Immutable report, metric, confidence-interval, confusion-matrix, provenance-binding, cost/latency, rubric/judgment, and comparison contracts (`EvaluationReport`, `EvaluationResult`, `MetricValue`, `ConfidenceInterval`, `ConfusionMatrixResult`, `ReasoningFaithfulnessMatrix`, `ProvenanceBinding`, `CostLatencyProfile`, `RunComparison`, `EvaluationRubric`, `EvaluationJudgment`, `RetrievedContext`).
  - First-class **`GraphAlignment`** schemas (`NodeMatch`, `EdgeMatch`, `MatchStatus`) representing a single-evaluation 1-to-1 correspondence map ($\pi_V, \pi_E$)—keeping `*Ledger` naming strictly reserved for append-only stateful commitment logs (`EpistemicCurationLedger`, `FormalSignatureLedger`).
  - Narrow read-only persistence ports **`RunManifestReader`** and **`ArtifactReader`**, typed **`Evaluator[TargetT_contra, RefT_contra]`**, **`UnsupervisedEvaluator[TargetT_contra]`**, **`GraphAligner[TargetT_contra, RefT_contra]`**, **`ContextRetriever`**, and SRP-focused **`@runtime_checkable` role-view protocols**.
- **Standalone Evaluation & Benchmarking Package (`packages/episteme-eval/`):**
  Extract all aligners, evaluators, Graph-QA retrievers, benchmark dataset adapters, statistical comparators, ablation/perturbation runners, and performance benchmarks out of `episteme-pipeline` into `packages/episteme-eval/src/episteme_eval/`:
  - Core dependencies: `episteme-contracts`, `epistemetrics[contracts]`, `networkx`, `numpy`, `scipy` (for exact Kuhn-Munkres Hungarian assignment `linear_sum_assignment` and statistical bootstrap/permutation tests), `pyyaml`. **Zero mandatory LLM, Neo4j, or LlamaIndex dependencies**—allowing offline scoring of any run directory or external competitor JSON-LD/JSON output in milliseconds.
  - Explicit optional extras: `[pipeline]`, `[formal]`, `[worldmodel]`, `[perf]`, `[external-benchmarks]`.
  - Delete `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` and remove the `[eval]` extra from `episteme-pipeline/pyproject.toml`. (Defer `episteme-studio` adapter decomposition to [Suite 16 / ISSUE-133](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), performing only a mechanical import-target repoint in `ISSUE-127` so Studio tests stay green.)

### 2. SRP Role Views + Domain Value Objects (`RunSnapshot`) & Strict Store Injection
- Rather than monolithic or lifetime-ambiguous `*Scope` wrappers, an immutable **`RunSnapshot`** read model exposes seven Single-Responsibility `@runtime_checkable` role views (`GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, `RetrievalView`, `TemporalTrajectoryView`)—while evaluators also accept plain domain value objects (`TheoryNet`, `Sequence[ClassificationRecord]`) directly in unit tests with zero wrapper boilerplate.
- **`RunSnapshotLoader`** injects `RunManifestReader` and `ArtifactReader` strictly via `__init__` (zero hardcoded JSON store defaults inside the loader); filesystem JSON instantiation (`EvaluationSuiteBuilder.from_json_dirs(...)`) lives exclusively at the Composition Root / CLI. `episteme-pipeline` likewise adds `ManifestStoreProtocol`, `InMemoryRunManifestStore`, and `StoragePorts.manifest_store` / `artifact_store`.

### 3. Explicit Algebraic Pipeline: `Load -> Align -> Score -> Infer -> Certify`
Every reference-based evaluation executes as a pure, cacheable functional pipeline:
$$\text{Load}(\text{Run}) \xrightarrow{\text{RunSnapshot}} \text{Align}(\text{View}, \text{Gold}) \xrightarrow{\mathcal{A}} \text{Score}(\text{View}, \text{Gold}, \mathcal{A}) \xrightarrow{\text{Results}} \text{BootstrapCI}(\text{Runs}) \longrightarrow \text{EvaluationReport}$$
- **1-to-1 Optimal Bipartite `GraphAlignment` ($\mathcal{A}$):** Computed once by `OptimalBipartiteAligner` via Kuhn-Munkres Hungarian assignment (`scipy.optimize.linear_sum_assignment`; Kuhn, 1955) over entity-contextualized triple embeddings or structuralist model-component similarities, honoring human `EpistemicCurationLedger` overrides. Cached on disk by `stable_fingerprint((view_output_fp, gold_fp, aligner.fingerprint()))` in `GraphAlignmentCache`.
- **Alignment-Backed Downstream Scoring:** `ContextualTripleBERTScorer`, `GraphEditRateScorer`, `CalibrationEvaluator`, `ClassificationConfusionEvaluator`, and `SubgraphRetrievalEvaluator` consume $\mathcal{A}$ directly, eliminating raw runtime-ID false negatives and `BaselineTextRAG` anchor-metadata asymmetries.

### 4. Classification Confusion Matrices & Schema-Agnostic Graph-QA Reasoning Lift
- **`ClassificationConfusionEvaluator` (`ISSUE-129`):** Emits multiclass $K \times K$ `ConfusionMatrixResult`s (per-class P/R/$F_1$, Macro-$F_1$, `matthews_corrcoef`, Cohen's $\kappa$, top off-diagonal confusions) plus a $2 \times 2$ `(Label Correct/Wrong) x (Warrant Grounded/Ungrounded)` `ReasoningFaithfulnessMatrix` across entity/relation typing, `ACC`/`ARC`, `IntensionalMode`, Bourbaki classes, and Suite 12 routing/triage. Disambiguates Bourbaki `component_completeness` from statistical `matthews_corrcoef`.
- **`GraphQAReasoningEvaluator` (`ISSUE-134`):** Evaluates a frozen `StructuredLLM` reader (`temperature=0`, equal token budget $B_{\text{ctx}}$) across 4 `ContextRetriever` adapters (`ClosedBookZeroContextRetriever`, `DenseChunkContextRetriever`, `KnowledgeGraphSubgraphRetriever`, `TheoryGraphSubgraphRetriever`), measuring EM/Token-$F_1$/Entailment Accuracy, memorization lift ($\Delta_{\text{mem}}$), structural RAG lift ($\Delta_{\text{RAG}}$), Theory-vs-KG lift ($\Delta_{\text{L3-L2}}$), and the RAG Grounding Triad.

### 5. Mandatory System Hooks, Provenance Binding & Controlled Experimentation
- **`Fingerprintable` Evaluators & Decorator Observability:** Every `GraphAligner`, `ContextRetriever`, and `Evaluator` binds collaborators in `__init__`, implements `Fingerprintable.fingerprint()`, and is wrapped at `EvaluationSuiteBuilder` via `ensure_observable_evaluator()` (`design_patterns_and_standards.md` §3.3).
- **Strict Provenance & Cost Binding:** `EvaluationReport.provenance` embeds `RunManifest` fingerprints and real token/USD/wall-clock/memory metrics (`CostLatencyProfile`).
- **Honest Same-Backbone Baselines, `run_from_stage` Ablations & Pre-Stage-1 Perturbations:** Separate Tier-0 heuristic floors from Tier-1 `ModelPorts`-identical baselines, execute stage ablations via `pipeline.run_from_stage(stage_key)`, and perturb raw input documents before Stage 1.

### 6. Statistical & Bilingual Scientific Rigor
- Compute paired bootstrap 95% confidence intervals ($B = 10{,}000$; Efron & Tibshirani, 1993), paired approximate randomization $p$-values (Yeh, 2000) with Holm-Bonferroni correction, multi-seed mean $\pm$ SD, and Krippendorff's $\alpha$ (Krippendorff, 2011).
- Evaluate STNB in both **Oracle-Span Mode** and **Full-Document Haystack Mode**, add public-domain **German (`DE`)** gold Theory-Net benchmarks, parse official Peldszus & Stede bilingual XML (`sup`, `reb`, `und`, `add`), and verify Suite 12 cascades on **uncensored 100%-audited holdout splits**.

---

## Alternatives Considered

1. **Keep `evaluation/` Inside `episteme-pipeline` and Only Patch Individual Scorer Bugs:**
   - *Rejected:* Leaves `episteme-pipeline` bloated with benchmark datasets and `scipy`/eval dependencies and prevents `episteme-formal` and `episteme-worldmodel` from implementing evaluator plugins without circular dependencies.
2. **Place Scorers Inside `epistemetrics` Instead of Creating `packages/episteme-eval/`:**
   - *Rejected:* `epistemetrics` is a pure mathematical theory-graph and D-QBAF solver library guarded by [`ISSUE-121`](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) leaf-package isolation.
3. **Keep `evaluate(predicted: Any, gold: Any)` or Wrap Everything in Heavy `*Scope` Classes:**
   - *Rejected:* Untyped `Any` hides projection/canonicalization bugs until runtime, while heavy `*Scope` wrappers hurt standalone unit testing. SRP role-view protocols + plain domain value objects preserve both static safety and 3-line unit test ergonomics.
4. **Refuse to Refactor Studio Right Now vs. Bundling Studio Overhaul Into Suite 15:**
   - *Accepted Split:* Defer `ISSUE-133` to [`16-episteme-studio-deferred/`](../16-episteme-studio-deferred/index.md) because `episteme-studio` may undergo a major redesign, while keeping Studio tests green via a mechanical import repoint in `ISSUE-127`.

---

## Consequences

### Positive
- **Clean Hexagonal Persistence & Acyclic Workspace DAG:** `RunSnapshotLoader` injects `RunManifestReader` + `ArtifactReader` ports cleanly; `episteme-eval` core runs offline without LLM/DB stacks; Suite 12 plugins implement `Evaluator` ports directly via `episteme-contracts`.
- **Comprehensive Accuracy & Agnostic Utility Signal:** Combines structuralist/KG/hypergraph fidelity with multiclass confusion matrices, reasoning-faithfulness diagnostics, and ontology-agnostic Graph-QA reasoning lift ($\Delta_{\text{RAG}}$, $\Delta_{\text{mem}}$).
- **Publication-Grade Validity:** Eliminates silent empty-graph runs, raw-ID calibration corruption, edge-only greedy matching, oracle-only chunking leakage, and zero-LLM baseline comparisons.

### Negative / Trade-offs
- Adds a fifth core workspace package (`packages/episteme-eval/`), requiring `Dockerfile`, root `pyproject.toml`, `zensical.toml`, and `ISSUE-121` CI path filters to include `packages/episteme-eval/`.
- Computing exact Kuhn-Munkres Hungarian assignment (`scipy.optimize.linear_sum_assignment`) costs $O(\max(|E_{\text{pred}}|, |E_{\text{ref}}|)^3)$ worst-case on dense similarity matrices; mitigated by candidate blocking and `GraphAlignmentCache`.
- `episteme-studio` retains a temporary `[worker]` import coupling to `episteme-eval` until deferred [`ISSUE-133`](../16-episteme-studio-deferred/ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) executes alongside Studio's redesign.

---

## References

- Balzer, W., Moulines, C. U., & Sneed, J. D. (1987). *An Architectonic for Science: The Structuralist Program*. D. Reidel.
- Bourigault, C., et al. (2026). *Faithfulness and Degeneracy in LLM Autoformalization*. (Referenced in Suite 12 `ADR-0025`).
- Dalvi, B., et al. (2021). Explaining Answers with Entailment Trees. *EMNLP*, 7358–7370.
- Edge, D., et al. (2024). From Local to Global: A Graph RAG Approach to Query-Focused Summarization. *arXiv:2404.16130*.
- Efron, B., & Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall/CRC.
- Es, S., James, J., Espinosa-Anke, L., & Schockaert, S. (2024). RAGAS: Automated Evaluation of Retrieval Augmented Generation. *EACL*, 150–158.
- Gorodkin, J. (2004). Comparing Two K-Category Assignments by a K-Category Correlation Coefficient. *Computational Biology and Chemistry*, 28(5–6), 367–374.
- Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On Calibration of Modern Neural Networks. *ICML*, 1321–1330.
- Gutiérrez, B. J., et al. (2024). HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models. *NeurIPS*.
- Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability. *Annenberg School for Communication*.
- Kuhn, H. W. (1955). The Hungarian Method for the Assignment Problem. *Naval Research Logistics Quarterly*, 2(1–2), 83–97.
- Martin, R. C. (2002). *Agile Software Development, Principles, Patterns, and Practices*. Prentice Hall.
- Peldszus, A., & Stede, M. (2015). Joint Prediction in MST-Style Discourse Parsing for Argumentation Mining. *EMNLP*, 938–948.
- Turpin, M., Michael, J., Perez, E., & Bowman, S. R. (2023). Language Models Don't Always Say What They Think: Unfaithful Explanations in Chain-of-Thought Prompting. *NeurIPS*.
- Vovk, V., Gammerman, A., & Shafer, G. (2005). *Algorithmic Learning in a Random World*. Springer.
- Yeh, A. (2000). More Accurate Tests for the Statistical Significance of Result Differences. *COLING*, 947–953.
