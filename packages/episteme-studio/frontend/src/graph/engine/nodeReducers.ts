/**
 * Pure 4-layer color mixing, 5-state node reducer helpers, and `drawLast`
 * cross-program z-ordering (WebGL-free for Node.js unit testing).
 */

import { type EpistemeNodeDisplayData, type GraphPalette, lerpColor } from "./graphVisuals.ts";

export const NODE_TYPE_SHELL = "shell";
export const NODE_TYPE_SQUARE = "square";

export const MUTE_SCALE = 0.52;
export const HOVER_MUTE = 0.78;
export const NODE_CORE_MIX = 0.5;
export const NODE_TINT_MIX = 0.14;
export const NODE_BORDER_MIX = 0.3;
export const RING_HOVER_MIX = 0.7;
export const RING_SELECT_MIX = 0.35;

export type EdgeProgramKey =
  | "line"
  | "curved"
  | "dashed"
  | "dashedCurved"
  | "lineTop"
  | "curvedTop"
  | "dashedTop"
  | "dashedCurvedTop";

export function drawLast(edgeType?: string): EdgeProgramKey {
  switch (edgeType) {
    case "curved":
    case "curvedTop":
      return "curvedTop";
    case "dashed":
    case "dashedTop":
      return "dashedTop";
    case "dashedCurved":
    case "dashedCurvedTop":
      return "dashedCurvedTop";
    case "line":
    case "lineTop":
    default:
      return "lineTop";
  }
}

export interface FourLayerColors {
  color: string;
  shellColor: string;
  borderColor: string;
  ringColor: string;
}

export function computeFourLayerColors(
  typeColor: string,
  palette: GraphPalette,
  ringColor = "rgba(0,0,0,0)",
): FourLayerColors {
  return {
    color: lerpColor(palette.nodeCore, typeColor, NODE_CORE_MIX),
    shellColor: lerpColor(palette.nodeShell, typeColor, NODE_TINT_MIX),
    borderColor: lerpColor(palette.nodeBorder, typeColor, NODE_BORDER_MIX),
    ringColor,
  };
}

export interface NodeReducerDisplayAttrs extends Partial<EpistemeNodeDisplayData> {
  color: string;
  shellColor: string;
  borderColor: string;
  ringColor: string;
  size: number;
  label: string;
  zIndex: number;
}

export function mutedNode(
  baseSize: number,
  palette: GraphPalette,
): NodeReducerDisplayAttrs {
  return {
    size: Math.max(2.5, baseSize * MUTE_SCALE),
    color: lerpColor(palette.nodeMuted, palette.nodeCore, 0.12),
    shellColor: palette.nodeMuted,
    borderColor: "rgba(0,0,0,0)",
    ringColor: "rgba(0,0,0,0)",
    label: "",
    zIndex: 0,
  };
}

export function softMutedNode(
  baseSize: number,
  baseColors: FourLayerColors,
  palette: GraphPalette,
  muteFactor = HOVER_MUTE,
): NodeReducerDisplayAttrs {
  const muted = mutedNode(baseSize, palette);
  return {
    size: Math.max(2.5, baseSize * (1 - (1 - MUTE_SCALE) * muteFactor)),
    color: lerpColor(baseColors.color, muted.color, muteFactor),
    shellColor: lerpColor(baseColors.shellColor, muted.shellColor, muteFactor),
    borderColor: "rgba(0,0,0,0)",
    ringColor: "rgba(0,0,0,0)",
    label: "",
    zIndex: 0,
  };
}

export function hoveredNode(
  baseSize: number,
  typeColor: string,
  baseLabel: string,
  palette: GraphPalette,
): Partial<NodeReducerDisplayAttrs> {
  const ink = `rgb(${palette.inkRgb[0]}, ${palette.inkRgb[1]}, ${palette.inkRgb[2]})`;
  return {
    size: Math.max(baseSize * 1.1, 11.5),
    ringColor: lerpColor(typeColor, ink, RING_HOVER_MIX),
    label: baseLabel,
    forceLabel: true,
    labelLift: true,
    hideBaseLabel: true,
    zIndex: 4,
  };
}

export function selectedNodeState(
  baseSize: number,
  typeColor: string,
  baseLabel: string,
  palette: GraphPalette,
): Partial<NodeReducerDisplayAttrs> {
  const ink = `rgb(${palette.inkRgb[0]}, ${palette.inkRgb[1]}, ${palette.inkRgb[2]})`;
  return {
    size: Math.max(baseSize * 1.05, 10.5),
    ringColor: lerpColor(typeColor, ink, RING_SELECT_MIX),
    label: baseLabel,
    forceLabel: true,
    labelLift: true,
    labelInvert: true,
    labelBold: true,
    zIndex: 3,
  };
}

export function neighborNodeState(
  baseSize: number,
  scale = 0.85,
): Partial<NodeReducerDisplayAttrs> {
  return {
    size: scale === 1 ? baseSize : Math.max(baseSize * scale, 5.5),
    zIndex: 2,
  };
}
