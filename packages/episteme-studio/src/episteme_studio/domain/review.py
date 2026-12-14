"""Domain models for the unified HITL /review triage workspace and staging ledger."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ReviewQueueKind = Literal[
    "conformal_borderline",
    "dialectical_conflict",
    "entity_resolution",
    "unmapped_predicates",
    "argument_harvesting",
    "eval_adjudication",
]

ReviewItemStatus = Literal["open", "staged", "resolved", "preserved"]

ReviewActionKind = Literal[
    "merge",
    "split",
    "invert_polarity",
    "retire_spurious",
    "map_predicate",
    "conformal_resolve",
    "harvest_warrant",
    "mark_paradigm_tension",
    "unstage",
]


def _utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(UTC)


class BDUProjection(BaseModel):
    """Neutral 3-state epistemic belief-disbelief-uncertainty projection.

    Attributes
    ----------
    b : float
        Belief / acceptance mass in ``[0, 1]``.
    d : float
        Disbelief / rejection mass in ``[0, 1]``.
    u : float
        Epistemic uncertainty / undecidability mass in ``[0, 1]``.
    worldview : str, default 'grounded'
        Dung extension semantics used for the projection.
    controversy_volatility : float, default 0.0
        D-QBAF controversy volatility score.
    """

    b: float = Field(ge=0.0, le=1.0)
    d: float = Field(ge=0.0, le=1.0)
    u: float = Field(ge=0.0, le=1.0)
    worldview: str = "grounded"
    controversy_volatility: float = 0.0


class ReviewEvidenceAnchor(BaseModel):
    """L1 span provenance anchor attached to a review queue item.

    Attributes
    ----------
    chunk_id : str
        Source chunk identifier.
    doc_id : str or None, optional
        Source document identifier for deep-linking.
    doc_title : str or None, optional
        Human-readable document title.
    text : str
        Excerpt or full chunk text.
    start_char : int or None, optional
        Optional inclusive character start offset.
    end_char : int or None, optional
        Optional exclusive character end offset.
    highlight_substring : str or None, optional
        Fallback substring to highlight when char offsets are absent.
    """

    chunk_id: str
    doc_id: str | None = None
    doc_title: str | None = None
    text: str
    start_char: int | None = None
    end_char: int | None = None
    highlight_substring: str | None = None


class StagedReviewOperation(BaseModel):
    """Non-destructive staged curation operation for a review item.

    Attributes
    ----------
    operation_id : str
        Deterministic operation identifier.
    item_id : str
        Target review queue item identifier.
    action : ReviewActionKind
        Selected curation action.
    queue : ReviewQueueKind
        Originating epistemic queue.
    target_ids : list of str, optional
        Affected node or edge identifiers.
    source_id : str or None, optional
        Source entity/atom ID for relation or pair operations.
    target_id : str or None, optional
        Target entity/atom ID for relation or pair operations.
    predicate : str or None, optional
        Original predicate label.
    mapped_predicate : str or None, optional
        Target canonical predicate when mapping an unmapped predicate.
    polarity : str or None, optional
        Updated polarity (e.g. ``'positive'``, ``'negative'``, ``'neutral'``).
    rationale : str or None, optional
        Optional reviewer rationale.
    reviewer_id : str, default 'studio-reviewer'
        Reviewer provenance identifier.
    staged_at : datetime
        UTC timestamp when the operation was staged.
    """

    operation_id: str
    item_id: str
    action: ReviewActionKind
    queue: ReviewQueueKind
    target_ids: list[str] = Field(default_factory=list)
    source_id: str | None = None
    target_id: str | None = None
    predicate: str | None = None
    mapped_predicate: str | None = None
    polarity: str | None = None
    rationale: str | None = None
    reviewer_id: str = "studio-reviewer"
    staged_at: datetime = Field(default_factory=_utc_now)


class ReviewQueueItem(BaseModel):
    """Typed HITL triage item projected in the pure read plane.

    Attributes
    ----------
    item_id : str
        Deterministic item identifier.
    run_id : str
        Target pipeline run identifier.
    queue : ReviewQueueKind
        Epistemic queue category.
    status : ReviewItemStatus, default 'open'
        Current triage state.
    title : str
        Concise human-readable title.
    rationale : str
        Epistemic rationale explaining why this item requires review.
    impact_score : float
        Deterministic priority score in ``[0, 1]``.
    is_t0_root : bool, default False
        Whether the item touches a foundational :math:`T_0` axiom root.
    conformal_set_size : int or None, optional
        Conformal prediction set cardinality :math:`|C(X)|`.
    conformal_set : list of str, optional
        Candidate labels in :math:`C(X)`.
    bdu : BDUProjection or None, optional
        Neutral 3-state :math:`\\langle B, D, U \\rangle` projection for conflicts.
    node_ids : list of str, optional
        Affected graph node identifiers for canvas pinning.
    edge_id : str or None, optional
        Affected graph edge identifier.
    predicate : str or None, optional
        Predicate label when applicable.
    frequency : int or None, optional
        Occurrence count (e.g., for unmapped predicates).
    evaluation_report_id : str or None, optional
        Linked evaluation report ID for ``eval_adjudication`` items.
    candidate_actions : list of ReviewActionKind, optional
        Supported curation actions for this item.
    evidence : list of ReviewEvidenceAnchor, optional
        Grounded L1 source anchors.
    staged_operation : StagedReviewOperation or None, optional
        Currently staged non-destructive operation, if any.
    """

    item_id: str
    run_id: str
    queue: ReviewQueueKind
    status: ReviewItemStatus = "open"
    title: str
    rationale: str
    impact_score: float = Field(ge=0.0, le=1.0)
    is_t0_root: bool = False
    conformal_set_size: int | None = None
    conformal_set: list[str] = Field(default_factory=list)
    bdu: BDUProjection | None = None
    node_ids: list[str] = Field(default_factory=list)
    edge_id: str | None = None
    predicate: str | None = None
    frequency: int | None = None
    evaluation_report_id: str | None = None
    candidate_actions: list[ReviewActionKind] = Field(default_factory=list)
    evidence: list[ReviewEvidenceAnchor] = Field(default_factory=list)
    staged_operation: StagedReviewOperation | None = None


class ReviewQueueCount(BaseModel):
    """Per-queue triage counters.

    Attributes
    ----------
    queue : ReviewQueueKind
        Epistemic queue identifier.
    open_count : int, default 0
        Number of open items.
    staged_count : int, default 0
        Number of staged items.
    resolved_count : int, default 0
        Number of resolved items.
    preserved_count : int, default 0
        Number of items preserved as paradigm tension.
    """

    queue: ReviewQueueKind
    open_count: int = 0
    staged_count: int = 0
    resolved_count: int = 0
    preserved_count: int = 0


class ReviewSummary(BaseModel):
    """Overview metrics and bottleneck highlights for a run's ``/review`` workspace.

    Attributes
    ----------
    run_id : str
        Target pipeline run identifier.
    total_open : int, default 0
        Total open items across all 6 queues.
    total_staged : int, default 0
        Total staged operations awaiting ledger export.
    total_resolved : int, default 0
        Total resolved items.
    total_preserved : int, default 0
        Total preserved paradigm tensions.
    high_impact_count : int, default 0
        Count of items with ``impact_score >= 0.7`` or ``is_t0_root``.
    staged_ledger_delta_count : int, default 0
        Number of effective ledger deltas in the staging buffer.
    krippendorff_alpha : float or None, optional
        Inter-annotator agreement when multi-reviewer records exist.
    queues : list of ReviewQueueCount, optional
        Per-queue breakdown across all 6 epistemic queues.
    top_bottlenecks : list of ReviewQueueItem, optional
        Highest-impact open items across queues.
    """

    run_id: str
    total_open: int = 0
    total_staged: int = 0
    total_resolved: int = 0
    total_preserved: int = 0
    high_impact_count: int = 0
    staged_ledger_delta_count: int = 0
    krippendorff_alpha: float | None = None
    queues: list[ReviewQueueCount] = Field(default_factory=list)
    top_bottlenecks: list[ReviewQueueItem] = Field(default_factory=list)


class ReviewQueuePage(BaseModel):
    """Paginated slice of review queue items.

    Attributes
    ----------
    run_id : str
        Target pipeline run identifier.
    items : list of ReviewQueueItem
        Projected items sorted deterministically by impact score.
    total : int
        Total matching items before pagination.
    next_cursor : str or None, optional
        Opaque cursor for the next page, if available.
    """

    run_id: str
    items: list[ReviewQueueItem] = Field(default_factory=list)
    total: int = 0
    next_cursor: str | None = None


class StagedReviewOperationInput(BaseModel):
    """Input payload to stage or unstage a single review operation.

    Attributes
    ----------
    item_id : str
        Target review queue item identifier.
    action : ReviewActionKind
        Selected curation action (``'unstage'`` removes staged state).
    queue : ReviewQueueKind
        Originating queue identifier.
    target_ids : list of str, optional
        Affected node/edge identifiers.
    source_id : str or None, optional
        Source entity/atom identifier.
    target_id : str or None, optional
        Target entity/atom identifier.
    predicate : str or None, optional
        Original predicate label.
    mapped_predicate : str or None, optional
        Canonical predicate target for mapping.
    polarity : str or None, optional
        Updated polarity value.
    rationale : str or None, optional
        Optional reviewer rationale.
    reviewer_id : str, default 'studio-reviewer'
        Reviewer provenance identifier.
    """

    item_id: str
    action: ReviewActionKind
    queue: ReviewQueueKind
    target_ids: list[str] = Field(default_factory=list)
    source_id: str | None = None
    target_id: str | None = None
    predicate: str | None = None
    mapped_predicate: str | None = None
    polarity: str | None = None
    rationale: str | None = None
    reviewer_id: str = "studio-reviewer"


class StageReviewRequest(BaseModel):
    """Batch request to stage or unstage non-destructive review operations.

    Attributes
    ----------
    operations : list of StagedReviewOperationInput
        Operations to apply to the run-scoped staging buffer.
    """

    operations: list[StagedReviewOperationInput] = Field(min_length=1)


class ReviewStagingState(BaseModel):
    """Current non-destructive staging buffer summary for a run.

    Attributes
    ----------
    run_id : str
        Target pipeline run identifier.
    staged_operations : list of StagedReviewOperation
        Active staged operations.
    must_link_count : int, default 0
        Number of staged ``must_link_entities`` pairs.
    cannot_link_count : int, default 0
        Number of staged ``cannot_link_entities`` pairs.
    relation_override_count : int, default 0
        Number of staged ``RelationOverride`` entries.
    modality_override_count : int, default 0
        Number of staged ``modality_overrides`` entries.
    predicate_alias_count : int, default 0
        Number of staged predicate mappings.
    preserved_tension_count : int, default 0
        Number of staged paradigm-tension preservations.
    """

    run_id: str
    staged_operations: list[StagedReviewOperation] = Field(default_factory=list)
    must_link_count: int = 0
    cannot_link_count: int = 0
    relation_override_count: int = 0
    modality_override_count: int = 0
    predicate_alias_count: int = 0
    preserved_tension_count: int = 0


class ExportCurationLedgerRequest(BaseModel):
    """Request to compile and export a versioned ``EpistemicCurationLedger``.

    Attributes
    ----------
    reviewer_id : str, default 'studio-reviewer'
        Reviewer identifier recorded in provenance.
    output_filename : str or None, optional
        Optional custom filename inside the run's curation export directory.
    trigger_replay : bool, default False
        Whether to request optional ``[worker]`` replay after export.
    """

    reviewer_id: str = "studio-reviewer"
    output_filename: str | None = None
    trigger_replay: bool = False


class ExportCurationLedgerResponse(BaseModel):
    """Result of exporting a versioned ``EpistemicCurationLedger`` artifact.

    Attributes
    ----------
    run_id : str
        Target pipeline run identifier.
    ledger_path : str
        Filesystem path to the exported ledger JSON.
    ledger_fingerprint : str
        Deterministic SHA-256 fingerprint of the exported ledger.
    ledger : dict of str to Any
        Serialized ``EpistemicCurationLedger`` payload.
    operation_count : int
        Number of staged operations compiled into the ledger.
    """

    run_id: str
    ledger_path: str
    ledger_fingerprint: str
    ledger: dict[str, Any]
    operation_count: int
