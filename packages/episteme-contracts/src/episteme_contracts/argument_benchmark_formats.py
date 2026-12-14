"""Wire-format helpers shared by the argument benchmark adapters."""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def grapat_edges(attributes: Iterable[Mapping[str, str]]) -> list[dict[str, str]]:
    """Read source IDs, endpoints, and edge types from a GraPat graph."""
    return [
        {
            "id": edge.get("id", ""),
            "src": edge.get("src", ""),
            "trg": edge.get("trg", ""),
            "type": edge.get("type", "").strip().lower(),
        }
        for edge in attributes
    ]


def normalize_abstrct_relation(label: str) -> str:
    """Map AbstRCT supporting and attacking labels to argument relation types."""
    return "ATTACKS" if "attack" in label.lower() else "SUPPORTS_ARG"
