# ADR 0029: Studio WebGL Graph Engine Selection (Sigma.js v3)

**Status** Accepted  
**Date** 2026-12-13  

## Context

Episteme Studio's existing `@antv/g6` v5 Canvas2D + main-thread `d3-force` graph renderer (`useG6Instance.ts`) is capped at a 500-node budget (`useGraphData.ts`), collapses four epistemic dimensions into a single node fill and stroke, and lacks TBox/ABox mode sharing, bidirectional inspector pinning, and vector SVG export. Before rewriting `packages/episteme-studio/frontend/src/graph/` under `WP-4` (`ISSUE-149`), **Gate-S** required a head-to-head WebGL benchmark on a deterministic 2,500-node / 6,000-edge `TheoryNet` fixture (`theoryNetFixture.ts`) comparing `Sigma.js v3` against `@antv/g6` with `@antv/g-webgl`.

## Decision

Adopt **Sigma.js v3** (`sigma`, `graphology` `MultiGraph`, `@sigma/node-border`, `@sigma/edge-curve`, and `graphology-layout-forceatlas2` Web Worker) as the WebGL graph rendering engine for Episteme Studio (`WP-4`), paired with:

1. **4-Layer Concentric Node Shaders:** `createNodeBorderProgram` (circle) and a custom GLSL Chebyshev `SquareShellProgram` (`ringColor` 10%, `borderColor` 7%, `shellColor` 30%, `color` 53%) preserving `reify_inferences` `UNDERCUTS` midpoint nodes.
2. **Custom GLSL Dashed-Edge Program + Cross-Program Z-Ordering:** `DashedEdgeProgram` alongside `EdgeRectangleProgram` and `EdgeCurveProgram` with `withTopLayer` / `drawLast` batching to prevent z-fighting.
3. **Synchronized 2D `<canvas>` Convex Hull Overlay:** `drawClusterHulls` rendering Leiden and Tenability cluster hulls on `afterRender`.
4. **Light-Mode Alpha Pre-Blending & Publication Export:** `flattenOnLight` pre-blending against `--e-ground-rgb` (`250, 250, 250`) to eliminate WebGL edge washout in Paper-Light mode, plus direct `graphology`-to-SVG vector synthesis and composited high-DPI PNG export.
5. **Multi-Layout Support:** `FA2Layout` Web Worker for force-directed layouts, deterministic L1→L2→L3 poset/spectral layouts, and `@dagrejs/dagre` (or deterministic layered assignment) for hierarchical `antv-dagre` parity.

## Alternatives considered

- **`@antv/g6` v5 with `@antv/g-webgl`:** In the Gate-S headless Chrome benchmark on the 2,500-node / 6,000-edge fixture with 20 `hull` plugins, `@antv/g6` + `@antv/g-webgl` timed out (`> 30,000 ms`) before completing initial render and 30-frame pan/zoom/drag measurement, lacks native 4-layer concentric node shaders and vector SVG export in WebGL mode, and adds `2,482.6 kB` minified (`592.6 kB` gzip) to the bundle.

## Consequences

- **Performance & Bundle Size:** `Sigma.js v3` achieved **60.0–60.5 fps** mean pan/zoom and **59.8–59.9 fps** mean drag (exceeding the $\ge 55$ fps gate) in both Dark (`#0a0a0a`) and Paper-Light (`#fafafa`) themes with zero WebGL shader errors, while reducing the graph engine bundle footprint from `2,482.6 kB` (`592.6 kB` gzip) to `284.2 kB` (`57.1 kB` gzip).
- **Maintenance Trade-Off:** Because Sigma.js is purely a renderer, custom GLSL programs (`SquareShellProgram`, `DashedEdgeProgram`), 2D hull rendering, and non-force layouts (hierarchical/concentric/radial) live in Studio's `src/graph/` module rather than an all-in-one graph library.
