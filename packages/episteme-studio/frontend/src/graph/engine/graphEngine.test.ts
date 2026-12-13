import { describe, it } from "node:test";
import assert from "node:assert/strict";
import MultiGraph from "graphology";
import {
  computeConvexHull,
  expandHullPolygon,
  flattenOnLight,
  hexToRgba,
  parseRgba,
  refreshPalette,
} from "./graphVisuals.ts";
import { computeFourLayerColors, mutedNode, softMutedNode } from "./nodeReducers.ts";
import { computeParallelEdgeLayout, EDGE_CURVATURE_STEP, layOutParallelEdges } from "./parallelEdges.ts";
import { buildTBoxScope, BUNDLE_ABOVE } from "./tboxScope.ts";
import { serializeGraphToSvg } from "../exportUtils.ts";
import type { SchemaConfig } from "../../api/types.ts";

describe("graphVisuals color math & Light-mode pre-blending", () => {
  it("hexToRgba parses 3-, 4-, 6-, and 8-digit hex codes", () => {
    assert.equal(hexToRgba("#fff", 0.5), "rgba(255, 255, 255, 0.5)");
    assert.equal(hexToRgba("#f008"), "rgba(255, 0, 0, 0.533)");
    assert.equal(hexToRgba("#10b981", 0.25), "rgba(16, 185, 129, 0.25)");
    assert.equal(hexToRgba("#b0781499"), "rgba(176, 120, 20, 0.6)");
  });

  it("parseRgba handles compressed hex and rgb/rgba strings", () => {
    assert.deepEqual(parseRgba("#abc"), { r: 170, g: 187, b: 204, a: 1 });
    assert.deepEqual(parseRgba("rgba(14, 165, 233, 0.4)"), { r: 14, g: 165, b: 233, a: 0.4 });
    assert.deepEqual(parseRgba("rgb(250, 250, 250)"), { r: 250, g: 250, b: 250, a: 1 });
  });

  it("flattenOnLight pre-blends translucent colors against --e-ground-rgb", () => {
    // 50% black on #fafafa (250,250,250) => round(0 * 0.5 + 250 * 0.5) = 125
    assert.equal(flattenOnLight("rgba(0, 0, 0, 0.5)", true, [250, 250, 250]), "rgb(125, 125, 125)");
    // Dark mode preserves alpha
    assert.equal(flattenOnLight("rgba(0, 0, 0, 0.5)", false, [10, 10, 10]), "rgba(0, 0, 0, 0.5)");
  });
});

describe("4-layer node color mixing & 5-state reducer", () => {
  it("mixes 4 concentric layers and soft-mutes at 0.78", () => {
    const pal = refreshPalette(true);
    const layers = computeFourLayerColors("#2563eb", pal, "#10b981");
    assert.equal(layers.ringColor, "#10b981");
    assert.ok(layers.color.startsWith("rgb"));
    assert.ok(layers.shellColor.startsWith("rgb"));
    assert.ok(layers.borderColor.startsWith("rgb"));

    const muted = mutedNode(10, pal);
    assert.equal(muted.size, 5.2);
    assert.equal(muted.label, "");
    assert.equal(muted.zIndex, 0);

    const soft = softMutedNode(10, layers, pal, 0.78);
    assert.ok(soft.size > muted.size && soft.size < 10);
    assert.equal(soft.borderColor, "rgba(0,0,0,0)");
  });
});

describe("layOutParallelEdges & inverse folding", () => {
  it("assigns 0.18 curvature steps with opposite sign on reverse edges and folds inverse alsoLabels", () => {
    const layout = computeParallelEdgeLayout([
      { id: "e1", source: "A", target: "B", type: "SUPPORTS", label: "SUPPORTS" },
      { id: "e2", source: "B", target: "A", type: "CAUSES", label: "CAUSES" },
      { id: "e3", source: "B", target: "A", type: "INFERRED_SUPPORT", label: "INFERRED", inferred: true },
      { id: "e4", source: "C", target: "C", type: "SELF_REF", label: "SELF_REF" },
    ]);

    const e1 = layout.get("e1")!;
    const e2 = layout.get("e2")!;
    const e3 = layout.get("e3")!;
    const e4 = layout.get("e4")!;

    assert.equal(e3.hidden, true);
    assert.deepEqual(e1.alsoLabels, ["INFERRED"]);
    assert.equal(Math.abs(e1.curvature), EDGE_CURVATURE_STEP / 2);
    assert.equal(Math.abs(e2.curvature), EDGE_CURVATURE_STEP / 2);
    // Same signed curvature on opposite directions (A->B and B->A) bows on opposite sides
    assert.equal(e1.curvature, -0.09);
    assert.equal(e2.curvature, -0.09);
    assert.equal(e4.curvature, 1);
  });

  it("mutates MultiGraph attributes in-place via layOutParallelEdges", () => {
    const g = new MultiGraph({ multi: true });
    g.addNode("A", { x: 0, y: 0 });
    g.addNode("B", { x: 10, y: 0 });
    g.addEdgeWithKey("e1", "A", "B", { type: "SUPPORTS", dashed: false });
    g.addEdgeWithKey("e2", "A", "B", { type: "OPEN", dashed: true });

    layOutParallelEdges(g);
    assert.equal(g.getEdgeAttribute("e1", "type"), "curved");
    assert.equal(g.getEdgeAttribute("e2", "type"), "dashedCurved");
  });
});

describe("convex hull polygon geometry", () => {
  it("computes counter-clockwise convex hull and expands outward", () => {
    const pts = [
      { x: 0, y: 0 },
      { x: 10, y: 0 },
      { x: 5, y: 4 }, // interior point
      { x: 10, y: 10 },
      { x: 0, y: 10 },
    ];
    const hull = computeConvexHull(pts);
    assert.equal(hull.length, 4);
    const expanded = expandHullPolygon(hull, 10);
    assert.equal(expanded.length, 4);
    assert.ok(expanded[0].x < 0 && expanded[0].y < 0);
  });
});

describe("TBox schemaScope, subClassOf depth sizing & relation bundling", () => {
  it("computes depth sizes, bundles > 3 relations, and tracks unscoped classes", () => {
    const schema: SchemaConfig = {
      version: "1.0.0",
      node_types: ["Root", "Child", "GrandChild", "Extra"],
      relation_types: ["REL_1", "REL_2", "REL_3", "REL_4"],
      node_definitions: {},
      relation_definitions: {},
      component_types: [],
      argument_relation_types: [],
      component_definitions: {},
      argument_relation_definitions: {},
      relation_polarities: { REL_1: 1, REL_2: 1, REL_3: 0, REL_4: -1 },
      component_partitions: { Root: "B", Child: "A", GrandChild: "A", Extra: "B" },
    };

    const hints = {
      subClassOf: { Child: "Root", GrandChild: "Child", Extra: "Root" },
      relationEndpoints: {
        REL_1: { domain: ["Root"], range: ["Child"] },
        REL_2: { domain: ["Root"], range: ["Child"] },
        REL_3: { domain: ["Root"], range: ["Child"] },
        REL_4: { domain: ["Root"], range: ["Child"] },
      },
    };

    const full = buildTBoxScope(schema, 60, null, hints);
    const rootNode = full.nodes.find((n) => n.id === "Root")!;
    const grandNode = full.nodes.find((n) => n.id === "GrandChild")!;
    assert.equal(rootNode.depth, 0);
    assert.equal(rootNode.size, 13);
    assert.equal(grandNode.depth, 2);
    assert.equal(grandNode.size, 9);

    const bundled = full.edges.find((e) => e.id.startsWith("tbox-bundle-"));
    assert.ok(bundled, "Expected > BUNDLE_ABOVE relations to bundle");
    assert.equal(bundled.bundledCount, BUNDLE_ABOVE + 1);
    assert.equal(bundled.label, "4 relations");

    const scoped = buildTBoxScope(schema, 2, null, hints);
    assert.equal(scoped.nodes.length, 2);
    assert.equal(scoped.unscopedClasses, 2);
  });
});

describe("Vector SVG export serialization", () => {
  it("serializes 4-layer circle/square nodes and curved/dashed edges to valid SVG", () => {
    const g = new MultiGraph({ multi: true });
    g.addNode("n1", {
      x: -100,
      y: 0,
      size: 8,
      type: "shell",
      color: "#2563eb",
      shellColor: "#1e293b",
      borderColor: "#64748b",
      ringColor: "#10b981",
      label: "Alpha",
    });
    g.addNode("n2", {
      x: 100,
      y: 50,
      size: 7,
      type: "square",
      color: "#059669",
      shellColor: "#064e3b",
      borderColor: "#64748b",
      ringColor: "rgba(0,0,0,0)",
      label: "Beta",
    });
    g.addEdgeWithKey("e1", "n1", "n2", {
      color: "#ef4444",
      size: 2,
      curvature: 0.18,
      dashed: true,
      dashLength: 5,
      dashGap: 4,
    });

    const svg = serializeGraphToSvg(g, { width: 800, height: 600, isDark: true });
    assert.ok(svg.startsWith('<?xml version="1.0" encoding="UTF-8"?>'));
    assert.ok(svg.includes("<svg "));
    assert.ok(svg.includes("<circle "));
    assert.ok(svg.includes("<rect "));
    assert.ok(svg.includes('stroke-dasharray="5,4"'));
    assert.ok(svg.includes("Alpha"));
    assert.ok(svg.includes("</svg>"));
  });
});
