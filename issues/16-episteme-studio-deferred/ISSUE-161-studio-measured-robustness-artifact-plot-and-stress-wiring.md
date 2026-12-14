# [ISSUE-161] Measured `RobustnessArtifact` Plot & Pre-Stage-1 Stress-Test Execution Wiring

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-161` |
| **Domain / Category** | `16-Episteme Studio` — Measured Pre-Stage-1 Noise Robustness |
| **Target Package(s)** | `packages/episteme-studio/frontend/src/panels/evaluation/inspector/retrieval/NoiseRobustnessPlot.tsx`, `execution/ExecuteEvaluationPage.tsx`, `api/client.ts`, `api/types.ts` (plus `retrieval.test.ts`) |
| **Priority** | **High** *(Backend emits versioned `RobustnessArtifact`, while UI still reads/sends legacy simulated shape)* |
| **Status** | `Implemented` |
| **Prerequisites** | Suite 15 (`ISSUE-131`), [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) |
| **Related Issues** | [ISSUE-160](ISSUE-160-studio-suite15-scorecard-and-graphqa-contract-alignment.md) |

---

## 1. Problem Statement

Suite 15 replaced post-extraction edge-dropping heuristics with pre-Stage-1 measured sweeps ([`worker_robustness.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation/worker_robustness.py)), and [`report_reader.py#L221-L242`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation/report_reader.py#L221-L242) now returns versioned [`RobustnessArtifact`](../../packages/episteme-contracts/src/episteme_contracts/robustness.py#L61-L70) (`NoiseRobustnessReportDetail` only for historical bundled demo fixtures).

However, [`NoiseRobustnessPlot.tsx`](../../packages/episteme-studio/frontend/src/panels/evaluation/inspector/retrieval/NoiseRobustnessPlot.tsx) has four defects against the Suite 15 backend:

1. **Broken Read Schema:** Expects `breakdown_by_perturbation`, `overall_rdf`, `baseline_f1`, `worst_case_f1` instead of `RobustnessArtifact.sweeps[]` (`perturbator_name`, `truth_preserving`, `seed`, `clean_run_id`, `aupc_by_metric`, `all_perturbed_fingerprints_distinct`, `runs[].rdf_points[]` with `clean_value`, `perturbed_value`, `rdf`, `raw_delta`, `guard_reason`, `text_mutated`).
2. **Silent Fake-Data Fallback:** On `404` or parse mismatch (`NoiseRobustnessPlot.tsx#L62-L94`), `catch` synthesizes fabricated curves instead of rendering an explicit empty/unavailable state—violating Suite 15's anti-simulation discipline.
3. **Broken `POST /stress-test` Request:** Sends `{ run_id, perturbation_types: [..., "synonym_replacement"], noise_levels }`, whereas backend `StressTestRequest` requires `benchmark_id`, server-local `source_paths`, optional `seed`, and supports only `typo_insertion` and `sentence_shuffle` (including clean intensity `0.0`).
4. **No Worker Capability Gate:** Does not surface RFC 9457 `501 worker-extra-required` cleanly when `[worker]` is absent.

---

## 2. Target Scope & Deliverables

1. **Typed `RobustnessArtifact` Frontend Support (`api/types.ts`, `api/client.ts`):**
   - Align TypeScript types with OpenAPI (`RobustnessArtifact | NoiseRobustnessReportDetail`) and create a pure projection helper in `panels/evaluation/inspector/retrieval/` (with `node:test` coverage) normalizing measured `RobustnessArtifact` sweeps and explicitly tagging bundled legacy demo curves as historical demos.
2. **Measured Curve & Guardrail Visualization (`NoiseRobustnessPlot.tsx`):**
   - Plot per-metric score trajectories (`perturbed_value` / `rdf` / `raw_delta`) across intensities (`0.0` clean baseline through `noise_levels`) with a metric selector across `aupc_by_metric` keys.
   - Surface `aupc_by_metric`, `truth_preserving` badge, `seed`, `clean_run_id` / per-intensity `run_id`, `all_perturbed_fingerprints_distinct` integrity warning, and explicit `RDFPoint.guard_reason` tooltips/badges (when RDF is guarded at low denominators).
   - Remove synthetic fallback curves on error/404; render an actionable empty/error state with a sweep launcher instead.
3. **Pre-Stage-1 Sweep Execution Form (`NoiseRobustnessPlot.tsx` & `ExecuteEvaluationPage.tsx`):**
   - Update `StressTestRequest` UI controls to supply `benchmark_id`, `source_paths`, `perturbation_types` (`typo_insertion`, `sentence_shuffle`), `noise_levels`, and `seed`.
   - Disable/annotate execution when `[worker]` is unavailable (`501 worker-extra-required`).

---

## 3. Acceptance Criteria

- [x] `NoiseRobustnessPlot` renders real persisted `RobustnessArtifact` JSON (`sweeps`, `aupc_by_metric`, `rdf_points`, `guard_reason`, `all_perturbed_fingerprints_distinct`) without throwing or falling back to synthetic curves.
- [x] `404` on `/reports/{id}/robustness` renders an explicit "No measured robustness study" empty state rather than fabricated data.
- [x] Stress-test execution submits valid `StressTestRequest` (`benchmark_id`, `source_paths`, supported operators, `seed`) and handles `501 worker-extra-required` cleanly.
- [x] Pure projection tests pass under `npm test` and `npm run build` succeeds.
