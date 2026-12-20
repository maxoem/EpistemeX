# 22 — Academically Valid Benchmark Execution & Pre-Benchmark Hardening

This issue suite bridges the implemented `episteme-eval` evaluation engine (`Suite 15`) and live, reproducible, peer-review-grade benchmarking across **Knowledge Graphs (Stages 1–5)**, **Argument Graphs (Stages 1–7)**, and the subsequent **Theory-Net (Stages 1–8)** foundation.

> **Recommended Execution Order:** Resolve all Phase-0 pre-benchmark validity blockers ([ISSUE-176](ISSUE-176-pipeline-text-anchor-span-grounding.md) through [ISSUE-180](ISSUE-180-hard-negative-bilingual-alignment-calibration.md), plus [ISSUE-182](ISSUE-182-governed-per-benchmark-prompt-adaptation-and-baseline-parity.md)) **before** spending API budget on the Phase 1–3 execution protocol ([ISSUE-181](ISSUE-181-kg-and-argument-graph-benchmark-execution-protocol.md)).

---

## Benchmark Execution & Hardening Registry

| Issue ID | Title | Scope | Priority | Status |
| :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-176**](ISSUE-176-pipeline-text-anchor-span-grounding.md) | Pipeline `TextAnchor` Character-Offset Span Grounding (Stage 2 NER & Stage 6 ADU/ACC) | `episteme-pipeline` (`phase1_foundation`, `phase2_entity_discovery`, `phase4_argument_mining`) | **Critical** | `Resolved` |
| [**ISSUE-177**](ISSUE-177-benchmark-prompt-regimes-and-schema-driven-rubrics.md) | Benchmark Prompt Regimes (`zero_tuning_schema_only` vs. `dev_adapted_prompt`), Gleaning Schema Injection & Schema-Driven Rubrics | `episteme-pipeline` (`prompts/`, `phase2_entity_discovery`, `phase4_argument_mining`), `benchmarks/shared/` | **Critical** | `Resolved` |
| [**ISSUE-178**](ISSUE-178-per-document-benchmark-runner-and-dataset-manifests.md) | Per-Document `BenchmarkRunner`, SciERC Coreference Projection, Untyped Alignment Mode & Reproducible Dataset Manifests | `episteme-eval` (`benchmarks/`, `orchestration/`, `cli.py`), `benchmarks/` | **Critical** | `Open` |
| [**ISSUE-179**](ISSUE-179-tier1-baseline-l3-schema-parity-and-external-baselines.md) | Tier-1 Baseline L3 Schema/Prompt Parity & External KG / Argument Graph Baseline Wrappers | `episteme-eval` (`baselines/tier1_same_backbone.py`, `baselines/external.py`), `benchmarks/` | **High** | `Open` |
| [**ISSUE-180**](ISSUE-180-hard-negative-bilingual-alignment-calibration.md) | Hard-Negative & Bilingual (EN/DE) Alignment Threshold Calibration (`paraphrase_calibration_v2.json`) | `episteme-eval` (`alignment/fixtures/`, `alignment/calibration.py`, `alignment/triple_aligner.py`) | **High** | `Open` |
| [**ISSUE-181**](ISSUE-181-kg-and-argument-graph-benchmark-execution-protocol.md) | Phased KG (Stages 1–5) → Argument Graph (Stages 1–7) → Theory-Net (Stages 1–8) Execution Protocol | `benchmarks/`, `episteme-eval`, `docs/research/` | **High** | `Open` |
| [**ISSUE-182**](ISSUE-182-governed-per-benchmark-prompt-adaptation-and-baseline-parity.md) | Governed Per-Benchmark Prompt Adaptation & Baseline Parity (`zero_tuning_schema_only` vs. `dev_adapted_prompt`) | `episteme-eval` (`baselines/`, `orchestration/`), `benchmarks/` | **High** | `Open` |
