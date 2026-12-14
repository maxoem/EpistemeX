import type {
  DocumentBacklink,
  DocumentChunk,
  DocumentDetail,
} from "../api/types.ts";

/**
 * Return L1 document chunks sorted deterministically by `chunk_index`.
 */
export function sortDocumentChunks(
  chunks: readonly DocumentChunk[] | undefined,
): DocumentChunk[] {
  if (!chunks || chunks.length === 0) return [];
  return [...chunks].sort((a, b) => a.chunk_index - b.chunk_index);
}

/**
 * Format chunk offset metadata (page + character span) for L1 headers.
 */
export function formatChunkOffsetLabel(
  chunk: Pick<DocumentChunk, "start_char" | "end_char" | "page">,
): string {
  const parts: string[] = [];
  if (typeof chunk.page === "number") {
    parts.push(`p. ${chunk.page}`);
  }
  if (
    typeof chunk.start_char === "number" &&
    typeof chunk.end_char === "number"
  ) {
    parts.push(`${chunk.start_char}..${chunk.end_char}`);
  }
  return parts.join(" · ") || "offset —";
}

/**
 * Partition L1->L2/L3 span backlinks into L2 entity and L3 theory atom groups.
 */
export function groupBacklinksByLayer(
  backlinks: readonly DocumentBacklink[] | undefined,
): { l2: DocumentBacklink[]; l3: DocumentBacklink[] } {
  const l2: DocumentBacklink[] = [];
  const l3: DocumentBacklink[] = [];
  if (!backlinks) return { l2, l3 };

  for (const link of backlinks) {
    if (link.layer === 3) {
      l3.push(link);
    } else {
      l2.push(link);
    }
  }
  return { l2, l3 };
}

/**
 * Locate a chunk in a DocumentDetail by `chunk_id`.
 */
export function findChunkById(
  doc: DocumentDetail | undefined,
  chunkId: string | null | undefined,
): DocumentChunk | undefined {
  if (!doc?.chunks || !chunkId) return undefined;
  return doc.chunks.find((c) => c.chunk_id === chunkId);
}
