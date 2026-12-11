"""Shared benchmark portfolio identifiers and dataset wire conventions."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, Literal

from episteme_contracts.schema import SchemaConfig

BenchmarkTier = Literal["tier1_external", "tier2_graph_qa", "tier3_stnb"]

# Luan et al. (2018), Multi-Task Identification of Entities, Relations, and
# Coreference for Scientific Knowledge Graph Construction (EMNLP).
SCIERC_ENTITY_DEFINITIONS: dict[str, str] = {
    "Task": "Scientific task, problem, or application objective.",
    "Method": "Algorithm, model, framework, technique, or system.",
    "Metric": "Quantitative evaluation measure or benchmark metric.",
    "Material": "Dataset, corpus, resource, or experimental input material.",
    "OtherScientificTerm": "General scientific concept or domain phenomenon.",
    "Generic": "Anaphoric or generic reference (e.g., 'it', 'the method').",
}

SCIERC_RELATION_DEFINITIONS: dict[str, str] = {
    "USED-FOR": "Method/material is used for a task or method.",
    "FEATURE-OF": "Property or sub-feature belonging to a target concept.",
    "HYPONYM-OF": "Specific term is a subtype or instance of a broader term.",
    "PART-OF": "Component or part belonging to a larger system or object.",
    "COMPARE": "Symmetric comparison or contrast between two entities.",
    "CONJUNCTION": "Symmetric coordination or conjunction of entities.",
    "EVALUATE-FOR": "Metric is used to evaluate a task or method.",
}

SCIERC_SCHEMA: SchemaConfig = SchemaConfig(
    version="scierc-1.0",
    node_types=list(SCIERC_ENTITY_DEFINITIONS.keys()),
    relation_types=list(SCIERC_RELATION_DEFINITIONS.keys()),
    node_definitions=dict(SCIERC_ENTITY_DEFINITIONS),
    relation_definitions=dict(SCIERC_RELATION_DEFINITIONS),
    relation_polarities={rel: 0 for rel in SCIERC_RELATION_DEFINITIONS},
    symmetric_relations=frozenset({"COMPARE", "CONJUNCTION"}),
    inverse_relations={},
    functional_relations=frozenset(),
)

_EDGE_PROPERTY_MAP: tuple[tuple[str, str, str], ...] = (
    ("reducesTo", "REDUCES_TO", "reducesTo"),
    ("hasConstraint", "CONSTRAINS", "hasConstraint"),
    ("hasActualModel", "HAS_ACTUAL_MODEL", "hasActualModel"),
    ("hasPotentialModel", "HAS_POTENTIAL_MODEL", "hasPotentialModel"),
    (
        "hasPartialPotentialModel",
        "HAS_PARTIAL_POTENTIAL_MODEL",
        "hasPartialPotentialModel",
    ),
    ("hasParadigm", "HAS_PARADIGM", "hasParadigm"),
    ("hasIntendedApplication", "HAS_PARADIGM", "hasIntendedApplication"),
    ("presupposes", "PRESUPPOSES", "presupposes"),
    ("attacks", "ATTACKS", "attacks"),
    ("supports", "SUPPORTS_ARG", "supports"),
    ("explains", "SUPPORTS_ARG", "explains"),
)


def _as_list(value: Any) -> list[str]:
    """Normalize a scalar or list JSON-LD value into a list of strings."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v is not None]
    if isinstance(value, str):
        return [value]
    return [str(value)]


def stnb_anchor(item: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Resolve ``Episteme:textAnchor`` / ``glp:textAnchor`` / ``textAnchor`` cleanly."""
    for key in ("Episteme:textAnchor", "glp:textAnchor", "textAnchor"):
        cand = item.get(key)
        if isinstance(cand, Mapping):
            return cand
    return None


def iter_stnb_edges(item: Mapping[str, Any]) -> Iterator[tuple[str, str, str, str]]:
    """Yield source, target, canonical relation type, and JSON-LD label.

    Specialization edges point from the base theory element to its specialization
    (Balzer, Moulines, & Sneed, 1987, *An Architectonic for Science*).
    """
    node_id = str(item.get("@id") or "")
    if not node_id:
        return
    for target in _as_list(item.get("str:specializes") or item.get("specializes")):
        yield target, node_id, "SPECIALIZES", "specializes"
    for target in _as_list(
        item.get("str:specializedBy")
        or item.get("specializedBy")
        or item.get("str:hasSpecialization")
        or item.get("hasSpecialization")
    ):
        yield node_id, target, "SPECIALIZES", "specializes"
    for key, relation, label in _EDGE_PROPERTY_MAP:
        for target in _as_list(item.get(f"str:{key}") or item.get(key)):
            yield node_id, target, relation, label
    for target in _as_list(
        item.get("str:empiricallyEquivalent") or item.get("empiricallyEquivalent")
    ):
        yield node_id, target, "EMPIRICALLY_EQUIVALENT", "empiricallyEquivalent"
