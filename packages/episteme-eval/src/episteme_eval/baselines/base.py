"""Shared baseline port protocols, usage telemetry capture, and snapshot helpers.

Pure ``episteme-eval`` core module with zero ``episteme-pipeline`` imports.
"""

from __future__ import annotations

import json
import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from episteme_contracts.artifact_projection import ProjectedEpistemicState
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.evaluation import (
    CostLatencyProfile,
    PromptRegime,
    ProvenanceBinding,
)
from episteme_contracts.events import LLMGenerationCompleted, PipelineEvent
from episteme_contracts.events_bus import (
    EventEmitter,
    EventObserver,
    NoOpEventEmitter,
    get_event_emitter,
    use_event_emitter,
)
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.models import (
    CrossEncoder,
    EmbeddingModel,
    RelationReranker,
    StructuredLLM,
)
from episteme_contracts.protocols.query import GraphReader
from episteme_contracts.runs import RunUsageSummary
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.hydration.graph_reader import InMemoryEmbeddingGraphReader
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotCascadeView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotRetrievalView,
    SnapshotTemporalTrajectoryView,
    SnapshotTheoryNetView,
)
from episteme_eval.retrievers.budget import TokenBudgeter

DEFAULT_BASELINE_PRICING: dict[str, dict[str, float]] = {
    "gpt-4o-mini": {"prompt": 0.15, "completion": 0.60},
    "gpt-4o": {"prompt": 2.50, "completion": 10.00},
    "deepseek-chat": {"prompt": 0.27, "completion": 1.10},
    "claude-3-5-sonnet": {"prompt": 3.00, "completion": 15.00},
}


@runtime_checkable
class ModelPortsLike(Protocol):
    """Structural protocol satisfied by ``ModelPorts`` and :class:`EvalModelPorts`.

    Allows ``episteme-eval`` core baselines to accept the exact same
    ``ModelPorts`` bundle injected into ``Pipeline.builder(...)`` without
    importing ``episteme_pipeline``.
    """

    llm: Any
    embedding_model: Any


@runtime_checkable
class PromptBundleLike(Protocol):
    """Structural protocol for prompt bundles carrying ``direct_template``."""

    direct_template: str

    def fingerprint(self) -> Any:
        """Return deterministic fingerprint payload."""
        ...


@dataclass(frozen=True, slots=True)
class EvalModelPorts:
    """Pure-contract model port bundle for standalone ``episteme-eval`` baselines.

    Parameters
    ----------
    llm : StructuredLLM or None, default None
        Structured LLM collaborator.
    embedding_model : EmbeddingModel or None, default None
        Embedding model collaborator.
    cross_encoder : CrossEncoder or None, default None
        Optional text-pair cross-encoder.
    relation_reranker : RelationReranker or None, default None
        Optional structural/textual relation reranker.
    """

    llm: StructuredLLM | None = None
    embedding_model: EmbeddingModel | None = None
    cross_encoder: CrossEncoder | None = None
    relation_reranker: RelationReranker | None = None


@dataclass(frozen=True, slots=True)
class BaselineExecutionResult:
    """Immutable result emitted by Tier-0, Tier-1, and external baselines.

    Attributes
    ----------
    run_id : str
        Unique baseline run identifier.
    baseline_name : str
        Human/machine name of the executed baseline.
    baseline_fingerprint : str
        Deterministic SHA-256 fingerprint of the baseline configuration.
    tier : {"tier0_floor", "tier1_same_backbone", "external"}
        Baseline tier separating deterministic floors from same-backbone LLMs.
    snapshot : RunSnapshot
        Hydrated immutable snapshot exposing all seven SRP role views.
    usage_summary : RunUsageSummary
        Billed vs. cached token, latency, and USD cost summary.
    cost_profile : CostLatencyProfile
        Cost/latency profile synchronized with ``snapshot.cost_profile``.
    empty_prediction_rate : float
        Fraction of evaluated units producing zero entities/triples/atoms.
    schema_parse_failure_rate : float
        Fraction of LLM calls failing structured schema decoding.
    total_units : int
        Total number of input units (documents or chunks) processed.
    empty_units : int
        Count of input units yielding empty predictions.
    parse_failure_units : int
        Count of input units failing structured schema validation.
    metadata : dict of str to Any
        Auxiliary execution diagnostics.
    """

    run_id: str
    baseline_name: str
    baseline_fingerprint: str
    tier: Literal["tier0_floor", "tier1_same_backbone", "external"]
    snapshot: RunSnapshot
    usage_summary: RunUsageSummary
    cost_profile: CostLatencyProfile
    empty_prediction_rate: float
    schema_parse_failure_rate: float
    total_units: int
    empty_units: int
    parse_failure_units: int
    metadata: dict[str, Any] = field(default_factory=dict)


class _ForwardingBaselineEmitter:
    """Minimal ``EventEmitter`` forwarding events to observers and an outer emitter."""

    def __init__(self, outer: EventEmitter | None = None) -> None:
        """Initialize the forwarding emitter."""
        self._outer = (
            outer
            if outer is not None and not isinstance(outer, NoOpEventEmitter)
            else None
        )
        self._observers: list[EventObserver] = []

    def emit(self, event: PipelineEvent) -> None:
        """Emit ``event`` to registered observers and any outer emitter."""
        for obs in list(self._observers):
            obs.on_event(event)
        if self._outer is not None:
            self._outer.emit(event)

    def register_observer(self, observer: EventObserver) -> None:
        """Register an observer on this forwarding emitter."""
        if observer not in self._observers:
            self._observers.append(observer)

    def unregister_observer(self, observer: EventObserver) -> None:
        """Unregister an observer from this forwarding emitter."""
        if observer in self._observers:
            self._observers.remove(observer)

    def flush(self) -> None:
        """Flush local observers and the outer emitter."""
        for obs in list(self._observers):
            obs.flush()
        if self._outer is not None:
            self._outer.flush()

    def get_observer_telemetry(self) -> dict[str, Any]:
        """Return empty delivery telemetry matching :class:`EventEmitter`."""
        return {"events_delivered": {}, "observer_errors": {}}


class BaselineUsageRecorder:
    """Observer capturing billed-vs-cached LLM usage for baseline executions.

    Listens for :class:`LLMGenerationCompleted` events emitted on the active
    ``contextvars`` event bus and also supports deterministic ``tiktoken``-backed
    fallback accounting via :meth:`record_fallback_call` when injected mock or
    bare LLMs do not emit events directly.
    """

    def __init__(
        self,
        *,
        model_pricing: Mapping[str, Mapping[str, float]] | None = None,
        budgeter: TokenBudgeter | None = None,
    ) -> None:
        """Initialize the baseline usage recorder."""
        merged: dict[str, dict[str, float]] = {
            k: dict(v) for k, v in DEFAULT_BASELINE_PRICING.items()
        }
        if model_pricing:
            for model_name, rates in model_pricing.items():
                merged[model_name] = {
                    "prompt": float(rates.get("prompt", 0.0)),
                    "completion": float(rates.get("completion", 0.0)),
                }
        self._pricing_table = merged
        self._budgeter = budgeter or TokenBudgeter()
        self.billed_prompt_tokens: int = 0
        self.billed_completion_tokens: int = 0
        self.cached_prompt_tokens: int = 0
        self.cached_completion_tokens: int = 0
        self.cached_llm_hits: int = 0
        self.estimated_billed_cost_usd: float = 0.0
        self.estimated_total_cost_usd: float = 0.0
        self.observed_model_pricing: dict[str, dict[str, float]] = {}
        self.observed_event_count: int = 0

    def _resolve_rates(self, model_name: str) -> dict[str, float]:
        """Resolve per-1M token USD pricing for ``model_name``."""
        if not model_name:
            return {"prompt": 0.0, "completion": 0.0}
        if model_name in self._pricing_table:
            return dict(self._pricing_table[model_name])
        lowered = model_name.lower()
        tail = lowered.split("/")[-1]
        if tail in self._pricing_table:
            return dict(self._pricing_table[tail])
        for key in sorted(self._pricing_table, key=len, reverse=True):
            if key.lower() in lowered:
                return dict(self._pricing_table[key])
        return {"prompt": 0.0, "completion": 0.0}

    def on_event(self, event: PipelineEvent) -> None:
        """Aggregate token, cache, and USD cost telemetry from ``event``."""
        if not isinstance(event, LLMGenerationCompleted):
            return
        self.observed_event_count += 1
        rates = self._resolve_rates(event.model_name)
        if event.model_name:
            self.observed_model_pricing[event.model_name] = rates
        prompt_str = (
            event.prompt
            if isinstance(event.prompt, str)
            else json.dumps(event.prompt, default=str, ensure_ascii=False)
        )
        p_tokens = int(event.prompt_tokens)
        c_tokens = int(event.completion_tokens)
        if p_tokens == 0 and prompt_str:
            p_tokens = self._budgeter.count_tokens(prompt_str)
        if c_tokens == 0 and event.output_text:
            c_tokens = self._budgeter.count_tokens(event.output_text)

        cost = (
            p_tokens * rates["prompt"] + c_tokens * rates["completion"]
        ) / 1_000_000.0
        if event.cached:
            self.cached_llm_hits += 1
            self.cached_prompt_tokens += p_tokens
            self.cached_completion_tokens += c_tokens
            self.estimated_total_cost_usd += cost
        else:
            self.billed_prompt_tokens += p_tokens
            self.billed_completion_tokens += c_tokens
            self.estimated_billed_cost_usd += cost
            self.estimated_total_cost_usd += cost

    def flush(self) -> None:
        """No-op flush for in-memory baseline usage recorder."""

    def record_fallback_call(
        self,
        *,
        prompt_text: str,
        output_text: str,
        cached: bool = False,
        model_name: str = "",
    ) -> None:
        """Account for an LLM call that did not emit ``LLMGenerationCompleted``."""
        p_tokens = self._budgeter.count_tokens(prompt_text)
        c_tokens = self._budgeter.count_tokens(output_text)
        rates = self._resolve_rates(model_name)
        if model_name:
            self.observed_model_pricing[model_name] = rates
        cost = (
            p_tokens * rates["prompt"] + c_tokens * rates["completion"]
        ) / 1_000_000.0
        if cached:
            self.cached_llm_hits += 1
            self.cached_prompt_tokens += p_tokens
            self.cached_completion_tokens += c_tokens
            self.estimated_total_cost_usd += cost
        else:
            self.billed_prompt_tokens += p_tokens
            self.billed_completion_tokens += c_tokens
            self.estimated_billed_cost_usd += cost
            self.estimated_total_cost_usd += cost

    def build_usage_summary(
        self,
        *,
        stage_name: str,
        wall_clock_seconds: float,
    ) -> RunUsageSummary:
        """Build an immutable :class:`RunUsageSummary` from captured baseline telemetry."""
        return RunUsageSummary(
            billed_prompt_tokens=self.billed_prompt_tokens,
            billed_completion_tokens=self.billed_completion_tokens,
            cached_prompt_tokens=self.cached_prompt_tokens,
            cached_completion_tokens=self.cached_completion_tokens,
            prompt_tokens=self.billed_prompt_tokens + self.cached_prompt_tokens,
            completion_tokens=(
                self.billed_completion_tokens + self.cached_completion_tokens
            ),
            cached_llm_hits=self.cached_llm_hits,
            stage_latencies_seconds={
                stage_name: round(max(0.0, wall_clock_seconds), 6)
            },
            estimated_billed_cost_usd=round(self.estimated_billed_cost_usd, 8),
            estimated_total_cost_usd=round(self.estimated_total_cost_usd, 8),
            model_pricing_metadata={
                k: dict(v) for k, v in self.observed_model_pricing.items()
            },
        )


@contextmanager
def capture_baseline_usage(
    *,
    model_pricing: Mapping[str, Mapping[str, float]] | None = None,
    budgeter: TokenBudgeter | None = None,
) -> Generator[BaselineUsageRecorder]:
    """Bind a :class:`BaselineUsageRecorder` to the task-local event bus."""
    recorder = BaselineUsageRecorder(model_pricing=model_pricing, budgeter=budgeter)
    emitter = _ForwardingBaselineEmitter(get_event_emitter())
    emitter.register_observer(recorder)
    with use_event_emitter(emitter):
        yield recorder


def fingerprint_collaborator(obj: Any) -> Any:
    """Return deterministic fingerprint for a collaborator without reflection."""
    if obj is None:
        return None
    if isinstance(obj, Fingerprintable):
        return obj.fingerprint()
    return {"class": type(obj).__name__}


def resolve_prompt_bundle(
    prompt: str | PromptBundleLike | None,
    default_template: str,
) -> tuple[str | PromptBundleLike, str, Any]:
    """Resolve raw prompt bundle, template text, and deterministic fingerprint."""
    if prompt is None:
        return default_template, default_template, stable_fingerprint(default_template)
    if isinstance(prompt, str):
        return prompt, prompt, stable_fingerprint(prompt)
    return prompt, prompt.direct_template, prompt.fingerprint()


def resolve_prompt_template(
    prompt: str | PromptBundleLike | None,
    default_template: str,
) -> tuple[str, Any]:
    """Resolve raw prompt string and fingerprint payload from string or bundle."""
    _, template, fp = resolve_prompt_bundle(prompt, default_template)
    return template, fp


def build_baseline_snapshot(
    *,
    run_id: str,
    baseline_name: str,
    baseline_fingerprint: str,
    schema: SchemaConfig | None = None,
    documents: Sequence[L1Document] = (),
    chunks: Sequence[L1Chunk] = (),
    entities: Sequence[L2Entity] = (),
    local_triples: Sequence[L2Triple] = (),
    global_triples: Sequence[L2Triple] = (),
    theory_atoms: Sequence[TheoryAtom] = (),
    theory_relations: Sequence[TheoryRelation] = (),
    usage_summary: RunUsageSummary | None = None,
    wall_clock_seconds: float = 0.0,
    embedding_model: EmbeddingModel | None = None,
    graph_reader: GraphReader | None = None,
    authoritative: bool = True,
    method_fingerprints: Mapping[str, str] | None = None,
    prompt_regime: PromptRegime | None = None,
    episteme_prompt_fp: str | None = None,
    baseline_prompt_fp: str | None = None,
) -> tuple[RunSnapshot, CostLatencyProfile]:
    """Construct a complete immutable :class:`RunSnapshot` for a baseline run."""
    active_schema = schema or DEFAULT_SCHEMA
    state = ProjectedEpistemicState(
        documents=list(documents),
        chunks=list(chunks),
        entities=list(entities),
        local_triples=list(local_triples),
        global_triples=list(global_triples),
        theory_atoms=list(theory_atoms),
        theory_relations=list(theory_relations),
        canonical_theory_atoms=list(theory_atoms),
        canonical_theory_relations=list(theory_relations),
    )

    resolved_usage = usage_summary or RunUsageSummary(
        stage_latencies_seconds={baseline_name: round(max(0.0, wall_clock_seconds), 6)}
    )
    cost_profile = CostLatencyProfile.from_usage_summary(
        resolved_usage,
        wall_clock_seconds=wall_clock_seconds,
    )

    input_fp = stable_fingerprint(
        {
            "documents": [d.model_dump(mode="json") for d in state.documents],
            "chunks": [
                {
                    "id": c.id,
                    "source_doc_id": c.source_doc_id,
                    "sequence_index": c.sequence_index,
                    "text": c.text,
                }
                for c in state.chunks
            ],
        }
    )
    provenance = ProvenanceBinding(
        run_id=run_id,
        schema_version=active_schema.version,
        input_fingerprint=input_fp,
        config_fingerprint=baseline_fingerprint,
        method_fingerprints=dict(
            method_fingerprints or {baseline_name: baseline_fingerprint}
        ),
        evaluation_regime="full_document_haystack",
        completeness_regime="exhaustive_cwa",
        authoritative=authoritative,
        prompt_regime=prompt_regime,
        episteme_prompt_fp=episteme_prompt_fp,
        baseline_prompt_fp=baseline_prompt_fp,
    )

    grounding_view = SnapshotGroundingView.from_projected_state(state)
    kg_view = SnapshotKnowledgeGraphView.from_projected_state(state)
    arg_view = SnapshotArgumentGraphView.from_projected_state(
        state, schema=active_schema
    )
    theory_view = SnapshotTheoryNetView.from_projected_state(
        state, schema=active_schema
    )
    cascade_view = SnapshotCascadeView(conformal_records=())
    resolved_reader: GraphReader = graph_reader or InMemoryEmbeddingGraphReader(
        documents=state.documents,
        chunks=state.chunks,
        entities=state.entities,
        triples=[*state.local_triples, *state.global_triples],
        theory_atoms=state.canonical_theory_atoms,
        theory_relations=state.canonical_theory_relations,
        embedding_model=embedding_model,
    )
    retrieval_view = SnapshotRetrievalView(
        graph_reader=resolved_reader,
        cost_profile=cost_profile,
    )
    temporal_view = SnapshotTemporalTrajectoryView(
        epoch_snapshots=(theory_view,),
        cost_profile=cost_profile,
    )
    snapshot = RunSnapshot(
        run_id=run_id,
        manifest=None,
        provenance=provenance,
        cost_profile=cost_profile,
        schema=active_schema,
        grounding=grounding_view,
        knowledge_graph=kg_view,
        argument_graph=arg_view,
        theory_net=theory_view,
        cascade=cascade_view,
        retrieval=retrieval_view,
        temporal_trajectory=temporal_view,
    )
    return snapshot, cost_profile


def monotonic_now() -> float:
    """Return high-resolution monotonic timer value in seconds."""
    return time.perf_counter()


__all__ = [
    "DEFAULT_BASELINE_PRICING",
    "BaselineExecutionResult",
    "BaselineUsageRecorder",
    "EvalModelPorts",
    "ModelPortsLike",
    "PromptBundleLike",
    "build_baseline_snapshot",
    "capture_baseline_usage",
    "fingerprint_collaborator",
    "monotonic_now",
    "resolve_prompt_bundle",
    "resolve_prompt_template",
]
