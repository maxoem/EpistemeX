import { create } from "zustand";

type DocNavigator = (params: {
  runId: string;
  docId?: string | null;
  chunkId?: string | null;
}) => void;

let registeredDocNavigator: DocNavigator | null = null;

export function registerDocNavigator(navigator: DocNavigator | null): void {
  registeredDocNavigator = navigator;
}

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
  openDocViewer: ({ runId, docId = null, chunkId = null }) => {
    if (registeredDocNavigator) {
      registeredDocNavigator({ runId, docId, chunkId });
      set({
        isOpen: false,
        runId,
        docId,
        targetChunkId: chunkId,
      });
      return;
    }
    set({
      isOpen: true,
      runId,
      docId,
      targetChunkId: chunkId,
    });
  },
  closeDocViewer: () => set({ isOpen: false }),
  selectDoc: (docId) => set({ docId, targetChunkId: null }),
  jumpToChunk: (chunkId) => set({ targetChunkId: chunkId }),
}));
