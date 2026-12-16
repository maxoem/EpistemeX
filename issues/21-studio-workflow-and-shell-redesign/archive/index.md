# 21 — `episteme-studio` Workflow, Shell & Researcher Ergonomics Redesign

This suite captures the structural UI/UX, routing, and workflow redesign recommendations for [`../../../packages/episteme-studio`](../../../packages/episteme-studio) derived from a comparative audit against **Utopia** (`web/`).

While Suite 16 ([`16-episteme-studio-deferred/`](../../16-episteme-studio-deferred/index.md)) focused on hexagonal backend decoupling, WebGL rendering, and visual tokens, this suite addresses **information architecture, spatial consistency, URL-first state, and researcher workflow clarity**.

---

## Proposed Architecture: 2 Clean Shells & 3 Researcher Modes

Episteme Studio currently mixes run-scoped inspection, cross-run benchmarking, pipeline authoring, and system administration into one flat 7-tab bar with 4 incompatible sidebar layouts and orphaned routes (`/ontology`, `/search`, `/runs/$runId/docs`).

The proposed redesign splits Studio into **two clean shells** serving **three distinct researcher modes** (**Build**, **Explore**, **Evaluate**):

```text
+======================================================================================+
|                           EPISTEME STUDIO — TWO-SHELL IA                             |
+======================================================================================+
|                                                                                      |
|  1. RUN WORKBENCH SHELL  (Container-in-Path: /runs/$runId/...)                       |
|     Mode: [EXPLORE] — Scoped to a single TheoryNet run (+ optional A/B diff)         |
|  +--------------------------------------------------------------------------------+  |
|  | Header: [Logo]  [RunSwitcher v]  [A/B Diff Pill]  |  Overview Graph Docs Review Search |
|  +--------------------------------------------------------------------------------+  |
|  |                                                                                |  |
|  |  +----------------+  +------------------------------------------------------+  |  |
|  |  | Unified Left   |  | Active Workbench View                                |  |  |
|  |  | Rail           |  |  - Overview : Pipeline DAG, artifacts, SSE logs      |  |  |
|  |  | (shared geom.) |  |  - Graph    : Full-bleed Sigma + read-only inspector |  |  |
|  |  |                |  |               + single tabbed right drawer           |  |  |
|  |  | - Stages /     |  |  - Docs     : Canonical L1 chunks + Extracted L2/L3  |  |  |
|  |  |   Sources /    |  |  - Review   : 6 epistemic queues + staging ledger    |  |  |
|  |  |   Queues       |  |  - Search   : Run-scoped & corpus FTS5 (L0-L3)       |  |  |
|  |  +----------------+  +------------------------------------------------------+  |  |
|  +--------------------------------------------------------------------------------+  |
|                                                                                      |
|  2. LAB / GLOBAL SHELL   (Workspace-Level: outside $runId)                           |
|     Modes: [BUILD] & [EVALUATE] — Cross-run authoring, benchmarking & engine admin   |
|  +--------------------------------------------------------------------------------+  |
|  | Header: [Logo]  [Back to Run ->]  |  Execute   Evaluate   Ontology   Settings   |  |
|  +--------------------------------------------------------------------------------+  |
|  |                                                                                |  |
|  |  +----------------+  +------------------------------------------------------+  |  |
|  |  | Unified Left   |  | Active Lab View                                      |  |  |
|  |  | Rail           |  |  [BUILD]    Execute  : /execute & /execute/diff?a=&b=|  |  |
|  |  | (shared geom.) |  |  [EVALUATE] Evaluate : /eval/$reportId?tab=...       |  |  |
|  |  |                |  |  [BUILD]    Ontology : /ontology?view=diagram|table  |  |  |
|  |  | - Phases /     |  |  [ADMIN]    Settings : /settings?tab=models|decision |  |  |
|  |  |   Reports /    |  |                        |cypher|connections           |  |  |
|  |  |   TBox Tree    |  |                                                      |  |  |
|  |  +----------------+  +------------------------------------------------------+  |  |
|  +--------------------------------------------------------------------------------+  |
|                                                                                      |
+======================================================================================+
```

---

## Comparative Diagnosis Summary

| Dimension | Current `episteme-studio` | Utopia (`web/`) | Target Change |
| :--- | :--- | :--- | :--- |
| **Shells & Top Nav** | 15 routes, 7 `NAV_TABS` (`AppShell.tsx`); `/ontology`, `/search`, `/runs/$runId/docs` orphaned | 2 clean shells (`Shell` for `/kb/$kbId/*`, `AccountShell` for admin); all workbench views visible | [**ISSUE-155**](ISSUE-155-two-shell-ia-and-container-in-path-routing.md) |
| **URL vs. Store State** | `useEffect` sync between `router.tsx` and Zustand; `/evaluation` sub-tabs not in URL; `/execution` hijacked by `isDiffActive` | Container-in-path (`/kb/$kbId/...`) + URL search params for all shareable state (`?entity=`, `?chunk=`, `?queue=`) | [**ISSUE-155**](ISSUE-155-two-shell-ia-and-container-in-path-routing.md) |
| **Left-Rail Consistency** | 4 incompatible layouts (`RunList` 280px, `LocalNavSidebar` 250px, `PipelineComposerRail`, or none) | Single `RAIL_CLS` master-detail rail across 7 views; `RunSwitcher` in header | [**ISSUE-156**](ISSUE-156-unified-left-rail-grammar-and-canonical-doc-viewer.md) |
| **Provenance & Graph Overlays** | Competing `/runs/$runId/docs` page + `<DocViewer />` modal; `GraphCanvas` piles up HUD + 3 drawers + 2 modals | One canonical `DocViewer` with `Extracted` facts aside; read-only floating graph panels | [**ISSUE-156**](ISSUE-156-unified-left-rail-grammar-and-canonical-doc-viewer.md) |
| **Readiness & Code Health** | Disconnected header status dots; 1,000–1,949-line monoliths (`EngineSettingsPage`, `ConfigEditor`, `GlobalCommandOmnibar`) | Unified `useReadiness()` / `NextStep` empty states; `style-guard.mjs` + modular panels | [**ISSUE-157**](ISSUE-157-readiness-guidance-and-monolith-decomposition.md) |
| **Graph Canvas & Epistemic Readability** | Cramped left phase rail, crowded 6-group top HUD, washed-out light-mode edges, truncated 18-char L3 pills, ForceAtlas2-only hairballs | Full-bleed canvas, bottom scrubber, monochrome chrome, high-contrast 1-hop ego labels (adapted with Episteme L3 semantic zoom & DAG layouts) | [**ISSUE-158**](ISSUE-158-graph-view-visual-hierarchy-and-epistemic-ergonomics.md) |
| **Temporal / Progression Scrubbing** | Permanent left phase rail + partial `CanvasScrubIsland`; no calendar bitemporal fields in contracts | Contextual bottom `CanvasScrubIsland` for `P1–P8` stages, Refinement/QBAF iterations & A/B diff; auto-hidden on static runs; calendar timeline deferred | [**ISSUE-159**](ISSUE-159-contextual-epistemic-progression-scrubber.md) |

---

## Issue Registry

| Issue ID | Title | Scope | Priority | Status |
| :--- | :--- | :--- | :--- | :--- |
| [**ISSUE-155**](ISSUE-155-two-shell-ia-and-container-in-path-routing.md) | Two-Shell IA, Container-in-Path Routing & URL-First State | `router/router.tsx`, `shell/AppShell.tsx`, `store/*` | High | `Proposed` |
| [**ISSUE-156**](ISSUE-156-unified-left-rail-grammar-and-canonical-doc-viewer.md) | Unified Left-Rail Grammar, Canonical DocViewer & Graph Overlay Consolidation | `panels/*`, `graph/GraphCanvas.tsx` | High | `Proposed` |
| [**ISSUE-157**](ISSUE-157-readiness-guidance-and-monolith-decomposition.md) | Unified Readiness Guidance & Monolith Decomposition | `shell/*`, `panels/engine/*`, `panels/ConfigEditor.tsx` | Medium | `Proposed` |
| [**ISSUE-158**](ISSUE-158-graph-view-visual-hierarchy-and-epistemic-ergonomics.md) | Graph View Visual Hierarchy, Canvas Ergonomics & Epistemic Readability | `graph/*`, `panels/NodeInspectorPanel.tsx`, `index.css` | High | `Proposed` |
| [**ISSUE-159**](ISSUE-159-contextual-epistemic-progression-scrubber.md) | Contextual Epistemic Progression Scrubber (Stages, Refinement/QBAF & Diff) | `graph/CanvasScrubIsland.tsx`, `graph/GraphCanvas.tsx`, `store/*` | Medium | `Proposed` |
| [**ISSUE-169**](ISSUE-169-immutable-schema-revisions-and-ontology-audit-history.md) | Immutable Content-Addressed Schema Revisions & Ontology Audit History | `episteme-contracts/schema.py`, `episteme-pipeline/runtime/manifest_tracker.py`, `episteme-studio/*` | High | `Proposed` |
| [**ISSUE-170**](ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md) | Three-Layer Declarative Ontology Validation & Store-Agnostic `GraphValidator` | `episteme-contracts/schema.py`, `episteme-pipeline/graph/validation.py`, `episteme-studio/*` | High | `Proposed` |
| [**ISSUE-171**](ISSUE-171-ontology-contextual-inspector-and-tbox-workspace-redesign.md) | Ontology Contextual Inspector & TBox Workspace Redesign | `panels/OntologyPage.tsx`, `panels/engine/*`, `api/types.ts` | High | `Proposed` |
