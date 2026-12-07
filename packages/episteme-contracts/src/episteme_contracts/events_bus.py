"""Pure event-bus protocol contracts, no-op emitter, and contextvars helpers.

Provides task-local event emitter binding and protocol contracts across
``episteme-contracts``, ``episteme-pipeline``, and ``episteme-eval`` using only
the Python standard library (``abc``, ``contextlib``, ``contextvars``).
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any, Protocol, runtime_checkable

from episteme_contracts.events import PipelineEvent

__all__ = [
    "EventEmitter",
    "EventObserver",
    "NoOpEventEmitter",
    "ResettableTelemetry",
    "TelemetryReportingObserver",
    "get_event_emitter",
    "set_event_emitter",
    "use_event_emitter",
]


@runtime_checkable
class EventObserver(Protocol):
    """Protocol for event observers consuming pipeline and evaluation events."""

    @abstractmethod
    def on_event(self, event: PipelineEvent) -> None:
        """Handle an incoming domain or evaluation event.

        Parameters
        ----------
        event : PipelineEvent
            The event to process.
        """
        ...

    def flush(self) -> None:
        """Flush any pending buffered events or telemetry spans."""
        ...


@runtime_checkable
class ResettableTelemetry(Protocol):
    """Protocol for emitters or observers whose telemetry counters can be reset."""

    def reset_observer_telemetry(self) -> None:
        """Reset observer delivery, error, and usage counters for a new run."""
        ...


@runtime_checkable
class TelemetryReportingObserver(Protocol):
    """Protocol for composite or telemetry-reporting observers."""

    def get_observer_telemetry(self) -> dict[str, Any]:
        """Return observer telemetry statistics and recorded errors.

        Returns
        -------
        dict of str to Any
            Telemetry dictionary containing delivery/error or usage stats.
        """
        ...


@runtime_checkable
class EventEmitter(Protocol):
    """Protocol for event emitters broadcasting events to registered observers."""

    @abstractmethod
    def emit(self, event: PipelineEvent) -> None:
        """Emit an event to all registered observers.

        Parameters
        ----------
        event : PipelineEvent
            The event to emit.
        """
        ...

    @abstractmethod
    def register_observer(self, observer: EventObserver) -> None:
        """Register an observer to receive emitted events.

        Parameters
        ----------
        observer : EventObserver
            The observer to register.
        """
        ...

    @abstractmethod
    def unregister_observer(self, observer: EventObserver) -> None:
        """Unregister a previously registered observer.

        Parameters
        ----------
        observer : EventObserver
            The observer to unregister.
        """
        ...

    def flush(self) -> None:
        """Flush pending events or spans across all registered observers."""
        ...

    def get_observer_telemetry(self) -> dict[str, Any]:
        """Return observer delivery statistics and recorded errors.

        Returns
        -------
        dict of str to Any
            Dictionary containing ``events_delivered`` and ``observer_errors``.
        """
        ...


class NoOpEventEmitter(EventEmitter):
    """No-op event emitter that discards all emitted events."""

    def emit(self, event: PipelineEvent) -> None:
        """Discard ``event``.

        Parameters
        ----------
        event : PipelineEvent
            The event to discard.
        """

    def register_observer(self, observer: EventObserver) -> None:
        """Ignore observer registration.

        Parameters
        ----------
        observer : EventObserver
            The observer to ignore.
        """

    def unregister_observer(self, observer: EventObserver) -> None:
        """Ignore observer unregistration.

        Parameters
        ----------
        observer : EventObserver
            The observer to ignore.
        """

    def flush(self) -> None:
        """No-op flush."""

    def get_observer_telemetry(self) -> dict[str, Any]:
        """Return empty observer telemetry mappings.

        Returns
        -------
        dict of str to Any
            Empty ``events_delivered`` and ``observer_errors`` dictionaries.
        """
        return {"events_delivered": {}, "observer_errors": {}}

    def reset_observer_telemetry(self) -> None:
        """No-op telemetry reset."""


_DEFAULT_EMITTER: EventEmitter = NoOpEventEmitter()
_CURRENT_EVENT_EMITTER: ContextVar[EventEmitter | None] = ContextVar(
    "_CURRENT_EVENT_EMITTER", default=None
)


def get_event_emitter() -> EventEmitter:
    """Retrieve the currently active :class:`EventEmitter` from task-local context.

    Returns
    -------
    EventEmitter
        Active context-bound event emitter, or a default :class:`NoOpEventEmitter`
        when no emitter is bound.
    """
    emitter = _CURRENT_EVENT_EMITTER.get()
    return emitter if emitter is not None else _DEFAULT_EMITTER


def set_event_emitter(emitter: EventEmitter | None) -> Token[EventEmitter | None]:
    """Set the active :class:`EventEmitter` for the current task-local context.

    Parameters
    ----------
    emitter : EventEmitter or None
        Event emitter to bind, or ``None`` to clear the context binding.

    Returns
    -------
    contextvars.Token
        Token used to restore the previous contextvar binding.
    """
    return _CURRENT_EVENT_EMITTER.set(emitter)


@contextmanager
def use_event_emitter(emitter: EventEmitter | None) -> Generator[EventEmitter]:
    """Bind an :class:`EventEmitter` for the duration of a ``with`` block.

    Guarantees ``emitter.flush()`` is invoked in a ``finally`` block upon exit.

    Parameters
    ----------
    emitter : EventEmitter or None
        Event emitter to bind to the current task-local context.

    Yields
    ------
    EventEmitter
        Active event emitter inside the context block.
    """
    token = set_event_emitter(emitter)
    try:
        yield get_event_emitter()
    finally:
        if isinstance(emitter, EventEmitter):
            try:
                emitter.flush()
            except Exception:  # noqa: BLE001, S110
                pass
        _CURRENT_EVENT_EMITTER.reset(token)
