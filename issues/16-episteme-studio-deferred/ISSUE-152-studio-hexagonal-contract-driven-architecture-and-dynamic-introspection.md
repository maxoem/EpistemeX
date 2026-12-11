# [ISSUE-152] Hexagonal Contract-Driven Studio Architecture, Dynamic Package Introspection & Plugin Ports

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-152` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — Hexagonal Core, Dynamic Contract Introspection & Monorepo Integration |
| **Target Package(s)** | `packages/episteme-studio/` (`ports/`, `adapters/`, `services/`, `api/system.py`, `api/config.py`, `lifespan.py`), `packages/episteme-contracts/` (minor read-model/schema helpers if needed), `tests/architecture/test_package_boundaries.py` |
| **Priority** | **Critical** (Architectural Keystone for the Studio Redesign) |
| **Status** | `Deferred` *(Foundational prerequisite for `ISSUE-133`, `ISSUE-148`–`ISSUE-151`)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | Suite 13 (`Implemented`), Suite 15 (`ISSUE-127`–`ISSUE-134`), `ISSUE-121` |
| **Related Issues** | [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-148](ISSUE-148-studio-design-system-ui-shell-motion-and-style-guard.md), [ISSUE-149](ISSUE-149-studio-webgl-sigma-graph-engine-4layer-nodes-and-tbox-abox.md), [ISSUE-150](ISSUE-150-studio-frontend-routing-react-query-sse-invalidation-and-react19.md), [ISSUE-151](ISSUE-151-studio-backend-indexed-read-plane-l1-doc-viewer-search-and-overlays.md) |

---

## 1. Architectural Problem Statement

`episteme-studio` was originally built before Episteme was decomposed into a 5-package hexagonal monorepo (`episteme-contracts`, `epistemetrics`, `episteme-pipeline`, `episteme-eval`, `episteme-studio`) and before major upstream evolutions (Suite 15 evaluation overhaul, Suite 12 Lean 4 & world models, Suite 17 factored priors & self-repair, Suite 18 modular querying, Suite 20 Dung extensions & argument schemes).

As a result, Studio currently suffers from four structural coupling defects that cause continuous UI/backend drift whenever upstream packages evolve:

1. **Unconditional Worker Imports in Read-Plane Adapters:**
   - [`adapters/config_adapter.py#L8-L9`](../../packages/episteme-studio/src/episteme_studio/adapters/config_adapter.py#L8-L9) unconditionally imports `episteme_pipeline.config.PipelineConfig` and `episteme_pipeline.runs.fingerprints.fingerprint_phase_config`, and hardcodes `PHASE_INDEX_TO_ATTR` (`1: "phase1"` .. `8: "phase6"`).
   - [`services/evaluation_service.py#L18`](../../packages/episteme-studio/src/episteme_studio/services/evaluation_service.py#L18) unconditionally imports `adapters/evaluation_adapter.py`, which performs top-level imports of `episteme_eval.*` (addressed in detail by [`ISSUE-133`](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md)).
2. **Hardcoded, Drifted Capability Discovery (`api/system.py`):**
   - [`api/system.py#L74-L85`](../../packages/episteme-studio/src/episteme_studio/api/system.py#L74-L85) manually lists only 5 of the 8 implemented overlays (`modal_strength`, `leiden`, `tenability` are missing) and exposes no introspection of installed packages, available evaluators/benchmarks/baselines, metric descriptors, or pipeline config JSON Schemas.
3. **Static Frontend Forms & Tabs Disconnected from Upstream Contracts:**
   - Pipeline configuration editors, phase panels, and evaluation launch forms duplicate field knowledge in TypeScript instead of deriving forms, validation rules, stage lists, and feature visibility dynamically from `episteme-contracts` and Pydantic v2 `model_json_schema()` payloads served by the backend.
4. **No Sustainable Extension Points for Upstream Research Suites:**
   - Upcoming capabilities — Suite 12 (`VerificationVerdict`, `TransitionGraphIR`), Suite 17 (factored modality/credibility priors, self-repair audit trails), Suite 18 (`ISSUE-140` unified query protocol), and Suite 20 (`ISSUE-144` Dung extensions, `ISSUE-145` argument schemes/CQs) — currently require ad-hoc Studio domain models and hardcoded UI branches rather than projecting generically from `episteme_contracts` DTOs and capability descriptors.

---

## 2. Target Hexagonal Architecture & Concrete Deliverables

### 2.1 Explicit Hexagonal Ports (`src/episteme_studio/ports/`)

Formalize Studio's **Read Plane** (depends strictly on `episteme-contracts`, `epistemetrics`, FastAPI, stdlib) vs. **Optional Execution/Worker Plane** (`episteme-studio[worker]`):

1. **Read-Plane Ports (Always Available, Zero Worker Imports):**
   - `CatalogIndexPort` — indexed manifest/artifact/document/FTS5 queries (`ISSUE-151`).
   - `GraphProjectionPort` — projects `GraphView` from artifacts or Neo4j, and aligns with `episteme_contracts.protocols.query` (`ISSUE-140`).
   - `OverlayRegistryPort` & `MetricRegistryPort` — dynamically exposes all registered `epistemetrics` overlays and metrics (eliminating hardcoded lists in `api/system.py`).
   - `EvaluationReadPort` & `CurationLedgerPort` — pure contract readers/writers (`ISSUE-133`).
2. **Optional Worker-Plane Ports (Resolved Lazily at Composition Root `lifespan.py`):**
   - `PipelineConfigPort` —
     - **Worker adapter (`LivePipelineConfigAdapter`):** wraps `episteme_pipeline.config.PipelineConfig`, exposes `PipelineConfig.model_json_schema()`, validates patches, and computes phase fingerprints.
     - **Read-only fallback (`ManifestSnapshotConfigAdapter`):** reads `config_snapshot` from persisted `RunManifest` artifacts (`episteme_contracts.runs`) with zero `episteme_pipeline` import; mutation/execution endpoints return RFC 9457 `501 Not Implemented` (`type="worker-extra-required"`).
   - `PipelineExecutionPort` — wraps `episteme_pipeline` run execution (`adapters/worker.py`).
   - `EvaluationExecutionPort` — wraps `episteme_eval` / `episteme_eval[pipeline]` job execution and dynamically introspects registered evaluators, benchmarks, and baselines (`ISSUE-133`).
   - `VerificationPluginPort` (optional future hook) — discovers opt-in `episteme_formal` / `episteme_worldmodel` sidecars if installed, without ever adding them to core Studio dependencies.

### 2.2 Dynamic Contract & Capability Manifest (`GET /api/capabilities` & `GET /api/contracts/manifest`)

Replace the static `CapabilitiesResponse` in `api/system.py` with a **dynamically introspected manifest** that drives both backend routing and frontend UI composition:

1. **Installed Packages & Feature Flags:**
   - Reports availability and versions of `artifacts`, `neo4j`, `pipeline_worker` (`episteme_pipeline`), `eval_worker` (`episteme_eval`), `formal_plugin` (`episteme_formal`), `worldmodel_plugin` (`episteme_worldmodel`).
2. **Dynamic Contract Catalog (from `episteme_contracts` + live registries):**
   - `stages`: derived directly from `episteme_contracts.runs.CANONICAL_FORWARD_STAGES` (eliminating `PHASE_INDEX_TO_ATTR` drift).
   - `schema`: active `SchemaConfig`, `ScopeType`, `EpistemicStatus`, `IntensionalMode`, `StructuralRelationType`, and `predicate_aliases` from `SchemaMapper` (preserving `test_schema_single_source_of_truth.py`).
   - `overlays` & `metrics`: introspected directly from `OverlayService.list_registered_kinds()` and `MetricService.list_descriptors()`.
   - `evaluation`: available `EvaluationDomain`s, role views (`GroundingView`, `KnowledgeGraphView`, `ArgumentGraphView`, `TheoryNetView`, `CascadeView`, `RetrievalView`, `TemporalTrajectoryView`), and — when `eval_worker` is installed — registered benchmark IDs, baseline IDs, and evaluator descriptors.
3. **Contract-Driven Pipeline Configuration Schema (`GET /api/config/schema`):**
   - Serves `PipelineConfig.model_json_schema()` (annotated with stage grouping metadata) when `pipeline_worker` is installed, or the persisted manifest schema in read-only mode, enabling the frontend (`ISSUE-150`) to render dynamic, always-up-to-date configuration forms and stage diff views.

### 2.3 Forward-Compatible Contract Projection for Upstream Suites

Ensure Studio's read models project cleanly from `episteme_contracts` without breaking when new optional fields/sidecars appear in persisted artifacts:
- **Suite 15:** `EvaluationReport`, `GraphAlignment`, `RunUsageSummary`, `ConformalDecisionRecord`, `EpistemicCurationLedger`, `EvaluationJudgment`.
- **Suite 12 / 17 / 20:** Render optional contract-level sidecar annotations (formal verification verdicts, factored modality/credibility priors, self-repair retirement flags `is_retired`, Dung extension memberships, argument scheme / critical-question metadata) via typed contract inspection rather than hardcoded one-off fields.

### 2.4 Full Read-Plane Boundary Enforcement (`tests/architecture/test_package_boundaries.py`)

Expand `test_episteme_studio_read_plane_never_imports_pipeline()` to inspect **every** module under `packages/episteme-studio/src/episteme_studio/` **except** an explicit worker allowlist (`adapters/worker.py`, `runtime/executor.py`, `adapters/pipeline_config_worker.py`, `adapters/evaluation/job_worker.py`), forbidding `episteme_pipeline`, `episteme_eval`, `episteme_formal`, and `episteme_worldmodel` everywhere else.

---

## 3. Acceptance Criteria

- [ ] `episteme-studio` defines explicit `Protocol` ports under `src/episteme_studio/ports/` and wires all read-plane vs. worker-plane adapters strictly in the composition root (`lifespan.py`).
- [ ] `config_adapter.py` no longer performs unconditional top-level `episteme_pipeline` imports or hardcodes phase-to-attribute tables; `GET /api/config/schema` serves Pydantic v2 JSON Schema dynamically when `[worker]` is installed.
- [ ] `GET /api/capabilities` and `GET /api/contracts/manifest` dynamically report installed packages, `CANONICAL_FORWARD_STAGES`, active `SchemaConfig`, registered overlays/metrics, and evaluation registries with zero hardcoded overlay lists.
- [ ] `test_package_boundaries.py` passes with full read-plane coverage (`domain/`, `api/`, `services/`, `ports/`, and all non-worker adapters), and `create_app()` boots cleanly with `episteme_pipeline` and `episteme_eval` blocked via `sys.meta_path`.
- [ ] Zero `getattr`/`hasattr` dispatch (`test_no_getattr_dispatch.py` green) and zero static schema snapshots (`test_schema_single_source_of_truth.py` green).

---

## 4. Verification & Testing

- **Read-Only Isolation Test (`packages/episteme-studio/tests/test_studio_readonly_isolation.py`):** Blocks `episteme_pipeline` and `episteme_eval` via `sys.meta_path` and verifies `create_app()`, `GET /api/capabilities`, `GET /api/contracts/manifest`, `GET /api/runs`, and `GET /api/evaluation/reports` return `200 OK`, while worker execution endpoints return structured RFC 9457 `501 ProblemDetail`.
- **Architecture Suite:** `rtk uv run pytest tests/architecture`.
