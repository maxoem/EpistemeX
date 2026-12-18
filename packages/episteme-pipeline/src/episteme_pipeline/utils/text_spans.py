"""Shared deterministic text-span matching and normalized regex helpers."""

from __future__ import annotations

import re


def build_normalized_span_pattern(needle: str) -> str:
    """Build a whitespace- and punctuation-tolerant regex pattern for ``needle``.

    Parameters
    ----------
    needle : str
        Target substring or surface quote to match against source text.

    Returns
    -------
    str
        Regular expression pattern tolerating Unicode quote variants, dash
        variants, ASCII vs. Unicode ellipses, and collapsed whitespace.
    """
    pattern = re.escape(needle)
    pattern = re.sub(r'\\?["„“”«»]', r'["„“”«»]', pattern)
    pattern = re.sub(r"\\?[-–—]", r"[-–—]", pattern)
    pattern = re.sub(r"(?:\\\s)+", r"\\s+", pattern)
    return re.sub(r"(?:\\\.){3}|\\?…", r"(?:\\.\\.\\.|…)", pattern)


def select_candidate_span(
    candidates: list[tuple[int, int]],
    used_spans: set[tuple[int, int]] | None,
    expected_start: int | None = None,
    *,
    allow_used_fallback: bool = True,
) -> tuple[int, int] | None:
    """Select the best candidate span, preferring unused spans and proximity.

    Parameters
    ----------
    candidates : list of tuple of (int, int)
        Candidate ``(char_start, char_end)`` spans in source order.
    used_spans : set of tuple of (int, int) or None
        Previously claimed spans to avoid when unused candidates exist.
    expected_start : int or None, optional
        Expected 0-indexed start offset used to break ties by nearest position.
    allow_used_fallback : bool, default True
        Whether to fall back to ``candidates`` when every candidate is already
        present in ``used_spans``.

    Returns
    -------
    tuple of (int, int) or None
        Selected ``(char_start, char_end)`` span, or ``None`` if no valid
        candidate is available.
    """
    if not candidates:
        return None
    pool = (
        [span for span in candidates if span not in used_spans]
        if used_spans
        else candidates
    )
    if not pool:
        if not allow_used_fallback:
            return None
        pool = candidates
    if expected_start is not None:
        return min(pool, key=lambda span: (abs(span[0] - expected_start), span[0]))
    return pool[0]


def find_text_span(
    chunk_text: str,
    needle: str,
    used_spans: set[tuple[int, int]] | None = None,
    *,
    expected_start: int | None = None,
) -> tuple[int, int] | None:
    """Locate ``needle`` in ``chunk_text`` via exact, normalized, and case-insensitive passes.

    Unused spans are preferred across all three passes before falling back to
    already-claimed spans from the highest-priority pass with a match.

    Parameters
    ----------
    chunk_text : str
        Source text to search within.
    needle : str
        Quote or surface string to locate.
    used_spans : set of tuple of (int, int) or None, optional
        Previously claimed ``(char_start, char_end)`` spans to skip when unused
        matches exist.
    expected_start : int or None, optional
        Expected 0-indexed start offset used for nearest-match disambiguation.

    Returns
    -------
    tuple of (int, int) or None
        Resolved ``(char_start, char_end)`` bounds inside ``chunk_text``, or
        ``None`` when no match is found.
    """
    if not needle:
        return None

    exact_candidates: list[tuple[int, int]] = []
    pos = 0
    while True:
        idx = chunk_text.find(needle, pos)
        if idx == -1:
            break
        exact_candidates.append((idx, idx + len(needle)))
        pos = idx + 1

    fallback_candidates: list[tuple[int, int]] | None = (
        exact_candidates if exact_candidates else None
    )
    chosen = select_candidate_span(
        exact_candidates, used_spans, expected_start, allow_used_fallback=False
    )
    if chosen is not None:
        return chosen

    pattern = build_normalized_span_pattern(needle)
    norm_candidates = [
        (match.start(), match.end()) for match in re.finditer(pattern, chunk_text)
    ]
    if fallback_candidates is None and norm_candidates:
        fallback_candidates = norm_candidates
    chosen = select_candidate_span(
        norm_candidates, used_spans, expected_start, allow_used_fallback=False
    )
    if chosen is not None:
        return chosen

    ci_candidates = [
        (match.start(), match.end())
        for match in re.finditer(pattern, chunk_text, re.IGNORECASE)
    ]
    if fallback_candidates is None and ci_candidates:
        fallback_candidates = ci_candidates
    chosen = select_candidate_span(
        ci_candidates, used_spans, expected_start, allow_used_fallback=False
    )
    if chosen is not None:
        return chosen

    if fallback_candidates is not None:
        return select_candidate_span(
            fallback_candidates, None, expected_start, allow_used_fallback=True
        )
    return None


__all__ = [
    "build_normalized_span_pattern",
    "find_text_span",
    "select_candidate_span",
]
