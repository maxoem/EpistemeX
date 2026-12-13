# ISSUE-157: Unified Readiness Guidance & Monolith Decomposition

- **Status:** `Proposed`
- **Priority:** `Medium`
- **Target:** `packages/episteme-studio/frontend/src/shell/*`, `panels/engine/EngineSettingsPage.tsx`, `panels/ConfigEditor.tsx`

---

## Problem Statement

1. **Opaque Empty & Degraded States:** When Neo4j is offline, `[worker]` is unavailable, or no runs exist, Episteme Studio only surfaces small dots in `AppShell.tsx` (`Console` amber dot, `Execution` muted dot) without telling a researcher what prerequisite is missing or what action to take next.
2. **Overlapping & Monolithic Settings/Config Files:**
   - `EngineSettingsPage.tsx` (1,949 lines) handles TBox tables, unmapped predicates, LLM/embedding/reranker models, and conformal `DecisionEngineConfigPanel` all in one file — and is also embedded inside `OntologyPage.tsx`.
   - `ConfigEditor.tsx` (1,088 lines) mixes corpus selection, bibliography, phase parameter forms, prompt editing, pre-flight invalidation, and diff fallback.
   - `GlobalCommandOmnibar.tsx` (1,034 lines) mixes command routing, run switching, and live FTS5 search.

---

## Proposed Solution

### 1. Unified `useReadiness()` / `NextStep` Guidance (Inspired by Utopia's `NextStep.tsx`)
- Introduce a single `useReadiness(runId?)` hook that evaluates ordered prerequisites:
  1. Backend / Artifact store reachable
  2. At least one run exists (or `[worker]` available to launch one)
  3. Run status (`running` / `failed` with 0 artifacts / `ready`)
  4. Optional Neo4j connection (for `Cypher` / live graph projection)
- Render a consistent one-sentence + single-action `NextStep` banner across empty states in `Overview`, `Graph`, `Docs`, `Review`, and `Search`.

### 2. Decompose Monolithic Workbench Files
- **`EngineSettingsPage.tsx` (1,949 lines)** → split into:
  - `Ontology` view (`/ontology`): `OntologySchemaGraph` + TanStack TBox/unmapped tables.
  - `Settings` tabs (`/settings?tab=models|decision|cypher|connections`): independent `SettingsCard` sections where each card saves only its own scope.
- **`ConfigEditor.tsx` (1,088 lines)** → separate `PipelineComposerRail`, `StageWorkspaceView`, and `PreFlightInspectorRail` into clean route-level modules, removing the `isDiffActive` conditional hijack (moved to `/execute/diff` per `ISSUE-155`).
- **`GlobalCommandOmnibar.tsx` (1,034 lines)** → split command registry, run-switcher actions, and FTS5 search provider into separate hooks/modules.

---

## Acceptance Criteria
- Empty/disconnected states across all Run Workbench views render actionable `NextStep` guidance instead of passive status dots.
- `OntologyPage` no longer embeds `EngineSettingsPage`.
- No single UI page file exceeds ~400–500 lines; each settings card saves its own scoped configuration independently.
