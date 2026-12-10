# [ISSUE-132] Statistical Inference, Bilingual DE/EN Benchmarks, Krippendorff's $\alpha$ & Asymptotic Performance Suite

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-132` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-6` — Statistical Rigor, Bilingual Corpora & Performance Profiling) |
| **Target Package(s)** | `packages/episteme-eval/` (`statistics/`, `benchmarks/`, `tests/performance/`), `datasets/`, `docs/research/` |
| **Priority** | **High** (Required for Publication-Grade Statistical Claims, GER/ENG Validation & Scaling Verification) |
| **Status** | `Implemented (Phase A)` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-129](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md), [ISSUE-131](ISSUE-131-controlled-baselines-stage-ablation-and-end-to-end-robustness.md) |
| **Governing ADR & Plan** | [ADR-0027 (Accepted)](../../docs/adr/0027-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-6`)](EXECUTION-PLAN.md) |

---

## 1. Architectural & Scientific Problem Statement

Four scientific validity gaps currently separate Episteme's evaluation suite from peer-reviewed NLP, Knowledge Graph, and Philosophy-of-Science publication standards:

1. **Zero Statistical Uncertainty or Hypothesis Testing:**
   [`comparison.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/comparison.py#L124-L150) declares a `"winner"` from single-run point estimates (`val_b != val_a`) without multi-seed variance, paired bootstrap confidence intervals, significance $p$-values, or multiple-hypothesis correction—directly violating [`evaluation_methodology.md`](../../docs/research/evaluation_methodology.md#L201-L202). Similarly, Krippendorff's $\alpha$ is mandated in [`evaluation_methodology.md`](../../docs/research/evaluation_methodology.md#L117) and [`structuralist_theory_benchmark.md`](../../docs/research/structuralist_theory_benchmark.md#L184-L186) ($\alpha \ge 0.80$) yet is completely unimplemented in code.
2. **Oracle-Span Leakage & Missing German (DE) Gold Benchmarks:**
   - [`load_structuralist_benchmark`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/benchmarks/structuralist.py#L126-L141) constructs `L1Chunk` inputs solely from pre-isolated gold `verbatimQuote` strings, stripping away 90%+ of surrounding non-axiomatic prose and eliminating Stage-1 chunking boundary errors.
   - Despite GER/ENG scientific philosophy being Episteme's primary domain ([`AGENTS.md` §1](../../AGENTS.md)) and [`datasets.md`](../../docs/research/datasets.md#L34-L38) citing German benchmarks (`Freud 1915`, `Wundt 1896`, `Arg-Microtexts`, `philosophenlexikon.py`), **zero German gold benchmark files exist in the repository**, and [`arg_microtexts.py`](../../packages/episteme-pipeline/src/episteme_pipeline/evaluation/benchmarks/arg_microtexts.py#L51-L79) parses a mock internal JSON schema (`limit=5`) rather than Peldszus & Stede's official bilingual XML/brat corpus.
3. **Unverified Asymptotic Performance & Pareto Claims:**
   [`docs/architecture/runtime_analysis.md`](../../docs/architecture/runtime_analysis.md) states sub-linear $O(E \cdot K_{\text{eff}}(E))$ CSLS/candidate bounds, $O(V \log V)$ Leiden fusion, and $O(T_{\text{ODE}} \cdot (|A_{\text{cyc}}| + |R_{\text{cyc}}|))$ cyclic D-QBAF convergence, yet no automated empirical latency/RAM benchmark suite tests these curves or guards against quadratic/memory regressions in CI.
4. **Documentation-to-Code Drift in `docs/research/`:**
   [`datasets.md`](../../docs/research/datasets.md) and [`reproducibility.md`](../../docs/research/reproducibility.md) reference non-existent adapter modules (`philpapers.py`, `sep.py`, `conll_adapted.py`) and obsolete CLI paths (`pipeline/pipeline.py`).

---

## 2. Concrete Deliverables

### 2.1 Statistical Comparison & Inter-Annotator Agreement Engine (`episteme_eval/statistics/`)

1. **`StatisticalComparisonEngine` (`bootstrap.py`):**
   - **Document/Query-Level Cluster Block Bootstrap Confidence Intervals:** Non-parametric paired **cluster block bootstrap** resampling ($B = 10{,}000$, seeded RNG) at the independent **document or query level** (strictly forbidding triple-level or intra-document atom resampling, which ignores intra-document correlation and produces artificially narrow CIs), computing 95% percentile and BCa `ConfidenceInterval`s on metric values and pairwise $\Delta = M_B - M_A$ (Efron & Tibshirani, 1993). For **macro-averaged** metrics, resample per-document score vectors; for **pooled corpus micro-metrics** (`micro-F1`, `ECE`, `MCC`, `SER`), each document cluster $d$ carries its **sufficient statistics** (`(TP_d, FP_d, FN_d)`, confusion matrix $C_d$, calibration `(p_i, y_i)` tuples) and every bootstrap resample or paired cluster swap re-aggregates the micro-metric from pooled sufficient statistics (never averaging per-document ratios).
   - **Explicit $N < 20$ Low-Power Guardrail:** When the number of independent evaluation units (documents/queries) is $N < 20$ (e.g., on specialized STNB case studies), automatically sets `low_power = True`, **disables BCa bootstrap** (whose bias/acceleration estimates degrade at small $N$), and reports multi-seed mean $\pm$ SD alongside exact sign-flip permutation $p$-values where sample size permits (explicitly noting that for $N \le 5$, the minimum possible two-sided exact sign-flip $p$-value is $2^{1-N} \ge 0.0625 > 0.05$).
   - **Paired Approximate Randomization Test:** Exact/Monte-Carlo cluster-level sign-flip permutation $p$-values over per-document/query sufficient statistics (Yeh, 2000; Dror et al., 2018), plus **McNemar's test** for binary classification/verification decisions.
   - **Multiple-Testing Control:** **Holm-Bonferroni** step-down $p$-value adjustment (Holm, 1979) across evaluated metric families; `winner` is declared *only* when `adjusted_p_value < alpha` (default `0.05`) and `not low_power`, otherwise `"inconclusive (n.s.)"` or `"inconclusive (low_power)"`.
   - **Multi-Seed Aggregation:** Aggregates $k \ge 3$ stochastic LLM decoding runs (`mean`, `std_dev`, min/max envelope, and prompt-cache hit breakdown).
2. **`InterAnnotatorAgreement` (`agreement.py`):**
   - Implements **Krippendorff's $\alpha$** (Krippendorff, 2011) supporting nominal (taxonomy/polarity labels), ordinal/interval (`EvaluationRubric` scores), and character-span overlap / Jaccard distance matrices over `EvaluationJudgment` records, handling missing data and $m \ge 2$ raters natively, alongside pairwise Cohen's $\kappa$.

### 2.2 Three-Tiered Benchmark Portfolio (`episteme_eval/benchmarks/`)

Self-authored Theory-Net benchmarks alone cannot substantiate community-level SOTA claims, while isolated component benchmarks alone do not prove end-to-end resilience against cross-layer error propagation. Episteme therefore enforces a **Three-Tiered Benchmark Portfolio**:

1. **Tier 1 — Component-Isolated External Public Benchmarks (Primary Credibility Proof, $N \ge 100$, Closed `SchemaConfig`):**
   Injects each benchmark's official ontology as a closed `SchemaConfig` (holding pipeline architecture and prompt templates frozen) and reports both strict exact-match (`T-F1`, `G-F1`, strict span NER/RE $F_1$) and calibrated soft metrics:
   - **L2 KG, Cross-Sentence RE & Consolidation:**
     - Full **SciERC** test split (100 abstracts; removing legacy `limit=5` in `scierc.py`).
     - **Re-DocRED** (Tan et al., 2022) — **general-domain (Wikipedia)** document-level cross-sentence relation extraction and coreference resolution directly stress-testing Stage 3 global relations and Stage 4 consolidation.
     - **Text2KGBench / KELM-sub** (Mihindukulasooriya et al., 2023; Han et al., 2023; Ghanem & Cruz, 2025) — explicitly scoped as a **Stage-2 sentence/short-paragraph ontology-conformance micro-benchmark**, enabling apples-to-apples T2KG comparison (including optional `[bertscore]` `G-BS`/`GM-GBS`) and **cross-schema generalization transfer** (`ISSUE-131 §2.5`).
   - **L3 Argumentation & Evidence Verification:**
     - Official **Peldszus & Stede (2015) Bilingual DE/EN Arg-Microtexts Adapter (`arg_microtexts.py`):** Parses official XML (`.xml` GraPat `edu`/`adu`/`edge` with `sup`, `reb`, `und`, `add` linked-premise hyperedges) across all 112 DE + 112 EN texts without `limit=5` truncation.
     - **AbstRCT** (Mayer et al., 2020) — **scientific biomedical RCT abstract argument graphs** (claims, evidence/premises, `support`/`attack` links), bridging short non-scientific microtexts and full scientific literature.
     - Full **SciFact** dev split (300 claims over 5,183 abstracts; removing legacy `limit=5` in `scifact.py`) — explicitly scoped as **Scientific Claim Verification & Rationale Grounding** rather than multi-node argument graph extraction.
2. **Tier 2 — End-to-End Schema-Agnostic Graph-QA (`ISSUE-134`):**
   - Validates the full L1→L4 pipeline end-to-end (detecting cross-stage error compounding) across 5 retriever conditions (including `GoldGraphOrOracleRetriever` $G_{\text{ref}}$ upper bound) and $S_{\text{con}}$ consistency, using **QASPER** (Dasigi et al., 2021) / **MuSiQue** empirically stratified by `ClosedBook` accuracy (`unmemorized_subset` vs. `overall`), and **post-cutoff (2025–2026) scientific papers or entity-anonymized counterfactual splits** for true zero-memorization claims.
3. **Tier 3 — Unabridged Structuralist STNB (DE/EN) Specialized L4 Case-Study Benchmark (`structuralist.py`):**
   - Explicitly framed as a **specialized L4 Bourbaki/Theory-Net structuralist benchmark** (not primary statistical proof of L2/L3 accuracy), injecting an explicit **Bourbaki `SchemaConfig`** (`PotentialModel`, `ActualModel`, `PartialPotentialModel`, `Constraint`, `Paradigm`, `TheoryElement`) so Stage 6/8 predicts Bourbaki classes directly rather than `DEFAULT_SCHEMA`'s L3 `ObservationUnit`/`TheoreticalHypothesis` taxonomy:
   - **`regime="oracle_span"`:** Isolated `verbatimQuote` chunks (`evaluation_regime="oracle_span"` in `ProvenanceBinding` to isolate L3/L4 abstraction).
   - **`regime="full_document_haystack"` *(New Default)*:** Replaces toy excerpts (such as the 65-line `newton_principia_1687.txt`) with genuinely **unabridged primary source texts** via `scripts/fetch_stnb_corpora.py`, testing Stage-1 chunking, distraction rejection, and cross-chapter linking.
   - **Curated Public-Domain German (DE) Gold Theory-Net Benchmarks (`datasets/`):** Ship at least **two complete, unabridged public-domain German STNB benchmarks** (`stnb_kant_kdrv_aesthetik_1787_de.jsonld` and `stnb_freud_unbewusste_1915_de.jsonld` or `stnb_wundt_grundriss_1896_de.jsonld`). Report **pre-adjudication scholar IAA** separately for nominal component-type classification ($\alpha \ge 0.80$, with $0.67 \le \alpha < 0.80$ routed to adjudication) and free-text unitizing span $\alpha_U$ as the **Human Performance Ceiling** alongside model scores. *(Software delivery of `WP-6` is decoupled from external multi-scholar annotation turnaround.)*

### 2.3 Parallel Engineering Track: Empirical Performance, Memory & Pareto Profiling (`packages/episteme-eval/tests/performance/`)
*(Tracked as an independent engineering CI guard rather than a blocker for scientific benchmark credibility.)*

1. **Deterministic Asymptotic Scaling Benchmarks (`pytest-benchmark` + `tracemalloc`):**
   - Parameterized synthetic graph/vector scaling suite over $N \in \{100, 1{,}000, 5{,}000\}$ nodes (runnable offline in `< 30s` without LLMs via `rtk uv run pytest -m benchmark`):
     - **Stage 3 & 4 Scaling:** Vectorized CSLS matrix + adaptive $K_{\text{eff}}(N) = \min(K_{\max}, \lceil \gamma\sqrt{N}\rceil)$ candidate generation vs. naive $O(N^2)$ pair enumeration (wall-clock ms + peak MiB).
     - **Stage 4 & 7 Clustering:** Clique-constrained connected components and `igraph` Hierarchical Leiden clustering throughput.
     - **Stage 8 Equilibrium Solvers:** Acyclic Kahn topological pass ($O(|A| + |R|)$) vs. cyclic SCC `RK45`/`Radau` ODE integration (`epistemetrics`) under adversarial dense/stiff attack cycles.
     - **Optimal Bipartite Alignment Scaling:** Blocked sparse vs. dense `OptimalBipartiteTripleAligner` latency and peak RAM.
2. **`ParetoEfficiencyEvaluator`:**
   - Computes multi-objective non-dominated Pareto frontiers across `(Primary Accuracy Metric, Estimated USD Cost, Wall-Clock Seconds, Peak Memory MiB)` over multi-run suites.

### 2.4 Documentation-to-Code Truth Audit (`docs/research/`)
- Reconcile [`datasets.md`](../../docs/research/datasets.md), [`evaluation_methodology.md`](../../docs/research/evaluation_methodology.md), [`evaluation_harness.md`](../../docs/research/evaluation_harness.md), [`structuralist_theory_benchmark.md`](../../docs/research/structuralist_theory_benchmark.md), and [`reproducibility.md`](../../docs/research/reproducibility.md) with actual implemented modules, CLI commands (`episteme-eval`), and dataset status badges (`Active` vs. `Planned`), verified by `uv run zensical build --strict`.
- Verify all 2025–2026 bibliographic references (`Haurel et al., 2026`, `Kabal et al., 2026`, `Kropshofer & Wöß, 2026`, `Bourigault et al., 2026`, `Bakker & de Boer, 2026`, `Yuan et al., 2026`, `Wu et al., 2026`) against published authors, arXiv/DOI identifiers, and exact metric claims (`AGENTS.md` §3) prior to copying them into ADRs, docstrings, or `docs/research/`.

---

## 3. References

- Al-Khatib, K., Hou, Y., Wachsmuth, H., Jochim, C., Bonin, F., & Stein, B. (2020). End-to-End Argumentation Knowledge Graph Construction. *AAAI*, 7367–7374.
- Balzer, W., & Marcou, P. C. (1989). Freud's Conception of the Unconscious: A Structuralist Reconstruction. *Philosophy of Science*, 56(4), 585–607.
- Dasigi, P., Lo, K., Beltagy, I., Cohan, A., Smith, N. A., & Gardner, M. (2021). A Dataset of Information-Seeking Questions and Answers Anchored in Research Papers (*QASPER*). *NAACL*, 4599–4610.
- Dror, R., Baumer, G., Shlomov, S., & Reichart, R. (2018). The Hitchhiker's Guide to Testing Statistical Significance in Natural Language Processing. *ACL*, 1383–1392.
- Efron, B., & Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall/CRC.
- Ghanem, H., & Cruz, C. (2025). *Enhancing Knowledge Graph Construction: Evaluating with Emphasis on Hallucination, Omission, and Graph Similarity Metrics*. arXiv:2502.05239.
- Han, J., Collier, N., Buntine, W., & Shareghi, E. (2023). PiVe: Prompting with Iterative Verification Improving Graph-Based Generative Capability of LLMs. *arXiv:2305.12392*.
- Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework for Generated Formal Knowledge. *ESWC 2026 Workshop on Evaluation of Language Models in Knowledge Engineering* (CEUR-WS Vol. 4246).
- Holm, S. (1979). A Simple Sequentially Rejective Multiple Test Procedure. *Scandinavian Journal of Statistics*, 6(2), 65–70.
- Kabal, O., Harzallah, M., Guillet, F., Takeda, H., & Ichise, R. (2026). A Unified Benchmark for Evaluating Knowledge Graph Construction Methods and Graph Neural Networks. *arXiv:2605.05476*.
- Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability. *Annenberg School for Communication*.
- Mayer, T., Cabrio, E., & Villata, S. (2020). Transformer-based Argument Mining for Healthcare Applications (*AbstRCT*). *ECAI*, 2108–2115.
- Mihindukulasooriya, N., Tiwari, S., Enguix, C. F., & Lata, K. (2023). Text2KGBench: A Benchmark for Ontology-Driven Knowledge Graph Generation from Text. *ISWC*, 247–265.
- Peldszus, A., & Stede, M. (2015). Joint Prediction in MST-Style Discourse Parsing for Argumentation Mining. *EMNLP*, 938–948.
- Tan, Q., He, R., Bing, L., & Ng, H. T. (2022). Revisiting DocRED — Addressing the False Negative Problem in Relation Extraction (*Re-DocRED*). *EMNLP*, 8472–8487.
- Westmeyer, H. (Ed.). (1989). *Psychological Theories from a Structuralist Point of View*. Springer-Verlag.
- Yeh, A. (2000). More Accurate Tests for the Statistical Significance of Result Differences. *COLING*, 947–953.

---

## 4. Acceptance Criteria

- [ ] `StatisticalComparisonEngine` computes deterministic **document/query-level cluster** paired bootstrap 95% CIs ($B=10{,}000$), approximate randomization $p$-values (pooling per-cluster sufficient statistics for micro-metrics `micro-F1`, `ECE`, `MCC`, `SER`), and Holm-Bonferroni adjusted significance verdicts, sets `low_power = True`, suppresses BCa when $N < 20$ (noting $p_{\min}=2^{1-N}$ for small $N$), and is tested against analytical/synthetic distributions.
- [ ] `InterAnnotatorAgreement` matches textbook Krippendorff (2011) reference examples to $\le 10^{-4}$ across nominal, interval, and missing-rater matrices.
- [ ] Tier 1 full-split adapters load complete **SciERC**, **Re-DocRED** (general-domain cross-sentence), **Text2KGBench / KELM-sub** (Stage-2 micro-benchmark), **AbstRCT** (biomedical argument graphs), **SciFact** (claim verification), and **Peldszus & Stede XML** (`sup`, `reb`, `und`, `add`, DE + EN) without `limit=5` truncation; Tier 2 loads `ClosedBook`-stratified **QASPER** / **MuSiQue** plus post-cutoff / counterfactual splits with `GoldGraphOrOracleRetriever` upper bound; Tier 3 `load_structuralist_benchmark` injects a Bourbaki `SchemaConfig` and defaults to genuinely unabridged `full_document_haystack` texts alongside at least two German (`DE`) gold Theory-Net benchmarks reporting pre-adjudication nominal $\alpha$ and unitizing span $\alpha_U$ as the Human Performance Ceiling (decoupling code merge from external scholar annotation turnaround).
- [ ] `tests/performance/` executes deterministic `pytest-benchmark` + `tracemalloc` scaling checks for CSLS/$K_{\text{eff}}$, Leiden, D-QBAF ODE solvers, and Hungarian alignment.
- [ ] Zero references to non-existent benchmark scripts or legacy paths remain in `docs/research/`, all 2025–2026 citations are verified against exact DOIs/arXiv IDs, and `rtk uv run zensical build --strict` passes with zero warnings.
