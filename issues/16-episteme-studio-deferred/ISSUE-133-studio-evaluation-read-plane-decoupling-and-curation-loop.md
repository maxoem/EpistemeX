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
- [x] With `episteme_pipeline`, `episteme_eval`, and Studio's evaluation worker modules blocked via `sys.meta_path`, all `/api/evaluation/*` read endpoints return `200 OK` with valid fixtures and worker-required endpoints return RFC 9457 `501 ProblemDetail` (`worker-extra-required`). Local mutations retain their documented behavior.
- [x] Submitting borderline edge adjudications exports a valid `EpistemicCurationLedger` JSON artifact (`curation_ledger_fingerprint` updated), records `EvaluationJudgment` items with reviewer provenance, and reports live Krippendorff's $\alpha$ when reviews overlap and the worker is available.
- [x] Both Suite 15 ablation results round-trip through a versioned artifact. Studio reads saved studies with the optional worker imports blocked and reports missing artifacts and telemetry explicitly.
- [x] Expose stage-ablation execution through `EvaluationExecutionPort` and verify it with a worker-enabled Studio deployment.
- [ ] Studio Evaluation Workbench renders Suite 15 `GraphAlignment` overlays, $(K+2)\times(K+2)$ confusion matrices, 5-condition Graph-QA lift, cluster bootstrap CIs ($N<20$ guard), and `RunUsageSummary` Pareto frontiers directly from persisted `episteme_contracts.evaluation` artifacts.
- [ ] Verify discovery, preview, and validation across the full three-tier benchmark portfolio in §2.1.
- [x] Add node adjudication with reviewer provenance and must-link/cannot-link ledger overrides.
- [x] Add rubric adjudication with reviewer provenance.

The four adapters in §2.1 are each under 400 lines. Studio serves graph overlays from saved alignment and the bundled Festinger demo fixture. It runs measured pre-Stage-1 robustness sweeps through Suite 15. Heuristic metric adjustments after adjudication still need work before the alignment and scoring criterion can be closed.

The worker-free API serves saved alignment overlays, calibration bins, query retrieval diagnostics, and leaderboard and Pareto results. Report detail retains canonical confusion matrices, Graph-QA metrics, and confidence intervals when present.

- **Leaderboard and Pareto API verified.** Both standalone and nested `EvaluationReport` artifacts supply the canonical metrics. Report `CostLatencyProfile` values take precedence, with the matching manifest's `RunUsageSummary` and timing filling gaps. Cost, duration, and logical tokens are nullable. Each canonical row lists any unavailable requested objectives and participates in the frontier only when all requested objectives are available. Studio uses metric direction from the contract and the same dominance function as Suite 15. Benchmarks and differing metric domains, units, or directions are evaluated independently. Legacy-only views retain demo defaults. When canonical results are selected, older rows can still appear below them, and only canonical rows participate in the frontier.
- **Pareto artifact limits.** Suite 15's `ParetoFrontierReport` contains objective coordinates and ranks in memory. The persisted `pareto_frontier` slice projection carries aggregate metrics and frontier run IDs, with no full candidate cohort or objective coordinates for filtered Studio views. Studio derives the requested frontier from the saved metrics and telemetry. Fully serialized placeholder profiles can be indistinguishable from genuinely zero-valued telemetry. A matching run manifest or explicitly saved individual fields resolves that ambiguity.
- **Persisted ablation diagnostics verified.** Both `StageAblationOrchestrator` methods publish a version 1 `AblationArtifact` when constructed with `reports_dir` set to Studio's reports root. A completed execution atomically replaces the JSON for that study ID. `GET /api/evaluation/ablations/{study_id}` serves saved stage and seed metadata, run lineage, per-run reuse and invalidation evidence, Suite 15 aggregate rows and comparisons, and Oracle-vs-Compounded propagation loss. The endpoint returns RFC 9457 `404` for a missing study and `500` for an unreadable or unsupported artifact.
- **Ablation telemetry and evidence.** Each run records its available usage summary and timing separately. Aggregate telemetry is null if any seed lacks the relevant evidence, and marginal cost or timing is null if either cohort lacks it. Embedded evaluation reports and comparisons retain their canonical cost profiles. Reuse verification records the outcome of Suite 15's upstream fingerprint check and the phase ordinals. Raw fingerprint pairs reside in the run manifests.
- **Studio stage-ablation jobs.** `POST /api/evaluation/jobs/ablation` takes a catalog benchmark ID, server-local corpus file paths, a stage key, two named CSLS variants, and optional distinct seeds. The first variant is the comparison baseline. Poll `GET /api/evaluation/jobs/{job_id}` and use the returned `study_id` with the existing artifact GET. Studio allocates a unique study ID and uses the configured run, artifact, and reports directories. Each seed gets a fresh base run. Its variants use the same model configuration and upstream artifacts, with separate LLM caches for the base and each variant. The saved table retains each variant's CSLS setting.
- **Supported execution and verification.** With `[worker]` installed and pipeline execution enabled, Studio can vary CSLS in `global_relations` or `entity_consolidation` for SciERC or structuralist references, and ARC CSLS in `argument_mining` for structuralist references. The Suite 15 SciERC KG factory ends at entity maturation. The structuralist path uses the TheoryNet factory and STNB reference views. Deterministic model ports verified the SciERC global-relations path and the STNB consolidation and argument-mining paths. Each job completed and its saved study was served by GET, with verified upstream fingerprints for both seeds. Blocking worker imports produced the existing RFC 9457 `501 worker-extra-required` response on submission.
- **Configuration and execution gaps.** Production execution uses environment-derived model settings and built-in pipeline configuration, with the benchmark schema. It needs configured generation and embedding providers and the pipeline's `[local-rerank]` extra for the default cross-encoder. The deterministic runs used test adapters. Production provider access, provider-specific seed behavior, and full corpora remain unverified. Studio has no ablation request fields for custom model or component factories, arbitrary config sweeps, or paired Oracle-Upstream and Compounded inputs. Dedicated argument benchmark execution needs an argument reference wired into Studio's catalog and suite composition. Unsupported or unavailable references and missing corpus files fail the queued job. Historical standalone reports lack the study metadata required for backfill, and the read route requires a known study ID. Independent library runs should supply distinct study and run IDs when sharing stores.

The STNB pilot and bundled demo reports predate the canonical report schema. Calibration and retrieval keep the demo diagnostics for those reports. Component evidence still uses demo data. Workbench rendering remains open.

### WP-2A benchmark catalog audit

The worker-free catalog uses the Suite 15 tier identifiers, SciERC schema, STNB JSON-LD relation and anchor conventions, and the existing `GraphQABenchmarkReference` contract. Tests exercise catalog and validation routes in a fresh interpreter with `episteme_eval`, `episteme_pipeline`, and Studio worker modules blocked.

| Tier | Worker-free verification | Remaining evidence |
| :--- | :--- | :--- |
| **1 · External component benchmarks** | The checked-in `eval_scierc.yaml` is discovered and reports whether its gold file exists. A temporary SciERC split verifies discovery, previews, counts, and span, endpoint, and schema checks. Temporary Re-DocRED, Text2KGBench, SciFact, Arg-Microtexts, and AbstRCT resources verify discovery, availability, bounded previews, and structural validation. | The SciERC gold split, Re-DocRED revised splits with their release relation map, and Text2KGBench splits with their release ontologies are absent from version control. The complete SciFact claims and corpus release also needs verification. Arg-Microtexts and AbstRCT checks use source-format stubs. Full corpus layouts, release annotation variants, and release-wide performance still need verification. |
| **2 · Graph-QA** | Studio discovers normalized `GraphQABenchmarkReference` resources named `*.graphqa.json` under the catalog data roots. A temporary contract fixture verifies question and answer preview, corpus-regime metadata, and validation of the shared schema and query IDs. | QASPER, MuSiQue, post-cutoff, and counterfactual source splits have no checked-in files or evaluation manifests. The Suite 15 worker loaders normalize the upstream formats and enforce regime-specific leakage controls. Raw-source catalog coverage, publication evidence, and closed-book mask provenance remain open. STNB competency YAML contains retrieval targets and belongs to the STNB catalog path. |
| **3 · Structuralist STNB** | The checked-in CPM, Festinger–Carlsmith, cognitive dissonance, Freud, and Wundt gold files pass discovery, bounded preview, and structural validation. Studio projects their labels, types, and source anchors and checks acyclicity on specialization edges. It reads both competency-query sidecars using their `gold_target_ids` and previews the CPM retrieval suite. | This check covers gold and query structure. Primary-source span fidelity, full-document evaluation, and the German scholar agreement ceilings are outside the verified catalog paths. The checked-in German metadata records scholar adjudication as pending. |

Manifest listings retain the declared gold path and report local resolution and availability. The catalog resolves manifest gold files within its data directory. Malformed or unsupported validation inputs receive structured issues. The full portfolio criterion remains open.

#### Re-DocRED and Text2KGBench catalog slice

- A local YAML manifest declares one catalog entry under its filename stem. Set `corpus.dataset_type` to `redocred` or `text2kgbench`, declare `corpus.gold_standard_path`, and supply `corpus.rel_info_path` or `corpus.ontology_path`, respectively. Both files must resolve under the catalog data directory for the entry to be available. The manifest route reports each resource's resolution. The catalog lists the available resources, and the preview route names missing manifest fields.
- Re-DocRED previews show document text, sentence tokens, mention clusters, source relation references, and their names from `rel_info`. Structural checks cover half-open mention spans, sentence and cluster indices, evidence sentence indices when present, and relation IDs when the map is supplied. Text2KGBench previews show sentences and gold triples from JSON arrays or JSON Lines. Structural checks cover sentence and triple fields, record ID uniqueness, the ontology concepts and relations lists, and predicate membership by label or PID when the ontology is supplied.
- Previews return up to 50 rows by default and cap requests at 100. They read and check the declared split to report its full record count. The existing validation route accepts raw `content` and optional `companion_content` JSON text for companion-aware checks. With only `content`, it checks the split's internal structure.
- The fresh-interpreter route tests used temporary files in the shapes of the Suite 15 fixtures, with additional evidence references, JSON Lines and array input, ontology IDs, missing and out-of-root resources, malformed annotations, and preview limits. Full upstream splits are still needed to verify release-wide coverage and performance. Additional ontology evidence is needed to verify subject and object class membership and domain and range constraints. Full three-tier portfolio verification remains open.

#### SciFact catalog slice

- A local manifest declares `corpus.dataset_type: scifact`, `corpus.gold_standard_path` for claims JSON Lines, and `corpus.corpus_path` for corpus JSON Lines. Studio requires both local files for availability and uses the manifest filename stem as the catalog ID.
- Claim previews show source IDs, verdicts, cited document IDs, and rationale sentence text from the indexed abstracts. A present but empty evidence map gives `Insufficient Evidence`. Claims with citations and no evidence field appear as `Unlabeled`. The paired-preview limit is 50 by default and caps at 100 rows, with the full claim count.
- Raw `content` validation checks claim IDs, fields, evidence labels, and sentence index types. Supplying the corpus as `companion_content` also checks unique abstract IDs, cited and gold document references, and zero-based sentence bounds.
- Fresh-interpreter API tests used temporary JSON Lines claims and abstracts modeled on the Suite 15 fixture. They covered verdicts, grounded text, preview limits, missing corpus files, malformed evidence, and unresolved references. Full release files are still needed to verify coverage and performance on the upstream split. The portfolio criterion remains open.

#### Arg-Microtexts and AbstRCT catalog slice

- Each Arg-Microtexts manifest declares one GraPat XML file as `corpus.gold_standard_path` and uses `corpus.dataset_type: arg_microtexts`. Studio previews ADU text joined through EDU segmentation edges and retains source relation types and endpoints. Validation checks unique annotation IDs, segmentation, ordinary argumentative edges, linked premises (`add`), and undercuts (`und`).
- Each AbstRCT manifest uses `corpus.dataset_type: abstrct`, declares one BRAT `.ann` and its `corpus.text_path`, and requires both files for availability. Studio checks half-open span offsets, including discontinuous spans, verifies the annotated quote against the original text, and validates relation labels and endpoints. Validation with only annotation content checks annotation structure and references. Supplying the abstract as `companion_content` also checks positions and quotes against it.
- Both previews count ADUs or text-bound annotations and argumentative relations. They default to 50 rows and cap at 100. The API tests use temporary DE and EN XML files and a paired BRAT annotation and abstract. Report, artifact, curation, and execution ports use test stubs, with both worker imports blocked. The tests run the production catalog parser and HTTP endpoints and verify that the stubbed ports receive no calls.
- This slice verifies individual documents from explicitly declared manifests. Full corpus layout and release-wide verification remain open.

---

### WP-2A worker-free route matrix

The [isolation test](../../packages/episteme-studio/tests/test_studio_readonly_isolation.py) verifies all 36 method and path pairs registered on the evaluation router in a fresh interpreter. It exercises the real FastAPI routes, `EvaluationService`, local report and catalog readers, curation bridge, and event broker. Temporary files provide run manifests, reports and Markdown, alignment and diagnostic data, ablation artifacts, job descriptors, benchmark and rubric definitions, and corpus input. Neo4j is disabled. An autospecced `EvaluationArtifactPort` receives zero calls. An autospecced `EvaluationExecutionPort` exercises optional delegation after the worker-free checks, with worker modules still blocked.

| Behavior | Verified routes relative to `/api/evaluation` |
| :--- | :--- |
| Saved reports, Markdown, and exports return `200`. | `GET /reports`, `/reports/{evaluation_id}`, `/reports/{evaluation_id}/markdown`, and `/reports/{evaluation_id}/export` (LaTeX, CSV, JSON-LD). |
| Diagnostics return `200`. | `GET /ablations/{study_id}` (both study types) and the `graph-overlay`, `adjudication-queue`, `calibration`, `evidence/{component_id}`, `robustness`, and `retrieval-diagnostics` subpaths of `/reports/{evaluation_id}`. |
| Persisted job status and buffered telemetry return `200`. | `GET /jobs/{job_id}` and `/jobs/{job_id}/stream`. A worker-free SSE connection honors `Last-Event-ID` and closes after replay. A saved job without buffered events returns an empty SSE stream. |
| Catalog queries and computed reads return `200`. | `GET /benchmarks`, `/benchmarks/{benchmark_id}/preview`, `/manifests`, and `/leaderboard`. `POST /benchmarks/validate` and `/leaderboard` (including Pareto coordinates). |
| Local writes work without `[worker]` and return `403` in read-only mode. | `POST /benchmarks` returns `201` and the saved file becomes available for preview. `POST /adjudications` returns `200`, publishes the ledger and judgment snapshot, and keeps its fingerprint stable on retry. `GET /adjudications` and the report queue reflect the saved decision. |
| Node reviews work without `[worker]`. | `POST /adjudications/nodes` returns `200` with a ledger revision or `403` in read-only mode. `GET /adjudications/nodes` returns `200` with persisted reviews. |
| Rubric reviews work without `[worker]`. | `POST /adjudications/rubrics` returns `200` with a judgment snapshot or `403` in read-only mode. `GET /adjudications/rubrics` returns `200` with persisted judgments. |
| Robustness GET reads saved results without launching work. | `GET /reports/{evaluation_id}/robustness` returns a measured study, `404` if missing, or `500` for an unreadable or mismatched versioned artifact. The optional worker stub verifies that only `POST /stress-test` delegates execution. |
| Worker-required endpoints return RFC 9457 `501 worker-extra-required`. | `POST /run`, `/manifest`, `/compare`, `/dynamics/trajectory`, `/stress-test`, `/reports/{evaluation_id}/adjudicate-and-recalculate`, `/jobs/run`, `/jobs/manifest`, `/jobs/ablation`, and `/jobs/{job_id}/cancel`. The cancellation check uses a saved running job and confirms its status remains unchanged. |

Missing report detail, Markdown, exports, benchmark previews, jobs, and studies return `404`. Missing saved overlays and robustness reports return `404` with or without a worker. Missing calibration and retrieval diagnostics return `404` in the worker-free fixture, and an unsupported ablation artifact returns `500`. Overlay and robustness reads make zero worker calls. Local adjudication leaves agreement unset without a worker and returns the worker port's agreement when present. The worker-enabled backend suite covers live SSE.

Component evidence still returns bundled demo anchors. The matrix verifies that existing response with a known demo component. SSE has an in-memory buffer, so a restarted worker-free process can read persisted job status but has no historical events to replay.

### WP-2A node adjudication slice

`POST /api/evaluation/adjudications/nodes` accepts a batch of entity-pair reviews. Each review supplies `run_id`, two distinct L2 `entity_ids`, `decision` (`must_link` or `cannot_link`), and `adjudicated_by`. It may include a `rationale` and a timezone-aware `adjudicated_at`. A client-supplied `adjudication_id` makes retries idempotent. Reusing that ID for a different review returns `409 node-adjudication-conflict` and leaves the batch uncommitted. `GET /api/evaluation/adjudications/nodes` lists the records with reviewer provenance after restart.

Studio stores pairs in canonical order and exports them alongside edge overrides in the same `EpistemicCurationLedger`. For a pair with opposing decisions, the newest timestamp takes precedence, with the adjudication ID breaking ties. Each review remains in the judgment snapshot with its reviewer and run, and earlier snapshots stay available by fingerprint. The optional worker computes agreement on `node_alignment` judgments for the node route and `edge_alignment` judgments for edge submissions.

### WP-2A rubric adjudication slice

- Place an `EvaluationRubric` JSON definition in the `adjudications/rubrics` directory next to the configured reports directory. The filename is `<rubric_id>.json`, and its ID must match the definition. Studio reserves its node and edge alignment rubric IDs.
- Each `POST /api/evaluation/adjudications/rubrics` batch supplies a `rubric_id`, `criterion`, and `run_id`. Each rating supplies an `adjudication_id`, `artifact_ref`, `reviewer_id`, and `level`, with optional `notes` and timezone-aware `judged_at`. Studio derives the score from the rubric. Undefined rubrics, criteria, and levels return `422 invalid-rubric-adjudication`. Duplicate criterion names and ambiguous levels in the selected criterion also fail validation.
- The same record ID and rating under the same rubric definition preserve the stored judgment, including a server-generated timestamp on retry. Reusing a rubric record ID for a different valid judgment returns `409 rubric-adjudication-conflict` and commits none of the batch. Listing returns each record ID, rubric definition fingerprint, and canonical `EvaluationJudgment` after a restart and in read-only mode. Read-only submissions return `403 read-only-mode` without writing curation files.
- Rubric judgments join the content-addressed judgment snapshots. Adding them leaves the pipeline ledger fingerprint, edge overrides, and must-link and cannot-link constraints intact. With a worker, the submission response reports nominal Krippendorff's alpha for the submitted rubric definition fingerprint, criterion, and run when reviewers overlap on an artifact. The field is null without the worker or pairable judgments.
- Rubric definition management and the adjudication workbench remain open. This API uses locally provisioned definitions and records caller-supplied reviewer, run, and artifact references.

### WP-2A saved graph overlays

Both the report and run graph overlay routes project usable, report-bound `GraphAlignment` topology. Summary-only and unknown reports return RFC 9457 `404 evaluation-overlay-unavailable` even when the evaluation worker is installed. The worker overlay that inferred matches from reference files and generated missing topology has been removed from the execution port.

Demo mode serves a bundled Festinger overlay with nine nodes and eight edges, including both dialectical attacks and the structuralist labels. It uses the same status filtering as saved alignments. The fixture is used when Studio selects the bundled Festinger report. A local report with the same ID follows the usual saved-alignment path. The bundled psychology and CPM summaries have no saved topology for this route and return `404`.

### WP-2A measured robustness sweeps

- `POST /api/evaluation/stress-test` takes a catalog `benchmark_id` and server-local UTF-8 `source_paths`, plus optional `perturbation_types`, `noise_levels`, and `seed`. It supports SciERC and structuralist benchmarks with typo noise and sentence shuffle. Suite 15 includes a clean point at zero and normalizes the requested levels. Generic synonym replacement and composite noise have no Studio execution path.
- The worker snapshots the source text, perturbs copies before Stage 1, and executes the corresponding benchmark pipeline for every point. Model seed and benchmark stay fixed within a study. The version 1 result includes each operator's clean and perturbed run IDs, measured evaluation reports, content-change evidence, direction-aware RDF and guard reasons, and AUPC. Studio publishes the artifact after all sweeps finish and returns its `evaluation_id` in the `201` response.
- Clients retrieve the artifact at `GET /api/evaluation/reports/{evaluation_id}/robustness` with or without the worker. Bundled historical plots are available in demo mode. Local unversioned simulated curves are excluded from reads. POST requires the pipeline worker, execution to be enabled, and a writable Studio instance.
- The request waits for all pipeline runs. Production model providers and full benchmark releases remain unverified. The workbench still needs to adopt the measured request and result contracts.

---

## 4. Verification & Testing

- **Read-Plane Isolation & Contract Tests:** `rtk uv run pytest tests/architecture packages/episteme-studio/tests/test_studio_readonly_isolation.py packages/episteme-studio/tests/test_evaluation_backend.py`.
- **Curation Round-Trip Test:** Verify adjudicated `EpistemicCurationLedger` validates cleanly against `episteme_contracts.curation` and produces deterministic SHA-256 fingerprints.
- **Re-DocRED and Text2KGBench slice.** Architecture and Studio passed with 196 tests and 5 skips. The focused Suite 15 benchmark, Graph-QA, orchestration, evaluation example, and isolation tests passed with 24 tests.
- **SciFact slice.** Architecture and Studio passed with 197 tests and 5 skips. The focused Suite 15 tests passed with 24 tests.
- **Arg-Microtexts and AbstRCT slice.** Architecture and Studio passed with 198 tests and 5 skips. The focused Suite 15 tests passed with 24 tests.
- **Worker-free route matrix.** `rtk uv run pytest tests/architecture packages/episteme-studio/tests` passed with 198 tests and 5 skips. The focused matrix also passed after the final fixture checks.
- **Node adjudication slice.** Architecture, Studio, and `test_incremental_corpus_and_curation_ledger.py` passed with 209 tests and 5 skips. The isolation matrix verifies both node routes, validation and read-only handling, rejection of conflicting IDs, retry stability, restart persistence, mixed edge/node exports, and agreement delegation by criterion.
- **Rubric adjudication slice.** Architecture and Studio passed with 198 tests and 5 skips. The focused evaluation contract, contract purity, agreement, and pipeline curation suites passed with 36 tests. The isolation matrix verifies both rubric routes using synthetic definitions and blocked worker imports. A worker port stub verifies agreement delegation and excludes judgments for other rubrics, criteria, runs, and definition versions.
- **Saved graph overlay slice.** Architecture and Studio passed with 198 tests and 5 skips. Focused checks passed for worker-free and worker-enabled reads, including canonical worker output, missing topology, the bundled demo overlay, and local report precedence.
- **Measured robustness slice.** Architecture and Studio passed with 200 tests and 5 skips. The focused Suite 15 orchestration, worker isolation, and contract purity tests passed with 17 tests. Deterministic model ports exercised both benchmark pipelines, the two operators, close intensity values, persisted run fingerprints, and worker-free reads. The fresh-interpreter matrix also verified execution gating and rejection of unavailable, mismatched, and unsupported artifacts.
