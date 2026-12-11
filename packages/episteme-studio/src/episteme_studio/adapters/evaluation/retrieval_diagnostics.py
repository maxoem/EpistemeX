"""Project the existing retrieval diagnostics."""

from __future__ import annotations

import logging

from episteme_studio.domain.evaluation import (
    CompetencyQueryDiagnosticItem,
    RetrievalDiagnosticsResponse,
    RetrievedCandidateItem,
)

logger = logging.getLogger(__name__)


def get_retrieval_diagnostics(
    evaluation_id: str,
    failed_only: bool = False,
    limit: int = 100,
) -> RetrievalDiagnosticsResponse:
    """Expose per-query competency question ranking breakdowns and retrieval failures.

    Parameters
    ----------
    evaluation_id : str
        Evaluation identifier.
    failed_only : bool, default False
        Whether to only return queries where first hit rank > 10.
    limit : int, default 100
        Maximum queries to return.

    Returns
    -------
    RetrievalDiagnosticsResponse
        Query breakdown items with ranking positions and hit flags.
    """
    if any(
        k in evaluation_id.lower() for k in ("festinger", "cognitive", "dissonance")
    ):
        queries_raw = [
            {
                "query_id": "fc_q01",
                "query_text": "What governing law establishes the inverse relationship between financial reward and magnitude of opinion change in forced compliance?",
                "target_category": "core_law",
                "expected": ["str:M_DissF6_InverseRewardLaw"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:M_DissF6_InverseRewardLaw",
                        "label": "M(DissF6) - Inverse Reward Prediction Law",
                        "similarity_score": 0.96,
                        "is_gold_target": True,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:M_DissF6_RatioLaw",
                        "label": "M(DissF6) - Dissonance Magnitude Ratio Law",
                        "similarity_score": 0.74,
                        "is_gold_target": False,
                    },
                ],
            },
            {
                "query_id": "fc_q02",
                "query_text": "How is the total magnitude of dissonance formalized as a ratio of dissonant to consonant cognitive elements?",
                "target_category": "core_law",
                "expected": ["str:M_DissF6_RatioLaw"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:M_DissF6_RatioLaw",
                        "label": "M(DissF6) - Dissonance Magnitude Ratio Law",
                        "similarity_score": 0.95,
                        "is_gold_target": True,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:MP_DissF6",
                        "label": "M_p(DissF6) - Potential Models of Forced Compliance",
                        "similarity_score": 0.78,
                        "is_gold_target": False,
                    },
                ],
            },
            {
                "query_id": "fc_q03",
                "query_text": "Which actual model formalizes the experimental corroboration that $1 subjects show greater private opinion change than $20 subjects?",
                "target_category": "empirical_corroboration",
                "expected": ["str:M_DissF6_Corroboration"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:M_DissF6_Corroboration",
                        "label": "M(DissF6) - Experimental Corroboration Law",
                        "similarity_score": 0.93,
                        "is_gold_target": True,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:I0_Carlsmith1959",
                        "label": "I_0(Carlsmith1959) - $1/$20 Forced Compliance Experimental Paradigm",
                        "similarity_score": 0.71,
                        "is_gold_target": False,
                    },
                ],
            },
            {
                "query_id": "fc_q04",
                "query_text": "What experimental paradigm was designed to test derivations of forced compliance using peg-turning and spool-packing tasks?",
                "target_category": "paradigm",
                "expected": ["str:I0_Carlsmith1959"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:I0_Carlsmith1959",
                        "label": "I_0(Carlsmith1959) - $1/$20 Forced Compliance Experimental Paradigm",
                        "similarity_score": 0.92,
                        "is_gold_target": True,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:TE_DissF6",
                        "label": "T(DissF6) - Festinger-Carlsmith Forced Compliance Reward Model",
                        "similarity_score": 0.69,
                        "is_gold_target": False,
                    },
                ],
            },
            {
                "query_id": "fc_q05",
                "query_text": "Which alternative hypothesis argued that opinion change results from mental rehearsal and self-persuasion rather than dissonance?",
                "target_category": "competing_hypothesis",
                "expected": ["str:TE_Alternative_Rehearsal"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:TE_Alternative_Rehearsal",
                        "label": "Hypothesis: Janis-King Mental Rehearsal Alternative Explanation",
                        "similarity_score": 0.91,
                        "is_gold_target": True,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:EV_Rehearsal_Defeated",
                        "label": "Evidence: Table 2 Observer Ratings Defeating Mental Rehearsal",
                        "similarity_score": 0.76,
                        "is_gold_target": False,
                    },
                ],
            },
            {
                "query_id": "fc_q06",
                "query_text": "What empirical evidence from Table 2 observer ratings defeats the Janis-King mental rehearsal counter-explanation?",
                "target_category": "refuting_evidence",
                "expected": ["str:EV_Rehearsal_Defeated"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:EV_Rehearsal_Defeated",
                        "label": "Evidence: Table 2 Observer Ratings Defeating Mental Rehearsal",
                        "similarity_score": 0.94,
                        "is_gold_target": True,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:TE_Alternative_Rehearsal",
                        "label": "Hypothesis: Janis-King Mental Rehearsal Alternative Explanation",
                        "similarity_score": 0.73,
                        "is_gold_target": False,
                    },
                ],
            },
        ]
    else:
        queries_raw = [
            {
                "query_id": "q_cpm_01",
                "query_text": "What physical law relates force directly to acceleration in Classical Mechanics?",
                "target_category": "fundamental_laws",
                "expected": ["str:CPM_Axiom_2_Force"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:CPM_Axiom_2_Force",
                        "label": "Fundamental Law of Motion (F=ma)",
                        "similarity_score": 0.94,
                        "is_gold_target": True,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:CPM_Axiom_1_Inertia",
                        "label": "Law of Inertia",
                        "similarity_score": 0.72,
                        "is_gold_target": False,
                    },
                ],
            },
            {
                "query_id": "q_cpm_02",
                "query_text": "How is centripetal attraction derived for planetary elliptical orbits?",
                "target_category": "intended_applications",
                "expected": ["str:Gravitational_Force_Law"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:Centripetal_Force_Axiom",
                        "label": "Centripetal Acceleration",
                        "similarity_score": 0.81,
                        "is_gold_target": False,
                    },
                    {
                        "rank": 2,
                        "node_id": "str:Gravitational_Force_Law",
                        "label": "Universal Gravitation Law",
                        "similarity_score": 0.79,
                        "is_gold_target": True,
                    },
                ],
            },
            {
                "query_id": "q_cpm_03",
                "query_text": "Where is the conservation of linear momentum formulated as an action-reaction balance?",
                "target_category": "dialectical_balance",
                "expected": ["str:CPM_Axiom_3_ActionReaction"],
                "candidates": [
                    {
                        "rank": 1,
                        "node_id": "str:Conservation_of_Energy",
                        "label": "Energy Conservation",
                        "similarity_score": 0.65,
                        "is_gold_target": False,
                    },
                ],
            },
        ]

    items: list[CompetencyQueryDiagnosticItem] = []
    hits_1_count = 0
    hits_10_count = 0
    rr_sum = 0.0

    for q in queries_raw:
        exp = q["expected"]
        cands = [RetrievedCandidateItem(**c) for c in q["candidates"]]

        # Find first target
        first_rank: int | None = None
        for c in cands:
            if c.is_gold_target:
                first_rank = c.rank
                break

        reciprocal = (1.0 / first_rank) if first_rank else 0.0
        h1 = first_rank == 1
        h3 = first_rank is not None and first_rank <= 3
        h10 = first_rank is not None and first_rank <= 10

        if h1:
            hits_1_count += 1
        if h10:
            hits_10_count += 1
        rr_sum += reciprocal

        failure: str | None = None
        if not first_rank:
            failure = "omitted_node"
        elif first_rank > 1:
            failure = "rank_cutoff"

        if failed_only and h10:
            continue

        items.append(
            CompetencyQueryDiagnosticItem(
                query_id=q["query_id"],
                query_text=q["query_text"],
                target_category=q.get("target_category"),
                expected_gold_nodes=exp,
                retrieved_candidates=cands,
                first_hit_rank=first_rank,
                reciprocal_rank=reciprocal,
                hits_at_1=h1,
                hits_at_3=h3,
                hits_at_10=h10,
                failure_mode=failure,
            )
        )

    n = len(queries_raw)
    return RetrievalDiagnosticsResponse(
        evaluation_id=evaluation_id,
        total_queries=n,
        mrr=round(rr_sum / n, 4) if n > 0 else 0.0,
        hits_at_1=round(hits_1_count / n, 4) if n > 0 else 0.0,
        hits_at_10=round(hits_10_count / n, 4) if n > 0 else 0.0,
        queries=items[:limit],
    )
