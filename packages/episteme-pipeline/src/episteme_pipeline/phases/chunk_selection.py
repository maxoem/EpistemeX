"""Shared work-list selection for the chunk-processing phases (F-07).

Phase 2 (entity discovery) and Phase 4 (argument mining) answer the same
question — *which chunks does this phase still owe work on?* — and both had
their own copy of the answer. The copies diverged: Phase 4's treated **every**
chunk in the graph as already processed, so once Phase 1 had written anything
the fallback always produced an empty work list and the phase returned
immediately. One implementation, used by both.
"""

from __future__ import annotations

from collections.abc import Sequence

from episteme_contracts.domain import L1Chunk

from episteme_pipeline.protocols.graph_store import PhaseCheckpointStore


async def select_pending_chunks(
    checkpoint_store: PhaseCheckpointStore | None,
    phase_tag: str,
    view_chunks: Sequence[L1Chunk],
) -> list[L1Chunk]:
    """Return the chunks ``phase_tag`` still has to process.

    When ``checkpoint_store`` is ``None``, all ``view_chunks`` are returned.
    Otherwise pending chunks are filtered via ``filter_unprocessed_items``.

    Parameters
    ----------
    checkpoint_store : PhaseCheckpointStore or None
        Checkpoint store for the current run.
    phase_tag : str
        The stage checkpoint tag, e.g. ``"entity_discovery"`` or
        ``"entity_discovery:<lineage_fingerprint>"``.
    view_chunks : Sequence of L1Chunk
        Chunks carried by the incoming artifact view.

    Returns
    -------
    list of L1Chunk
        Chunks remaining to be processed in this stage.
    """
    if checkpoint_store is None:
        return list(view_chunks)

    unprocessed_ids = set(
        await checkpoint_store.filter_unprocessed_items(
            [chunk.id for chunk in view_chunks], phase_tag
        )
    )
    return [chunk for chunk in view_chunks if chunk.id in unprocessed_ids]


__all__ = ["select_pending_chunks"]
