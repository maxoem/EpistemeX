"""Pure Pydantic event schemas for the pipeline event system.

These events represent domain-level occurrences in the pipeline that are
scientifically relevant for analysis and reproducibility. All events inherit
from :class:`BaseEvent` and include ``timestamp``, ``run_id``, and ``phase``
for correlation and filtering.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from episteme_contracts.schema import DiagnosticSeverity, SchemaConstraintScope


class UnlinkableMentionError(Exception):
    """Raised when a mention cannot be linked to the graph (e.g., missing envelope)."""


class BaseEvent(BaseModel):
    """Base class for all pipeline events.

    Attributes
    ----------
    timestamp : datetime
        Time when the event was created. Uses UTC timezone.
    run_id : str, optional
        Identifier for the pipeline run this event belongs to.
    phase : str, optional
        Name of the pipeline phase when this event occurred.
    """

    model_config = ConfigDict(frozen=True)

    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    run_id: str | None = None
    phase: str | None = None


class EntityProcessed(BaseEvent):
    """An entity was processed.

    Attributes
    ----------
    entity_id : str
        Identifier of the processed entity.
    entity_name : str
        Display name of the entity.
    entity_type : str
        Type/label of the entity (schema class).
    """

    entity_id: str
    entity_name: str
    entity_type: str


class DenseCandidatesGenerated(BaseEvent):
    """Dense candidate pairs were generated.

    Attributes
    ----------
    candidate_count : int
        Number of candidate pairs generated.
    candidates : list of dict
        List of candidate pairs with their scores and metadata.
    entities_count : int
        Number of entities used to generate candidates.
    """

    candidate_count: int
    candidates: list[dict[str, Any]]
    entities_count: int


class RerankerScoreAssigned(BaseEvent):
    """A reranker assigned a score to a candidate pair.

    Attributes
    ----------
    candidate_pair : tuple of (str, str)
        Pair of entity IDs that were scored.
    score : float
        Score assigned by the reranker.
    accepted : bool
        Whether the candidate was accepted based on the threshold.
    threshold : float
        Threshold used to determine acceptance.
    entity_a : dict, optional
        Compact metadata for the query-side entity.
    entity_b : dict, optional
        Compact metadata for the document-side entity.
    reranker_input : dict, optional
        Size metadata for the final reranker query/document pair.
    reranker_payload : dict, optional
        Serialized reranker query/document texts for observability backends.
    recovery_attempts : list of dict, optional
        Recovery metadata when the reranker required retries before scoring.
    """

    candidate_pair: tuple[str, str]
    score: float
    accepted: bool
    threshold: float
    entity_a: dict[str, Any] | None = None
    entity_b: dict[str, Any] | None = None
    reranker_input: dict[str, Any] | None = None
    reranker_payload: dict[str, str] | None = None
    recovery_attempts: list[dict[str, Any]] | None = None


class CandidateRejectedByThreshold(BaseEvent):
    """A candidate was rejected due to not meeting threshold.

    Attributes
    ----------
    candidate_pair : tuple of (str, str)
        Pair of entity IDs that were rejected.
    score : float
        Score that was below the threshold.
    threshold : float
        Threshold that was not met.
    reason : str
        Reason for rejection (default: "Below threshold").
    """

    candidate_pair: tuple[str, str]
    score: float
    threshold: float
    reason: str = "Below threshold"


class EntityLinkingCandidatesRetrieved(BaseEvent):
    """Dense candidates retrieved for entity linking.

    Attributes
    ----------
    mention_id : str
        ID of the mention being linked.
    mention_name : str
        Name of the mention.
    candidate_count : int
        Number of candidates retrieved.
    candidates : list of dict
        Retrieved candidates with their scores.
    """

    mention_id: str
    mention_name: str
    candidate_count: int
    candidates: list[dict[str, Any]]


class EntityLinkingReranked(BaseEvent):
    """A cross-encoder score assigned to a linking candidate.

    Attributes
    ----------
    mention_id : str
        ID of the mention.
    mention_name : str
        Name of the mention.
    candidate_id : str
        ID of the canonical candidate.
    candidate_name : str
        Name of the candidate.
    score : float
        Cross-encoder similarity score.
    accepted : bool
        Whether the candidate was accepted above threshold.
    threshold : float
        Threshold used.
    """

    mention_id: str
    mention_name: str
    candidate_id: str
    candidate_name: str
    score: float
    accepted: bool
    threshold: float


class EntityMaturationSynthesized(BaseEvent):
    """An entity description was synthesized from its envelopes.

    Attributes
    ----------
    entity_id : str
        ID of the mature entity.
    entity_name : str
        Name of the entity.
    envelope_count : int
        Number of textual envelopes used for centroid calculation.
    top_k_used : int
        Number of Top-K envelopes fed into the LLM.
    synthesized_description : str
        The final synthesized description.
    """

    entity_id: str
    entity_name: str
    envelope_count: int
    top_k_used: int
    synthesized_description: str


class EntityConceptionStratified(BaseEvent):
    """Emitted when an entity's mention envelopes diverge across theories/perspectives.

    Attributes
    ----------
    entity_id : str
        Identifier of the parent canonical :class:`L2Entity` (Referential Topic).
    entity_name : str
        Display name of the canonical entity.
    conception_count : int
        Number of distinct perspective-specific conceptions synthesized.
    polysemy_variance : float
        Measured spherical dispersion across mention envelopes triggering stratification.
    perspectives : list of str
        Perspective or cluster labels for the synthesized conceptions.
    """

    entity_id: str
    entity_name: str
    conception_count: int
    polysemy_variance: float
    perspectives: list[str]


class EnvelopeInjectionAttempted(BaseEvent):
    """An attempt was made to inject a textual envelope for a mention.

    Attributes
    ----------
    mention_name : str
        Name of the mention.
    chunk_id : str
        ID of the chunk where the mention was found.
    """

    mention_name: str
    chunk_id: str


class EnvelopeInjectionFailed(BaseEvent):
    """Failed to inject a textual envelope for a mention after all fallbacks.

    Attributes
    ----------
    mention_name : str
        Name of the mention.
    mention_quote : str
        The quote the LLM claimed for the mention.
    chunk_id : str
        ID of the chunk where the mention was found.
    reason : str
        Reason for failure.
    """

    mention_name: str
    mention_quote: str
    chunk_id: str
    reason: str


class LLMRelationDecoded(BaseEvent):
    """An LLM decoded a relation from a candidate pair.

    Attributes
    ----------
    candidate_pair : tuple of (str, str)
        Pair of entity IDs between which the relation was decoded.
    relation : str or None
        The relation extracted by the LLM, or None if no relation found.
    direction : str or None
        Direction of the relation (e.g., "forward", "reverse", "bidirectional").
    confidence : float or None
        Confidence score for the extracted relation.
    raw_response : Any, optional
        Raw response from the LLM (may contain sensitive data).
    """

    candidate_pair: tuple[str, str]
    relation: str | None
    direction: str | None
    confidence: float | None
    raw_response: Any | None = None


class SchemaValidationRejectedRelation(BaseEvent):
    """Schema validation rejected a decoded relation.

    Attributes
    ----------
    candidate_pair : tuple of (str, str)
        Pair of entity IDs for which the relation was rejected.
    relation : str
        The relation that was rejected.
    reason : str
        Explanation of why the relation was rejected.
    """

    candidate_pair: tuple[str, str]
    relation: str
    reason: str


class TripleCommitted(BaseEvent):
    """A triple was committed to the graph.

    Attributes
    ----------
    subject_id : str
        ID of the subject entity.
    predicate : str
        Predicate representing the relationship.
    object_id : str
        ID of the object entity.
    confidence : float
        Confidence score for the triple.
    scope : str
        Scope or context of the triple.
    source_chunk_id : str
        ID of the source text chunk.
    """

    subject_id: str
    predicate: str
    object_id: str
    confidence: float
    scope: str
    source_chunk_id: str


class FusionDecisionMade(BaseEvent):
    """A fusion decision was made.

    Attributes
    ----------
    entities_fused : list[str]
        IDs of entities fused together.
    fusion_type : str
        Strategy or mode of fusion used.
    confidence : float
        Confidence score for the fusion decision.
    reason : str, optional
        Optional human-readable rationale.
    """

    entities_fused: list[str]
    fusion_type: str
    confidence: float
    reason: str | None = None


class PhaseReused(BaseEvent):
    """A phase's artifacts were reused from a prior run.

    Attributes
    ----------
    phase_name : str
        Name of the reused phase.
    source_run_id : str
        ID of the prior run supplying the artifacts.
    artifact_count : int
        Number of artifacts hydrated / reused.
    """

    phase_name: str
    source_run_id: str
    artifact_count: int


class PhaseFailed(BaseEvent):
    """A pipeline phase failed with an exception.

    Attributes
    ----------
    phase_name : str
        Name of the failed phase.
    error_type : str
        Class name of the exception.
    error_message : str
        String representation of the exception.
    duration_seconds : float, default 0.0
        Duration of the phase until failure in seconds.
    """

    phase_name: str
    error_type: str
    error_message: str
    duration_seconds: float = 0.0


class RunStarted(BaseEvent):
    """A pipeline run started execution.

    Attributes
    ----------
    parent_run_id : str, optional
        Parent run ID if resuming/forking.
    reused_phase_ordinals : list of int
        Ordinals of phases reused from prior runs.
    invalidated_phase_ordinals : list of int
        Ordinals of phases invalidated and scheduled to run.
    invalidation_reason : str, optional
        Reason for phase invalidation.
    """

    parent_run_id: str | None = None
    reused_phase_ordinals: list[int] = Field(default_factory=list)
    invalidated_phase_ordinals: list[int] = Field(default_factory=list)
    invalidation_reason: str | None = None


class RunCompleted(BaseEvent):
    """A pipeline run completed successfully.

    Attributes
    ----------
    duration_seconds : float, default 0.0
        Total run duration in seconds.
    total_artifacts : int, default 0
        Total number of artifacts in the run.
    """

    duration_seconds: float = 0.0
    total_artifacts: int = 0


class RunFailed(BaseEvent):
    """A pipeline run failed.

    Attributes
    ----------
    error_type : str
        Exception class name.
    error_message : str
        Exception message.
    duration_seconds : float, default 0.0
        Duration until failure in seconds.
    """

    error_type: str
    error_message: str
    duration_seconds: float = 0.0


class PhaseCompleted(BaseEvent):
    """A pipeline phase completed.

    Attributes
    ----------
    phase_name : str
        Name of the completed phase.
    duration_seconds : float
        Duration of the phase execution in seconds.
    artifact_count : int
        Number of artifacts produced by the phase.
    success : bool
        Whether the phase completed successfully.
    error_message : str, optional
        Error message if the phase failed.
    """

    model_config = ConfigDict(populate_by_name=True)

    phase_name: str
    duration_seconds: float
    artifact_count: int
    success: bool
    error_message: str | None = Field(default=None, alias="error")


class ComponentStarted(BaseEvent):
    """A component started processing.

    Attributes
    ----------
    component_name : str
        Name of the component that started.
    input_description : str, optional
        Description of the input data.
    """

    component_name: str
    input_description: str | None = None


class ComponentCompleted(BaseEvent):
    """A component completed processing.

    Attributes
    ----------
    component_name : str
        Name of the component that completed.
    duration_seconds : float
        Duration of component execution in seconds.
    output_description : str, optional
        Description of the output data.
    success : bool
        Whether the component completed successfully.
    error_message : str, optional
        Error message if the component failed.
    """

    model_config = ConfigDict(populate_by_name=True)

    component_name: str
    duration_seconds: float
    output_description: str | None = None
    success: bool
    error_message: str | None = Field(default=None, alias="error")


class LLMDurationMeasured(BaseEvent):
    """Duration of an LLM call was measured.

    Attributes
    ----------
    model_name : str
        Name of the model used.
    prompt_tokens : int
        Number of input tokens.
    completion_tokens : int
        Number of output tokens.
    duration_seconds : float
        Latency in seconds for the operation.
    operation : str
        Operation kind (e.g., "chat", "embedding").
    """

    model_name: str
    prompt_tokens: int
    completion_tokens: int
    duration_seconds: float
    operation: str


class LLMGenerationCompleted(BaseEvent):
    """Complete record of an LLM generation call.

    Attributes
    ----------
    model_name : str
        Name of the model used (e.g., "openai/gpt-4o-mini").
    prompt : Any
        Rendered prompt string, list of messages, or prompt payload.
    output_text : str
        Raw string output from the LLM.
    output_json : Any, optional
        Structured / parsed JSON representation of the output if available.
    prompt_tokens : int
        Number of input/prompt tokens.
    completion_tokens : int
        Number of output/completion tokens.
    total_tokens : int
        Total tokens consumed.
    duration_seconds : float
        Latency in seconds for the operation.
    operation : str
        Operation kind (e.g., "structured_predict", "text_completion", "fallback_complete").
    cached : bool
        Whether this result was served from cache.
    model_parameters : dict, optional
        Hyperparameters used (e.g., temperature, max_tokens).
    """

    model_name: str
    prompt: Any
    output_text: str
    output_json: Any | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    duration_seconds: float = 0.0
    operation: str = "structured_predict"
    cached: bool = False
    model_parameters: dict[str, Any] | None = None
    prompt_name: str | None = None
    prompt_version: str | int | None = None
    prompt_label: str | None = None


class EmbeddingGenerationCompleted(BaseEvent):
    """Complete record of an embedding model batch generation call.

    Attributes
    ----------
    model_name : str
        Name or identifier of the embedding model.
    text_count : int
        Number of texts processed in the batch.
    total_characters : int
        Total character length across all embedded texts.
    prompt_tokens : int
        Estimated or measured input tokens processed.
    total_tokens : int
        Total tokens consumed.
    duration_seconds : float
        Latency in seconds for the embedding operation.
    vector_dim : int, optional
        Dimensionality of the produced embeddings.
    operation : str
        Operation kind (e.g., "embedding", "batch_embedding").
    cached : bool
        Whether the embeddings were served from a local cache.
    """

    model_name: str
    text_count: int
    total_characters: int
    prompt_tokens: int = 0
    total_tokens: int = 0
    duration_seconds: float = 0.0
    vector_dim: int | None = None
    operation: str = "embedding"
    cached: bool = False


class ArtifactProjected(BaseEvent):
    """An artifact was projected to a target system.

    Attributes
    ----------
    artifact_type : str
        Type of artifact (e.g., "triple", "entity").
    duration_seconds : float
        Projection duration in seconds.
    success : bool
        Whether the projection succeeded.
    """

    artifact_type: str
    duration_seconds: float
    success: bool


class ChunksGenerated(BaseEvent):
    """Chunks were generated for a document.

    Attributes
    ----------
    document_id : str
        Identifier of the document.
    document_title : str
        Title of the document.
    chunk_count : int
        Number of chunks generated.
    token_count : int
        Total token count across all chunks.
    """

    document_id: str
    document_title: str
    chunk_count: int
    token_count: int


class ProgressStarted(BaseEvent):
    """A progress-tracked task has started.

    Attributes
    ----------
    task_name : str
        Name of the task being tracked.
    total_items : int or None
        Total number of items to process, if known.
    description : str
        Optional description of the task.
    """

    task_name: str
    total_items: int | None = None
    description: str = ""


class ProgressAdvanced(BaseEvent):
    """A progress-tracked task has advanced.

    Attributes
    ----------
    task_name : str
        Name of the task being tracked.
    advance : int
        Number of items processed in this step (default: 1).
    """

    task_name: str
    advance: int = 1


class ProgressCompleted(BaseEvent):
    """A progress-tracked task has completed.

    Attributes
    ----------
    task_name : str
        Name of the task that completed.
    """

    task_name: str


class EvaluationEvent(BaseEvent):
    """Base class for evaluation lifecycle events requiring a bound ``run_id``."""

    @model_validator(mode="after")
    def _require_run_id(self) -> Self:
        """Validate that ``run_id`` is explicitly provided."""
        if self.run_id is None:
            raise ValueError("run_id is required for evaluation events")
        return self


class EvaluationStarted(EvaluationEvent):
    """An evaluation run has started.

    Attributes
    ----------
    evaluation_id : str
        Unique identifier of the evaluation execution.
    run_id : str
        Target pipeline run identifier being evaluated.
    dataset_id : str or None, optional
        Benchmark or dataset identifier, when applicable.
    domains : list of str, optional
        Evaluation domains scheduled for execution.
    evaluator_names : list of str, optional
        Names of evaluators participating in the suite.
    """

    evaluation_id: str
    dataset_id: str | None = None
    domains: list[str] = Field(default_factory=list)
    evaluator_names: list[str] = Field(default_factory=list)


class AlignmentCompleted(EvaluationEvent):
    """A graph alignment pass between predicted and reference structures completed.

    Attributes
    ----------
    alignment_id : str
        Deterministic identifier of the computed :class:`GraphAlignment`.
    run_id : str
        Evaluated pipeline run identifier.
    dataset_id : str
        Reference dataset identifier.
    domain : str
        Evaluation domain scoped by the alignment.
    aligner_fingerprint : str
        Deterministic fingerprint of the aligner configuration.
    matched_nodes : int, default 0
        Number of aligned predicted-to-reference node pairs.
    matched_edges : int, default 0
        Number of aligned predicted-to-reference edge or hyperedge pairs.
    duration_seconds : float, default 0.0
        Wall-clock alignment execution time in seconds.
    cache_hit : bool, default False
        Whether the alignment was served from disk cache.
    """

    alignment_id: str
    dataset_id: str
    domain: str
    aligner_fingerprint: str
    matched_nodes: int = 0
    matched_edges: int = 0
    duration_seconds: float = 0.0
    cache_hit: bool = False


class EvaluatorSliceCompleted(EvaluationEvent):
    """A single evaluator slice completed scoring.

    Attributes
    ----------
    evaluation_id : str
        Parent evaluation identifier.
    run_id : str
        Evaluated pipeline run identifier.
    evaluator_name : str
        Name of the evaluator producing the slice.
    domain : str
        Evaluation domain of the slice.
    slice_name : str, default "overall"
        Slice or stratum label (e.g., ``"overall"``, ``"language:de"``).
    metrics : dict of str to float, optional
        Scalar metric values computed for this slice.
    duration_seconds : float, default 0.0
        Wall-clock evaluator slice execution time in seconds.
    evaluator_fingerprint : str or None, optional
        Deterministic fingerprint of the evaluator instance.
    """

    evaluation_id: str
    evaluator_name: str
    domain: str
    slice_name: str = "overall"
    metrics: dict[str, float] = Field(default_factory=dict)
    duration_seconds: float = 0.0
    evaluator_fingerprint: str | None = None


class EvaluationCompleted(EvaluationEvent):
    """An evaluation run has completed.

    Attributes
    ----------
    evaluation_id : str
        ID of the evaluation.
    run_id : str
        ID of the pipeline run.
    metrics : dict[str, float]
        Metrics computed during evaluation.
    outcome : str
        Overall outcome of the evaluation.
    dataset_id : str or None, optional
        Benchmark or dataset identifier, when applicable.
    domain : str or None, optional
        Primary evaluation domain when scoped to a single domain.
    duration_seconds : float, default 0.0
        Total evaluation wall-clock duration in seconds.
    authoritative : bool, default True
        Whether provenance and usage telemetry bindings are authoritative.
    evaluator_fingerprints : dict of str to str, optional
        Mapping of evaluator name to deterministic fingerprint.
    """

    evaluation_id: str
    metrics: dict[str, float]
    outcome: str
    dataset_id: str | None = None
    domain: str | None = None
    duration_seconds: float = 0.0
    authoritative: bool = True
    evaluator_fingerprints: dict[str, str] = Field(default_factory=dict)


class EvaluationScoreLogged(BaseEvent):
    """An evaluation metric or quality score was logged.

    Attributes
    ----------
    metric_name : str
        Name of the metric (e.g., "oep_score", "relation_confidence", "cluster_modularity").
    score : float
        Numeric value of the metric.
    comment : str, optional
        Optional human-readable explanation or context.
    target_id : str, optional
        Target entity, triple, cluster, or phase identifier.
    """

    metric_name: str
    score: float
    comment: str | None = None
    target_id: str | None = None


class ValidationViolationDetected(BaseEvent):
    """A graph validation violation was detected.

    Attributes
    ----------
    rule_name : str
        Name of the violated rule.
    source_id : str
        ID of the source node.
    target_id : str
        ID of the target node.
    description : str
        Description of the violation.
    severity : {'error', 'warning', 'info'}, default 'error'
        Configured policy severity for the violated rule.
    item_type : {'node', 'relation', 'component', 'arg_relation', 'global'}, default 'global'
        Ontology element category associated with the violation.
    schema_fingerprint : str or None, optional
        SHA-256 fingerprint of the ``SchemaConfig`` evaluated during validation.
    """

    rule_name: str
    source_id: str
    target_id: str
    description: str
    severity: DiagnosticSeverity = "error"
    item_type: SchemaConstraintScope = "global"
    schema_fingerprint: str | None = None


class DecisionEvaluationStarted(BaseEvent):
    """Event emitted when a System 1 decision engine evaluation begins.

    Attributes
    ----------
    engine_name : str
        Identifier or class name of the decision engine.
    primitive : str
        Decision primitive kind ("noul", "choice", "score").
    question : str
        Evaluation question or proposition text.
    state_hash : str
        Stable SHA-256 hash of the input state block.
    state_character_count : int
        Character length of the serialized state block.
    """

    engine_name: str
    primitive: str
    question: str
    state_hash: str
    state_character_count: int


class DecisionEvaluationCompleted(BaseEvent):
    """Event emitted when a System 1 decision engine evaluation completes.

    Attributes
    ----------
    engine_name : str
        Identifier or class name of the decision engine.
    primitive : str
        Decision primitive kind ("noul", "choice", "score").
    question : str
        Evaluation question or proposition text.
    prompt_name : str, optional
        Name of the prompt bundle if resolved via prompt management.
    prompt_version : str or int, optional
        Version of the prompt bundle.
    prompt_label : str, optional
        Deployment label of the prompt (e.g., 'production').
    selected_value : Any
        Evaluation output value (selected option, boolean passed, or score level).
    class_probability : float
        Softmax probability P(y=c|x) of the selected option.
    empirical_accuracy : float
        Calibrated empirical accuracy frequency (Laya action.act_probability).
    probabilities : dict of str to float, optional
        Categorical probability distribution.
    prediction_set : list of str, optional
        Conformal prediction set guaranteeing 1 - alpha coverage.
    is_stochastic_audit : bool
        Whether this evaluation was randomly routed for System 2 validation.
    duration_seconds : float
        Inference latency in seconds.
    tokens_saved_estimate : int
        Estimated generative LLM tokens saved by System 1 fast-exit.
    """

    engine_name: str
    primitive: str
    question: str
    prompt_name: str | None = None
    prompt_version: str | int | None = None
    prompt_label: str | None = None
    selected_value: Any = None
    class_probability: float = 0.0
    empirical_accuracy: float = 0.0
    probabilities: dict[str, float] | None = None
    prediction_set: list[str] | None = None
    is_stochastic_audit: bool = False
    duration_seconds: float = 0.0
    tokens_saved_estimate: int = 0


class DecisionGatingTriggered(BaseEvent):
    """Event emitted when dynamic decision gating or fast-exit routing triggers.

    Attributes
    ----------
    gate_name : str
        Name of the gating checkpoint (e.g., 'gleaning_check', 'acc_triage',
        'cartesian_pair_filter', 'fusion_gate').
    action_taken : str
        Action triggered ('fast_exit', 'escalated_to_llm', 'stochastic_audit',
        'loop_terminated').
    empirical_accuracy : float
        Empirical accuracy estimate of the underlying decision.
    threshold : float
        Decision threshold used to gate the action.
    prediction_set_size : int, optional
        Size of the conformal prediction set at gating time.
    """

    gate_name: str
    action_taken: str
    empirical_accuracy: float
    threshold: float
    prediction_set_size: int | None = None


class ModalStrengthResolved(BaseEvent):
    """An authorial propositional modal strength was resolved for a TheoryAtom.

    Attributes
    ----------
    atom_id : str
        Identifier of the target TheoryAtom.
    modal_strength : float
        Resolved authorial propositional modal certainty M(phi) in [0.0, 1.0].
    resolver_type : str
        Strategy/resolver used ('structural', 'decision_engine', 'hybrid').
    scope_type : str, optional
        Structuralist scope type (e.g. 'Essentieller Allsatz').
    epistemic_status : str, optional
        Epistemic status (e.g. 'Synthetisch', 'Analytisch').
    raw_engine_score : float, optional
        Unclamped linguistic certitude score from DecisionEngine, if evaluated.
    clamped : bool, default False
        Whether the engine score was clamped by structuralist syntactic bounds.
    """

    atom_id: str
    modal_strength: float
    resolver_type: str
    scope_type: str | None = None
    epistemic_status: str | None = None
    raw_engine_score: float | None = None
    clamped: bool = False


class QualityGateEvaluated(BaseEvent):
    """An inter-phase epistemic quality gate was evaluated on phase artifacts.

    Attributes
    ----------
    gate_name : str
        Unique identifier of the quality gate.
    phase_key : str
        Machine key of the evaluated pipeline phase.
    passed : bool
        Whether the quality gate check passed.
    severity : str
        Evaluation outcome severity ('pass', 'warn', 'halt').
    metrics : dict of str to float
        Quantitative telemetry metrics computed by the gate.
    message : str, default ""
        Human-readable diagnostic summary.
    """

    gate_name: str
    phase_key: str
    passed: bool
    severity: str = "pass"
    metrics: dict[str, float] = Field(default_factory=dict)
    message: str = ""


class EpistemicDeficitDetected(BaseEvent):
    """Emitted when a top-down epistemic deficit signal is detected (ISSUE-053).

    Attributes
    ----------
    deficit_id : str
        Deterministic identifier of the detected epistemic deficit.
    deficit_kind : str
        Canonical deficit classification (``enthymeme_gap``,
        ``polysemy_collision``, or ``ungrounded_axiom``).
    severity : float, default 0.5
        Normalized severity score in ``[0.0, 1.0]``.
    target_chunk_ids : list of str, optional
        Target L1 chunk identifiers flagged for localized refinement.
    target_entity_ids : list of str, optional
        Target L2 entity identifiers implicated by the deficit.
    target_atom_ids : list of str, optional
        Target L3 theory atom identifiers exhibiting the deficit.
    target_relation_ids : list of str, optional
        Target L3 theory relation identifiers implicated by the deficit.
    theory_id : str or None, optional
        Identifier of the conditioning Theory-Element, if applicable.
    refinement_pass : int, default 0
        Refinement cycle index during which this deficit was detected.
    rationale : str, default ""
        Diagnostic explanation of why the deficit was emitted.
    """

    deficit_id: str
    deficit_kind: str
    severity: float = Field(default=0.5, ge=0.0, le=1.0)
    target_chunk_ids: list[str] = Field(default_factory=list)
    target_entity_ids: list[str] = Field(default_factory=list)
    target_atom_ids: list[str] = Field(default_factory=list)
    target_relation_ids: list[str] = Field(default_factory=list)
    theory_id: str | None = None
    refinement_pass: int = Field(default=0, ge=0)
    rationale: str = ""


class RefinementCycleStarted(BaseEvent):
    """Emitted when a bounded hermeneutic refinement cycle begins execution.

    Attributes
    ----------
    refinement_pass : int, default 1
        1-based index of the refinement pass starting execution.
    deficit_count : int, default 0
        Number of prioritized deficits scheduled for this refinement cycle.
    deficit_ids : list of str, optional
        Identifiers of the scheduled deficits.
    target_chunk_ids : list of str, optional
        Distinct L1 chunk identifiers targeted across scheduled deficits.
    target_entity_ids : list of str, optional
        Distinct L2 entity identifiers targeted across scheduled deficits.
    """

    refinement_pass: int = Field(default=1, ge=0)
    deficit_count: int = Field(default=0, ge=0)
    deficit_ids: list[str] = Field(default_factory=list)
    target_chunk_ids: list[str] = Field(default_factory=list)
    target_entity_ids: list[str] = Field(default_factory=list)


class RefinementCycleCompleted(BaseEvent):
    """Emitted when a bounded hermeneutic refinement cycle finishes execution.

    Attributes
    ----------
    refinement_pass : int, default 1
        1-based index of the completed refinement pass.
    resolved_deficit_count : int, default 0
        Number of epistemic deficits resolved during this pass.
    remaining_deficit_count : int, default 0
        Number of epistemic deficits remaining after post-refinement re-evaluation.
    resolved_deficit_ids : list of str, optional
        Identifiers of deficits resolved during this pass.
    delta_artifact_count : int, default 0
        Total number of delta artifacts emitted during this pass.
    duration_seconds : float, default 0.0
        Wall-clock duration of the refinement cycle in seconds.
    converged : bool, default False
        True when no further actionable deficits remain or no delta was produced.
    """

    refinement_pass: int = Field(default=1, ge=0)
    resolved_deficit_count: int = Field(default=0, ge=0)
    remaining_deficit_count: int = Field(default=0, ge=0)
    resolved_deficit_ids: list[str] = Field(default_factory=list)
    delta_artifact_count: int = Field(default=0, ge=0)
    duration_seconds: float = Field(default=0.0, ge=0.0)
    converged: bool = False


PipelineEvent = (
    EntityProcessed
    | DenseCandidatesGenerated
    | RerankerScoreAssigned
    | CandidateRejectedByThreshold
    | LLMRelationDecoded
    | SchemaValidationRejectedRelation
    | TripleCommitted
    | FusionDecisionMade
    | PhaseCompleted
    | PhaseReused
    | PhaseFailed
    | RunStarted
    | RunCompleted
    | RunFailed
    | ComponentStarted
    | ComponentCompleted
    | LLMDurationMeasured
    | LLMGenerationCompleted
    | EmbeddingGenerationCompleted
    | ArtifactProjected
    | ChunksGenerated
    | EntityLinkingCandidatesRetrieved
    | EntityLinkingReranked
    | EntityMaturationSynthesized
    | EntityConceptionStratified
    | EnvelopeInjectionAttempted
    | EnvelopeInjectionFailed
    | ProgressStarted
    | ProgressAdvanced
    | ProgressCompleted
    | EvaluationStarted
    | AlignmentCompleted
    | EvaluatorSliceCompleted
    | EvaluationCompleted
    | EvaluationScoreLogged
    | ValidationViolationDetected
    | DecisionEvaluationStarted
    | DecisionEvaluationCompleted
    | DecisionGatingTriggered
    | ModalStrengthResolved
    | QualityGateEvaluated
    | EpistemicDeficitDetected
    | RefinementCycleStarted
    | RefinementCycleCompleted
)


def get_event_type_name(event: BaseEvent) -> str:
    """Get the type name of an event for serialization/logging.

    Parameters
    ----------
    event : BaseEvent
        The event instance.

    Returns
    -------
    str
        Name of the event class.
    """
    return event.__class__.__name__


def serialize_event(event: BaseEvent) -> dict[str, Any]:
    """Serialize an event to a dictionary.

    Parameters
    ----------
    event : BaseEvent
        The event instance to serialize.

    Returns
    -------
    dict of str to Any
        Dictionary representation of the event.
    """
    return event.model_dump()
