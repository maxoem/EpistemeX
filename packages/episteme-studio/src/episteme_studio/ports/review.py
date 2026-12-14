"""Port for the unified HITL /review queue projection and non-destructive staging."""

from __future__ import annotations

from typing import Protocol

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


class ReviewQueuePort(Protocol):
    """Project epistemic review queues and manage non-destructive curation staging."""

    def get_review_summary(self, run_id: str) -> ReviewSummary:
        """Compute triage counters and top impact bottlenecks for a run."""
        ...

    def list_review_items(
        self,
        run_id: str,
        queue: ReviewQueueKind | None = None,
        status: ReviewItemStatus | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> ReviewQueuePage:
        """List prioritized review items for a run with optional queue/status filters."""
        ...

    def get_staging_state(self, run_id: str) -> ReviewStagingState:
        """Return the current non-destructive staging buffer for a run."""
        ...

    def stage_operations(
        self,
        run_id: str,
        request: StageReviewRequest,
    ) -> ReviewStagingState:
        """Stage or unstage non-destructive curation operations for a run."""
        ...

    def export_ledger(
        self,
        run_id: str,
        request: ExportCurationLedgerRequest,
    ) -> ExportCurationLedgerResponse:
        """Compile staged operations into a deterministic EpistemicCurationLedger."""
        ...
