"""Project the existing retrieval diagnostics."""

from __future__ import annotations

import json

from episteme_contracts.domain import SearchResult
from episteme_contracts.evaluation import EvaluationDomain, EvaluationReport
from epistemetrics.retrieval import hit_rate_at
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from episteme_studio.domain.evaluation import (
    CompetencyQueryDiagnosticItem,
    RetrievalDiagnosticsResponse,
    RetrievedCandidateItem,
)
from episteme_studio.fixtures import get_fixture_reports_dir


class _SavedCandidate(SearchResult):
    """A persisted search result with its evaluated relevance."""

    is_relevant: bool


class _SavedQuery(BaseModel):
    """The query metadata emitted by Suite 15's retrieval evaluator."""

    query_id: str
    rr: float = Field(ge=0.0, le=1.0)
    query_text: str = ""
    gold_target_ids: list[str] = Field(default_factory=list)
    candidates: list[_SavedCandidate] = Field(default_factory=list)
    first_hit_rank: int | None = Field(default=None, ge=1)

    def to_diagnostic(self) -> CompetencyQueryDiagnosticItem:
        """Convert persisted query metadata to the Studio diagnostic view."""
        rank = self.first_hit_rank
        if "first_hit_rank" not in self.model_fields_set and self.rr > 0:
            rank = round(1 / self.rr)
        return CompetencyQueryDiagnosticItem(
            query_id=self.query_id,
            query_text=self.query_text,
            expected_gold_nodes=self.gold_target_ids,
            retrieved_candidates=[
                RetrievedCandidateItem(
                    rank=index,
                    node_id=candidate.node_id,
                    label=candidate.node_name,
                    class_name=candidate.node_label,
                    similarity_score=candidate.score,
                    is_gold_target=candidate.is_relevant,
                )
                for index, candidate in enumerate(self.candidates, 1)
            ],
            first_hit_rank=rank,
            reciprocal_rank=self.rr,
            hits_at_1=rank == 1,
            hits_at_3=rank is not None and rank <= 3,
            hits_at_10=rank is not None and rank <= 10,
        )


_SAVED_QUERIES = TypeAdapter(list[_SavedQuery])


def project_saved_retrieval(
    evaluation_id: str,
    report: EvaluationReport,
    failed_only: bool,
    limit: int,
) -> RetrievalDiagnosticsResponse | None:
    """Project saved competency-query diagnostics without rerunning the scorer."""
    for result in report.slices:
        rows = result.metadata.get("per_query")
        if result.domain != EvaluationDomain.EXTRINSIC_RETRIEVAL or rows is None:
            continue
        metrics = {metric.name: metric.value for metric in result.metrics}
        if "mrr" not in metrics:
            continue
        try:
            queries = [
                row.to_diagnostic() for row in _SAVED_QUERIES.validate_python(rows)
            ]
        except ValidationError:
            continue
        ranks = [query.first_hit_rank for query in queries]
        # Earlier slices and runs at a shorter cutoff may omit the display metrics.
        for cutoff in (1, 10):
            metric_name = f"hit_rate_at_{cutoff}"
            if metric_name not in metrics:
                metrics[metric_name] = hit_rate_at(ranks, cutoff)
        return RetrievalDiagnosticsResponse(
            evaluation_id=evaluation_id,
            total_queries=len(queries),
            mrr=metrics["mrr"],
            hits_at_1=metrics["hit_rate_at_1"],
            hits_at_10=metrics["hit_rate_at_10"],
            queries=[
                query for query in queries if not failed_only or not query.hits_at_10
            ][:limit],
        )
    return None


def get_retrieval_diagnostics(
    evaluation_id: str,
    failed_only: bool = False,
    limit: int = 100,
) -> RetrievalDiagnosticsResponse:
    """Read the bundled retrieval example used by summary-only reports.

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
    path = get_fixture_reports_dir() / "retrieval_demo.json"
    fixtures = json.loads(path.read_bytes())
    scenario = (
        "festinger"
        if any(
            k in evaluation_id.lower() for k in ("festinger", "cognitive", "dissonance")
        )
        else "cpm"
    )
    fixture = fixtures[scenario]
    return RetrievalDiagnosticsResponse.model_validate(
        {
            **fixture,
            "evaluation_id": evaluation_id,
            "queries": [
                query
                for query in fixture["queries"]
                if not failed_only or not query["hits_at_10"]
            ][:limit],
        }
    )
