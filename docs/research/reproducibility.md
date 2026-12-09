# Reproducibility Practices

Ensuring reproducible research is a cornerstone of the Episteme project. This document outlines the cryptographic lineage, deterministic configuration, statistical inference, and verification practices governing pipeline and evaluation execution.

---

## Run Manifests, Telemetry & Provenance Binding

### Content-Addressed Run Lineage (`episteme-contracts` & `episteme-pipeline`)

Every pipeline execution writes an immutable `RunManifest` (`episteme_contracts.runs.RunManifest`) and content-addressed phase artifacts:

* **Configuration & Schema Snapshots:** Pure JSON-serializable `PipelineConfig` and `SchemaConfig` SHA-256 fingerprints (`config_fingerprint`, `schema_version`).
* **Input & Curation Fingerprints:** Cryptographic SHA-256 hashes of source documents, chunks, and active HITL `EpistemicCurationLedger` constraints (`input_fingerprint`, `curation_ledger_fingerprint`).
* **Component & Prompt Fingerprints:** Deterministic `Fingerprintable.fingerprint()` digests across every bound stage runner, strategy, and `StructuredPromptBundle` (`method_fingerprints`, `prompts_fingerprints`).
* **Always-On Cost & Conformal Telemetry:** `UsageTelemetryObserver` records billed vs. cached prompt/completion tokens, cache hits, per-stage latencies, and USD estimates into `RunManifest.usage_summary` (`RunUsageSummary`), while `ArtifactExecutionEngine` persists per-item `ConformalDecisionRecord` logs.

### Provenance-Bound Evaluation Reports (`episteme-eval`)

`EvaluationSuiteBuilder` binds every `EvaluationReport` to a `ProvenanceBinding` (`episteme_contracts.evaluation.ProvenanceBinding`) and `CostLatencyProfile`. Any report hydrated without valid run lineage or `RunUsageSummary` is explicitly flagged `authoritative = False`.

---

## Environment Specification & Package Isolation

* **Python & Lockfile:** Python `>=3.13` across all workspace members, pinned deterministically via `uv.lock`.
* **Workspace Package Stratification:**
  * `episteme-contracts`: Python stdlib + `pydantic>=2.0` only (zero disk I/O).
  * `epistemetrics`: Standalone leaf graph-math & D-QBAF solver library.
  * `episteme-eval`: Sovereign offline evaluation engine (`networkx`, `numpy`, `scipy`, `pyyaml`, `tiktoken`), runnable with zero `episteme-pipeline`, LLM, or Neo4j installation; live pipelines and ablations opt into `episteme-eval[pipeline]`.
  * Automated AST and packaging boundaries are continuously enforced by `tests/architecture/`.

---

## Canonical Execution Commands

### Pipeline & Evaluation Commands

```bash
# Sync workspace dependencies
rtk uv sync

# Verify standalone evaluation CLI and STNB primary text anchors
rtk uv run episteme-eval --version
rtk uv run episteme-eval verify-stnb datasets/stnb_freud_unbewusste_1915_de.jsonld

# Verify STNB corpus SHA-256 checksums and character span offsets
rtk uv run python scripts/fetch_stnb_corpora.py --verify --corpus freud_unbewusste_1915_de
rtk uv run python scripts/fetch_stnb_corpora.py --verify --corpus wundt_grundriss_1896_de
```

### Verification, Lint, Docs & Performance Gates

```bash
# Architecture fitness guards (zero-getattr, package boundaries, schema SSOT)
rtk uv run pytest tests/architecture

# Full workspace deterministic unit & integration suite (sockets blocked)
rtk uv run pytest

# Offline asymptotic scaling & memory benchmarks (pytest-benchmark + tracemalloc)
rtk uv run pytest -m benchmark

# Lint, format, and strict documentation build
rtk uv run ruff check .
rtk uv run ruff format --check .
rtk uv run zensical build --strict
```

---

## Statistical Reproducibility & Multi-Seed Reporting

* **Deterministic Resampling:** `StatisticalComparisonEngine` (`episteme_eval.statistics.bootstrap`) runs seeded ($B = 10{,}000$) document/query-level cluster block bootstraps and paired randomization tests (`Yeh, 2000`), with Holm-Bonferroni family-wise correction (`Holm, 1979`) and automatic `low_power = True` guards for $N < 20$.
* **Multi-Seed Summaries:** `aggregate_multi_seed_runs` reports mean, sample standard deviation, min/max envelopes, and billed-vs-cached token hit breakdowns across $k \ge 3$ stochastic decoding seeds.
* **Human Review & IAA:** Human adjudications (`EvaluationRubric`, `EvaluationJudgment`) are quantified via Krippendorff's $\alpha$ and character-span unitizing $\alpha_U$ (`InterAnnotatorAgreement`).

---

## Related Documentation

* **Evaluation Methodology**: [Evaluation Methodology](evaluation_methodology.md)
* **Evaluation Harness**: [Evaluation Harness](evaluation_harness.md)
* **Datasets Strategy**: [Datasets Strategy](datasets.md)
* **Structuralist Benchmark (STNB)**: [STNB Specification](structuralist_theory_benchmark.md)
