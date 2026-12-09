# Empirical Metrics & Validation

This document specifies the quantitative metrics implemented in `packages/episteme-eval/` (`episteme_eval.evaluators`, `episteme_eval.alignment`, `episteme_eval.statistics`) across all seven SRP role-view domains.

> **Theory Graph & Formal Metrics:** Formal epistemic metrics (Schurz empirical content/unification, Lakatosian degeneration index, D-QBAF gradual semantics, and Thagard coherence) live in `packages/epistemetrics/` and are documented in [Theory Metrics Overview](../concepts/theory/metrics/index.md).

---

## Metric Taxonomy & Domain Scoping

Every `MetricValue` carries an explicit `EvaluationDomain` preventing cross-domain metric aliasing (`ComparisonCommensurabilityError` in `EvaluationComparator` and `StatisticalComparisonEngine`).

| Domain (`EvaluationDomain`) | Canonical Evaluator(s) | Implemented Metrics |
| :--- | :--- | :--- |
| **`SPAN_GROUNDING`** | `MultiModalGroundingEvaluator` (`grounding.py`) | `ag_iou`, `verbatim_quote_faithfulness`, `chunk_boundary_split_error_rate` |
| **`KNOWLEDGE_GRAPH`** | `StrictExactTripleEvaluator`, `TokenOverlapTripleScorer`, `SemanticTripleAlignScorer`, `LiteratureGBSEvaluator` (`[bertscore]`), `GraphEditRateScorer`, `PolarityConcordanceEvaluator`, `ConsolidationClusterEvaluator`, `GraphHealthCheck`, `SchemaDefaultCollapseCheck` (`knowledge_graph.py`) | Exact `t_f1` (`T-F1`), `g_f1` (`G-F1`), `token_overlap_soft_f1`, continuous & calibrated `soft_f1`, token-level `g_bs` / `gm_gbs`, `ser` / `omission_rate` / `empty_prediction_rate` / `schema_parse_failure_rate` / `directionality_inversion_rate`, B-Cubed / V-Measure, `s_used` |
| **`ARGUMENT_HYPERGRAPH`** | `ArgumentHypergraphEvaluator` (`argument_hypergraph.py`), `ClassificationConfusionEvaluator` (`confusion.py`), `CalibrationEvaluator` (`calibration.py`) | ADU $F_1$, ASPIC+ Undermining / Rebuttal / Pass-2b Undercutting $F_1$, Enthymeme Recovery, Hyperedge Jaccard $F_1$, D-QBAF $\tau^*$ concordance, `matthews_corrcoef` (Gorodkin), `cohens_kappa`, `ece`, `ace`, `brier_score` |
| **`THEORY_NET`** | `StructuralistSubsumptionEvaluator`, `SpecializationPosetEvaluator`, `ReferenceFreeVirtueEvaluator` (`theory_net.py`) | `component_completeness` ($\mathcal{M}_p, \mathcal{M}, \mathcal{M}_{pp}, GC, I_0$), `aor`, `pfs`, `edge_fidelity`, `is_subsumed`, `poset_f1`, `qbaf_converged`, `z1_empirical_content_ratio` |
| **`VERIFICATION_CASCADE`** | `ConformalCascadeEvaluator` (`conformal.py`) | Uncensored marginal & Mondrian stratum miscoverage, `coverage_gap`, singleton fast-exit & false-accept rates, IPW miscoverage, Clopper-Pearson & cluster bounds |
| **`EXTRINSIC_RETRIEVAL`** | `SubgraphRetrievalEvaluator` (`retrieval.py`), `GraphQAReasoningEvaluator` (`graph_qa.py`) | Alignment-mapped `mrr`, `ndcg_at_k`, `hit_rate_at_k`, `recall_at_k`, span-containment parity; 5-condition $\Delta_{\text{mem}}, \Delta_{\text{RAG}}, \Delta_{\text{L3-L2}}$, `graph_extraction_loss`, `oracle_passage_gap`, `s_con`, RAG Triad |
| **`SYSTEM_PERFORMANCE`** | `ParetoEfficiencyEvaluator` (`statistics/pareto.py`) | `pareto_frontier_size`, `pareto_frontier_ratio`, `pareto_hypervolume_2d`, marginal cost per accuracy |

---

## Core Metric Formulations

1. **Exact & Token-Overlap Anchors (`StrictExactTripleEvaluator`, `TokenOverlapTripleScorer`):**
   - `T-F1` / `G-F1`: Exact normalized `(subject, predicate, object)` and full graph-consistent match $F_1$.
   - `TokenOverlapTripleScorer`: Deterministic token Jaccard continuous and $\ge 0.50$ soft $F_1$ with zero embedding calls.
2. **Calibrated Semantic Soft Matching & Optional BERTScore:**
   - `SemanticTripleAlignScorer` computes 1-to-1 Hungarian assignment (`OptimalBipartiteTripleAligner`) over verbalized `(premises, predicate, target)` tuples, emitting both unthresholded continuous Soft $F_1$ and topic-disjoint ROC-AUC calibrated Soft $F_1$.
   - Optional `LiteratureGBSEvaluator` (`episteme-eval[bertscore]`) implements token-level `G-BS` and graph-level `GM-GBS` (> 0.95) for direct literature parity (Saha et al., 2021; Han et al., 2023; Ghanem & Cruz, 2025).
3. **Graph Edit Rates & Open-World Grounding (`GraphEditRateScorer`):**
   - Reports Semantic Edit Rate (`SER`), Omission Rate (`OR`), mandatory `empty_prediction_rate`, `schema_parse_failure_rate`, and `directionality_inversion_rate`.
   - Under `core_only_owa`, evaluates unmatched predictions through deterministic substring verification plus an injected external frozen 3-class `NLIVerifier` (forbidding circular `DecisionEngine` self-validation).
4. **Multiclass Confusion & Faithfulness (`ClassificationConfusionEvaluator`):**
   - Emits both conditioned $K \times K$ and unconditioned $(K+2) \times (K+2)$ matrices with explicit `OMITTED`/`SPURIOUS` margins, `aligned_recall_coverage`, Gorodkin MCC, Cohen's $\kappa$, and $2 \times 2$ reasoning-faithfulness matrices.

---

## Related Documentation

* **Evaluation Methodology**: [Evaluation Methodology](evaluation_methodology.md)
* **Evaluation Harness**: [Evaluation Harness](evaluation_harness.md)
* **Datasets Strategy**: [Datasets Strategy](datasets.md)
* **Structuralist Benchmark (STNB)**: [STNB Specification](structuralist_theory_benchmark.md)
