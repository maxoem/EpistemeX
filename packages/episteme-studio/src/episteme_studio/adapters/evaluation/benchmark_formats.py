"""Decode the benchmark formats supported by Studio's read plane."""

from __future__ import annotations

import json
from typing import Annotated, Any

import yaml
from episteme_contracts.benchmarks import SCIERC_SCHEMA
from episteme_contracts.evaluation import GraphQABenchmarkReference
from pydantic import BaseModel, Field, StringConstraints, model_validator

Index = Annotated[int, Field(strict=True, ge=0)]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Span = tuple[Index, Index]
Entity = tuple[Index, Index, NonBlank]
Relation = tuple[Index, Index, Index, Index, NonBlank]

PAIRED_BENCHMARKS = {
    "redocred": ("Re-DocRED", "rel_info", "extraction"),
    "text2kgbench": ("Text2KGBench", "ontology", "extraction"),
    "scifact": ("SciFact", "corpus", "claim_verification"),
    "abstrct": ("AbstRCT", "text", "argumentation"),
}
DECLARED_BENCHMARKS = {
    **PAIRED_BENCHMARKS,
    "arg_microtexts": ("Arg-Microtexts", None, "argumentation"),
}


class SciERCDocument(BaseModel):
    """SciERC document with spans indexed over its concatenated sentence tokens."""

    doc_key: NonBlank
    sentences: list[list[NonBlank]] = Field(min_length=1)
    ner: list[list[Entity]] = Field(default_factory=list)
    relations: list[list[Relation]] = Field(default_factory=list)
    clusters: list[list[Span]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_annotations(self) -> SciERCDocument:
        """Check the closed vocabulary, span bounds, and relation endpoints."""
        token_count = sum(map(len, self.sentences))
        if not token_count:
            raise ValueError("A SciERC document must contain tokens.")
        spans = set()
        for group in self.ner:
            for start, end, label in group:
                if start > end or end >= token_count:
                    raise ValueError(
                        f"Entity span {start, end} is outside the document."
                    )
                if label not in SCIERC_SCHEMA.node_types:
                    raise ValueError(f"Unknown SciERC entity type {label!r}.")
                spans.add((start, end))
        for group in self.relations:
            for start, end, other_start, other_end, label in group:
                if (start, end) not in spans or (other_start, other_end) not in spans:
                    raise ValueError(
                        "SciERC relation endpoints must reference entities."
                    )
                if label not in SCIERC_SCHEMA.relation_types:
                    raise ValueError(f"Unknown SciERC relation type {label!r}.")
        for cluster in self.clusters:
            if any(start > end or end >= token_count for start, end in cluster):
                raise ValueError("SciERC coreference span is outside the document.")
        return self


class CompetencyQuery(BaseModel):
    """Retrieval query as stored in the checked-in STNB YAML sidecars."""

    id: NonBlank
    query: NonBlank
    gold_target_ids: list[NonBlank] = Field(min_length=1)
    category: str = "General"
    source_doc: str | None = None


def parse_benchmark(raw: str) -> Any:
    """Decode a JSON, JSON Lines, or YAML benchmark resource."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        lines = [line for line in raw.splitlines() if line.strip()]
        if len(lines) > 1 and lines[0].lstrip().startswith("{"):
            try:
                return [json.loads(line) for line in lines]
            except json.JSONDecodeError:
                pass
        return yaml.safe_load(raw)


def benchmark_format(data: Any) -> str | None:
    """Recognize supported wire shapes without treating arbitrary rows as atoms."""
    if isinstance(data, dict):
        for key, kind in (
            ("@graph", "stnb"),
            ("items", "graph_qa"),
            ("queries", "retrieval"),
        ):
            if key in data:
                return kind
        rows = [data]
    elif isinstance(data, list):
        rows = data
    else:
        return None
    if any(
        isinstance(row, dict) and {"sentences", "doc_key"} & row.keys() for row in rows
    ):
        return "scierc"
    if any(
        isinstance(row, dict)
        and "claim" in row
        and {"evidence", "cited_doc_ids"} & row.keys()
        for row in rows
    ):
        return "scifact"
    if any(isinstance(row, dict) and "query" in row for row in rows):
        return "retrieval"
    if any(
        isinstance(row, dict) and {"@id", "source", "target"} & row.keys()
        for row in rows
    ):
        return "stnb"
    if any(
        isinstance(row, dict) and {"sents", "vertexSet"} & row.keys() for row in rows
    ):
        return "redocred"
    if any(
        isinstance(row, dict)
        and "triples" in row
        and {"sent", "text", "sentence"} & row.keys()
        for row in rows
    ):
        return "text2kgbench"
    return None


def scierc_documents(data: Any) -> list[SciERCDocument]:
    """Validate SciERC rows from a single document or a decoded split."""
    rows = data if isinstance(data, list) else [data]
    docs = [SciERCDocument.model_validate(row) for row in rows]
    _check_identifiers([doc.doc_key for doc in docs])
    return docs


def competency_queries(data: Any) -> list[CompetencyQuery]:
    """Validate STNB retrieval queries and their identifiers."""
    rows = data.get("queries") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise TypeError("Expected a list of retrieval queries.")
    queries = [CompetencyQuery.model_validate(row) for row in rows]
    _check_identifiers([query.id for query in queries])
    return queries


def graph_qa_reference(data: Any) -> GraphQABenchmarkReference:
    """Validate a normalized Suite 15 Graph-QA reference and its query IDs."""
    reference = GraphQABenchmarkReference.model_validate(data)
    _check_identifiers([item.query_id for item in reference.items])
    if any(
        not item.query.strip() or not item.gold_answer.strip()
        for item in reference.items
    ):
        raise ValueError("Graph-QA items must contain a question and reference answer.")
    mask = reference.canonical_closed_book_mask
    if mask is not None and mask.keys() - {item.query_id for item in reference.items}:
        raise ValueError("The closed-book mask references an unknown query.")
    return reference


def stnb_rows(data: Any) -> list[dict[str, Any]]:
    """Read the STNB JSON-LD graph or Studio's explicit graph-row form."""
    rows = data.get("@graph") if isinstance(data, dict) else data
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Expected a list of JSON-LD graph objects.")
    return rows


def _check_identifiers(ids: list[str]) -> None:
    """Require a nonempty set of unique record identifiers."""
    if not ids:
        raise ValueError("The benchmark contains no records.")
    if any(not value.strip() for value in ids) or len(set(ids)) != len(ids):
        raise ValueError("Record identifiers must be nonblank and unique.")
