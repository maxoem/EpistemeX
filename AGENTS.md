# AGENT DIRECTIVE: Episteme

## 1. CORE OBJECTIVE

- **Domain:** SOTA theory graph construction for GER/ENG scientific literature (e.g., philosophy).
- **Scope:** Extensible, library-like pipeline. Inspired by argument mining but utilizes a flexible, multi-type
  node/relationship schema.

## 2. ARCHITECTURE & WORKFLOW

- **Tooling:** `uv` (Use `uv sync` for dependencies).
- **Constraint [NO LEGACY]:** Zero backward compatibility required. Prioritize agile, research-driven iteration.
- **Required System Hooks:** All components MUST integrate caching, fingerprinting, logging, event publishing, and observability.
- ***Code Quality**: Follow development best practices like SOLID, Hexagonal Architecture, ensure the use of dependency inversion and avoid `getattr`.

## 3. DOCUMENTATION & STANDARDS

- **Code:** NumPy Style docstrings are MANDATORY for all modules, classes, functions, and methods.
- **System Docs:** Zensical (improved MkDocs). Refer to `docs/index.md` and `docs/documentation.md`.
- **Citations:** Architectural or logic decisions grounded in papers/studies must include explicit references.
- **ADRs:** Significant software changes require an Architecture Decision Record (`ADRs index.md`).

## 4. TESTING (`rtk uv run pytest`)

- **Deterministic (Non-LLM):** Standard unit/integration testing required.
- **Workspace Test Suite:** `rtk uv run pytest`

## 5. AGENT PROTOCOL

- Retrieve missing context, external documents, datasets, or user decisions ONLY when strictly necessary to avoid blockers.
- Iff stated, to resolve task without context, adhere!
- For renaming variables, files and moving files use `rope`.

## 6. REPO MAP

| Path                          | Package             | Role / Layout                                                                                                         |
|-------------------------------|---------------------|-----------------------------------------------------------------------------------------------------------------------|
| `packages/episteme-contracts/`| `episteme-contracts`| **Pure contract foundation.** Pydantic v2 + stdlib only (`src/episteme_contracts/`): domain models, schemas, fingerprinting, narrow protocols. |
| `packages/episteme-pipeline/` | `episteme-pipeline` | **Core engine.** Not src-layout: code in `episteme_pipeline/`, examples in `examples/`, tests in `tests/`            |
| `packages/epistemetrics/`     | `epistemetrics`     | **Standalone theory-graph evaluation library** (Schurz/Lakatos/Thagard/Dung). src-layout: `src/epistemetrics/`        |
| `packages/episteme-studio/`   | `episteme-studio`   | **Run-oriented workbench.** FastAPI backend `src/episteme_studio/` + React/TS frontend `frontend/src/`               |
| `docs/`                       |                     | Documents all theoretical and architectural concepts in high detail. Including decisions and pipeline implementations. |

## 7. CORE PIPELINE (`packages/episteme-pipeline/episteme_pipeline/`)

Layered (see `docs/architecture/overview.md`): Composition Root & Facade → 5-Service Runtime & Core Subsystems → Backends/Observers.
Pure domain contracts, `SchemaConfig`, `DEFAULT_SCHEMA`, `stable_fingerprint`, and narrow read-only/port protocols live in `packages/episteme-contracts/` (`episteme_contracts`).