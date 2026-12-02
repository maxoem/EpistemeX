# [ISSUE-122] Slim `episteme-pipeline` Extras, Relocate Pure Run/Artifact/Event Contracts & Decouple `episteme-studio` Read Plane

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-122` |
| **Domain / Category** | `13-Core Architecture & Docs Refactoring` (Wave 2 — Dependency Inversion, Packaging & Workspace Layout) |
| **Target Package(s)** | `packages/episteme-contracts/`, `packages/episteme-pipeline/`, `packages/episteme-studio/`, `packages/epistemetrics/`, Root [`pyproject.toml`](../../../pyproject.toml), [`zensical.toml`](../../../zensical.toml), [`Dockerfile`](../../../Dockerfile), `tests/architecture/` |
| **Priority** | **High** (Wave-2 Foundation; Unblocks `ISSUE-121` CI Isolation & Suite 12 `ISSUE-112`) |
| **Status** | `Implemented` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-116](ISSUE-116-extract-episteme-contracts-and-workspace-dependency-inversion.md) (`Implemented`), [ISSUE-119](ISSUE-119-monorepo-uv-packaging-hygiene-and-plugin-isolation.md) (`Implemented`) |
| **Governing ADR & Plan** | [ADR-0026 Proposal](ADR-0026-PROPOSAL-contract-first-workspace-modular-runtime-and-systems-first-framing.md) \| [Execution Plan (`WP-7`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

While [`ISSUE-116`](ISSUE-116-extract-episteme-contracts-and-workspace-dependency-inversion.md) extracted `TheoryAtom`, `SchemaConfig`, and core `Protocol` ports into `packages/episteme-contracts/`, four workspace dependency and layout debts remain:

1. **Dependency Bloat in `episteme-pipeline` vs. Documentation Claims:** [`docs/architecture/overview.md#L13`](../../../docs/architecture/overview.md#L13) states that `episteme_pipeline/` has *"zero hard dependencies on specific database vendors, LLM providers, or telemetry platforms"*, yet [`packages/episteme-pipeline/pyproject.toml#L13-L44`](../../../packages/episteme-pipeline/pyproject.toml#L13-L44) still hard-requires heavyweight optional and evaluation packages (`mteb==2.20.5`, `ogb>=1.3.6`, `sentence-transformers==6.0.1`, `neo4j==6.3.0`, `langfuse==4.15.0`, `ipykernel>=7.3.0`, `pyvis>=0.3.2`, and 8 `llama-index-*` integrations).
2. **`episteme-studio` Read Plane Remains Coupled to `episteme-pipeline`:** [`packages/episteme-studio/pyproject.toml#L21`](../../../packages/episteme-studio/pyproject.toml#L21) still lists `episteme-pipeline` as a mandatory core dependency because pure Pydantic serialization models (`RunManifest`, `RunPhaseRecord`, `RunReport`, `ArtifactKind`, `ArtifactProvenance`, `ArtifactEnvelope`, and `BaseEvent` / domain event schemas) still reside in [`episteme_pipeline/runs/models.py`](../../../packages/episteme-pipeline/episteme_pipeline/runs/models.py), [`episteme_pipeline/artifacts/models.py`](../../../packages/episteme-pipeline/episteme_pipeline/artifacts/models.py), and [`episteme_pipeline/events/models.py`](../../../packages/episteme-pipeline/episteme_pipeline/events/models.py) and are imported by [`episteme_studio/adapters/worker.py`](../../../packages/episteme-studio/src/episteme_studio/adapters/worker.py) and [`episteme_studio/adapters/event_mapper.py`](../../../packages/episteme-studio/src/episteme_studio/adapters/event_mapper.py).
3. **Duplicated `TheoryNet` $\leftrightarrow$ `TheoryGraph` Conversions:** Despite `episteme-contracts` existing, [`packages/epistemetrics/pyproject.toml`](../../../packages/epistemetrics/pyproject.toml) has no contract bridge to `episteme-contracts`. Ad-hoc conversion loops between `TheoryNet`/`TheoryAtom`/`TheoryRelation` and `TheoryGraph`/`TheoryNode`/`TheoryEdge` are duplicated across [`evaluation/scorers/domain_bridge.py`](../../../packages/episteme-pipeline/episteme_pipeline/evaluation/scorers/domain_bridge.py), [`projection/theorynet_projector.py`](../../../packages/episteme-pipeline/episteme_pipeline/projection/theorynet_projector.py), [`graph/in_memory_store.py`](../../../packages/episteme-pipeline/episteme_pipeline/graph/in_memory_store.py), and `episteme-studio`, creating boilerplate before Suite 12 [`ISSUE-112`](../../12-neuro-symbolic-world-models-and-lean/ISSUE-112-inductive-graph-world-model-and-jepa-capabilities.md) adds exact `D-QBAF` counterfactual rollouts.
4. **Inconsistent Package Layout:** `packages/episteme-pipeline/` is the sole workspace member still using a flat package layout (`episteme_pipeline/` at package root) rather than the `src/<pkg_name>/` standard mandated by [`ISSUE-119`](ISSUE-119-monorepo-uv-packaging-hygiene-and-plugin-isolation.md) and used by `episteme-contracts`, `epistemetrics`, and `episteme-studio`.

---

## 2. Target Architecture & Deliverables

### 2.1 Relocate Pure Run, Artifact Envelope & Event Schemas to `episteme-contracts`
Extract pure, zero-I/O Pydantic v2 schemas out of `episteme-pipeline` into `packages/episteme-contracts/src/episteme_contracts/`:
- `runs.py`: `RunStatus`, `RunPhaseRecord`, `RunManifest`, `ResumePoint`, `InvalidationDecision`, `ArtifactReportEntry`, `RunReport`, `ExecutionResult`.
- `artifacts.py`: `ArtifactKind`, `ArtifactProvenance`, `ArtifactEnvelope[T]` (and pure payload schemas where backend-agnostic; keep `ProjectionBatchAccumulator`, `JsonArtifactStore`, `JsonRunManifestStore`, and `ArtifactGraphProjector` codecs strictly inside `episteme-pipeline`).
- `events.py`: `BaseEvent` and pure domain event payload schemas (keep `EventEmitter`, `SimpleEventEmitter`, `contextvars` dispatch, `LangfuseObserver`, and `JsonlRunObserver` strictly inside `episteme-pipeline`).
- Maintain `episteme-contracts`' strict stdlib + `pydantic>=2.0` boundary verified by [`tests/architecture/test_package_boundaries.py`](../../../tests/architecture/test_package_boundaries.py).

### 2.2 Partition `episteme-pipeline` Optional Extras
Refactor [`packages/episteme-pipeline/pyproject.toml`](../../../packages/episteme-pipeline/pyproject.toml) so mandatory `[project].dependencies` cover only lightweight core runtime needs (`episteme-contracts`, `epistemetrics`, `pydantic-settings`, `networkx`, core LLM/API facades, `rich`, `numpy`, `tqdm`), moving heavy vendor/evaluation stacks into explicit extras:
- `neo4j = ["neo4j==6.3.0"]`
- `langfuse = ["langfuse==4.15.0", "openinference-instrumentation-llama-index==4.4.8"]`
- `local-rerank = ["sentence-transformers==6.0.1"]`
- `eval = ["mteb==2.20.5", "ogb>=1.3.6", "pyvis>=0.3.2", "ipykernel>=7.3.0"]`
- `full = ["episteme-pipeline[neo4j,langfuse,local-rerank,eval]"]` (used in root dev/CI workspace parity tests so existing full-suite tests keep running seamlessly).

### 2.3 Decouple `episteme-studio` Read Plane from `episteme-pipeline`
- Update `episteme-studio` read endpoints, manifest/artifact readers, and [`event_mapper.py`](../../../packages/episteme-studio/src/episteme_studio/adapters/event_mapper.py) to import pure schemas directly from `episteme_contracts` (`runs`, `artifacts`, `events`).
- Move `episteme-pipeline` out of mandatory `[project].dependencies` in [`packages/episteme-studio/pyproject.toml`](../../../packages/episteme-studio/pyproject.toml) into `[project.optional-dependencies] worker = ["episteme-pipeline"]` (leaving `episteme-studio` read-only deployments free of ML/Neo4j/LlamaIndex wheels).
- Add AST assertions in [`tests/architecture/test_package_boundaries.py`](../../../tests/architecture/test_package_boundaries.py) ensuring `episteme_studio/domain/`, read-only API routers, and `event_mapper.py` never import `episteme_pipeline`.

### 2.4 Canonical `TheoryNet` $\leftrightarrow$ `TheoryGraph` Adapter (`epistemetrics[contracts]`)
- **Respect `ISSUE-121` Leaf Isolation:** Core `[project].dependencies` in [`packages/epistemetrics/pyproject.toml`](../../../packages/epistemetrics/pyproject.toml) **must remain free of workspace siblings** (`networkx`, `numpy`, `pydantic` only) so [`ISSUE-121`](../../14-monorepo-cicd-and-governance/ISSUE-121-monorepo-cicd-hardening-and-plugin-isolation.md)'s standalone `epistemetrics-isolation` venv check passes with zero sibling installs.
- Add `[project.optional-dependencies] contracts = ["episteme-contracts"]` on `epistemetrics` and create `packages/epistemetrics/src/epistemetrics/adapters/contracts.py` providing `theory_graph_from_theory_net(net: TheoryNet, ...) -> TheoryGraph` and reverse/atom/relation mapping helpers.
- Replace duplicated node/edge conversion loops in `episteme_pipeline/evaluation/scorers/domain_bridge.py` and `episteme_pipeline/projection/theorynet_projector.py` with calls to this canonical adapter.

### 2.5 Standardize `episteme-pipeline` onto `src/` Layout
- Move `packages/episteme-pipeline/episteme_pipeline/` to `packages/episteme-pipeline/src/episteme_pipeline/` (`[NO LEGACY]`).
- Update [`packages/episteme-pipeline/pyproject.toml`](../../../packages/episteme-pipeline/pyproject.toml), root [`pyproject.toml`](../../../pyproject.toml) (`tool.pytest.ini_options.pythonpath`), [`zensical.toml`](../../../zensical.toml) (`mkdocstrings` `paths`), [`Dockerfile`](../../../Dockerfile), and [`tests/architecture/`](../../../tests/architecture/test_package_boundaries.py).

---

## 3. Acceptance Criteria

- [x] Pure `RunManifest` / `RunPhaseRecord` / `RunReport`, `ArtifactEnvelope` / `ArtifactKind`, and `BaseEvent` / domain event schemas reside in `episteme_contracts` (`src/episteme_contracts/`) with zero non-stdlib/non-`pydantic` imports verified by `test_package_boundaries.py`.
- [x] `packages/episteme-pipeline/pyproject.toml` isolates `neo4j`, `langfuse`, `sentence-transformers`, and `mteb`/`ogb`/`pyvis`/`ipykernel` into explicit optional extras (`[neo4j]`, `[langfuse]`, `[local-rerank]`, `[eval]`, `[full]`).
- [x] `episteme-studio` read endpoints and `event_mapper.py` import only `episteme-contracts` + `epistemetrics` (verified by AST boundary tests), with `episteme-pipeline` moved to `episteme-studio[worker]`.
- [x] `epistemetrics` adds `epistemetrics[contracts]` (`adapters/contracts.py`) while keeping core `[project].dependencies` workspace-sibling-free (`networkx`, `numpy`, `pydantic`).
- [x] `packages/episteme-pipeline/` uses `src/episteme_pipeline/` layout across `pyproject.toml`, `zensical.toml`, `Dockerfile`, and `rtk uv run pytest` passes cleanly.
