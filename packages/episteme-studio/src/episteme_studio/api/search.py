"""Unified server-side search endpoint across L1 chunks, L2 entities, L3 atoms, and runs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from episteme_studio.api.deps import get_catalog_reader
from episteme_studio.domain.search import SearchResponse
from episteme_studio.ports.read import CatalogIndexPort

router = APIRouter(tags=["search"])


@router.get("/api/search", response_model=SearchResponse)
async def search_catalog(
    q: str = Query(..., min_length=1, description="Search query string."),
    run_id: str | None = Query(None, description="Optional run ID scope."),
    layers: str | None = Query(
        None,
        description="Comma-separated layers to search (e.g. '1,2,3' or '0,1,2,3').",
    ),
    limit: int = Query(50, ge=1, le=200, description="Maximum number of hits."),
    catalog: CatalogIndexPort = Depends(get_catalog_reader),
) -> SearchResponse:
    """Search indexed L1 chunks, L2 entities, L3 theory atoms, and run manifests.

    Parameters
    ----------
    q : str
        Search query string.
    run_id : str or None, optional
        Optional run identifier to scope search results.
    layers : str or None, optional
        Comma-separated layer numbers (0=runs, 1=L1, 2=L2, 3=L3).
    limit : int, default 50
        Maximum hits to return.
    catalog : CatalogIndexPort
        Injected catalog index port.

    Returns
    -------
    SearchResponse
        BM25 + exact-ID/label ranked search hits.
    """
    parsed_layers: list[int] | None = None
    if layers is not None and layers.strip():
        parsed_layers = []
        for token in layers.split(","):
            stripped = token.strip()
            if stripped.isdigit():
                parsed_layers.append(int(stripped))

    hits = catalog.search(
        query=q,
        run_id=run_id,
        layers=parsed_layers,
        limit=limit,
    )
    return SearchResponse(query=q, total=len(hits), hits=hits)
