"""
SemanticChunker module.

Splits Markdown text into chapters and chunks.
Chapter boundaries: level-1 and level-2 Markdown headers (# / ##).
Chunk boundaries: paragraph breaks (double newline), respecting max_tokens.
Overlap: last N tokens of the previous chunk are prepended to the next.

Token count is measured via tiktoken (cl100k_base) when available offline,
falling back to word count * 1.35 heuristic (empirically close to BPE counts
for dense philosophical prose in German/English).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

import nltk
import tiktoken

_HEADER_RE = re.compile(r"^(#{1,2})\s+(.+)$", re.MULTILINE)

TokenCounter = Callable[[str], int]


@lru_cache(maxsize=1)
def _get_encoder() -> tiktoken.Encoding | None:
    """
    Retrieve tiktoken encoding once, caching failure to avoid network retries.

    Returns
    -------
    tiktoken.Encoding or None
        The cl100k_base encoding instance if available offline, otherwise None.
    """
    import os

    if (
        os.environ.get("TIKTOKEN_OFFLINE") == "1"
        or os.environ.get("HF_HUB_OFFLINE") == "1"
    ):
        return None
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception:  # noqa: BLE001 baseline
        return None


def _split_sentences(text: str) -> list[str]:
    """
    Split a paragraph into sentences using NLTK with regex fallback.

    Parameters
    ----------
    text : str
        The input paragraph text.

    Returns
    -------
    list of str
        Extracted sentence strings.
    """
    try:
        return nltk.sent_tokenize(text)
    except Exception:  # noqa: BLE001 baseline
        return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _count_tokens(text: str) -> int:
    """
    Count tokens accurately using cl100k_base with word-count fallback.

    Parameters
    ----------
    text : str
        Input string to measure.

    Returns
    -------
    int
        Estimated or exact token count.
    """
    enc = _get_encoder()
    if enc is not None:
        try:
            return len(enc.encode(text, disallowed_special=()))
        except Exception:  # noqa: BLE001, S110 baseline
            pass
    return max(1, int(len(text.split()) * 1.35))


@dataclass
class RawSection:
    """
    A parsed document section delimited by Markdown headings.

    Attributes
    ----------
    title : str
        Header text of the section.
    text : str
        Body text of the section.
    level : int
        Header depth level (1 for #, 2 for ##).
    char_start : int, default 0
        0-indexed document-relative character start offset of ``text``.
    char_end : int, default 0
        0-indexed document-relative character end offset of ``text``.
    """

    title: str
    text: str
    level: int
    char_start: int = 0
    char_end: int = 0


@dataclass
class RawChunk:
    """
    A chunk extracted from a document section.

    Attributes
    ----------
    chapter_title : str
        Title of the parent section.
    text : str
        Text content of the chunk.
    sequence_index : int
        Zero-based monotonic sequence index within the document.
    token_count : int
        Accurate BPE token count for the chunk text.
    char_start : int, default 0
        0-indexed document-relative character start offset of the chunk span.
    char_end : int, default 0
        0-indexed document-relative character end offset of the chunk span.
    """

    chapter_title: str
    text: str
    sequence_index: int
    token_count: int = 0
    char_start: int = 0
    char_end: int = 0


def parse_sections(markdown: str) -> list[RawSection]:
    """
    Split Markdown into sections at # and ## header boundaries.

    Content before the first header is assigned to an implicit "Preamble" section.

    Parameters
    ----------
    markdown : str
        Raw Markdown document string.

    Returns
    -------
    list of RawSection
        Parsed sections containing title, level, text content, and document-relative offsets.
    """
    sections: list[RawSection] = []
    last_end = 0
    last_title = "Preamble"
    last_level = 1

    for match in _HEADER_RE.finditer(markdown):
        raw_slice = markdown[last_end : match.start()]
        content = raw_slice.strip()
        if content:
            leading_ws = len(raw_slice) - len(raw_slice.lstrip())
            sec_start = last_end + leading_ws
            sec_end = sec_start + len(content)
            sections.append(
                RawSection(
                    title=last_title,
                    text=content,
                    level=last_level,
                    char_start=sec_start,
                    char_end=sec_end,
                )
            )
        last_title = match.group(2).strip()
        last_level = len(match.group(1))
        last_end = match.end()

    raw_tail = markdown[last_end:]
    tail = raw_tail.strip()
    if tail:
        leading_ws = len(raw_tail) - len(raw_tail.lstrip())
        sec_start = last_end + leading_ws
        sec_end = sec_start + len(tail)
        sections.append(
            RawSection(
                title=last_title,
                text=tail,
                level=last_level,
                char_start=sec_start,
                char_end=sec_end,
            )
        )

    return [s for s in sections if s.text]


def chunk_section(
    section: RawSection,
    max_tokens: int,
    overlap_tokens: int,
    start_index: int = 0,
    token_counter: TokenCounter = _count_tokens,
) -> list[RawChunk]:
    """
    Split a single section into chunks respecting max_tokens and overlap.

    Parameters
    ----------
    section : RawSection
        The section to split into chunks.
    max_tokens : int
        Maximum number of tokens allowed per chunk.
    overlap_tokens : int
        Target number of tokens to overlap between adjacent chunks.
    start_index : int, optional
        Starting chunk sequence index, by default 0.
    token_counter : TokenCounter, optional
        Callable computing token counts for text fragments, by default _count_tokens.

    Returns
    -------
    list of RawChunk
        Extracted sequential raw chunks with document-relative character offsets.
    """
    paragraphs: list[tuple[str, int, int]] = []
    p_cursor = 0
    for sep_match in re.finditer(r"\n{2,}", section.text):
        raw_para = section.text[p_cursor : sep_match.start()]
        para = raw_para.strip()
        if para:
            leading_ws = len(raw_para) - len(raw_para.lstrip())
            para_start = section.char_start + p_cursor + leading_ws
            para_end = para_start + len(para)
            paragraphs.append((para, para_start, para_end))
        p_cursor = sep_match.end()
    raw_tail_para = section.text[p_cursor:]
    tail_para = raw_tail_para.strip()
    if tail_para:
        leading_ws = len(raw_tail_para) - len(raw_tail_para.lstrip())
        para_start = section.char_start + p_cursor + leading_ws
        para_end = para_start + len(tail_para)
        paragraphs.append((tail_para, para_start, para_end))

    # Flatten into a list of units (text, char_start, char_end) to guarantee max_tokens
    units: list[tuple[str, int, int]] = []
    for para, para_start, _para_end in paragraphs:
        if token_counter(para) > max_tokens:
            s_cursor = 0
            for sent in _split_sentences(para):
                found = para.find(sent, s_cursor)
                if found != -1:
                    s_start = found
                    s_end = found + len(sent)
                else:
                    s_start = s_cursor
                    s_end = min(len(para), s_cursor + len(sent))
                s_cursor = s_end
                units.append((sent, para_start + s_start, para_start + s_end))
        else:
            units.append((para, para_start, para_start + len(para)))

    chunks: list[RawChunk] = []
    current_units: list[tuple[str, int, int]] = []
    current_tokens = 0
    seq = start_index

    for unit_item in units:
        unit_text = unit_item[0]
        unit_tokens = token_counter(unit_text)

        # If a single sentence is magically larger than max_tokens, we add it and move on
        if current_tokens + unit_tokens > max_tokens and current_units:
            c_start = current_units[0][1]
            c_end = current_units[-1][2]
            chunk_text = section.text[
                c_start - section.char_start : c_end - section.char_start
            ]
            chunks.append(
                RawChunk(
                    chapter_title=section.title,
                    text=chunk_text,
                    sequence_index=seq,
                    token_count=current_tokens,
                    char_start=c_start,
                    char_end=c_end,
                )
            )
            seq += 1

            # Build overlap from tail of current_units
            overlap_units: list[tuple[str, int, int]] = []
            overlap_count = 0
            for u_item in reversed(current_units):
                ut = token_counter(u_item[0])
                if overlap_count + ut > overlap_tokens:
                    break
                overlap_units.insert(0, u_item)
                overlap_count += ut

            current_units = overlap_units
            current_tokens = overlap_count

        current_units.append(unit_item)
        current_tokens += unit_tokens

    if current_units:
        c_start = current_units[0][1]
        c_end = current_units[-1][2]
        chunk_text = section.text[
            c_start - section.char_start : c_end - section.char_start
        ]
        chunks.append(
            RawChunk(
                chapter_title=section.title,
                text=chunk_text,
                sequence_index=seq,
                token_count=current_tokens,
                char_start=c_start,
                char_end=c_end,
            )
        )

    return chunks


def chunk_document(
    markdown: str,
    max_tokens: int = 1024,
    overlap_tokens: int = 128,
    token_counter: TokenCounter = _count_tokens,
) -> list[RawChunk]:
    """
    Split Markdown text into sections and chunks.

    Parameters
    ----------
    markdown : str
        Full Markdown document text.
    max_tokens : int, optional
        Maximum number of tokens per chunk, by default 1024.
    overlap_tokens : int, optional
        Overlap size in tokens between chunks, by default 128.
    token_counter : TokenCounter, optional
        Callable computing token counts, by default _count_tokens.

    Returns
    -------
    list of RawChunk
        List of sequential raw chunks across all parsed sections.
    """
    sections = parse_sections(markdown)
    all_chunks: list[RawChunk] = []
    for section in sections:
        section_chunks = chunk_section(
            section,
            max_tokens=max_tokens,
            overlap_tokens=overlap_tokens,
            start_index=len(all_chunks),
            token_counter=token_counter,
        )
        all_chunks.extend(section_chunks)
    return all_chunks
