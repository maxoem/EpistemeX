# Evaluation Methodology

This document establishes the theoretical grounding and formal specification of Episteme's **contract-driven hexagonal evaluation methodology** (`episteme-contracts` + standalone `packages/episteme-eval/`).

---

## Core Architectural & Scientific Principles

Evaluating neuro-symbolic Theory Graphs extracted from scholarly literature requires separating **graph correspondence** from **downstream scoring**, enforcing **exact-match and token-overlap anchors** alongside **calibrated semantic matching**, and backing every comparative claim with **cluster-level statistical inference**:

1. **Seven Narrow SRP Role Views (`episteme_contracts.protocols.evaluation`):** Evaluators never accept untyped `Any` payloads or mutable database handles. Hydrated runs expose seven read-only role views: `GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, `RetrievalView`, and `TemporalTrajectoryView`.
2. **First-Class 3-Pass Bipartite `GraphAlignment` (`alignment/`):** Correspondence is computed once via exact cardinality-prioritized Kuhn-Munkres assignment (`scipy.optimize.linear_sum_assignment`; Kuhn, 1955) across Pass 1 (nodes $\pi_V$), Pass 2a (first-order edges/hyperedges $\pi_E$), and Pass 2b (higher-order `UNDERCUTS`/`BACKS` edges $\pi_{E^{(2)}}$), emitting both graph-consistent and standalone contextualized triple alignments (plus unthresholded continuous assignments).
3. **Anti-Circularity & Non-LLM Layer 3–4 Evaluation:** Evaluators never use the evaluated pipeline's own `DecisionEngine` inside open-world grounding sieves (Yuan et al., 2026; Kropshofer & Wöß, 2026) and strictly prohibit LLM-as-a-Judge for Layer 3/4 argumentative validity or theoretical tenability (Haurel, Brun, & d'Aquin, 2026).

---

## Evaluation Domains & Implemented Scorers (`episteme_eval/evaluators/`)

| Domain / Layer | Role View | Implemented Evaluators (`episteme_eval/evaluators/`) | Primary Metrics & Guarantees |
| :--- | :--- | :--- | :--- |
| **1. Span Grounding (L1 $\leftrightarrow$ L2/L3)** | `GroundingView` | `MultiModalGroundingEvaluator` (`grounding.py`) | $AG_{\text{IoU}}$, Verbatim Quote Faithfulness, Boundary-Split Error |
| **2. Knowledge Graph & Consolidation (L2)** | `KnowledgeGraphView` | `StrictExactTripleEvaluator`, `TokenOverlapTripleScorer`, `SemanticTripleAlignScorer`, optional `[bertscore]` `LiteratureGBSEvaluator`, `GraphEditRateScorer`, `PolarityConcordanceEvaluator`, `ConsolidationClusterEvaluator`, `GraphHealthCheck`, `SchemaDefaultCollapseCheck` (`knowledge_graph.py`) | Exact `T-F1` / `G-F1`, deterministic Token-Overlap Soft $F_1$, unthresholded & topic-disjoint ROC-AUC calibrated Soft $F_1$, `SER`/`OR` + `empty_prediction_rate` + `directionality_inversion_rate` + `NLIVerifier` `core_only_owa` sieve + functional-only PCA, B-Cubed/V-Measure |
| **3. Argument Hypergraph (L3)** | `ArgumentGraphView` | `ArgumentHypergraphEvaluator` (`argument_hypergraph.py`), `ClassificationConfusionEvaluator` (`confusion.py`), `CalibrationEvaluator` (`calibration.py`) | ADU $F_1$, gold-stratified ASPIC+ Undermining/Rebuttal/Undercutting $F_1$, Enthymeme Recovery, Hyperedge Jaccard $F_1$, D-QBAF $\tau^*$ concordance, 4-class `IntensionalMode`, $(K+2)\times(K+2)$ `OMITTED`/`SPURIOUS` confusion + Gorodkin MCC, alignment-backed ECE/ACE/Brier |
| **4. Theory-Net & Equilibrium (L3/L4)** | `TheoryNetView` | `StructuralistSubsumptionEvaluator`, `SpecializationPosetEvaluator`, `ReferenceFreeVirtueEvaluator` (`theory_net.py`) | Bourbaki `component_completeness` ($\mathcal{M}_p, \mathcal{M}, \mathcal{M}_{pp}, GC, I_0$), $AOR$, $PFS$, poset $F_1$, D-QBAF $\tau^*$ convergence & $Z_1$ empirical grounding |
| **5. Conformal Cascades** | `CascadeView` | `ConformalCascadeEvaluator` (`conformal.py`) | Uncensored topic-disjoint marginal & Mondrian stratum coverage ($n_g \ge n_{\min}$ guard), 1-per-doc Clopper-Pearson & cluster bounds, IPW bias |
| **6. Extrinsic IR & 5-Condition Graph-QA** | `RetrievalView` | `SubgraphRetrievalEvaluator` (`retrieval.py`), `GraphQAReasoningEvaluator` (`graph_qa.py`) | Alignment-mapped MRR, nDCG@$k$, HitRate@$k$, Recall@$k$, span containment parity; 5-condition $\Delta_{\text{mem}}, \Delta_{\text{RAG}}, \Delta_{\text{L3-L2}}$, `graph_extraction_loss` vs. `oracle_passage_gap`, claim-scoped $S_{\text{con}}$ |
| **7. Cost, Latency & Pareto Efficiency** | Multi-Run `EvaluationReport` / `ParetoRunPoint` *(with `TemporalTrajectoryView` provenance)* | `ParetoEfficiencyEvaluator` (`statistics/pareto.py`) | Non-dominated Pareto frontier over `(Accuracy, USD Cost, Wall-Clock, Peak RAM)`, normalized 2D hypervolume |

---

## Rejection of Legacy Flaws (Methodological Guardrails)

1. **Retiring Uncalibrated `0.95` Bi-Encoder "GM-GBS" & Mixed-Denominator `Hall_Rate`:**
   Legacy predicate-only greedy matching at `0.95` cosine similarity is replaced by 1-to-1 Kuhn-Munkres alignment over verbalized `(premises, predicate, target)` tuples (`OptimalBipartiteTripleAligner`). `StrictExactTripleEvaluator` (`T-F1`, `G-F1`) and `TokenOverlapTripleScorer` anchor `SemanticTripleAlignScorer` (which reports both unthresholded continuous Soft $F_1$ and topic-disjoint ROC-AUC calibrated Soft $F_1$), while true token-level `G-BS` / `GM-GBS` (Saha et al., 2021; Han et al., 2023; Ghanem & Cruz, 2025) lives in optional `LiteratureGBSEvaluator` under `episteme-eval[bertscore]`. `GraphEditRateScorer` replaces mixed-denominator `Hall_Rate` and $O(n!)$ OEP with `SER`/`OR` plus mandatory `empty_prediction_rate`, `schema_parse_failure_rate`, and `directionality_inversion_rate`.
2. **Pre-Stage-1 Perturbations & Real Same-Backbone Baselines:**
   Robustness (`EndToEndRobustnessRunner` in `orchestration/robustness.py`) perturbs raw `L1Document`/`L1Chunk` text *before* Stage 1 and re-runs the pipeline (`source_fingerprint` lineage). Tier-1 controlled baselines (`baselines/tier1_same_backbone.py`) inject the exact same `ModelPorts` (`StructuredLLM`) rather than heuristic regex stubs, while cross-domain metric aliasing raises `ComparisonCommensurabilityError`.
3. **5-Condition Schema-Agnostic Graph-QA & Upper-Bound Decomposition:**
   `GraphQAReasoningEvaluator` compares `ClosedBookZeroContextRetriever`, `DenseChunkContextRetriever`, `KnowledgeGraphSubgraphRetriever`, `TheoryGraphSubgraphRetriever`, and `GoldGraphOrOracleRetriever` at strict `tiktoken` parity $B_{\text{ctx}}$, decomposing `graph_extraction_loss` vs. `oracle_passage_gap` and measuring symbolic-to-reader consistency $S_{\text{con}}$ over `ClosedBook`-stratified (QASPER/MuSiQue) and post-cutoff/counterfactual corpora (Kabal et al., 2026; Wu et al., 2026).

---

## Statistical Inference & Human Agreement (`episteme_eval/statistics/`)

* **Document/Query-Level Cluster Block Bootstrap (`StatisticalComparisonEngine`):**
  Computes 95% cluster block bootstrap confidence intervals ($B = 10{,}000$; Efron & Tibshirani, 1993) over independent **document or query clusters**—never triple-level resampling. Pooled corpus micro-metrics (`micro_f1`, `ser`, `ece`, `mcc`) re-aggregate per-cluster sufficient statistics (`(TP_d, FP_d, FN_d)`, confusion matrices, calibration pairs) on every resample.
* **$N < 20$ Low-Power Guardrail:**
  When cluster count $N < 20$, `StatisticalComparisonEngine` sets `low_power = True`, **disables BCa bootstrap**, suppresses winner claims (`"inconclusive (low_power)"`), and notes the exact sign-flip floor $p_{\min} = 2^{1-N}$ (for $N \le 5$, $p_{\min} \ge 0.0625 > 0.05$).
* **Significance & Multiplicity Control:**
  Paired cluster-level approximate/exact randomization tests (Yeh, 2000; Dror et al., 2018), McNemar's test, Holm-Bonferroni step-down adjustment (Holm, 1979), and $k \ge 3$ multi-seed aggregation.
* **Krippendorff's $\alpha$ & Unitizing $\alpha_U$ (`InterAnnotatorAgreement`):**
  Quantifies human scholar IAA across nominal, ordinal, interval, ratio, Jaccard, and character-continuum span annotations (Krippendorff, 2011), routing borderline nominal agreement ($0.67 \le \alpha < 0.80$) to committee adjudication while tracking pre-adjudication scholar ceilings on STNB.

---

## References

* Bhattacharjee, D., & Anand, A. (2025). From Argumentative Text to Argument Knowledge Graph: A New Framework for Structured Argumentation. *arXiv:2506.00713*. *(Background on argument-graph hyperedge modeling.)*
* Bourigault, P., Ji, X., Zimmer, M., Tutunov, R., & Bou-Ammar, H. (2026). Risk-Controlled Lean-as-Judge for Natural-Language Mathematical Reasoning. *arXiv:2605.28365*. *(Horizon-2 selective Lean verification risk control.)*
* Dror, R., Baumer, G., Shlomov, S., & Reichart, R. (2018). The Hitchhiker's Guide to Testing Statistical Significance in Natural Language Processing. *ACL*, 1383–1392.
* Efron, B., & Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall/CRC.
* Ghanem, H., & Cruz, C. (2025). Enhancing Knowledge Graph Construction: Evaluating with Emphasis on Hallucination, Omission, and Graph Similarity Metrics. *arXiv:2502.05239*.
* Han, J., Collier, N., Buntine, W., & Shareghi, E. (2023). PiVe: Prompting with Iterative Verification Improving Graph-Based Generative Capability of LLMs. *arXiv:2305.12392*.
* Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework for Generated Formal Knowledge. *Joint Proceedings of LLMS4KGOE 2026 & ELMKE 2026 (CEUR-WS Vol. 4246)*, 177–191.
* Holm, S. (1979). A Simple Sequentially Rejective Multiple Test Procedure. *Scandinavian Journal of Statistics*, 6(2), 65–70.
* Kabal, O., Harzallah, M., Guillet, F., Takeda, H., & Ichise, R. (2026). A Unified Benchmark for Evaluating Knowledge Graph Construction Methods and Graph Neural Networks. *arXiv:2605.05476*.
* Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability. *Annenberg School for Communication*.
* Kropshofer, J., & Wöß, W. (2026). An Analysis of Quality Assessment Methods for Knowledge Graphs (*ACM SAC 2026*, `doi:10.1145/3748522.3779741`) & Knowledge Graph Quality Revisited: Recent Methods, Emerging Trends, and Open Challenges (*ACM SIGAPP Applied Computing Review*, 26(3)).
* Kuhn, H. W. (1955). The Hungarian Method for the Assignment Problem. *Naval Research Logistics Quarterly*, 2(1–2), 83–97.
* Saha, S., Yadav, P., Bauer, L., & Bansal, M. (2021). ExplaGraphs: An Explanation Graph Generation Task for Structured Commonsense Reasoning. *EMNLP*.
* Wu, J., Zhao, Y., Liao, Z., & Liu, M. (2026). A survey on knowledge graph-augmented large language model reasoning: theoretical challenges, technical pathways, and evolutionary logic. *Knowledge and Information Systems*, 68(1), 261 (`doi:10.1007/s10115-025-02689-8`).
* Yeh, A. (2000). More Accurate Tests for the Statistical Significance of Result Differences. *COLING*, 947–953.
* Yuan, J., Luo, X., Yin, Y., Zhang, J., Dong, W., Zhao, L., & Yu, H. (2026). Optimizing knowledge bias: An adaptive correction method for open knowledge graph construction. *Neurocomputing*, 667, 132262 (`doi:10.1016/j.neucom.2025.132262`).

---

## Related Documentation

* **Evaluation Harness Architecture**: [Evaluation Harness](evaluation_harness.md)
* **Structuralist Benchmark (STNB)**: [Structuralist Theory-Net Benchmark](structuralist_theory_benchmark.md)
* **Dataset Portfolio & Strategies**: [Datasets Strategy](datasets.md)
* **Empirical Construction Metrics**: [Empirical Metrics & Validation](metrics.md)
* **Epistemic Metrics Suite (5 Pillars)**: [Theory Metrics Overview](../concepts/theory/metrics/index.md)
