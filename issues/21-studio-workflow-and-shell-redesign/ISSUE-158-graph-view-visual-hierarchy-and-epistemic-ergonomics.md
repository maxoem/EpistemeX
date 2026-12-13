# ISSUE-158: Graph View Visual Hierarchy, Canvas Ergonomics & Epistemic Readability

- **Status:** `Implemented`
- **Priority:** `High`
- **Target:** `packages/episteme-studio/frontend/src/graph/*`, `panels/NodeInspectorPanel.tsx`, `panels/EdgeInspectorPanel.tsx`, `index.css`
- **Depends on / Coordinates with:** `ISSUE-155` (Two-Shell IA), `ISSUE-156` (Unified Left-Rail & Single Tabbed Right Drawer)

---

## Problem Statement

Although `episteme-studio` already shares Utopia's core visual token foundation (`index.css`, Geist typography, Sigma.js + Graphology + ForceAtlas2, `CanvasScrubIsland`), the Graph Explorer currently suffers from five ergonomic and visual hierarchy gaps:

1. **Cramped Canvas Framing:** The permanent left phase-progression rail consumes ~18% of horizontal viewport width with truncated labels (`L2·P2 Enti...`, `L3·P6 Argu...`), while `GraphCanvasHud.tsx` packs 6 distinct control groups (layout picker, zoom/fit buttons, layer filter, views/overlays toggle, algorithms toggle, and Dung worldview pills) into a single dense floating top bar.
2. **Chromatic Noise in Chrome:** UI chrome, badges (`Legacy`, `STATUS: A`, `0.400`, `+1 SUP`), and left-rail indicators use competing accent colors instead of reserving color strictly for graph data and epistemic semantics.
3. **Weak Light-Mode & Focus Contrast:** On the Paper-Light canvas, thin green/red dashed edges and dimmed selection states wash out against the white grid, and 1-hop focused neighborhoods do not surface inline relation/polarity labels on the canvas (forcing eyes to jump to the right sidebar).
4. **Unreadable Truncated L3 Claims:** Rendering full propositional TheoryNet claims (`"The Ego represses trauma into the unconscious..."`) as tiny dots with 18-character truncated pills (`The Ego represses tr...`) forces researchers to click every node just to understand an argument.
5. **Force-Directed Hairballs for L3 Argumentation:** Relying on ForceAtlas2 as the default layout works for exploratory L2 entity webs, but obscures dialectical directionality (premise → conclusion chains, mutual attacks, paradigm clusters) in L3 TheoryNets.

---

## Design Guardrails: What to Adopt vs. What to Avoid from Utopia

| Dimension | Decision | Rationale |
| :--- | :--- | :--- |
| **Monochrome chrome & 2-level ink** | **Adopt** | Neutral chrome + dot-and-text statuses (`DESIGN.md` Rule 4) make Support/Attack/Unresolved and L1–L3 semantics stand out immediately. |
| **Full-bleed canvas & floating rails** | **Adopt** | Floating top filter bar + bottom-left vertical icon rail + bottom-center `CanvasScrubIsland` maximize graph real estate. |
| **Deep dimming + 1-hop edge labels on focus** | **Adopt** | Selecting a node should dim non-neighbors strongly and reveal crisp inline relation/polarity labels on the focused ego edges. |
| **Calm, read-only tabbed inspector** | **Adopt** | Replace nested boxes and loud pills in `NodeInspectorPanel` with Utopia-style tabular rows and two-level ink, keeping edits in modals (`ISSUE-156`). |
| **Automated `style-guard` lint** | **Adopt** | Enforce token-only colors, fixed type/spacing scale, and no ad-hoc chrome hues in CI. |
| **Tiny dot + 2-word label for L3 nodes** | **Avoid** | Utopia nodes are short proper nouns; Episteme L3 nodes are full propositions that require semantic zoom (dots → readable multi-line snippets). |
| **ForceAtlas2 as sole primary layout** | **Avoid** | Keep ForceAtlas2 for L2 entity exploration, but provide structured hierarchical/layered and paradigm-clustered layouts for L3 argumentation. |
| **Neutral gray default edges** | **Avoid** | Signed polarity (Support `+1` vs. Attack `-1`) and Dung acceptance state are primary signals and must stay chromatically distinct. |
| **Stripping quantitative metrics** | **Avoid** | Keep QBAF equilibrium, modal strength, base score, and L1 span provenance—fix their hierarchy rather than hiding them. |
| **Dark-mode-only design** | **Avoid** | Keep Dark Mode for interactive exploration *and* a high-contrast Paper-Light Mode for reading provenance and exporting figures for papers. |

---

## Proposed Implementation Plan

### Phase 1 — Full-Bleed Canvas & Floating Control Ergonomics (Highest Impact)
- **Full-bleed Graph route:** Remove the permanent left phase-progression rail from the Graph view (keeping stage inspection in `Overview` per `ISSUE-156`) so the Sigma.js canvas owns 100% of the viewport width.
- **Elevate `CanvasScrubIsland.tsx` into the primary Phase & Refinement Scrubber:**
  - Always dock it bottom-center when a run has phase snapshots, QBAF iterations, or an active A/B diff.
  - Display a compact histogram/bar track of node & edge growth across `P1..P8` (and closed-loop refinement iterations) with Play/Pause, step label, and `Live` reset—matching Utopia's bottom scrubber grammar.
- **De-clutter `GraphCanvasHud.tsx` into Utopia-style spatial zones:**
  - **Top-left floating bar:** Search input (`Cmd+K` / quick node jump) + compact layer/entity filter chips (`L1`, `L2`, `L3` with counts) + Dung worldview segmented control (`Raw | Grounded | Preferred | Stable`).
  - **Bottom-left vertical icon rail:** Zoom in, Zoom out, Fit view, Layout switcher popover, and Legend toggle (replacing the always-open bottom-left `METADATA & LEGEND` card with a collapsible popover).
  - **Top-right trigger strip:** Single button group opening the consolidated tabbed right drawer (`Overlays | Metrics | Diff`, per `ISSUE-156`).

### Phase 2 — Canvas Visual Hierarchy, Contrast & Focus Ego Mode
- **Fix Light-Mode & Dark-Mode canvas contrast (`graph/styling/edgeStyling.ts`, `graph/styling/nodeStyling.ts`, `graph/hooks/useSigmaInstance.ts`):**
  - Increase default stroke contrast and base widths in Paper-Light mode so green Support, red Attack, and dashed unmapped edges do not wash out on `#fafafa`.
  - Use explicit directional arrowheads on all directed L3 support/attack edges.
  - Tune dimming alpha on node selection so background nodes/edges recede cleanly (~10–15% opacity) while the 1-hop ego subgraph renders at full contrast.
- **Inline 1-hop edge labels on focus:**
  - Keep edge labels hidden at rest to prevent clutter; when a node is hovered or selected, render crisp relation/polarity labels (`SUPPORTS`, `ATTACKS`, `BELONGS_TO`, weight) along the focused 1-hop edges.

### Phase 3 — Episteme-Specific Readability: Semantic Zoom & L3 Layouts
- **Semantic zoom for L3 propositional claims (`graph/hooks/useSigmaInstance.ts`, `graph/styling/nodeStyling.ts`):**
  - **Macro zoom:** Compact typed nodes + paradigm/cluster anchors; show acceptance status ring (Accepted / Rejected / Undecided under active Dung worldview).
  - **Meso/Micro zoom:** Expand L3 labels from truncated 18-character pills into clean, wrapped 2–3 line claim snippets (with subtle halo/pill background) so arguments can be read directly on the canvas without clicking every node.
- **Argumentation-aware layout presets (`graph/engine/layouts.ts`):**
  - Retain `ForceAtlas2` as default for **L2 Entity Knowledge Graph** and **Full Graph Snapshot**.
  - Add a **Layered / Hierarchical DAG** layout (and paradigm-grouped clustering) as the recommended preset when viewing the **L3 Dialectical Argument Web**, so premise → conclusion chains and attack trees are spatially legible.

### Phase 4 — Monochrome Chrome, Calm Inspector & Style Guard
- **Refine `NodeInspectorPanel.tsx` & `EdgeInspectorPanel.tsx`:**
  - Enforce 2 text ink levels (`--e-text`, `--e-muted`), tabular numerals (`tabular-nums`), and **dot + plain text** status indicators instead of filled colored pills.
  - Reorganize node inspection into clean tabs: `Overview & Semantics` (full claim + QBAF/modal strength summary + incoming/outgoing relations), `Provenance` (L1 span quotes linking to canonical `DocViewer`), and `Properties` (raw attributes + Cypher query).
  - Keep the floating inspector strictly read-only; route mutations (e.g., polarity inversion, curation) to focused dialogs.
- **Add a lightweight `style-guard` check (`packages/episteme-studio/frontend/scripts/style-guard.mjs`):**
  - Mirror Utopia's guard philosophy: disallow raw hex/rgb values outside `index.css` / `palette.ts` / canvas token readers, and restrict arbitrary Tailwind text/color utilities in page components.

---

## Acceptance Criteria

- [ ] Graph Explorer renders full-bleed without a permanent left rail; pipeline phase/iteration progression is controlled via the floating bottom `CanvasScrubIsland`.
- [ ] `GraphCanvasHud` controls are split into top filter/search bar, bottom-left vertical canvas rail (with collapsible legend), and top-right drawer trigger; no more than 3–4 controls per floating cluster.
- [ ] Selecting a node dims non-neighbors to ≤15% opacity and renders readable inline relation/polarity labels on all 1-hop focused edges in both Dark and Paper-Light themes.
- [ ] Paper-Light mode passes visual contrast inspection for Support (`+1`), Attack (`-1`), Neutral (`0`), and Unmapped dashed edges with visible directional arrowheads.
- [ ] Zooming into L3 nodes reveals wrapped multi-line claim text (semantic zoom) instead of permanently truncated ~18-character pills.
- [ ] At least one hierarchical/layered layout preset is available for L3 Dialectical Argument Web views alongside ForceAtlas2.
- [ ] `NodeInspectorPanel` uses monochrome chrome, two ink levels, dot+text statuses, and tabular numerals while preserving all QBAF/modal/provenance data.
- [ ] `style-guard` script runs in frontend verification (`npm run build` / lint) and catches raw color literals in page/panel components.
