# ISSUE-155: Two-Shell IA, Container-in-Path Routing & URL-First State

- **Status:** `Implemented`
- **Priority:** `High`
- **Target:** `packages/episteme-studio/frontend/src/` (`router/router.tsx`, `shell/AppShell.tsx`, `store/*`)

---

## Problem Statement

1. **Orphaned & Confused Navigation:** `router/router.tsx` defines 15 routes, `AppShell.tsx` `NAV_TABS` exposes 7 items (`Explorer`, `Corpus`, `Evaluation`, `Review`, `Console`, `Execution`, `Engine`), and `GlobalCommandOmnibar.tsx` only surfaces 6 of those 7. Meanwhile `/ontology`, `/search`, and `/runs/$runId/docs` are missing from the top bar.
2. **Mixed Scopes in One Flat Bar:** Run-scoped exploration (`Explorer`, `Corpus`, `Review`), cross-run benchmarking (`Evaluation`), pipeline authoring (`Execution`), and system configuration (`Engine`, `Console`) are mixed together.
3. **Dual-State & URL-Sync Fragility:** `router.tsx` bridges route params (`$runId`, `$reportId`) and Zustand stores (`useRunsStore`, `useEvaluationStore`, `useDiffStore`) via `useEffect` hooks:
   - Switching `EvaluationWorkspace` modes/sub-tabs (`catalog`, `leaderboard`, `longitudinal`, `execute`, `inspector`, `calibration`, etc.) does not update the URL, breaking deep-linking and browser history.
   - `/execution` silently hijacks itself to render `PhaseConfigDiffView` whenever `useDiffStore().isDiffActive` is `true`, requiring local `stagingOverride` state to return to `ConfigEditor`.

---

## Proposed Solution

### 1. Split into Two Clean Shells (Inspired by Utopia's `Shell` vs. `AccountShell`)
- **Run Workbench Shell (`/runs/$runId/...`)** — *Explore mode*:
  - Replace the always-open 280px `RunList` sidebar with a header **`RunSwitcher`** dropdown (plus `A/B Diff` pill and `ConnectionProvenancePill`), freeing 280px of horizontal workspace across all run views.
  - Expose 5 explicit, non-orphaned tabs:
    1. `Overview` (`/runs/$runId`)
    2. `Graph` (`/runs/$runId/graph?node=&edge=&layer=&worldview=&t=`)
    3. `Docs` (`/runs/$runId/docs/$docId?chunk=&quote=`)
    4. `Review` (`/runs/$runId/review?queue=&item=`)
    5. `Search` (`/runs/$runId/search?q=&layer=`)
- **Lab / Global Shell (`/execute`, `/eval`, `/ontology`, `/settings`)** — *Build & Evaluate modes*:
  - `Execute`: `/execute` (`ConfigEditor`) and explicit `/execute/diff?a=&b=` (`PhaseConfigDiffView`) — never silently hijacked by global store state.
  - `Evaluate`: `/eval`, `/eval/$reportId?tab=suite15|canvas|epistemics|adjudication|calibration|grounding|retrieval`, `/eval/$reportId/adjudicate`.
  - `Ontology`: `/ontology?view=diagram|table&section=classes|relations|unmapped` (merged with `EngineSettingsPage` schema/unmapped tables).
  - `Settings`: `/settings?tab=models|decision|cypher|connections` (consolidates `Engine` models/decision, `CypherConsole`, and header credential modals).

### 2. URL-First State Discipline
- Make TanStack Router path + search params the single source of truth for all shareable state (`$runId`, `$docId`, `?chunk=`, `?quote=`, `?queue=`, `$reportId`, `?tab=`, `?a=&b=`).
- Remove `useEffect` router-to-Zustand synchronization from `router.tsx`; keep Zustand strictly for ephemeral UI state (e.g., blink comparator frame, panel resize widths, staged review ops).

---

## Acceptance Criteria
- Every route in `router.tsx` is reachable from its shell's top navigation and `GlobalCommandOmnibar`.
- Deep-linking any Evaluation sub-tab, Graph selection/worldview, Doc chunk, or A/B Config Diff restores the exact view without relying on prior Zustand state.
- `RunList` is no longer permanently pinned as a 280px sidebar on `runs`, `graph`, `docs`, and `review`.
