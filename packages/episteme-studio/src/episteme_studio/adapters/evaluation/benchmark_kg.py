"""Inspect the Re-DocRED and Text2KGBench gold and companion formats."""

from __future__ import annotations

import json
from typing import Annotated, Any

from episteme_contracts.kg_benchmark_formats import (
    read_text2kgbench_rows,
    redocred_document_identity,
    text2kgbench_ontology_label,
    text2kgbench_text,
    text2kgbench_triple_fields,
)
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, model_validator

from episteme_studio.adapters.evaluation.benchmark_formats import Index, NonBlank
from episteme_studio.domain.evaluation import BenchmarkPreviewRecord


class ReDocREDMention(BaseModel):
    """A mention with a sentence index and half-open token offsets."""

    name: NonBlank
    type: NonBlank
    sent_id: Index
    pos: tuple[Index, Index]


class ReDocREDRelation(BaseModel):
    """A relation between vertexSet clusters with optional evidence sentences."""

    h: Index
    t: Index
    r: NonBlank
    evidence: list[Index] = Field(default_factory=list)


class ReDocREDDocument(BaseModel):
    """A tokenized document, its coreference clusters, and relation labels."""

    title: NonBlank | None = None
    sents: list[Annotated[list[NonBlank], Field(min_length=1)]] = Field(min_length=1)
    vertexSet: list[Annotated[list[ReDocREDMention], Field(min_length=1)]]
    labels: list[ReDocREDRelation] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_references(self) -> ReDocREDDocument:
        """Verify sentence offsets, relation endpoints, and evidence references."""
        for cluster_idx, cluster in enumerate(self.vertexSet):
            for mention_idx, mention in enumerate(cluster):
                location = f"vertexSet[{cluster_idx}][{mention_idx}]"
                if mention.sent_id >= len(self.sents):
                    raise ValueError(
                        f"{location}.sent_id references a missing sentence."
                    )
                start, end = mention.pos
                if not start < end <= len(self.sents[mention.sent_id]):
                    raise ValueError(
                        f"{location}.pos must be a nonempty token span in sentence "
                        f"{mention.sent_id} with an exclusive end."
                    )
        for label_idx, label in enumerate(self.labels):
            if max(label.h, label.t) >= len(self.vertexSet):
                raise ValueError(
                    f"labels[{label_idx}].h/t must reference vertexSet clusters."
                )
            if any(sent_id >= len(self.sents) for sent_id in label.evidence):
                raise ValueError(
                    f"labels[{label_idx}].evidence references a missing sentence."
                )
        return self

    def preview(self, index: int, relations: dict[str, str]) -> BenchmarkPreviewRecord:
        """Project the document and source annotation references for inspection."""
        doc_id, title = redocred_document_identity(index, self.title)
        extra = self.model_dump(mode="json", exclude={"title", "sents"})
        extra["title"] = title
        extra["sents"] = self.sents
        extra["relation_names"] = {
            label.r: relations.get(label.r, label.r) for label in self.labels
        }
        return BenchmarkPreviewRecord(
            record_id=doc_id,
            type="document",
            class_or_category="Re-DocRED",
            label_or_text=" ".join(
                token for sentence in self.sents for token in sentence
            ),
            source_doc=doc_id,
            extra=extra,
        )


class Text2KGBenchRecord(BaseModel):
    """A source sentence and normalized subject-predicate-object triples."""

    id: NonBlank | Annotated[int, Field(strict=True)] | None = None
    text: NonBlank
    triples: list[tuple[NonBlank, NonBlank, NonBlank]]

    @model_validator(mode="before")
    @classmethod
    def _read_source_fields(cls, data: Any) -> Any:
        """Accept the sentence aliases and triple encodings used by Suite 15."""
        if not isinstance(data, dict):
            return data
        triples = data.get("triples")
        return {
            "id": data.get("id"),
            "text": text2kgbench_text(data),
            "triples": [text2kgbench_triple_fields(entry) for entry in triples]
            if isinstance(triples, list)
            else triples,
        }

    @property
    def entity_count(self) -> int:
        """Count distinct entity surfaces within the record."""
        return len({surface for sub, _, obj in self.triples for surface in (sub, obj)})

    def preview(self, record_id: str) -> BenchmarkPreviewRecord:
        """Project the sentence and its gold triples for inspection."""
        return BenchmarkPreviewRecord(
            record_id=record_id,
            type="sentence",
            class_or_category="Text2KGBench",
            label_or_text=self.text,
            source_doc=record_id,
            extra={"triples": self.triples},
        )


_REDOCRED_ROWS = TypeAdapter(list[ReDocREDDocument])
_TEXT2KGBENCH_ROWS = TypeAdapter(list[Text2KGBenchRecord])
_RELATION_NAMES = TypeAdapter(dict[NonBlank, NonBlank])


def _ontology_relations(raw: str) -> set[str]:
    """Check both ontology lists and return declared predicate labels and IDs."""
    try:
        ontology = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid ontology companion JSON: {error}") from error
    if not isinstance(ontology, dict):
        raise TypeError(
            "Expected an ontology object with concepts and relations lists."
        )
    predicates: set[str] = set()
    for field, key in (("concepts", "qid"), ("relations", "pid")):
        entries = ontology.get(field)
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"ontology.{field} must be a nonempty list.")
        for index, item in enumerate(entries):
            label = (
                item.get("label") or item.get(key) if isinstance(item, dict) else item
            )
            if not isinstance(label, str) or not label.strip():
                raise ValueError(
                    f"ontology.{field}[{index}] needs a nonblank label or {key}."
                )
            if field == "relations":
                predicates.add(text2kgbench_ontology_label(item, key))
                if isinstance(item, dict) and isinstance(item.get(key), str):
                    predicates.add(item[key].strip())
    return predicates


def inspect_kg_split(
    dataset_type: str,
    content: str,
    companion_content: str | None = None,
    *,
    preview_limit: int = 0,
) -> tuple[list[BenchmarkPreviewRecord], int, int, int]:
    """Validate a split and return its bounded preview and record/entity/triple counts."""
    try:
        if dataset_type == "redocred":
            return _inspect_redocred(content, companion_content, preview_limit)
        return _inspect_text2kgbench(content, companion_content, preview_limit)
    except ValidationError as error:
        raise ValueError(_describe_errors(error)) from error


def _describe_errors(error: ValidationError) -> str:
    """Report the first actionable field error without echoing source input."""
    issue = error.errors(include_url=False, include_context=False, include_input=False)[
        0
    ]
    field = ".".join(map(str, issue["loc"]))
    return f"{field}: {issue['msg']}" if field else issue["msg"]


def _inspect_redocred(
    content: str, companion_content: str | None, limit: int
) -> tuple[list[BenchmarkPreviewRecord], int, int, int]:
    """Check the split and resolve relation IDs against the supplied rel_info."""
    docs = _REDOCRED_ROWS.validate_json(content)
    if not docs:
        raise ValueError("The benchmark contains no records.")
    relations = None
    if companion_content is not None:
        try:
            relations = _RELATION_NAMES.validate_json(companion_content)
        except ValidationError as error:
            raise ValueError(
                f"Invalid rel_info companion: {_describe_errors(error)}"
            ) from error
        for index, doc in enumerate(docs):
            for label_idx, label in enumerate(doc.labels):
                if label.r not in relations:
                    raise ValueError(
                        f"Record {index} labels[{label_idx}].r uses {label.r!r}, "
                        "missing from rel_info."
                    )
    return (
        [doc.preview(index, relations or {}) for index, doc in enumerate(docs[:limit])],
        len(docs),
        sum(len(doc.vertexSet) for doc in docs),
        sum(len(doc.labels) for doc in docs),
    )


def _inspect_text2kgbench(
    content: str, companion_content: str | None, limit: int
) -> tuple[list[BenchmarkPreviewRecord], int, int, int]:
    """Check the split and, when supplied, its ontology predicate references."""
    rows = _TEXT2KGBENCH_ROWS.validate_python(read_text2kgbench_rows(content))
    if not rows:
        raise ValueError("The benchmark contains no records.")
    predicates = (
        _ontology_relations(companion_content)
        if companion_content is not None
        else None
    )
    ids: set[str] = set()
    records: list[BenchmarkPreviewRecord] = []
    for index, row in enumerate(rows):
        record_id = str(row.id or f"text2kgbench_item_{index}")
        if record_id in ids:
            raise ValueError(f"Record {index} has duplicate id {record_id!r}.")
        ids.add(record_id)
        if predicates is not None:
            for triple_idx, (_, predicate, _) in enumerate(row.triples):
                if predicate not in predicates:
                    raise ValueError(
                        f"Record {index} triples[{triple_idx}] uses predicate {predicate!r}, "
                        "missing from ontology.relations."
                    )
        if index < limit:
            records.append(row.preview(record_id))
    return (
        records,
        len(rows),
        sum(row.entity_count for row in rows),
        sum(len(row.triples) for row in rows),
    )
