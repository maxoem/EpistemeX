"""Service orchestrating unified HITL /review triage and non-destructive staging."""

from __future__ import annotations

from episteme_studio.domain.review import (
    ExportCurationLedgerRequest,
    ExportCurationLedgerResponse,
    ReviewItemStatus,
    ReviewQueueKind,
    ReviewQueuePage,
    ReviewStagingState,
    ReviewSummary,
    StageReviewRequest,
)
from episteme_studio.ports.review import ReviewQueuePort


class ReviewService:
    """Application service for the unified ``/review`` HITL workspace.

    Parameters
    ----------
    port : ReviewQueuePort
        Read-plane review queue and staging ledger port.
    """

    def __init__(self, port: ReviewQueuePort) -> None:
        self._port = port

    def get_review_summary(self, run_id: str) -> ReviewSummary:
        """Return per-queue counters and top bottlenecks for ``run_id``."""
        return self._port.get_review_summary(run_id)

    def list_review_items(
        self,
        run_id: str,
        queue: ReviewQueueKind | None = None,
        status: ReviewItemStatus | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> ReviewQueuePage:
        """Return prioritized review items for ``run_id``."""
        return self._port.list_review_items(
            run_id=run_id,
            queue=queue,
            status=status,
            cursor=cursor,
            limit=limit,
        )

    def get_staging_state(self, run_id: str) -> ReviewStagingState:
        """Return the current non-destructive staging buffer for ``run_id``."""
        return self._port.get_staging_state(run_id)

    def stage_operations(
        self,
        run_id: str,
        request: StageReviewRequest,
    ) -> ReviewStagingState:
        """Stage or unstage non-destructive curation operations for ``run_id``."""
        return self._port.stage_operations(run_id, request)

    def export_ledger(
        self,
        run_id: str,
        request: ExportCurationLedgerRequest,
    ) -> ExportCurationLedgerResponse:
        """Compile staged operations into a versioned ``EpistemicCurationLedger``."""
        return self._port.export_ledger(run_id, request)
