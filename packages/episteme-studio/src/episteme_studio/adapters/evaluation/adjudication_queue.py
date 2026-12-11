"""Project the existing adjudication queue."""

from __future__ import annotations

from typing import Any

from episteme_contracts.evaluation import AlignmentStatus, EvaluationReport
from episteme_contracts.fingerprint import stable_fingerprint

from episteme_studio.adapters.evaluation.graph_overlay import report_alignments
from episteme_studio.domain.evaluation import (
    AdjudicationQueueItem,
    AdjudicationQueueResponse,
    EdgeAdjudicationItem,
)


def get_adjudication_queue(
    evaluation_id: str,
    adjudications: list[EdgeAdjudicationItem],
    status: str = "pending",
    min_sim: float = 0.75,
    max_sim: float = 0.95,
    report: EvaluationReport | None = None,
) -> AdjudicationQueueResponse:
    """Retrieve candidate edge alignments in uncertainty band for human review.

    Parameters
    ----------
    evaluation_id : str
        Evaluation identifier.
    status : str, default 'pending'
        Filter by triage status ('pending', 'adjudicated', 'all').
    min_sim : float, default 0.75
        Minimum soft similarity threshold.
    max_sim : float, default 0.95
        Maximum soft similarity threshold.

    Returns
    -------
    AdjudicationQueueResponse
        Queue containing candidate items and status counts.
    """
    existing_adjudications = {
        _edge_key(adj.predicted_edge): adj
        for adj in adjudications
        if not adj.evaluation_id or adj.evaluation_id == evaluation_id
    }

    candidates_raw = (
        _saved_candidates(report)
        if report is not None and report.alignments
        else _demo_candidates(evaluation_id)
    )

    items: list[AdjudicationQueueItem] = []
    pending_count = 0
    adjudicated_count = 0

    for raw in candidates_raw:
        sim = raw["similarity_score"]
        if min_sim <= sim <= max_sim:
            existing = existing_adjudications.get(_edge_key(raw["predicted_edge"]))

            item_status = "adjudicated" if existing else "pending"
            if item_status == "pending":
                pending_count += 1
            else:
                adjudicated_count += 1

            if status == "all" or status == item_status:
                items.append(
                    AdjudicationQueueItem(
                        candidate_id=raw["candidate_id"],
                        evaluation_id=raw["evaluation_id"],
                        predicted_edge=raw["predicted_edge"],
                        reference_edge=raw["reference_edge"],
                        similarity_score=raw["similarity_score"],
                        status=item_status,
                        current_decision=existing.decision if existing else None,
                        alias_target=existing.alias_target if existing else None,
                        evidence_snippet=raw.get("evidence_snippet"),
                        confidence=raw.get("confidence", 1.0),
                    )
                )

    return AdjudicationQueueResponse(
        evaluation_id=evaluation_id,
        total_candidates=len(candidates_raw),
        pending_count=pending_count,
        adjudicated_count=adjudicated_count,
        candidates=items,
    )


def _edge_key(edge: dict[str, Any]) -> tuple[str, ...]:
    """Use the canonical predicted edge key when a candidate carries one."""
    if edge.get("edge_key"):
        return (str(edge["edge_key"]),)
    return tuple(str(edge.get(key, "")) for key in ("source", "predicate", "target"))


def _saved_candidates(report: EvaluationReport) -> list[dict[str, Any]]:
    """Read binary borderline edge candidates from the saved alignment."""
    candidates: dict[str, dict[str, Any]] = {}
    for alignment in report_alignments(report):
        for edge in alignment.edge_alignments:
            if (
                edge.status != AlignmentStatus.BORDERLINE
                or edge.target_kind != "node"
                or len(edge.pred_premise_ids) != 1
                or not (
                    edge.pred_edge_key and edge.pred_target_id and edge.pred_relation
                )
            ):
                continue
            candidate_id = stable_fingerprint(
                [report.evaluation_id, edge.pred_edge_key]
            )
            reference = None
            if (
                len(edge.ref_premise_ids) == 1
                and edge.ref_target_id
                and edge.ref_relation
            ):
                reference = {
                    "edge_key": edge.ref_edge_key,
                    "source": edge.ref_premise_ids[0],
                    "predicate": edge.ref_relation,
                    "target": edge.ref_target_id,
                }
            candidates.setdefault(
                candidate_id,
                {
                    "candidate_id": candidate_id,
                    "evaluation_id": report.evaluation_id,
                    "predicted_edge": {
                        "edge_key": edge.pred_edge_key,
                        "source": edge.pred_premise_ids[0],
                        "predicate": edge.pred_relation,
                        "target": edge.pred_target_id,
                    },
                    "reference_edge": reference,
                    "similarity_score": edge.similarity,
                },
            )
    return list(candidates.values())


def _demo_candidates(evaluation_id: str) -> list[dict[str, Any]]:
    """Return the existing demo candidates used by pre-alignment reports."""
    if any(
        k in evaluation_id.lower() for k in ("festinger", "cognitive", "dissonance")
    ):
        candidates_raw = [
            {
                "candidate_id": f"cand_{evaluation_id}_01",
                "evaluation_id": evaluation_id,
                "predicted_edge": {
                    "source": "str:M_DissF6_Corroboration",
                    "predicate": "VALIDATES_PARADIGM",
                    "target": "str:I0_Carlsmith1959",
                },
                "reference_edge": {
                    "source": "str:TE_DissF6",
                    "predicate": "hasParadigm",
                    "target": "str:I0_Carlsmith1959",
                },
                "similarity_score": 0.885,
                "evidence_snippet": "A laboratory experiment was designed to test these derivations ($1 vs $20 condition).",
                "confidence": 0.94,
            },
            {
                "candidate_id": f"cand_{evaluation_id}_02",
                "evaluation_id": evaluation_id,
                "predicted_edge": {
                    "source": "str:TE_Alternative_Rehearsal",
                    "predicate": "UNDERMINES",
                    "target": "str:TE_DissF6",
                },
                "reference_edge": {
                    "source": "str:TE_Alternative_Rehearsal",
                    "predicate": "attacks",
                    "target": "str:TE_DissF6",
                },
                "similarity_score": 0.852,
                "evidence_snippet": "Specifically, this alternative explanation would maintain that Ss in One Dollar condition rehearsed it more mentally.",
                "confidence": 0.89,
            },
            {
                "candidate_id": f"cand_{evaluation_id}_03",
                "evaluation_id": evaluation_id,
                "predicted_edge": {
                    "source": "str:EV_Rehearsal_Defeated",
                    "predicate": "DISPROVES_HYPOTHESIS",
                    "target": "str:TE_Alternative_Rehearsal",
                },
                "reference_edge": {
                    "source": "str:EV_Rehearsal_Defeated",
                    "predicate": "attacks",
                    "target": "str:TE_Alternative_Rehearsal",
                },
                "similarity_score": 0.915,
                "evidence_snippet": "We are certainly justified in concluding that the Ss in the One Dollar condition did not improvise more nor act more convincingly.",
                "confidence": 0.96,
            },
        ]
    else:
        candidates_raw = [
            {
                "candidate_id": f"cand_{evaluation_id}_01",
                "evaluation_id": evaluation_id,
                "predicted_edge": {
                    "source": "str:Law_of_Force",
                    "predicate": "EXPRESSES_FORCE",
                    "target": "str:Mass",
                },
                "reference_edge": {
                    "source": "str:CPM_Axiom_2_Force",
                    "predicate": "HAS_GOVERNING_LAW",
                    "target": "str:Mass",
                },
                "similarity_score": 0.865,
                "evidence_snippet": "Mutationem motus proportionalem esse vi motrici impressae (Principia, Axiom II)",
                "confidence": 0.92,
            },
            {
                "candidate_id": f"cand_{evaluation_id}_02",
                "evaluation_id": evaluation_id,
                "predicted_edge": {
                    "source": "str:Gravity",
                    "predicate": "ATTRACTS_TOWARDS",
                    "target": "str:Center",
                },
                "reference_edge": {
                    "source": "str:Centripetal_Force",
                    "predicate": "DIRECTED_TOWARDS",
                    "target": "str:Center",
                },
                "similarity_score": 0.812,
                "evidence_snippet": "Viribus centripetis corpora trahi vel tendere versus punctum aliquod tanquam ad centrum",
                "confidence": 0.88,
            },
            {
                "candidate_id": f"cand_{evaluation_id}_03",
                "evaluation_id": evaluation_id,
                "predicted_edge": {
                    "source": "str:Action",
                    "predicate": "OPPOSES",
                    "target": "str:Reaction",
                },
                "reference_edge": {
                    "source": "str:CPM_Axiom_3_ActionReaction",
                    "predicate": "EQUALS_OPPOSITE",
                    "target": "str:Reaction",
                },
                "similarity_score": 0.785,
                "evidence_snippet": "Actioni contrariam semper et aequalem esse reactionem (Principia, Axiom III)",
                "confidence": 0.94,
            },
        ]

    return candidates_raw
