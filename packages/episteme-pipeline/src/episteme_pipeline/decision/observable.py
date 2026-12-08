"""Observable decorator for DecisionEngine implementations.

This module provides :class:`ObservableDecisionEngine`, which wraps any
:class:`~episteme_contracts.protocols.decision.DecisionEngine` protocol
implementation to measure latency, calculate state hashes, estimate token
savings, apply stochastic false-negative auditing, and publish domain events
to the active event emitter.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

from episteme_contracts.evaluation import ConformalDecisionRecord
from episteme_contracts.events import (
    DecisionEvaluationCompleted,
    DecisionEvaluationStarted,
)
from episteme_contracts.fingerprint import Fingerprintable
from episteme_contracts.protocols.decision import (
    DecisionEngine,
    DecisionNoulResult,
    DecisionQuestion,
    DecisionScore,
    ensure_decision_question,
)

from episteme_pipeline.decision.strategies import (
    evaluate_questions_sequentially,
    get_question_strategy,
)
from episteme_pipeline.events.context import get_event_emitter
from episteme_pipeline.prompts.models import StructuredPromptBundle


class ObservableDecisionEngine:
    """Decorates a :class:`~episteme_contracts.protocols.decision.DecisionEngine` to emit domain events.

    Parameters
    ----------
    inner : DecisionEngine
        Underlying decision engine instance to decorate.
    engine_name : str or None, default None
        Human-readable name of the decision engine. If omitted, derived from
        the inner engine's attributes or class name.
    prompt_bundle : StructuredPromptBundle or None, default None
        Optional prompt bundle carrying prompt_name, prompt_version, and
        prompt_label for telemetry prompt binding.
    stochastic_audit_rate : float, default 0.0
        Probability in [0, 1] of marking a fast-exit evaluation for
        stochastic auditing (System 2 validation).
    seed : int or str or None, default None
        Run seed for deterministic HMAC-SHA256 PRF stochastic auditing.
    task_id : str or None, default None
        Identifier for the decision task (e.g., 'p2_linking', 'p3_rerank').
    calibrator : Any, default None
        Optional conformal calibrator instance.
    """

    def __init__(
        self,
        inner: DecisionEngine,
        engine_name: str | None = None,
        prompt_bundle: StructuredPromptBundle | None = None,
        stochastic_audit_rate: float = 0.0,
        seed: int | str | None = None,
        task_id: str | None = None,
        calibrator: Any = None,
        language: str | None = None,
    ) -> None:
        self.inner = inner
        self.engine_name = engine_name or inner.name
        self.prompt_bundle = prompt_bundle
        self.stochastic_audit_rate = stochastic_audit_rate
        self.seed = seed
        self.task_id = task_id
        self.language = language
        self.calibrator = calibrator
        self.active_phase_key: str | None = None
        self.recorded_prediction_sets: list[list[str]] = []
        self.prediction_sets_by_phase: dict[str, list[list[str]]] = {}
        self.recorded_decision_records: list[ConformalDecisionRecord] = []

    def reset_decision_records(self) -> None:
        """Clear accumulated per-item conformal decision records."""
        self.recorded_decision_records.clear()

    def consume_decision_records(self) -> list[ConformalDecisionRecord]:
        """Return and clear accumulated per-item conformal decision records.

        Returns
        -------
        list of ConformalDecisionRecord
            Persisted-ready conformal triage records in evaluation order.
        """
        records = list(self.recorded_decision_records)
        self.recorded_decision_records.clear()
        return records

    def _record_decision(
        self,
        *,
        task_id: str,
        document_id: str | None = None,
        language: str | None,
        item_id: str,
        prediction_set: list[str] | None,
        selected_value: str | None,
        class_probability: float,
        empirical_accuracy: float,
        audited: bool,
    ) -> None:
        """Append a :class:`ConformalDecisionRecord` for offline ``CascadeView`` hydration."""
        pred_tuple = tuple(str(v) for v in (prediction_set or ()))
        is_singleton = len(pred_tuple) == 1
        effective_audited = bool(audited) and is_singleton
        is_fast_exit = is_singleton and not effective_audited
        escalated = (not is_singleton) or effective_audited
        propensity = (
            float(self.stochastic_audit_rate)
            if (effective_audited and self.stochastic_audit_rate > 0.0)
            else 1.0
        )
        phase_key = self.active_phase_key or task_id
        self.recorded_decision_records.append(
            ConformalDecisionRecord(
                record_id=f"{phase_key}:{task_id}:{len(self.recorded_decision_records) + 1}",
                phase_key=phase_key,
                task_id=task_id,
                document_id=document_id,
                language=language,
                item_id=item_id,
                prediction_set=pred_tuple,
                selected_value=selected_value,
                class_probability=float(class_probability),
                empirical_accuracy=float(empirical_accuracy),
                fast_exit=is_fast_exit,
                audited=effective_audited,
                propensity_score=propensity,
                escalated_to_system2=escalated,
            )
        )

    def _resolve_task_id(self, task_id: str | None = None) -> str | None:
        """Resolve effective Mondrian task/stage identifier."""
        if task_id is not None:
            return task_id
        if self.task_id is not None:
            return self.task_id
        return self.active_phase_key

    def start_phase(self, phase_key: str) -> None:
        """Scope conformal prediction set recording to ``phase_key`` and reset its buffer.

        Parameters
        ----------
        phase_key : str
            Machine identifier of the starting pipeline phase.
        """
        self.active_phase_key = phase_key
        self.recorded_prediction_sets.clear()
        self.prediction_sets_by_phase[phase_key] = []

    def _record_prediction_set(self, prediction_set: list[str]) -> None:
        """Append an observed conformal prediction set to active buffers."""
        copied = list(prediction_set)
        self.recorded_prediction_sets.append(copied)
        if self.active_phase_key is not None:
            self.prediction_sets_by_phase.setdefault(self.active_phase_key, []).append(
                copied
            )

    def consume_prediction_sets(self, phase_key: str | None = None) -> list[list[str]]:
        """Return and clear conformal prediction sets recorded for ``phase_key``.

        Parameters
        ----------
        phase_key : str or None, optional
            Specific phase key to consume prediction sets for. When ``None`` or
            when no phase-scoped sets were recorded under ``phase_key`` (e.g.
            standalone unit tests), consumes ``recorded_prediction_sets``.

        Returns
        -------
        list of list of str
            Observed conformal prediction sets in evaluation order.
        """
        if phase_key is not None and phase_key in self.prediction_sets_by_phase:
            recorded = list(self.prediction_sets_by_phase.pop(phase_key, []))
            if self.active_phase_key == phase_key:
                self.recorded_prediction_sets.clear()
            return recorded
        recorded = list(self.recorded_prediction_sets)
        self.recorded_prediction_sets.clear()
        return recorded

    @property
    def name(self) -> str:
        """Return the engine name."""
        return self.engine_name

    def fingerprint(self) -> dict[str, Any]:
        """Return a deterministic representation of the observable wrapper and wrapped engine.

        Returns
        -------
        dict of str to Any
            Deterministic dictionary containing wrapper metadata, audit rate,
            seed, calibrator state, prompt bundle, and inner engine fingerprint.
        """
        inner_fp = (
            self.inner.fingerprint()
            if isinstance(self.inner, Fingerprintable)
            else {"class": self.inner.__class__.__name__}
        )
        calibrator_fp = (
            self.calibrator.fingerprint()
            if isinstance(self.calibrator, Fingerprintable)
            else None
        )
        prompt_fp = (
            self.prompt_bundle.fingerprint()
            if isinstance(self.prompt_bundle, Fingerprintable)
            else None
        )
        return {
            "class": self.__class__.__name__,
            "engine_name": self.engine_name,
            "stochastic_audit_rate": self.stochastic_audit_rate,
            "seed": str(self.seed) if self.seed is not None else None,
            "task_id": self.task_id,
            "calibrator": calibrator_fp,
            "prompt_bundle": prompt_fp,
            "inner": inner_fp,
        }

    @staticmethod
    def _compute_state_hash(state: Any) -> tuple[str, int]:
        """Compute stable SHA-256 hash and character count of the input state.

        Parameters
        ----------
        state : Any
            The input state block (string, dict, or list).

        Returns
        -------
        tuple of (str, int)
            Hex-encoded SHA-256 digest and character length.
        """
        if isinstance(state, str):
            state_str = state
        else:
            try:
                state_str = json.dumps(
                    state,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                    default=str,
                )
            except (TypeError, ValueError):
                state_str = str(state)
        state_hash = hashlib.sha256(state_str.encode("utf-8")).hexdigest()
        return state_hash, len(state_str)

    def _should_audit(self, state_hash: str = "", task_id: str | None = None) -> bool:
        """Determine whether the current evaluation should be marked for stochastic audit.

        Uses a deterministic HMAC-SHA256 PRF keyed by (seed, task_id, state_hash).
        This guarantees invariant audit selection across arbitrary async execution
        schedules while maintaining a uniform U(0, 1) marginal probability.

        Parameters
        ----------
        state_hash : str, default ""
            SHA-256 hash of the input state.
        task_id : str or None, default None
            Evaluation primitive or task identifier.

        Returns
        -------
        bool
            True if deterministic PRF value falls within stochastic_audit_rate.
        """
        if self.stochastic_audit_rate <= 0.0:
            return False
        if self.stochastic_audit_rate >= 1.0:
            return True

        effective_seed = str(self.seed if self.seed is not None else 42)
        if self.task_id and task_id and task_id != self.task_id:
            effective_task = f"{self.task_id}:{task_id}"
        else:
            effective_task = str(
                task_id or self.task_id or self.engine_name or "decision"
            )
        effective_hash = state_hash or hashlib.sha256(b"").hexdigest()
        msg = f"{effective_task}:{effective_hash}".encode()
        digest = hmac.new(effective_seed.encode("utf-8"), msg, hashlib.sha256).digest()
        uniform_val = int.from_bytes(digest[:8], "big") / float(1 << 64)
        return uniform_val < self.stochastic_audit_rate

    async def evaluate_noul(
        self,
        state: str | dict[str, Any] | list[Any],
        question: str,
        *,
        document_id: str | None = None,
    ) -> DecisionNoulResult:
        """Evaluate a binary yes/no statement with latency and event tracking.

        Parameters
        ----------
        state : str or dict or list
            Structured state payload.
        question : str
            Binary proposition or decision question to evaluate.
        document_id : str or None, optional
            Originating document/cluster identifier for conformal clustering.

        Returns
        -------
        DecisionNoulResult
            Evaluation outcome containing calibrated probability and empirical
            accuracy.
        """
        state_hash, char_count = self._compute_state_hash(state)
        emitter = get_event_emitter()

        try:
            emitter.emit(
                DecisionEvaluationStarted(
                    engine_name=self.engine_name,
                    primitive="noul",
                    question=question,
                    state_hash=state_hash,
                    state_character_count=char_count,
                )
            )
        except Exception:  # noqa: BLE001, S110 baseline
            pass

        t0 = time.perf_counter()
        result = await self.inner.evaluate_noul(state, question)
        duration = time.perf_counter() - t0

        is_audit = self._should_audit(state_hash, "noul")
        tokens_saved = (
            result.tokens_saved_estimate if isinstance(result, DecisionScore) else 0
        )
        if not tokens_saved:
            tokens_saved = (char_count // 4) + (len(question) // 4) + 30
        noul_pred_set = ["true" if result.passed else "false"]
        self._record_decision(
            task_id=self._resolve_task_id("noul") or "noul",
            document_id=document_id,
            language=self.language,
            item_id=state_hash,
            prediction_set=noul_pred_set,
            selected_value=str(result.passed),
            class_probability=result.probability,
            empirical_accuracy=result.empirical_accuracy,
            audited=is_audit,
        )

        try:
            emitter.emit(
                DecisionEvaluationCompleted(
                    engine_name=self.engine_name,
                    primitive="noul",
                    question=question,
                    prompt_name=self.prompt_bundle.name if self.prompt_bundle else None,
                    prompt_version=self.prompt_bundle.version
                    if self.prompt_bundle
                    else None,
                    prompt_label=self.prompt_bundle.label
                    if self.prompt_bundle
                    else None,
                    selected_value=result.passed,
                    class_probability=result.probability,
                    empirical_accuracy=result.empirical_accuracy,
                    probabilities={
                        "true": result.probability,
                        "false": max(0.0, 1.0 - result.probability),
                    },
                    prediction_set=noul_pred_set,
                    is_stochastic_audit=is_audit,
                    duration_seconds=duration,
                    tokens_saved_estimate=tokens_saved,
                )
            )
        except Exception:  # noqa: BLE001, S110 baseline
            pass

        return result

    async def evaluate_choice(
        self,
        state: str | dict[str, Any] | list[Any],
        question: str,
        options: list[str] | dict[str, str],
        alpha: float | None = None,
        *,
        task_id: str | None = None,
        language: str | None = None,
        document_id: str | None = None,
    ) -> DecisionScore:
        """Evaluate a categorical choice with latency and event tracking.

        Parameters
        ----------
        state : str or dict or list
            Structured state payload.
        question : str
            Categorical decision question.
        options : list of str or dict of str to str
            Allowed options or dictionary mapping option labels to rubric definitions.
        alpha : float or None, default None
            Optional significance level for conformal prediction set (1 - alpha coverage).
        task_id : str or None, optional
            Optional Mondrian task identifier override.
        language : str or None, optional
            Optional Mondrian language code override ('de', 'en').
        document_id : str or None, optional
            Originating document/cluster identifier for conformal clustering.

        Returns
        -------
        DecisionScore
            Categorical evaluation score containing selected option, class
            probability, full probability distribution, and conformal prediction set.
        """
        state_hash, char_count = self._compute_state_hash(state)
        emitter = get_event_emitter()

        try:
            emitter.emit(
                DecisionEvaluationStarted(
                    engine_name=self.engine_name,
                    primitive="choice",
                    question=question,
                    state_hash=state_hash,
                    state_character_count=char_count,
                )
            )
        except Exception:  # noqa: BLE001, S110 baseline
            pass

        effective_task_id = self._resolve_task_id(task_id)
        effective_language = language if language is not None else self.language
        effective_alpha = alpha
        if (
            effective_alpha is None
            and self.calibrator is not None
            and effective_task_id is not None
        ):
            effective_alpha = self.calibrator.get_allocated_alpha(effective_task_id)

        t0 = time.perf_counter()
        result = await self.inner.evaluate_choice(
            state, question, options, alpha=effective_alpha
        )
        duration = time.perf_counter() - t0
        if result.prediction_set is None and self.calibrator is not None:
            computed_set = self.calibrator.predict_set(
                result,
                alpha=effective_alpha,
                task_id=effective_task_id,
                language=effective_language,
            )
            result = result.model_copy(update={"prediction_set": computed_set})
        if result.prediction_set is not None:
            self._record_prediction_set(result.prediction_set)

        is_singleton = (
            result.prediction_set is not None and len(result.prediction_set) == 1
        )
        is_audit = (
            self._should_audit(state_hash, effective_task_id or "choice")
            if is_singleton
            else False
        )
        tokens_saved = result.tokens_saved_estimate or (
            (char_count // 4) + (len(question) // 4) + (len(options) * 8) + 50
        )
        self._record_decision(
            task_id=effective_task_id or "choice",
            document_id=document_id,
            language=effective_language,
            item_id=state_hash,
            prediction_set=result.prediction_set,
            selected_value=(
                str(result.selected_option)
                if result.selected_option is not None
                else None
            ),
            class_probability=result.class_probability,
            empirical_accuracy=result.empirical_accuracy,
            audited=is_audit,
        )

        try:
            emitter.emit(
                DecisionEvaluationCompleted(
                    engine_name=self.engine_name,
                    primitive="choice",
                    question=question,
                    prompt_name=self.prompt_bundle.name if self.prompt_bundle else None,
                    prompt_version=self.prompt_bundle.version
                    if self.prompt_bundle
                    else None,
                    prompt_label=self.prompt_bundle.label
                    if self.prompt_bundle
                    else None,
                    selected_value=str(result.selected_option),
                    class_probability=result.class_probability,
                    empirical_accuracy=result.empirical_accuracy,
                    probabilities=result.probabilities,
                    prediction_set=result.prediction_set,
                    is_stochastic_audit=is_audit,
                    duration_seconds=duration,
                    tokens_saved_estimate=tokens_saved,
                )
            )
        except Exception:  # noqa: BLE001, S110 baseline
            pass

        return result

    async def evaluate_score(
        self,
        state: str | dict[str, Any] | list[Any],
        question: str,
        levels: list[int | str],
        alpha: float | None = None,
        *,
        task_id: str | None = None,
        language: str | None = None,
        document_id: str | None = None,
    ) -> DecisionScore:
        """Evaluate an ordered scale or score with latency and event tracking.

        Parameters
        ----------
        state : str or dict or list
            Structured state payload.
        question : str
            Scoring question or grading rubric.
        levels : list of int or list of str
            Ordered scale levels.
        alpha : float or None, default None
            Optional significance level for conformal prediction set.
        task_id : str or None, optional
            Optional Mondrian task identifier override.
        language : str or None, optional
            Optional Mondrian language code override ('de', 'en').
        document_id : str or None, optional
            Originating document/cluster identifier for conformal clustering.

        Returns
        -------
        DecisionScore
            Evaluation score indicating expected level and level probabilities.
        """
        state_hash, char_count = self._compute_state_hash(state)
        emitter = get_event_emitter()

        try:
            emitter.emit(
                DecisionEvaluationStarted(
                    engine_name=self.engine_name,
                    primitive="score",
                    question=question,
                    state_hash=state_hash,
                    state_character_count=char_count,
                )
            )
        except Exception:  # noqa: BLE001, S110 baseline
            pass

        effective_task_id = self._resolve_task_id(task_id)
        effective_language = language if language is not None else self.language
        effective_alpha = alpha
        if (
            effective_alpha is None
            and self.calibrator is not None
            and effective_task_id is not None
        ):
            effective_alpha = self.calibrator.get_allocated_alpha(effective_task_id)

        t0 = time.perf_counter()
        result = await self.inner.evaluate_score(state, question, levels)
        duration = time.perf_counter() - t0
        if result.prediction_set is None and self.calibrator is not None:
            computed_set = self.calibrator.predict_set(
                result,
                alpha=effective_alpha,
                task_id=effective_task_id,
                language=effective_language,
            )
            result = result.model_copy(update={"prediction_set": computed_set})
        if result.prediction_set is not None:
            self._record_prediction_set(result.prediction_set)

        is_singleton = (
            result.prediction_set is not None and len(result.prediction_set) == 1
        )
        is_audit = (
            self._should_audit(state_hash, effective_task_id or "score")
            if is_singleton
            else False
        )
        tokens_saved = result.tokens_saved_estimate or (
            (char_count // 4) + (len(question) // 4) + (len(levels) * 4) + 40
        )
        self._record_decision(
            task_id=effective_task_id or "score",
            document_id=document_id,
            language=effective_language,
            item_id=state_hash,
            prediction_set=result.prediction_set,
            selected_value=(
                str(result.selected_option)
                if result.selected_option is not None
                else None
            ),
            class_probability=result.class_probability,
            empirical_accuracy=result.empirical_accuracy,
            audited=is_audit,
        )

        try:
            emitter.emit(
                DecisionEvaluationCompleted(
                    engine_name=self.engine_name,
                    primitive="score",
                    question=question,
                    prompt_name=self.prompt_bundle.name if self.prompt_bundle else None,
                    prompt_version=self.prompt_bundle.version
                    if self.prompt_bundle
                    else None,
                    prompt_label=self.prompt_bundle.label
                    if self.prompt_bundle
                    else None,
                    selected_value=result.selected_option,
                    class_probability=result.class_probability,
                    empirical_accuracy=result.empirical_accuracy,
                    probabilities=result.probabilities,
                    prediction_set=result.prediction_set,
                    is_stochastic_audit=is_audit,
                    duration_seconds=duration,
                    tokens_saved_estimate=tokens_saved,
                )
            )
        except Exception:  # noqa: BLE001, S110 baseline
            pass

        return result

    async def evaluate(
        self,
        state: str | dict[str, Any] | list[Any],
        question: DecisionQuestion | dict[str, Any],
    ) -> DecisionScore | DecisionNoulResult:
        """Evaluate a single typed question with telemetry instrumentation.

        Parameters
        ----------
        state : str or dict or list
            Structured state payload.
        question : DecisionQuestion or dict
            Typed decision question specification or dictionary.

        Returns
        -------
        DecisionScore or DecisionNoulResult
            Evaluation outcome.
        """
        typed_q = ensure_decision_question(question)
        strategy = get_question_strategy(typed_q.type)
        return await strategy.evaluate_single(self, state, typed_q)

    async def evaluate_batch(
        self,
        state: str | dict[str, Any] | list[Any],
        questions: dict[str, DecisionQuestion | dict[str, Any]],
    ) -> dict[str, DecisionScore | DecisionNoulResult]:
        """Evaluate multiple questions in batch via the inner decision engine.

        Parameters
        ----------
        state : str or dict or list
            Structured state payload.
        questions : dict of str to (DecisionQuestion or dict)
            Question specifications.

        Returns
        -------
        dict of str to (DecisionScore or DecisionNoulResult)
            Batch evaluation results.
        """
        return await evaluate_questions_sequentially(self, state, questions)


def ensure_observable_decision_engine(
    engine: Any | None,
    engine_name: str | None = None,
    prompt_bundle: StructuredPromptBundle | None = None,
    stochastic_audit_rate: float = 0.0,
    seed: int | str | None = None,
    task_id: str | None = None,
    calibrator: Any = None,
    language: str | None = None,
) -> ObservableDecisionEngine | None:
    """Ensure a DecisionEngine is decorated with ObservableDecisionEngine idempotently.

    Parameters
    ----------
    engine : Any or None
        Candidate decision engine.
    engine_name : str or None, optional
        Human-readable name of the decision engine.
    prompt_bundle : StructuredPromptBundle or None, optional
        Prompt bundle for telemetry.
    stochastic_audit_rate : float, default 0.0
        Audit rate in [0, 1].
    seed : int or str or None, optional
        Run seed for deterministic PRF auditing.
    task_id : str or None, optional
        Decision task identifier.
    calibrator : Any or None, optional
        Conformal calibrator instance.
    language : str or None, optional
        Mondrian language stratum code ('de', 'en').

    Returns
    -------
    ObservableDecisionEngine or None
        Decorated decision engine, or None if engine was None.
    """
    if engine is None:
        return None
    if isinstance(engine, ObservableDecisionEngine):
        return engine
    return ObservableDecisionEngine(
        inner=engine,
        engine_name=engine_name,
        prompt_bundle=prompt_bundle,
        stochastic_audit_rate=stochastic_audit_rate,
        seed=seed,
        task_id=task_id,
        calibrator=calibrator,
        language=language,
    )
