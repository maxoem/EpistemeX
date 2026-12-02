# AGENT DIRECTIVE: Episteme

## 1. CORE OBJECTIVE

- **Domain:** SOTA theory graph construction for GER/ENG scientific literature (e.g., philosophy).
- **Scope:** Extensible, library-like pipeline. Inspired by argument mining but utilizes a flexible, multi-type
  node/relationship schema.

## 2. ARCHITECTURE & WORKFLOW

- **Tooling:** `uv` (Use `uv sync` for dependencies).
- **Constraint [NO LEGACY]:** Zero backward compatibility required. Prioritize agile, research-driven iteration.
- **Required System Hooks:** All components MUST integrate caching, fingerprinting, logging, event publishing, and observability.
- **Code Quality:** Follow development best practices like SOLID, Hexagonal Architecture, ensure the use of dependency inversion and avoid `getattr`.
- **Schema Single Source of Truth:** Define canonical ontology/epistemic taxonomies (`SchemaConfig`, `ScopeType`, `EpistemicStatus`, `IntensionalMode`, `IntensionalModeLiteral`, `StructuralRelationType`) exclusively in `episteme_contracts.schema`. Inject the active `SchemaConfig`/`SchemaMapper` at runtime (per-run `graph_schema` in Studio; `config.graph_schema` in Pipeline) rather than hardcoding `DEFAULT_SCHEMA`. Studio frontend must fetch schemas at runtime from `/api/engine/settings` or `/api/schema` (no committed `schema.generated.json` or hardcoded `DEFAULT_*` ontology tables).
- **Contract Purity:** Keep `episteme-contracts` free of persistence/adapter details — never promote Neo4j labels, Cypher helpers, or one-time migration constants into `episteme-contracts`.
- **Prompts & Structured Outputs:** Treat changes to `default_prompts.py` as cache/manifest-invalidating (SHA-256 prompt fingerprints). On Pydantic output models passed to `StructuredLLM`, keep explicit `default=...` literals rather than `default_factory=...` when defaults serve as JSON Schema hints.

## 3. DOCUMENTATION & STANDARDS

- **Code:** NumPy Style docstrings are MANDATORY for all modules, classes, functions, and methods.
- **System Docs:** Zensical (improved MkDocs). Refer to `docs/index.md` and `docs/documentation.md`.
- **Citations:** Architectural or logic decisions grounded in papers/studies must include explicit references.
- **ADRs:** Significant software changes require an Architecture Decision Record (`docs/adr/index.md`).

## 4. TESTING (`rtk uv run pytest`)

- **Deterministic (Non-LLM):** Standard unit/integration testing required.
- **Architecture Fitness:** Always run `rtk uv run pytest tests/architecture/` on structural, schema, or cross-package edits (`test_package_boundaries.py`, `test_no_getattr_dispatch.py`, `test_schema_single_source_of_truth.py`).

## 5. AGENT PROTOCOL

- Retrieve missing context, external documents, datasets, or user decisions ONLY when strictly necessary to avoid blockers.
- Iff stated, to resolve task without context, adhere!

## 6. REPO MAP

| Path                          | Package             | Role / Layout                                                                                                         |
|-------------------------------|---------------------|-----------------------------------------------------------------------------------------------------------------------|
| `packages/episteme-contracts/`| `episteme-contracts`| **Pure contract foundation.** Pydantic v2 + stdlib only (`src/episteme_contracts/`): domain models, schemas (`schema.py`), fingerprinting, narrow protocols. |
| `packages/episteme-pipeline/` | `episteme-pipeline` | **Core engine.** src-layout: code in `src/episteme_pipeline/`, examples in `examples/`, tests in `tests/`                                            |
| `packages/epistemetrics/`     | `epistemetrics`     | **Standalone theory-graph evaluation library** (Schurz/Lakatos/Thagard/Dung). src-layout: `src/epistemetrics/`                                        |
| `packages/episteme-studio/`   | `episteme-studio`   | **Run-oriented workbench.** FastAPI backend `src/episteme_studio/` + React/TS frontend `frontend/src/`                                                |
| `tests/architecture/`         |                     | Workspace boundary, zero-`getattr`, and schema single-source-of-truth fitness tests.                                                                  |
| `docs/`                       |                     | Documents all theoretical and architectural concepts in high detail. Including decisions and pipeline implementations.                                   |

## 7. CORE PIPELINE (`packages/episteme-pipeline/src/episteme_pipeline/`)

Layered (see `docs/architecture/overview.md`): Composition Root & Facade → 5-Service Runtime & Core Subsystems → Backends/Observers.
Pure domain contracts, `SchemaConfig`, `DEFAULT_SCHEMA`, `stable_fingerprint`, and narrow read-only/port protocols live in `packages/episteme-contracts/src/episteme_contracts/` (notably `schema.py`).

| Module                                    | Contents                                                                                                                                                  |
|-------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| `pipeline.py`                             | High-level orchestrator facade `Pipeline` + `Pipeline.builder(...)` entry point.                                                                          |
| `config.py`                               | `PipelineConfig` + per-phase configs (Pydantic).                                                                                                          |
| `phases/`                                 | Runners, one dir per phase (Phases 1–6: 8 forward stages).                                                                                                |
| `protocols/`                              | Runtime ports: `PhaseRunner`, `PostForwardStage`, `GraphWriter`, `ProcessingGraph/ProjectionGraph/FusionGraph`, extractors, `PhaseCheckpointStore`, refinement ports. |
| `graph/`                                  | `neo4j_store.py` (async Cypher store, dual graph strategy), `in_memory_store.py`, `validation.py`.                                                        |
| `events/`                                 | Domain event bus + observers (`langfuse_observer`, `progress_observer`).                                                                                  |
| `llm/`                                    | `cache.py`, `metadata.py`, `structured.py` (structured LLM output).                                                                                       |
| `prompts/`                                | `providers.py`, `default_prompts.py`, `input_formatters.py`, `models.py`.                                                                                 |
| `artifacts/`                              | `builders`, `store`, `invalidate`, `execution` (`EpistemicStateView` / `TheorySubgraphQuery`), `models` (run artifact system w/ dependency invalidation). |
| `runs/`                                   | run models, `fingerprints.py`, persistence, `observability`, `reporting`.                                                                                 |
| `runtime/`                                | `PipelineBuilder`, `ports.py`, `PipelineFactory`, `WorkflowDAG`, `ArtifactExecutionEngine` (5 services: `ManifestTracker`, `RunHydrationService`, `PhaseExecutor`, `ProjectionCoordinator`, `PostForwardRunner`). |
| `projection/`                             | `artifact_projector.py`, `theorynet_projector.py` (→ projection graph).                                                                                   |
| `refinement/`                             | Closed-loop top-down refinement coordinator & `ClosedLoopRefinementStage`.                                                                                |
| `evaluation/`                             | intrinsic/extrinsic metrics, rubrics, datasets, comparison.                                                                                               |
| `post_processing/theoretical_enrichment/` | TheoryNet enrichment.                                                                                                                                     |
| `observability/`, `utils/`                | logging; helpers.                                                                                                                                         |
