"""
Modular component for Topological Injection of textual envelopes.
Implements the O(1) span extraction and symmetrical truncation safeguard.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

from episteme_contracts.events import (
    EnvelopeInjectionAttempted,
    EnvelopeInjectionFailed,
)

from episteme_pipeline.events.context import get_event_emitter
from episteme_pipeline.utils.text_spans import find_text_span

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MentionSpanResult:
    """Resolved mention span and topologically injected textual envelope.

    Attributes
    ----------
    envelope : str
        Symmetrically truncated context window containing ``[ENT] ... [\\ENT]`` markers.
    char_start : int
        0-indexed chunk-relative start character offset of the matched span.
    char_end : int
        0-indexed chunk-relative end character offset of the matched span.
    matched_quote : str
        Exact substring sliced from ``chunk_text[char_start:char_end]``.
    """

    envelope: str
    char_start: int
    char_end: int
    matched_quote: str


class MentionContextInjector(Protocol):
    """Protocol for topological mention context injection and span resolution."""

    def resolve_and_inject(
        self,
        chunk_text: str,
        mention_name: str,
        mention_quote: str = "",
        chunk_id: str = "",
        max_chars: int = 512,
        *,
        used_spans: set[tuple[int, int]] | None = None,
        **kwargs: Any,
    ) -> MentionSpanResult | None:
        """Resolve exact chunk-relative bounds and inject ``[ENT]`` / ``[\\ENT]`` markers."""
        ...

    def inject(
        self,
        chunk_text: str,
        mention_name: str,
        mention_quote: str = "",
        chunk_id: str = "",
        max_chars: int = 512,
        **kwargs: Any,
    ) -> str | None:
        """
        Find the exact quote, symmetrically truncate, and inject [ENT] / [\\ENT] markers.
        Emits events on success/failure.
        """
        ...


class DefaultMentionContextInjector(MentionContextInjector):
    """Default mention context injector with deterministic occurrence tracking."""

    def resolve_and_inject(
        self,
        chunk_text: str,
        mention_name: str,
        mention_quote: str = "",
        chunk_id: str = "",
        max_chars: int = 512,
        *,
        used_spans: set[tuple[int, int]] | None = None,
        **kwargs: Any,
    ) -> MentionSpanResult | None:
        """Resolve mention bounds in ``chunk_text`` and inject topological markers.

        Parameters
        ----------
        chunk_text : str
            Source chunk text.
        mention_name : str
            Canonical or normalized entity surface name.
        mention_quote : str, default ""
            Verbatim quote extracted for the mention.
        chunk_id : str, default ""
            Identifier of the source chunk.
        max_chars : int, default 512
            Maximum character window for symmetrical truncation.
        used_spans : set of tuple of (int, int) or None, optional
            Previously claimed ``(char_start, char_end)`` spans in this chunk for
            deterministic disambiguation of repeated mentions.
        **kwargs : Any
            Optional legacy keyword arguments (e.g., ``max_length``).

        Returns
        -------
        MentionSpanResult or None
            Resolved envelope, chunk-relative offsets, and matched substring,
            or ``None`` if neither quote nor name matches ``chunk_text``.
        """
        if "max_length" in kwargs:
            max_chars = kwargs["max_length"]

        emitter = get_event_emitter()
        emitter.emit(
            EnvelopeInjectionAttempted(mention_name=mention_name, chunk_id=chunk_id)
        )

        span: tuple[int, int] | None = None
        if mention_quote:
            span = find_text_span(chunk_text, mention_quote, used_spans)
        if span is None and mention_name and mention_name != mention_quote:
            span = find_text_span(chunk_text, mention_name, used_spans)

        if span is None:
            logger.debug(
                f"Envelope injection failed for {mention_name} "
                f"(quote: {mention_quote[:30] if mention_quote else ''}...) in chunk {chunk_id}"
            )
            emitter.emit(
                EnvelopeInjectionFailed(
                    mention_name=mention_name,
                    mention_quote=mention_quote or "",
                    chunk_id=chunk_id,
                    reason="Quote and name both failed to match chunk text.",
                )
            )
            return None

        start_idx, end_idx = span
        matched_quote = chunk_text[start_idx:end_idx]

        # Symmetrical Truncation (Technical Safeguard)
        center = start_idx + (end_idx - start_idx) // 2
        half_window = max_chars // 2

        window_start = max(0, center - half_window)
        window_end = min(len(chunk_text), center + half_window)

        # Adjust entity bounds relative to the new truncated window
        rel_start = max(0, start_idx - window_start)
        rel_end = min(window_end - window_start, end_idx - window_start)

        window_text = chunk_text[window_start:window_end]

        # Inject markers (Keeping markers as plain text, per L06 Option A recommendations)
        injected = (
            window_text[:rel_start]
            + "[ENT] "
            + window_text[rel_start:rel_end]
            + " [\\ENT]"
            + window_text[rel_end:]
        )
        return MentionSpanResult(
            envelope=injected,
            char_start=start_idx,
            char_end=end_idx,
            matched_quote=matched_quote,
        )

    def inject(
        self,
        chunk_text: str,
        mention_name: str,
        mention_quote: str = "",
        chunk_id: str = "",
        max_chars: int = 512,
        **kwargs: Any,
    ) -> str | None:
        """Locate the mention quote or name in ``chunk_text`` and inject markers.

        Parameters
        ----------
        chunk_text : str
            Source chunk text.
        mention_name : str
            Canonical or normalized entity surface name.
        mention_quote : str, default ""
            Verbatim quote extracted for the mention.
        chunk_id : str, default ""
            Identifier of the source chunk.
        max_chars : int, default 512
            Maximum character window for symmetrical truncation.
        **kwargs : Any
            Optional keyword arguments forwarded to :meth:`resolve_and_inject`.

        Returns
        -------
        str or None
            Symmetrically truncated envelope containing ``[ENT] ... [\\ENT]``
            markers, or ``None`` if no match is found.
        """
        result = self.resolve_and_inject(
            chunk_text=chunk_text,
            mention_name=mention_name,
            mention_quote=mention_quote,
            chunk_id=chunk_id,
            max_chars=max_chars,
            **kwargs,
        )
        return result.envelope if result is not None else None
