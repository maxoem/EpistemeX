# [ISSUE-132] Statistical Inference, Bilingual DE/EN Benchmarks, Krippendorff's $\alpha$ & Asymptotic Performance Suite

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-132` |
| **Domain / Category** | `15-Scientific Evaluation & Benchmarking` (`WP-6` — Statistical Rigor, Bilingual Corpora & Performance Profiling) |
| **Target Package(s)** | `packages/episteme-eval/` (`statistics/`, `benchmarks/`, `tests/performance/`), `datasets/`, `docs/research/` |
| **Priority** | **High** (Required for Publication-Grade Statistical Claims, GER/ENG Validation & Scaling Verification) |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-129](ISSUE-129-domain-evaluators-kg-argumentation-theorynet-and-calibration.md), [ISSUE-131](ISSUE-131-controlled-baselines-stage-ablation-and-end-to-end-robustness.md) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Execution Plan (`WP-6`)](EXECUTION-PLAN.md) |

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
   - **Paired Bootstrap Confidence Intervals:** Non-parametric paired bootstrap resampling ($B = 10{,}000$, seeded RNG) over document/query/subgraph evaluation units computing 95% percentile and BCa `ConfidenceInterval`s on metric values and pairwise $\Delta = M_B - M_A$ (Efron & Tibshirani, 1993).
   - **Paired Approximate Randomization Test:** Exact/Monte-Carlo sign-flip permutation $p$-values over per-instance score vectors (Yeh, 2000; Dror et al., 2018), plus **McNemar's test** for binary classification/verification decisions.
   - **Multiple-Testing Control:** **Holm-Bonferroni** step-down $p$-value adjustment (Holm, 1979) across evaluated metric families; `winner` is declared *only* when `adjusted_p_value < alpha` (default `0.05`), otherwise `"inconclusive (n.s.)"`.
   - **Multi-Seed Aggregation:** Aggregates $k \ge 3$ stochastic LLM decoding runs (`mean`, `std_dev`, min/max envelope, and prompt-cache hit breakdown).
2. **`InterAnnotatorAgreement` (`agreement.py`):**
   - Implements **Krippendorff's $\alpha$** (Krippendorff, 2011) supporting nominal (taxonomy/polarity labels), ordinal/interval (`EvaluationRubric` scores), and character-span overlap / Jaccard distance matrices over `EvaluationJudgment` records, handling missing data and $m \ge 2$ raters natively, alongside pairwise Cohen's $\kappa$.

### 2.2 Dual-Regime STNB, Bilingual DE/EN Gold Benchmarks & Official Adapters (`episteme_eval/benchmarks/`)

1. **Explicit Dual-Regime STNB Loader (`structuralist.py`):**
   - `regime="oracle_span"`: Emits isolated `verbatimQuote` chunks (strictly labeled `evaluation_regime="oracle_span"` in `ProvenanceBinding` to isolate pure L3/L4 abstraction accuracy).
   - `regime="full_document_haystack"` **(New Default)**: Loads the unabridged primary source document (e.g., `newton_principia_1687.txt` or stand-off verified local text via `scripts/fetch_stnb_corpora.py`) so Stage 1 (`SemanticChunker`) segments the raw text from scratch, testing distraction rejection, entity linking across chapters, and chunk-boundary resilience.
2. **Curated Public-Domain German (DE) Gold Theory-Net Benchmarks (`datasets/`):**
   - Ship at least **two complete, unabridged public-domain German STNB benchmarks** (JSON-LD envelope + bundled public-domain `.txt` source + German competency queries `.yaml`):
     - `stnb_kant_kdrv_aesthetik_1787_de.jsonld` (Kant, *Kritik der reinen Vernunft* B-Edition, Transcendental Aesthetic — formal philosophical argument hypergraph + `EntityConception` disambiguation),
     - `stnb_freud_unbewusste_1915_de.jsonld` or `stnb_wundt_grundriss_1896_de.jsonld` (following Balzer & Marcou, 1989 / Westmeyer, 1989 structuralist reconstructions).
3. **Official Peldszus & Stede Bilingual DE/EN Adapter (`arg_microtexts.py`):**
   - Parse the official Peldszus & Stede (2015) XML (`.xml` GraPat `edu`/`adu`/`edge` with `sup`, `reb`, `und`, `add` linked-premise hyperedges!) across both `corpus/de/` and `corpus/en/` splits without arbitrary `limit=5` truncation, preserving reified multi-premise `add` edges for `ArgumentHypergraphEvaluator`.

### 2.3 Empirical Performance, Memory & Pareto Profiling Suite (`packages/episteme-eval/tests/performance/`)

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

---

## 3. References

- Balzer, W., & Marcou, P. C. (1989). Freud's Conception of the Unconscious: A Structuralist Reconstruction. *Philosophy of Science*, 56(4), 585–607.
- Dror, R., Baumer, G., Shlomov, S., & Reichart, R. (2018). The Hitchhiker's Guide to Testing Statistical Significance in Natural Language Processing. *ACL*, 1383–1392.
- Efron, B., & Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall/CRC.
- Holm, S. (1979). A Simple Sequentially Rejective Multiple Test Procedure. *Scandinavian Journal of Statistics*, 6(2), 65–70.
- Krippendorff, K. (2011). Computing Krippendorff's Alpha-Reliability. *Annenberg School for Communication*.
- Peldszus, A., & Stede, M. (2015). Joint Prediction in MST-Style Discourse Parsing for Argumentation Mining. *EMNLP*, 938–948.
- Westmeyer, H. (Ed.). (1989). *Psychological Theories from a Structuralist Point of View*. Springer-Verlag.
- Yeh, A. (2000). More Accurate Tests for the Statistical Significance of Result Differences. *COLING*, 947–953.

---

## 4. Acceptance Criteria

- [ ] `StatisticalComparisonEngine` computes deterministic paired bootstrap 95% CIs ($B=10{,}000$), approximate randomization $p$-values, and Holm-Bonferroni adjusted significance verdicts, tested against analytical/synthetic distributions.
- [ ] `InterAnnotatorAgreement` matches textbook Krippendorff (2011) reference examples to $\le 10^{-4}$ across nominal, interval, and missing-rater matrices.
- [ ] `load_structuralist_benchmark` defaults to `full_document_haystack` when full source text is available and tags `oracle_span` runs explicitly; at least two public-domain German (`DE`) gold Theory-Net benchmarks are bundled and tested offline; `arg_microtexts.py` parses real Peldszus & Stede XML (`sup`, `reb`, `und`, `add`).
- [ ] `tests/performance/` executes deterministic `pytest-benchmark` + `tracemalloc` scaling checks for CSLS/$K_{\text{eff}}$, Leiden, D-QBAF ODE solvers, and Hungarian alignment.
- [ ] Zero references to non-existent benchmark scripts or legacy paths remain in `docs/research/`, and `rtk uv run zensical build --strict` passes with zero warnings.
