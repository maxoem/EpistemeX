/**
 * Publication-ready graph export utilities:
 * - Crisp vector SVG synthesis from `graphology` layout coordinates + active styles
 * - High-DPI composited PNG export from Sigma WebGL + 2D overlay canvases
 * - GEXF, GraphML, and JSON topology exports
 */

import type MultiGraph from "graphology";
import type Sigma from "sigma";
import type { GraphView } from "../api/types";

function escapeXml(unsafe: unknown): string {
  if (unsafe === null || unsafe === undefined) return "";
  return String(unsafe)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

export function exportGraphToJson(graphData: GraphView, runId?: string | null): void {
  const dataStr = JSON.stringify(graphData, null, 2);
  const blob = new Blob([dataStr], { type: "application/json" });
  downloadBlob(blob, `graph-snapshot-${runId || "active"}-${Date.now()}.json`);
}

export function exportGraphToGraphML(graphData: GraphView, runId?: string | null): void {
  const { nodes = [], edges = [] } = graphData;

  const xmlLines: string[] = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<graphml xmlns="http://graphml.graphdrawing.org/xmlns"',
    '         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
    '         xsi:schemaLocation="http://graphml.graphdrawing.org/xmlns http://graphml.graphdrawing.org/xmlns/1.0/graphml.xsd">',
    '  <key id="label" for="node" attr.name="label" attr.type="string"/>',
    '  <key id="layer" for="node" attr.name="layer" attr.type="int"/>',
    '  <key id="type" for="node" attr.name="type" attr.type="string"/>',
    '  <key id="plausibility" for="node" attr.name="plausibility" attr.type="float"/>',
    '  <key id="confidence" for="node" attr.name="confidence" attr.type="float"/>',
    '  <key id="edge_type" for="edge" attr.name="type" attr.type="string"/>',
    '  <key id="polarity" for="edge" attr.name="polarity" attr.type="int"/>',
    '  <key id="weight" for="edge" attr.name="weight" attr.type="float"/>',
    '  <graph id="G" edgedefault="directed">',
  ];

  nodes.forEach((n) => {
    xmlLines.push(`    <node id="${escapeXml(n.id)}">`);
    xmlLines.push(`      <data key="label">${escapeXml(n.label)}</data>`);
    xmlLines.push(`      <data key="layer">${n.layer ?? 2}</data>`);
    xmlLines.push(`      <data key="type">${escapeXml(n.type)}</data>`);
    if (n.plausibility !== undefined && n.plausibility !== null) {
      xmlLines.push(`      <data key="plausibility">${n.plausibility}</data>`);
    }
    if (n.confidence !== undefined && n.confidence !== null) {
      xmlLines.push(`      <data key="confidence">${n.confidence}</data>`);
    }
    xmlLines.push("    </node>");
  });

  edges.forEach((e) => {
    xmlLines.push(`    <edge id="${escapeXml(e.id)}" source="${escapeXml(e.source)}" target="${escapeXml(e.target)}">`);
    xmlLines.push(`      <data key="edge_type">${escapeXml(e.type)}</data>`);
    if (e.polarity !== undefined && e.polarity !== null) {
      xmlLines.push(`      <data key="polarity">${e.polarity}</data>`);
    }
    if (e.weight !== undefined && e.weight !== null) {
      xmlLines.push(`      <data key="weight">${e.weight}</data>`);
    }
    xmlLines.push("    </edge>");
  });

  xmlLines.push("  </graph>");
  xmlLines.push("</graphml>");

  const blob = new Blob([xmlLines.join("\n")], { type: "application/xml" });
  downloadBlob(blob, `graph-topology-${runId || "active"}-${Date.now()}.graphml`);
}

export function exportGraphToGexf(graphData: GraphView, runId?: string | null): void {
  const { nodes = [], edges = [] } = graphData;

  const xmlLines: string[] = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<gexf xmlns="http://www.gexf.net/1.2draft" version="1.2">',
    `  <meta lastmodifieddate="${new Date().toISOString().slice(0, 10)}">`,
    "    <creator>Episteme Studio (Epistemic Graph Analysis)</creator>",
    "    <description>Research Theory Graph Export</description>",
    "  </meta>",
    '  <graph defaultedgetype="directed" mode="static">',
    '    <attributes class="node">',
    '      <attribute id="0" title="layer" type="integer"/>',
    '      <attribute id="1" title="type" type="string"/>',
    '      <attribute id="2" title="confidence" type="float"/>',
    "    </attributes>",
    '    <attributes class="edge">',
    '      <attribute id="0" title="type" type="string"/>',
    '      <attribute id="1" title="polarity" type="integer"/>',
    '      <attribute id="2" title="weight" type="float"/>',
    "    </attributes>",
    "    <nodes>",
  ];

  nodes.forEach((n) => {
    xmlLines.push(`      <node id="${escapeXml(n.id)}" label="${escapeXml(n.label)}">`);
    xmlLines.push("        <attvalues>");
    xmlLines.push(`          <attvalue for="0" value="${n.layer ?? 2}"/>`);
    xmlLines.push(`          <attvalue for="1" value="${escapeXml(n.type)}"/>`);
    if (n.confidence !== undefined && n.confidence !== null) {
      xmlLines.push(`          <attvalue for="2" value="${n.confidence}"/>`);
    }
    xmlLines.push("        </attvalues>");
    xmlLines.push("      </node>");
  });

  xmlLines.push("    </nodes>");
  xmlLines.push("    <edges>");

  edges.forEach((e) => {
    xmlLines.push(`      <edge id="${escapeXml(e.id)}" source="${escapeXml(e.source)}" target="${escapeXml(e.target)}">`);
    xmlLines.push("        <attvalues>");
    xmlLines.push(`          <attvalue for="0" value="${escapeXml(e.type)}"/>`);
    if (e.polarity !== undefined && e.polarity !== null) {
      xmlLines.push(`          <attvalue for="1" value="${e.polarity}"/>`);
    }
    if (e.weight !== undefined && e.weight !== null) {
      xmlLines.push(`          <attvalue for="2" value="${e.weight}"/>`);
    }
    xmlLines.push("        </attvalues>");
    xmlLines.push("      </edge>");
  });

  xmlLines.push("    </edges>");
  xmlLines.push("  </graph>");
  xmlLines.push("</gexf>");

  const blob = new Blob([xmlLines.join("\n")], { type: "application/xml" });
  downloadBlob(blob, `graph-topology-${runId || "active"}-${Date.now()}.gexf`);
}

export interface SvgExportOptions {
  width?: number;
  height?: number;
  isDark?: boolean;
  includeLabels?: boolean;
}

/**
 * Synthesize a clean, publication-ready vector SVG directly from `graphology`
 * coordinates, 4-layer node rings, straight/curved/dashed edges, and label pills.
 */
export function serializeGraphToSvg(
  graph: MultiGraph,
  options: SvgExportOptions = {},
): string {
  const width = options.width ?? 1400;
  const height = options.height ?? 900;
  const isDark = options.isDark ?? true;
  const includeLabels = options.includeLabels ?? true;
  const pad = 48;

  const bg = isDark ? "#0a0a0a" : "#fafafa";
  const textColor = isDark ? "#ededed" : "#171717";
  const pillBg = isDark ? "rgba(12,12,12,0.9)" : "rgba(255,255,255,0.92)";
  const pillStroke = isDark ? "rgba(255,255,255,0.16)" : "rgba(23,23,23,0.18)";

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  graph.forEachNode((_, attrs) => {
    const x = Number(attrs.x ?? 0);
    const y = Number(attrs.y ?? 0);
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  });

  if (!Number.isFinite(minX)) {
    minX = -100;
    maxX = 100;
    minY = -100;
    maxY = 100;
  }

  const spanX = Math.max(1e-6, maxX - minX);
  const spanY = Math.max(1e-6, maxY - minY);
  const scale = Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY);
  const offsetX = (width - spanX * scale) / 2 - minX * scale;
  const offsetY = (height - spanY * scale) / 2 + maxY * scale;

  const project = (x: number, y: number) => ({
    sx: Number((x * scale + offsetX).toFixed(2)),
    sy: Number((-y * scale + offsetY).toFixed(2)),
  });

  const lines: string[] = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
    `  <rect width="${width}" height="${height}" fill="${bg}"/>`,
    '  <g id="edges" fill="none">',
  ];

  graph.forEachEdge((_key, attrs, source, target) => {
    if (attrs.hidden) return;
    const sAttr = graph.getNodeAttributes(source);
    const tAttr = graph.getNodeAttributes(target);
    const p1 = project(Number(sAttr.x ?? 0), Number(sAttr.y ?? 0));
    const p2 = project(Number(tAttr.x ?? 0), Number(tAttr.y ?? 0));
    const color = escapeXml(attrs.color || (isDark ? "#525252" : "#737373"));
    const strokeWidth = Number(attrs.size ?? 1.2).toFixed(2);
    const curvature = Number(attrs.curvature ?? 0);
    const dashAttr = attrs.dashed
      ? ` stroke-dasharray="${Number(attrs.dashLength ?? 5)},${Number(attrs.dashGap ?? 4)}"`
      : "";

    if (Math.abs(curvature) > 1e-4) {
      const mx = (p1.sx + p2.sx) / 2;
      const my = (p1.sy + p2.sy) / 2;
      const dx = p2.sx - p1.sx;
      const dy = p2.sy - p1.sy;
      const cx = Number((mx - dy * curvature).toFixed(2));
      const cy = Number((my + dx * curvature).toFixed(2));
      lines.push(
        `    <path d="M ${p1.sx} ${p1.sy} Q ${cx} ${cy} ${p2.sx} ${p2.sy}" stroke="${color}" stroke-width="${strokeWidth}"${dashAttr}/>`,
      );
    } else {
      lines.push(
        `    <line x1="${p1.sx}" y1="${p1.sy}" x2="${p2.sx}" y2="${p2.sy}" stroke="${color}" stroke-width="${strokeWidth}"${dashAttr}/>`,
      );
    }
  });

  lines.push("  </g>");
  lines.push('  <g id="nodes">');

  graph.forEachNode((id, attrs) => {
    const { sx, sy } = project(Number(attrs.x ?? 0), Number(attrs.y ?? 0));
    const r = Math.max(3, Number(attrs.size ?? 6));
    const ringColor = escapeXml(attrs.ringColor || "none");
    const borderColor = escapeXml(attrs.borderColor || "#737373");
    const shellColor = escapeXml(attrs.shellColor || attrs.color || "#262626");
    const coreColor = escapeXml(attrs.color || "#525252");
    const isSquare = attrs.type === "square";

    if (isSquare) {
      const s0 = r * 1.8;
      const s1 = s0 * 0.9;
      const s2 = s0 * 0.83;
      const s3 = s0 * 0.53;
      if (ringColor !== "none" && ringColor !== "rgba(0,0,0,0)") {
        lines.push(`    <rect x="${(sx - s0 / 2).toFixed(2)}" y="${(sy - s0 / 2).toFixed(2)}" width="${s0.toFixed(2)}" height="${s0.toFixed(2)}" fill="${ringColor}"/>`);
      }
      lines.push(`    <rect x="${(sx - s1 / 2).toFixed(2)}" y="${(sy - s1 / 2).toFixed(2)}" width="${s1.toFixed(2)}" height="${s1.toFixed(2)}" fill="${borderColor}"/>`);
      lines.push(`    <rect x="${(sx - s2 / 2).toFixed(2)}" y="${(sy - s2 / 2).toFixed(2)}" width="${s2.toFixed(2)}" height="${s2.toFixed(2)}" fill="${shellColor}"/>`);
      lines.push(`    <rect x="${(sx - s3 / 2).toFixed(2)}" y="${(sy - s3 / 2).toFixed(2)}" width="${s3.toFixed(2)}" height="${s3.toFixed(2)}" fill="${coreColor}"/>`);
    } else {
      if (ringColor !== "none" && ringColor !== "rgba(0,0,0,0)") {
        lines.push(`    <circle cx="${sx}" cy="${sy}" r="${r.toFixed(2)}" fill="${ringColor}"/>`);
      }
      lines.push(`    <circle cx="${sx}" cy="${sy}" r="${(r * 0.9).toFixed(2)}" fill="${borderColor}"/>`);
      lines.push(`    <circle cx="${sx}" cy="${sy}" r="${(r * 0.83).toFixed(2)}" fill="${shellColor}"/>`);
      lines.push(`    <circle cx="${sx}" cy="${sy}" r="${(r * 0.53).toFixed(2)}" fill="${coreColor}"/>`);
    }

    if (includeLabels && attrs.label && graph.order <= 400) {
      const label = escapeXml(String(attrs.label || id));
      const lx = Number((sx + Math.max(r * 0.7, 10)).toFixed(2));
      const ly = Number((sy - Math.max(r * 0.9, 8) - 8).toFixed(2));
      const estW = Math.max(24, label.length * 6.2 + 14);
      lines.push(
        `    <rect x="${lx}" y="${ly}" width="${estW.toFixed(1)}" height="17" rx="4" fill="${pillBg}" stroke="${pillStroke}" stroke-width="1"/>`,
      );
      lines.push(
        `    <text x="${(lx + 7).toFixed(1)}" y="${(ly + 11.5).toFixed(1)}" font-family="Geist, Inter, sans-serif" font-size="11" font-weight="500" fill="${textColor}">${label}</text>`,
      );
    }
  });

  lines.push("  </g>");
  lines.push("</svg>");
  return lines.join("\n");
}

/**
 * Export active Sigma graph as vector SVG or high-DPI composited PNG.
 */
export async function exportGraphImage(
  graph: MultiGraph | null,
  sigma: Sigma | null,
  containerEl: HTMLElement | null,
  format: "png" | "svg",
  runId?: string | null,
  isDark = true,
): Promise<void> {
  const filename = `graph-render-${runId || "active"}-${Date.now()}.${format}`;

  if (format === "svg") {
    if (!graph) {
      throw new Error("No active graphology instance available for SVG export.");
    }
    const width = containerEl?.clientWidth || 1400;
    const height = containerEl?.clientHeight || 900;
    const svgText = serializeGraphToSvg(graph, { width, height, isDark });
    const blob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
    downloadBlob(blob, filename);
    return;
  }

  // High-DPI PNG export: composite all canvases in container (grid, WebGL layers, hulls, labels)
  if (!containerEl) {
    throw new Error("Unable to locate graph container for PNG export.");
  }

  sigma?.refresh();
  const canvases = Array.from(containerEl.querySelectorAll("canvas"));
  if (canvases.length === 0) {
    throw new Error("No canvas layers found to export.");
  }

  const dpr = Math.max(2, window.devicePixelRatio || 1);
  const width = containerEl.clientWidth || canvases[0].width;
  const height = containerEl.clientHeight || canvases[0].height;

  const out = document.createElement("canvas");
  out.width = Math.round(width * dpr);
  out.height = Math.round(height * dpr);
  const ctx = out.getContext("2d");
  if (!ctx) {
    throw new Error("Unable to acquire 2D compositing context.");
  }

  ctx.fillStyle = isDark ? "#0a0a0a" : "#fafafa";
  ctx.fillRect(0, 0, out.width, out.height);

  for (const canvas of canvases) {
    if (canvas.width === 0 || canvas.height === 0) continue;
    ctx.drawImage(canvas, 0, 0, out.width, out.height);
  }

  const dataUrl = out.toDataURL("image/png", 1.0);
  downloadDataUrl(dataUrl, filename);
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function downloadDataUrl(dataUrl: string, filename: string): void {
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}
