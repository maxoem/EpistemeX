"""Project saved graph correspondences onto Studio's node and edge canvas."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

from episteme_contracts.evaluation import (
    AlignmentStatus,
    EvaluationReport,
    GraphAlignment,
)

from episteme_studio.domain.evaluation import (
    EdgeAlignmentStatus,
    EvaluationEdgeOverlay,
    EvaluationGraphOverlay,
    EvaluationNodeOverlay,
    NodeAlignmentStatus,
)

_NODE_STATUS = {
    AlignmentStatus.EXACT: NodeAlignmentStatus.TRUE_POSITIVE,
    AlignmentStatus.SOFT_MATCH: NodeAlignmentStatus.TRUE_POSITIVE,
    AlignmentStatus.CURATED_MATCH: NodeAlignmentStatus.TRUE_POSITIVE,
    AlignmentStatus.SPLIT_PARTITION: NodeAlignmentStatus.TRUE_POSITIVE,
    AlignmentStatus.BORDERLINE: NodeAlignmentStatus.BORDERLINE,
    AlignmentStatus.SPURIOUS: NodeAlignmentStatus.FALSE_POSITIVE,
    AlignmentStatus.GROUNDED_OWA_SURPLUS: NodeAlignmentStatus.GROUNDED_SURPLUS,
    AlignmentStatus.OMITTED: NodeAlignmentStatus.FALSE_NEGATIVE,
}
_COUNT_PREFIX = {
    "true_positive": "tp",
    "false_positive": "fp",
    "false_negative": "fn",
    "borderline": "borderline",
    "polarity_conflict": "conflict",
    "grounded_owa_surplus": "grounded_surplus",
}


def _project_alignment(
    alignment: GraphAlignment, include_ghosts: bool
) -> (
    tuple[list[EvaluationNodeOverlay], list[EvaluationEdgeOverlay], dict[str, int]]
    | None
):
    """Project one alignment, reifying conjunctive and edge-targeted relations."""
    nodes: dict[str, EvaluationNodeOverlay] = {}
    references: dict[str, str] = {}
    edges: list[EvaluationEdgeOverlay] = []
    counts: Counter[str] = Counter(
        tp_nodes=0,
        fp_nodes=0,
        fn_nodes=0,
        tp_edges=0,
        fp_edges=0,
        fn_edges=0,
        conflict_edges=0,
    )
    for entry in alignment.node_alignments:
        ghost = entry.status == AlignmentStatus.OMITTED
        if ghost and not include_ghosts:
            continue
        node_id = f"gold:{entry.ref_id}" if ghost and entry.ref_id else entry.pred_id
        if not node_id:
            return None
        status = _NODE_STATUS[entry.status]
        counts[f"{_COUNT_PREFIX[status]}_nodes"] += 1
        if entry.ref_id and (ghost or status == NodeAlignmentStatus.TRUE_POSITIVE):
            references.setdefault(entry.ref_id, node_id)
        nodes[node_id] = EvaluationNodeOverlay(
            id=node_id,
            label=entry.ref_id if ghost and entry.ref_id else node_id,
            alignment_status=status,
            gold_id=entry.ref_id,
            similarity_score=entry.similarity,
            is_ghost=ghost,
            properties={
                "alignment_status": entry.status.value,
                "grounding_status": entry.grounding_status,
            },
        )

    selected = [
        entry
        for entry in alignment.edge_alignments
        if include_ghosts or entry.status != AlignmentStatus.OMITTED
    ]
    pred_edge_targets = {
        entry.pred_target_id
        for entry in selected
        if entry.target_kind == "edge" and entry.pred_target_id
    }
    ref_edge_targets = {
        entry.ref_target_id
        for entry in selected
        if entry.target_kind == "edge" and entry.ref_target_id
    }
    pred_inferences: dict[str, str] = {}
    ref_inferences: dict[str, str] = {}
    for entry in selected:
        ghost = entry.status == AlignmentStatus.OMITTED
        premises = entry.ref_premise_ids if ghost else entry.pred_premise_ids
        if (
            len(premises) > 1
            or entry.pred_edge_key in pred_edge_targets
            or entry.ref_edge_key in ref_edge_targets
        ):
            key = entry.ref_edge_key if ghost else entry.pred_edge_key
            if not key:
                return None
            inference_id = f"inference:{'gold' if ghost else 'pred'}:{key}"
            if entry.pred_edge_key:
                pred_inferences[entry.pred_edge_key] = inference_id
            if entry.ref_edge_key and (
                ghost or _NODE_STATUS[entry.status] == NodeAlignmentStatus.TRUE_POSITIVE
            ):
                ref_inferences[entry.ref_edge_key] = inference_id

    for entry in selected:
        ghost = entry.status == AlignmentStatus.OMITTED
        key = entry.ref_edge_key if ghost else entry.pred_edge_key
        predicate = entry.ref_relation if ghost else entry.pred_relation
        premises = entry.ref_premise_ids if ghost else entry.pred_premise_ids
        target = entry.ref_target_id if ghost else entry.pred_target_id
        if not (key and predicate and premises and target):
            return None
        if entry.target_kind == "edge":
            target_map = ref_inferences if ghost else pred_inferences
            target = target_map.get(target)
            if target is None:
                return None
        elif ghost:
            target = references.get(target, f"gold:{target}")

        sources = (
            [references.get(p, f"gold:{p}") for p in premises]
            if ghost
            else list(premises)
        )
        inference = (ref_inferences if ghost else pred_inferences).get(key)
        status = EdgeAlignmentStatus(_NODE_STATUS[entry.status].value)
        if entry.polarity_concordant is False:
            status = EdgeAlignmentStatus.POLARITY_CONFLICT
        counts[f"{_COUNT_PREFIX[status]}_edges"] += 1
        endpoints = dict(zip(sources, premises, strict=True))
        if entry.target_kind == "node":
            endpoints[target] = (entry.ref_target_id or target) if ghost else target
        for node_id, raw_id in endpoints.items():
            if node_id not in nodes:
                nodes[node_id] = EvaluationNodeOverlay(
                    id=node_id,
                    label=raw_id,
                    alignment_status=NodeAlignmentStatus.UNCLASSIFIED,
                    is_ghost=ghost,
                )
        edge_id = f"gold:{key}" if ghost else key
        if inference:
            nodes[inference] = EvaluationNodeOverlay(
                id=inference,
                label=predicate,
                alignment_status=_NODE_STATUS[entry.status],
                similarity_score=entry.similarity,
                is_ghost=ghost,
                properties={"reified_inference": True},
            )
            edges.extend(
                EvaluationEdgeOverlay(
                    id=f"{inference}:premise:{i}",
                    source=source,
                    target=inference,
                    predicate="premise",
                    alignment_status=status,
                    is_ghost=ghost,
                    similarity_score=entry.similarity,
                )
                for i, source in enumerate(sources)
            )
        edges.append(
            EvaluationEdgeOverlay(
                id=edge_id,
                source=inference or sources[0],
                target=target,
                predicate=predicate,
                alignment_status=status,
                gold_predicate=entry.ref_relation,
                properties={
                    "alignment_status": entry.status.value,
                    "grounding_status": entry.grounding_status,
                },
                similarity_score=entry.similarity,
                is_ghost=ghost,
            )
        )

    return list(nodes.values()), edges, dict(counts)


def report_alignments(report: EvaluationReport) -> Iterator[GraphAlignment]:
    """Yield alignments bound to the report's run and dataset."""
    for alignment in report.alignments:
        if alignment.run_id and alignment.run_id != report.provenance.run_id:
            continue
        if alignment.dataset_id and alignment.dataset_id != report.dataset_id:
            continue
        yield alignment


def filter_overlay(
    overlay: EvaluationGraphOverlay, filter_status: str | None
) -> EvaluationGraphOverlay:
    """Filter the displayed elements while retaining edge endpoints and summary counts."""
    if not filter_status:
        return overlay
    edges = [edge for edge in overlay.edges if edge.alignment_status == filter_status]
    endpoints = {endpoint for edge in edges for endpoint in (edge.source, edge.target)}
    nodes = [
        node
        for node in overlay.nodes
        if node.alignment_status == filter_status or node.id in endpoints
    ]
    return overlay.model_copy(update={"nodes": nodes, "edges": edges})


def build_persisted_overlay(
    report: EvaluationReport,
    *,
    include_ghosts: bool,
    filter_status: str | None,
) -> EvaluationGraphOverlay | None:
    """Project the first usable report-bound alignment without recomputing it."""
    for alignment in report_alignments(report):
        if not (alignment.node_alignments or alignment.edge_alignments):
            continue
        projection = _project_alignment(alignment, include_ghosts)
        if projection is None:
            continue
        nodes, edges, counts = projection
        overlay = EvaluationGraphOverlay(
            evaluation_id=report.evaluation_id,
            run_id=report.provenance.run_id,
            benchmark_id=report.dataset_id,
            alignment_id=alignment.alignment_id,
            alignment_domain=alignment.domain,
            nodes=nodes,
            edges=edges,
            summary_counts=counts,
        )
        return filter_overlay(overlay, filter_status)
    return None
