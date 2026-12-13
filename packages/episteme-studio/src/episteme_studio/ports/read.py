"""Ports for artifact catalog, graph projection, and introspection."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

from episteme_studio.domain.graph import GraphView
from episteme_studio.domain.metrics import MetricDescriptor
from episteme_studio.domain.overlays import OverlayKind
from episteme_studio.domain.runs import (
    ArtifactRef,
    DocumentDetail,
    DocumentSummary,
    EvidenceTrail,
    RunDetail,
    RunSummary,
)
from episteme_studio.domain.search import SearchHit


class CatalogIndexPort(Protocol):
    """Query run catalogs and artifact metadata."""

    def get_manifest(self, run_id: str) -> dict[str, Any] | None:
        """Read the raw JSON manifest for a run."""
        ...

    def list_runs(self) -> list[RunSummary]:
        """List all discoverable pipeline runs from manifest files across primary and extra run dirs."""
        ...

    def get_run(self, run_id: str) -> RunDetail | None:
        """Load full detail for a run manifest by its identifier."""
        ...

    def list_artifacts(self, run_id: str, kind: str | None = None) -> list[ArtifactRef]:
        """List individual artifact envelopes for a run, optionally filtered by kind."""
        ...

    def list_documents(self, run_id: str) -> list[DocumentSummary]:
        """List ingested L1 source documents for a run."""
        ...

    def get_document(self, run_id: str, doc_id: str) -> DocumentDetail | None:
        """Load an L1 document with ordered chunks and L2/L3 span backlinks."""
        ...

    def search(
        self,
        query: str,
        run_id: str | None = None,
        layers: Sequence[int] | None = None,
        limit: int = 50,
    ) -> list[SearchHit]:
        """Search indexed L1 chunks, L2 entities, L3 atoms, and run manifests."""
        ...


class GraphProjectionPort(Protocol):
    """Project a run graph and trace its nodes back to artifact evidence."""

    def get_graph(
        self,
        run_id: str,
        budget: int = 2500,
        use_run_schema: bool = False,
        ranking_strategy: Literal[
            "salience_degree", "layer_balanced", "query_slice"
        ] = "salience_degree",
    ) -> GraphView:
        """Construct normalized GraphView from artifact envelopes for a run."""
        ...

    def get_evidence(self, run_id: str, node_id: str) -> EvidenceTrail:
        """Trace provenance of a graph node back to its source text chunks."""
        ...


class EvaluationArtifactPort(GraphProjectionPort, Protocol):
    """Provide evaluation with graph projections and their source envelopes."""

    def list_envelopes(self, run_id: str) -> list[tuple[dict[str, Any], Path]]:
        """Return artifact envelopes with their source paths."""
        ...


class OverlayRegistryPort(Protocol):
    """Describe overlay computations supported by the graph workbench."""

    def list_registered_kinds(self) -> list[OverlayKind]:
        """Return overlay kinds with active handlers."""
        ...


class MetricRegistryPort(Protocol):
    """Describe metrics supported by the graph workbench."""

    async def list_descriptors(self) -> list[MetricDescriptor]:
        """Return metric descriptors with backend availability."""
        ...
