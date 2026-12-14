"""FastAPI router for the unified HITL /review workspace and staging ledger."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from episteme_studio.api.deps import (
    get_evaluation_service,
    get_review_service,
    get_settings,
)
from episteme_studio.api.errors import (
    StudioProblemException,
    WorkerExtraRequiredException,
)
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
from episteme_studio.services.evaluation_service import EvaluationService
from episteme_studio.services.review_service import ReviewService
from episteme_studio.settings import StudioSettings

router = APIRouter(prefix="/api/runs/{run_id}/review", tags=["review"])


def _ensure_writable(settings: StudioSettings) -> None:
    """Reject mutations when Studio is running in read-only mode."""
    if settings.read_only:
        raise StudioProblemException(
            type="read-only-mode",
            title="Read-Only Mode",
            status=403,
            detail="Staging and ledger exports are disabled in read-only mode.",
        )


def _run_not_found(run_id: str) -> StudioProblemException:
    """Build a 404 RFC 9457 exception for an unknown run."""
    return StudioProblemException(
        type="run-not-found",
        title="Run Not Found",
        status=404,
        detail=f"Run '{run_id}' could not be located.",
    )


@router.get("/summary", response_model=ReviewSummary)
async def get_review_summary(
    run_id: str,
    service: ReviewService = Depends(get_review_service),
) -> ReviewSummary:
    """Return per-queue open/staged/resolved counts and top bottlenecks."""
    try:
        return service.get_review_summary(run_id)
    except KeyError as exc:
        raise _run_not_found(run_id) from exc


@router.get("/items", response_model=ReviewQueuePage)
async def list_review_items(
    run_id: str,
    queue: ReviewQueueKind | None = Query(default=None),
    status: ReviewItemStatus | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    service: ReviewService = Depends(get_review_service),
) -> ReviewQueuePage:
    """Return prioritized review queue items with L1 anchors and ⟨B,D,U⟩ projections."""
    try:
        return service.list_review_items(
            run_id=run_id,
            queue=queue,
            status=status,
            cursor=cursor,
            limit=limit,
        )
    except KeyError as exc:
        raise _run_not_found(run_id) from exc


@router.get("/staging", response_model=ReviewStagingState)
async def get_review_staging(
    run_id: str,
    service: ReviewService = Depends(get_review_service),
) -> ReviewStagingState:
    """Return the current non-destructive staging buffer for a run."""
    try:
        return service.get_staging_state(run_id)
    except KeyError as exc:
        raise _run_not_found(run_id) from exc


@router.post("/stage", response_model=ReviewStagingState)
async def stage_review_operations(
    run_id: str,
    request: StageReviewRequest,
    service: ReviewService = Depends(get_review_service),
    settings: StudioSettings = Depends(get_settings),
) -> ReviewStagingState:
    """Stage or unstage non-destructive curation operations for a run."""
    _ensure_writable(settings)
    try:
        return service.stage_operations(run_id, request)
    except KeyError as exc:
        raise _run_not_found(run_id) from exc


@router.post("/export-ledger", response_model=ExportCurationLedgerResponse)
async def export_review_ledger(
    run_id: str,
    request: ExportCurationLedgerRequest,
    service: ReviewService = Depends(get_review_service),
    evaluation_service: EvaluationService = Depends(get_evaluation_service),
    settings: StudioSettings = Depends(get_settings),
) -> ExportCurationLedgerResponse:
    """Export staged operations as a deterministic EpistemicCurationLedger JSON."""
    _ensure_writable(settings)
    if request.trigger_replay and evaluation_service.worker is None:
        raise WorkerExtraRequiredException(
            "Triggering replay from an exported curation ledger"
        )
    try:
        return service.export_ledger(run_id, request)
    except KeyError as exc:
        raise _run_not_found(run_id) from exc
