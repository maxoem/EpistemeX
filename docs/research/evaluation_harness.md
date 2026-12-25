# Technical Specification: Evaluation Harness (`episteme-eval`)

This document specifies the **contract-driven hexagonal evaluation harness** implemented in `packages/episteme-eval/` over pure schemas and role-view protocols in `episteme-contracts` and formal math in `epistemetrics`.

---

## Architecture & Package Isolation

* **Core `episteme-eval` (Zero Pipeline / LLM / Neo4j Imports):** Depends solely on `episteme-contracts`, `epistemetrics[contracts]`, `networkx`, `numpy`, `scipy`, `pyyaml`, and `tiktoken`. Any persisted run directory or external prediction JSON/JSON-LD can be hydrated and scored offline in milliseconds.
* **Optional Extras:** `[pipeline]` (live `PipelineBuilder` execution, `StageAblationOrchestrator`, `IncrementalIngestionRunner`, `CrossSchemaTransferRunner`, `EndToEndRobustnessRunner`, and same-backbone LLM/RAG baselines), `[nli]` (frozen 3-class `NLIVerifier`), `[bertscore]` (`LiteratureGBSEvaluator`), `[perf]` (`pytest-benchmark`), and Horizon-2 `[formal]` / `[worldmodel]` / `[measurements]`.

```mermaid
flowchart TD
    subgraph Hydration ["1. Zero-Pipeline Hydration (episteme_eval/hydration/)"]
        MR["RunManifestReader (JsonRunManifestReader / InMemory)"]
        AR["ArtifactReader (JsonArtifactReader / InMemory)"]
        PROJ["ArtifactStateProjector (episteme_contracts)"]
        SNAP["RunSnapshot (7 SRP Role Views + CostLatencyProfile)"]
        MR --> SNAP
        AR --> PROJ --> SNAP
    end

    subgraph Alignment ["2. 3-Pass Bipartite Alignment (episteme_eval/alignment/)"]
        ALIGNER["OptimalBipartiteTripleAligner / OptimalStructuralistAligner"]
        CACHE["GraphAlignmentCache (SHA-256 keyed)"]
        GA["GraphAlignment (Pass 1, Pass 2a, Pass 2b, Pass 3, Standalone)"]
        SNAP --> ALIGNER --> GA
        ALIGNER <--> CACHE
    end

    subgraph Scoring ["3. Observable Evaluators & Retrievers (episteme_eval/evaluators/)"]
        OBS["ensure_observable_evaluator() (contextvars EventEmitter)"]
        EVALS["KG, Argument, TheoryNet, Calibration, Conformal, Retrieval, 5-Condition Graph-QA"]
        GA --> EVALS
        OBS --> EVALS
    end

    subgraph Stats ["4. Cluster Statistics & Pareto (episteme_eval/statistics/)"]
        STAT["StatisticalComparisonEngine (Cluster Bootstrap, Yeh 2000, Holm-Bonferroni, N<20 Guard)"]
        IAA["InterAnnotatorAgreement (Krippendorff alpha & alpha_U)"]
        PARETO["ParetoEfficiencyEvaluator"]
        EVALS --> STAT --> REP["EvaluationReport / EvaluationComparison"]
        EVALS --> PARETO
    end
```

---

## Core Subsystems (`packages/episteme-eval/src/episteme_eval/`)

### 1. Port-Injected Run Hydration (`hydration/`)

* `RunSnapshotLoader(manifest_reader=..., artifact_reader=...)` projects persisted `RunManifest` (including `usage_summary` and `decision_metrics`) and artifact envelopes through `episteme_contracts.artifact_projection.ArtifactStateProjector` into an immutable `RunSnapshot`.
* Disk JSON readers (`JsonRunManifestReader`, `JsonArtifactReader`) are instantiated strictly at the composition root (`EvaluationSuiteBuilder.from_json_dirs(...)`).
* `InMemoryEmbeddingGraphReader` serves `RetrievalView` offline without Neo4j.

### 2. Dual-Mode 3-Pass Bipartite Aligner (`alignment/`)

* `OptimalBipartiteTripleAligner` computes cardinality-prioritized `scipy.optimize.linear_sum_assignment` across nodes ($\pi_V$), first-order edges/hyperedges ($\pi_E$), and higher-order undercutters/backers ($\pi_{E^{(2)}}$), emitting both graph-consistent and standalone contextualized triple alignments plus unthresholded assignments and Pass-3 `AttributeAgreementMatrix`.
* `OptimalStructuralistAligner` performs class-stratified Kuhn-Munkres alignment across Bourbaki classes ($\mathcal{M}_p, \mathcal{M}, \mathcal{M}_{pp}, GC, I_0, T$).
* `GraphAlignmentCache` caches immutable `GraphAlignment` artifacts by deterministic SHA-256 fingerprints (`view_fp`, `gold_fp`, `aligner_fp`, `curation_ledger_fp`).

### 3. Controlled Orchestration & Baselines (`orchestration/`, `baselines/`, `retrievers/`)

* `EvaluationSuiteBuilder`: Composes `RunSnapshotLoader`, observable aligners (`ensure_observable_aligner`), observable evaluators (`ensure_observable_evaluator`), and `EvaluationReport` provenance assembly (`ProvenanceBinding` + `CostLatencyProfile`).
* `EvaluationComparator` & `StatisticalComparisonEngine`: Enforces strict domain commensurability (`ComparisonCommensurabilityError`) and runs cluster-level paired bootstrap CIs, randomization tests, and Holm-Bonferroni correction.
* `StageAblationOrchestrator`: Executes paired `run_from_stage()` ablations via `PipelineBuilder` (reporting Oracle-Upstream vs. End-to-End Compounded scores).
* `IncrementalIngestionRunner`, `CrossSchemaTransferRunner`, & `EndToEndRobustnessRunner`: Test stream-vs-batch stability, frozen-prompt zero-tuning schema transfer, and pre-Stage-1 text perturbations.
* `baselines/`: Separates Tier-0 floors (`HeuristicClauseTripleFloor`, `LexicalBM25RetrievalFloor`) from Tier-1 same-`ModelPorts` baselines (`SinglePassStructuredLLMBaseline`, `FlatLLMOpenIEBaseline`, `DenseChunkRAGBaseline`) and external adapters (`ingest_external_baseline` for `KGGen`/`GT2KG`).
* `retrievers/`: Five equal-budget `ContextRetriever` conditions (`ClosedBookZeroContextRetriever`, `DenseChunkContextRetriever`, `KnowledgeGraphSubgraphRetriever`, `TheoryGraphSubgraphRetriever`, `GoldGraphOrOracleRetriever`).

---

## Programmatic & CLI Execution

### In-Memory Benchmark Verification

```python
import asyncio
from episteme_eval import (
    EvaluationSuiteBuilder,
    OptimalStructuralistAligner,
    StructuralistSubsumptionEvaluator,
    load_structuralist_benchmark,
)

gold_bundle = load_structuralist_benchmark(
    "datasets/stnb_freud_unbewusste_1915_de.jsonld",
    regime="full_document_haystack",
)
gold_view = gold_bundle.to_theory_net_view()
evaluator = StructuralistSubsumptionEvaluator(
    schema=gold_bundle.schema_config,
    aligner=OptimalStructuralistAligner(schema=gold_bundle.schema_config),
)
slice_result = asyncio.run(evaluator.evaluate(gold_view, gold_view))
```

### CLI & Performance Commands

```bash
# Inspect CLI options and verify an STNB benchmark & primary text offsets
rtk uv run episteme-eval --version
rtk uv run episteme-eval verify-stnb datasets/stnb_freud_unbewusste_1915_de.jsonld

# Verify STNB corpus SHA-256 digests and character anchors
rtk uv run python scripts/fetch_stnb_corpora.py --verify --corpus freud_unbewusste_1915_de

# Run offline asymptotic scaling & memory benchmarks
rtk uv run pytest -m benchmark
```

---

## Phased Benchmark Execution Protocol (`ISSUE-181`)

To prevent dev/test leakage, cross-regime comparisons, missing Oracle-ADU stratification, and incomplete Pareto/statistical reporting, benchmark runs execute strictly in three ordered phases validated by `BenchmarkSuiteConfig` (`episteme_eval.orchestration.protocol`) and summarized by `BenchmarkReportAggregator` (`episteme_eval.orchestration.report_aggregator`):

| Phase | Pipeline Factory (`episteme_eval.pipelines`) | Declarative Suite Specs (`benchmarks/`) | Key Metrics & Regime Rules |
| :--- | :--- | :--- | :--- |
| **Phase 1 — Knowledge Graph (Stages 1–5)** | `build_kg_benchmark_pipeline` | `benchmarks/redocred/benchmark.yaml`, `benchmarks/text2kgbench/benchmark.yaml`, `benchmarks/scierc/benchmark.yaml` | Exact `T-F1` / `G-F1`, `G-BS` / `GM-GBS`, `edge_micro_f1`, calibrated `Soft F1`, `SER`/`OR`, `directionality_inversion_rate`, B-Cubed/V-Measure. SciERC declares both `entity` and `mention` granularity modes; supervised span-taggers (`PL-Marker`, `PURE`) are isolated as `regime="supervised_upper_bound"`. |
| **Phase 2 — Argument Graph (Stages 1–7)** | `build_argument_benchmark_pipeline` | `benchmarks/arg_microtexts/benchmark.yaml`, `benchmarks/abstrct/benchmark.yaml`, `benchmarks/scifact/benchmark.yaml` *(bridge)* | Bilingual DE/EN ADU $F_1$, `SUPPORTS_ARG` / `ATTACKS` / `UNDERCUTS`, conjunctive `add` hyperedge Jaccard $F_1$, `intensional_mode_accuracy`, `attribution_accuracy`, plus Neoplasm test and Glaucoma/Mixed OOD splits on AbstRCT. **Mandatory Dual-Regime:** execute and report both `end_to_end` and `oracle_adu` via `StageAblationOrchestrator.run_oracle_vs_compounded`. |
| **Phase 3 — Theory-Net Foundation (Stages 1–8)** | `build_theorynet_benchmark_pipeline` | `QASPER` / `MuSiQue` (+ post-cutoff/counterfactual) & Tier-3 STNB (`Freud 1915 DE`, `Wundt 1896 DE`, `Newton CPM`, `Festinger & Carlsmith 1959`) | 5-condition equal-`tiktoken`-budget Graph-QA ($\Delta_{\text{mem}}, \Delta_{\text{RAG}}, \Delta_{\text{L3-L2}}$, `graph_extraction_loss`). Tier-3 STNB suites honor the $N < 20$ low-power guardrail (`case_study_low_power_framing=True`, qualitative error analysis + scholar IAA ceilings rather than asymptotic winner claims). |

### Declarative `benchmark.yaml` Suites & Prompt-Regime Governance

* Every suite ships a paired `prompt_lock.json` pinning the canonical `zero_tuning_schema_only` bundle (`benchmarks/shared/prompts_domain_neutral.yaml`, SHA-256 `44a3965a7d338a17bb33bd574ee0be0fff94db6cf8158f9dd4ed5502269a26ab`) and an optional `dev_adapted_preset` referencing suite-local `prompt_bundle.yaml`, `few_shots_dev.yaml`, and `baseline_prompt_bundle.yaml` for paired Tier-1 parity and $2 \times 2$ prompt-vs-architecture ablations (see [Evaluation Methodology](evaluation_methodology.md)).
* `resolve_prompt_governance(...)` and `validate_prompt_lock_preflight(...)` (`episteme_eval.orchestration.prompt_governance`) verify bundle digests, Tier-1 baseline parity, and strict disjointness between `few_shot_doc_ids` and target `test` split document IDs before execution.

### Academic Guardrails & Report Aggregation

* **Full-split discipline:** `protocol_mode="publication"` rejects any non-`null` `limit` truncation on `dataset` or `dataset.splits`.
* **Comparator regime separation:** `ComparatorSpec` forbids marking `regime="supervised_upper_bound"` references as `include_in_statistical_winner_table=True`; `BenchmarkReportAggregator` rejects any conflation inside same-regime `PerDocumentBenchmarkReport` rows and isolates supervised references in a separate Markdown section.
* **Backbone diversity & multi-seed stability:** Publication configs enforce $\ge 2$ distinct LLM backbones (frontier API + open-weights) and $k \ge 3$ distinct seeds when `execution.strict_guardrails=True`.
* **Low-power guardrail ($N < 20$):** `BenchmarkReportAggregator` flags `low_power=True`, marks CIs with `(LP)`, disables winner declarations (`"inconclusive (low_power)"`), and records the exact sign-flip floor $p_{\min} = 2^{1-N}$.
* **Publication tables:** Generated JSON (`AggregatedBenchmarkReport`) and Markdown reports display `benchmark_id`, `system_id`, `exec_regime`, `prompt_regime`, `episteme_prompt_fp`, and `baseline_prompt_fp` on every row alongside exact + calibrated Soft metrics, `empty_prediction_rate`, `schema_parse_failure_rate`, `ParetoEfficiencyEvaluator` cost/latency/frontier columns, 95% document-cluster bootstrap CIs, and Yeh (2000) randomization + Holm-Bonferroni adjusted $p$-values.

### Validation & Aggregation Commands

```bash
# Validate all declarative benchmark.yaml configs and prompt locks offline
rtk uv run --no-sync python benchmarks/shared/aggregate_reports.py \
  --validate-configs \
    benchmarks/redocred/benchmark.yaml \
    benchmarks/text2kgbench/benchmark.yaml \
    benchmarks/scierc/benchmark.yaml \
    benchmarks/arg_microtexts/benchmark.yaml \
    benchmarks/abstrct/benchmark.yaml \
    benchmarks/scifact/benchmark.yaml

# Validate a single suite config without requiring downloaded third-party corpora
rtk uv run --no-sync python benchmarks/shared/run_benchmark.py \
  benchmarks/redocred/benchmark.yaml --validate-only --allow-missing-dataset

# Aggregate persisted JSON reports into publication-ready JSON and Markdown
rtk uv run --no-sync python benchmarks/shared/aggregate_reports.py \
  --input runs/reports/ \
  --supervised-references runs/supervised_refs.json \
  --output-json runs/aggregated_report.json \
  --output-markdown runs/aggregated_report.md
```

---

## Related Documentation

* **Evaluation Methodology & Statistical Rigor**: [Evaluation Methodology](evaluation_methodology.md)
* **Dataset Portfolio & Strategies**: [Datasets Strategy](datasets.md)
* **Empirical Construction Metrics**: [Empirical Metrics & Validation](metrics.md)
* **Reproducibility Practices**: [Reproducibility Practices](reproducibility.md)
