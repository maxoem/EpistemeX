"""Pure wire-format helpers for Re-DocRED and Text2KGBench."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any


def read_text2kgbench_rows(content: str) -> list[Any]:
    """Decode a Text2KGBench JSON array or JSON Lines split."""
    if content.lstrip().startswith("["):
        return json.loads(content)
    return [json.loads(line) for line in content.splitlines() if line.strip()]


def text2kgbench_text(row: Mapping[str, Any]) -> Any:
    """Return the sentence from one of the source field names."""
    return row.get("sent") or row.get("text") or row.get("sentence")


def text2kgbench_triple_fields(entry: Any) -> tuple[Any, ...]:
    """Extract subject, predicate, and object fields in source order."""
    if isinstance(entry, Mapping):
        return (
            entry.get("sub") or entry.get("subject") or entry.get("head"),
            entry.get("rel") or entry.get("predicate") or entry.get("relation"),
            entry.get("obj") or entry.get("object") or entry.get("tail"),
        )
    if isinstance(entry, (list, tuple)):
        return tuple(entry[:3])
    return ()


def text2kgbench_ontology_label(item: Any, identifier_key: str) -> str:
    """Read a string label or fall back to the ontology's QID or PID."""
    if isinstance(item, Mapping):
        return str(item.get("label") or item.get(identifier_key) or "").strip()
    return str(item).strip()


def redocred_document_identity(index: int, title: str | None) -> tuple[str, str]:
    """Return the document ID and title used for Re-DocRED gold."""
    title = title or f"redocred_doc_{index}"
    return f"redocred::{index}::{title}", title
