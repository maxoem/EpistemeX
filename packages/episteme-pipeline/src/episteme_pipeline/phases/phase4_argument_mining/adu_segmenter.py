"""
LLMADUSegmenter — default ADUSegmenter implementation.

Uses structured LLM decoding to identify Argumentative Discourse Units and wrap
them in ``<ACn>...</ACn>`` markup tags. Legitimately non-argumentative chunks
(e.g., bibliographies or tables of contents) return ``(chunk_text, [])`` and are
checkpointed normally, whereas LLM or parsing exceptions propagate to
``Phase4Runner``'s ``CheckpointedBatchExecutor`` for quarantine or systematic
failure detection.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any

from episteme_contracts.domain import TextAnchor

from episteme_pipeline.llm import ensure_structured_llm
from episteme_pipeline.phases.phase4_argument_mining.models import ADUSegmentationOutput
from episteme_pipeline.prompts.models import StructuredPromptBundle
from episteme_pipeline.protocols.argument_mining import ADUSegmenter
from episteme_pipeline.utils.text_spans import find_text_span

logger = logging.getLogger(__name__)

_AC_TAG_RE = re.compile(r"<(/?)(AC\d*)>")


def strip_adu_markup(tagged_text: str) -> str:
    """Remove ``<ACn>`` and ``</ACn>`` / ``</AC>`` markup tags from ``tagged_text``.

    Parameters
    ----------
    tagged_text : str
        Text containing ADU XML-like tags.

    Returns
    -------
    str
        Plain text with all ADU tags removed.
    """
    return _AC_TAG_RE.sub("", tagged_text)


def recover_adu_text_anchors(
    chunk_text: str,
    tagged_text: str,
    adu_ids: Sequence[str],
    *,
    source_doc_id: str | None = None,
    base_char_offset: int = 0,
) -> dict[str, TextAnchor]:
    """Deterministically recover document-relative ``TextAnchor`` bounds for tagged ADUs.

    Strips ``<ACn>...</ACn>`` tags in a single pass while tracking stripped character
    offsets, then resolves each ADU span against ``chunk_text`` using exact position
    matching, nearest exact substring search, and punctuation/whitespace-normalized
    regex fallback.

    Parameters
    ----------
    chunk_text : str
        Original unmodified chunk text.
    tagged_text : str
        Chunk text annotated with ``<ACn>...</ACn>`` tags.
    adu_ids : Sequence of str
        Ordered ADU identifiers to recover; when empty, all parsed tags are recovered.
    source_doc_id : str or None, optional
        Document identifier stamped onto each recovered ``TextAnchor``.
    base_char_offset : int, default 0
        Document-relative starting character offset of ``chunk_text``.

    Returns
    -------
    dict of str to TextAnchor
        Mapping from ADU tag identifier (e.g. ``"AC1"``) to its resolved ``TextAnchor``.
    """
    if not chunk_text or not tagged_text:
        return {}

    stripped_parts: list[str] = []
    stripped_len = 0
    cursor = 0
    active_tag: str | None = None
    active_start = 0
    raw_spans: list[tuple[str, int, int]] = []

    for match in _AC_TAG_RE.finditer(tagged_text):
        piece = tagged_text[cursor : match.start()]
        if piece:
            stripped_parts.append(piece)
            stripped_len += len(piece)
        is_close = bool(match.group(1))
        tag_name = match.group(2)
        if not is_close:
            if active_tag is not None:
                raw_spans.append((active_tag, active_start, stripped_len))
            active_tag = tag_name
            active_start = stripped_len
        elif active_tag is not None and tag_name in (active_tag, "AC"):
            raw_spans.append((active_tag, active_start, stripped_len))
            active_tag = None
        cursor = match.end()

    tail = tagged_text[cursor:]
    if tail:
        stripped_parts.append(tail)
        stripped_len += len(tail)
    if active_tag is not None:
        raw_spans.append((active_tag, active_start, stripped_len))

    stripped_text = "".join(stripped_parts)
    allowed_ids = set(adu_ids) if adu_ids else None
    anchors: dict[str, TextAnchor] = {}
    used_spans: set[tuple[int, int]] = set()

    for tag_id, raw_start, raw_end in raw_spans:
        if allowed_ids is not None and tag_id not in allowed_ids:
            continue
        if tag_id in anchors:
            continue
        raw_inner = stripped_text[raw_start:raw_end]
        span_text = raw_inner.strip()
        if not span_text:
            continue
        leading_ws = len(raw_inner) - len(raw_inner.lstrip())
        expected_start = raw_start + leading_ws
        expected_end = expected_start + len(span_text)

        resolved_span: tuple[int, int] | None = None
        if (
            0 <= expected_start < expected_end <= len(chunk_text)
            and chunk_text[expected_start:expected_end] == span_text
            and (expected_start, expected_end) not in used_spans
        ):
            resolved_span = (expected_start, expected_end)
        else:
            resolved_span = find_text_span(
                chunk_text,
                span_text,
                used_spans,
                expected_start=expected_start,
            )

        if resolved_span is None:
            continue

        rel_start, rel_end = resolved_span
        used_spans.add((rel_start, rel_end))
        anchors[tag_id] = TextAnchor(
            source_doc_id=source_doc_id,
            char_start=base_char_offset + rel_start,
            char_end=base_char_offset + rel_end,
            verbatim_quote=chunk_text[rel_start:rel_end],
        )

    return anchors


class LLMADUSegmenter(ADUSegmenter):
    """Default ADUSegmenter using structured LLM prediction.

    Parameters
    ----------
    llm : Any
        Underlying LLM facade or client.
    prompt_template : str | None, optional
        Raw prompt template string, by default None.
    prompts : StructuredPromptBundle | str | None, optional
        Structured prompt bundle or template string, by default None.
    """

    def __init__(
        self,
        llm: Any,
        prompt_template: str | None = None,
        prompts: StructuredPromptBundle | str | None = None,
    ) -> None:
        self.llm = ensure_structured_llm(llm)
        self.prompts: StructuredPromptBundle | str = prompts or prompt_template or ""
        self.prompt_template: str = (
            self.prompts
            if isinstance(self.prompts, str)
            else self.prompts.direct_template
        )

    async def segment(
        self,
        chunk_id: str,
        chunk_text: str,
    ) -> tuple[str, list[str]]:
        """Segment input text into Argumentative Discourse Units (ADUs).

        Parameters
        ----------
        chunk_id : str
            Identifier of the source chunk.
        chunk_text : str
            Raw text of the chunk.

        Returns
        -------
        tuple of (str, list of str)
            Tuple of tagged chunk text and extracted ADU IDs.
        """
        raw: ADUSegmentationOutput = await self.llm.predict_structured(
            ADUSegmentationOutput,
            self.prompts,
            chunk_text=chunk_text,
        )

        if not raw.adu_ids:
            logger.debug("No ADUs found in chunk %s", chunk_id)
            return chunk_text, []

        return raw.tagged_text, raw.adu_ids

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic ADU segmenter configuration.

        Returns
        -------
        dict of str to Any
            Dictionary containing class identifier, prompt template, and LLM fingerprint.
        """

        from episteme_contracts.fingerprint import Fingerprintable

        from episteme_pipeline.runs.fingerprints import fingerprint_method

        return {
            "class": self.__class__.__name__,
            "prompt_template": self.prompt_template,
            "llm": (
                self.llm.fingerprint()
                if isinstance(self.llm, Fingerprintable)
                else fingerprint_method(self.llm)
            ),
        }
