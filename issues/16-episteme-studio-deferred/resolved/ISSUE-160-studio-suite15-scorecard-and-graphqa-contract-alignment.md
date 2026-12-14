# [ISSUE-160] Align `Suite15ScorecardView` & `suite15Utils` with Canonical `EvaluationReport` & Graph-QA Contracts

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-160` |
| **Domain / Category** | `16-Episteme Studio` — Suite 15 Scorecard & Contract Alignment |
| **Target Package(s)** | `packages/episteme-studio/frontend/src/panels/evaluation/inspector/suite15/` (`suite15Utils.ts`, `suite15Utils.test.ts`, `Suite15ScorecardView.tsx`), `packages/episteme-studio/frontend/src/api/types.ts` |
| **Priority** | **Critical** *(Fixes silent blank/zero rendering on real persisted `EvaluationReport` payloads)* |
| **Status** | `Implemented` |
| **Prerequisites** | Suite 15 (`ISSUE-127`, `ISSUE-129`, `ISSUE-134`) |
| **Related Issues** | [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-165](ISSUE-165-studio-faithfulness-error-buckets-and-paired-significance-views.md) |

---

## 1. Problem Statement

`Suite15ScorecardView.tsx` and `suite15Utils.ts` were written against assumed field names rather than the canonical `episteme_contracts.evaluation` models and `episteme_eval` metric emitters:

1. **Confusion Matrix Schema Mismatch ([`suite15Utils.ts#L150-L183`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/suite15/suite15Utils.ts#L150-L183)):**
   - Reads `cm.conditioned_matrix`, `cm.mcc`, and `cm.cohen_kappa`, and synthesizes `["OMITTED", "SPURIOUS"]` headers by row length.
   - [`ConfusionMatrixResult`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L858-L915) actually serializes `matrix`, `unconditioned_labels`, `unconditioned_matrix`, `aligned_recall_coverage`, `matthews_corrcoef`, `cohens_kappa`, `macro_f1`, `weighted_f1`, `accuracy`, `per_class_*`, and `top_confusions`. On real reports, the $K \times K$ view renders empty and MCC/$\kappa$ disappear.
2. **Cost/Latency Profile Mismatch ([`Suite15ScorecardView.tsx#L70-L80`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/suite15/Suite15ScorecardView.tsx#L70-L80)):**
   - Reads `contract_report.cost_latency` (`total_cost_usd`, `total_tokens`), whereas [`EvaluationReport`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L1227-L1263) serializes `cost_profile` ([`CostLatencyProfile`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L476-L527)) with `estimated_billed_cost_usd`, `estimated_total_cost_usd`, `prompt_tokens`, `completion_tokens`, `cached_llm_hits`, `wall_clock_seconds`, `peak_memory_mb`, and `system1_fast_exit_rate`.
3. **Slice Identifier Mismatch ([`suite15Utils.ts#L105-L108`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/suite15/suite15Utils.ts#L105-L108)):**
   - Reads `s.role_view` and `s.slice_id`, whereas [`EvaluationSliceResult`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L1180-L1225) serializes `slice_name` and `evaluator_name` (plus `evaluator_fingerprint`).
4. **Graph-QA Metric Key Mismatch ([`suite15Utils.ts#L199-L250`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/suite15/suite15Utils.ts#L199-L250)):**
   - Looks for `cond_closed_book`, `cond_flat_rag`, `cond_l2_kg`, `cond_theory_net`, `cond_oracle_gold`, `b_ctx`, and `delta_extract_loss`.
   - [`GraphQAReasoningEvaluator`](../../packages/episteme-eval/src/episteme_eval/evaluators/graph_qa.py#L1280-L1580) emits `closed_book_accuracy`, `dense_chunk_accuracy`, `knowledge_graph_accuracy`, `theory_graph_accuracy`, `upper_bound_accuracy` (plus `_exact_match`, `_token_f1`, `_mean_context_tokens`, `_context_supporting_fact_recall`, `_signal_to_token_density`, `_answer_groundedness`, `_nli_entailment_accuracy`, `_verdict_mcc`), `graph_extraction_loss` or `oracle_passage_gap`, `reader_serialization_ceiling`, `s_con`, `s_con_coverage`, `closed_book_memorization_saturated`, `zero_memorization_claim_eligible`, `unmemorized_subset_count`, and `unmemorized_*`.

---

## 2. Target Scope & Deliverables

1. **Canonical Contract Projection in `suite15Utils.ts`:**
   - Map `EvaluationSliceResult` using `slice_name`, `evaluator_name`, and `evaluator_fingerprint` (retaining defensive fallback only if legacy mock fixtures omit them).
   - Map `ConfusionMatrixResult` fields (`matrix`, `unconditioned_labels`, `unconditioned_matrix`, `matthews_corrcoef`, `cohens_kappa`, `aligned_recall_coverage`, `macro_f1`, `weighted_f1`, `accuracy`, `top_confusions`) and render summary pills + top confusions in `ConfusionMatrixCard`.
   - Map `EvaluationReport.cost_profile` (`CostLatencyProfile`) in `Suite15ScorecardView.tsx`, showing billed vs. total USD cost, billed vs. cached tokens, cache hits, wall-clock seconds, and optional `system1_fast_exit_rate` / `peak_memory_mb`.
2. **Full `GraphQAReasoningEvaluator` Lift & Triad Extraction:**
   - Update `extractGraphQALift()` to consume `closed_book_accuracy`, `dense_chunk_accuracy`, `knowledge_graph_accuracy`, `theory_graph_accuracy`, `upper_bound_accuracy`, `delta_mem`, `delta_rag`, `delta_l3_l2`, `graph_extraction_loss` / `oracle_passage_gap`, `reader_serialization_ceiling`, `s_con`, `s_con_coverage`, and slice metadata (`token_budget`, `upper_bound_kind`, `corpus_regime`, `paired_deltas`).
   - Display per-condition RAG Triad metrics (`context_supporting_fact_recall`, `signal_to_token_density`, `answer_groundedness`, `nli_entailment_accuracy`) and memorization-control status badges (`closed_book_memorization_saturated`, `zero_memorization_claim_eligible`, `unmemorized_subset_count`).
3. **Contract-Verified Unit Tests:**
   - Update [`suite15Utils.test.ts`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/suite15/suite15Utils.test.ts) using fixtures matching `EvaluationReport.model_dump(mode="json")` output from `episteme_contracts.evaluation` and `GraphQAReasoningEvaluator`.

---

## 3. Acceptance Criteria

- [x] Loading a serialized `EvaluationReport` produced by `episteme-eval` renders all slice metrics, `N < 20` guards, cluster bootstrap CIs, $K \times K$ and $(K+2) \times (K+2)$ confusion matrices (`matthews_corrcoef`, `cohens_kappa`, `aligned_recall_coverage`), and `cost_profile` billed/cached telemetry without blank fields.
- [x] Loading a `GraphQAReasoningEvaluator` slice renders all 5 conditions, `delta_mem`/`delta_rag`/`delta_l3_l2`, `graph_extraction_loss` vs. `oracle_passage_gap`, `s_con`, RAG Triad metrics, and memorization-regime badges.
- [x] `cd packages/episteme-studio/frontend && npm test && npm run build` passes cleanly.
