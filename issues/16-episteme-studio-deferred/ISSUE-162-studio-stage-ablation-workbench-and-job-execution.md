# [ISSUE-162] Stage Ablation Workbench & `POST /jobs/ablation` Execution Flow

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-162` |
| **Domain / Category** | `16-Episteme Studio` — Stage Ablation & Error Propagation Workbench |
| **Target Package(s)** | `packages/episteme-studio/frontend/src/panels/evaluation/` (new ablation panel + `execution/ExecuteEvaluationPage.tsx` + `inspector/suite15/Suite15ScorecardView.tsx` + `api/client.ts` + `api/types.ts`) |
| **Priority** | **High** *(Backend endpoints & versioned `AblationArtifact` already exist; frontend only shows a bare study ID string)* |
| **Status** | `Open` |
| **Prerequisites** | Suite 15 (`ISSUE-131`), [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) |
| **Related Issues** | [ISSUE-160](ISSUE-160-studio-suite15-scorecard-and-graphqa-contract-alignment.md), [ISSUE-165](ISSUE-165-studio-faithfulness-error-buckets-and-paired-significance-views.md) |

---

## 1. Problem Statement

The Studio backend already implements both execution and worker-free inspection for Suite 15 stage ablations:
- `POST /api/evaluation/jobs/ablation` ([`api/evaluation.py#L466`](../../packages/episteme-studio/src/episteme_studio/api/evaluation.py#L466), [`worker_ablation.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation/worker_ablation.py)), returning `job_id` + `study_id` and streaming progress over SSE.
- `GET /api/evaluation/ablations/{study_id}` ([`api/evaluation.py#L90`](../../packages/episteme-studio/src/episteme_studio/api/evaluation.py#L90)), serving [`AblationArtifact`](../../packages/episteme-contracts/src/episteme_contracts/ablation.py#L124-L135) (`AblationStudyResult | OracleVsCompoundedResult`).

On the frontend, however:
1. `apiClient` has **no method** for `POST /api/evaluation/jobs/ablation` and `ExecuteEvaluationPage.tsx` has **no ablation mode**.
2. [`Suite15ScorecardView.tsx#L395-L409`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/suite15/Suite15ScorecardView.tsx#L395-L409) only renders a raw `study_id` input box and prints `{study_id} ({stage_key}) — N comparison(s)`—discarding the entire `AblationTableRow` matrix, per-seed `AblationVariantResult` reuse provenance, telemetry deltas, `comparisons_vs_baseline`, and `OracleVsCompoundedResult` propagation loss.

---

## 2. Target Scope & Deliverables

1. **Ablation Job Execution Mode (`api/client.ts`, `ExecuteEvaluationPage.tsx`):**
   - Add `startStageAblationJob(payload)` to `api/client.ts` matching `StageAblationRequest` (`benchmark_id`, `source_paths`, `stage_key` in `{"global_relations", "entity_consolidation", "argument_mining"}`, `variants` with `name` + `use_csls`, and distinct `seeds`).
   - Enforce backend guardrails in the form (e.g., disallow `argument_mining` when the selected benchmark is `scierc`, require distinct seeds, and gate execution when `[worker]` is unavailable).
   - Stream job progress via `useEvaluationJob` and transition directly to inspecting the returned `study_id`.
2. **Stage Ablation Study Renderer (`AblationStudyPanel.tsx` + pure formatting/table helpers):**
   - **For `kind === "stage_ablation"` (`AblationStudyResult`):**
     - Render multi-seed `AblationTableRow` table: `variant_name`, `axis`, `is_baseline` badge, `num_seeds`, `mean_metrics ± std_metrics`, `marginal_deltas_vs_baseline`, `mean_billed_cost_usd` / `mean_total_cost_usd`, `marginal_cost_usd_delta`, `mean_wall_clock_seconds` / `marginal_wall_clock_delta`, `empty_prediction_rate`, `schema_parse_failure_rate`.
     - Render per-seed `AblationVariantResult` lineage & reuse audit: `run_id`, `parent_run_id`, `reused_phase_ordinals`, `invalidated_phase_ordinals`, `upstream_artifacts_verified` badge, and nullable `AblationRunTelemetry` (distinguishing missing telemetry from `0.0`).
     - Render `comparisons_vs_baseline` (`EvaluationComparison` / `PairedMetricDelta` with CIs, $p$-values, Holm-Bonferroni adjusted $p$-values, and `low_power` badges).
   - **For `kind === "oracle_vs_compounded"` (`OracleVsCompoundedResult`):**
     - Render side-by-side `oracle_report` vs. `compounded_report`, `oracle_telemetry` vs. `compounded_telemetry`, `propagation_loss_by_metric`, and `comparison` deltas.

---

## 3. Acceptance Criteria

- [ ] Researchers can configure and launch a stage ablation job from `ExecuteEvaluationPage` and track its SSE status until the saved `study_id` loads.
- [ ] Loading any saved `AblationArtifact` (`stage_ablation` or `oracle_vs_compounded`) displays multi-seed means/stds, marginal cost & latency deltas, upstream phase-reuse verification badges, and propagation loss without hiding null telemetry.
- [ ] Pure ablation projection/formatting unit tests pass under `npm test`, and `npm run build` passes.
