# [ISSUE-177] Benchmark Prompt Regimes (`zero_tuning_schema_only` vs. `dev_adapted_prompt`), Gleaning Schema Injection & Schema-Driven Rubrics

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-177` |
| **Domain / Category** | `22-Benchmark Execution & Validity` — Phase 0 Prompt & Rubric Hygiene |
| **Target Package(s)** | `packages/episteme-pipeline/src/episteme_pipeline/` (`prompts/default_prompts.py`, `prompts/providers.py`, `phases/phase2_entity_discovery/ner_extractor.py`, `phases/phase4_argument_mining/classifiers.py`, `config.py`), `benchmarks/shared/` |
| **Priority** | **Critical** *(Domain-biased defaults, missing gleaning schema injection, and hardcoded ACC/relevance rubrics compromise external benchmark validity)* |
| **Status** | `Resolved` |
| **Related Issues / Docs** | [`docs/research/evaluation_methodology.md`](../../docs/research/evaluation_methodology.md), [ISSUE-178](ISSUE-178-per-document-benchmark-runner-and-dataset-manifests.md), [ISSUE-179](ISSUE-179-tier1-baseline-l3-schema-parity-and-external-baselines.md), [ISSUE-182](ISSUE-182-governed-per-benchmark-prompt-adaptation-and-baseline-parity.md) |

---

## 1. Problem Statement

Four concrete prompt and rubric defects currently compromise out-of-domain KG and Argument Graph benchmarking, alongside a need to formalize two distinct, non-confounded prompting regimes:

1. **Philosophy-of-science persona & German epistemic fields hardcoded in defaults:**
   - [`default_prompts.py`](../../packages/episteme-pipeline/src/episteme_pipeline/prompts/default_prompts.py#L12-L41) instructs Stage 2 NER as *"an expert in formal logic and the history of philosophy"* and *"First identify logical connectives and argument structure."*
   - [`ACC_DIRECT_PROMPT`](../../packages/episteme-pipeline/src/episteme_pipeline/prompts/default_prompts.py#L243-L274) hardcodes German philosophy-of-science classifications (`Synthetisch|Analytisch`, `Essentieller Allsatz`, etc.) even when evaluating English biomedical RCTs (`AbstRCT`) or everyday microtexts (`Arg-Microtexts`).
2. **Gleaning drops schema injection:**
   - [`LLMNERExtractor.extract`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase2_entity_discovery/ner_extractor.py#L224-L229) calls `predict_structured(..., gleaning_prompt, chunk_text=chunk_text, prior_extractions=prior_text)` **without passing `entity_types` or `relation_types`**. Any gleaning prompt template referencing `{entity_types}` or `{relation_types}` raises `KeyError`, and default gleaning has no schema constraint reminders.
3. **Hardcoded `DECISION_ACC_CRITERIA` and philosophical relevance filter:**
   - [`JevACCClassifier`](../../packages/episteme-pipeline/src/episteme_pipeline/phases/phase4_argument_mining/classifiers.py#L163-L168) defaults to `DECISION_ACC_CRITERIA` (`CLAIM`, `PREMISE`, `CONCLUSION`, `MAJOR_CLAIM`, `NONE`), mismatching schemas like `ARG_MICROTEXTS_SCHEMA` (`Proponent`, `Opponent`, `Claim`) instead of reading `schema.component_definitions`.
   - [`DECISION_EPISTEMIC_RELEVANCE_QUESTION`](../../packages/episteme-pipeline/src/episteme_pipeline/prompts/default_prompts.py#L494-L507) gates chunks by *"philosophical, theoretical, or scientific arguments"*, risking silently dropping Wikipedia documents in `Re-DocRED` or factual sentences in `Text2KGBench` if relevance filtering is enabled.
4. **Confounded vs. principled per-benchmark prompt adaptation:**
   - Adapting prompts and dev-split few-shots per task is valid when "domain-agnostic" refers to an extensible architecture adaptable to any domain. However, doing so informally confounds architectural comparisons unless two distinct regimes are enforced and SHA-256 fingerprinted:
     - **Regime A (`zero_tuning_schema_only`):** One frozen, domain-neutral prompt bundle shared verbatim across all benchmarks (only `SchemaConfig` varies). Required for zero-tuning transfer claims and [`CrossSchemaTransferRunner`](../../packages/episteme-eval/src/episteme_eval/orchestration/transfer.py).
     - **Regime B (`dev_adapted_prompt`):** Per-benchmark task framing and/or dev-split few-shot examples, strictly tuned on `dev`/`train` splits only, locked via SHA-256 fingerprint before test evaluation, and paired with **prompt/few-shot parity** on Tier-1 same-backbone baselines.

---

## 2. Target Changes & Deliverables

1. **Pass schema context into NER gleaning (`ner_extractor.py`, `default_prompts.py`):**
   - Pass `entity_types=schema.node_types_str()` and `relation_types=schema.relation_types_str()` (and support optional definitions) in `LLMNERExtractor.extract` gleaning iterations.
2. **Schema-driven `DecisionEngine` criteria (`classifiers.py`, `providers.py`):**
   - Derive `JevACCClassifier` and `ARCClassifier` criteria dynamically from `schema.component_definitions` and `schema.argument_relation_definitions` when explicit custom criteria are not supplied, falling back cleanly when definitions are absent.
3. **Domain-neutral canonical prompt profile (`prompts/` & `benchmarks/shared/`):**
   - Add a canonical domain-neutral prompt bundle (`prompts_domain_neutral`) free of philosophy-of-science persona and optionalizing German `epistemic_status`/`scope_type` metadata unless explicitly enabled by config/schema.
   - Ensure relevance gating is disabled or schema-scoped for open-domain/encyclopedic KG benchmarks (`Re-DocRED`, `Text2KGBench`).
4. **Formal `PromptRegime` contract & manifest enforcement:**
   - Define `PromptRegime = Literal["zero_tuning_schema_only", "dev_adapted_prompt"]` in benchmark config manifests, recording prompt bundle SHA-256 fingerprints into reports and enforcing equivalent task framing / dev-split few-shot parity for Tier-1 baselines under `dev_adapted_prompt`.
   - The full governance contract for per-benchmark `dev_adapted_prompt` tuning—including dev-only few-shot leakage checks (`prompt_lock.json`), Tier-1 baseline parity enforcement, and the $2 \times 2$ prompt-vs-architecture ablation—is specified in [ISSUE-182](ISSUE-182-governed-per-benchmark-prompt-adaptation-and-baseline-parity.md).

---

## 3. Acceptance Criteria

- [x] `LLMNERExtractor.extract` passes `entity_types` and `relation_types` to gleaning passes without breaking existing tests or raising `KeyError`.
- [x] `JevACCClassifier` dynamically classifies `ARG_MICROTEXTS_SCHEMA` (`Proponent`, `Opponent`, `Claim`) and `ABSTRCT_SCHEMA` (`MajorClaim`, `Claim`, `Premise`) using `schema.component_definitions`.
- [x] `CrossSchemaTransferRunner` passes `prompts_frozen_verified=True` across disjoint schemas under `zero_tuning_schema_only`.
- [x] Benchmark runner configs require `prompt_regime` and validate baseline prompt/few-shot parity when `prompt_regime == "dev_adapted_prompt"`.
