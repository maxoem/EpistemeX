/**
 * Shared Sigma.js v3 TBox Ontology Schema Graph (`/ontology`):
 * - `subClassOf` depth sizing: `max(6, 13 - 2 * depth)`
 * - `BUNDLE_ABOVE = 3` relation bundling ("N relations")
 * - `schemaScope` anti-hairball budgets `[30, 60, 120, 240]`
 * - `bringIntoView` via `syncGraph` + `focusNode`
 */

import React, { useEffect, useMemo, useRef, useState } from "react";
import MultiGraph from "graphology";
import Sigma from "sigma";
import type { EdgeDisplayData, NodeDisplayData } from "sigma/types";
import type { SchemaConfig } from "../api/types";
import { useThemeStore } from "../store/themeStore";
import { resolveEntityColor } from "../palette";
import {
  attachDrag,
  buildSigmaOptions,
  computeFourLayerColors,
  drawLast,
  focusNode,
  hoveredNode,
  killSigmaAndReleaseCanvases,
  mutedNode,
  neighborNodeState,
  NODE_TYPE_SHELL,
  NODE_TYPE_SQUARE,
  selectedNodeState,
  softMutedNode,
  syncGraph,
  syncOverlayCanvas,
} from "./engine/graphCanvas";
import { drawWorldGrid, lerpColor, refreshPalette } from "./engine/graphVisuals";
import { assignDagreLayout } from "./engine/layouts";
import {
  buildTBoxScope,
  DISJOINT_EDGE_SIZE,
  RELATION_EDGE_SIZE,
  RULE_EDGE_SIZE,
  SCHEMA_SCOPE_BUDGETS,
  SUBCLASS_EDGE_SIZE,
} from "./engine/tboxScope";

export { buildTBoxScope, BUNDLE_ABOVE, SCHEMA_SCOPE_BUDGETS } from "./engine/tboxScope";

export interface OntologySchemaGraphProps {
  schema: SchemaConfig | null;
  selectedClassId?: string | null;
  onSelectClass?: (classId: string | null) => void;
  focusRequest?: { id: string; seq: number } | null;
}

export const OntologySchemaGraph: React.FC<OntologySchemaGraphProps> = ({
  schema,
  selectedClassId = null,
  onSelectClass,
  focusRequest = null,
}) => {
  const { theme } = useThemeStore();
  const isDark = theme !== "light";
  const [scopeBudget, setScopeBudget] = useState<number>(60);

  const containerRef = useRef<HTMLDivElement>(null);
  const gridCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const sigmaRef = useRef<Sigma | null>(null);
  const graphRef = useRef<MultiGraph>(new MultiGraph({ multi: true, allowSelfLoops: true }));
  const hoveredRef = useRef<string | null>(null);
  const selectedRef = useRef<string | null>(selectedClassId);
  const onSelectClassRef = useRef(onSelectClass);
  const paletteRef = useRef(refreshPalette(isDark));

  selectedRef.current = selectedClassId;
  onSelectClassRef.current = onSelectClass;

  const baseTbox = useMemo(
    () => buildTBoxScope(schema, scopeBudget, null),
    [schema, scopeBudget],
  );

  const tbox = useMemo(() => {
    if (baseTbox.unscopedClasses === 0 || !selectedClassId) {
      return baseTbox;
    }
    return buildTBoxScope(schema, scopeBudget, selectedClassId);
  }, [baseTbox, schema, scopeBudget, selectedClassId]);

  // Mount Sigma instance once
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const gridCanvas = document.createElement("canvas");
    gridCanvas.style.cssText =
      "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:0;";
    container.appendChild(gridCanvas);
    gridCanvasRef.current = gridCanvas;

    const palette = refreshPalette(isDark);
    paletteRef.current = palette;

    const sigma = new Sigma(graphRef.current, container, {
      ...buildSigmaOptions({
        palette,
        minEdgeThickness: 2,
        renderEdgeLabels: true,
        defaultEdgeType: "line",
      }),
      nodeReducer: (node, data) => {
        const res = { ...data } as NodeDisplayData & {
          baseSize?: number;
          typeColor?: string;
          baseLabel?: string;
          shellColor?: string;
          borderColor?: string;
          ringColor?: string;
        };
        const pal = paletteRef.current;
        const baseSize = Number(res.baseSize ?? res.size ?? 8);
        const typeColor = String(res.typeColor || res.color || "#6366f1");
        const baseLabel = String(res.baseLabel ?? res.label ?? node);
        const hov = hoveredRef.current;
        const sel = selectedRef.current;

        if (hov === node) {
          return { ...res, ...hoveredNode(baseSize, typeColor, baseLabel, pal) };
        }
        if (sel === node) {
          return { ...res, ...selectedNodeState(baseSize, typeColor, baseLabel, pal) };
        }

        const active = hov || sel;
        if (active && graphRef.current.hasNode(active)) {
          if (graphRef.current.areNeighbors(active, node)) {
            return { ...res, ...neighborNodeState(baseSize, 1), label: baseLabel };
          }
          if (hov && !sel) {
            return {
              ...res,
              ...softMutedNode(
                baseSize,
                {
                  color: res.color,
                  shellColor: res.shellColor || res.color,
                  borderColor: res.borderColor || pal.nodeBorder,
                  ringColor: res.ringColor || "rgba(0,0,0,0)",
                },
                pal,
              ),
            };
          }
          return { ...res, ...mutedNode(baseSize, pal) };
        }
        return res;
      },
      edgeReducer: (edge, data) => {
        const res = { ...data } as EdgeDisplayData & { baseType?: string };
        const pal = paletteRef.current;
        const baseType = String(res.baseType || res.type || "line");
        res.type = baseType;
        const active = hoveredRef.current || selectedRef.current;
        if (active) {
          const [s, t] = graphRef.current.extremities(edge);
          if (s === active || t === active) {
            res.type = drawLast(baseType);
            res.color = pal.edgeFocus;
            res.zIndex = 4;
            return res;
          }
          res.color = pal.edgeSchemaDim;
          res.zIndex = 0;
        }
        return res;
      },
    });

    sigmaRef.current = sigma;

    const detachDrag = attachDrag(sigma, graphRef.current);
    const onAfterRender = () => {
      const c = containerRef.current;
      const gCanvas = gridCanvasRef.current;
      if (!c || !gCanvas) return;
      const w = c.clientWidth;
      const h = c.clientHeight;
      const ctx = syncOverlayCanvas(gCanvas, w, h);
      if (ctx) {
        drawWorldGrid(ctx, w, h, (pt) => sigma.graphToViewport(pt), paletteRef.current.inkRgb);
      }
    };

    sigma.on("afterRender", onAfterRender);
    sigma.on("enterNode", ({ node }) => {
      hoveredRef.current = node;
      sigma.refresh();
    });
    sigma.on("leaveNode", () => {
      hoveredRef.current = null;
      sigma.refresh();
    });
    sigma.on("clickNode", ({ node }) => {
      onSelectClassRef.current?.(node);
      focusNode(sigma, node, 0.35);
    });
    sigma.on("clickStage", () => {
      onSelectClassRef.current?.(null);
    });

    return () => {
      detachDrag();
      killSigmaAndReleaseCanvases(sigma, container);
      sigmaRef.current = null;
      gridCanvasRef.current = null;
      gridCanvas.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Update palette on theme change
  useEffect(() => {
    paletteRef.current = refreshPalette(isDark);
    sigmaRef.current?.refresh();
  }, [isDark]);

  // Sync TBox graph in-place (`syncGraph`) & apply hierarchical dagre layout
  useEffect(() => {
    const graph = graphRef.current;
    const sigma = sigmaRef.current;
    if (!sigma) return;
    const pal = paletteRef.current;

    const syncNodes = tbox.nodes.map((n) => {
      const typeColor = resolveEntityColor(n.id);
      const four = computeFourLayerColors(
        typeColor,
        pal,
        n.partition === "B" ? pal.ok : n.partition === "A" ? pal.warn : "rgba(0,0,0,0)",
      );
      return {
        id: n.id,
        attributes: {
          label: n.label,
          baseLabel: n.label,
          size: n.size,
          baseSize: n.size,
          type: n.partition === "B" ? NODE_TYPE_SQUARE : NODE_TYPE_SHELL,
          typeColor,
          color: four.color,
          shellColor: four.shellColor,
          borderColor: lerpColor(four.borderColor, typeColor, 0.25),
          ringColor: four.ringColor,
          zIndex: 1,
        },
      };
    });

    const syncEdges = tbox.edges.map((e) => {
      const isCurved = Math.abs(e.curvature) > 1e-4;
      const isDashed = e.kind === "disjoint" || e.kind === "rule";
      const baseType = isDashed
        ? isCurved
          ? "dashedCurved"
          : "dashed"
        : isCurved
          ? "curved"
          : "line";
      const color =
        e.kind === "subclass"
          ? pal.edgeSubclass
          : e.kind === "disjoint"
            ? pal.edgeDisjoint
            : e.kind === "rule"
              ? pal.edgeRule
              : pal.edgeRelation;
      const size =
        e.kind === "subclass"
          ? SUBCLASS_EDGE_SIZE
          : e.kind === "disjoint"
            ? DISJOINT_EDGE_SIZE
            : e.kind === "rule"
              ? RULE_EDGE_SIZE
              : RELATION_EDGE_SIZE;
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        attributes: {
          label: e.label,
          type: baseType,
          baseType,
          size,
          color,
          curvature: e.curvature,
          dashed: isDashed,
          dashLength: 5,
          dashGap: 4,
          zIndex: 1,
        },
      };
    });

    syncGraph(graph, syncNodes, syncEdges);
    assignDagreLayout(graph, { rankdir: "TB", nodesep: 42, ranksep: 72 });
    sigma.refresh();
    const sel = selectedRef.current;
    if (sel && graph.hasNode(sel)) {
      requestAnimationFrame(() => {
        if (sigmaRef.current === sigma && graphRef.current.hasNode(sel)) {
          focusNode(sigma, sel, 0.35);
        }
      });
    } else {
      sigma.getCamera().animatedReset({ duration: 250 });
    }
  }, [tbox]);

  // Bring selected class into view from table/inspector, or reset frame on deselect
  useEffect(() => {
    const sigma = sigmaRef.current;
    if (!sigma) return;
    sigma.refresh();
    if (!selectedClassId) {
      sigma.getCamera().animatedReset({ duration: 250 });
      return;
    }
    if (graphRef.current.hasNode(selectedClassId)) {
      requestAnimationFrame(() => {
        if (sigmaRef.current === sigma && graphRef.current.hasNode(selectedClassId)) {
          focusNode(sigma, selectedClassId, 0.35);
        }
      });
    }
  }, [selectedClassId]);

  // Explicit focus request from Contextual Inspector ("Focus in TBox Graph")
  useEffect(() => {
    const sigma = sigmaRef.current;
    if (!sigma || !focusRequest?.id) return;
    if (graphRef.current.hasNode(focusRequest.id)) {
      requestAnimationFrame(() => {
        if (sigmaRef.current === sigma && graphRef.current.hasNode(focusRequest.id)) {
          focusNode(sigma, focusRequest.id, 0.35);
        }
      });
    }
  }, [focusRequest]);

  return (
    <div className="flex flex-col h-full bg-app-surface border border-app-border rounded-lg overflow-hidden relative">
      {/* Compact TBox Scope Bar */}
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-app-border bg-app-rail text-fine">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-app-heading">TBox Ontology Schema</span>
          <span className="font-mono text-app-muted u-num">
            {tbox.nodes.length}/{tbox.totalClasses} classes · {tbox.edges.length} edges
          </span>
          {tbox.unscopedRelations > 0 && (
            <span className="font-mono text-amber-500 u-num">
              ({tbox.unscopedRelations} unscoped)
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          <span className="text-app-muted mr-1">Scope:</span>
          {SCHEMA_SCOPE_BUDGETS.map((budget) => (
            <button
              key={budget}
              type="button"
              onClick={() => setScopeBudget(budget)}
              className={`px-1.5 py-0.5 rounded font-mono text-fine cursor-pointer ${
                scopeBudget === budget
                  ? "bg-app-subtle text-app-heading border border-app-border"
                  : "text-app-muted hover:text-app-heading"
              }`}
            >
              {budget}
            </button>
          ))}
        </div>
      </div>

      <div ref={containerRef} className="flex-1 w-full h-full relative min-h-[420px]" />
    </div>
  );
};
