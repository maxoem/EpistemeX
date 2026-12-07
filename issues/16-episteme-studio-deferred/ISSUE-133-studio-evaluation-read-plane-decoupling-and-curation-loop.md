# [ISSUE-133] `episteme-studio` Evaluation Read-Plane Decoupling, Adapter Decomposition & Curation Loop

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-133` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — Read-Plane Isolation, Adapter Decomposition & HITL Adjudication |
| **Target Package(s)** | `packages/episteme-studio/` (`adapters/`, `services/`, `api/`, `pyproject.toml`), `tests/architecture/test_package_boundaries.py` |
| **Priority** | **High** (Post-Suite 15 & Studio Redesign; completes `ISSUE-122` read-plane isolation) |
| **Status** | `Deferred` *(Blocked on Suite 15 backend contracts & upcoming `episteme-studio` redesign)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | [ISSUE-127](../15-scientific-evaluation-and-benchmarking/ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md), [ISSUE-128](../15-scientific-evaluation-and-benchmarking/ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md), `ISSUE-122` (`Implemented`) |
| **Governing ADR & Plan** | [ADR-0027 Proposal](../15-scientific-evaluation-and-benchmarking/ADR-0027-PROPOSAL-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [ISSUE-121](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) |

---

## 1. Architectural Problem Statement

Suite 13 (`ISSUE-122`) removed `episteme-pipeline` from mandatory `[project].dependencies` in [`packages/episteme-studio/pyproject.toml`](../../packages/episteme-studio/pyproject.toml#L11-L26), moving it into the optional `worker` extra so read-only Studio deployments stay lightweight.

However, inspection of `episteme-studio`'s evaluation layer uncovered three structural violations that should be resolved once `episteme-eval` (`Suite 15`) and the upcoming `episteme-studio` redesign are ready:

1. **Unconditional Import Crash in Read-Only Deployments:**
   - [`evaluation_service.py#L18`](../../packages/episteme-studio/src/episteme_studio/services/evaluation_service.py#L18) unconditionally imports [`evaluation_adapter.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py#L31-L52), which performs top-level imports of `episteme_pipeline.evaluation.*` (until final `WP-6` cutover migrates Studio's worker plane onto `episteme_eval.*`, because `evaluation_adapter.py` and the 1,733-line `test_evaluation_backend.py` directly invoke legacy `EvaluationHarness` / `BaselineNaiveKG` / `compute_run_comparisons` symbols that cannot be swapped via a mechanical import repoint in `WP-1`).
   - Because [`test_package_boundaries.py#L126-L146`](../../tests/architecture/test_package_boundaries.py#L126-L146) (`test_episteme_studio_read_plane_never_imports_pipeline`) only inspects `domain/`, `api/`, and `adapters/event_mapper.py`, this transitive coupling passes AST checks yet crashes read-only `/api/evaluation/*` endpoints when `[worker]` is not installed.
2. **3,671-Line God Adapter Re-Implementing Alignment & Scoring Logic:**
   [`evaluation_adapter.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py) mixes filesystem benchmark discovery, JSON-LD poset parsing, ad-hoc node/edge overlay alignment, borderline adjudication queues, calibration binning, Lakatosian trajectory math, leaderboard Pareto calculation, and live harness execution in a single 3,671-line class.
3. **Adjudications Disconnected from `EpistemicCurationLedger`:**
   Human adjudications saved in Studio (`save_adjudications`) write to a local Studio JSON file rather than exporting versioned `EpistemicCurationLedger` overrides (`episteme_contracts.curation`) and `EvaluationJudgment` records (`episteme_contracts.evaluation`) that feed back into subsequent pipeline runs and Krippendorff's $\alpha$ tracking.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Decompose `evaluation_adapter.py` into Focused Read-Plane vs. Worker-Plane Adapters

Delete the 3,671-line monolith (`[NO LEGACY]`) and replace it with four cohesive `< 400`-line modules under `packages/episteme-studio/src/episteme_studio/adapters/evaluation/`:

1. **`report_reader.py` (`EvaluationReportReader` — Pure Read Plane):**
   - Imports **strictly** `episteme_contracts.evaluation`, `episteme_contracts.runs`, and stdlib.
   - Reads persisted `EvaluationReport` and `GraphAlignment` JSON artifacts, builds `EvaluationGraphOverlay` (matched, borderline, hallucinated, and omitted ghost nodes/edges) directly from `GraphAlignment` without recomputing embeddings, and serves reliability diagrams, confusion matrices, Pareto leaderboards, and comparative tables.
2. **`benchmark_catalog.py` (`BenchmarkCatalogReader` — Pure Read Plane):**
   - Imports **strictly** `episteme_contracts` + `epistemetrics` (`networkx`, `pyyaml`, `json`).
   - Discovers, previews, and validates STNB JSON-LD, SciERC, and Peldszus & Stede benchmark metadata in read-only mode without `episteme-pipeline` or `episteme-eval`.
3. **`curation_bridge.py` (`EvaluationCurationBridge` — Read/Write Contract Ledger):**
   - Persists expert node/edge/rubric decisions as immutable `EvaluationJudgment` entries and compiles approved/rejected alignments directly into versioned `EpistemicCurationLedger` (`RelationOverride`, `must_link_entities`, `cannot_link_entities`) artifacts consumable by `PipelineInput.curation_ledger_path`.
4. **`job_worker.py` (`EvaluationJobWorker` — Optional `[worker]` Plane Only):**
   - Keeps `episteme-eval[pipeline]` and `episteme-pipeline` strictly inside `episteme-studio[worker]`.
   - Loaded lazily inside execution endpoints (`evaluate_run`, `evaluate_manifest`, `start_evaluation_job`, `adjudicate_and_recalculate`, `run_stress_test`) using `RunSnapshot` + `episteme_eval`. When `[worker]` is not installed, execution endpoints return an RFC 9457 `501 Not Implemented` `ProblemDetail` (`type="worker-extra-required"`) while **100% of read endpoints remain operational**.

### 2.2 Tighten Architectural Boundary Fitness Tests & Standalone CI (`ISSUE-121`)

1. Expand `test_episteme_studio_read_plane_never_imports_pipeline()` in [`tests/architecture/test_package_boundaries.py`](../../tests/architecture/test_package_boundaries.py) to cover **all** modules under `episteme_studio/` *except* `adapters/worker.py`, `runtime/executor.py`, and `adapters/evaluation/job_worker.py`, forbidding both `episteme_pipeline` and `episteme_eval` in the read plane.
2. Add a deterministic `TestClient` integration test in `packages/episteme-studio/tests/test_studio_readonly_isolation.py` using a `sys.meta_path` import blocker denying `episteme_pipeline` and `episteme_eval`, verifying that `create_app()` boots cleanly and `GET /api/evaluation/reports`, `GET /api/evaluation/benchmarks`, and `GET /api/evaluation/reports/{id}/overlay` return `200 OK`.
3. Coordinate with [`ISSUE-121`](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) to add `studio-readonly-isolation` to GitHub Actions CI.

---

## 3. Acceptance Criteria

- [ ] `packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py` (3,671 lines) is decomposed into `< 400`-line single-responsibility modules with zero duplicated graph-alignment or metric formulas.
- [ ] `test_package_boundaries.py` verifies zero `episteme_pipeline` or `episteme_eval` imports across the entire Studio read plane (`domain/`, `api/`, `services/`, and read adapters).
- [ ] With `episteme_pipeline` and `episteme_eval` blocked via `sys.meta_path` (or absent in an isolated `uv venv` installing `episteme-studio` without `[worker]`), all Studio read endpoints return `200 OK` and execution endpoints return structured RFC 9457 `501 ProblemDetail`.
- [ ] Submitting borderline adjudications in Studio exports a valid `EpistemicCurationLedger` JSON artifact (`curation_ledger_fingerprint` updated), records `EvaluationJudgment` items with reviewer provenance, and reports live Krippendorff's $\alpha$.
