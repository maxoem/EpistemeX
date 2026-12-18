# [ISSUE-182] Governed Per-Benchmark Prompt Adaptation & Baseline Parity (`zero_tuning_schema_only` vs. `dev_adapted_prompt`)

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-182` |
| **Domain / Category** | `22-Benchmark Execution & Validity` — Prompt Adaptation Governance & Baseline Parity |
| **Target Package(s)** | `packages/episteme-eval/src/episteme_eval/` (`baselines/tier1_same_backbone.py`, `orchestration/`), `benchmarks/` (`shared/`, per-suite `prompt_bundle.yaml` + `few_shots_dev.yaml`) |
| **Priority** | **High** *(Prevents confounded prompt-vs-architecture claims, test-split leakage, and regime conflation when fitting prompts per benchmark)* |
| **Status** | `Open` |
| **Related Issues / Docs** | [ISSUE-177](ISSUE-177-benchmark-prompt-regimes-and-schema-driven-rubrics.md), [ISSUE-178](ISSUE-178-per-document-benchmark-runner-and-dataset-manifests.md), [ISSUE-179](ISSUE-179-tier1-baseline-l3-schema-parity-and-external-baselines.md), [ISSUE-181](ISSUE-181-kg-and-argument-graph-benchmark-execution-protocol.md), [`docs/research/evaluation_methodology.md`](../../docs/research/evaluation_methodology.md) |

---

## 1. Problem Statement

When "domain-agnostic" refers to a **reusable, extensible architecture** that can be fitted to any target domain (via `SchemaConfig`, task-specific prompts, and dev-split few-shot examples without altering pipeline code), per-benchmark prompt engineering is a legitimate part of adapting the system—just as published baselines tune task instructions and few-shot exemplars per benchmark.

However, doing per-benchmark prompt adaptation informally introduces **three concrete academic validity risks** that must be governed structurally by the benchmark harness:

1. **Baseline Prompt Asymmetry (Confounded Attribution):**
   - If Episteme receives carefully engineered per-benchmark instructions and curated few-shot exemplars on Benchmark $X$ while [`SinglePassStructuredLLMBaseline`](../../packages/episteme-eval/src/episteme_eval/baselines/tier1_same_backbone.py#L165) and [`FlatLLMOpenIEBaseline`](../../packages/episteme-eval/src/episteme_eval/baselines/tier1_same_backbone.py#L435) run with bare generic prompts, any observed score gain confounds **prompt engineering effort** with **multi-stage pipeline architecture lift**.
2. **Test-Split Leakage via Prompt Iteration:**
   - Iterating on prompt wording or selecting few-shot exemplars after inspecting `test`-split errors silently leaks test-distribution knowledge into the prompts and invalidates generalization claims.
3. **Conflating In-Domain Adapted vs. Zero-Tuning Transfer Claims:**
   - Mixing results from a frozen shared prompt bundle (enforced by [`CrossSchemaTransferRunner`](../../packages/episteme-eval/src/episteme_eval/orchestration/transfer.py) via `require_frozen_prompts=True`) with benchmark-specific tuned prompts in the same table without explicit regime tagging misleads reviewers and obscures how much performance comes from the pipeline vs. task-specific prompting.

---

## 2. Target Changes & Deliverables

1. **Two Explicitly Declared & Enforced Prompt Regimes (`PromptRegime`):**
   - **`zero_tuning_schema_only`:** Uses one canonical frozen domain-neutral prompt bundle (`benchmarks/shared/prompts_domain_neutral.yaml`) across all benchmarks; **only `SchemaConfig` changes**. Required for zero-tuning transfer claims and `CrossSchemaTransferRunner`.
   - **`dev_adapted_prompt`:** Allows optional per-benchmark `benchmarks/<suite>/prompt_bundle.yaml` and `benchmarks/<suite>/few_shots_dev.yaml`, with all exemplars carrying explicit `source_split` (`"train"` or `"dev"`) and `doc_id` provenance.
2. **Mandatory Baseline Prompt & Few-Shot Parity Contract:**
   - Extend benchmark manifest validation and Tier-1 same-backbone baselines (`SinglePassStructuredLLMBaseline`, `FlatLLMOpenIEBaseline`) so that whenever a benchmark runs in `dev_adapted_prompt` mode, the runner requires and injects **equivalent task-framing instructions and the identical dev-split few-shot exemplars** into Tier-1 baselines.
   - Record both `episteme_prompt_fp` and `baseline_prompt_fp` (SHA-256) side-by-side in the run manifest and `EvaluationReport` provenance.
3. **Dev-Only Tuning & Pre-Test Fingerprint Lock (`prompt_lock.json`):**
   - Enforce a pre-flight `prompt_lock.json` / manifest lock mechanism recording `(prompt_regime, episteme_prompt_fp, baseline_prompt_fp, few_shot_split, few_shot_doc_ids)` and verifying that `few_shot_doc_ids` are **strictly disjoint** from target `test` split `document_ids` before any test-split execution begins.
4. **First-Class 2×2 Prompt-vs-Architecture Ablation Support:**
   - Add an ablation preset in `PerDocumentBenchmarkRunner` / `StageAblationOrchestrator` comparing the $2 \times 2$ matrix:
     `{Tier-1 Single-Pass, Episteme Pipeline} × {zero_tuning_schema_only, dev_adapted_prompt}`
     on at least one KG benchmark (`Re-DocRED` or `SciERC`) and one Argument Graph benchmark (`Arg-Microtexts` or `AbstRCT`), cleanly isolating **prompt adaptation lift** from **architectural pipeline lift**.

---

## 3. Acceptance Criteria

- [ ] Benchmark manifest schema enforces explicit `prompt_regime` (`"zero_tuning_schema_only"` vs. `"dev_adapted_prompt"`) and rejects `dev_adapted_prompt` configurations lacking declared Tier-1 baseline parity prompts/few-shots.
- [ ] Pre-flight validator fails fast if any `few_shot_doc_id` overlaps with the target `test` split `document_ids` or originates from `"test"`.
- [ ] Generated benchmark summary tables prominently tag every row with `prompt_regime`, `episteme_prompt_fp`, and `baseline_prompt_fp`.
- [ ] Offline deterministic tests verify both `zero_tuning_schema_only` frozen-prompt invariance across benchmarks and the $2 \times 2$ `(System × PromptRegime)` ablation report generation.
