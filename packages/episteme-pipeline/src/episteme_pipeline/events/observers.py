"""
Event observers for the pipeline event system.

Observers translate domain events into various outputs:
- Logs
- JSONL event streams
- Metrics aggregations
- Observability traces
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Self, TextIO

from episteme_contracts.evaluation import ConformalDecisionRecord
from episteme_contracts.events import (
    CandidateRejectedByThreshold,
    DecisionEvaluationCompleted,
    DecisionGatingTriggered,
    DenseCandidatesGenerated,
    EntityMaturationSynthesized,
    EpistemicDeficitDetected,
    LLMGenerationCompleted,
    LLMRelationDecoded,
    PhaseCompleted,
    PipelineEvent,
    RefinementCycleCompleted,
    RefinementCycleStarted,
    RerankerScoreAssigned,
    SchemaValidationRejectedRelation,
    TripleCommitted,
    get_event_type_name,
    serialize_event,
)
from episteme_contracts.events_bus import EventObserver, ResettableTelemetry
from episteme_contracts.fingerprint import FingerprintExcluded
from episteme_contracts.runs import RunUsageSummary


class LoggingObserver(EventObserver):
    """Observer that emits compact logs for events.

    This observer converts domain events into human-readable log messages
    with appropriate log levels based on event types.

    Parameters
    ----------
    logger : logging.Logger, optional
        Logger instance to use. If not provided, uses module logger.
    """

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.logger = logger or logging.getLogger(__name__)

    def on_event(self, event: PipelineEvent) -> None:
        """Log the event with appropriate level based on event type.

        Parameters
        ----------
        event : PipelineEvent
            The event to log.
        """
        event_type = get_event_type_name(event)
        serialized = serialize_event(event)

        # Customize log messages based on event type
        if isinstance(event, DenseCandidatesGenerated):
            self.logger.info(
                f"Dense retrieval: {event.candidate_count} candidates from "
                f"{event.entities_count} entities"
            )
        elif isinstance(event, RerankerScoreAssigned):
            status = "ACCEPTED" if event.accepted else "REJECTED"
            self.logger.info(
                f"Reranker scored {event.score:.3f} for {event.candidate_pair} "
                f"({status} at threshold {event.threshold})"
            )
        elif isinstance(event, CandidateRejectedByThreshold):
            self.logger.debug(
                f"Candidate {event.candidate_pair} rejected: "
                f"score {event.score:.3f} < threshold {event.threshold}"
            )
        elif isinstance(event, LLMRelationDecoded):
            if event.relation:
                self.logger.info(
                    f"LLM decoded relation '{event.relation}' for {event.candidate_pair} "
                    f"(confidence: {event.confidence:.3f})"
                )
            else:
                self.logger.debug(f"LLM found no relation for {event.candidate_pair}")
        elif isinstance(event, SchemaValidationRejectedRelation):
            self.logger.warning(
                f"Schema validation rejected relation '{event.relation}' "
                f"for {event.candidate_pair}: {event.reason}"
            )
        elif isinstance(event, TripleCommitted):
            self.logger.info(
                f"Committed triple: {event.subject_id} --{event.predicate}--> "
                f"{event.object_id} (confidence: {event.confidence:.3f})"
            )
        elif isinstance(event, EntityMaturationSynthesized):
            self.logger.info(
                f"Synthesized mature description for entity '{event.entity_name}' "
                f"using top {event.top_k_used} of {event.envelope_count} envelopes."
            )
        elif isinstance(event, EpistemicDeficitDetected):
            self.logger.info(
                f"Epistemic deficit [{event.deficit_kind}] '{event.deficit_id}' "
                f"(severity={event.severity:.3f}, pass={event.refinement_pass}, "
                f"chunks={len(event.target_chunk_ids)}, entities={len(event.target_entity_ids)})"
            )
        elif isinstance(event, RefinementCycleStarted):
            self.logger.info(
                f"Hermeneutic refinement cycle {event.refinement_pass} started "
                f"for {event.deficit_count} deficit(s) across "
                f"{len(event.target_chunk_ids)} chunk(s) and {len(event.target_entity_ids)} entity(ies)."
            )
        elif isinstance(event, RefinementCycleCompleted):
            self.logger.info(
                f"Hermeneutic refinement cycle {event.refinement_pass} completed: "
                f"resolved={event.resolved_deficit_count}, remaining={event.remaining_deficit_count}, "
                f"delta_artifacts={event.delta_artifact_count}, converged={event.converged} "
                f"({event.duration_seconds:.3f}s)"
            )
        else:
            # Generic logging for other events
            self.logger.debug(f"{event_type}: {serialized}")

    def flush(self) -> None:
        """Flush logger handlers."""
        for handler in self.logger.handlers:
            handler.flush()


class JsonlRunObserver(EventObserver):
    """Observer that writes event records to a JSONL file.

    This observer writes events as JSON lines to a file, suitable for
    research analysis and audit trails.

    Parameters
    ----------
    file_path : str or Path
        Path to the JSONL file to write events to.
    """

    def __init__(self, file_path: str | Path) -> None:
        self.file_path = Path(file_path)
        self.file_handle: TextIO | None = None

    def __enter__(self) -> Self:
        """Open the file for writing.

        Creates parent directories if they don't exist.

        Returns
        -------
        JsonlRunObserver
            Self for context manager use.
        """
        # Ensure parent directory exists
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self.file_handle = self.file_path.open("w", encoding="utf-8")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Close the file.

        Parameters
        ----------
        exc_type : type
            Exception type if an exception occurred.
        exc_val : Exception
            Exception instance if an exception occurred.
        exc_tb : traceback
            Traceback if an exception occurred.
        """
        if self.file_handle:
            self.file_handle.close()
            self.file_handle = None

    def on_event(self, event: PipelineEvent) -> None:
        """Write the event as a JSON line.

        Parameters
        ----------
        event : PipelineEvent
            The event to write to the file.

        Raises
        ------
        RuntimeError
            If the observer is not being used as a context manager.
        """
        if not self.file_handle:
            raise RuntimeError("JsonlRunObserver must be used as a context manager")

        # Add event type to serialized data
        serialized = serialize_event(event)
        serialized["_event_type"] = get_event_type_name(event)
        # Ensure datetimes and other non-JSON types are serialized
        self.file_handle.write(json.dumps(serialized, default=str) + "\n")
        self.file_handle.flush()

    def flush(self) -> None:
        """Flush the underlying JSONL file buffer to disk."""
        if self.file_handle:
            self.file_handle.flush()


class MetricsObserver(EventObserver):
    """Observer that aggregates metrics from events.

    This observer collects statistics from events, such as acceptance rates
    and counts of various event types.
    """

    def __init__(self) -> None:
        self.event_counts: dict[str, int] = defaultdict(int)
        self.candidate_acceptance_rates: dict[str, dict[str, int]] = defaultdict(
            lambda: {"total": 0, "accepted": 0}
        )
        self.total_triples_committed = 0
        self.epistemic_deficits_detected: dict[str, int] = defaultdict(int)
        self.refinement_cycles_completed = 0
        self.refinement_deficits_resolved = 0

    def on_event(self, event: PipelineEvent) -> None:
        """Aggregate metrics from the event.

        Parameters
        ----------
        event : PipelineEvent
            The event to collect metrics from.
        """
        event_type = get_event_type_name(event)
        self.event_counts[event_type] += 1

        if isinstance(event, RerankerScoreAssigned):
            key = f"{event.candidate_pair[0]}-{event.candidate_pair[1]}"
            self.candidate_acceptance_rates[key]["total"] += 1
            if event.accepted:
                self.candidate_acceptance_rates[key]["accepted"] += 1
        elif isinstance(event, TripleCommitted):
            self.total_triples_committed += 1
        elif isinstance(event, EpistemicDeficitDetected):
            self.epistemic_deficits_detected[str(event.deficit_kind)] += 1
        elif isinstance(event, RefinementCycleCompleted):
            self.refinement_cycles_completed += 1
            self.refinement_deficits_resolved += event.resolved_deficit_count

    def get_candidate_acceptance_rate(self, candidate_key: str) -> float:
        """Get the acceptance rate for a specific candidate.

        Parameters
        ----------
        candidate_key : str
            Key identifying the candidate pair.

        Returns
        -------
        float
            Acceptance rate (0.0 to 1.0).
        """
        stats = self.candidate_acceptance_rates[candidate_key]
        if stats["total"] == 0:
            return 0.0
        return stats["accepted"] / stats["total"]

    def get_overall_candidate_acceptance_rate(self) -> float:
        """Get the overall candidate acceptance rate.

        Returns
        -------
        float
            Overall acceptance rate (0.0 to 1.0).
        """
        total_candidates = sum(
            stats["total"] for stats in self.candidate_acceptance_rates.values()
        )
        total_accepted = sum(
            stats["accepted"] for stats in self.candidate_acceptance_rates.values()
        )
        if total_candidates == 0:
            return 0.0
        return total_accepted / total_candidates

    def flush(self) -> None:
        """No-op flush for metrics observer."""


class CompositeObserver(EventObserver):
    """Observer that forwards events to multiple observers.

    This observer acts as a fan-out mechanism, distributing events to all
    registered observers with failure isolation and delivery/error accounting.

    Parameters
    ----------
    observers : list of EventObserver
        List of observers to forward events to.
    """

    def __init__(self, observers: list[EventObserver]) -> None:
        self.observers = observers
        self.events_delivered: dict[str, int] = defaultdict(int)
        self.observer_errors: dict[str, list[str]] = defaultdict(list)

    def on_event(self, event: PipelineEvent) -> None:
        """Forward event to all observers with failure isolation.

        Parameters
        ----------
        event : PipelineEvent
            The event to forward to all observers.
        """
        for observer in self.observers:
            obs_name = observer.__class__.__name__
            try:
                observer.on_event(event)
                self.events_delivered[obs_name] += 1
            except Exception as e:  # noqa: BLE001 baseline
                self.observer_errors[obs_name].append(f"{type(e).__name__}: {e}")
                logging.getLogger(__name__).warning(
                    f"Observer {obs_name} failed to process event: {e}"
                )

    def flush(self) -> None:
        """Flush all registered observers with failure isolation."""
        for observer in self.observers:
            if isinstance(observer, EventObserver):
                try:
                    observer.flush()
                except Exception as exc:  # noqa: BLE001 baseline
                    obs_name = observer.__class__.__name__
                    self.observer_errors[obs_name].append(
                        f"flush:{type(exc).__name__}: {exc}"
                    )
                    logging.getLogger(__name__).warning(
                        "Observer %s failed to flush: %s",
                        obs_name,
                        exc,
                    )

    def get_observer_telemetry(self) -> dict[str, object]:
        """Return aggregated delivery and error statistics for child observers.

        Returns
        -------
        dict of str to object
            Dictionary containing events_delivered and observer_errors mappings.
        """
        return {
            "events_delivered": dict(self.events_delivered),
            "observer_errors": {k: list(v) for k, v in self.observer_errors.items()},
        }

    def reset_observer_telemetry(self) -> None:
        """Reset delivery and error counters for all child observers."""
        self.events_delivered.clear()
        self.observer_errors.clear()
        for observer in self.observers:
            if isinstance(observer, ResettableTelemetry):
                observer.reset_observer_telemetry()


DEFAULT_MODEL_PRICING_PER_MILLION: dict[str, dict[str, float]] = {
    "gpt-4o-mini": {"prompt": 0.15, "completion": 0.60},
    "gpt-4o": {"prompt": 2.50, "completion": 10.00},
    "gpt-4.1-mini": {"prompt": 0.40, "completion": 1.60},
    "gpt-4.1": {"prompt": 2.00, "completion": 8.00},
    "claude-3-5-sonnet": {"prompt": 3.00, "completion": 15.00},
    "claude-3-5-haiku": {"prompt": 0.80, "completion": 4.00},
    "gemini-2.5-flash": {"prompt": 0.15, "completion": 0.60},
    "gemini-2.5-pro": {"prompt": 1.25, "completion": 10.00},
}


class UsageTelemetryObserver(FingerprintExcluded, EventObserver):
    """Always-on observer aggregating billed vs. cached tokens, USD cost, latency, and decisions.

    Inherits :class:`FingerprintExcluded` so attaching it by default in
    :class:`~episteme_pipeline.runtime.builder.PipelineBuilder` never alters
    run manifest component fingerprints.

    Parameters
    ----------
    model_pricing_per_million : dict of str to dict of str to float or None, optional
        Optional pricing overrides mapping model name patterns to
        ``{"prompt": float, "completion": float}`` USD per 1M tokens.
    """

    def __init__(
        self,
        model_pricing_per_million: dict[str, dict[str, float]] | None = None,
    ) -> None:
        self._pricing_table: dict[str, dict[str, float]] = {
            k: dict(v) for k, v in DEFAULT_MODEL_PRICING_PER_MILLION.items()
        }
        if model_pricing_per_million:
            for model_key, rates in model_pricing_per_million.items():
                self._pricing_table[model_key] = {
                    "prompt": float(rates.get("prompt", 0.0)),
                    "completion": float(rates.get("completion", 0.0)),
                }
        self.reset_observer_telemetry()

    def reset_observer_telemetry(self) -> None:
        """Reset all aggregated token, latency, cost, and decision counters."""
        self.billed_prompt_tokens: int = 0
        self.billed_completion_tokens: int = 0
        self.cached_prompt_tokens: int = 0
        self.cached_completion_tokens: int = 0
        self.cached_llm_hits: int = 0
        self.stage_latencies_seconds: dict[str, float] = {}
        self.estimated_billed_cost_usd: float = 0.0
        self.estimated_total_cost_usd: float = 0.0
        self.observed_model_pricing: dict[str, dict[str, float]] = {}
        self._last_known_rates: dict[str, float] | None = None
        self.total_decisions: int = 0
        self.fast_exit_count: int = 0
        self.audited_count: int = 0
        self.escalated_count: int = 0
        self.tokens_saved_estimate: int = 0
        self.gating_actions: dict[str, int] = {}
        self._decision_records: list[ConformalDecisionRecord] = []

    def _resolve_pricing(self, model_name: str) -> dict[str, float]:
        """Resolve per-1M prompt and completion token USD rates for ``model_name``."""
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
        """Aggregate usage, latency, and decision telemetry from ``event``.

        Parameters
        ----------
        event : PipelineEvent
            Incoming domain or evaluation event.
        """
        if isinstance(event, LLMGenerationCompleted):
            rates = self._resolve_pricing(event.model_name)
            if rates["prompt"] > 0.0 or rates["completion"] > 0.0:
                self._last_known_rates = dict(rates)
                if event.model_name:
                    self.observed_model_pricing[event.model_name] = rates
            elif event.cached and self._last_known_rates is not None:
                rates = dict(self._last_known_rates)
            elif event.model_name:
                self.observed_model_pricing[event.model_name] = rates
            p_tokens = int(event.prompt_tokens)
            c_tokens = int(event.completion_tokens)
            if event.cached:
                self.cached_llm_hits += 1
                if p_tokens == 0 and c_tokens == 0:
                    from episteme_pipeline.llm.metadata import (
                        LLMResponseMetadataExtractor,
                    )

                    prompt_str = (
                        event.prompt
                        if isinstance(event.prompt, str)
                        else json.dumps(event.prompt, default=str, ensure_ascii=False)
                    )
                    p_tokens = (
                        LLMResponseMetadataExtractor.estimate_tokens(prompt_str)
                        if prompt_str
                        else 0
                    )
                    c_tokens = (
                        LLMResponseMetadataExtractor.estimate_tokens(event.output_text)
                        if event.output_text
                        else 0
                    )
                self.cached_prompt_tokens += p_tokens
                self.cached_completion_tokens += c_tokens
                cached_cost = (
                    p_tokens * rates["prompt"] + c_tokens * rates["completion"]
                ) / 1_000_000.0
                self.estimated_total_cost_usd += cached_cost
            else:
                self.billed_prompt_tokens += p_tokens
                self.billed_completion_tokens += c_tokens
                billed_cost = (
                    p_tokens * rates["prompt"] + c_tokens * rates["completion"]
                ) / 1_000_000.0
                self.estimated_billed_cost_usd += billed_cost
                self.estimated_total_cost_usd += billed_cost

        elif isinstance(event, PhaseCompleted):
            prev = self.stage_latencies_seconds.get(event.phase_name, 0.0)
            self.stage_latencies_seconds[event.phase_name] = prev + float(
                event.duration_seconds
            )

        elif isinstance(event, DecisionEvaluationCompleted):
            self.total_decisions += 1
            self.tokens_saved_estimate += int(event.tokens_saved_estimate)
            pred_set = tuple(str(v) for v in (event.prediction_set or ()))
            is_singleton = len(pred_set) == 1
            effective_audited = bool(event.is_stochastic_audit) and is_singleton
            is_fast_exit = is_singleton and not effective_audited
            is_escalated = (not is_singleton) or effective_audited
            if is_fast_exit:
                self.fast_exit_count += 1
            if effective_audited:
                self.audited_count += 1
            if is_escalated:
                self.escalated_count += 1
            phase_key = event.phase or "unknown"
            self._decision_records.append(
                ConformalDecisionRecord(
                    record_id=f"obs-dec-{len(self._decision_records) + 1}",
                    phase_key=phase_key,
                    task_id=event.primitive,
                    item_id=f"{event.engine_name}:{len(self._decision_records) + 1}",
                    prediction_set=pred_set,
                    selected_value=(
                        str(event.selected_value)
                        if event.selected_value is not None
                        else None
                    ),
                    class_probability=float(event.class_probability),
                    empirical_accuracy=float(event.empirical_accuracy),
                    fast_exit=is_fast_exit,
                    audited=effective_audited,
                    escalated_to_system2=is_escalated,
                )
            )

        elif isinstance(event, DecisionGatingTriggered):
            action = event.action_taken
            self.gating_actions[action] = self.gating_actions.get(action, 0) + 1

    def flush(self) -> None:
        """No-op flush for in-memory usage telemetry observer."""

    def build_usage_summary(self) -> RunUsageSummary:
        """Build an immutable :class:`RunUsageSummary` from observed telemetry.

        Returns
        -------
        RunUsageSummary
            Snapshot of billed vs. cached tokens, cache hits, latencies, and USD cost.
        """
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
            stage_latencies_seconds=dict(self.stage_latencies_seconds),
            estimated_billed_cost_usd=round(self.estimated_billed_cost_usd, 8),
            estimated_total_cost_usd=round(self.estimated_total_cost_usd, 8),
            model_pricing_metadata={
                k: dict(v) for k, v in self.observed_model_pricing.items()
            },
        )

    def get_conformal_decision_records(self) -> list[ConformalDecisionRecord]:
        """Return conformal decision records synthesized from decision events.

        Returns
        -------
        list of ConformalDecisionRecord
            Copy of recorded decision records.
        """
        return list(self._decision_records)

    def build_decision_metrics(
        self, records: Sequence[ConformalDecisionRecord] | None = None
    ) -> dict[str, object] | None:
        """Summarize conformal decision and gating telemetry for ``RunManifest.decision_metrics``.

        Parameters
        ----------
        records : Sequence of ConformalDecisionRecord or None, optional
            Explicit per-item records (e.g., from ``ObservableDecisionEngine``).
            Falls back to records captured from ``DecisionEvaluationCompleted`` events.

        Returns
        -------
        dict of str to object or None
            Aggregated decision metrics dictionary, or ``None`` if no decisions occurred.
        """
        effective_records = (
            list(records) if records is not None else self._decision_records
        )
        if (
            not effective_records
            and self.total_decisions == 0
            and not self.gating_actions
        ):
            return None

        total = len(effective_records) if effective_records else self.total_decisions
        fast_exits = (
            sum(1 for rec in effective_records if rec.fast_exit)
            if effective_records
            else self.fast_exit_count
        )
        audited = (
            sum(1 for rec in effective_records if rec.audited)
            if effective_records
            else self.audited_count
        )
        escalated = (
            sum(1 for rec in effective_records if rec.escalated_to_system2)
            if effective_records
            else self.escalated_count
        )
        set_sizes = [len(rec.prediction_set) for rec in effective_records]
        singleton_count = sum(1 for sz in set_sizes if sz == 1)
        mean_set_size = (sum(set_sizes) / len(set_sizes)) if set_sizes else 0.0

        by_phase: dict[str, dict[str, int]] = {}
        by_task: dict[str, dict[str, int]] = {}
        for rec in effective_records:
            p_stats = by_phase.setdefault(
                rec.phase_key,
                {"total": 0, "fast_exit": 0, "audited": 0, "escalated": 0},
            )
            p_stats["total"] += 1
            if rec.fast_exit:
                p_stats["fast_exit"] += 1
            if rec.audited:
                p_stats["audited"] += 1
            if rec.escalated_to_system2:
                p_stats["escalated"] += 1

            t_stats = by_task.setdefault(
                rec.task_id, {"total": 0, "fast_exit": 0, "audited": 0, "escalated": 0}
            )
            t_stats["total"] += 1
            if rec.fast_exit:
                t_stats["fast_exit"] += 1
            if rec.audited:
                t_stats["audited"] += 1
            if rec.escalated_to_system2:
                t_stats["escalated"] += 1

        return {
            "total_decisions": total,
            "conformal_records_count": len(effective_records),
            "fast_exit_count": fast_exits,
            "audited_count": audited,
            "escalated_count": escalated,
            "fast_exit_rate": (fast_exits / total) if total > 0 else 0.0,
            "singleton_rate": (singleton_count / len(set_sizes)) if set_sizes else 0.0,
            "mean_prediction_set_size": mean_set_size,
            "tokens_saved_estimate": self.tokens_saved_estimate,
            "gating_actions": dict(self.gating_actions),
            "by_phase": by_phase,
            "by_task": by_task,
        }

    def get_observer_telemetry(self) -> dict[str, Any]:
        """Return structured usage and decision telemetry snapshot."""
        return {
            "usage_summary": self.build_usage_summary().model_dump(mode="json"),
            "decision_metrics": self.build_decision_metrics() or {},
        }
