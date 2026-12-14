# AGENT DIRECTIVE: Episteme

# CONVERSATION DIRECTIVES

- When the user is wrong, he needs to know. Only through refutation progress is possible, and progressing as an indivdual and the software is the highest goal. Objectivity and honesty are therefore key-requirements for any conversation held.

## 1. CORE OBJECTIVE

- **Domain:** Domain-agnostic, schema-extensible neuro-symbolic platform for constructing and evaluating three-layer **Theory Graphs (`TheoryNet`)** from GER/ENG scientific and technical literature (L1 span-grounded provenance → L2 disambiguated entity-relation graph → L3 defeasible argument hypergraph & epistemic evaluation).
- **Scope:** Contract-first, offline-first modular Python (`>=3.13`) monorepo.

## 2. ARCHITECTURE & ENGINEERING INVARIANTS

- **Tooling:** `uv` (`uv sync` for workspace dependencies; Python `>=3.13` across all packages).
- **Constraint [NO LEGACY]:** Zero backward compatibility required. Prioritize clean, research-driven iteration over shims or deprecated paths.
- **Design Standards:** Follow SOLID, Hexagonal Architecture (Ports & Adapters), and Dependency Inversion (see `docs/architecture/design_patterns_and_standards.md`).
- **Required System Hooks:** Components MUST integrate deterministic SHA-256 fingerprinting (`Fingerprintable` / `FingerprintExcluded`), caching (via composition-root `ensure_*` decorators), standard module-level `logging`, context-bound event publishing, and observability.
- **Constructor Hygiene:** Bind all sub-components in `__init__` (never lazily inside loops) so `find_components()` discovers them before execution; never accept or store unused dependencies on `self`.
- **Automated Fitness Guards (`tests/architecture/`):**
  - **Zero Reflection Dispatch:** `getattr` and `hasattr` are forbidden across all five `packages/*/src/` trees (`test_no_getattr_dispatch.py`). Use explicit typed fields, unions, or narrow `Protocol`s.
  - **Strict Package Boundaries:** Enforced by `test_package_boundaries.py`:
    - `episteme-contracts`: Python stdlib + `pydantic>=2.0` ONLY (zero ML/DB/HTTP/sibling imports).
    - `epistemetrics`: Standalone leaf library — zero core workspace sibling deps (optional `[contracts]` extra only).
    - `episteme-pipeline`: Never imports opt-in plugins (`episteme_formal`, `episteme_worldmodel`, `episteme_eval`); heavy backends stay in optional extras (`[neo4j]`, `[langfuse]`, `[local-rerank]`, `[full]`). Legacy `episteme_pipeline.evaluation` is retired.
    - `episteme-eval`: Sovereign evaluation & benchmarking engine — core imports zero `episteme_pipeline`, Neo4j, Langfuse, or LLM packages (`pipelines.py` lives behind optional `[pipeline]` extra).
    - `episteme-studio`: Read plane (`domain/`, `api/`, `adapters/event_mapper.py`) never imports `episteme_pipeline` or `episteme_eval` (execution lives behind optional `[worker]` extra).
    - Protocol module filenames between `episteme_contracts/protocols/` and `episteme_pipeline/protocols/` MUST remain disjoint.
  - **Schema Single Source of Truth:** Ontology enums (`ScopeType`, `EpistemicStatus`, `IntensionalMode`, `StructuralRelationType`), `IntensionalModeLiteral`, and `SchemaConfig` / `DEFAULT_SCHEMA` live exclusively in `episteme_contracts/schema.py` (`test_schema_single_source_of_truth.py`). Studio frontend resolves schema at runtime (no static snapshots or hardcoded default tables).

## 3. DOCUMENTATION & STANDARDS

- **Code:** NumPy-style docstrings are MANDATORY for all modules, classes, functions, and methods.
- **System Docs:** Zensical (Diátaxis structure). Canonical entry points: `docs/index.md`, `docs/architecture/overview.md`, `docs/architecture/design_patterns_and_standards.md`.
- **Citations:** Architectural or domain-logic decisions grounded in papers/studies MUST include explicit references.
- **ADRs:** Significant architectural changes require an Architecture Decision Record registered in `docs/adr/index.md`.

## 4. VERIFICATION & TESTING

- **Deterministic (Non-LLM) Tests:** Standard unit/integration tests required (`pytest-socket` blocks network access by default except `localhost`/`127.0.0.1`).
- **Workspace Test Suite:** `rtk uv run pytest` (architecture guards alone: `rtk uv run pytest tests/architecture`).
- **Lint & Format:** `rtk uv run ruff check .` and `rtk uv run ruff format --check .`.
- **Docs Build (when editing `docs/`):** `rtk uv run zensical build --strict`.

## 5. AGENT PROTOCOL

- Retrieve missing context, external documents, datasets, or user decisions ONLY when strictly necessary to avoid blockers.
- Iff stated, to resolve task without context, adhere!
- For renaming variables, files and moving files use `rope`.

## 6. REPO MAP

All five workspace packages use `src/` layout:

| Path                           | Package              | Role / Layout                                                                                                                                         |
|--------------------------------|----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| `packages/episteme-contracts/` | `episteme-contracts` | **Pure contract foundation.** `src/episteme_contracts/` (Pydantic v2 + stdlib only): L1–L3 domain models, `schema.py`, fingerprinting, run/artifact/evaluation/event models, narrow protocols. |
| `packages/episteme-pipeline/`  | `episteme-pipeline`  | **Core extraction & runtime engine.** `src/episteme_pipeline/`, `examples/`, `tests/`.                                                                |
| `packages/epistemetrics/`      | `epistemetrics`      | **Standalone theory-graph evaluation library.** `src/epistemetrics/`: graph topology, continuous D-QBAF solvers, Schurz/Lakatos/Thagard metrics, shared similarity/$Z_1$ math. |
| `packages/episteme-eval/`      | `episteme-eval`      | **Sovereign evaluation & benchmarking engine.** `src/episteme_eval/`, `examples/`, `tests/`: hydration, 3-pass bipartite alignment, domain/conformal/Graph-QA evaluators, baselines, cluster statistics, 3-tier benchmarks. |
| `packages/episteme-studio/`    | `episteme-studio`    | **Run-oriented workbench.** FastAPI backend `src/episteme_studio/` + React/TypeScript frontend `frontend/src/`.                                       |
| `tests/architecture/`          | —                    | Automated AST and packaging fitness tests (zero-`getattr`, package boundaries, schema single source of truth).                                        |
| `docs/`                        | —                    | Zensical documentation (Diátaxis): C4 architecture, workflow specs, formal concepts, API reference, and ADRs (`docs/adr/index.md`).                   |
| `datasets/`                    | —                    | Reference corpora, Cypher paradigm graphs, JSON-LD STNB benchmarks, and declarative evaluation manifests.                                             |
| `issues/`                      | —                    | Active and archived architectural/implementation issue suites and execution plans.                                                                    |

## 7. CORE PIPELINE (`packages/episteme-pipeline/src/episteme_pipeline/`)

Layered (see `docs/architecture/overview.md` & `docs/architecture/pipeline_architecture.md`): Composition Root & Facade → 5-Service `ArtifactExecutionEngine` & Core Subsystems → Persistence/Projection/Telemetry Adapters.
Pure domain contracts, `SchemaConfig`, `DEFAULT_SCHEMA`, `stable_fingerprint`, `find_components`, and cross-package ports live in `packages/episteme-contracts/src/episteme_contracts/`.

| Module                                    | Contents                                                                                                                                                                   |
|-------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `pipeline.py`                             | High-level orchestrator facade `Pipeline` + `Pipeline.builder(...)` entry point.                                                                                           |
| `config.py`                               | Pure JSON-serializable `PipelineConfig` + per-stage Pydantic configs (never attach live clients).                                                                          |
| `contracts/`                              | `phase_contracts.py` (typed stage input/output boundary contracts).                                                                                                        |
| `phases/`                                 | 8 forward stage runners (`phase1_foundation` .. `phase6_theorynet`, incl. `phase3b_consolidation`, `phase4_entity_maturation`, `phase4_argument_mining`) + `chunk_selection.py`. |
| `protocols/`                              | Runtime ports: `phase_runner`, `post_forward`, `graph_store`, `graph_projection`, `artifact_store`, `checkpoint_store`, `extraction_strategies`, `argument_mining`, `entity_maturation`, `fusion`, `refinement`, `memory`, `prompts`, `tracing`, `data_source`. |
| `runtime/`                                | `PipelineBuilder`, `ports.py`, `PipelineFactory`, `WorkflowDAG`, `CheckpointedBatchExecutor`/`CheckpointedStreamExecutor` (`batch_executor.py`), `quality_gates.py`, `ArtifactExecutionEngine` (5 services: `ManifestTracker`, `RunHydrationService`, `PhaseExecutor`, `ProjectionCoordinator`, `PostForwardRunner`). |
| `decision/`                               | Conformal System-1/System-2 cascades (`cascade.py`, `conformal.py`), `modal_resolver.py`, `jev_client.py`, `observable.py`, `gleaning.py`, `strategies.py`.                 |
| `artifacts/`                              | `codecs.py` (delegating to `episteme_contracts.artifact_codecs`), `builders.py`, `store.py`, `checkpoint_store.py`, `invalidate.py`, `execution.py` (`EpistemicStateView`), `subgraph_reader.py`, `refinement_overlay.py`, `models.py`. |
| `runs/`                                   | `fingerprints.py`, `persistence.py`, `reporting.py`, `observability.py`.                                                                                                   |
| `graph/`                                  | `neo4j_store.py` (async Cypher store, optional `[neo4j]`), `in_memory_store.py`, `theory_graph_mapper.py`, `validation.py`.                                                |
| `projection/`                             | `artifact_projector.py`, `theorynet_projector.py` (→ projection graph).                                                                                                    |
| `refinement/`                             | Closed-loop hermeneutic refinement coordinator & `ClosedLoopRefinementStage` (`PostForwardStage`).                                                                         |
| `post_processing/theoretical_enrichment/` | Optional TheoryNet enrichment stage.                                                                                                                                       |
| `llm/`                                    | `cache.py` (`DiskCachedStructuredLLM`), `metadata.py`, `structured.py` (constrained structured decoding).                                                                  |
| `prompts/`                                | `providers.py`, `default_prompts.py`, `input_formatters.py`, `models.py` (`StructuredPromptBundle`).                                                                       |
| `events/`                                 | Context-bound domain event bus (`contextvars`) + observers (`UsageTelemetryObserver`, `langfuse_observer` `[langfuse]`, `progress_observer`).                              |
| `observability/`, `utils/`                | Logging; shared pure vector/graph math (`similarity.py`, `graph_algorithms.py`, delegating to `epistemetrics`) and helpers.                                                |
