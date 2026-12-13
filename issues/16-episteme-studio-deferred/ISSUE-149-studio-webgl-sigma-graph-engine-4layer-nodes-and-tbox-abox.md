# [ISSUE-149] WebGL Graph Engine (Spike-Gated), 4-Layer Epistemic Nodes, TBox/ABox, Dung Worldviews & Publication Export

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-149` |
| **Domain / Category** | `16-Episteme Studio (Deferred)` — Graph Visualization, WebGL Rendering & Research Workflows |
| **Target Package(s)** | `packages/episteme-studio/frontend/src/graph/`, `packages/episteme-studio/frontend/src/panels/{NodeInspectorPanel,EdgeInspectorPanel,ConfidenceProgressionReplayer}.tsx`, `packages/episteme-studio/frontend/src/panels/engine/` |
| **Priority** | **High** (Core Researcher Workbench Canvas) |
| **Status** | `Deferred` *(Gated on 1-day WebGL Engine Spike + `ISSUE-148` & `ISSUE-151`)* |
| **Roadmap Horizon** | Post-Suite 15 & Studio Redesign |
| **Prerequisites** | [ISSUE-148](ISSUE-148-studio-design-system-ui-shell-motion-and-style-guard.md), [ISSUE-151](ISSUE-151-studio-backend-indexed-read-plane-l1-doc-viewer-search-and-overlays.md), [REF-utopia-04](REF-utopia-04-canvas-webgl-und-datenvisualisierung.md) |
| **Related Issues** | [ISSUE-001](../01-visualization/ISSUE-001-poset-and-spectral-layouts.md), [ISSUE-002](../01-visualization/ISSUE-002-multigraph-encoding-and-projection-cones.md), [ISSUE-003](../02-structuralist-engine/ISSUE-003-structuralist-quintuple-projections.md), [ISSUE-004](../02-structuralist-engine/ISSUE-004-interactive-tenability-blur-slider.md), [ISSUE-017](../06-discovery-and-querying/ISSUE-017-visual-metamodel-and-schema-designer.md), [ISSUE-144](../20-computational-argumentation-and-dialogue/ISSUE-144-discrete-dung-extension-solvers-and-conflict-free-projections.md) |

---

## 1. Architectural Problem Statement & Gap Analysis

Inspection of `packages/episteme-studio/frontend/src/graph/` alongside Utopia's WebGL graph architecture ([`REF-utopia-04`](REF-utopia-04-canvas-webgl-und-datenvisualisierung.md)) reveals concrete rendering and research-workflow limitations — as well as **existing Episteme capabilities that any engine migration must preserve**:

1. **Canvas2D + Main-Thread `d3-force` Bottleneck & 500-Node Cap:**
   - [`useG6Instance.ts`](../../packages/episteme-studio/frontend/src/graph/hooks/useG6Instance.ts) currently runs `@antv/g6` v5 on its default Canvas2D renderer with main-thread `d3-force`, forcing [`useGraphData.ts#L56,77`](../../packages/episteme-studio/frontend/src/graph/hooks/useGraphData.ts#L56) to hardcode a `500`-node budget.
2. **Single-Layer Node Encoding vs. Episteme's 4-Dimensional Epistemic Semantics:**
   - Current [`nodeStyling.ts`](../../packages/episteme-studio/frontend/src/graph/styling/nodeStyling.ts) collapses type, structuralist partition ($B$ Empirical Base vs. $A$ Theoretical Apparatus), grounding/base score ($\tau_0$), and conformal/verification/tenability/eval status into a single fill + stroke.
   - Utopia's concentric 4-layer node anatomy (`ringColor` 10%, `borderColor` 7%, `shellColor` 30%, `color` 53%) maps cleanly onto those four dimensions.
3. **Missing Bidirectional Inspector Pinning, Quiet Label Pills & Parallel/Inverse Edge Folding:**
   - Hovering/clicking a relation or `ProofStep` in `NodeInspectorPanel` / `EdgeInspectorPanel` does not highlight or smoothly frame the edge on the canvas.
   - Parallel multigraph edges and reciprocal relations lack symmetric curvature (`layOutParallelEdges`) and inverse folding (`alsoLabels`).
4. **No TBox Ontology Graph Mode, Disconnected Progression Replayer & No Dung Worldview Switcher:**
   - `EngineSettingsPage` inspects `SchemaConfig` only via tables/forms instead of sharing the graph engine in a TBox Ontology mode (`subClassOf`, relation bundling, `schemaScope` anti-hairball budgets).
   - [`ConfidenceProgressionReplayer.tsx`](../../packages/episteme-studio/frontend/src/panels/ConfidenceProgressionReplayer.tsx) is a static card in `RunDetailView` rather than a canvas-integrated `.u-scrub-island` controlling live phase/QBAF/diff playback.
   - There is no interactive UI to step through competing **Dung extensions** (`grounded` common ground vs. rival maximal `preferred`/`stable` paradigms from `ISSUE-144` / `ISSUE-151`).
5. **Existing Episteme Features That Must NOT Regress on Migration:**
   - **Dashed-edge semantics (`edgeStyling.ts`):** Unmapped open-vocabulary predicates (`[4,4]`), diff `polarity_inverted` (`[6,3]`) / `lost` (`[4,4]`), and `attack`/`undercut` roles rely on dashed strokes. Standard `Sigma.js v3` edge programs do **not** support dashed lines out of the box and require custom GLSL dashed-edge shaders (or an explicit non-color-only replacement encoding).
   - **Community & Tenability Convex Hulls (`useHullClustering.ts`):** Currently uses G6's built-in hull plugin for Leiden communities and Tenability clusters. `Sigma.js v3` has no built-in hull renderer and requires a synchronized 2D `<canvas>` convex-hull overlay.
   - **Reified `UNDERCUTS` midpoint nodes (`reify_inferences` in `domain/graph.py#L251`), `GraphDiffHud` run-to-run ablation diffs, L1$\to$L2$\to$L3 poset layouts (`ISSUE-001`), and publication-ready vector/high-DPI export (`exportUtils.ts`).**

---

## 2. Target Architecture & Concrete Deliverables

### 2.0 Mandatory Gate: 1-Day WebGL Engine Spike (`@antv/g6` WebGL vs. `Sigma.js v3`)

Before committing to a full rewrite, run a time-boxed benchmark on a synthetic **2,500-node / 6,000-edge TheoryNet fixture**:
- **Option A (`Sigma.js v3` + `graphology` `{ multi: true }` + `FA2Layout` Web Worker):** Preferred if 4-layer concentric GLSL nodes (circle + Chebyshev square), `withTopLayer`/`drawLast` cross-program z-ordering, and custom dashed-edge GLSL + 2D-canvas hull overlay stay cleanly maintainable and hit $\ge 55$ fps.
- **Option B (`@antv/g6` v5 with `@antv/g-webgl` + Web-Worker layout):** Viable fallback if G6's WebGL renderer achieves $\ge 55$ fps while retaining native hulls, dashed edges, and SVG export with dramatically lower maintenance cost.

*(The deliverables below specify the target capabilities under the recommended `Sigma.js v3` path; if Option B wins the spike, implement the identical visual/interaction contract on `@antv/g-webgl`.)*

### 2.1 WebGL Graph Core, Parity Shaders & Non-Blocking Layouts

1. **Shared Engine (`frontend/src/graph/engine/graphCanvas.ts`):**
   - `Sigma.js v3` + `graphology` (`{ multi: true }`) with `zIndex: true`, `enableEdgeEvents: true`, `withTopLayer` / `drawLast` cross-program z-ordering, and `flattenOnLight` pre-blending against `--e-ground-rgb` (eliminating Light-mode WebGL alpha washout).
2. **Dashed-Edge GLSL & 2D-Canvas Hull Parity:**
   - Implement custom GLSL dashed-edge shader variants (straight + curved) preserving dashed semantics for unmapped predicates, `polarity_inverted`/`lost` diff edges, and `attack`/`undercut` roles (plus color-blind-safe `⚠ ` label prefix for contested edges).
   - Implement a synchronized 2D `<canvas>` convex-hull overlay (`drawClusterHulls`) replacing `useHullClustering.ts` for Leiden communities and Tenability clusters.
3. **Layouts:**
   - Non-blocking `FA2Layout` Web Worker with `outputReducer` for lag-free node dragging, plus deterministic L1$\to$L2$\to$L3 poset/layered and spectral layouts (`ISSUE-001`) normalized via `rescaleWorld(300)`.

### 2.2 4-Layer Epistemic Node Anatomy & Edge Hierarchy

Map concentric node layers (`createNodeBorderProgram` circle + custom GLSL Chebyshev `squareShellProgram.ts` for layer/shape differentiation):

| Layer (Outer $\to$ Inner) | Width | Episteme Semantic Mapping |
| :--- | :--- | :--- |
| **1. Status Ring (`ringColor`)** | `10%` | Conformal / Verification / Tenability / Eval / Dung status: System-1 (`ok`), System-2/borderline (`warn`), `is_out_of_ontology`/contested (`contest`), refuted/spurious/`is_retired` (`danger`), hover/selected focus ring. |
| **2. Partition / Layer Border (`borderColor`)** | `7%` | Structuralist partition ($B$ Empirical Base vs. $A$ Theoretical Apparatus) and L1/L2/L3 outline. |
| **3. Epistemic Shell (`shellColor`)** | `30%` | Grounding & base score modulation ($\tau_0$ / factored modality vs. credibility tint). |
| **4. Entity / ADU Core (`color`)** | `53%` | Runtime `SchemaMapper` / FNV-1a type color (`palette.ts`), or active metric/overlay scale (PageRank, Leiden, D-QBAF $\tau^*$, Tenability $\delta^*$). |

- Preserve `reify_inferences` synthetic midpoint nodes for `UNDERCUTS` hyperedges.
- Implement `layOutParallelEdges` (signed curvature `0.18` steps + `alsoLabels` inverse folding) and the 5-state node reducer (`mutedNode`, `softMutedNode` at `0.78`, `hoveredNode`, `selectedNode`, `neighborNode`).

### 2.3 Research-Specific Overlays, TBox Mode, Progression Scrubber & Publication Export

1. **2D Overlay Canvas & Bidirectional Inspector Pinning:**
   - Crisp `1px` world coordinate grid (`drawWorldGrid`), quiet `11px` rounded-`4px` label pills with viewport-edge flipping (`drawNodeLabel`/`drawHoverCard`), and `.u-canvas-chrome-docked` clearance.
   - Hovering/clicking a relation or `ProofStep` in `NodeInspectorPanel` / `EdgeInspectorPanel` highlights the edge/endpoints and smoothly frames both nodes (`ratio = min(0.6, max(0.12, span * 1.3))`).
2. **Dual ABox + TBox (`OntologySchemaGraph`) Mode:**
   - Reuse the same engine at `/ontology` to visualize live `SchemaConfig` + `predicate_aliases` + $B$/$A$ partitions (`subClassOf` depth sizing, `BUNDLE_ABOVE = 3` relation bundling, `schemaScope` `[30, 60, 120, 240]` anti-hairball budgets).
3. **Competing Dung Worldview Switcher (`ISSUE-144` / `ISSUE-151`):**
   - Add a compact worldview selector in the Graph HUD allowing researchers to toggle between **Raw/Verified Graph**, sceptical **Grounded Extension**, and individual maximal **Preferred / Stable Extensions** (mutually coherent rival paradigms), dimming out-of-extension claims while highlighting attacking defeaters.
4. **Pipeline/QBAF Progression & Run-Diff Scrubber (`.u-scrub-island`):**
   - Integrate `.u-scrub-island` onto the canvas strictly for **Episteme's actual temporal axes**: pipeline stage/QBAF iteration replay (`ConfidenceProgressionReplayer`) and Run-A-vs-Run-B ablation diff inspection (`GraphDiffHud`), omitting enterprise CRM bitemporal World-Time/Record-Time framing.
5. **Publication-Ready Export (`exportUtils.ts`):**
   - Provide clean **vector SVG export** (synthesized directly from the `graphology` layout coordinates + active styles/labels/hulls) alongside high-DPI PNG, GEXF, GraphML, and JSON exports so researchers can include crisp TheoryNet figures in LaTeX papers.

---

## 3. Acceptance Criteria

- [x] 1-day WebGL engine spike benchmark report (`@antv/g6` WebGL vs. `Sigma.js v3` on 2,500 nodes / 6,000 edges) is recorded and governs the final engine choice.
- [ ] Selected WebGL engine renders 4-layer epistemic nodes, dashed-edge semantics, Leiden/Tenability convex hulls, and `reify_inferences` undercut nodes at $\ge 55$ fps in both Dark and Paper-Light modes with zero Light-mode edge washout.
- [ ] Highlighted/contested/evaluation edges never z-fight beneath dimmed edges, and bidirectional inspector-to-canvas pinning frames both endpoints cleanly.
- [ ] TBox Ontology mode (`/ontology`), Dung worldview extension switcher (`grounded`/`preferred`/`stable`), and `.u-scrub-island` progression/diff scrubber operate against live backend payloads.
- [ ] Vector SVG + high-DPI PNG publication export produces crisp, label-legible figures matching the active viewport and theme.

---

## 4. Verification & Testing

- **Frontend Pure-Logic Unit Tests (`npm test`):** Cover `layOutParallelEdges`, `flattenOnLight`, `hexToRgba`/`parseRgba`, `schemaScope`, 4-layer node color mixing, convex-hull polygon geometry, and SVG export serialization.
- **Performance Smoke:** Browser smoke test loading a $\ge 2,500$-node / $6,000$-edge `GraphView` fixture verifying zero WebGL shader errors and smooth pan/zoom.

---

## 5. Gate-S Sign-Off (2026-12-13)

**Benchmark Fixture:** Deterministic 2,500-node / 6,000-edge `TheoryNet` `GraphView` ([theoryNetFixture.ts](../../packages/episteme-studio/frontend/src/graph/benchmark/theoryNetFixture.ts)): 500 L1 + 1,350 L2 + 650 L3 nodes (including 120 `reify_inferences` `UNDERCUTS` nodes), 6,000 edges (including parallel/reciprocal multigraph edges, unmapped open-vocabulary predicates, diff `polarity_inverted`/`lost`/`gained` edges, and `attack`/`undercut` roles), and 20 Leiden/Tenability cluster hulls.

### Measured Headless Chrome WebGL Results (`1280×800`)

| Metric | `Sigma.js v3` (Dark `#0a0a0a`) | `Sigma.js v3` (Light `#fafafa`) | `@antv/g6` + `@antv/g-webgl` (Dark / Light) |
| :--- | :---: | :---: | :---: |
| **Layout + First Render** | `776.8 ms` layout / `854.2 ms` total | `666.0 ms` layout / `732.2 ms` total | Timed out (`> 30,000 ms`) with 20 `hull` plugins |
| **Pan FPS (mean / P5 / min)** | **60.1** / 57.1 / 56.5 (`0` dropped) | **60.5** / 57.5 / 56.2 (`0` dropped) | Timed out |
| **Zoom FPS (mean / P5 / min)** | **60.1** / 57.5 / 55.9 (`0` dropped) | **60.0** / 57.5 / 56.2 (`0` dropped) | Timed out |
| **Drag FPS (mean / P5 / min)** | **59.8** / 56.5 / 43.3 (`1` dropped) | **59.9** / 57.5 / 39.2 (`1` dropped) | Timed out |
| **Vite Production Bundle** | **284.2 kB** minified (**57.1 kB** gzip) | *(shared)* | **2,482.6 kB** minified (**592.6 kB** gzip) |

### Feature & Theme Parity Matrix

| Capability | `Sigma.js v3` Spike Status | `@antv/g6` + `@antv/g-webgl` Status |
| :--- | :--- | :--- |
| **4-Layer Concentric Nodes** (`createNodeBorderProgram` + Chebyshev `SquareShellProgram`) | **Verified** (zero shader errors; 4-ring circle + square) | **Gap** (single fill+stroke; requires custom G-WebGL shape) |
| **Dashed-Edge Rendering** | **Verified** (custom GLSL `DashedEdgeProgram` + `withTopLayer` z-ordering) | **Native** (`lineDash`), but blocked by >30s render stall with hulls |
| **Convex Hull Overlay** (20 clusters) | **Verified** (synchronized 2D `<canvas>` `drawClusterHulls` on `afterRender`) | **Failed Gate** (20 `hull` plugins stalled WebGL render >30s) |
| **Dark / Paper-Light Theme Parity** | **Verified** (`#0a0a0a` / `#fafafa` + `flattenOnLight` pre-blending) | **Partial** (no `flattenOnLight` equivalent needed, but stalled) |
| **Vector SVG + High-DPI PNG Export** | **Verified** (`878.9 kB` / `858.6 kB` valid SVG; PNG compositing valid) | **Gap** (WebGL renderer lacks native vector SVG export) |

### Engine Decision for `WP-4`

- **Selected Engine:** **Option A — `Sigma.js v3` + `graphology` (`MultiGraph`) + `FA2Layout` Web Worker** (recorded in [ADR 0029](../../docs/adr/0029-studio-webgl-graph-engine-sigma-v3.md)).
- **Hierarchical Layout Note:** Since Sigma is purely a renderer, `WP-4` will pair `graphology-layout-forceatlas2` with `@dagrejs/dagre` (or Episteme's deterministic L1→L2→L3 poset assigner) for hierarchical/TBox layouts.
