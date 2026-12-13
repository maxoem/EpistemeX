import type { SearchHit } from "../api/types.ts";

export const SEARCH_DEBOUNCE_MS = 200;

export interface SnippetSegment {
  text: string;
  highlighted: boolean;
}

export interface LayerBadgeMeta {
  label: string;
  shortLabel: string;
  toneClass: string;
}

/**
 * Format layer metadata for SearchHit badges (0=Run, 1=L1, 2=L2, 3=L3).
 */
export function formatLayerBadge(layer: number): LayerBadgeMeta {
  switch (layer) {
    case 3:
      return {
        label: "L3 TheoryNet",
        shortLabel: "L3",
        toneClass: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30",
      };
    case 2:
      return {
        label: "L2 Entity",
        shortLabel: "L2",
        toneClass: "bg-purple-500/10 text-purple-600 dark:text-purple-400 border-purple-500/30",
      };
    case 1:
      return {
        label: "L1 Chunk",
        shortLabel: "L1",
        toneClass: "bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/30",
      };
    default:
      return {
        label: "Run",
        shortLabel: "RUN",
        toneClass: "bg-app-subtle text-app-muted border-app-border",
      };
  }
}

/**
 * Parse FTS5 `<mark>...</mark>` snippet strings into safe text/highlight segments.
 */
export function splitSnippetHighlights(snippet: string): SnippetSegment[] {
  if (!snippet) return [];
  const segments: SnippetSegment[] = [];
  const regex = /<mark>([\s\S]*?)<\/mark>/gi;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(snippet)) !== null) {
    if (match.index > lastIndex) {
      segments.push({
        text: snippet.slice(lastIndex, match.index),
        highlighted: false,
      });
    }
    if (match[1]) {
      segments.push({
        text: match[1],
        highlighted: true,
      });
    }
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < snippet.length) {
    segments.push({
      text: snippet.slice(lastIndex),
      highlighted: false,
    });
  }

  return segments;
}

export type OmnibarHitAction =
  | { kind: "run"; runId: string }
  | { kind: "l1_chunk"; runId: string; docId: string | null; chunkId: string }
  | { kind: "node"; runId: string; nodeId: string; layer: number };

/**
 * Resolve the navigation action when a user selects a server SearchHit.
 */
export function resolveSearchHitAction(hit: SearchHit): OmnibarHitAction {
  if (hit.layer === 0 || hit.kind === "run") {
    return { kind: "run", runId: hit.run_id };
  }
  if (hit.layer === 1 || hit.kind === "chunk") {
    return {
      kind: "l1_chunk",
      runId: hit.run_id,
      docId: hit.doc_id ?? null,
      chunkId: hit.chunk_id ?? hit.id,
    };
  }
  return {
    kind: "node",
    runId: hit.run_id,
    nodeId: hit.id,
    layer: hit.layer,
  };
}
