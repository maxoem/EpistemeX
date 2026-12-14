# [ISSUE-164] Conformal Cascade Coverage, Mondrian Strata & IPW Selection-Bias Lab

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-164` |
| **Domain / Category** | `16-Episteme Studio` — Suite 15 Conformal Cascade Diagnostics |
| **Target Package(s)** | `packages/episteme-studio/src/episteme_studio/` (`domain/evaluation.py`, `adapters/evaluation/calibration_diagnostics.py` or `conformal_diagnostics.py`, `api/evaluation.py`) + `packages/episteme-studio/frontend/src/panels/evaluation/inspector/calibration/` |
| **Priority** | **High** *(Suite 15 `ConformalCascadeEvaluator` emits rich cascade & IPW metrics with zero Studio projection or UI)* |
| **Status** | `Open` |
| **Prerequisites** | Suite 15 (`ISSUE-130` Phase A), [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) |
| **Related Issues** | [ISSUE-160](ISSUE-160-studio-suite15-scorecard-and-graphqa-contract-alignment.md), [ISSUE-165](ISSUE-165-studio-faithfulness-error-buckets-and-paired-significance-views.md) |

---

## 1. Problem Statement

[`ConformalCascadeEvaluator`](../../packages/episteme-eval/src/episteme_eval/evaluators/conformal.py) (Suite 15 `WP-4A`) evaluates Stage 2–7 conformal prediction cascades and emits a rich set of metrics, Clopper-Pearson CIs, `MondrianStratumCoverage` diagnostics, `ReasoningFaithfulnessMatrix` items, and triage/router `ConfusionMatrixResult` objects under `EvaluationDomain.VERIFICATION_CASCADE`.

Currently, Studio's Calibration Lab ([`calibration_diagnostics.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation/calibration_diagnostics.py) and [`CalibrationLabView.tsx`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/calibration/CalibrationLabView.tsx)) **only** handles `ece`, `mce`, `brier_score`, and `reliability_bins`, leaving all conformal cascade guarantees invisible outside raw JSON:
- Marginal vs. target $(1 - \alpha)$ coverage (`empirical_coverage_rate`, `empirical_miscoverage_rate`, `marginal_coverage_gap`),
- Document-clustered independence bounds (`one_per_doc_miscoverage_rate` with Clopper-Pearson CI, `document_any_miscoverage_rate`),
- Mondrian stratum guarantees (`worst_stratum_mondrian_coverage_gap`, `underpowered_stratum_count`, stratum metadata),
- Cascade triage efficiency & OOD behavior (`singleton_fast_exit_rate`, `singleton_fast_exit_false_accept_rate`, `joint_fast_exit_error_rate`, `ambiguous_escalation_rate`, `total_escalation_rate`, `ood_empty_set_rate`, `stochastic_audit_rate`, `mean_prediction_set_size`), and
- Selection-bias diagnostics (`ipw_miscoverage_rate`, `ipw_vs_uncensored_bias`, `escalated_only_miscoverage_rate`, `escalated_only_selection_bias`).

---

## 2. Target Scope & Deliverables

1. **Worker-Free Read-Plane Projection (`episteme-studio` backend):**
   - Add a pure read-plane projector (e.g., `conformal_diagnostics.py` + `ConformalCascadeReportDetail` in `domain/evaluation.py` + `GET /api/evaluation/reports/{evaluation_id}/conformal` in `api/evaluation.py` returning `404` when absent, zero `episteme_eval` / `episteme_pipeline` imports).
   - Extract conformal scalar metrics + CIs + `low_power` flags, Mondrian stratum breakdowns (from slice `metadata`/`notes`), triage/router confusion summary (`triage_matthews_corrcoef`, `router_matthews_corrcoef`), and error buckets (`EvaluationErrorBucket`) from persisted `EvaluationReport.slices`.
2. **Conformal Cascade View in `CalibrationLabView` (Frontend):**
   - Add a segmented view switcher in `CalibrationLabView` (`Reliability & ECE` | `Conformal Cascade & IPW`) or a dedicated conformal diagnostic panel:
     - **Coverage & Clopper-Pearson Guard Strip:** Empirical coverage vs. $1 - \alpha$ target, cluster-CI / Clopper-Pearson bounds, and `N < 20` low-power warnings.
     - **Efficiency vs. Safety Decomposition:** Stacked/grouped readout of `singleton_fast_exit_rate`, `ambiguous_escalation_rate`, `stochastic_audit_rate`, `ood_empty_set_rate`, `mean_prediction_set_size`, and conditional/joint fast-exit false-accept rates.
     - **IPW vs. Escalated-Only Selection Bias Comparison:** Visual comparison of uncensored miscoverage vs. `ipw_miscoverage_rate` vs. `escalated_only_miscoverage_rate` highlighting censorship bias (`ipw_vs_uncensored_bias`, `escalated_only_selection_bias`).
     - **Mondrian Stratum Table:** Per-stratum coverage, sample count, target gap, and underpowered flags when stratum metadata is present.

---

## 3. Acceptance Criteria

- [ ] `GET /api/evaluation/reports/{evaluation_id}/conformal` runs with `[worker]` blocked and returns `200` on reports containing `ConformalCascadeEvaluator` slices (`404` otherwise).
- [ ] `CalibrationLabView` renders conformal coverage bounds, Mondrian stratum health, fast-exit/escalation/OOD rates, and IPW vs. uncensored bias without falling back to demo calibration data.
- [ ] Backend isolation tests, frontend `npm test`, and `npm run build` pass.
