# [ISSUE-165] 2×2 Reasoning Faithfulness, Error Buckets & Paired Statistical Comparison Views

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-165` |
| **Domain / Category** | `16-Episteme Studio` — Faithfulness Diagnostics & Statistical Comparison |
| **Target Package(s)** | `packages/episteme-studio/src/episteme_studio/` (`domain/evaluation.py`, `adapters/evaluation/worker_comparison.py`, `adapters/evaluation/report_projection.py`) + `packages/episteme-studio/frontend/src/panels/evaluation/` (`inspector/suite15/`, `leaderboard/PairwiseDiffDrawer.tsx`, `api/types.ts`) |
| **Priority** | **High** *(Drops `ReasoningFaithfulnessMatrix`, `EvaluationErrorBucket`, and `PairedMetricDelta` statistical significance fields)* |
| **Status** | `Implemented` |
| **Prerequisites** | Suite 15 (`ISSUE-129`, `ISSUE-132`, `ISSUE-134`), [ISSUE-160](ISSUE-160-studio-suite15-scorecard-and-graphqa-contract-alignment.md) |
| **Related Issues** | [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-162](resolved/ISSUE-162-studio-stage-ablation-workbench-and-job-execution.md) |

---

## 1. Problem Statement

Suite 15 introduced two first-class scientific structures that `episteme-studio` currently omits or flattens:

1. **Dropped $2 \times 2$ Faithfulness & Error Buckets in Slices:**
   - [`EvaluationSliceResult`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L1180-L1225) carries `faithfulness_matrices: tuple[ReasoningFaithfulnessMatrix, ...]` (cross-tabulating label correctness vs. trace grounding to expose unfaithful shortcuts) and `error_buckets: tuple[EvaluationErrorBucket, ...]` (e.g., `s_con_override`, `closed_book_memorization_saturation`, `ungrounded_memorized_guess`). Neither is extracted or rendered in `Suite15ScorecardView`.
2. **Flattened Pairwise Comparison Significance ([`worker_comparison.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation/worker_comparison.py), [`PairwiseDiffDrawer.tsx`](../../packages/episteme-studio/frontend/src/panels/evaluation/leaderboard/PairwiseDiffDrawer.tsx)):**
   - [`PairedMetricDelta`](../../packages/episteme-contracts/src/episteme_contracts/evaluation.py#L1298-L1352) provides cluster-bootstrap `ci`, two-sided `p_value`, Holm-Bonferroni `adjusted_p_value`, `effect_size`, `commensurable_domain`, `low_power`, and guarded `winner` (`"inconclusive (n.s.)"`, `"inconclusive (low_power)"`).
   - Studio's `ComparativeMetricDelta` and `PairwiseDiffDrawer` drop `ci`, `p_value`, `adjusted_p_value`, `effect_size`, `commensurable_domain`, and `low_power`, showing bare arithmetic differences even when `N < 20` or differences are not statistically significant.

---

## 2. Target Scope & Deliverables

1. **Reasoning Faithfulness ($2 \times 2$) & Error Taxonomy Cards (`suite15Utils.ts`, `Suite15ScorecardView.tsx`):**
   - Extract `faithfulness_matrices` and `error_buckets` from `contract_report.slices`.
   - Render each `ReasoningFaithfulnessMatrix` as an explicit $2 \times 2$ grid (`correct_and_grounded`, `correct_and_ungrounded` shortcut warning, `incorrect_and_grounded`, `incorrect_and_ungrounded`) with `grounded_accuracy` and `unfaithful_shortcut_rate` KPIs.
   - Render categorized `EvaluationErrorBucket` badges/counts with descriptions per slice.
2. **Statistically Guarded `ComparativeMetricDelta` (`domain/evaluation.py`, `worker_comparison.py`, `report_projection.py`):**
   - Extend `ComparativeMetricDelta` with optional `domain`, `ci` (lower/upper/method/low_power), `p_value`, `adjusted_p_value`, `effect_size`, `commensurable_domain`, and `low_power` fields (nullable for legacy reports).
   - Propagate `PairedMetricDelta` fields directly from `EvaluationComparator` in `worker_comparison.py` and from persisted `EvaluationComparison` payloads when projected.
3. **Significance-Aware Diff Rendering (`PairwiseDiffDrawer.tsx` & `Suite15ScorecardView.tsx`):**
   - Display 95% CIs, Holm-Bonferroni adjusted $p$-values, effect sizes, and explicit `inconclusive (n.s.)` / `N < 20 low_power` badges alongside `ComparativeMetricDelta` tables.
   - Surface `ComparisonCommensurabilityError` clearly when comparing runs from incompatible evaluation domains.

---

## 3. Acceptance Criteria

- [x] `Suite15ScorecardView` renders `ReasoningFaithfulnessMatrix` $2 \times 2$ grids and `EvaluationErrorBucket` counts from real `EvaluationSliceResult` slices.
- [x] `POST /api/evaluation/compare`, `PairwiseDiffDrawer`, and `Suite15ScorecardView` preserve and render `ci`, `p_value`, `adjusted_p_value`, `effect_size`, `low_power`, and `inconclusive` winner badges.
- [x] Backend unit tests (`packages/episteme-studio/tests`) and frontend `npm test && npm run build` pass.
