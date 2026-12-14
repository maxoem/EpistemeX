"""Lightweight TDGBench-compatible JSON graph export helper.

Produces indexed edge-list JSON graphs without requiring ``torch_geometric``
or ``episteme_pipeline``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from episteme_contracts.domain import L2Entity, L2Triple, TheoryNet
from episteme_contracts.protocols.evaluation import KnowledgeGraphView, TheoryNetView
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.hydration.snapshot import RunSnapshot


def _collect_theory_net_elements(
    net: TheoryNet,
    schema: SchemaConfig,
    ensure_node: Callable[..., int],
    append_edge: Callable[[int, int, str, float, int], None],
) -> None:
    """Append TheoryNet atoms and directed premise-to-target edges."""
    for atom in net.atoms:
        ensure_node(atom.id, node_type=atom.component_type, text=atom.text)
    for rel in net.relations:
        src_ids = rel.effective_premise_ids or (
            (rel.source_id,) if rel.source_id else ()
        )
        tgt_id = rel.target_id
        if not tgt_id:
            continue
        tgt_idx = ensure_node(tgt_id)
        pol = schema.resolve_edge_polarity(
            rel.relation_type,
            weight_support=rel.weight_support,
            weight_attack=rel.weight_attack,
            weight=rel.weight,
        )
        for src_id in src_ids:
            append_edge(
                ensure_node(src_id),
                tgt_idx,
                rel.relation_type,
                float(rel.confidence),
                pol,
            )


def _collect_kg_elements(
    entities: Sequence[L2Entity],
    triples: Sequence[L2Triple],
    schema: SchemaConfig,
    ensure_node: Callable[..., int],
    append_edge: Callable[[int, int, str, float, int], None],
) -> None:
    """Append KnowledgeGraph entities and directed subject-to-object edges."""
    for ent in entities:
        ensure_node(ent.id, node_type=ent.label, text=ent.name)
    for tr in triples:
        append_edge(
            ensure_node(tr.subject_id),
            ensure_node(tr.object_id),
            tr.predicate,
            float(tr.confidence),
            schema.get_relation_polarity(tr.predicate),
        )


def export_tdgbench_graph(
    source: RunSnapshot | KnowledgeGraphView | TheoryNetView,
    *,
    output_path: str | Path | None = None,
    schema: SchemaConfig | None = None,
    include_attributes: bool = True,
) -> dict[str, Any]:
    """Export a ``RunSnapshot`` or role view to TDGBench-compatible JSON format.

    Parameters
    ----------
    source : RunSnapshot or KnowledgeGraphView or TheoryNetView
        Evaluated graph snapshot or role view to serialize.
    output_path : str or Path or None, optional
        Optional filesystem destination to write formatted JSON.
    schema : SchemaConfig or None, optional
        Optional schema used to resolve edge polarities when ``source`` is a
        plain view rather than a :class:`RunSnapshot`.
    include_attributes : bool, default True
        When ``True``, includes node surface text and edge metadata arrays.

    Returns
    -------
    dict of str to Any
        TDGBench-compatible graph payload containing ``nodes``,
        ``edge_index``, ``edge_types``, ``edge_type_vocab``,
        ``node_type_vocab``, ``edge_weights``, and ``edge_polarities``.
    """
    active_schema = (
        source.schema if isinstance(source, RunSnapshot) else (schema or DEFAULT_SCHEMA)
    )

    nodes_payload: list[dict[str, Any]] = []
    node_idx_by_id: dict[str, int] = {}
    edge_sources: list[int] = []
    edge_targets: list[int] = []
    edge_type_labels: list[str] = []
    edge_weights: list[float] = []
    edge_polarities: list[int] = []

    def _ensure_node(
        node_id: str, *, node_type: str = "Unknown", text: str = ""
    ) -> int:
        """Register ``node_id`` in the deterministic node table if unseen."""
        existing = node_idx_by_id.get(node_id)
        if existing is not None:
            return existing
        idx = len(nodes_payload)
        node_idx_by_id[node_id] = idx
        entry: dict[str, Any] = {
            "index": idx,
            "id": node_id,
            "node_type": node_type,
        }
        if include_attributes:
            entry["text"] = text or node_id
        nodes_payload.append(entry)
        return idx

    def _append_edge(
        src_idx: int,
        tgt_idx: int,
        label: str,
        weight: float,
        polarity: int,
    ) -> None:
        """Record a directed edge in TDGBench parallel array buffers."""
        edge_sources.append(src_idx)
        edge_targets.append(tgt_idx)
        edge_type_labels.append(label)
        edge_weights.append(weight)
        edge_polarities.append(polarity)

    if isinstance(source, RunSnapshot):
        net = source.theory_net.theory_net()
        if net.atoms or net.relations:
            _collect_theory_net_elements(net, active_schema, _ensure_node, _append_edge)
        else:
            _collect_kg_elements(
                source.knowledge_graph.entities(),
                source.knowledge_graph.triples("all"),
                active_schema,
                _ensure_node,
                _append_edge,
            )
    elif isinstance(source, TheoryNetView):
        _collect_theory_net_elements(
            source.theory_net(), active_schema, _ensure_node, _append_edge
        )
    else:
        _collect_kg_elements(
            source.entities(),
            source.triples("all"),
            active_schema,
            _ensure_node,
            _append_edge,
        )

    node_type_vocab = sorted({str(n["node_type"]) for n in nodes_payload})
    edge_type_vocab = sorted(set(edge_type_labels))
    edge_type_to_id = {lbl: idx for idx, lbl in enumerate(edge_type_vocab)}

    payload: dict[str, Any] = {
        "format": "tdgbench_v1",
        "schema_version": active_schema.version,
        "num_nodes": len(nodes_payload),
        "num_edges": len(edge_sources),
        "nodes": nodes_payload,
        "node_type_vocab": node_type_vocab,
        "edge_index": [edge_sources, edge_targets],
        "edge_type_labels": edge_type_labels,
        "edge_types": [edge_type_to_id[lbl] for lbl in edge_type_labels],
        "edge_type_vocab": edge_type_vocab,
        "edge_weights": edge_weights,
        "edge_polarities": edge_polarities,
    }

    if output_path is not None:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return payload


__all__ = ["export_tdgbench_graph"]
