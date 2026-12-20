"""Pure, immutable evaluation, alignment, telemetry, and comparison contracts.

Zero-I/O Pydantic v2 schemas shared across ``episteme-contracts``,
``episteme-eval``, ``episteme-pipeline``, ``episteme-studio``, and opt-in
evaluation plugins.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from episteme_contracts.domain import L2Triple, TextAnchor
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.runs import RunUsageSummary

PromptRegime = Literal["zero_tuning_schema_only", "dev_adapted_prompt"]


def _utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class EvaluationDomain(StrEnum):
    """Canonical evaluation domains separating pipeline layers and abstractions."""

    SPAN_GROUNDING = "span_grounding"
    KNOWLEDGE_GRAPH = "knowledge_graph"
    ARGUMENT_HYPERGRAPH = "argument_hypergraph"
    THEORY_NET = "theory_net"
    VERIFICATION_CASCADE = "verification_cascade"
    EXTRINSIC_RETRIEVAL = "extrinsic_retrieval"
    DIACHRONIC_DYNAMICS = "diachronic_dynamics"
    SYSTEM_PERFORMANCE = "system_performance"


class ConfidenceInterval(BaseModel):
    """Statistical confidence interval summarizing uncertainty over runs or clusters.

    Attributes
    ----------
    lower : float
        Lower confidence bound.
    upper : float
        Upper confidence bound.
    confidence_level : float, default 0.95
        Nominal coverage probability in ``(0, 1)``.
    method : {"paired_bootstrap", "bca_bootstrap", "multi_seed_t", "cluster_bootstrap", "clopper_pearson"}, default "paired_bootstrap"
        Resampling or exact parametric estimation method.
    resamples : int, default 10000
        Number of bootstrap resamples when applicable (``0`` for exact methods).
    low_power : bool, default False
        ``True`` when cluster sample size falls below the statistical power threshold
        (e.g., ``N < 20``).
    """

    model_config = ConfigDict(frozen=True)

    lower: float
    upper: float
    confidence_level: float = 0.95
    method: Literal[
        "paired_bootstrap",
        "bca_bootstrap",
        "multi_seed_t",
        "cluster_bootstrap",
        "clopper_pearson",
    ] = "paired_bootstrap"
    resamples: int = 10_000
    low_power: bool = False


class MetricValue(BaseModel):
    """Immutable scalar evaluation metric with domain scope and uncertainty bounds.

    Attributes
    ----------
    name : str
        Canonical metric identifier (e.g., ``"strict_f1"``, ``"ece"``).
    domain : EvaluationDomain
        Evaluation domain preventing cross-domain metric aliasing.
    value : float
        Observed scalar value.
    higher_is_better : bool, default True
        Whether larger values indicate superior performance.
    unit : str, default "ratio"
        Measurement unit (e.g., ``"ratio"``, ``"seconds"``, ``"usd"``).
    std_dev : float or None, optional
        Multi-seed or cluster standard deviation, when computed.
    ci : ConfidenceInterval or None, optional
        Confidence interval around ``value``.
    threshold : float or None, optional
        Optional quality-gate threshold.
    passes_threshold : bool or None, optional
        Whether ``value`` satisfies ``threshold``.
    sample_size : int or None, optional
        Number of independent evaluation units or clusters.
    low_power : bool, default False
        Guardrail flag indicating insufficient sample size (``N < 20``).
    """

    model_config = ConfigDict(frozen=True)

    name: str
    domain: EvaluationDomain
    value: float
    higher_is_better: bool = True
    unit: str = "ratio"
    std_dev: float | None = None
    ci: ConfidenceInterval | None = None
    threshold: float | None = None
    passes_threshold: bool | None = None
    sample_size: int | None = None
    low_power: bool = False


class AlignmentStatus(StrEnum):
    """Classification of a predicted-to-reference correspondence pair."""

    EXACT = "exact"
    SOFT_MATCH = "soft_match"
    CURATED_MATCH = "curated_match"
    BORDERLINE = "borderline"
    SPURIOUS = "spurious"
    GROUNDED_OWA_SURPLUS = "grounded_owa_surplus"
    SPLIT_PARTITION = "split_partition"
    OMITTED = "omitted"


class NodeAlignment(BaseModel):
    """Single predicted-to-reference node correspondence entry.

    Attributes
    ----------
    pred_id : str or None, optional
        Predicted node identifier (``None`` for ``OMITTED``).
    ref_id : str or None, optional
        Reference node identifier (``None`` for ``SPURIOUS`` or OWA surplus).
    similarity : float, default 0.0
        Pairwise similarity score in ``[0.0, 1.0]``.
    status : AlignmentStatus
        Alignment classification status.
    grounding_status : {"grounded", "ungrounded", "unchecked"}, default "unchecked"
        Open-world grounding sieve outcome for unmatched predictions.
    component_breakdown : dict of str to float, optional
        Per-feature similarity breakdown (e.g., surface, embedding, span IoU).
    """

    model_config = ConfigDict(frozen=True)

    pred_id: str | None = None
    ref_id: str | None = None
    similarity: float = 0.0
    status: AlignmentStatus
    grounding_status: Literal["grounded", "ungrounded", "unchecked"] = "unchecked"
    component_breakdown: dict[str, float] = Field(default_factory=dict)


def l2_triple_edge_key(triple: L2Triple) -> str:
    """Return canonical deterministic edge key for an :class:`L2Triple`.

    Parameters
    ----------
    triple : L2Triple
        Layer-2 triple whose scope, endpoints, and predicate identify the edge.

    Returns
    -------
    str
        Canonical edge key string ``l2::<scope>::<subject>::<PREDICATE>::<object>``.
    """
    return (
        f"l2::{triple.scope}::{triple.subject_id}::"
        f"{triple.predicate.strip().upper()}::{triple.object_id}"
    )


class EdgeAlignment(BaseModel):
    """Higher-order predicted-to-reference edge or hyperedge correspondence entry.

    Supports both binary triples, conjunctive multi-premise ``TheoryRelation``
    hyperedges, and second-order undercutting/backing edges targeting another
    inference edge (``target_kind="edge"``).

    Attributes
    ----------
    pred_edge_key : str or None, optional
        Canonical key identifying the predicted edge or hyperedge.
    ref_edge_key : str or None, optional
        Canonical key identifying the reference edge or hyperedge.
    pred_premise_ids : tuple of str, optional
        Ordered predicted premise node identifiers.
    pred_target_id : str or None, optional
        Predicted target node or target relation identifier.
    ref_premise_ids : tuple of str, optional
        Ordered reference premise node identifiers.
    ref_target_id : str or None, optional
        Reference target node or target relation identifier.
    target_kind : {"node", "edge"}, default "node"
        Whether the edge targets a node (Pass 2a) or another edge (Pass 2b).
    pred_relation : str or None, optional
        Predicted relation label.
    ref_relation : str or None, optional
        Reference relation label.
    similarity : float, default 0.0
        Pairwise similarity score in ``[0.0, 1.0]``.
    polarity_concordant : bool or None, optional
        Whether predicted and reference epistemic polarities agree.
    scope : {"local", "global"} or None, optional
        Optional Layer-2/Layer-3 triple scope (``"local"`` or ``"global"``).
    status : AlignmentStatus
        Alignment classification status.
    grounding_status : {"grounded", "ungrounded", "unchecked"}, default "unchecked"
        Open-world grounding sieve outcome for unmatched predictions.
    """

    model_config = ConfigDict(frozen=True)

    pred_edge_key: str | None = None
    ref_edge_key: str | None = None
    pred_premise_ids: tuple[str, ...] = ()
    pred_target_id: str | None = None
    ref_premise_ids: tuple[str, ...] = ()
    ref_target_id: str | None = None
    target_kind: Literal["node", "edge"] = "node"
    pred_relation: str | None = None
    ref_relation: str | None = None
    similarity: float = 0.0
    polarity_concordant: bool | None = None
    scope: Literal["local", "global"] | None = None
    status: AlignmentStatus
    grounding_status: Literal["grounded", "ungrounded", "unchecked"] = "unchecked"


_MATCHED_STATUSES = frozenset(
    {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
)


class AttributeFieldAgreement(BaseModel):
    """Per-attribute Pass-3 agreement and residual breakdown across aligned items.

    Attributes
    ----------
    field_name : str
        Canonical node or edge attribute name (e.g., ``"intensional_mode"``).
    exact_agreement_rate : float, default 0.0
        Fraction of compared aligned pairs matching exactly on ``field_name``.
    matched_count : int, default 0
        Number of aligned pairs with matching attribute values.
    total_compared : int, default 0
        Total number of aligned pairs compared on ``field_name``.
    residual_counts : dict of str to int, optional
        Frequency counts of observed mismatch pairs (e.g., ``"asserted->attributed"``).
    """

    model_config = ConfigDict(frozen=True)

    field_name: str
    exact_agreement_rate: float = 0.0
    matched_count: int = 0
    total_compared: int = 0
    residual_counts: dict[str, int] = Field(default_factory=dict)


class AttributeAgreementMatrix(BaseModel):
    """Pass-3 property-graph attribute fidelity matrix with aligned coverage recall.

    Attributes
    ----------
    aligned_coverage_recall : float, default 0.0
        Fraction of reference items covered by the underlying bipartite alignment.
    node_fields : dict of str to AttributeFieldAgreement, optional
        Per-attribute agreement breakdown across aligned node pairs.
    edge_fields : dict of str to AttributeFieldAgreement, optional
        Per-attribute agreement breakdown across aligned edge pairs.
    overall_agreement : float, default 0.0
        Aggregate attribute agreement across all compared node and edge fields.
    """

    model_config = ConfigDict(frozen=True)

    aligned_coverage_recall: float = 0.0
    node_fields: dict[str, AttributeFieldAgreement] = Field(default_factory=dict)
    edge_fields: dict[str, AttributeFieldAgreement] = Field(default_factory=dict)
    overall_agreement: float = 0.0


class GraphAlignment(BaseModel):
    """Canonical 1-to-1 bipartite correspondence shared across all evaluators and Studio.

    Attributes
    ----------
    alignment_id : str
        Deterministic identifier of this alignment artifact.
    run_id : str
        Evaluated pipeline run identifier.
    dataset_id : str
        Reference dataset identifier.
    domain : EvaluationDomain
        Evaluation domain scoped by this alignment.
    aligner_fingerprint : str
        Deterministic fingerprint of the aligner configuration.
    curation_ledger_fingerprint : str or None, optional
        Fingerprint of the curation ledger applied during alignment, if any.
    node_alignments : tuple of NodeAlignment, optional
        Pass-1 bipartite node correspondence entries.
    edge_alignments : tuple of EdgeAlignment, optional
        Pass-2a/2b graph-consistent edge and hyperedge correspondence entries.
    standalone_edge_alignments : tuple of EdgeAlignment, optional
        Standalone contextualized triple alignment entries (decoupled from node linking).
    unthresholded_edge_alignments : tuple of EdgeAlignment, optional
        Threshold-free optimal bipartite edge assignment for continuous Soft F1.
    unthresholded_standalone_edge_alignments : tuple of EdgeAlignment, optional
        Threshold-free standalone contextualized triple assignment for continuous Soft F1.
    attribute_agreement : AttributeAgreementMatrix or None, optional
        Pass-3 property-graph attribute agreement matrix with residuals and coverage recall.
    directionality_inversion_rate : float, default 0.0
        Fraction of predicted asymmetric edges matching a reversed reference edge.
    edge_key_aliases : dict of str to str, optional
        Mapping from deduplicated mirror or 2-hop constituent edge keys to
        their canonical ``pred_edge_key`` in ``edge_alignments``.
    """

    model_config = ConfigDict(frozen=True)

    alignment_id: str
    run_id: str
    dataset_id: str
    domain: EvaluationDomain
    aligner_fingerprint: str
    curation_ledger_fingerprint: str | None = None
    node_alignments: tuple[NodeAlignment, ...] = ()
    edge_alignments: tuple[EdgeAlignment, ...] = ()
    standalone_edge_alignments: tuple[EdgeAlignment, ...] = ()
    unthresholded_edge_alignments: tuple[EdgeAlignment, ...] = ()
    unthresholded_standalone_edge_alignments: tuple[EdgeAlignment, ...] = ()
    attribute_agreement: AttributeAgreementMatrix | None = None
    directionality_inversion_rate: float = 0.0
    edge_key_aliases: dict[str, str] = Field(default_factory=dict)

    def ref_id_for_pred(self, pred_id: str) -> str | None:
        """Return the matched reference node ID for ``pred_id``, if matched.

        Parameters
        ----------
        pred_id : str
            Predicted node identifier.

        Returns
        -------
        str or None
            Aligned reference identifier for matched/curated/split entries, or ``None``.
        """
        for entry in self.node_alignments:
            if (
                entry.pred_id == pred_id
                and entry.ref_id is not None
                and entry.status
                in {
                    AlignmentStatus.EXACT,
                    AlignmentStatus.SOFT_MATCH,
                    AlignmentStatus.CURATED_MATCH,
                    AlignmentStatus.SPLIT_PARTITION,
                }
            ):
                return entry.ref_id
        return None

    def pred_id_for_ref(self, ref_id: str) -> str | None:
        """Return the matched predicted node ID for ``ref_id``, if matched.

        Parameters
        ----------
        ref_id : str
            Reference node identifier.

        Returns
        -------
        str or None
            Aligned predicted node identifier, or ``None``.
        """
        for entry in self.node_alignments:
            if (
                entry.ref_id == ref_id
                and entry.pred_id is not None
                and entry.status in _MATCHED_STATUSES
            ):
                return entry.pred_id
        return None

    def is_matched_pred_node(self, pred_id: str) -> bool:
        """Return ``True`` if ``pred_id`` is matched to a reference node.

        Parameters
        ----------
        pred_id : str
            Predicted node identifier.

        Returns
        -------
        bool
            ``True`` when ``pred_id`` has a matched alignment status.
        """
        return any(
            entry.pred_id == pred_id
            and entry.ref_id is not None
            and entry.status in _MATCHED_STATUSES
            for entry in self.node_alignments
        )

    def is_matched_pred_edge(self, pred_edge_key: str) -> bool:
        """Return ``True`` if ``pred_edge_key`` is matched to a reference edge.

        Parameters
        ----------
        pred_edge_key : str
            Predicted edge or hyperedge key (or deduplicated/2-hop alias key).

        Returns
        -------
        bool
            ``True`` when ``pred_edge_key`` (or its canonical alias) has a matched alignment status.
        """
        resolved_key = self.edge_key_aliases.get(pred_edge_key, pred_edge_key)
        return any(
            entry.pred_edge_key == resolved_key
            and entry.ref_edge_key is not None
            and entry.status in _MATCHED_STATUSES
            for entry in self.edge_alignments
        )

    def node_status_for_pred(self, pred_id: str) -> AlignmentStatus | None:
        """Return the :class:`AlignmentStatus` recorded for ``pred_id``, if present.

        Parameters
        ----------
        pred_id : str
            Predicted node identifier.

        Returns
        -------
        AlignmentStatus or None
            Alignment classification status for ``pred_id``, or ``None`` if absent.
        """
        for entry in self.node_alignments:
            if entry.pred_id == pred_id:
                return entry.status
        return None

    def edge_status_for_pred(self, pred_edge_key: str) -> AlignmentStatus | None:
        """Return the :class:`AlignmentStatus` recorded for ``pred_edge_key``, if present.

        Parameters
        ----------
        pred_edge_key : str
            Predicted edge or hyperedge key (or deduplicated/2-hop alias key).

        Returns
        -------
        AlignmentStatus or None
            Alignment classification status for ``pred_edge_key``, or ``None`` if absent.
        """
        resolved_key = self.edge_key_aliases.get(pred_edge_key, pred_edge_key)
        for entry in self.edge_alignments:
            if entry.pred_edge_key == resolved_key:
                return entry.status
        return None


class CostLatencyProfile(BaseModel):
    """Run-level compute, token, cache, memory, and latency profile.

    Attributes
    ----------
    wall_clock_seconds : float, default 0.0
        End-to-end wall-clock runtime in seconds.
    stage_latencies_seconds : dict of str to float, optional
        Per-stage latencies keyed by stage name.
    billed_prompt_tokens : int, default 0
        Actual billed prompt tokens on non-cached LLM calls.
    billed_completion_tokens : int, default 0
        Actual billed completion tokens on non-cached LLM calls.
    cached_prompt_tokens : int, default 0
        Logical prompt tokens served from LLM disk cache.
    cached_completion_tokens : int, default 0
        Logical completion tokens served from LLM disk cache.
    prompt_tokens : int, default 0
        Logical total prompt tokens (``billed + cached``).
    completion_tokens : int, default 0
        Logical total completion tokens (``billed + cached``).
    cached_llm_hits : int, default 0
        Count of cached LLM responses served.
    estimated_billed_cost_usd : float, default 0.0
        Estimated provider spend in USD on non-cached calls.
    estimated_total_cost_usd : float, default 0.0
        Estimated logical cost in USD across billed and cached calls.
    peak_memory_mb : float or None, optional
        Peak resident/traced memory footprint in MiB, if recorded.
    system1_fast_exit_rate : float or None, optional
        Fraction of System-1 decisions exiting without LLM escalation.
    lean_kernel_seconds : float or None, optional
        Total Lean 4 kernel checking duration in seconds (Phase B).
    """

    model_config = ConfigDict(frozen=True)

    wall_clock_seconds: float = 0.0
    stage_latencies_seconds: dict[str, float] = Field(default_factory=dict)
    billed_prompt_tokens: int = 0
    billed_completion_tokens: int = 0
    cached_prompt_tokens: int = 0
    cached_completion_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_llm_hits: int = 0
    estimated_billed_cost_usd: float = 0.0
    estimated_total_cost_usd: float = 0.0
    peak_memory_mb: float | None = None
    system1_fast_exit_rate: float | None = None
    lean_kernel_seconds: float | None = None

    @classmethod
    def from_usage_summary(
        cls,
        summary: RunUsageSummary,
        *,
        wall_clock_seconds: float = 0.0,
        peak_memory_mb: float | None = None,
        system1_fast_exit_rate: float | None = None,
        lean_kernel_seconds: float | None = None,
    ) -> CostLatencyProfile:
        """Construct a :class:`CostLatencyProfile` from a :class:`RunUsageSummary`.

        Parameters
        ----------
        summary : RunUsageSummary
            Persisted run usage telemetry summary.
        wall_clock_seconds : float, default 0.0
            Total wall-clock run duration in seconds.
        peak_memory_mb : float or None, optional
            Peak memory footprint in MiB.
        system1_fast_exit_rate : float or None, optional
            System-1 fast-exit rate from ``RunManifest.decision_metrics``.
        lean_kernel_seconds : float or None, optional
            Lean kernel checking duration in seconds.

        Returns
        -------
        CostLatencyProfile
            Hydrated cost and latency profile.
        """
        resolved_wall = (
            wall_clock_seconds
            if wall_clock_seconds > 0.0
            else sum(summary.stage_latencies_seconds.values())
        )
        return cls(
            wall_clock_seconds=resolved_wall,
            stage_latencies_seconds=dict(summary.stage_latencies_seconds),
            billed_prompt_tokens=summary.billed_prompt_tokens,
            billed_completion_tokens=summary.billed_completion_tokens,
            cached_prompt_tokens=summary.cached_prompt_tokens,
            cached_completion_tokens=summary.cached_completion_tokens,
            prompt_tokens=summary.prompt_tokens,
            completion_tokens=summary.completion_tokens,
            cached_llm_hits=summary.cached_llm_hits,
            estimated_billed_cost_usd=summary.estimated_billed_cost_usd,
            estimated_total_cost_usd=summary.estimated_total_cost_usd,
            peak_memory_mb=peak_memory_mb,
            system1_fast_exit_rate=system1_fast_exit_rate,
            lean_kernel_seconds=lean_kernel_seconds,
        )


class ConformalDecisionRecord(BaseModel):
    """Persisted per-item conformal triage record for offline ``CascadeView`` hydration.

    Attributes
    ----------
    record_id : str
        Deterministic identifier for this decision record.
    phase_key : str
        Canonical machine key of the pipeline stage emitting the decision.
    task_id : str
        Mondrian task identifier (e.g., ``"p2_linking"``, ``"p4_arc"``).
    document_id : str or None, optional
        Originating document/cluster identifier for document-cluster bootstrap
        and 1-per-document Clopper-Pearson bounds.
    language : str or None, optional
        Mondrian language stratum code (e.g., ``"de"``, ``"en"``).
    item_id : str
        Deterministic hash or identifier of the evaluated item.
    prediction_set : tuple of str, optional
        Conformal prediction set :math:`C(X)`.
    selected_value : str or None, optional
        Primary selected option or class label.
    class_probability : float, default 0.0
        Softmax probability of the selected class.
    empirical_accuracy : float, default 0.0
        Calibrated empirical accuracy score.
    fast_exit : bool, default False
        Whether the item fast-exited without System-2 LLM escalation.
    audited : bool, default False
        Whether the item was selected for deterministic stochastic auditing.
    propensity_score : float, default 1.0
        Audit/observation propensity score for IPW estimation.
    escalated_to_system2 : bool, default False
        Whether the item was routed to System-2 verification/fallback.
    """

    model_config = ConfigDict(frozen=True)

    record_id: str
    phase_key: str
    task_id: str
    document_id: str | None = None
    language: str | None = None
    item_id: str
    prediction_set: tuple[str, ...] = ()
    selected_value: str | None = None
    class_probability: float = 0.0
    empirical_accuracy: float = 0.0
    fast_exit: bool = False
    audited: bool = False
    propensity_score: float = Field(default=1.0, gt=0.0, le=1.0)
    escalated_to_system2: bool = False


class UncensoredCascadeItem(BaseModel):
    """Single 100%-Oracle or 100%-System-2 ground-truth observation for cascade scoring.

    Pairs with a persisted :class:`ConformalDecisionRecord` so false-accept errors
    inside fast-exited singletons (:math:`|C(X)| = 1, \\hat{Y} \\ne Y^*`) are measured
    directly without production censoring bias.

    Attributes
    ----------
    item_id : str
        Deterministic item identifier matching ``ConformalDecisionRecord.item_id``.
    true_label : str
        Oracle or System-2 ground-truth class label :math:`Y^*`.
    document_id : str or None, optional
        Document/cluster identifier for document-cluster bootstrap, 1-per-doc
        Clopper-Pearson bounds, and document-disjoint split checks.
    topic_id : str or None, optional
        Topic or corpus-cluster identifier for topic-disjoint split enforcement.
    phase_key : str or None, optional
        Optional canonical stage key disambiguating item IDs across stages.
    task_id : str or None, optional
        Optional Mondrian task identifier (e.g., ``"p2_linking"``, ``"p4_arc"``).
    language : str or None, optional
        Optional Mondrian language stratum code (e.g., ``"de"``, ``"en"``).
    expected_route : str or None, optional
        Optional gold triage or ``EpistemicNodeRouter`` class label (e.g.,
        ``"fast_exit"``, ``"escalate_to_system2"``, ``"FORMAL_CASCADE"``).
    evidence_grounded : bool or None, optional
        Optional grounding flag enabling 2x2 :class:`ReasoningFaithfulnessMatrix`
        diagnostics on triage/router decisions.
    """

    model_config = ConfigDict(frozen=True)

    item_id: str
    true_label: str
    document_id: str | None = None
    topic_id: str | None = None
    phase_key: str | None = None
    task_id: str | None = None
    language: str | None = None
    expected_route: str | None = None
    evidence_grounded: bool | None = None


class UncensoredCascadeReference(BaseModel):
    """100%-Oracle / 100%-System-2 holdout reference split for conformal cascades.

    Enforces document- and topic-disjointness between calibration (:math:`D_{\\text{cal}}`)
    and test (:math:`D_{\\text{test}}`) splits while supplying stage/stratum significance
    allocations and calibration split sizes for conditional-on-:math:`D_{\\text{cal}}`
    Beta variance reporting (Vovk, 2012; Angelopoulos & Bates, 2023).

    Attributes
    ----------
    items : tuple of UncensoredCascadeItem, optional
        Uncensored ground-truth oracle observations covering the test split.
    calibration_document_ids : frozenset of str, optional
        Document identifiers used in :math:`D_{\\text{cal}}` (must be disjoint from test).
    calibration_topic_ids : frozenset of str, optional
        Topic identifiers used in :math:`D_{\\text{cal}}` (must be disjoint from test).
    calibration_size : int or None, optional
        Global calibration split size :math:`n_{\\text{cal}}` for Beta calibration-variance
        reporting.
    stratum_calibration_sizes : dict of str to int, optional
        Optional per-stratum calibration sizes keyed by stratum identifier.
    target_alpha : float, default 0.05
        Default significance target :math:`\\alpha \\in (0, 1)`.
    stage_alphas : dict of str to float, optional
        Optional Bonferroni/risk-budget allocated per-stage or per-task :math:`\\alpha_k`.
    stratum_alphas : dict of str to float, optional
        Optional explicit per-stratum significance targets :math:`\\alpha_g`.
    calibration_dataset_sha256 : str or None, optional
        Optional SHA-256 fingerprint of :math:`D_{\\text{cal}}` for provenance.
    router_labels : tuple of str, optional
        Optional ordered vocabulary for ``EpistemicNodeRouter`` / triage confusion matrices.
    """

    model_config = ConfigDict(frozen=True)

    items: tuple[UncensoredCascadeItem, ...] = ()
    calibration_document_ids: frozenset[str] = Field(default_factory=frozenset)
    calibration_topic_ids: frozenset[str] = Field(default_factory=frozenset)
    calibration_size: int | None = Field(default=None, ge=0)
    stratum_calibration_sizes: dict[str, int] = Field(default_factory=dict)
    target_alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    stage_alphas: dict[str, float] = Field(default_factory=dict)
    stratum_alphas: dict[str, float] = Field(default_factory=dict)
    calibration_dataset_sha256: str | None = None
    router_labels: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_alpha_and_calibration_bounds(self) -> UncensoredCascadeReference:
        """Verify per-stage/stratum alphas lie strictly in ``(0, 1)`` and sizes are non-negative."""
        for key, alpha_val in self.stage_alphas.items():
            if not (0.0 < float(alpha_val) < 1.0):
                raise ValueError(
                    f"stage_alphas[{key!r}] must lie strictly in (0, 1), got {alpha_val}"
                )
        for key, alpha_val in self.stratum_alphas.items():
            if not (0.0 < float(alpha_val) < 1.0):
                raise ValueError(
                    f"stratum_alphas[{key!r}] must lie strictly in (0, 1), got {alpha_val}"
                )
        for key, n_cal in self.stratum_calibration_sizes.items():
            if int(n_cal) < 0:
                raise ValueError(
                    f"stratum_calibration_sizes[{key!r}] must be >= 0, got {n_cal}"
                )
        return self


class MondrianStratumCoverage(BaseModel):
    """Per-stratum Mondrian conformal coverage summary with support and cluster guards.

    Attributes
    ----------
    stratum_key : str
        Canonical stratum key (e.g., ``"lang=de"``, ``"task=p4_arc"``,
        ``"task=p4_arc|lang=de"``).
    axis : {"language", "task", "task_language", "phase"}
        Stratification axis represented by this stratum.
    sample_size : int
        Number of evaluated test items :math:`n_g` in this stratum.
    document_count : int
        Number of distinct document clusters :math:`N_{\\text{doc}, g}` in this stratum.
    target_alpha : float
        Allocated target miscoverage level :math:`\\alpha_g`.
    empirical_miscoverage : float
        Observed uncensored miscoverage rate :math:`\\hat{R}_g`.
    coverage_gap : float
        Non-negative coverage shortfall :math:`\\max(0, \\hat{R}_g - \\alpha_g)`.
    singleton_fast_exit_rate : float, default 0.0
        Fraction of stratum items fast-exiting as singletons.
    false_accept_rate : float, default 0.0
        Conditional error rate among fast-exited singletons in this stratum.
    cluster_ci : ConfidenceInterval or None, optional
        Document-cluster block bootstrap CI on :math:`\\hat{R}_g`.
    clopper_pearson_ci : ConfidenceInterval or None, optional
        Exact Clopper-Pearson binomial CI on the independent 1-item-per-document subsample.
    low_power : bool, default False
        ``True`` when :math:`n_g < n_{\\min}` so underpowered strata are excluded from
        the worst-stratum Mondrian coverage gap.
    calibration_variance : dict of str to (float or int) or None, optional
        Optional conditional-on-:math:`D_{\\text{cal}}` Beta calibration variance
        summary when ``stratum_calibration_sizes`` supplies :math:`n_{\\text{cal}, g}`.
    """

    model_config = ConfigDict(frozen=True)

    stratum_key: str
    axis: Literal["language", "task", "task_language", "phase"]
    sample_size: int
    document_count: int
    target_alpha: float
    empirical_miscoverage: float
    coverage_gap: float
    singleton_fast_exit_rate: float = 0.0
    false_accept_rate: float = 0.0
    cluster_ci: ConfidenceInterval | None = None
    clopper_pearson_ci: ConfidenceInterval | None = None
    low_power: bool = False
    calibration_variance: dict[str, float | int] | None = None


class ProvenanceBinding(BaseModel):
    """Cryptographic provenance binding an evaluation report to run & dataset lineage.

    Attributes
    ----------
    run_id : str
        Evaluated pipeline run identifier.
    code_version : str or None, optional
        Package/git revision identifier.
    schema_version : str or None, optional
        Active ``SchemaConfig`` version string.
    input_fingerprint : str or None, optional
        Combined input source + curation ledger fingerprint.
    config_fingerprint : str or None, optional
        Global configuration fingerprint from ``RunManifest``.
    method_fingerprints : dict of str to str, optional
        Component method fingerprints from ``RunManifest``.
    prompts_fingerprints : dict of str to str, optional
        Prompt bundle fingerprints from ``RunManifest``.
    post_forward_lineage_fingerprints : dict of str to str, optional
        Post-forward stage lineage fingerprints from ``RunManifest``.
    curation_ledger_fingerprint : str or None, optional
        Active HITL curation ledger fingerprint.
    signature_ledger_fingerprint : str or None, optional
        Active formal signature ledger fingerprint (Phase B).
    dataset_fingerprint : str or None, optional
        Reference dataset content fingerprint.
    evaluator_fingerprints : dict of str to str, optional
        Mapping of evaluator name to deterministic SHA-256 fingerprint.
    evaluation_regime : {"oracle_span", "full_document_haystack", "reference_free"}, default "full_document_haystack"
        Input regime under which predictions were generated.
    completeness_regime : {"exhaustive_cwa", "core_only_owa"}, default "exhaustive_cwa"
        Closed-world vs. core-only open-world completeness assumption.
    authoritative : bool, default True
        ``False`` when run lineage or ``usage_summary`` is missing/external.
    prompt_regime : PromptRegime or None, optional
        Declared benchmark prompting regime (``"zero_tuning_schema_only"`` or
        ``"dev_adapted_prompt"``).
    episteme_prompt_fp : str or None, optional
        Aggregate SHA-256 fingerprint of the Episteme prompt bundle.
    baseline_prompt_fp : str or None, optional
        Aggregate SHA-256 fingerprint of the paired Tier-1 baseline prompt bundle.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    code_version: str | None = None
    schema_version: str | None = None
    input_fingerprint: str | None = None
    config_fingerprint: str | None = None
    method_fingerprints: dict[str, str] = Field(default_factory=dict)
    prompts_fingerprints: dict[str, str] = Field(default_factory=dict)
    post_forward_lineage_fingerprints: dict[str, str] = Field(default_factory=dict)
    curation_ledger_fingerprint: str | None = None
    signature_ledger_fingerprint: str | None = None
    dataset_fingerprint: str | None = None
    evaluator_fingerprints: dict[str, str] = Field(default_factory=dict)
    evaluation_regime: Literal[
        "oracle_span", "full_document_haystack", "reference_free"
    ] = "full_document_haystack"
    completeness_regime: Literal["exhaustive_cwa", "core_only_owa"] = "exhaustive_cwa"
    authoritative: bool = True
    prompt_regime: PromptRegime | None = None
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None


class ConfusionMatrixResult(BaseModel):
    """Conditioned and unconditioned multiclass confusion matrix evaluation result.

    Attributes
    ----------
    task_name : str
        Classification task identifier (e.g., ``"entity_type"``, ``"acc"``, ``"arc"``).
    labels : tuple of str
        Ordered canonical class labels :math:`(c_1, \\dots, c_K)`.
    matrix : tuple of tuple of int
        Conditioned :math:`K \\times K` confusion matrix over aligned items.
    unconditioned_labels : tuple of str, optional
        Ordered :math:`K + 2` labels including ``OMITTED`` and ``SPURIOUS`` margins.
    unconditioned_matrix : tuple of tuple of int, optional
        Unconditioned :math:`(K + 2) \\times (K + 2)` confusion matrix.
    aligned_recall_coverage : float, default 1.0
        Fraction of reference items covered by the underlying alignment.
    per_class_precision : dict of str to float, optional
        Per-class precision scores.
    per_class_recall : dict of str to float, optional
        Per-class recall scores.
    per_class_f1 : dict of str to float, optional
        Per-class F1 scores.
    per_class_support : dict of str to int, optional
        Per-class gold support counts.
    macro_f1 : float, default 0.0
        Unweighted mean F1 across present classes.
    weighted_f1 : float, default 0.0
        Support-weighted mean F1 across classes.
    accuracy : float, default 0.0
        Overall accuracy on aligned items.
    matthews_corrcoef : float, default 0.0
        Multiclass Gorodkin Matthews correlation coefficient.
    cohens_kappa : float, default 0.0
        Cohen's kappa agreement coefficient.
    top_confusions : tuple of tuple of (str, str, int), optional
        Most frequent off-diagonal ``(gold_label, pred_label, count)`` pairs.
    """

    model_config = ConfigDict(frozen=True)

    task_name: str
    labels: tuple[str, ...]
    matrix: tuple[tuple[int, ...], ...]
    unconditioned_labels: tuple[str, ...] = ()
    unconditioned_matrix: tuple[tuple[int, ...], ...] = ()
    aligned_recall_coverage: float = 1.0
    per_class_precision: dict[str, float] = Field(default_factory=dict)
    per_class_recall: dict[str, float] = Field(default_factory=dict)
    per_class_f1: dict[str, float] = Field(default_factory=dict)
    per_class_support: dict[str, int] = Field(default_factory=dict)
    macro_f1: float = 0.0
    weighted_f1: float = 0.0
    accuracy: float = 0.0
    matthews_corrcoef: float = 0.0
    cohens_kappa: float = 0.0
    top_confusions: tuple[tuple[str, str, int], ...] = ()


class ReasoningFaithfulnessMatrix(BaseModel):
    """2x2 matrix cross-tabulating label correctness against evidence grounding.

    Attributes
    ----------
    task_name : str
        Evaluated task or verdict slice name.
    correct_and_grounded : int, default 0
        Predictions with right label and grounded supporting warrant/evidence.
    correct_and_ungrounded : int, default 0
        Predictions with right label but ungrounded/contradictory evidence (shortcuts).
    incorrect_and_grounded : int, default 0
        Predictions with wrong label despite grounded evidence.
    incorrect_and_ungrounded : int, default 0
        Predictions with wrong label and ungrounded evidence.
    unfaithful_shortcut_rate : float, default 0.0
        Fraction of correct predictions backed by ungrounded evidence.
    grounded_accuracy : float, default 0.0
        Fraction of all items that are both correct and grounded.
    """

    model_config = ConfigDict(frozen=True)

    task_name: str
    correct_and_grounded: int = 0
    correct_and_ungrounded: int = 0
    incorrect_and_grounded: int = 0
    incorrect_and_ungrounded: int = 0
    unfaithful_shortcut_rate: float = 0.0
    grounded_accuracy: float = 0.0


class RetrievedContext(BaseModel):
    """Token-budgeted serialized context emitted by a :class:`ContextRetriever` adapter.

    Attributes
    ----------
    query : str
        Input evaluation query string.
    serialized_context : str
        Serialized textual context bounded by ``max_tokens``.
    token_count : int
        Exact tokenizer token count of ``serialized_context``.
    retrieved_item_ids : tuple of str, optional
        Identifiers of retrieved chunks, entities, or atoms.
    retrieved_text_spans : tuple of str, optional
        Raw evidence spans included in ``serialized_context``.
    retriever_kind : str
        Identifier of the retriever condition (e.g., ``"closed_book"``, ``"theory_graph"``).
    metadata : dict of str to Any, optional
        Optional structured telemetry (e.g., ``atom_tau_stars``, ``atom_texts``,
        ``upper_bound_kind``, ``excluded_suppositional_ids``, ``tokenizer_mode``).
    """

    model_config = ConfigDict(frozen=True)

    query: str
    serialized_context: str
    token_count: int
    retrieved_item_ids: tuple[str, ...] = ()
    retrieved_text_spans: tuple[str, ...] = ()
    retriever_kind: str
    metadata: dict[str, Any] = Field(default_factory=dict)


GraphQAVerdict = Literal["Supported", "Refuted", "Insufficient Evidence"]
GRAPH_QA_VERDICTS: tuple[str, ...] = ("Supported", "Refuted", "Insufficient Evidence")
GraphQACorpusRegime = Literal[
    "closed_book_stratified",
    "post_cutoff",
    "counterfactual",
    "stnb_qualitative",
]

_GRAPH_QA_VERDICT_MAP: dict[str, GraphQAVerdict] = {
    "supported": "Supported",
    "support": "Supported",
    "refuted": "Refuted",
    "refute": "Refuted",
    "insufficient evidence": "Insufficient Evidence",
    "insufficient_evidence": "Insufficient Evidence",
    "insufficient": "Insufficient Evidence",
    "nei": "Insufficient Evidence",
    "not enough info": "Insufficient Evidence",
    "not_enough_info": "Insufficient Evidence",
}


def _normalize_graph_qa_verdict(value: Any) -> GraphQAVerdict | None:
    """Normalize raw Graph-QA verdict strings into canonical :data:`GraphQAVerdict`.

    Parameters
    ----------
    value : Any
        Raw verdict value (or ``None`` / empty string).

    Returns
    -------
    GraphQAVerdict or None
        Canonical verdict label, or ``None`` when ``value`` is ``None`` or blank.

    Raises
    ------
    TypeError
        When ``value`` is not a ``str`` or ``None``.
    ValueError
        When ``value`` is not a recognized Graph-QA verdict label.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(
            f"Graph-QA verdict must be a string or None, got {type(value).__name__}."
        )
    norm = " ".join(value.strip().lower().replace("_", " ").split())
    if not norm:
        return None
    canonical = _GRAPH_QA_VERDICT_MAP.get(norm)
    if canonical is None:
        raise ValueError(
            f"Unsupported Graph-QA verdict {value!r}; expected one of {GRAPH_QA_VERDICTS}."
        )
    return canonical


class GraphQAItem(BaseModel):
    """Single multi-hop competency or claim-verdict query for Graph-QA evaluation.

    Attributes
    ----------
    query_id : str
        Unique query identifier.
    query : str
        Natural-language multi-hop or claim-verdict question.
    gold_answer : str
        Reference answer text.
    supporting_facts : tuple of str, optional
        Gold supporting evidence facts or sentences for RAG Triad recall.
    reasoning_hop_count : int, default 1
        Number of reasoning hops required to answer the query.
    expected_conclusion_polarity : GraphQAVerdict or None, optional
        Optional discrete verdict label for verdict QA and :math:`S_{\\text{con}}`.
    document_id : str or None, optional
        Document/cluster identifier for document-cluster bootstrap CIs.
    target_atom_id : str or None, optional
        Optional target claim atom identifier scoping :math:`S_{\\text{con}}`.
    target_claim_text : str or None, optional
        Optional target claim proposition aiding query-to-atom alignment.
    gold_passages : tuple of str, optional
        Optional gold passages used by Condition 5 ``GoldGraphOrOracleRetriever``.
    slice_tags : tuple of str, optional
        Diagnostic slice labels (e.g., ``"dialectical_conflict"``, ``"multi_hop"``,
        ``"suppositional"``, ``"post_cutoff"``, ``"counterfactual"``).
    perspective : str, default "all"
        Intensional perspective requested for this query.
    metadata : dict of str to Any, optional
        Auxiliary benchmark metadata.
    """

    model_config = ConfigDict(frozen=True)

    query_id: str
    query: str
    gold_answer: str
    supporting_facts: tuple[str, ...] = ()
    reasoning_hop_count: int = Field(default=1, ge=1)
    expected_conclusion_polarity: GraphQAVerdict | None = None
    document_id: str | None = None
    target_atom_id: str | None = None
    target_claim_text: str | None = None
    gold_passages: tuple[str, ...] = ()
    slice_tags: tuple[str, ...] = ()
    perspective: str = "all"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("expected_conclusion_polarity", mode="before")
    @classmethod
    def _validate_expected_polarity(cls, value: Any) -> GraphQAVerdict | None:
        """Normalize ``expected_conclusion_polarity`` into canonical verdict literal."""
        return _normalize_graph_qa_verdict(value)


class GraphQABenchmarkReference(BaseModel):
    """Benchmark suite wrapper for schema-agnostic 5-condition Graph-QA evaluation.

    Attributes
    ----------
    dataset_id : str, default "graph_qa"
        Evaluated QA dataset identifier (e.g., ``"qasper"``, ``"musique"``, ``"stnb"``).
    corpus_regime : GraphQACorpusRegime, default "closed_book_stratified"
        Memorization-control corpus regime classifying zero-memorization eligibility.
    items : tuple of GraphQAItem, optional
        Ordered benchmark queries.
    canonical_closed_book_mask : dict of str to bool or None, optional
        Optional pinned ``{query_id: is_memorized}`` mask derived from a canonical
        fixed-reader ``ClosedBookZeroContextRetriever`` run.
    canonical_mask_reader_fingerprint : str or None, optional
        Fingerprint of the canonical reader LLM that produced
        ``canonical_closed_book_mask``.
    upper_bound_kind : {"gold_graph", "gold_passages"} or None, optional
        Explicit Condition 5 upper-bound classification preventing conflation of
        ``graph_extraction_loss`` and ``oracle_passage_gap``.
    """

    model_config = ConfigDict(frozen=True)

    dataset_id: str = "graph_qa"
    corpus_regime: GraphQACorpusRegime = "closed_book_stratified"
    items: tuple[GraphQAItem, ...] = ()
    canonical_closed_book_mask: dict[str, bool] | None = None
    canonical_mask_reader_fingerprint: str | None = None
    upper_bound_kind: Literal["gold_graph", "gold_passages"] | None = None


class GraphQAReaderAnswer(BaseModel):
    """Structured answer payload returned by a frozen Reader ``StructuredLLM``.

    Attributes
    ----------
    answer : str
        Direct textual answer to the query.
    verdict : GraphQAVerdict or None, optional
        Optional discrete verdict for claim/verdict queries.
    reasoning_trace : str, default ""
        Justification trace grounded in the provided context.
    cited_supporting_facts : tuple of str, optional
        Supporting facts or item IDs cited by the Reader LLM.
    """

    model_config = ConfigDict(frozen=True)

    answer: str
    verdict: GraphQAVerdict | None = None
    reasoning_trace: str = ""
    cited_supporting_facts: tuple[str, ...] = ()

    @field_validator("verdict", mode="before")
    @classmethod
    def _validate_verdict(cls, value: Any) -> GraphQAVerdict | None:
        """Normalize ``verdict`` into canonical verdict literal."""
        return _normalize_graph_qa_verdict(value)


class EvaluationErrorBucket(BaseModel):
    """Categorized error count for diagnostic breakdown.

    Attributes
    ----------
    bucket : str
        Error bucket identifier.
    count : int
        Number of occurrences in this slice.
    description : str or None, optional
        Optional human-readable explanation of the error bucket.
    """

    model_config = ConfigDict(frozen=True)

    bucket: str
    count: int
    description: str | None = None


class EvaluationSliceResult(BaseModel):
    """Typed evaluation output for one evaluator across one domain/slice.

    Attributes
    ----------
    evaluator_name : str
        Name of the evaluator class or adapter.
    evaluator_fingerprint : str
        Deterministic fingerprint of the evaluator.
    domain : EvaluationDomain
        Evaluation domain scoped by this slice.
    slice_name : str, default "overall"
        Subgroup or condition slice label.
    metrics : tuple of MetricValue, optional
        Computed scalar metrics with optional CIs and thresholds.
    error_buckets : tuple of EvaluationErrorBucket, optional
        Diagnostic error breakdown counts.
    confusion_matrices : tuple of ConfusionMatrixResult, optional
        Structured multiclass confusion matrices produced by this slice.
    faithfulness_matrices : tuple of ReasoningFaithfulnessMatrix, optional
        2x2 reasoning-faithfulness matrices produced by this slice.
    alignment_id : str or None, optional
        Identifier of the :class:`GraphAlignment` consumed by this slice.
    artifact_refs : tuple of str, optional
        Artifact IDs inspected by this slice.
    notes : dict of str to str, optional
        Structured diagnostic notes.
    metadata : dict of str to Any, optional
        Optional auxiliary structured metadata (e.g., reliability bins).
    """

    model_config = ConfigDict(frozen=True)

    evaluator_name: str
    evaluator_fingerprint: str
    domain: EvaluationDomain
    slice_name: str = "overall"
    metrics: tuple[MetricValue, ...] = ()
    error_buckets: tuple[EvaluationErrorBucket, ...] = ()
    confusion_matrices: tuple[ConfusionMatrixResult, ...] = ()
    faithfulness_matrices: tuple[ReasoningFaithfulnessMatrix, ...] = ()
    alignment_id: str | None = None
    artifact_refs: tuple[str, ...] = ()
    notes: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvaluationReport(BaseModel):
    """Immutable top-level evaluation report bound to run provenance and cost.

    Attributes
    ----------
    evaluation_id : str
        Unique identifier of this evaluation run.
    dataset_id : str
        Identifier of the evaluated benchmark or corpus.
    provenance : ProvenanceBinding
        Cryptographic provenance binding run and evaluator lineage.
    cost_profile : CostLatencyProfile
        Billed-vs-cached token, latency, and USD cost summary.
    slices : tuple of EvaluationSliceResult, optional
        Ordered evaluation slice results.
    alignments : tuple of GraphAlignment, optional
        Canonical graph alignments computed or reused for this report.
    outcome : {"pass", "fail", "warning", "inconclusive"}, default "inconclusive"
        Overall pass/fail status across thresholded metrics.
    summary : str, default ""
        Human-readable summary string.
    created_at : datetime
        UTC timestamp when the report was assembled.
    """

    model_config = ConfigDict(frozen=True)

    evaluation_id: str
    dataset_id: str
    provenance: ProvenanceBinding
    cost_profile: CostLatencyProfile = Field(default_factory=CostLatencyProfile)
    slices: tuple[EvaluationSliceResult, ...] = ()
    alignments: tuple[GraphAlignment, ...] = ()
    outcome: Literal["pass", "fail", "warning", "inconclusive"] = "inconclusive"
    summary: str = ""
    created_at: datetime = Field(default_factory=_utc_now)

    def metric_by_name(
        self,
        name: str,
        *,
        domain: EvaluationDomain | None = None,
        slice_name: str | None = None,
    ) -> MetricValue | None:
        """Look up a metric by name and optional domain/slice filter.

        Parameters
        ----------
        name : str
            Target metric name.
        domain : EvaluationDomain or None, optional
            Optional domain constraint.
        slice_name : str or None, optional
            Optional slice constraint.

        Returns
        -------
        MetricValue or None
            First matching metric value, or ``None`` if absent.
        """
        for sl in self.slices:
            if domain is not None and sl.domain != domain:
                continue
            if slice_name is not None and sl.slice_name != slice_name:
                continue
            for metric in sl.metrics:
                if metric.name == name:
                    return metric
        return None


class PairedMetricDelta(BaseModel):
    """Statistically rigorous pairwise metric comparison between two runs.

    Attributes
    ----------
    metric_name : str
        Compared metric name.
    domain : EvaluationDomain
        Shared evaluation domain.
    baseline_value : float
        Metric value for the baseline run.
    candidate_value : float
        Metric value for the candidate run.
    delta : float
        Signed difference (``candidate_value - baseline_value``).
    higher_is_better : bool, default True
        Directional preference for winner determination.
    ci : ConfidenceInterval or None, optional
        Cluster-paired bootstrap confidence interval on ``delta``.
    p_value : float or None, optional
        Two-sided paired approximate randomization p-value.
    adjusted_p_value : float or None, optional
        Holm-Bonferroni adjusted p-value across the comparison family.
    effect_size : float or None, optional
        Standardized paired effect size (e.g., paired Cohen's d).
    commensurable_domain : bool, default True
        Whether baseline and candidate metrics share the exact same domain.
    low_power : bool, default False
        ``True`` when cluster sample size falls below ``20``.
    winner : {"baseline", "candidate", "tie", "inconclusive (n.s.)", "inconclusive (low_power)"}, default "tie"
        Outcome label respecting ``higher_is_better`` and statistical significance guards.
    """

    model_config = ConfigDict(frozen=True)

    metric_name: str
    domain: EvaluationDomain
    baseline_value: float
    candidate_value: float
    delta: float
    higher_is_better: bool = True
    ci: ConfidenceInterval | None = None
    p_value: float | None = None
    adjusted_p_value: float | None = None
    effect_size: float | None = None
    commensurable_domain: bool = True
    low_power: bool = False
    winner: Literal[
        "baseline",
        "candidate",
        "tie",
        "inconclusive (n.s.)",
        "inconclusive (low_power)",
    ] = "tie"


class EvaluationComparison(BaseModel):
    """Paired statistical and cost comparison between a baseline and candidate run.

    Attributes
    ----------
    comparison_id : str
        Unique identifier for this comparison report.
    baseline_run_id : str
        Baseline run identifier.
    candidate_run_id : str
        Candidate run identifier.
    dataset_id : str
        Shared benchmark or dataset identifier.
    axis : str, default "method"
        Experimental axis varied between runs (e.g., ``"method"``, ``"prompt"``).
    deltas : tuple of PairedMetricDelta, optional
        Paired metric comparisons with CIs and significance tests.
    baseline_cost : CostLatencyProfile or None, optional
        Cost and latency profile of the baseline run.
    candidate_cost : CostLatencyProfile or None, optional
        Cost and latency profile of the candidate run.
    summary : str, default ""
        Human-readable summary of comparison outcomes.
    created_at : datetime
        UTC timestamp when the comparison was created.
    """

    model_config = ConfigDict(frozen=True)

    comparison_id: str
    baseline_run_id: str
    candidate_run_id: str
    dataset_id: str
    axis: str = "method"
    deltas: tuple[PairedMetricDelta, ...] = ()
    baseline_cost: CostLatencyProfile | None = None
    candidate_cost: CostLatencyProfile | None = None
    summary: str = ""
    created_at: datetime = Field(default_factory=_utc_now)


class RubricRatingLevel(BaseModel):
    """Single ordinal or categorical rating level within a human review rubric."""

    model_config = ConfigDict(frozen=True)

    level: str
    label: str
    description: str
    score: float


class RubricCriterion(BaseModel):
    """Single criterion evaluated by human annotators under an :class:`EvaluationRubric`."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    levels: tuple[RubricRatingLevel, ...] = ()


class EvaluationRubric(BaseModel):
    """Reusable human-review rubric tied to an :class:`EvaluationDomain`."""

    model_config = ConfigDict(frozen=True)

    rubric_id: str
    name: str
    description: str = ""
    domain: EvaluationDomain = EvaluationDomain.THEORY_NET
    criteria: tuple[RubricCriterion, ...] = ()
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utc_now)


class EvaluationJudgment(BaseModel):
    """Single immutable human reviewer judgment linked to a run and artifact."""

    model_config = ConfigDict(frozen=True)

    artifact_ref: str
    rubric_id: str
    criterion: str
    level: str
    score: float
    reviewer_id: str = ""
    run_id: str = ""
    notes: str = ""
    judged_at: datetime = Field(default_factory=_utc_now)


class ErrorPatternRule(BaseModel):
    """Induced subgroup error rule emitted by Phase B Data X-Ray diagnosis."""

    model_config = ConfigDict(frozen=True)

    rule_id: str
    predicate_description: str
    feature_bounds: dict[str, Any] = Field(default_factory=dict)
    support: int = 0
    error_rate: float = 0.0
    lift_over_baseline: float = 1.0


class ErrorDiagnosisReport(BaseModel):
    """Phase B subgroup error pattern diagnosis report."""

    model_config = ConfigDict(frozen=True)

    diagnosis_id: str
    run_id: str
    dataset_id: str
    baseline_error_rate: float = 0.0
    rules: tuple[ErrorPatternRule, ...] = ()
    created_at: datetime = Field(default_factory=_utc_now)


class AnchoredAssertion(BaseModel):
    """Span-grounded assertion summary exposed by :class:`GroundingView`.

    Attributes
    ----------
    assertion_id : str
        Entity or theory-atom identifier carrying the anchor.
    layer : {"L2", "L3"}
        Epistemic graph layer of the assertion.
    text : str
        Canonical name or proposition text.
    source_chunk_id : str or None, optional
        Originating chunk identifier.
    text_anchor : TextAnchor or None, optional
        Multi-modal span/bbox/table/formula grounding anchor.
    """

    model_config = ConfigDict(frozen=True)

    assertion_id: str
    layer: Literal["L2", "L3"]
    text: str
    source_chunk_id: str | None = None
    text_anchor: TextAnchor | None = None


class ReifiedInferenceView(BaseModel):
    """Read-only hyperedge summary exposed by :class:`ArgumentGraphView`.

    Attributes
    ----------
    inference_id : str
        Canonical inference or relation identifier.
    premise_ids : tuple of str
        Ordered conjunctive premise atom identifiers.
    target_id : str
        Target atom or target inference identifier.
    relation_type : str
        Canonical relation label.
    undercuts_relation_id : str or None, optional
        Target relation ID when acting as a Pollockian undercutter.
    polarity : int, default 0
        Resolved signed polarity (``+1``, ``-1``, or ``0``).
    confidence : float, default 1.0
        Extraction confidence score.
    """

    model_config = ConfigDict(frozen=True)

    inference_id: str
    premise_ids: tuple[str, ...]
    target_id: str
    relation_type: str
    undercuts_relation_id: str | None = None
    polarity: int = 0
    confidence: float = 1.0


class TenabilitySummary(BaseModel):
    """Read-only theoretical enrichment summary exposed by :class:`TheoryNetView`."""

    model_config = ConfigDict(frozen=True)

    enrichment_id: str
    cluster_id: str
    theory_id: str
    claimant_atom_ids: tuple[str, ...] = ()
    local_tenability: float
    aggregated_tenability: float
    admissible_blur_delta: float
    is_tenable: bool
    anomalies: tuple[str, ...] = ()


class VerificationVerdictSummary(BaseModel):
    """Read-only Phase B formal verification verdict summary for :class:`CascadeView`."""

    model_config = ConfigDict(frozen=True)

    verdict_id: str
    atom_id: str
    verdict: str
    kernel_accepted: bool = False
    wall_clock_seconds: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScenarioSummary(BaseModel):
    """Read-only Phase B operationalized scenario summary for :class:`CascadeView`."""

    model_config = ConfigDict(frozen=True)

    scenario_id: str
    theory_id: str | None = None
    passed: bool = False
    score: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class FewShotExemplar(BaseModel):
    """Immutable few-shot exemplar with strict train/dev provenance metadata.

    Test-split exemplars are rejected at validation time so ``dev_adapted_prompt``
    configurations cannot silently leak test documents into prompts.

    Attributes
    ----------
    source_split : {"train", "dev"}
        Originating dataset split for the exemplar.
    doc_id : str
        Source document identifier within ``source_split``.
    input_text : str
        Raw exemplar input passage.
    expected_output : dict of str to Any or str
        Structured or serialized gold output demonstrating the target task.
    notes : str or None, optional
        Optional human rationale for selecting this exemplar.
    """

    model_config = ConfigDict(frozen=True)

    source_split: Literal["train", "dev"]
    doc_id: str = Field(min_length=1)
    input_text: str = Field(min_length=1)
    expected_output: dict[str, Any] | str
    notes: str | None = None


def compute_episteme_prompt_fp(
    *,
    bundle_fp: str | None = None,
    task_framing: str | None = None,
    few_shots: Sequence[FewShotExemplar] = (),
) -> str:
    """Compute the canonical SHA-256 fingerprint for an Episteme prompt setup.

    When ``bundle_fp`` is supplied without additional task framing or few-shot
    exemplars, returns ``bundle_fp`` verbatim so frozen
    ``zero_tuning_schema_only`` bundles preserve their exact content digest.

    Parameters
    ----------
    bundle_fp : str or None, optional
        Verified SHA-256 digest of the underlying YAML/provider prompt bundle.
    task_framing : str or None, optional
        Optional per-benchmark task-framing instructions injected for Episteme.
    few_shots : Sequence of FewShotExemplar, optional
        Optional train/dev few-shot exemplars injected for Episteme.

    Returns
    -------
    str
        64-character lowercase hexadecimal SHA-256 digest.
    """
    clean_framing = (
        task_framing.strip()
        if isinstance(task_framing, str) and task_framing.strip()
        else None
    )
    if bundle_fp and clean_framing is None and not few_shots:
        return bundle_fp
    return stable_fingerprint(
        {
            "bundle_fp": bundle_fp,
            "task_framing": clean_framing,
            "few_shots": [e.model_dump(mode="json") for e in few_shots],
        }
    )


def compute_baseline_parity_fp(
    *,
    baseline_prompt_template: str | None = None,
    baseline_openie_prompt_template: str | None = None,
    task_framing: str | None = None,
    few_shots: Sequence[FewShotExemplar] = (),
) -> str:
    """Compute the canonical SHA-256 parity fingerprint for Tier-1 baseline inputs.

    Parameters
    ----------
    baseline_prompt_template : str or None, optional
        Optional ``SinglePassStructuredLLMBaseline`` prompt template override.
    baseline_openie_prompt_template : str or None, optional
        Optional ``FlatLLMOpenIEBaseline`` prompt template override.
    task_framing : str or None, optional
        Optional equivalent task-framing instructions injected into Tier-1 baselines.
    few_shots : Sequence of FewShotExemplar, optional
        Optional train/dev few-shot exemplars injected into Tier-1 baselines.

    Returns
    -------
    str
        64-character lowercase hexadecimal SHA-256 digest.
    """
    clean_framing = (
        task_framing.strip()
        if isinstance(task_framing, str) and task_framing.strip()
        else None
    )
    return stable_fingerprint(
        {
            "baseline_prompt_template": baseline_prompt_template,
            "baseline_openie_prompt_template": baseline_openie_prompt_template,
            "task_framing": clean_framing,
            "few_shots": [e.model_dump(mode="json") for e in few_shots],
        }
    )


class PromptLockManifest(BaseModel):
    """Immutable pre-test prompt lock contract (``prompt_lock.json``).

    Captures the declared :data:`PromptRegime`, SHA-256 prompt fingerprints for
    both Episteme and Tier-1 baselines, and dev/train few-shot provenance so
    test-split execution can fail fast on leakage or regime drift.

    Attributes
    ----------
    prompt_regime : PromptRegime
        Explicit prompting regime governing the benchmark run.
    episteme_prompt_fp : str
        SHA-256 fingerprint of the Episteme prompt bundle.
    baseline_prompt_fp : str or None, optional
        SHA-256 fingerprint of the paired Tier-1 baseline parity inputs.
        Required when ``prompt_regime == "dev_adapted_prompt"``.
    baseline_prompt_fps : dict of str to str, optional
        Per-baseline-class or per-``system_id`` SHA-256 prompt fingerprints
        allowing multiple Tier-1 baselines (e.g.,
        ``SinglePassStructuredLLMBaseline`` and ``FlatLLMOpenIEBaseline``) to
        be verified simultaneously under a single lock file.
    few_shot_split : {"train", "dev", "train+dev"} or None, optional
        Split provenance for ``few_shot_doc_ids`` when few-shots are used.
    few_shot_doc_ids : tuple of str, optional
        Sorted unique document IDs used as few-shot exemplars.
    prompt_profile_name : str or None, optional
        Optional canonical prompt profile name (e.g., ``"prompts_domain_neutral"``).
    """

    model_config = ConfigDict(frozen=True)

    prompt_regime: PromptRegime
    episteme_prompt_fp: str = Field(min_length=1)
    baseline_prompt_fp: str | None = None
    baseline_prompt_fps: dict[str, str] = Field(default_factory=dict)
    few_shot_split: Literal["train", "dev", "train+dev"] | None = None
    few_shot_doc_ids: tuple[str, ...] = ()
    prompt_profile_name: str | None = None

    @model_validator(mode="after")
    def _validate_regime_invariants(self) -> PromptLockManifest:
        """Enforce regime-specific few-shot and baseline-parity invariants."""
        if self.prompt_regime == "zero_tuning_schema_only":
            if self.few_shot_doc_ids:
                raise ValueError(
                    "zero_tuning_schema_only regime forbids task-specific few_shot_doc_ids."
                )
            if self.few_shot_split is not None:
                raise ValueError(
                    "zero_tuning_schema_only regime forbids few_shot_split."
                )
            if (
                self.prompt_profile_name is not None
                and self.prompt_profile_name.strip() != "prompts_domain_neutral"
            ):
                raise ValueError(
                    "zero_tuning_schema_only regime requires "
                    "prompt_profile_name='prompts_domain_neutral' when declared."
                )
        if self.prompt_regime == "dev_adapted_prompt":
            if not self.baseline_prompt_fp or not self.baseline_prompt_fp.strip():
                raise ValueError(
                    "dev_adapted_prompt regime requires baseline_prompt_fp for Tier-1 baseline parity."
                )
            if self.few_shot_doc_ids and self.few_shot_split is None:
                raise ValueError(
                    "dev_adapted_prompt regime with few_shot_doc_ids requires "
                    "few_shot_split ('train' or 'dev')."
                )
        return self

    def validate_against_test_split(self, test_doc_ids: Collection[str]) -> None:
        """Verify that no locked few-shot document ID appears in ``test_doc_ids``.

        Parameters
        ----------
        test_doc_ids : Collection of str
            Document identifiers belonging to the target evaluation/test split.

        Raises
        ------
        ValueError
            If any ``few_shot_doc_ids`` overlap with ``test_doc_ids``.
        """
        overlap = sorted(set(self.few_shot_doc_ids) & set(test_doc_ids))
        if overlap:
            raise ValueError(
                f"Test-split leakage detected: few_shot_doc_ids overlap test split: {overlap}"
            )


class BenchmarkRunManifestConfig(BaseModel):
    """Benchmark runner manifest enforcing explicit ``prompt_regime`` and parity.

    Attributes
    ----------
    benchmark_id : str
        Canonical benchmark identifier (e.g., ``"arg_microtexts"``, ``"redocred"``).
    prompt_regime : PromptRegime
        Required prompting regime (``"zero_tuning_schema_only"`` or
        ``"dev_adapted_prompt"``).
    prompt_profile_name : str or None, optional
        Optional canonical prompt profile identifier.
    prompt_bundle_path : str or None, optional
        Optional path to the Episteme prompt bundle YAML/JSON file.
    episteme_prompt_fp : str or None, optional
        Optional pre-computed SHA-256 fingerprint of the Episteme prompt bundle.
    baseline_prompt_bundle_path : str or None, optional
        Optional path to the paired Tier-1 baseline prompt bundle file.
    baseline_prompt_fp : str or None, optional
        Optional pre-computed SHA-256 fingerprint of the Tier-1 baseline prompt bundle.
    episteme_task_framing : str or None, optional
        Optional task-specific instruction framing supplied to Episteme.
    baseline_task_framing : str or None, optional
        Optional equivalent task-specific instruction framing supplied to Tier-1 baselines.
    few_shots_path : str or None, optional
        Optional path to the dev/train few-shot exemplars file.
    few_shot_exemplars : tuple of FewShotExemplar, optional
        Few-shot exemplars injected into Episteme under ``dev_adapted_prompt``.
    baseline_few_shot_exemplars : tuple of FewShotExemplar, optional
        Few-shot exemplars injected into Tier-1 baselines under ``dev_adapted_prompt``.
    """

    model_config = ConfigDict(frozen=True)

    benchmark_id: str = Field(min_length=1)
    prompt_regime: PromptRegime
    prompt_profile_name: str | None = None
    prompt_bundle_path: str | None = None
    episteme_prompt_fp: str | None = None
    baseline_prompt_bundle_path: str | None = None
    baseline_prompt_fp: str | None = None
    episteme_task_framing: str | None = None
    baseline_task_framing: str | None = None
    few_shots_path: str | None = None
    few_shot_exemplars: tuple[FewShotExemplar, ...] = ()
    baseline_few_shot_exemplars: tuple[FewShotExemplar, ...] = ()

    @model_validator(mode="after")
    def _validate_prompt_regime_and_parity(self) -> BenchmarkRunManifestConfig:
        """Enforce ``zero_tuning_schema_only`` purity and ``dev_adapted_prompt`` parity."""
        if self.prompt_regime == "zero_tuning_schema_only":
            if (
                self.prompt_profile_name is not None
                and self.prompt_profile_name.strip() != "prompts_domain_neutral"
            ):
                raise ValueError(
                    "zero_tuning_schema_only regime requires the canonical "
                    "'prompts_domain_neutral' profile."
                )
            if (
                self.baseline_prompt_bundle_path
                and self.baseline_prompt_bundle_path.strip()
            ):
                raise ValueError(
                    "zero_tuning_schema_only regime forbids custom "
                    "baseline_prompt_bundle_path."
                )
            if (
                self.few_shot_exemplars
                or self.baseline_few_shot_exemplars
                or (self.few_shots_path and self.few_shots_path.strip())
            ):
                raise ValueError(
                    "zero_tuning_schema_only regime forbids few-shot exemplars."
                )
            if (self.episteme_task_framing and self.episteme_task_framing.strip()) or (
                self.baseline_task_framing and self.baseline_task_framing.strip()
            ):
                raise ValueError(
                    "zero_tuning_schema_only regime forbids per-benchmark task framing."
                )
            return self

        has_baseline_prompt = any(
            bool(val and val.strip())
            for val in (
                self.baseline_prompt_fp,
                self.baseline_prompt_bundle_path,
                self.baseline_task_framing,
            )
        )
        if not has_baseline_prompt:
            raise ValueError(
                "dev_adapted_prompt regime requires declared Tier-1 baseline prompt "
                "parity (baseline_prompt_fp, baseline_prompt_bundle_path, or "
                "baseline_task_framing)."
            )

        if self.few_shot_exemplars or self.baseline_few_shot_exemplars:
            ep_items = {
                (
                    e.source_split,
                    e.doc_id,
                    e.input_text,
                    stable_fingerprint(e.expected_output),
                )
                for e in self.few_shot_exemplars
            }
            bl_items = {
                (
                    e.source_split,
                    e.doc_id,
                    e.input_text,
                    stable_fingerprint(e.expected_output),
                )
                for e in self.baseline_few_shot_exemplars
            }
            if (
                not self.few_shot_exemplars
                or not self.baseline_few_shot_exemplars
                or ep_items != bl_items
            ):
                raise ValueError(
                    "dev_adapted_prompt regime requires identical dev/train few-shot "
                    "exemplars for Episteme and Tier-1 baselines."
                )
        return self

    def validate_no_test_leakage(self, test_doc_ids: Collection[str]) -> None:
        """Fail fast if any configured few-shot exemplar overlaps ``test_doc_ids``.

        Parameters
        ----------
        test_doc_ids : Collection of str
            Document identifiers belonging to the target evaluation/test split.

        Raises
        ------
        ValueError
            If any Episteme or baseline few-shot exemplar ``doc_id`` overlaps
            with ``test_doc_ids``.
        """
        all_ids = {e.doc_id for e in self.few_shot_exemplars} | {
            e.doc_id for e in self.baseline_few_shot_exemplars
        }
        overlap = sorted(all_ids & set(test_doc_ids))
        if overlap:
            raise ValueError(
                f"Test-split leakage detected: few-shot doc_ids overlap test split: {overlap}"
            )

    def build_prompt_lock(
        self,
        *,
        episteme_prompt_fp: str | None = None,
        baseline_prompt_fp: str | None = None,
        baseline_prompt_fps: Mapping[str, str] | None = None,
    ) -> PromptLockManifest:
        """Construct a validated :class:`PromptLockManifest` from this config.

        Parameters
        ----------
        episteme_prompt_fp : str or None, optional
            Explicit SHA-256 fingerprint overriding ``self.episteme_prompt_fp``.
        baseline_prompt_fp : str or None, optional
            Explicit SHA-256 fingerprint overriding ``self.baseline_prompt_fp``.
        baseline_prompt_fps : Mapping of str to str or None, optional
            Optional mapping from baseline class name or ``system_id`` to its
            effective SHA-256 prompt fingerprint.

        Returns
        -------
        PromptLockManifest
            Immutable lock record suitable for serialization as ``prompt_lock.json``.

        Raises
        ------
        ValueError
            If required Episteme or baseline fingerprints cannot be resolved.
        """
        resolved_ep_fp = episteme_prompt_fp or self.episteme_prompt_fp
        if not resolved_ep_fp and self.episteme_task_framing:
            resolved_ep_fp = compute_episteme_prompt_fp(
                bundle_fp=None,
                task_framing=self.episteme_task_framing,
                few_shots=self.few_shot_exemplars,
            )
        if not resolved_ep_fp:
            raise ValueError(
                "episteme_prompt_fp is required to build a PromptLockManifest."
            )

        resolved_bl_fp = baseline_prompt_fp or self.baseline_prompt_fp
        if not resolved_bl_fp and (
            self.baseline_task_framing or self.baseline_few_shot_exemplars
        ):
            resolved_bl_fp = compute_baseline_parity_fp(
                task_framing=self.baseline_task_framing,
                few_shots=self.baseline_few_shot_exemplars,
            )

        few_shot_ids = tuple(
            sorted(
                {e.doc_id for e in self.few_shot_exemplars}
                | {e.doc_id for e in self.baseline_few_shot_exemplars}
            )
        )
        splits = {e.source_split for e in self.few_shot_exemplars} | {
            e.source_split for e in self.baseline_few_shot_exemplars
        }
        few_shot_split: Literal["train", "dev", "train+dev"] | None = None
        if splits == {"train", "dev"}:
            few_shot_split = "train+dev"
        elif "dev" in splits:
            few_shot_split = "dev"
        elif "train" in splits:
            few_shot_split = "train"

        return PromptLockManifest(
            prompt_regime=self.prompt_regime,
            episteme_prompt_fp=resolved_ep_fp,
            baseline_prompt_fp=resolved_bl_fp,
            baseline_prompt_fps=dict(sorted(baseline_prompt_fps.items()))
            if baseline_prompt_fps
            else {},
            few_shot_split=few_shot_split,
            few_shot_doc_ids=few_shot_ids,
            prompt_profile_name=self.prompt_profile_name,
        )


__all__ = [
    "GRAPH_QA_VERDICTS",
    "AlignmentStatus",
    "AnchoredAssertion",
    "AttributeAgreementMatrix",
    "AttributeFieldAgreement",
    "BenchmarkRunManifestConfig",
    "ConfidenceInterval",
    "ConformalDecisionRecord",
    "ConfusionMatrixResult",
    "CostLatencyProfile",
    "EdgeAlignment",
    "ErrorDiagnosisReport",
    "ErrorPatternRule",
    "EvaluationComparison",
    "EvaluationDomain",
    "EvaluationErrorBucket",
    "EvaluationJudgment",
    "EvaluationReport",
    "EvaluationRubric",
    "EvaluationSliceResult",
    "FewShotExemplar",
    "GraphAlignment",
    "GraphQABenchmarkReference",
    "GraphQACorpusRegime",
    "GraphQAItem",
    "GraphQAReaderAnswer",
    "GraphQAVerdict",
    "MetricValue",
    "MondrianStratumCoverage",
    "NodeAlignment",
    "PairedMetricDelta",
    "PromptLockManifest",
    "PromptRegime",
    "ProvenanceBinding",
    "ReasoningFaithfulnessMatrix",
    "ReifiedInferenceView",
    "RetrievedContext",
    "RubricCriterion",
    "RubricRatingLevel",
    "ScenarioSummary",
    "TenabilitySummary",
    "UncensoredCascadeItem",
    "UncensoredCascadeReference",
    "VerificationVerdictSummary",
    "compute_baseline_parity_fp",
    "compute_episteme_prompt_fp",
    "l2_triple_edge_key",
]
