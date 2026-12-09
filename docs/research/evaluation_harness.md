# Technical Specification: Evaluation Harness (`episteme-eval`)

This document specifies the **contract-driven hexagonal evaluation harness** implemented in `packages/episteme-eval/` over pure schemas and role-view protocols in `episteme-contracts` and formal math in `epistemetrics`.

> **Transition Note:** Legacy `packages/episteme-pipeline/src/episteme_pipeline/evaluation/` remains temporarily in place until final `WP-6` Studio adapter cutover (`ISSUE-133`), while all active scientific evaluation, alignment, benchmark loading, and statistical comparison live in `packages/episteme-eval/`.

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

## Related Documentation

* **Evaluation Methodology & Statistical Rigor**: [Evaluation Methodology](evaluation_methodology.md)
* **Dataset Portfolio & Strategies**: [Datasets Strategy](datasets.md)
* **Empirical Construction Metrics**: [Empirical Metrics & Validation](metrics.md)
* **Reproducibility Practices**: [Reproducibility Practices](reproducibility.md)
