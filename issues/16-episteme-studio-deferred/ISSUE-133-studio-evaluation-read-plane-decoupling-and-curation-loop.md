# [ISSUE-133] `episteme-studio` Evaluation Workbench Overhaul (Suite 15), Read-Plane Decoupling & Curation Loop

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-133` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — Evaluation Read-Plane Isolation, Suite 15 Workbench & HITL Adjudication |
| **Target Package(s)** | `packages/episteme-studio/` (`adapters/evaluation/`, `services/evaluation_service.py`, `api/evaluation.py`, `frontend/src/panels/evaluation/`), `tests/architecture/test_package_boundaries.py` |
| **Priority** | **High** (Aligns Studio with Suite 15 `episteme-eval` & completes read-plane isolation) |
| **Status** | `Deferred` *(Blocked on Suite 15 stabilization & `ISSUE-152` hexagonal ports)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | [ISSUE-152](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md), [ISSUE-127](../15-scientific-evaluation-and-benchmarking/ISSUE-127-evaluation-contracts-typed-scopes-and-package-extraction.md), [ISSUE-128](../15-scientific-evaluation-and-benchmarking/ISSUE-128-run-scope-hydration-bipartite-alignment-ledger-and-caching.md), [ISSUE-134](../15-scientific-evaluation-and-benchmarking/ISSUE-134-schema-agnostic-graph-qa-and-reasoning-lift-evaluation.md) |
| **Governing ADR & Plan** | [ADR-0027](../../docs/adr/0027-contract-driven-hexagonal-evaluation-and-benchmark-architecture.md) \| [Suite 15 Index](../15-scientific-evaluation-and-benchmarking/index.md) \| [ISSUE-121](../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md) |

---

## 1. Architectural Problem Statement

Suite 13 moved `episteme-pipeline` into the optional `[worker]` extra in [`packages/episteme-studio/pyproject.toml`](../../packages/episteme-studio/pyproject.toml), and Suite 15 extracted standalone `packages/episteme-eval/` with pure evaluation contracts in `episteme_contracts.evaluation` and `episteme_contracts.curation`.

Inspection of `episteme-studio`'s evaluation layer reveals four structural gaps that must be resolved during the Studio redesign:

1. **Unconditional `episteme_eval` Import Crash in Read-Only Deployments:**
   - [`evaluation_service.py#L18`](../../packages/episteme-studio/src/episteme_studio/services/evaluation_service.py#L18) unconditionally imports [`evaluation_adapter.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py#L39-L60), which performs top-level imports of `episteme_eval.*`.
   - Because [`test_package_boundaries.py#L134-L155`](../../tests/architecture/test_package_boundaries.py#L134-L155) only inspects `domain/`, `api/`, and `adapters/event_mapper.py`, this transitive coupling passes AST checks yet crashes read-only `/api/evaluation/*` endpoints whenever `[worker]` is not installed.
2. **Monolithic `evaluation_adapter.py` Duplicating Alignment & Scoring Logic:**
   - [`evaluation_adapter.py`](../../packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py) mixes filesystem benchmark discovery, JSON-LD poset parsing, ad-hoc node/edge overlay alignment, borderline adjudication queues, calibration binning, Lakatosian trajectory math, leaderboard Pareto calculation, and live harness execution in a single god adapter.
3. **Suite 15 Evaluation Capabilities Missing from Studio's Workbench:**
   - Suite 15 (`ISSUE-127`–`ISSUE-134`, `ISSUE-147`) introduced role-view `RunSnapshot` hydration, dual-mode `GraphAlignment` ($\pi_V, \pi_E, \pi_{E^{(2)}}$), exact + calibrated soft scorers, $K \times K$ and $(K+2) \times (K+2)$ (`OMITTED`/`SPURIOUS`) confusion matrices, 5-condition schema-agnostic **Graph-QA reasoning lift** ($\Delta_{\text{mem}}, \Delta_{\text{RAG}}, \Delta_{\text{L3-L2}}, \Delta_{\text{extract\_loss}}, S_{\text{con}}$), controlled same-backbone baselines, stage ablations (`run_from_stage`), cluster bootstrap CIs ($N < 20$ low-power guard), `RunUsageSummary` cost/latency Pareto frontiers, and reference-free profiling (`ISSUE-147`). Studio's evaluation API and UI do not yet surface these contracts cleanly.
4. **Adjudications Disconnected from `EpistemicCurationLedger`:**
   - Human adjudications saved in Studio write to a local Studio JSON file rather than exporting versioned `EpistemicCurationLedger` overrides (`episteme_contracts.curation`) and `EvaluationJudgment` records (`episteme_contracts.evaluation`) that feed back into subsequent pipeline runs and Krippendorff's $\alpha$ tracking.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Decompose `evaluation_adapter.py` Behind Hexagonal Ports (`ISSUE-152`)

Delete the monolithic `evaluation_adapter.py` (`[NO LEGACY]`) and replace it with four cohesive `< 400`-line adapters under `packages/episteme-studio/src/episteme_studio/adapters/evaluation/` implementing `EvaluationReadPort`, `CurationLedgerPort`, and `EvaluationExecutionPort`:

1. **`report_reader.py` (`EvaluationReportReader` — Pure Read Plane):**
   - Imports **strictly** `episteme_contracts.{evaluation,runs,curation}` and stdlib.
   - Reads persisted `EvaluationReport` and `GraphAlignment` JSON artifacts, projects `EvaluationGraphOverlay` (matched, borderline, hallucinated, omitted ghost nodes/edges) directly from `GraphAlignment` without recomputing embeddings, and serves confusion matrices, calibration reliability diagrams, Graph-QA 5-condition lift tables, cluster bootstrap CIs, Pareto efficiency frontiers (`RunUsageSummary`), and comparative ablation matrices.
2. **`benchmark_catalog.py` (`BenchmarkCatalogReader` — Pure Read Plane):**
   - Imports **strictly** `episteme_contracts` + `epistemetrics` (`networkx`, `pyyaml`, `json`).
   - Discovers, previews, and validates the 3-tier benchmark portfolio (STNB JSON-LD, SciERC, SciFact, Arg-Microtexts, AbstRCT, Re-DocRED, Text2KGBench, Graph-QA benchmarks) in read-only mode without `episteme-pipeline` or `episteme-eval`.
3. **`curation_bridge.py` (`EvaluationCurationBridge` — Read/Write Contract Ledger):**
   - Persists expert node/edge/rubric decisions as immutable `EvaluationJudgment` entries with reviewer provenance, computes Krippendorff's $\alpha$, and compiles approved/rejected alignments directly into versioned `EpistemicCurationLedger` (`RelationOverride`, `must_link_entities`, `cannot_link_entities`) artifacts consumable by `PipelineInput.curation_ledger_path`.
4. **`job_worker.py` (`EvaluationJobWorker` — Optional `[worker]` Plane Only):**
   - Keeps `episteme-eval` and `episteme-pipeline` strictly inside `episteme-studio[worker]`.
   - Loaded lazily in `lifespan.py` to power execution endpoints (`evaluate_run`, `evaluate_manifest`, `start_evaluation_job`, `adjudicate_and_recalculate`, `run_stress_test`, `run_stage_ablation`) and dynamic evaluator/baseline discovery (`ISSUE-152`). When `[worker]` is absent, execution endpoints return RFC 9457 `501 Not Implemented` (`type="worker-extra-required"`) while **100% of read endpoints remain operational**.

### 2.2 Suite 15 Research Workbench Views (`frontend/src/panels/evaluation/`)

Upgrade the Studio Evaluation Workspace (using the `ISSUE-148` UI shell and `ISSUE-150` URL routes `/evaluation/$reportId/*`) to surface Suite 15's scientific contracts directly:
- **Domain & Role-View Scorecard:** Filterable by `EvaluationDomain` (`Grounding`, `KnowledgeGraph`, `ArgumentGraph`, `TheoryNet`, `Cascade`, `Retrieval/GraphQA`, `TemporalTrajectory`, `UnsupervisedProfiling`), showing `StrictExact` vs. calibrated Soft $F_1$ with cluster bootstrap CIs and explicit `$N < 20$` low-power badges.
- **Confusion Matrix & Error Taxonomy Inspector:** Interactive $K \times K$ and $(K+2) \times (K+2)$ (`OMITTED`/`SPURIOUS`) matrices (`MCC`, Cohen's $\kappa$) with click-through to the underlying L1/L2/L3 graph alignment overlay.
- **Graph-QA 5-Condition Reasoning Lift View (`ISSUE-134`):** Visualizes $\Delta_{\text{mem}}, \Delta_{\text{RAG}}, \Delta_{\text{L3-L2}}, \Delta_{\text{extract\_loss}}$, and $S_{\text{con}}$ at fixed token budgets $B_{\text{ctx}}$.
- **Ablation, Baseline & Pareto Frontier View (`ISSUE-131`, `ISSUE-132`):** Compares same-backbone/external baselines and `run_from_stage()` isolated vs. compounded ablations against `RunUsageSummary` USD/token/latency cost.
- **Decision-Centric Adjudication Desk:** Uses `CARD_ACTIONS` geometry (`ISSUE-148`) with inline `CiteChip` L1 evidence previews and 1-click adjudication export to `EpistemicCurationLedger`.

---

## 3. Acceptance Criteria

- [ ] `packages/episteme-studio/src/episteme_studio/adapters/evaluation_adapter.py` is deleted and replaced by `< 400`-line single-responsibility adapters implementing `ISSUE-152` ports with zero duplicated alignment or metric formulas.
- [x] `test_package_boundaries.py` verifies zero `episteme_pipeline` or `episteme_eval` imports across the entire Studio read plane.
- [ ] With `episteme_pipeline` and `episteme_eval` blocked via `sys.meta_path`, all `/api/evaluation/*` read endpoints return `200 OK` and execution endpoints return RFC 9457 `501 ProblemDetail`.
- [x] Submitting borderline edge adjudications exports a valid `EpistemicCurationLedger` JSON artifact (`curation_ledger_fingerprint` updated), records `EvaluationJudgment` items with reviewer provenance, and reports live Krippendorff's $\alpha$ when reviews overlap and the worker is available.
- [x] Both Suite 15 ablation results round-trip through a versioned artifact. Studio reads saved studies with the optional worker imports blocked and reports missing artifacts and telemetry explicitly.
- [x] Expose stage-ablation execution through `EvaluationExecutionPort` and verify it with a worker-enabled Studio deployment.
- [ ] Studio Evaluation Workbench renders Suite 15 `GraphAlignment` overlays, $(K+2)\times(K+2)$ confusion matrices, 5-condition Graph-QA lift, cluster bootstrap CIs ($N<20$ guard), and `RunUsageSummary` Pareto frontiers directly from persisted `episteme_contracts.evaluation` artifacts.
- [ ] Verify discovery, preview, and validation across the full three-tier benchmark portfolio in §2.1.
- [ ] Add node and rubric adjudication with reviewer provenance, including node must-link and cannot-link ledger overrides.

The four adapters in §2.1 are each under 400 lines. The legacy worker overlay, simulated robustness sweeps, and heuristic metric adjustments after adjudication still need work before the alignment and scoring criterion can be closed.

The worker-free API serves saved alignment overlays, calibration bins, query retrieval diagnostics, and leaderboard and Pareto results. Report detail retains canonical confusion matrices, Graph-QA metrics, and confidence intervals when present. Tests block `episteme_pipeline`, `episteme_eval`, and Studio's evaluation worker modules. They verify the persisted read paths, RFC 9457 `404` responses for missing canonical diagnostics, and RFC 9457 `501` responses on the covered execution routes. The criterion covering every read and execution route remains open.

- **Leaderboard and Pareto API verified.** Both standalone and nested `EvaluationReport` artifacts supply the canonical metrics. Report `CostLatencyProfile` values take precedence, with the matching manifest's `RunUsageSummary` and timing filling gaps. Cost, duration, and logical tokens are nullable. Each canonical row lists any unavailable requested objectives and participates in the frontier only when all requested objectives are available. Studio uses metric direction from the contract and the same dominance function as Suite 15. Benchmarks and differing metric domains, units, or directions are evaluated independently. Legacy-only views retain demo defaults. When canonical results are selected, older rows can still appear below them, and only canonical rows participate in the frontier.
- **Pareto artifact limits.** Suite 15's `ParetoFrontierReport` contains objective coordinates and ranks in memory. The persisted `pareto_frontier` slice projection carries aggregate metrics and frontier run IDs, with no full candidate cohort or objective coordinates for filtered Studio views. Studio derives the requested frontier from the saved metrics and telemetry. Fully serialized placeholder profiles can be indistinguishable from genuinely zero-valued telemetry. A matching run manifest or explicitly saved individual fields resolves that ambiguity.
- **Persisted ablation diagnostics verified.** Both `StageAblationOrchestrator` methods publish a version 1 `AblationArtifact` when constructed with `reports_dir` set to Studio's reports root. A completed execution atomically replaces the JSON for that study ID. `GET /api/evaluation/ablations/{study_id}` serves saved stage and seed metadata, run lineage, per-run reuse and invalidation evidence, Suite 15 aggregate rows and comparisons, and Oracle-vs-Compounded propagation loss. The endpoint returns RFC 9457 `404` for a missing study and `500` for an unreadable or unsupported artifact.
- **Ablation telemetry and evidence.** Each run records its available usage summary and timing separately. Aggregate telemetry is null if any seed lacks the relevant evidence, and marginal cost or timing is null if either cohort lacks it. Embedded evaluation reports and comparisons retain their canonical cost profiles. Reuse verification records the outcome of Suite 15's upstream fingerprint check and the phase ordinals. Raw fingerprint pairs reside in the run manifests.
- **Studio stage-ablation jobs.** `POST /api/evaluation/jobs/ablation` takes a catalog benchmark ID, server-local corpus file paths, a stage key, two named CSLS variants, and optional distinct seeds. The first variant is the comparison baseline. Poll `GET /api/evaluation/jobs/{job_id}` and use the returned `study_id` with the existing artifact GET. Studio allocates a unique study ID and uses the configured run, artifact, and reports directories. Each seed gets a fresh base run. Its variants use the same model configuration and upstream artifacts, with separate LLM caches for the base and each variant. The saved table retains each variant's CSLS setting.
- **Supported execution and verification.** With `[worker]` installed and pipeline execution enabled, Studio can vary CSLS in `global_relations` or `entity_consolidation` for SciERC or structuralist references, and ARC CSLS in `argument_mining` for structuralist references. The Suite 15 SciERC KG factory ends at entity maturation. The structuralist path uses the TheoryNet factory and STNB reference views. Deterministic model ports verified the SciERC global-relations path and the STNB consolidation and argument-mining paths. Each job completed and its saved study was served by GET, with verified upstream fingerprints for both seeds. Blocking worker imports produced the existing RFC 9457 `501 worker-extra-required` response on submission.
- **Configuration and execution gaps.** Production execution uses environment-derived model settings and built-in pipeline configuration, with the benchmark schema. It needs configured generation and embedding providers and the pipeline's `[local-rerank]` extra for the default cross-encoder. The deterministic runs used test adapters. Production provider access, provider-specific seed behavior, and full corpora remain unverified. Studio has no ablation request fields for custom model or component factories, arbitrary config sweeps, or paired Oracle-Upstream and Compounded inputs. Dedicated argument benchmark execution needs an argument reference wired into Studio's catalog and suite composition. Unsupported or unavailable references and missing corpus files fail the queued job. Historical standalone reports lack the study metadata required for backfill, and the read route requires a known study ID. Independent library runs should supply distinct study and run IDs when sharing stores.

The STNB pilot and bundled demo reports predate the canonical report schema. Calibration and retrieval keep the demo diagnostics for those reports. Component evidence still uses demo data. Node and rubric curation and workbench rendering remain open.

### WP-2A benchmark catalog audit

The worker-free catalog uses the Suite 15 tier identifiers, SciERC schema, STNB JSON-LD relation and anchor conventions, and the existing `GraphQABenchmarkReference` contract. Tests exercise catalog and validation routes in a fresh interpreter with `episteme_eval`, `episteme_pipeline`, and Studio worker modules blocked.

| Tier | Worker-free verification | Remaining evidence |
| :--- | :--- | :--- |
| **1 · External component benchmarks** | The checked-in `eval_scierc.yaml` is discovered and reports whether its gold file exists. A temporary manifest and two-document SciERC JSON Lines split verify discovery, bounded document preview, document and sentence counts, and validation of spans, relation endpoints, and closed-schema labels. | The declared `datasets/scierc/test.json` is absent from version control. Suite 15's portfolio tests construct local samples for SciERC, SciFact (claims and corpus JSONL), Arg-Microtexts (GrapAT XML), AbstRCT (paired BRAT `.ann` and `.txt`), Re-DocRED (JSON), and Text2KGBench (text/triple records and ontology). Studio coverage for the five other raw formats remains open. Their normalization and schema construction live in the Suite 15 loaders, and there are no checked-in evaluation manifests or full splits for those formats. |
| **2 · Graph-QA** | Studio discovers normalized `GraphQABenchmarkReference` resources named `*.graphqa.json` under the catalog data roots. A temporary contract fixture verifies question and answer preview, corpus-regime metadata, and validation of the shared schema and query IDs. | QASPER, MuSiQue, post-cutoff, and counterfactual source splits have no checked-in files or evaluation manifests. The Suite 15 worker loaders normalize the upstream formats and enforce regime-specific leakage controls. Raw-source catalog coverage, publication evidence, and closed-book mask provenance remain open. STNB competency YAML contains retrieval targets and belongs to the STNB catalog path. |
| **3 · Structuralist STNB** | The checked-in CPM, Festinger–Carlsmith, cognitive dissonance, Freud, and Wundt gold files pass discovery, bounded preview, and structural validation. Studio projects their labels, types, and source anchors and checks acyclicity on specialization edges. It reads both competency-query sidecars using their `gold_target_ids` and previews the CPM retrieval suite. | This check covers gold and query structure. Primary-source span fidelity, full-document evaluation, and the German scholar agreement ceilings are outside the verified catalog paths. The checked-in German metadata records scholar adjudication as pending. |

Manifest listings retain the declared gold path and report local resolution and availability. The catalog resolves manifest gold files within its data directory. Malformed or unsupported validation inputs receive structured issues. The full portfolio and all-route verification criteria remain open.

---

## 4. Verification & Testing

- **Read-Plane Isolation & Contract Tests:** `rtk uv run pytest tests/architecture packages/episteme-studio/tests/test_studio_readonly_isolation.py packages/episteme-studio/tests/test_evaluation_backend.py`.
- **Curation Round-Trip Test:** Verify adjudicated `EpistemicCurationLedger` validates cleanly against `episteme_contracts.curation` and produces deterministic SHA-256 fingerprints.
