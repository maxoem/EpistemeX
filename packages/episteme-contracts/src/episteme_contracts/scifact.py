"""Shared SciFact evidence label interpretation."""

from __future__ import annotations

from collections.abc import Iterable

from episteme_contracts.evaluation import GraphQAVerdict

SCIFACT_EVIDENCE_LABELS: dict[str, GraphQAVerdict] = {
    "SUPPORT": "Supported",
    "SUPPORTED": "Supported",
    "CONTRADICT": "Refuted",
    "REFUTES": "Refuted",
    "REFUTED": "Refuted",
}


def scifact_verdict(labels: Iterable[str]) -> GraphQAVerdict:
    """Apply Suite 15's support-first aggregation to SciFact evidence labels."""
    verdicts = {SCIFACT_EVIDENCE_LABELS.get(label.strip().upper()) for label in labels}
    if "Supported" in verdicts:
        return "Supported"
    if "Refuted" in verdicts:
        return "Refuted"
    return "Insufficient Evidence"
