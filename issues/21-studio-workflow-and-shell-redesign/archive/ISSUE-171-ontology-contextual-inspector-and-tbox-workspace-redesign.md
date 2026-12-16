# [ISSUE-171] Ontology Contextual Inspector & TBox Workspace Redesign

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-171` |
| **Domain / Category** | `21-Studio Workflow & Shell Redesign` — Ontology Workbench Ergonomics |
| **Target Package(s)** | `../../../packages/episteme-studio/frontend/src` (`panels/OntologyPage.tsx`, `panels/engine/EngineSettingsPage.tsx`, `panels/engine/components/ContextualInspectorRail.tsx`, `panels/engine/components/EngineTanStackTables.tsx`, `panels/engine/components/DemoMetadataInspector.tsx`, `api/types.ts`) |
| **Priority** | **High** *(Eliminates redundant chrome, fabricated mock metrics, and broken Save/Reset UX in `/ontology`)* |
| **Status** | `Implemented` |
| **Prerequisites** | None (integrates cleanly with [ISSUE-169](ISSUE-169-immutable-schema-revisions-and-ontology-audit-history.md) and [ISSUE-170](ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md) as they land) |
| **Related Issues** | [ISSUE-157](ISSUE-157-readiness-guidance-and-monolith-decomposition.md), [ISSUE-169](ISSUE-169-immutable-schema-revisions-and-ontology-audit-history.md), [ISSUE-170](ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md) |

---

## 1. Problem Statement

An audit of the `/ontology` route ([`OntologyPage.tsx`](../../../packages/episteme-studio/frontend/src/panels/OntologyPage.tsx)) and its contextual inspector ([`ContextualInspectorRail.tsx`](../../../packages/episteme-studio/frontend/src/panels/engine/components/ContextualInspectorRail.tsx)) identified four structural UX and integrity issues:

1. **Redundant identity chrome:** The inspected item's identifier is repeated three times (`Inspecting {id}` in the rail header, `<h3>{id}</h3>` in the identity card, and `Identifier: {id}` in the attributes grid) alongside the raw internal key `schema.node_types`.
2. **Misplaced global `Save` / `Reset` controls:** Global `Save` and `Reset` buttons live inside `ContextualInspectorRail`, which unmounts in `mode="ontology"` whenever `selectedItem === null` ([`EngineSettingsPage.tsx#L1725`](../../../packages/episteme-studio/frontend/src/panels/engine/EngineSettingsPage.tsx#L1725)). Closing the inspector hides the Save button even when unsaved changes exist. Moreover, `Reset` triggers a destructive factory reset of *all* engine settings (`models`, `decision_engine`, `schema_config`) rather than discarding local draft edits.
3. **Hardcoded / misleading fake data:**
   - [`DemoValidationRules` & `DemoEditHistory`](../../packages/episteme-studio/frontend/src/panels/engine/components/DemoMetadataInspector.tsx) ignore `itemId`/`itemType` and display identical static mock rules and 2026-09-16/17 revisions without any mock indicator.
   - The fallback "Structural Telemetry" block ([`ContextualInspectorRail.tsx#L517-L586`](../../../packages/episteme-studio/frontend/src/panels/engine/components/ContextualInspectorRail.tsx#L517-L586)) renders hardcoded constants (`0.042`, `64% Supp / 36% Atk`, `1.4%`).
   - [`EngineTanStackTables.tsx`](../../../packages/episteme-studio/frontend/src/panels/engine/components/EngineTanStackTables.tsx) fabricates `occurrences` from string length (`(type.length * 7 + 12) % 65 + 8`), hardcodes `"Validated"` / `"Conformant"` statuses, and guesses relation symmetry from `.includes("EQUIV") || .includes("SYMMETRIC")`.
   - Unmapped predicate quick-map buttons ([`ContextualInspectorRail.tsx#L450-L472`](../../../packages/episteme-studio/frontend/src/panels/engine/components/ContextualInspectorRail.tsx#L450-L472)) hardcode `"SUPPORTS"`, `"RELATED_TO"`, and `"ATTACKS"` instead of using the active `SchemaConfig`.
4. **Missing real schema controls & workflow gaps:**
   - [`api/types.ts`](../../../packages/episteme-studio/frontend/src/api/types.ts#L583-L596) omits `symmetric_relations`, `functional_relations`, `inverse_relations`, `scope_types`, and `epistemic_statuses` that already exist on `episteme_contracts.schema.SchemaConfig`.
   - Inspecting an `alias` only allows editing `definition`—not its `canonical` target or `polarity`.
   - `linkedAliases` chips on relations and `sample_runs` entries on unmapped predicates are non-interactive plain text.

---

## 2. Target Scope & Deliverables

### 2.1 Toolbar & Layout Ownership
- **Promote `Save`, `Discard Draft`, and dirty state to the `OntologyPage` header:** Separate non-destructive **"Discard Draft"** (reverts local unsaved edits) from **"Reset to Factory Defaults"** (kept behind `DangerConfirm` in an overflow/secondary action, scoped cleanly so ontology actions do not silently wipe model/decision settings).
- **Eliminate jarring rail unmounting:** Keep the inspector rail consistently collapsible via `ResizablePanel`; when `selectedItem === null`, render a real **Schema Summary** (counts of node/component/relation/arg-relation types, missing prompt definitions count, mapped aliases count, pending unmapped predicates count, and active `schema.version` / fingerprint).

### 2.2 Streamlined, Honest Contextual Inspector (`ContextualInspectorRail.tsx`)
- **Single compact header:** Display `selectedItem.id` once + a clean semantic type badge (`Entity Class`, `Theory Component`, `Domain Relation`, `Argument Relation`, `Predicate Alias`, `Unmapped Predicate`) + close (`X`) button. Remove the redundant `Inspecting ...` subtitle, `Identifier` row, and raw `schema.*` scope string.
- **Delete fake components & metrics:**
  - Remove [`DemoMetadataInspector.tsx`](../../packages/episteme-studio/frontend/src/panels/engine/components/DemoMetadataInspector.tsx) and the hardcoded Structural Telemetry block.
  - Provide clean, typed slots for **Schema Diagnostics & Constraints** ([ISSUE-170](ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md)) and **Revision History** ([ISSUE-169](ISSUE-169-immutable-schema-revisions-and-ontology-audit-history.md)) so real backend data renders when available and honest empty states render otherwise.
- **Type-specific editing & workflow controls:**
  - **All schema types (`node`, `component`, `relation`, `arg_relation`):** Prompt guidance editor with explicit empty-definition warning (*"Empty — falls back to 'No description provided.'"*) and an optional on-demand collapsible preview of the formatted prompt fragment.
  - **`node` / `component`:** Add **"Focus in TBox Graph"** action (when `view === "diagram"`) and show connected TBox relations/hierarchy context; keep Theory Partition (`A` / `B`) toggle for `component`.
  - **`relation` / `arg_relation`:**
    - Sync [`SchemaConfig`](../../../packages/episteme-studio/frontend/src/api/types.ts#L583-L596) with `episteme_contracts/schema.py` to expose `symmetric_relations`, `functional_relations`, and `inverse_relations`.
    - Add toggles for **Symmetric** and **Functional**, plus an **Inverse Relation** selector (with reciprocal consistency warning/sync).
    - Show **Dialectical Polarity** (`+1 / 0 / -1`) for `arg_relation` (and `relation` when present in `relation_polarities`).
    - Make `linkedAliases` chips clickable to jump directly to inspecting/editing that alias.
  - **`alias`:** Allow editing `canonical` target relation, `polarity` (`+1 / 0 / -1`), and `definition`, plus a direct **Delete Alias** action.
  - **`unmapped_predicate`:**
    - Make `sample_runs` clickable links to `/runs/$runId`.
    - Replace hardcoded `"SUPPORTS"` / `"RELATED_TO"` / `"ATTACKS"` quick-map buttons with canonical targets derived dynamically from `draftSchema` (`relation_types` / `argument_relation_types` + `relation_polarities`).
    - Add an optional definition field and a **"Promote to New Canonical Relation"** action for predicates that should extend the ontology rather than alias an existing relation.

### 2.3 Truthful Center Tables (`EngineTanStackTables.tsx`)
- Remove fabricated string-length `occurrences` and hardcoded `"Validated"` / `"Conformant"` badges.
- Derive `Formal Properties` for relations from real `schema.symmetric_relations`, `schema.functional_relations`, and `schema.inverse_relations` instead of substring heuristics.
- Replace the fake `Status` column with real `Definition` status (`Defined` vs `Missing`) and real `Aliases` count where applicable.

---

## 3. Acceptance Criteria

- [ ] Zero hardcoded/mock telemetry, validation rules, audit history, or synthetic occurrence counts remain in `/ontology` (`ContextualInspectorRail.tsx`, `EngineTanStackTables.tsx`, `DemoMetadataInspector.tsx` removed).
- [ ] `Save` and `Discard Draft` remain accessible in the `OntologyPage` header regardless of whether an item is selected in the inspector.
- [ ] `SchemaConfig` in `frontend/src/api/types.ts` exposes `symmetric_relations`, `functional_relations`, and `inverse_relations`, and edits round-trip cleanly through `PUT /api/engine/settings`.
- [ ] Inspecting an `alias` supports editing `canonical`, `polarity`, and `definition`; inspecting an `unmapped_predicate` links `sample_runs` to `/runs/$runId` and uses schema-derived canonical targets.
- [ ] Frontend `npm test` and `npm run build` pass with zero TypeScript errors.
