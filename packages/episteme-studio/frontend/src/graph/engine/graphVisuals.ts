/**
 * 2D canvas visuals, CSS-token palette reader, Light-mode pre-blending,
 * quiet label pills, world coordinate grid, and convex hull overlay.
 */

import type { Settings } from "sigma/settings";
import type { NodeDisplayData } from "sigma/types";

export const CANVAS_LABEL_SIZE = 11;
export const CANVAS_LABEL_FONT = '"Geist Variable", "Geist", "Inter", sans-serif';
export const GRID_BASE_WORLD = 24;
export const GRID_FADE_IN_PX = 13;
export const GRID_FULL_PX = 52;
export const GRID_MAX_LEVEL_PX = 480;

export interface RgbaColor {
  r: number;
  g: number;
  b: number;
  a: number;
}

export interface GraphPalette {
  isDark: boolean;
  groundRgb: [number, number, number];
  inkRgb: [number, number, number];
  nodeShell: string;
  nodeCore: string;
  nodeBorder: string;
  nodeMuted: string;
  pillBg: string;
  pillBgHover: string;
  pillInvert: string;
  halo: string;
  lineStrong: string;
  shadow: string;
  text: string;
  textMuted: string;
  edge: string;
  edgeInferred: string;
  edgeDim: string;
  edgeFocus: string;
  edgeDerived: string;
  edgeDerivedDim: string;
  edgeDerivedFocus: string;
  edgeContest: string;
  edgeContestFocus: string;
  edgeSupport: string;
  edgeSubclass: string;
  edgeSubclassFocus: string;
  edgeRelation: string;
  edgeRelationFocus: string;
  edgeDisjoint: string;
  edgeDisjointFocus: string;
  edgeRule: string;
  edgeRuleFocus: string;
  edgeSchemaDim: string;
  ok: string;
  warn: string;
  contest: string;
  danger: string;
}

/**
 * Parse 3-, 4-, 6-, or 8-digit hex string into an `rgba(...)` CSS string.
 */
export function hexToRgba(hex: string, alpha?: number): string {
  const clean = hex.trim().replace(/^#/, "");
  let r = 0;
  let g = 0;
  let b = 0;
  let a = 1;

  if (clean.length === 3 || clean.length === 4) {
    r = parseInt(clean[0] + clean[0], 16);
    g = parseInt(clean[1] + clean[1], 16);
    b = parseInt(clean[2] + clean[2], 16);
    if (clean.length === 4) {
      a = parseInt(clean[3] + clean[3], 16) / 255;
    }
  } else if (clean.length === 6 || clean.length === 8) {
    r = parseInt(clean.slice(0, 2), 16);
    g = parseInt(clean.slice(2, 4), 16);
    b = parseInt(clean.slice(4, 6), 16);
    if (clean.length === 8) {
      a = parseInt(clean.slice(6, 8), 16) / 255;
    }
  }

  const finalAlpha = alpha !== undefined ? Math.max(0, Math.min(1, alpha)) : Number(a.toFixed(3));
  return `rgba(${r}, ${g}, ${b}, ${finalAlpha})`;
}

/**
 * Parse hex (3/4/6/8 digits) or `rgb(...)` / `rgba(...)` into RGBA components.
 */
export function parseRgba(input: string): RgbaColor {
  const trimmed = (input || "").trim();
  if (trimmed.startsWith("#")) {
    const clean = trimmed.slice(1);
    if (clean.length === 3 || clean.length === 4) {
      return {
        r: parseInt(clean[0] + clean[0], 16) || 0,
        g: parseInt(clean[1] + clean[1], 16) || 0,
        b: parseInt(clean[2] + clean[2], 16) || 0,
        a: clean.length === 4 ? (parseInt(clean[3] + clean[3], 16) || 0) / 255 : 1,
      };
    }
    if (clean.length === 6 || clean.length === 8) {
      return {
        r: parseInt(clean.slice(0, 2), 16) || 0,
        g: parseInt(clean.slice(2, 4), 16) || 0,
        b: parseInt(clean.slice(4, 6), 16) || 0,
        a: clean.length === 8 ? (parseInt(clean.slice(6, 8), 16) || 0) / 255 : 1,
      };
    }
  }

  const match = trimmed.match(/rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,/\s]+([\d.]+%?))?\s*\)/i);
  if (match) {
    const r = Math.round(Number(match[1]));
    const g = Math.round(Number(match[2]));
    const b = Math.round(Number(match[3]));
    let a = 1;
    if (match[4] !== undefined) {
      a = match[4].endsWith("%") ? parseFloat(match[4]) / 100 : parseFloat(match[4]);
    }
    return { r, g, b, a: Number.isFinite(a) ? Math.max(0, Math.min(1, a)) : 1 };
  }

  return { r: 128, g: 128, b: 128, a: 1 };
}

/**
 * Linearly interpolate between two CSS colors. `t = 0` returns `c1`, `t = 1` returns `c2`.
 */
export function lerpColor(c1: string, c2: string, t: number): string {
  const clamped = Math.max(0, Math.min(1, t));
  const a = parseRgba(c1);
  const b = parseRgba(c2);
  const r = Math.round(a.r + (b.r - a.r) * clamped);
  const g = Math.round(a.g + (b.g - a.g) * clamped);
  const bl = Math.round(a.b + (b.b - a.b) * clamped);
  const al = Number((a.a + (b.a - a.a) * clamped).toFixed(3));
  return al >= 0.999 ? `rgb(${r}, ${g}, ${bl})` : `rgba(${r}, ${g}, ${bl}, ${al})`;
}

/**
 * Pre-blend translucent colors against the Paper-Light ground (`--e-ground-rgb`)
 * so Sigma's `ONE, ONE_MINUS_SRC_ALPHA` WebGL blending does not wash out edges.
 */
export function flattenOnLight(
  color: string,
  isLight = true,
  groundRgb: [number, number, number] = [250, 250, 250],
): string {
  if (!isLight) return color;
  const parsed = parseRgba(color);
  if (parsed.a >= 0.999) {
    return `rgb(${parsed.r}, ${parsed.g}, ${parsed.b})`;
  }
  const r = Math.round(parsed.r * parsed.a + groundRgb[0] * (1 - parsed.a));
  const g = Math.round(parsed.g * parsed.a + groundRgb[1] * (1 - parsed.a));
  const b = Math.round(parsed.b * parsed.a + groundRgb[2] * (1 - parsed.a));
  return `rgb(${r}, ${g}, ${b})`;
}

function readCssVar(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback;
  const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return val || fallback;
}

function readRgbTuple(name: string, fallback: [number, number, number]): [number, number, number] {
  const raw = readCssVar(name, "");
  if (!raw) return fallback;
  const parts = raw.split(/[\s,]+/).map((n) => Number(n));
  if (parts.length >= 3 && parts.every((n) => Number.isFinite(n))) {
    return [parts[0], parts[1], parts[2]];
  }
  return fallback;
}

/**
 * Read active theme tokens from CSS variables and pre-blend Light-mode edge tokens.
 */
export function refreshPalette(forceIsDark?: boolean): GraphPalette {
  const isDark =
    forceIsDark !== undefined
      ? forceIsDark
      : typeof document === "undefined"
        ? true
        : document.documentElement.dataset.theme !== "light";

  const groundRgb: [number, number, number] = isDark
    ? readRgbTuple("--e-ground-rgb", [10, 10, 10])
    : readRgbTuple("--e-ground-rgb", [250, 250, 250]);
  const inkRgb: [number, number, number] = isDark
    ? readRgbTuple("--e-ink-rgb", [255, 255, 255])
    : readRgbTuple("--e-ink-rgb", [23, 23, 23]);

  const isLight = !isDark;
  const prep = (c: string) => flattenOnLight(c, isLight, groundRgb);

  return {
    isDark,
    groundRgb,
    inkRgb,
    nodeShell: readCssVar("--e-node-shell", isDark ? "#121212" : "#ffffff"),
    nodeCore: readCssVar("--e-node-core", isDark ? "#767676" : "#8a8a8a"),
    nodeBorder: readCssVar("--e-node-border", isDark ? "#909090" : "#6f6f6f"),
    nodeMuted: readCssVar("--e-node-muted", isDark ? "#151515" : "#ececec"),
    pillBg: readCssVar("--e-pill-bg", isDark ? "rgba(12, 12, 12, 0.9)" : "rgba(255, 255, 255, 0.92)"),
    pillBgHover: readCssVar("--e-pill-bg-hover", isDark ? "rgba(42, 42, 42, 0.96)" : "rgba(236, 236, 236, 0.96)"),
    pillInvert: readCssVar("--e-pill-invert", isDark ? "#ededed" : "#3f3f3f"),
    halo: readCssVar("--e-halo", isDark ? "rgba(10, 10, 10, 0.92)" : "rgba(250, 250, 250, 0.92)"),
    lineStrong: readCssVar("--e-line-strong", isDark ? "rgba(255, 255, 255, 0.16)" : "rgba(23, 23, 23, 0.18)"),
    shadow: readCssVar("--e-shadow", isDark ? "rgba(0, 0, 0, 0.65)" : "rgba(0, 0, 0, 0.18)"),
    text: readCssVar("--e-text", isDark ? "#ededed" : "#171717"),
    textMuted: readCssVar("--e-muted", isDark ? "#a8a8a8" : "#5f5f5f"),
    edge: prep(isDark ? "rgba(163, 163, 163, 0.24)" : "rgba(23, 23, 23, 0.36)"),
    edgeInferred: prep(isDark ? "rgba(163, 163, 163, 0.14)" : "rgba(23, 23, 23, 0.18)"),
    edgeDim: prep(isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(23, 23, 23, 0.10)"),
    edgeFocus: prep(isDark ? "rgba(255, 255, 255, 0.62)" : "rgba(23, 23, 23, 0.72)"),
    edgeDerived: prep(isDark ? "rgba(231, 197, 124, 0.45)" : "rgba(176, 120, 20, 0.6)"),
    edgeDerivedDim: prep(isDark ? "rgba(231, 197, 124, 0.14)" : "rgba(176, 120, 20, 0.22)"),
    edgeDerivedFocus: prep(isDark ? "rgba(255, 214, 140, 0.95)" : "rgba(150, 100, 10, 0.85)"),
    edgeContest: prep(isDark ? "rgba(255, 106, 61, 0.65)" : "rgba(200, 71, 28, 0.65)"),
    edgeContestFocus: prep(isDark ? "rgba(255, 106, 61, 1)" : "rgba(200, 71, 28, 1)"),
    edgeSupport: prep(isDark ? "rgba(16, 185, 129, 0.55)" : "rgba(5, 150, 105, 0.68)"),
    edgeSubclass: prep(isDark ? "rgba(235, 235, 235, 0.55)" : "rgba(23, 23, 23, 0.6)"),
    edgeSubclassFocus: prep(isDark ? "rgba(255, 255, 255, 0.95)" : "rgba(23, 23, 23, 0.78)"),
    edgeRelation: prep(isDark ? "rgba(128, 128, 128, 0.35)" : "rgba(23, 23, 23, 0.4)"),
    edgeRelationFocus: prep(isDark ? "rgba(255, 255, 255, 0.65)" : "rgba(23, 23, 23, 0.66)"),
    edgeDisjoint: prep(isDark ? "rgba(255, 157, 175, 0.5)" : "rgba(192, 40, 79, 0.5)"),
    edgeDisjointFocus: prep(isDark ? "rgba(255, 157, 175, 0.92)" : "rgba(192, 40, 79, 0.92)"),
    edgeRule: prep(isDark ? "rgba(196, 165, 255, 0.55)" : "rgba(109, 79, 214, 0.55)"),
    edgeRuleFocus: prep(isDark ? "rgba(196, 165, 255, 0.95)" : "rgba(109, 79, 214, 0.95)"),
    edgeSchemaDim: prep(isDark ? "rgba(48, 48, 48, 0.4)" : "rgba(23, 23, 23, 0.12)"),
    ok: readCssVar("--e-ok", isDark ? "#10b981" : "#059669"),
    warn: readCssVar("--e-warn", isDark ? "#f59e0b" : "#d97706"),
    contest: readCssVar("--e-contest", isDark ? "#f97316" : "#ea580c"),
    danger: readCssVar("--e-danger", "#b91c1c"),
  };
}

export interface EpistemeNodeDisplayData extends NodeDisplayData {
  hideBaseLabel?: boolean;
  labelLift?: boolean;
  labelInvert?: boolean;
  labelBold?: boolean;
  fullLabel?: string;
  layer?: number;
}

const SEMANTIC_ZOOM_THRESHOLD = 0.85;
const MAX_CLAIM_PILL_WIDTH = 210;
const MAX_CLAIM_LINES = 3;

function wrapCanvasText(
  context: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
  maxLines: number,
): string[] {
  const words = text.trim().split(/\s+/);
  if (words.length === 0) return [""];
  const lines: string[] = [];
  let current = words[0];

  for (let i = 1; i < words.length; i++) {
    const candidate = `${current} ${words[i]}`;
    if (context.measureText(candidate).width <= maxWidth) {
      current = candidate;
    } else {
      lines.push(current);
      if (lines.length === maxLines) {
        // Truncate last line with ellipsis if more words remain
        let last = lines[maxLines - 1];
        while (last.length > 3 && context.measureText(`${last}…`).width > maxWidth) {
          last = last.slice(0, -1);
        }
        lines[maxLines - 1] = `${last}…`;
        return lines;
      }
      current = words[i];
    }
  }
  lines.push(current);
  return lines.slice(0, maxLines);
}

/**
 * Quiet 11px rounded-4px label pill renderer with viewport-edge flipping,
 * semantic zoom (expanding L3 propositional claims into 2-3 wrapped lines
 * when zoomed in), and double-draw protection (`hideBaseLabel`).
 */
export function drawNodeLabel(
  context: CanvasRenderingContext2D,
  data: Partial<EpistemeNodeDisplayData>,
  settings: Settings,
  palette: GraphPalette = refreshPalette(),
  deferToHoverLayer = true,
  cameraRatio?: number,
): void {
  if (!data.label || data.x === undefined || data.y === undefined) return;
  if (deferToHoverLayer && data.hideBaseLabel) return;

  const size = data.size ?? 6;
  const fontSize = settings.labelSize || CANVAS_LABEL_SIZE;
  const weight = data.labelBold ? "600" : "500";
  const fontFamily = settings.labelFont || CANVAS_LABEL_FONT;

  context.save();
  context.font = `${weight} ${fontSize}px ${fontFamily}`;

  const isFocused = Boolean(data.labelInvert || data.labelLift);
  const isZoomedIn = cameraRatio !== undefined && cameraRatio < SEMANTIC_ZOOM_THRESHOLD;
  const hasFullLabel = Boolean(data.fullLabel) && (data.fullLabel?.length ?? 0) > data.label.length;

  const useSemanticExpand =
    data.layer === 3 &&
    (isFocused || isZoomedIn) &&
    hasFullLabel;

  const lines = useSemanticExpand
    ? wrapCanvasText(context, data.fullLabel!, MAX_CLAIM_PILL_WIDTH, MAX_CLAIM_LINES)
    : isFocused && hasFullLabel
      ? wrapCanvasText(context, data.fullLabel!, 280, 2)
      : [data.label];

  const padX = 8;
  const padY = 4;
  const lineHeight = fontSize + 3;
  const h = lines.length === 1 ? fontSize + 6 : lines.length * lineHeight + padY * 2 - 2;
  const maxLineW = lines.reduce((m, l) => Math.max(m, context.measureText(l).width), 0);
  const w = maxLineW + padX * 2;

  const dx = Math.max(size * 0.7, 12);
  const dy = Math.max(size * 0.9, 10) + fontSize / 2 + (data.labelInvert ? 7 : 3);

  const vw = context.canvas.clientWidth || context.canvas.width;
  let rx = data.x + dx;
  let ry = data.y - dy - h / 2;

  // Flip horizontally if overflowing right edge
  if (rx + w > vw - 8) {
    rx = data.x - dx - w;
  }
  // Flip vertically if overflowing top edge
  if (ry < 8) {
    ry = data.y + dy - h / 2;
  }

  context.beginPath();
  if (typeof context.roundRect === "function") {
    context.roundRect(rx, ry, w, h, 4);
  } else {
    context.rect(rx, ry, w, h);
  }

  if (data.labelInvert) {
    context.fillStyle = palette.pillInvert;
    context.fill();
    context.fillStyle = palette.halo;
  } else if (data.labelLift) {
    context.shadowColor = palette.shadow;
    context.shadowBlur = 12;
    context.fillStyle = palette.pillBgHover;
    context.fill();
    context.shadowBlur = 0;
    context.strokeStyle = palette.lineStrong;
    context.lineWidth = 1;
    context.stroke();
    context.fillStyle = palette.text;
  } else {
    context.fillStyle = palette.pillBg;
    context.fill();
    context.strokeStyle = palette.lineStrong;
    context.lineWidth = 1;
    context.stroke();
    context.fillStyle = palette.text;
  }

  context.textBaseline = "middle";
  if (lines.length === 1) {
    context.fillText(lines[0], rx + padX, ry + h / 2 + 0.5);
  } else {
    for (let i = 0; i < lines.length; i++) {
      const ly = ry + padY + lineHeight * (i + 0.5);
      context.fillText(lines[i], rx + padX, ly);
    }
  }
  context.restore();
}

/**
 * Hover card renderer delegating to `drawNodeLabel` with `deferToHoverLayer = false`
 * so `shadowBlur` is never double-drawn.
 */
export function drawHoverCard(
  context: CanvasRenderingContext2D,
  data: Partial<EpistemeNodeDisplayData>,
  settings: Settings,
  palette: GraphPalette = refreshPalette(),
  cameraRatio?: number,
): void {
  drawNodeLabel(
    context,
    { ...data, labelLift: true, hideBaseLabel: false },
    settings,
    palette,
    false,
    cameraRatio,
  );
}

/**
 * Draw crisp 1px world coordinate grid synchronized to Sigma's camera via
 * two probe points `(0,0)` and `(1,0)`.
 */
export function drawWorldGrid(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  graphToViewport: (coords: { x: number; y: number }) => { x: number; y: number },
  inkRgb: [number, number, number],
): void {
  ctx.clearRect(0, 0, width, height);

  const p0 = graphToViewport({ x: 0, y: 0 });
  const p1 = graphToViewport({ x: 1, y: 0 });
  const pxPerWorld = Math.hypot(p1.x - p0.x, p1.y - p0.y);
  if (!Number.isFinite(pxPerWorld) || pxPerWorld <= 0) return;

  let spacing = GRID_BASE_WORLD;
  while (spacing * pxPerWorld < GRID_FADE_IN_PX) {
    spacing *= 4;
  }
  while (spacing * pxPerWorld > GRID_MAX_LEVEL_PX) {
    spacing /= 4;
  }

  const levels = [spacing, spacing * 4];
  for (const levelSpacing of levels) {
    const levelPx = levelSpacing * pxPerWorld;
    if (levelPx < GRID_FADE_IN_PX || levelPx > GRID_MAX_LEVEL_PX) continue;

    const fade = Math.min(1, (levelPx - GRID_FADE_IN_PX) / (GRID_FULL_PX - GRID_FADE_IN_PX));
    const alpha = Number((0.055 * fade).toFixed(4));
    if (alpha <= 0.002) continue;

    ctx.strokeStyle = `rgba(${inkRgb[0]}, ${inkRgb[1]}, ${inkRgb[2]}, ${alpha})`;
    ctx.lineWidth = 1;
    ctx.beginPath();

    const startX = ((p0.x % levelPx) + levelPx) % levelPx;
    for (let x = startX; x <= width; x += levelPx) {
      const snapped = Math.round(x) + 0.5;
      ctx.moveTo(snapped, 0);
      ctx.lineTo(snapped, height);
    }

    const startY = ((p0.y % levelPx) + levelPx) % levelPx;
    for (let y = startY; y <= height; y += levelPx) {
      const snapped = Math.round(y) + 0.5;
      ctx.moveTo(0, snapped);
      ctx.lineTo(width, snapped);
    }

    ctx.stroke();
  }
}

export interface Point2D {
  x: number;
  y: number;
}

/**
 * Andrew's monotone chain 2D convex hull in O(n log n).
 * Returns vertices in counter-clockwise order without duplicate closing vertex.
 */
export function computeConvexHull(points: Point2D[]): Point2D[] {
  if (points.length <= 2) return [...points];

  const sorted = [...points].sort((a, b) => (a.x !== b.x ? a.x - b.x : a.y - b.y));
  const cross = (o: Point2D, a: Point2D, b: Point2D) =>
    (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);

  const lower: Point2D[] = [];
  for (const p of sorted) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) {
      lower.pop();
    }
    lower.push(p);
  }

  const upper: Point2D[] = [];
  for (let i = sorted.length - 1; i >= 0; i--) {
    const p = sorted[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) {
      upper.pop();
    }
    upper.push(p);
  }

  lower.pop();
  upper.pop();
  return lower.concat(upper);
}

/**
 * Expand a convex hull polygon outward from its centroid by `padding` pixels.
 */
export function expandHullPolygon(hull: Point2D[], padding: number): Point2D[] {
  if (hull.length === 0) return [];
  if (hull.length === 1) {
    const p = hull[0];
    return [
      { x: p.x - padding, y: p.y - padding },
      { x: p.x + padding, y: p.y - padding },
      { x: p.x + padding, y: p.y + padding },
      { x: p.x - padding, y: p.y + padding },
    ];
  }
  const cx = hull.reduce((s, p) => s + p.x, 0) / hull.length;
  const cy = hull.reduce((s, p) => s + p.y, 0) / hull.length;
  return hull.map((p) => {
    const dx = p.x - cx;
    const dy = p.y - cy;
    const len = Math.hypot(dx, dy) || 1;
    return {
      x: p.x + (dx / len) * padding,
      y: p.y + (dy / len) * padding,
    };
  });
}

export interface ClusterHullSpec {
  id: string;
  label?: string;
  color: string;
  points: Point2D[];
}

/**
 * Draw Leiden community / Tenability cluster convex hulls onto a synchronized 2D `<canvas>`.
 */
export function drawClusterHulls(
  ctx: CanvasRenderingContext2D,
  hulls: ClusterHullSpec[],
  isDark: boolean,
  padding = 22,
): void {
  for (const cluster of hulls) {
    if (cluster.points.length < 2) continue;
    const rawHull = computeConvexHull(cluster.points);
    const expanded = expandHullPolygon(rawHull, padding);
    if (expanded.length < 3) continue;

    ctx.save();
    ctx.beginPath();
    const len = expanded.length;
    const firstMid = {
      x: (expanded[len - 1].x + expanded[0].x) / 2,
      y: (expanded[len - 1].y + expanded[0].y) / 2,
    };
    ctx.moveTo(firstMid.x, firstMid.y);
    for (let i = 0; i < len; i++) {
      const curr = expanded[i];
      const next = expanded[(i + 1) % len];
      const midX = (curr.x + next.x) / 2;
      const midY = (curr.y + next.y) / 2;
      ctx.quadraticCurveTo(curr.x, curr.y, midX, midY);
    }
    ctx.closePath();

    ctx.fillStyle = hexToRgba(cluster.color, isDark ? 0.08 : 0.09);
    ctx.fill();
    ctx.strokeStyle = hexToRgba(cluster.color, isDark ? 0.32 : 0.36);
    ctx.lineWidth = 1.25;
    ctx.setLineDash([4, 4]);
    ctx.stroke();

    if (cluster.label) {
      let top = expanded[0];
      for (const p of expanded) {
        if (p.y < top.y) top = p;
      }
      ctx.setLineDash([]);
      ctx.font = `600 10px ${CANVAS_LABEL_FONT}`;
      ctx.fillStyle = hexToRgba(cluster.color, isDark ? 0.85 : 0.9);
      ctx.textAlign = "center";
      ctx.fillText(cluster.label, top.x, top.y - 6);
    }

    ctx.restore();
  }
}
