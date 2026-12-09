"""Deterministic ``tiktoken``-backed token counting and budget packing utilities.

Provides :class:`TokenBudgeter` to enforce identical context token budgets
:math:`B_{\\text{ctx}}` across all five Graph-QA :class:`ContextRetriever`
conditions while remaining resilient in offline/air-gapped test environments.
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Literal

import tiktoken

_FALLBACK_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


@lru_cache(maxsize=8)
def _load_tiktoken_encoding(encoding_name: str) -> tiktoken.Encoding | None:
    """Load a cached ``tiktoken.Encoding`` when available without network failure.

    Parameters
    ----------
    encoding_name : str
        Name of the ``tiktoken`` encoding (e.g., ``"cl100k_base"``).

    Returns
    -------
    tiktoken.Encoding or None
        Loaded encoding instance, or ``None`` if offline flags are active or
        the encoding file cannot be retrieved locally.
    """
    if (
        os.environ.get("TIKTOKEN_OFFLINE") == "1"
        or os.environ.get("HF_HUB_OFFLINE") == "1"
    ):
        return None
    try:
        return tiktoken.get_encoding(encoding_name)
    except Exception:  # noqa: BLE001
        return None


class TokenBudgeter:
    """Shared deterministic token counter and context packer enforcing ``max_tokens``.

    Implements :class:`~episteme_contracts.fingerprint.Fingerprintable` and
    guarantees ``count_tokens(text) <= max_tokens`` on every packed context.

    Parameters
    ----------
    encoding_name : str, default "cl100k_base"
        Target ``tiktoken`` encoding identifier.
    encoding : tiktoken.Encoding or None, optional
        Optional pre-constructed ``tiktoken.Encoding`` instance (useful for
        offline BPE tests without network downloads).
    """

    def __init__(
        self,
        *,
        encoding_name: str = "cl100k_base",
        encoding: tiktoken.Encoding | None = None,
    ) -> None:
        """Initialize the deterministic token budgeter."""
        self.encoding_name = encoding_name
        self._encoding = (
            encoding if encoding is not None else _load_tiktoken_encoding(encoding_name)
        )
        self.tokenizer_mode: Literal["tiktoken", "regex_fallback"] = (
            "tiktoken" if self._encoding is not None else "regex_fallback"
        )

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable budgeter fingerprint."""
        return {
            "class": type(self).__name__,
            "encoding_name": (
                self._encoding.name
                if self._encoding is not None
                else self.encoding_name
            ),
            "tokenizer_mode": self.tokenizer_mode,
        }

    def _encode_fallback(self, text: str) -> list[str]:
        """Split ``text`` into deterministic word/punctuation tokens."""
        if not text:
            return []
        return _FALLBACK_TOKEN_RE.findall(text)

    def count_tokens(self, text: str) -> int:
        """Return the exact token count of ``text`` under the active tokenizer.

        Parameters
        ----------
        text : str
            Input text string.

        Returns
        -------
        int
            Non-negative token count.
        """
        if not text:
            return 0
        if self._encoding is not None:
            return len(self._encoding.encode(text, disallowed_special=()))
        return len(self._encode_fallback(text))

    def truncate(self, text: str, max_tokens: int) -> tuple[str, int]:
        """Truncate ``text`` so ``count_tokens(truncated) <= max_tokens``.

        Parameters
        ----------
        text : str
            Input string to truncate.
        max_tokens : int
            Non-negative hard token budget cap.

        Returns
        -------
        tuple of (str, int)
            ``(truncated_text, exact_token_count)``.

        Raises
        ------
        ValueError
            If ``max_tokens < 0``.
        """
        if max_tokens < 0:
            raise ValueError(f"max_tokens must be >= 0, got {max_tokens}")
        if not text or max_tokens == 0:
            return "", 0

        if self._encoding is not None:
            ids = self._encoding.encode(text, disallowed_special=())
            if len(ids) <= max_tokens:
                return text, len(ids)
            limit = max_tokens
            while limit > 0:
                candidate = self._encoding.decode(ids[:limit])
                cand_count = self.count_tokens(candidate)
                if cand_count <= max_tokens:
                    return candidate, cand_count
                limit -= 1
            return "", 0

        spans = [m.span() for m in _FALLBACK_TOKEN_RE.finditer(text)]
        if len(spans) <= max_tokens:
            return text, len(spans)
        end_char = spans[max_tokens - 1][1]
        candidate = text[:end_char].rstrip()
        cand_count = self.count_tokens(candidate)
        while cand_count > max_tokens and candidate:
            # Trim trailing token boundary safely if fallback count diverges
            last_space = candidate.rfind(" ")
            candidate = candidate[:last_space].rstrip() if last_space > 0 else ""
            cand_count = self.count_tokens(candidate)
        return candidate, cand_count

    def pack_segments(
        self,
        segments: Sequence[str],
        *,
        max_tokens: int,
        separator: str = "\n",
        truncate_overflow_segment: bool = True,
    ) -> tuple[str, int, list[tuple[int, str]]]:
        """Greedily pack ordered text segments within ``max_tokens``.

        Parameters
        ----------
        segments : Sequence of str
            Candidate context segments ordered by descending priority.
        max_tokens : int
            Hard token budget cap :math:`B_{\\text{ctx}}`.
        separator : str, default "\\n"
            Delimiter inserted between packed segments.
        truncate_overflow_segment : bool, default True
            When ``True``, truncates the first segment that would overflow the
            remaining budget so budgets are tightly utilized without overflow.

        Returns
        -------
        tuple of (str, int, list of tuple of (int, str))
            ``(serialized_context, token_count, packed_items)`` where
            ``packed_items`` records ``(original_index, packed_segment_text)``.

        Raises
        ------
        ValueError
            If ``max_tokens < 0``.
        """
        if max_tokens < 0:
            raise ValueError(f"max_tokens must be >= 0, got {max_tokens}")
        if max_tokens == 0 or not segments:
            return "", 0, []

        packed: list[tuple[int, str]] = []
        current_text = ""

        for idx, raw_segment in enumerate(segments):
            segment = raw_segment.strip()
            if not segment:
                continue

            candidate = (
                segment if not current_text else f"{current_text}{separator}{segment}"
            )
            cand_tokens = self.count_tokens(candidate)
            if cand_tokens <= max_tokens:
                packed.append((idx, segment))
                current_text = candidate
                continue

            if not truncate_overflow_segment:
                break

            prefix = f"{current_text}{separator}" if current_text else ""
            prefix_tokens = self.count_tokens(prefix) if prefix else 0
            remaining = max_tokens - prefix_tokens
            if remaining <= 0:
                break

            truncated_seg, _ = self.truncate(segment, remaining)
            while truncated_seg:
                cand = f"{prefix}{truncated_seg}"
                total_toks = self.count_tokens(cand)
                if total_toks <= max_tokens:
                    packed.append((idx, truncated_seg))
                    current_text = cand
                    break
                # BPE merge across separator boundary may add 1 token; shrink by 1
                remaining -= 1
                if remaining <= 0:
                    truncated_seg = ""
                    break
                truncated_seg, _ = self.truncate(truncated_seg, remaining)
            break

        final_count = self.count_tokens(current_text) if current_text else 0
        return current_text, final_count, packed


__all__ = ["TokenBudgeter"]
