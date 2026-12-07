# [ISSUE-131] Controlled Same-Backbone Baselines, `run_from_stage()` Ablations & End-to-End Input Robustness

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-131` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-5` — Controlled Baselines, Stage Ablations & Input Perturbation) |
| **Target Package(s)** | `packages/episteme-eval/` (`baselines/`, `orchestration/`, `pipelines.py`), `packages/episteme-pipeline/` |
| **Priority** | **High** (Eliminates Regex Baseline Stubs, Cross-Metric Aliasing & Tautological `RDF=0.0` Robustness) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-128](ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md), [ISSUE-129](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-5`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Scientific reviewers require **controlled comparisons** (isolating architectural value by holding the underlying LLM and embedding model constant) and **genuine end-to-end stress tests**. Inspection of legacy `episteme_pipeline/evaluation/` revealed four severe defects:

1. **Regex Stubs Masquerading as Zero-Shot LLM Baselines:**
   [`BaselineZeroShotLLM`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/baselines/zero_shot.py#L34-L78) invoked zero LLM calls by default (`extract_fn=None`), instead matching 11 hardcoded Newtonian regexes that emitted exact gold node IDs (`str:M_CPM_Newton2`, `str:M_CPM_Hooke`) on `stnb_cpm_pilot` and `0` atoms on every other benchmark. Similarly, [`BaselineNaiveKG`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/baselines/naive_kg.py#L89-L135) regex-matched literal schema relation names (`PART_OF` $\to$ `"part of"`).
2. **Incommensurable Metric Aliasing (`poset_f1` vs. `relation_f1`):**
   [`harness.py#L586-L590`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/harness.py#L586-L590) aliased `poset_f1` (Theory-Net specialization hierarchy) and `relation_f1` (flat L2 triples) both to `"f1"` to compute a single `ΔF1` delta.
3. **Evaluation Pipelines Bypassed `PipelineBuilder` & Stage 7:**
   [`evaluation/pipelines.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/pipelines.py#L272-L501) manually instantiated runners, skipped Stage 7 (`Phase5Runner` / `cross_doc_fusion`) and `DecisionPorts`, and never leveraged `pipeline.run_from_stage()` for controlled stage ablations.
4. **Tautological Output-Mutation "Robustness":**
   [`NoiseRobustnessStrategy`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/strategies.py#L1087-L1123) randomly dropped edges from *already-extracted predictions* instead of perturbing input text and re-running the pipeline—and returned `ArtifactCollection` inputs untouched (`RDF = 0.0000` by construction).

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Rebuild Canonical Evaluation Pipeline Factories on `Pipeline.builder(...)` (`episteme_eval/pipelines.py`)

In `episteme-eval[pipeline]`, replace manual runner lists with canonical `PipelineBuilder` factories accepting explicit `ModelPorts`, `DecisionPorts`, and optional `VerificationPorts`:
- **`build_kg_benchmark_pipeline(config, models, decision=...)`:** Canonical Stages 1–5 (`ingestion` $\to$ `entity_discovery` $\to$ `global_relations` $\to$ `entity_consolidation` $\to$ `entity_maturation`).
- **`build_argument_benchmark_pipeline(config, models, decision=...)`:** Canonical Stages 1–7 (appending `argument_mining` and `cross_doc_fusion`).
- **`build_theorynet_benchmark_pipeline(config, models, decision=..., post_forward=...)`:** Full 8-stage DAG (including `theorynet_equilibrium` + optional `theoretical_enrichment` and `ClosedLoopRefinementStage` / Suite 12 `FormalVerificationStage`).

### 2.2 Two-Tier Honest Baselines & Commensurable Comparison Guardrails (`episteme_eval/baselines/`)

Separate fast deterministic sanity floors from publication-grade same-backbone LLM/RAG baselines, all implementing `Fingerprintable`:

1. **Tier-0 Deterministic Sanity Floors (Zero API Cost, Explicitly Named):**
   - `LexicalBM25RetrievalFloor`: Token-IDF / BM25 ranking over `L1Chunk`s for `RetrievalView`.
   - `HeuristicClauseTripleFloor`: Deterministic clause/taxonomy heuristic (renamed from `BaselineNaiveKG` so reports never confuse it with neural/LLM OpenIE).
2. **Tier-1 Controlled Same-Backbone Baselines (`episteme-eval[pipeline]`, Injected with Identical `ModelPorts`):**
   - **`SinglePassStructuredLLMBaseline`:** Prompts the **exact same `StructuredLLM`** (`DiskCachedStructuredLLM` + `StructuredPromptBundle`) to extract a `TheoryNet` (or `KnowledgeGraph`) in a single structured pass without multi-stage linking, consolidation, conformal cascades, or D-QBAF projection—isolating the exact architectural lift of Episteme's 8-stage decomposition.
   - **`FlatLLMOpenIEBaseline`:** Executes LLM entity/triple extraction per chunk without Stage-3 CSLS global retrieval, Stage-4 clique consolidation, or Stage-5 maturation.
   - **`DenseChunkRAGBaseline`:** Indexes raw `L1Chunk`s using the **exact same `EmbeddingModel`** as the pipeline (eliminating metadata anchor expansion cheats; evaluated via span-overlap / `GraphAlignment` parity in `SubgraphRetrievalEvaluator` and `GraphQAReasoningEvaluator`).
3. **External Published Baseline Ingestion (`load_from_external_prediction`):**
   - Alongside same-backbone internal baselines (mandatory for isolating architectural ablation lift), ingests at least one published external KG extraction output (e.g., `KGGen` or `GT2KG` outputs on SciERC / Text2KGBench / MedMentions via `RunSnapshotLoader.load_from_external_prediction`) so benchmark tables are not restricted to internal strawman comparisons. Also includes a lightweight, optional `export_tdgbench_graph()` format helper in `episteme_eval/benchmarks/` for external leaderboard compatibility without pulling `torch_geometric` into `episteme-eval`.
4. **Strict Domain & Metric Commensurability Check:**
   - `EvaluationComparator` verifies `(metric.domain, metric.name, metric.unit)` match before computing `PairedMetricDelta`; attempting to compare `TheoryNetView.poset_f1` against `KnowledgeGraphView.relation_f1` raises `ComparisonCommensurabilityError`.

### 2.3 `StageAblationOrchestrator` Using `pipeline.run_from_stage()` (`episteme_eval/orchestration/ablation.py`)

Exploit Episteme's content-addressed artifact store (`RunHydrationService` + `ManifestTracker`) for rigorous, low-cost scientific ablations across `ComparisonAxis`:
- Given a `base_config` and an ablation `stage_key` (e.g., `"global_relations"`, `"entity_consolidation"`, `"argument_mining"`, or post-forward `"refinement"` / `"formal_verification"`):
  1. Executes upstream stages `Stage 1 .. Stage (k-1)` **once** under `base_run_id` (with `UsageTelemetryObserver` recording `RunUsageSummary` on `RunManifest`).
  2. For each experimental variant $v \in \{v_1, \dots, v_m\}$ (e.g., `use_csls=False` vs. `True`; Union-Find vs. clique-constrained consolidation; System-1 conformal $\alpha \in \{0.01, 0.05, 0.10\}$; `max_refinement_cycles \in \{0, 1, 2\}`), invokes `await variant_pipeline.run_from_stage(stage_key, input=pipeline_input, parent_run_id=base_run_id)`.
  3. Verifies via `RunReport.reused_phase_ordinals` that upstream artifacts are byte-identical across all variants, loads each variant's `RunSnapshot` via `RunSnapshotLoader`, and computes marginal accuracy $\Delta$ vs. marginal `CostLatencyProfile` $\Delta$ (including `empty_prediction_rate` and `schema_parse_failure_rate` guardrails).
- **Isolated (Oracle-Upstream) vs. End-to-End (Compounded) Reporting (Al-Khatib et al., 2020):** Supports paired reporting on Tier 1 benchmarks comparing isolated stage execution fed gold upstream entities/atoms (`oracle_upstream`) against full end-to-end execution (`compounded`) so multi-stage error propagation is explicitly quantified.

### 2.4 Incremental Document-Stream vs. Batch Ingestion Stability Runner (`episteme_eval/orchestration/incremental.py`) *(New)*

Addresses the incremental KB construction challenge highlighted by Haurel et al. (2026 §6):
- Feeds multi-document corpora sequentially one document at a time (in forward and shuffled document orders) vs. single-batch ingestion, measuring **order-invariance** (aligned node/edge Jaccard across permutations), **duplicate-entity drift**, **cross-document contradiction emergence**, and **monotone `S_used` / `D-QBAF` equilibrium stability** across ingestion steps.

### 2.5 Cross-Schema / Out-of-Domain Transfer Runner (`episteme_eval/orchestration/transfer.py`) *(New)*

Addresses the cross-domain / relation-shift generalization collapse highlighted by Ghanem & Cruz (2025) (where WebNLG-tuned prompts/models dropped sharply on KELM-sub):
- Freezes pipeline prompts, extraction hyperparameters, and calibrated aligner thresholds tuned on a **source domain/schema** (e.g., Physics/CS `SciERC` or `WebNLG`), swaps **only** the injected target `SchemaConfig`, and evaluates zero-tuning transfer on an **unseen target domain/schema** (e.g., `KELM-sub` / `Text2KGBench` domain splits or Biomedical/Economics papers).
- Reports transfer retention ratio, strict exact `T-F1`/`G-F1`, `SemanticTripleAlignScorer` Soft $F_1$, and `empty_prediction_rate` / `schema_parse_failure_rate` deltas.

### 2.6 Pre-Stage-1 `EndToEndRobustnessRunner` (`episteme_eval/orchestration/robustness.py`)

Delete `_perturb_representation` on post-hoc outputs and implement true input-perturbation stress testing:
- Perturbs raw `L1Document` / `L1Chunk` text **prior to Stage 1** using seeded, `Fingerprintable` `InputPerturbator` operators (`TypoNoisePerturbator`, `SentenceShufflePerturbator`, `CuratedSurfaceEquivalencePerturbator` — replacing generic `TerminologySynonymPerturbator` with curated domain-verified abbreviations/surface aliases that preserve truth conditions rather than swapping distinct technical terms like *Verstand* vs. *Vernunft*, while isolating unverified synonym swaps as a separate lexical-shift stress probe — and `DistractorProsePerturbator`) across a configurable intensity sweep $\eta \in \{0.0, 0.05, 0.10, 0.20\}$.
- Executes the target pipeline end-to-end on each perturbed corpus (caching LLM calls deterministically by perturbed prompt hash), computes the direction-aware **Robustness Degradation Factor** $\text{RDF}(\eta) = 1 - \frac{M(\eta)}{M(0)}$ for `higher_is_better=True` (and $\text{RDF}(\eta) = \frac{M(\eta) - M(0)}{1 - M(0)}$ or absolute degradation $\Delta M$ for lower-is-better error metrics like `SER`/`ECE`, guarding $M(0) \le \epsilon$ against division by zero by emitting `undefined_zero_baseline` + raw $\Delta M$) and Area Under the Perturbation Curve ($\text{AUPC}$), and verifies `manifest_perturbed.source_fingerprint != manifest_clean.source_fingerprint`.

---

## 3. References

- Al-Khatib, K., Hou, Y., Wachsmuth, H., Jochim, C., Bonin, F., & Stein, B. (2020). End-to-End Argumentation Knowledge Graph Construction. *AAAI*, 7367–7374.
- Ghanem, H., & Cruz, C. (2025). *Enhancing Knowledge Graph Construction: Evaluating with Emphasis on Hallucination, Omission, and Graph Similarity Metrics*. arXiv:2502.05239.
- Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework for Generated Formal Knowledge. *ESWC 2026 Workshop on Evaluation of Language Models in Knowledge Engineering* (CEUR-WS Vol. 4246).

---

## 4. Acceptance Criteria

- [ ] `SinglePassStructuredLLMBaseline`, `FlatLLMOpenIEBaseline`, and `DenseChunkRAGBaseline` accept `ModelPorts` in `__init__`, implement `Fingerprintable`, record full `RunUsageSummary` / `CostLatencyProfile`, report `empty_prediction_rate` + `schema_parse_failure_rate`, and contain zero benchmark-specific regex patterns or hardcoded gold IDs; external baseline comparison ingests at least one published external prediction (`KGGen` / `GT2KG`) via `load_from_external_prediction`.
- [ ] Comparing metrics from incompatible `EvaluationDomain`s raises `ComparisonCommensurabilityError` instead of aliasing unrelated $F_1$ variants.
- [ ] `StageAblationOrchestrator` reuses Stages $1..(k-1)$ from `base_run_id` (`reused_phase_ordinals` verified), produces structured ablation tables across CSLS, consolidation, conformal $\alpha$, and refinement axes, and reports paired Oracle-Upstream vs. End-to-End Compounded scores.
- [ ] `IncrementalIngestionRunner` measures order-invariance and duplicate/contradiction drift between sequential document-stream and batch ingestion.
- [ ] `CrossSchemaTransferRunner` evaluates frozen prompts/thresholds across disjoint `SchemaConfig` domains and logs source-vs-target retention deltas.
- [ ] `EndToEndRobustnessRunner` mutates raw input text prior to Stage 1 (using truth-preserving curated equivalences for terminology noise), guards `RDF(η)` against `M(0) == 0` and `higher_is_better=False` metrics, produces distinct `source_fingerprint`s in `RunManifest`, and works identically on full `ArtifactCollection` pipeline runs.
