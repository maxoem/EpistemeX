# [ISSUE-151] `episteme-studio` Indexed Read Plane (SQLite WAL/FTS5), L1 Document Grounding API, Unified Search, Dung Worldviews & Metric SSE

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-151` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — Backend Read Scalability, L1 Provenance, Search & Overlays |
| **Target Package(s)** | `packages/episteme-studio/src/episteme_studio/` (`adapters/`, `services/`, `api/`, `domain/`, `lifespan.py`) |
| **Priority** | **High** (Unblocks Large-Corpus Exploration, Full-Text Grounding, Competing Dung Worldviews & SSE-Unified Metrics) |
| **Status** | `Deferred` *(Gated on `ISSUE-152` hexagonal ports & upstream contracts; non-overlapping with `ISSUE-133`)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | [ISSUE-152](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md), [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-140](../18-graph-information-extraction-and-querying/ISSUE-140-modular-graph-information-extraction-and-query-requirements.md), [ISSUE-144](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md) |
| **Related Issues** | [ISSUE-148](ISSUE-148-studio-design-system-ui-shell-motion-and-style-guard.md), [ISSUE-149](ISSUE-149-studio-webgl-sigma-graph-engine-4layer-nodes-and-tbox-abox.md), [ISSUE-150](ISSUE-150-studio-frontend-routing-react-query-sse-invalidation-and-react19.md) |

---

## 1. Architectural Problem Statement & Gap Analysis

> **Scope Boundary:** [`ISSUE-152`](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md) defines the hexagonal ports and dynamic capability/schema introspection; [`ISSUE-133`](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md) covers the Suite 15 evaluation adapters and curation ledger. **This issue (`ISSUE-151`) resolves the core Studio backend read-scalability, provenance, search, overlay, and metric-streaming gaps:**

1. **O(N) Unindexed Filesystem JSON Scanning (`artifact_reader.py`):**
   - [`ArtifactReader`](../../packages/episteme-studio/src/episteme_studio/adapters/artifact_reader.py#L149) walks `runs_dir`, `extra_runs_dirs`, `artifacts_dir`, and `extra_artifacts_dirs` with `glob("*.json")` + `json.loads(...)` on every read (`list_runs()`, `get_run()`, `_collect_run_envelopes()`, `get_graph()`, `get_evidence()`). Latency scales linearly with corpus size and run lineage depth.
2. **Missing L1 Continuous Document Grounding API & Server-Side Search:**
   - [`api/runs.py`](../../packages/episteme-studio/src/episteme_studio/api/runs.py) exposes only per-node `/api/runs/{run_id}/evidence/{node_id}` and raw `/api/runs/{run_id}/artifacts`. There is no `/api/runs/{run_id}/documents` or `/api/runs/{run_id}/documents/{doc_id}` endpoint returning ordered L1 chunks with character offsets and L1$\to$L2/L3 entity/ADU span backlinks — blocking `CiteChip` $\to$ `PreviewCard` $\to$ `DocViewer` (`.u-flash`) workflows.
   - There is no `/api/search` or `/api/runs/{run_id}/search` endpoint, leaving `GlobalCommandOmnibar` (`Cmd+K`) blind to any entity, ADU, or chunk outside the active client graph slice.
3. **500-Node Default Projection Cap Without Explicit Ranking Telemetry or Subgraph Queries:**
   - While [`GraphView`](../../packages/episteme-studio/src/episteme_studio/domain/graph.py#L223-L227) already exposes `truncated`, `dropped_count`, `unresolved_count`, and `layer_counts`, [`api/graph.py#L42-L95`](../../packages/episteme-studio/src/episteme_studio/api/graph.py#L42-L95) and [`graph_service.py`](../../packages/episteme-studio/src/episteme_studio/services/graph_service.py) default to `budget=500`, omit `total_nodes`/`total_edges` and explicit `ranking_strategy`, and do not yet consume `ISSUE-140`'s unified subgraph query contract.
4. **Unbounded In-Memory Caches & HTTP 501 Stubbed Epistemic Overlays:**
   - [`OverlayService._cache`](../../packages/episteme-studio/src/episteme_studio/services/overlay_service.py#L54) and `MetricService` execution result dicts grow without LRU/TTL eviction.
   - `OverlayKind.B_CONSISTENCY` and `OverlayKind.STABLE_EXTENSION` unconditionally raise HTTP 501 in [`api/overlays.py#L96-L99`](../../packages/episteme-studio/src/episteme_studio/api/overlays.py#L96-L99) and [`overlay_service.py#L91-L94`](../../packages/episteme-studio/src/episteme_studio/services/overlay_service.py#L91-L94), even though `epistemetrics` is a permitted read-plane dependency (`ISSUE-144` adds discrete Dung extension solvers there).
5. **Polling-Only Long-Running Metric Executions (`api/metrics.py`):**
   - [`api/metrics.py#L109-L194`](../../packages/episteme-studio/src/episteme_studio/api/metrics.py#L109-L194) relies on a 250ms fast-path followed by HTTP 202 polling, forcing `metricsStore.ts` to run `setInterval` timers instead of SSE.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Embedded SQLite WAL + FTS5 Read-Plane Index (`adapters/catalog_index.py`)

Implement `CatalogIndexPort` (`ISSUE-152`) via an ephemeral, self-healing, rebuildable local SQLite database (`{artifacts_dir}/.studio_index.sqlite`, WAL mode + FTS5) using Python's stdlib `sqlite3` (zero external services, offline-first, 100% read-plane safe):
- **Manifest & Artifact Catalog:** Index `run_id`, `parent_run_id`, status, timestamps, fingerprint, phase yields, and `(identity_key, artifact_id, kind, mtime_ns)` incrementally via `mtime`/fingerprint validation.
- **BM25 Full-Text Search (FTS5):** Index L1 document chunks (`text`, `doc_id`, `chunk_index`), L2 entities (`label`, `type`, `aliases`, `gloss`), and L3 theory atoms (`text`, `component_type`, `scope`) with snippet highlighting.
- **Lineage & Graph Metadata Cache:** Cache resolved parent-run lineage envelopes so repeated `get_run_graph()` calls avoid re-parsing thousands of JSON files.

### 2.2 L1 Continuous Document Grounding & Unified Search Endpoints

1. **L1 Document & Chunk Reader (`api/runs.py`):**
   - `GET /api/runs/{run_id}/documents` $\to$ list of ingested source documents (`doc_id`, title, format, chunk count, extracted L2/L3 counts).
   - `GET /api/runs/{run_id}/documents/{doc_id}` $\to$ ordered chunks (`chunk_id`, `chunk_index`, `text`, char/page offsets) plus indexed L1$\to$L2/L3 backlink anchors (`entity_id` / `atom_id`, span offsets, `decision_tier`) enabling bidirectional canvas $\leftrightarrow$ source-text jumps.
2. **Unified Server-Side Search (`api/search.py`):**
   - `GET /api/search?q=...&run_id=...&layers=1,2,3&limit=50` $\to$ BM25 + exact-ID/label ranked hits across L1 chunks (with highlighted excerpts), L2 entities, L3 ADUs, and run manifests.

### 2.3 Scalable Graph Projection Budgets & `ISSUE-140` Subgraph Alignment

- Extend `GraphView` (`domain/graph.py`) alongside its existing `truncated`, `dropped_count`, and `layer_counts` fields with `total_nodes: int`, `total_edges: int`, and `ranking_strategy: Literal["salience_degree", "layer_balanced", "query_slice"]`.
- Raise default WebGL-capable projection budget to `2500` (configurable up to `10000`) with deterministic salience/degree-prioritized selection when truncated.
- Implement `GraphProjectionPort` against `episteme_contracts.protocols.query` (`ISSUE-140`) once stabilized, enabling server-side ego-slices, predicate filters, and layer-cone queries.

### 2.4 Bounded LRU Caches, Competing Dung Worldview Overlays & Metric SSE

1. **Bounded Overlay & Metric Caches:**
   - Replace unbounded dicts in `OverlayService._cache` and `MetricService` with bounded `OrderedDict` LRU caches (`max_entries` + TTL configurable via `StudioSettings`, e.g., `128` overlays / `256` metric executions) and expose cache stats via `/api/health`.
2. **Real `B_CONSISTENCY` & Competing Dung Worldview Overlays (`ISSUE-144`):**
   - Remove the HTTP 501 stubs in `api/overlays.py` and `overlay_service.py` by delegating `OverlayKind.STABLE_EXTENSION` (plus sceptical **grounded** and rival maximal **preferred** extension enumeration) to `epistemetrics`' discrete Dung solvers (`ISSUE-144`), returning indexed worldview sets so researchers can switch between mutually coherent rival paradigms in the UI (`ISSUE-149`).
   - Implement `OverlayKind.B_CONSISTENCY` over $B$-partition claims and polarity `-1` attack cycles in the pure read plane (`epistemetrics` + `episteme_contracts`).
3. **SSE Streaming for Metric Executions (`api/metrics.py`):**
   - Add `GET /api/metric-executions/{execution_id}/events` (`EventSourceResponse` with `Last-Event-ID`, emitting `metric.execution.started`, `metric.execution.progress`, `metric.execution.completed`, `metric.execution.failed`), preserving the 250ms synchronous fast-path while eliminating frontend `setInterval` polling.

---

## 3. Acceptance Criteria

- [ ] `ArtifactReader` backed by `.studio_index.sqlite` serves `list_runs()` and `GET /api/search` in `< 25 ms` on a fixture of 50 runs / 10,000 envelopes without full directory `glob` + `json.loads` scans on warm reads, and self-heals transparently if the index file is deleted or corrupt.
- [ ] `GET /api/runs/{run_id}/documents` and `GET /api/runs/{run_id}/documents/{doc_id}` return ordered L1 chunks with L2/L3 span backlinks in pure read-only mode.
- [ ] `GraphView` reports `total_nodes`, `total_edges`, `ranking_strategy` (alongside `truncated`, `dropped_count`, `layer_counts`) and supports `budget >= 2500` with deterministic ordering.
- [ ] `OverlayService` and `MetricService` enforce bounded LRU cache limits, and `POST /api/overlays` serves `b_consistency` and `stable_extension` / Dung worldview extensions via `epistemetrics` instead of HTTP 501.
- [ ] `GET /api/metric-executions/{execution_id}/events` streams SSE lifecycle events with `Last-Event-ID` support.
- [ ] `test_package_boundaries.py` and `test_no_getattr_dispatch.py` remain green.

---

## 4. Verification & Testing

- **Unit & Integration Tests (`packages/episteme-studio/tests/`):**
  - `test_catalog_index.py`: Cold build, incremental `mtime` invalidation, lineage resolution, BM25 snippet ranking, and corrupt/missing DB self-healing.
  - `test_l1_documents_api.py`: Ordered chunk delivery and L1$\to$L2/L3 span backlinks.
  - `test_overlays_dung_and_lru.py`: `b_consistency` and Dung extension overlays (`grounded`/`preferred`/`stable`) plus LRU eviction bounds.
  - `test_metrics_sse.py`: SSE delivery, reconnect replay, and cancellation.
- **Full Suite:** `rtk uv run pytest tests/architecture packages/episteme-studio/tests`.

---

## 5. Slice 1 Implementation & Verification Summary

**Implemented (WP-2B Slice 1):**
- **SQLite WAL + FTS5 Catalog Index (`adapters/catalog_index.py`, `adapters/artifact_reader.py`, `lifespan.py`):** Implemented `SqliteCatalogIndex` backing `CatalogIndexPort` at `{artifacts_dir}/.studio_index.sqlite` with WAL mode, FTS5 (`unicode61`), incremental `mtime_ns` invalidation, parent-run lineage deduplication, and transparent self-healing rebuild on missing/corrupt DB. Routed `list_runs()`, `get_run()`, `get_manifest()`, `list_artifacts()`, `_collect_run_envelopes()`, and `search()` through the index.
- **L1 Document Grounding & Unified Search (`api/runs.py`, `api/search.py`, `services/run_service.py`, `domain/runs.py`, `domain/search.py`):** Added `GET /api/runs/{run_id}/documents`, `GET /api/runs/{run_id}/documents/{doc_id}` (ordered chunks with char/page offsets and L1->L2/L3 span backlink anchors), and `GET /api/search` (BM25 + exact-ID/label ranking with `<mark>` snippets).
- **Scalable `GraphView` Projection Budgets (`domain/graph.py`, `adapters/artifact_reader.py`, `services/graph_service.py`, `api/graph.py`, `settings.py`):** Added `total_nodes`, `total_edges`, and `ranking_strategy` (`salience_degree`, `layer_balanced`, `query_slice`), raised default budget to `2500` (configurable up to `10000`), and implemented deterministic salience/degree truncation.
- **Bounded LRU Caches & Metric SSE (`services/cache.py`, `services/overlay_service.py`, `services/metric_service.py`, `api/metrics.py`, `api/system.py`):** Replaced unbounded dicts with `BoundedLRUCache` (`OrderedDict` + TTL), exposed cache stats in `GET /api/health`, and added `GET /api/metric-executions/{execution_id}/events` SSE with `Last-Event-ID` replay while preserving the 250ms fast-path.

**Deferred to Slice 2 (Upstream-Gated):**
- `OverlayKind.STABLE_EXTENSION` / Dung worldview overlays (`grounded`/`preferred`/`stable`) and `OverlayKind.B_CONSISTENCY` remain gated on `ISSUE-144` (`epistemetrics` discrete Dung solvers).
- `GraphProjectionPort` query-slice adapters remain gated on `ISSUE-140` (`episteme_contracts.protocols.query`).
