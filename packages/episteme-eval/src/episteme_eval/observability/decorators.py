"""Composition-root observability decorators for aligners, evaluators, and retrievers.

Follows ``docs/architecture/design_patterns_and_standards.md`` §3.3:
cross-cutting operational hooks (event emission, structured timing logs,
alignment cache accounting, and ``find_components()`` verification) are applied
idempotently at the composition root via :func:`ensure_observable_evaluator` and
:func:`ensure_observable_aligner`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Protocol, runtime_checkable

from episteme_contracts.evaluation import (
    AlignmentStatus,
    EvaluationDomain,
    EvaluationSliceResult,
    GraphAlignment,
    RetrievedContext,
)
from episteme_contracts.events import AlignmentCompleted, EvaluatorSliceCompleted
from episteme_contracts.events_bus import get_event_emitter
from episteme_contracts.fingerprint import (
    Fingerprintable,
    find_components,
    stable_fingerprint,
)
from episteme_contracts.protocols.evaluation import (
    ContextRetriever,
    Evaluator,
    GraphAligner,
    UnsupervisedEvaluator,
)

from episteme_eval.alignment.cache import GraphAlignmentCache

logger = logging.getLogger(__name__)

_MATCHED_STATUSES = frozenset(
    {
        AlignmentStatus.EXACT,
        AlignmentStatus.SOFT_MATCH,
        AlignmentStatus.CURATED_MATCH,
    }
)

_EVAL_RUN_CONTEXT: ContextVar[tuple[str, str]] = ContextVar(
    "_EVAL_RUN_CONTEXT", default=("", "")
)


@contextmanager
def use_evaluation_context(
    evaluation_id: str, run_id: str
) -> Generator[tuple[str, str]]:
    """Bind ``(evaluation_id, run_id)`` into task-local context for slice events."""
    token = _EVAL_RUN_CONTEXT.set((evaluation_id, run_id))
    try:
        yield (evaluation_id, run_id)
    finally:
        _EVAL_RUN_CONTEXT.reset(token)


class ObservableAlignerDecorator:
    """Decorates a :class:`GraphAligner` with timing logs, cache tracking, and events.

    Binds ``inner`` publicly in ``__init__`` so :func:`find_components` discovers
    all nested :class:`Fingerprintable` models and configurations while keeping
    optional ``cache`` excluded via :class:`FingerprintExcluded`.

    Parameters
    ----------
    inner : GraphAligner
        Underlying aligner implementation.
    cache : GraphAlignmentCache or None, optional
        Optional alignment cache inspected for hit/miss telemetry.
    """

    def __init__(
        self,
        inner: GraphAligner[Any, Any],
        *,
        cache: GraphAlignmentCache | None = None,
    ) -> None:
        """Initialize the observable aligner decorator."""
        self.inner = inner
        self.domain: EvaluationDomain = inner.domain
        self.cache = cache

    def fingerprint(self) -> Any:
        """Delegate deterministic fingerprinting to ``self.inner``."""
        return self.inner.fingerprint()

    async def align(
        self,
        predicted: Any,
        reference: Any,
        *,
        run_id: str = "",
        dataset_id: str = "",
    ) -> GraphAlignment:
        """Execute ``self.inner.align(...)``, emit :class:`AlignmentCompleted`, and log timing."""
        hits_before = self.cache.hits if self.cache is not None else 0
        t0 = time.perf_counter()
        alignment = await self.inner.align(
            predicted,
            reference,
            run_id=run_id,
            dataset_id=dataset_id,
        )
        duration = time.perf_counter() - t0
        cache_hit = self.cache.hits > hits_before if self.cache is not None else False
        matched_nodes = sum(
            1
            for entry in alignment.node_alignments
            if entry.pred_id is not None
            and entry.ref_id is not None
            and entry.status in _MATCHED_STATUSES
        )
        matched_edges = sum(
            1
            for entry in alignment.edge_alignments
            if entry.pred_edge_key is not None
            and entry.ref_edge_key is not None
            and entry.status in _MATCHED_STATUSES
        )
        resolved_run_id = run_id or alignment.run_id
        resolved_dataset_id = dataset_id or alignment.dataset_id
        logger.info(
            "Alignment completed: aligner=%s domain=%s run_id=%s matched_nodes=%d "
            "matched_edges=%d cache_hit=%s duration=%.4fs",
            type(self.inner).__name__,
            self.domain.value,
            resolved_run_id,
            matched_nodes,
            matched_edges,
            cache_hit,
            duration,
        )
        get_event_emitter().emit(
            AlignmentCompleted(
                alignment_id=alignment.alignment_id,
                run_id=resolved_run_id,
                dataset_id=resolved_dataset_id,
                domain=self.domain.value,
                aligner_fingerprint=alignment.aligner_fingerprint,
                matched_nodes=matched_nodes,
                matched_edges=matched_edges,
                duration_seconds=round(duration, 6),
                cache_hit=cache_hit,
                phase=self.domain.value,
            )
        )
        return alignment


class ObservableEvaluatorDecorator:
    """Decorates an :class:`Evaluator` or :class:`UnsupervisedEvaluator` with lifecycle events.

    Binds ``inner`` publicly in ``__init__`` so :func:`find_components` discovers
    all nested :class:`Fingerprintable` models, retrievers, and NLI verifiers.

    Parameters
    ----------
    inner : Evaluator or UnsupervisedEvaluator
        Underlying evaluator implementation.
    """

    def __init__(
        self,
        inner: Evaluator[Any, Any] | UnsupervisedEvaluator[Any],
    ) -> None:
        """Initialize the observable evaluator decorator."""
        self.inner = inner
        self.name: str = inner.name
        self.domain: EvaluationDomain = inner.domain
        self.supports_unsupervised: bool = isinstance(inner, UnsupervisedEvaluator)
        self.is_unsupervised: bool = self.supports_unsupervised and not isinstance(
            inner, Evaluator
        )

    def fingerprint(self) -> Any:
        """Delegate deterministic fingerprinting to ``self.inner``."""
        return self.inner.fingerprint()

    def _emit_slice_event(
        self,
        result: EvaluationSliceResult,
        *,
        duration: float,
        fallback_run_id: str = "",
    ) -> None:
        """Log timing and emit :class:`EvaluatorSliceCompleted` for ``result``."""
        eval_id, ctx_run_id = _EVAL_RUN_CONTEXT.get()
        resolved_run_id = ctx_run_id or fallback_run_id
        metrics_map = {m.name: float(m.value) for m in result.metrics}
        logger.info(
            "Evaluator slice completed: evaluator=%s domain=%s slice=%s "
            "metrics=%d duration=%.4fs",
            result.evaluator_name,
            result.domain.value,
            result.slice_name,
            len(metrics_map),
            duration,
        )
        get_event_emitter().emit(
            EvaluatorSliceCompleted(
                evaluation_id=eval_id,
                run_id=resolved_run_id,
                evaluator_name=result.evaluator_name,
                domain=result.domain.value,
                slice_name=result.slice_name,
                metrics=metrics_map,
                duration_seconds=round(duration, 6),
                evaluator_fingerprint=result.evaluator_fingerprint,
                phase=result.domain.value,
            )
        )

    async def evaluate(
        self,
        predicted: Any,
        reference: Any,
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Execute ``self.inner.evaluate(...)`` and emit :class:`EvaluatorSliceCompleted`."""
        if not isinstance(self.inner, Evaluator):
            raise TypeError(
                f"Evaluator '{type(self.inner).__name__}' does not implement async evaluate()"
            )
        t0 = time.perf_counter()
        result = await self.inner.evaluate(
            predicted,
            reference,
            alignment=alignment,
        )
        duration = time.perf_counter() - t0
        self._emit_slice_event(
            result,
            duration=duration,
            fallback_run_id=(alignment.run_id if alignment is not None else ""),
        )
        return result

    def evaluate_unsupervised(self, predicted: Any) -> EvaluationSliceResult:
        """Execute ``self.inner.evaluate_unsupervised(...)`` and emit slice event."""
        if not isinstance(self.inner, UnsupervisedEvaluator):
            raise TypeError(
                f"Evaluator '{type(self.inner).__name__}' does not implement evaluate_unsupervised()"
            )
        t0 = time.perf_counter()
        result = self.inner.evaluate_unsupervised(predicted)
        duration = time.perf_counter() - t0
        self._emit_slice_event(result, duration=duration)
        return result


@runtime_checkable
class PerspectiveAwareRetriever(ContextRetriever, Protocol):
    """Structural protocol for retrievers supporting per-query intensional perspectives."""

    async def retrieve_context_for_perspective(
        self,
        query: str,
        *,
        max_tokens: int,
        perspective: str,
    ) -> RetrievedContext:
        """Retrieve context scoped to ``perspective`` within ``max_tokens``."""
        ...


class ObservableRetrieverDecorator:
    """Decorates a :class:`ContextRetriever` with timing logs and fingerprinting.

    Parameters
    ----------
    inner : ContextRetriever
        Underlying context retriever implementation.
    """

    def __init__(self, inner: ContextRetriever) -> None:
        """Initialize the observable context retriever decorator."""
        self.inner = inner

    def fingerprint(self) -> Any:
        """Delegate deterministic fingerprinting to ``self.inner``."""
        return self.inner.fingerprint()

    def _log_retrieval(
        self, ctx: RetrievedContext, *, max_tokens: int, duration: float
    ) -> None:
        """Emit structured retrieval telemetry log."""
        logger.info(
            "Retriever completed: retriever=%s kind=%s tokens=%d/%d duration=%.4fs",
            type(self.inner).__name__,
            ctx.retriever_kind,
            ctx.token_count,
            max_tokens,
            duration,
        )

    async def retrieve_context(
        self, query: str, *, max_tokens: int
    ) -> RetrievedContext:
        """Retrieve context and log timing/token-budget metrics."""
        t0 = time.perf_counter()
        ctx = await self.inner.retrieve_context(query, max_tokens=max_tokens)
        self._log_retrieval(
            ctx, max_tokens=max_tokens, duration=time.perf_counter() - t0
        )
        return ctx

    async def retrieve_context_for_perspective(
        self,
        query: str,
        *,
        max_tokens: int,
        perspective: str,
    ) -> RetrievedContext:
        """Forward ``perspective`` when ``self.inner`` supports perspective scoping."""
        t0 = time.perf_counter()
        if isinstance(self.inner, PerspectiveAwareRetriever):
            ctx = await self.inner.retrieve_context_for_perspective(
                query, max_tokens=max_tokens, perspective=perspective
            )
        else:
            ctx = await self.inner.retrieve_context(query, max_tokens=max_tokens)
        self._log_retrieval(
            ctx, max_tokens=max_tokens, duration=time.perf_counter() - t0
        )
        return ctx


def _verify_fingerprintable_component(component: Any) -> None:
    """Verify ``component`` implements ``Fingerprintable`` and supports ``find_components()``."""
    if not isinstance(component, Fingerprintable):
        raise TypeError(
            f"Evaluation component '{type(component).__name__}' must implement "
            "Fingerprintable (AGENTS.md §2)."
        )
    # Trigger recursive component discovery and validate inner fingerprint serialization
    discovered = find_components(component)
    stable_fingerprint(component.fingerprint())
    for comp_obj in discovered.values():
        if isinstance(comp_obj, Fingerprintable):
            stable_fingerprint(comp_obj.fingerprint())


@runtime_checkable
class _CacheSupportingAligner(Protocol):
    """Structural protocol for aligners exposing an attachable :class:`GraphAlignmentCache`."""

    cache: GraphAlignmentCache | None


def ensure_observable_aligner(
    aligner: GraphAligner[Any, Any],
    *,
    cache: GraphAlignmentCache | None = None,
) -> ObservableAlignerDecorator:
    """Idempotently wrap a :class:`GraphAligner` in :class:`ObservableAlignerDecorator`.

    Parameters
    ----------
    aligner : GraphAligner
        Aligner instance to wrap.
    cache : GraphAlignmentCache or None, optional
        Optional alignment cache used for hit/miss telemetry.

    Returns
    -------
    ObservableAlignerDecorator
        Observable aligner decorator.
    """
    if isinstance(aligner, ObservableAlignerDecorator):
        if cache is not None and aligner.cache is None:
            aligner.cache = cache
        if (
            cache is not None
            and isinstance(aligner.inner, _CacheSupportingAligner)
            and aligner.inner.cache is None
        ):
            aligner.inner.cache = cache
        return aligner
    _verify_fingerprintable_component(aligner)
    if (
        cache is not None
        and isinstance(aligner, _CacheSupportingAligner)
        and aligner.cache is None
    ):
        aligner.cache = cache
    resolved_cache = (
        cache
        if cache is not None
        else (aligner.cache if isinstance(aligner, _CacheSupportingAligner) else None)
    )
    return ObservableAlignerDecorator(aligner, cache=resolved_cache)


def ensure_observable_evaluator(
    component: Any,
    *,
    cache: GraphAlignmentCache | None = None,
) -> (
    ObservableEvaluatorDecorator
    | ObservableAlignerDecorator
    | ObservableRetrieverDecorator
):
    """Idempotently wrap an evaluator, aligner, or retriever with observability hooks.

    Verifies :class:`Fingerprintable` conformance and runs :func:`find_components`
    on ``component`` before returning the observable decorator.

    Parameters
    ----------
    component : Evaluator or UnsupervisedEvaluator or GraphAligner or ContextRetriever
        Component to decorate at the composition root.
    cache : GraphAlignmentCache or None, optional
        Optional alignment cache attached when wrapping a :class:`GraphAligner`.

    Returns
    -------
    ObservableEvaluatorDecorator or ObservableAlignerDecorator or ObservableRetrieverDecorator
        Idempotently decorated component.
    """
    if isinstance(component, ObservableAlignerDecorator):
        return ensure_observable_aligner(component, cache=cache)
    if isinstance(
        component, (ObservableEvaluatorDecorator, ObservableRetrieverDecorator)
    ):
        return component

    _verify_fingerprintable_component(component)
    if isinstance(component, (Evaluator, UnsupervisedEvaluator)):
        return ObservableEvaluatorDecorator(component)
    if isinstance(component, GraphAligner):
        return ensure_observable_aligner(component, cache=cache)
    if isinstance(component, ContextRetriever):
        return ObservableRetrieverDecorator(component)
    raise TypeError(
        f"Unsupported component type '{type(component).__name__}' for ensure_observable_evaluator()"
    )


__all__ = [
    "ObservableAlignerDecorator",
    "ObservableEvaluatorDecorator",
    "ObservableRetrieverDecorator",
    "PerspectiveAwareRetriever",
    "ensure_observable_aligner",
    "ensure_observable_evaluator",
    "use_evaluation_context",
]
