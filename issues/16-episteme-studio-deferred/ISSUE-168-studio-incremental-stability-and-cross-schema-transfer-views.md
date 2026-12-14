# [ISSUE-168] Incremental Ingestion Stability & Cross-Schema Transfer Views

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-168` |
| **Domain / Category** | `16-Episteme Studio` — Advanced Suite 15 Orchestration Diagnostics *(Optional / Research)* |
| **Target Package(s)** | `packages/episteme-contracts/` (if persisting versioned artifacts) + `packages/episteme-studio/` (`ports/evaluation.py`, `adapters/evaluation/`, `api/evaluation.py`, `frontend/src/panels/evaluation/`) |
| **Priority** | **Low / Medium** *(Currently CLI/library-only in `episteme-eval`; Studio surfaces everything else first)* |
| **Status** | `Open` |
| **Prerequisites** | Suite 15 (`ISSUE-131`), [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-162](resolved/ISSUE-162-studio-stage-ablation-workbench-and-job-execution.md) |
| **Related Issues** | [ISSUE-161](ISSUE-161-studio-measured-robustness-artifact-plot-and-stress-wiring.md), [ISSUE-165](ISSUE-165-studio-faithfulness-error-buckets-and-paired-significance-views.md) |

---

## 1. Problem Statement

Suite 15 `WP-5` ([`ISSUE-131`](../15-scientific-evaluation-and-benchmarking/ISSUE-131-controlled-baselines-stage-ablation-and-end-to-end-robustness.md)) delivered two additional orchestrators in `packages/episteme-eval/src/episteme_eval/orchestration/` that currently have **no** persisted artifact contract, Studio read endpoint, or UI visualization:

1. **[`IncrementalIngestionRunner`](../../packages/episteme-eval/src/episteme_eval/orchestration/incremental.py) (`IncrementalStabilityReport`):**
   - Compares single-batch ingestion against 1-document-at-a-time stream permutations (forward, reverse, shuffled), emitting `IncrementalStepSnapshot` trajectories (`entity_count`, `triple_count`, `atom_count`, `duplicate_entity_rate`, `cross_document_contradiction_count`, `s_used`, `dqbaf_mean_tau`, `dqbaf_max_tau_drift`), `OrderPairInvariance` (`aligned_node_jaccard`, `aligned_edge_jaccard`, `dqbaf_mean_abs_tau_drift`), and `s_used_monotone_by_order`.
2. **[`CrossSchemaTransferRunner`](../../packages/episteme-eval/src/episteme_eval/orchestration/transfer.py) (`CrossSchemaTransferReport`):**
   - Freezes prompts and calibrated aligner thresholds on a source `SchemaConfig` and swaps only the target `SchemaConfig`, emitting `prompts_frozen_verified`, `thresholds_frozen_verified`, `source_report`, `target_report`, `comparison` (`EvaluationComparison`), `transfer_retention_ratio`, `retention_guard_reason`, `empty_prediction_rate_delta`, and `schema_parse_failure_rate_delta`.

---

## 2. Target Scope & Deliverables

1. **Shared Persisted Artifact Envelopes (`episteme_contracts`):**
   - Lift or wrap `IncrementalStabilityReport` and `CrossSchemaTransferReport` into versioned pure Pydantic artifact envelopes in `episteme_contracts` (mirroring `AblationArtifact` and `RobustnessArtifact`) with deterministic filenames under `reports_dir`.
2. **Worker-Free Read Endpoints (`episteme-studio` backend):**
   - Add `GET /api/evaluation/incremental/{study_id}` and `GET /api/evaluation/transfer/{study_id}` in `EvaluationReadPort` / `report_reader.py` / `api/evaluation.py` (with `sys.meta_path` worker-free isolation tests).
   - Optionally expose async execution jobs in `EvaluationExecutionPort` (`[worker]` gated, `501` otherwise).
3. **Diagnostic Panels (`episteme-studio` frontend):**
   - **Incremental Stability View:** Per-order step trajectory chart (`duplicate_entity_rate`, `s_used`, `dqbaf_mean_tau`, `dqbaf_max_tau_drift`), monotonicity badges (`s_used_monotone_by_order`), and pairwise order-invariance matrix (`aligned_node_jaccard`, `aligned_edge_jaccard`).
   - **Cross-Schema Transfer View:** Source vs. target `SchemaConfig` version/fingerprint header, `prompts_frozen_verified` / `thresholds_frozen_verified` invariant badges, `transfer_retention_ratio` (with `retention_guard_reason`), and `EvaluationComparison` delta table.

---

## 3. Acceptance Criteria

- [ ] Saved incremental-stability and cross-schema-transfer artifacts load via `GET` endpoints with `episteme_pipeline` and `episteme_eval` blocked.
- [ ] Frontend renders order-invariance Jaccards, step trajectories, schema-transfer retention ratios, and frozen-hyperparameter verification badges cleanly.
- [ ] `pytest tests/architecture packages/episteme-studio/tests` and `cd packages/episteme-studio/frontend && npm test && npm run build` pass.
