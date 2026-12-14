"""Domain models for unified server-side search across L1, L2, L3, and runs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SearchHit(BaseModel):
    """Ranked search hit returned by the indexed Studio search endpoint.

    Parameters
    ----------
    id : str
        Identifier of the matched item (chunk_id, entity_id, atom_id, or run_id).
    run_id : str
        Pipeline run containing the matched item.
    layer : int
        Representation layer (1=L1 chunk, 2=L2 entity, 3=L3 atom, 0=run manifest).
    kind : str
        Item kind ('chunk', 'entity', 'theory_atom', or 'run').
    title : str
        Display title or label of the matched item.
    snippet : str
        Highlighted excerpt or summary text.
    score : float
        Combined relevance score (higher is more relevant).
    doc_id : str or None, optional
        Parent document identifier for L1 chunks.
    chunk_id : str or None, optional
        Source chunk identifier when applicable.
    match_type : Literal["exact", "bm25"], default "bm25"
        Whether the hit matched via exact ID/label or FTS5 BM25 ranking.
    """

    id: str
    run_id: str
    layer: int
    kind: str
    title: str
    snippet: str
    score: float
    doc_id: str | None = None
    chunk_id: str | None = None
    match_type: Literal["exact", "bm25"] = "bm25"


class SearchResponse(BaseModel):
    """Response envelope for unified Studio search queries.

    Parameters
    ----------
    query : str
        Original query string.
    total : int
        Total number of returned hits.
    hits : list of SearchHit, optional
        Ranked search hits.
    """

    query: str
    total: int
    hits: list[SearchHit] = Field(default_factory=list)
