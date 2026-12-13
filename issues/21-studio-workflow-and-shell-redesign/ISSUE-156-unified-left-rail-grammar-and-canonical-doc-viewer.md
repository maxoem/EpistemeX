# ISSUE-156: Unified Left-Rail Grammar, Canonical DocViewer & Graph Overlay Consolidation

- **Status:** `Proposed`
- **Priority:** `High`
- **Target:** `packages/episteme-studio/frontend/src/panels/*`, `graph/GraphCanvas.tsx`

---

## Problem Statement

1. **Spatial Whiplash Across Tabs:** `runs`, `graph`, `docs`, and `review` render the global `RunList` (`280px`), `evaluation` replaces it with `LocalNavSidebar` (`250px`), `execution` uses `PipelineComposerRail`, and `ontology`, `search`, `cypher`, and `engine` have no left rail at all. Filter inputs and primary navigation move on every tab switch.
2. **Competing Provenance Viewers:** Document provenance is split between a full-page `DocViewerPage` (`/runs/$runId/docs/$docId`) and a global modal `<DocViewer />` (`useDocViewerStore`).
3. **Graph Viewport Suffocation:** `GraphCanvas.tsx` (917 lines) layers `RunList`, `AppDiffBottomDock`, `GraphCanvasHud`, `CanvasScrubIsland`, right `ResizablePanel` (`NodeInspectorPanel`/`EdgeInspectorPanel`), 3 separate drawers (`ViewOverlayDrawer`, `MetricsDrawer`, `ConfigDiffDrawer`), `UnmappedPredicatesPanel`, 2 modals (`EdgeInspectorModal`, `PolarityInversionModal`), and 2 context menus over the Sigma.js canvas.

---

## Proposed Solution

### 1. Standardize a Single Left-Rail Grammar (Utopia `RAIL_CLS` Pattern)
- Create a shared `WorkbenchRail` layout primitive with fixed geometry (`240px–260px`, consistent top-left filter/search slot, collapsible) used across:
  - `Overview` (8 pipeline stages + DAG toggle)
  - `Docs` (Source documents list)
  - `Review` (Overview + 6 epistemic queues with live counts)
  - `Evaluate` (Benchmarks & reports list)
  - `Ontology` (`Diagram | Table` switcher + class/relation tree + unmapped section)

### 2. Unify Provenance into One Canonical `DocViewer`
- Retire the duplicate global `<DocViewer />` modal (or convert `CiteChip` quick-preview into a lightweight popover that links directly to `/runs/$runId/docs/$docId?chunk=<id>&quote=<text>`).
- Adopt Utopia's side-by-side chunk layout: persistent `SourcesRail` on the left, paginated L1 chunks in the center (auto-scroll + flash + exact quote highlight), and an **`Extracted` L2/L3 facts aside** on the right linking back to `/runs/$runId/graph?node=...`.

### 3. Enforce Read-Only Canvas Overlays & Consolidate Drawers on `GraphCanvas`
- Keep floating canvas overlays (`GraphCanvasHud`, `CanvasScrubIsland`, node/edge inspector) strictly **read-only** for calm exploration; route edits (e.g., polarity inversion, edge curation) to focused dialogs.
- Collapse `ViewOverlayDrawer`, `MetricsDrawer`, and `ConfigDiffDrawer` into a **single tabbed right drawer** (`Overlays | Metrics | Diff`) rather than stacking independent drawers.

---

## Acceptance Criteria
- Left-rail filter inputs and section headers sit in the same screen coordinates across `Overview`, `Docs`, `Review`, `Evaluate`, and `Ontology`.
- One canonical `DocViewer` route handles all L1 chunk + L2/L3 provenance inspection with URL-driven `?chunk=&quote=` highlighting.
- `GraphCanvas` has at most one right-hand drawer/inspector open at a time alongside the floating HUD and scrub island.
