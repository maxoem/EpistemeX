"""Contextvars-based event emitter management for the pipeline event system.

Re-exports the shared ``ContextVar`` and context helpers from
:mod:`episteme_contracts.events_bus` so pipeline, evaluation, and plugin code
share the exact same task-local emitter binding.
"""

from __future__ import annotations

from episteme_contracts.events_bus import (
    _CURRENT_EVENT_EMITTER,
    _DEFAULT_EMITTER,
    get_event_emitter,
    set_event_emitter,
    use_event_emitter,
)

__all__ = [
    "_CURRENT_EVENT_EMITTER",
    "_DEFAULT_EMITTER",
    "get_event_emitter",
    "set_event_emitter",
    "use_event_emitter",
]
