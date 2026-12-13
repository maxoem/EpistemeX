# [ISSUE-150] `episteme-studio` Frontend Routing, TanStack Query, SSE Cache Invalidation, Contract-Driven Forms & Test Harness

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-150` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — State Management, URL Routing, Dynamic Contract Forms & Live Telemetry |
| **Target Package(s)** | `packages/episteme-studio/frontend/` (`package.json`, `src/router/`, `src/api/`, `src/store/`, `src/App.tsx`, `src/shell/`, `src/panels/configEditor/`, `src/panels/evaluation/hooks/`) |
| **Priority** | **High** (Eliminates Polling Churn, Enables Deep-Linked Provenance & Contract-Driven Dynamic UI) |
| **Status** | `Deferred` *(Gated on `ISSUE-152` & `ISSUE-151`; pairs with `ISSUE-148`)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | [ISSUE-152](ISSUE-152-studio-hexagonal-contract-driven-architecture-and-dynamic-introspection.md), [ISSUE-151](ISSUE-151-studio-backend-indexed-read-plane-l1-doc-viewer-search-and-overlays.md), [ISSUE-148](ISSUE-148-studio-design-system-ui-shell-motion-and-style-guard.md) |
| **Related Issues** | [ISSUE-133](ISSUE-133-studio-evaluation-read-plane-decoupling-and-curation-loop.md), [ISSUE-149](ISSUE-149-studio-webgl-sigma-graph-engine-4layer-nodes-and-tbox-abox.md), [ISSUE-153](ISSUE-153-studio-unified-hitl-review-and-epistemic-curation-workspace.md), [ISSUE-154](ISSUE-154-studio-gated-eqr-dialectical-inquiry-and-graph-qa-view.md), [REF-utopia-01](REF-utopia-01-design-philosophie-und-gesamtanalyse.md) |

---

## 1. Architectural Problem Statement & Gap Analysis

Inspection of `packages/episteme-studio/frontend/` reveals five concrete data-flow, configuration-drift, and ergonomics deficits:

1. **Zero URL Routing or Deep-Linkable Research Artifacts:**
   - [`navigationStore.ts`](../../packages/episteme-studio/frontend/src/store/navigationStore.ts) stores `activeTab: StudioTab` solely in Zustand memory. Researchers cannot bookmark, share, open in a new tab, or use browser history to navigate to a specific run (`/runs/$runId`), focused node/edge (`/runs/$runId/graph?node=...`), L1 document chunk (`/runs/$runId/docs/$docId#chunk-...`), TBox ontology (`/ontology`), or evaluation adjudication queue (`/evaluation/$reportId/adjudicate`).
2. **Redundant `setInterval` Polling Alongside Active SSE Streams & Imperative `fetch`:**
   - [`App.tsx#L56-L97`](../../packages/episteme-studio/frontend/src/App.tsx#L56-L97) runs a `1500ms` `setInterval(() => refreshActiveRun(), 1500)` simultaneously with `subscribeToRunEvents(selectedRunId, ...)` SSE.
   - [`useEvaluationJob.ts`](../../packages/episteme-studio/frontend/src/panels/evaluation/hooks/useEvaluationJob.ts), [`metricsStore.ts`](../../packages/episteme-studio/frontend/src/store/metricsStore.ts), [`RunDetailView.tsx`](../../packages/episteme-studio/frontend/src/panels/RunDetailView.tsx), [`GenerationCostsView.tsx`](../../packages/episteme-studio/frontend/src/panels/GenerationCostsView.tsx), [`GraphDiffHud.tsx`](../../packages/episteme-studio/frontend/src/graph/GraphDiffHud.tsx), and [`AppDiffBottomDock.tsx`](../../packages/episteme-studio/frontend/src/shell/AppDiffBottomDock.tsx) maintain independent `setInterval` loops, while [`useGraphData.ts`](../../packages/episteme-studio/frontend/src/graph/hooks/useGraphData.ts) and [`NodeInspectorPanel.tsx`](../../packages/episteme-studio/frontend/src/panels/NodeInspectorPanel.tsx) perform manual `useEffect` `fetch` calls with ad-hoc sequence refs (`loadGraphSeqRef`) and zero shared cache.
3. **Static Pipeline/Evaluation Forms Drifting from Backend Contracts:**
   - Config editors, phase selectors, and evaluation launchers hardcode stage lists and parameter forms instead of consuming the dynamically introspected capability manifest and Pydantic v2 JSON Schema from `GET /api/contracts/manifest` and `GET /api/config/schema` (`ISSUE-152`).
4. **Client-Memory-Only `Cmd+K` Search & Unsynced OpenAPI Types:**
   - [`GlobalCommandOmnibar.tsx#L68-L128`](../../packages/episteme-studio/frontend/src/shell/GlobalCommandOmnibar.tsx#L68-L128) searches only `searchableNodes` already loaded in the client graph slice.
   - `frontend/package.json` includes `openapi-typescript`, yet `src/api/types.ts` is manually maintained with no CI drift check against FastAPI's OpenAPI schema.
5. **Unwired Existing Frontend Test Suite:**
   - `frontend/src/` already contains **16 pure-logic `node:test` unit test files** (e.g., `graph/styling/styling.test.ts`, `store/runsStore.test.ts`, `panels/evaluation/.../adjudication.test.ts`), yet `frontend/package.json` defines **no `"test"` script**, so they never run in CI.

> **Explicit Scope Boundary on React 19:** `episteme-studio/frontend` already runs Vite `^8.2.2` and Tailwind `^4.3.3` (ahead of Utopia), but depends on pre-release `@neo4j-cypher/react-codemirror: ^2.0.0-next.40` and `@tanstack/react-table: ^9.2.4`. Upgrading React `18 -> 19` is intentionally **decoupled** into a separate non-blocking follow-up once peer-dependency compatibility is verified, so it does not stall routing, caching, or SSE fixes.

---

## 2. Target Architecture & Concrete Deliverables

### 2.1 Type-Safe URL Routing (`@tanstack/react-router`)

Replace memory-only `navigationStore.activeTab` with `@tanstack/react-router` and SPA fallback routing in `app.py`:
- `/runs` and `/runs/$runId` (Corpus, Run Detail, Phase Provenance & Run-to-Run Diff)
- `/runs/$runId/graph` (ABox Explorer; search params `?node=&edge=&layer=&overlay=&worldview=&diff=&t=`)
- `/runs/$runId/docs` and `/runs/$runId/docs/$docId` (Corpus Document Index & L1 Continuous Document Grounding Viewer with `#chunk-$chunkId` `.u-flash` anchor jump)
- `/runs/$runId/review` and `/review` (Unified HITL Triage & `StagingDrawer` Workspace — [`ISSUE-153`](ISSUE-153-studio-unified-hitl-review-and-epistemic-curation-workspace.md))
- `/runs/$runId/ask` and `/ask` (Gated Horizon 2/3 EQR Dialectical Inquiry — [`ISSUE-154`](ISSUE-154-studio-gated-eqr-dialectical-inquiry-and-graph-qa-view.md), gated by `capabilities.dialectical_inquiry`)
- `/ontology` (TBox Schema & Polarity Graph)
- `/search` (Corpus-Wide BM25 & Neuro-Symbolic Search)
- `/cypher` (Read-Only Cypher Console — gated by `capabilities.neo4j`)
- `/evaluation`, `/evaluation/$reportId`, `/evaluation/$reportId/adjudicate` (Suite 15 Evaluation Workbench)
- `/execution` (Contract-Driven Pipeline Config & Staging — read-only inspection when `!capabilities.pipeline_worker`) & `/engine` (Engine Settings & Schema Mapping)

### 2.2 TanStack Query (`@tanstack/react-query`) & SSE-Driven Cache Invalidation

1. **Typed Query Keys & Hooks (`src/api/queries.ts`):**
   - Wrap all REST endpoints (`capabilities`, `contractsManifest`, `configSchema`, `runs`, `runDetail`, `runGraph`, `nodeEvidence`, `runDocument`, `overlays`, `metrics`, `engineSchema`, `evaluationReports`, `adjudicationQueue`, `search`) in `queryOptions` / `useQuery` / `useMutation`.
   - Remove imperative `useEffect` fetchers and sequence-counter hacks (`useGraphData.ts`, `NodeInspectorPanel.tsx`).
2. **Centralized SSE Cache Invalidation (`src/api/sseSync.ts`):**
   - Use `eventsource-parser` (supporting `Last-Event-ID` reconnect replay) inside a single shell-level SSE coordinator for active runs, evaluation jobs, and metric executions (`ISSUE-151`).
   - Map `StudioEvent` kinds directly to `queryClient.invalidateQueries(...)` and surgical `queryClient.setQueryData(...)` updates.
   - **Delete all redundant `setInterval` HTTP polling loops** in `App.tsx`, `useEvaluationJob.ts`, `metricsStore.ts`, and `RunDetailView.tsx` (retain purely local UI clock/scrubber ticks).
3. **OpenAPI Type Generation CI Guard:**
   - Export `create_app().openapi()` offline via a Python script piped to `openapi-typescript`, failing CI on schema drift against `src/api/generated.d.ts`.

### 2.3 Contract-Driven Dynamic UI Composition & Configuration Forms

Consume `GET /api/capabilities`, `GET /api/contracts/manifest`, and `GET /api/config/schema` (`ISSUE-152`) so Studio dynamically adapts to the workspace:
- **Capability-Aware Navigation:** Automatically hide or mark read-only tabs/actions whose backend capability is absent (`neo4j`, `pipeline_worker`, `eval_worker`, opt-in Suite 12 plugins) with clear RFC 9457 capability hints.
- **Schema-Driven Pipeline & Evaluation Forms:** Render stage lists from `CANONICAL_FORWARD_STAGES`, overlay/metric pickers from live registries, and pipeline/evaluator parameter controls from Pydantic v2 JSON Schema (`PipelineConfig.model_json_schema()`), eliminating hardcoded phase/field duplication between Python and TypeScript.

### 2.4 Server-Backed `GlobalCommandOmnibar`, Streaming Provenance & Wired Test Suite

1. **Server-Backed Search (`Cmd+K`):**
   - Debounce queries in `GlobalCommandOmnibar` to `GET /api/search` (`ISSUE-151`) via TanStack Query (`placeholderData: keepPreviousData`), merging instant local commands/run-switching (`Cmd+P`) with indexed L1/L2/L3 hits across all runs.
2. **Streaming Markdown & Proof Trace Rendering:**
   - Add `react-markdown`, `remark-gfm`, `rehype-highlight`, and `remend` for live reasoning logs, `ProofStep` chains, and Langfuse generation inspection.
3. **Wire Existing 16 Frontend Unit Tests + Expand Coverage:**
   - Add `"test"` script in `frontend/package.json` executing all 16 existing `*.test.ts` files (either via `node --test --experimental-strip-types` or cleanly migrated to `vitest` `environment: "node"`), and add unit tests for query-key factories, SSE invalidation routing, URL search-param codecs, and JSON-Schema form mapping.

---

## 3. Acceptance Criteria

- [x] Every primary Studio workspace and target artifact (`runId`, `nodeId`, `docId#chunkId`, `reportId`) is deep-linkable via `@tanstack/react-router` URLs and survives page reload.
- [x] Zero redundant `setInterval` HTTP polling loops exist alongside SSE streams in `App.tsx`, `useEvaluationJob.ts`, `metricsStore.ts`, or `RunDetailView.tsx`.
- [x] Primary server data fetching (`health`, `capabilities`, `contracts/manifest`, `runs`, `runDetail`, `runGraph`, `documents`, `search`) passes through `@tanstack/react-query` hooks with deterministic SSE invalidation (`300 ms` active / `3000 ms` background, `HIDDEN_RELEASE_MS = 30_000`) and request deduplication.
- [x] Pipeline stage lists, overlay/metric selectors, and config forms derive dynamically from `GET /api/contracts/manifest` and `GET /api/config/schema` (`ISSUE-152`), gracefully degrading when `[worker]` is absent.
- [x] `Cmd+K` queries `GET /api/search` (`ISSUE-151`) to jump to any node or L1 chunk across the corpus, and `CiteChip` -> `PreviewCard` -> `DocViewer` renders ordered chunks, offsets, and L1->L2/L3 span backlinks.
- [x] `npm test` runs all 16 existing + new frontend unit tests in CI, and offline OpenAPI drift checking passes with zero diff.

---

## 4. Verification & Testing

- **Frontend Unit Tests:** `cd packages/episteme-studio/frontend && npm test`.
- **OpenAPI Drift Check:** Offline Python export of `create_app().openapi()` piped to `openapi-typescript` + `git diff --exit-code`.
- **Integration Smoke:** `TestClient` + Vite preview verifying deep-link reloads, SSE `Last-Event-ID` reconnect, read-only capability degradation, and zero duplicate polling.

### Slice 1 Verification Summary

- **Offline OpenAPI Type Sync & Test Harness:** `scripts/sync-openapi.mjs` generates `src/api/generated.d.ts` offline from `episteme_studio.app:create_app().openapi()`; `npm run check-api-drift` exits `0`. `npm test` runs `node --test 'src/**/*.test.ts'` with **84/84** passing tests across all 16 existing and 3 new test suites (`src/api/sseSync.test.ts`, `src/shell/omnibarSearch.test.ts`, `src/api/openApiDrift.test.ts`).
- **TanStack Query & Coalescing SSE:** `@tanstack/react-query` and `eventsource-parser` installed (keeping React 18); `QueryClientProvider` configured with 3-tier `staleTime` (`Infinity` / `30_000` / `0`); coalescing SSE invalidation wired to `/api/runs/{run_id}/events` and `/api/metric-executions/{execution_id}/events`; all `setInterval` / `while (true)` HTTP polling loops removed.
- **Omnibar & L1 DocViewer:** `GlobalCommandOmnibar.tsx` (`Cmd+K`) wired to `GET /api/search`; `DocViewer.tsx` wired to `/api/runs/{run_id}/documents` and `/api/runs/{run_id}/documents/{doc_id}` via `CiteChip` -> `PreviewCard` -> `DocViewer`.
- **Build & Guard:** `npm run build` (`style-guard.mjs && tsc && vite build`) passes cleanly.
- **Deferred to React 19 Follow-Up:** React `18 -> 19` upgrade (pending `@neo4j-cypher/react-codemirror` and `@tanstack/react-table` peer-dep compatibility).

### Slice 2 Verification Summary

- **Type-Safe URL Routing (`@tanstack/react-router`) & SPA Fallback:** Migrated `navigationStore.activeTab` to URL routes (`/runs`, `/runs/$runId`, `/runs/$runId/graph?...`, `/runs/$runId/docs`, `/runs/$runId/docs/$docId#chunk-...`, `/ontology`, `/search`, `/cypher`, `/evaluation`, `/evaluation/$reportId`, `/evaluation/$reportId/adjudicate`, `/execution`, `/engine`), promoted `DocViewerPage` to `/runs/$runId/docs/$docId#chunk-...` with `.u-flash` anchor jump while keeping `CiteChip` -> `PreviewCard` navigation working, and updated `app.py` to serve `index.html` for SPA routes and `application/problem+json` 404 for unknown `/api/*` paths.
- **Contract-Driven Forms & Capability Gates:** Wired `useContractsManifestQuery()`, `useConfigSchemaQuery()`, and `useCapabilitiesQuery()` via `src/api/contractForms.ts` into `ConfigEditor.tsx` and `ExecuteEvaluationPage.tsx` so stage lists, JSON-Schema defaults, and worker execution gates derive from backend contracts and degrade cleanly to read-only inspection when `[worker]` is absent.
- **Streaming Markdown & Proof Traces:** Installed `react-markdown`, `remark-gfm`, `rehype-highlight`, and `remend` and added `src/ui/StreamingMarkdown.tsx` (`StreamingMarkdown`, `ProofTraceView`, `healStreamingMarkdown`).
