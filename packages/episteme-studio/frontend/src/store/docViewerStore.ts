import { create } from "zustand";

export interface DocViewerState {
  isOpen: boolean;
  runId: string | null;
  docId: string | null;
  targetChunkId: string | null;
  openDocViewer: (params: {
    runId: string;
    docId?: string | null;
    chunkId?: string | null;
  }) => void;
  closeDocViewer: () => void;
  selectDoc: (docId: string) => void;
  jumpToChunk: (chunkId: string) => void;
}

export const useDocViewerStore = create<DocViewerState>((set) => ({
  isOpen: false,
  runId: null,
  docId: null,
  targetChunkId: null,
  openDocViewer: ({ runId, docId = null, chunkId = null }) =>
    set({
      isOpen: true,
      runId,
      docId,
      targetChunkId: chunkId,
    }),
  closeDocViewer: () => set({ isOpen: false }),
  selectDoc: (docId) => set({ docId, targetChunkId: null }),
  jumpToChunk: (chunkId) => set({ targetChunkId: chunkId }),
}));
