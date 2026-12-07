# [ISSUE-147] Unsupervised Property-Graph Profiling, Conciseness & Reference-Free Completeness

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-147` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`Phase B / Horizon 2` — Reference-Free Profiling, Conciseness, `RIDE` & `ABECTO`) |
| **Target Package(s)** | `packages/episteme-eval/` (`evaluators/`), `packages/episteme-contracts/` (`evaluation.py`) |
| **Priority** | **Medium** *(Deferred to Phase B / Horizon 2; lightweight `GraphHealthCheck` structural metrics & `SchemaDefaultCollapseCheck` attribute null/default-collapse checks ship in Phase A [`ISSUE-129`](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md))* |
| **Status** | `Deferred (Phase B)` |
| **Roadmap Horizon** | Phase B (Horizon 2) |
| **Prerequisites** | Suite 15 Phase A ([ISSUE-127](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md), [ISSUE-128](ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md), [ISSUE-129](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md)) & Suite 17 ([`ISSUE-136`](../17-kg-quality-ingestion-and-self-repair/ISSUE-136-factored-epistemic-priors-source-credibility-and-timeliness-contracts.md), [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md)) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-3B`)](EXECUTION-PLAN.md) |

---

> [!NOTE]
> **Phase B Deferral Rationale:** Lightweight pure-`networkx` structural health metrics (`connected_components`, `largest_component_ratio`, `isolated_node_rate`, `self_loop_rate`, `distinct_predicate_count`, `generic_relation_rate`, and conclusion/query reachability `S_used`) plus per-field null rates and $\ge 95\%$ default-value collapse checks ship in **Phase A** via `GraphHealthCheck` & `SchemaDefaultCollapseCheck` ([`ISSUE-129`](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md)). Full Seo et al. schema utilization, conciseness, 7-subtype completeness (requiring `ISSUE-136` `external_ids` & `ISSUE-137` conflict rules), `RIDE`, `ABECTO`, and version-evolution evaluators execute in **Phase B (Horizon 2)** once Suite 15 Phase A and Suite 17 contracts stabilize.

## 1. Scientific & Architectural Problem Statement

Kropshofer & Wöß (2026, *Applied Computing Review* 26(3), 34–49) identify five systematic blind spots in Knowledge Graph quality evaluation that also affect Episteme's current [`ISSUE-129`](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md) and [`quality_gates.py`](../../packages/episteme-pipeline/src/episteme_pipeline/runtime/quality_gates.py):

1. **Missing Property-Graph Data Profiling (Kropshofer & Wöß §7.4–7.5; Maiolo et al., 2020; Seo et al., 2022):**
   - `quality_gates.py` inspects only coarse entity Shannon entropy, giant-component percolation, and conformal set sizes, while `ErrorPatternDiagnoser` (`ISSUE-129`) requires gold alignments. Episteme never profiles structural schema utilization (Seo et al., 2022) or **property-graph attribute health** (per-field null rates, default-value collapse such as `modal_prior = 0.6` or `intensional_mode = "asserted"` saturation, and intra-node/edge attribute conflicts).
2. **No First-Class "Amount of Data" / Conciseness Metric (Kropshofer & Wöß §7.2; Batini & Scannapieco, 2016):**
   - While [`ISSUE-135`](../17-kg-quality-ingestion-and-self-repair/ISSUE-135-stage2-contextual-gloss-embedding-salience-denoising-and-polysemy-guard.md) filters non-salient mentions and [`ISSUE-138`](../17-kg-quality-ingestion-and-self-repair/ISSUE-138-mdl-compression-virtue-implementation-and-anomaly-post-processing.md) computes L3 MDL compression, `KnowledgeGraphView` never directly measures L2 clutter, paraphrase redundancy, or generic `RELATED_TO` dilution.
3. **Lack of Reference-Free Completeness & Cross-Run Differential Methods (Kropshofer & Wöß §4.1.1, §4.1.4, §4.2.1, §7.3):**
   - Gold graphs are rarely available on open scientific corpora. Relying strictly on gold-reference metrics misses **Competency-Question Relative Completeness** (Zhang & Xiao, 2024), **Self-Supervised Mask-Recovery (`RIDE`, Kong et al., 2025; `LP-Measure`, Zhu et al., 2023)**, **Cross-Run Differential Agreement (`ABECTO`, Keil, 2024; Tan et al., 2024)**, **7-Subtype / Bilingual DE-EN Labeling Completeness** (Issa et al., 2021), and **Syntactic/Semantic Version-Evolution Metrics** (Bakker & de Boer, 2026).

---

## 2. Target Evaluators & Concrete Deliverables (`packages/episteme-eval/`)

All evaluators implement `UnsupervisedEvaluator[ViewT]` (or `Evaluator[ViewT, RefT]` for differential/evolution comparisons, matching [`ISSUE-127`](ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md) protocols), bind collaborators in `__init__`, and implement `Fingerprintable.fingerprint()` without LLM calls by default:

### 2.1 `GraphDataProfiler` (Schema Utilization & Property-Graph Profiling)
- **Schema-Level Structural Ratios (`KnowledgeGraphView`, `ArgumentGraphView`, `SchemaConfig`; Seo et al., 2022):**
  - Instantiated Class Ratio, Instantiated Property/Relation Ratio, Class Instantiation Density, Subclass Property Acquisition & Instantiation, and Inverse Multiple Inheritance / Hierarchy Simplicity.
- **Property-Graph Attribute & Structural Skew Profiling (Maiolo et al., 2020; Kropshofer & Wöß §7.5):**
  - Degree, path-length, sink/isolated-node distributions, and overall graph density.
  - Per-field **Attribute Completeness & Default-Collapse Entropy** across `TheoryAtom` / `TheoryRelation` / `L2Entity` attributes (`modal_prior`, `scope_type`, `epistemic_status`, `intensional_mode`, `attributed_to`, `temporal_bounds`, `measurements`, `external_ids`). Flags silent prompt regressions where $\ge 95\%$ of nodes collapse to a single default value.
  - Intra-node/edge property-conflict summary counts aligned with [`ISSUE-137`](../17-kg-quality-ingestion-and-self-repair/ISSUE-137-dual-regime-objective-verifier-self-repair-and-offline-constraint-engine.md).

### 2.2 `ConcisenessEvaluator` ("Amount of Data" & Graph Clutter)
- **Intensional & Extensional Conciseness (Batini & Scannapieco, 2016; Zaveri et al., 2015):**
  - Ratio of salient, structurally integrated entities/triples to total extracted volume; duplicate/near-synonym entity residual ratio; isolated/dangling fragment rate; and generic `RELATED_TO` dilution rate vs. semantically specific predicates.

### 2.3 Reference-Free Completeness, Differential Agreement & Version-Change Metrics
1. **7-Subtype & Bilingual Labeling Completeness (`CompletenessProfileEvaluator`; Issa et al., 2021):**
   - Aggregates schema, property, population (via corpus coverage), interlinking (`external_ids` coverage from [`ISSUE-136`](../17-kg-quality-ingestion-and-self-repair/ISSUE-136-factored-epistemic-priors-source-credibility-and-timeliness-contracts.md)), currency/timeliness, metadata/provenance, and **Bilingual DE/EN Labeling Completeness** (`ISSUE-132`).
   - Computes **Competency-Question Relative Completeness** (Zhang & Xiao, 2024) by rolling up `ISSUE-134` `GraphQAItem` coverage across schema, entity, and property dimensions.
2. **Self-Supervised Mask-Recovery Redensification (`RIDERecoveryEvaluator`; Kong et al., 2025; Zhu et al., 2023):**
   - Holds out a stratified subset of high-confidence (`grounded`, high-`calibrated_confidence`) L2/L3 edges and tests structural/embedding link-prediction recovery rate without an external gold standard.
3. **Cross-Run Differential Consistency (`DifferentialComparisonEvaluator`; Keil, 2024 `ABECTO`; Tan et al., 2024):**
   - Compares overlapping runs across distinct LLM backbones, prompt versions, or embeddings using `GraphAlignment` (`ISSUE-128`) to surface systematic disagreements as candidate errors or omissions without requiring a gold standard.
4. **Dynamic Version-Evolution Metrics (`VersionEvolutionEvaluator`; Bakker & de Boer, 2026):**
   - Computes automatic syntactic (structural richness, hierarchy depth, class/relation churn) and semantic (consistency, coverage, interpretability) deltas between `parent_run_id` and child runs.

---

## 3. References

- Bakker, R. M., & de Boer, M. H. T. (2026). Dynamic knowledge graph evaluation: Semantic and syntactic metrics for evaluating changes. *Data & Knowledge Engineering*, 164, 102611.
- Batini, C., & Scannapieco, M. (2016). *Data and Information Quality: Dimensions, Principles and Techniques*. Springer.
- Issa, S., et al. (2021). Knowledge Graph Completeness: A Systematic Literature Review. *IEEE Access*, 9, 31557–31577.
- Keil, J. M. (2024). Continuous Knowledge Graph Quality Assessment through Comparison using ABECTO. *CEUR-WS*, Vol. 3759.
- Kong, W.-K., Duan, Y., Tao, X., & Zu, Y. (2025). RIDE: Redensification-based intrinsic density estimation for knowledge graphs. *Pattern Recognition*, 169, 111876.
- Kropshofer, J., & Wöß, W. (2026). Knowledge Graph Quality Revisited: Recent Methods, Emerging Trends, and Open Challenges. *Applied Computing Review*, 26(3), 34–49 (§4.1–4.2, §7.2–7.5).
- Maiolo, S., Etcheverry, L., & Marotta, A. (2020). Data Profiling in Property Graph Databases. *JDIQ*, 12(4).
- Seo, S., Cheon, H., Kim, H., & Hyun, D. (2022). Structural Quality Metrics to Evaluate Knowledge Graph Quality. *arXiv:2211.10011*.
- Tan, J., et al. (2024). Towards Assessing the Quality of Knowledge Graphs via Differential Testing. *IST*, 174, 107521.
- Zaveri, A., et al. (2015). Quality Assessment for Linked Data: A Survey. *Semantic Web*, 7(1), 63–93.
- Zhang, Y., & Xiao, G. (2024). How to Implement a Knowledge Graph Completeness Assessment with the Guidance of User Requirements. *JSEE*, 35(3), 679–688.
- Zhu, R., et al. (2023). Assessing the Quality of a Knowledge Graph via Link Prediction Tasks. *NLPIR*, 124–129.

---

## 4. Acceptance Criteria

- [ ] `GraphDataProfiler` computes Seo et al. (2022) schema utilization ratios and property-graph attribute default-collapse diagnostics deterministically with zero gold standard and zero LLM calls.
- [ ] `ConcisenessEvaluator` penalizes injected duplicate/paraphrase nodes and `RELATED_TO` clutter while rewarding salient consolidated graphs.
- [ ] `RIDERecoveryEvaluator` executes deterministic holdout recovery over synthetic graphs, and `DifferentialComparisonEvaluator` surfaces systematic cross-run disagreements via `GraphAlignment` (`ABECTO` style).
- [ ] `CompletenessProfileEvaluator` reports all 7 Issa et al. (2021) sub-types (including bilingual DE/EN labeling completeness) and `VersionEvolutionEvaluator` tracks syntactic/semantic deltas across `parent_run_id` chains.
