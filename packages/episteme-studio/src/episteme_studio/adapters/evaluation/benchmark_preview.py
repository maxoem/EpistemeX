"""Preview local benchmark resources."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from episteme_contracts.benchmarks import stnb_anchor

from episteme_studio.adapters.evaluation.benchmark_formats import (
    competency_queries,
    graph_qa_reference,
    parse_benchmark,
    scierc_documents,
    stnb_rows,
)
from episteme_studio.domain.evaluation import (
    BenchmarkDescriptor,
    BenchmarkPreviewRecord,
    BenchmarkPreviewResponse,
)


def get_benchmark_preview(
    benchmarks: list[BenchmarkDescriptor], benchmark_id: str, limit: int = 50
) -> BenchmarkPreviewResponse:
    """Return bounded previews with counts from the underlying resource."""
    target = next((entry for entry in benchmarks if entry.id == benchmark_id), None)
    if target is None:
        raise ValueError(f"Benchmark '{benchmark_id}' not found.")

    records: list[BenchmarkPreviewRecord] = []
    count = 0
    limit = max(0, limit)
    resource = target.splits.get(
        "queries" if target.task_type == "retrieval" else "gold"
    )
    fmt = resource.format if resource else ""
    if resource:
        try:
            data = parse_benchmark(Path(resource.path).read_text(encoding="utf-8"))
            records, count = _preview_records(target.task_type, data, limit)
        except (OSError, TypeError, ValueError, yaml.YAMLError) as error:
            raise ValueError(
                f"Benchmark '{benchmark_id}' cannot be previewed: {error}"
            ) from error
    return BenchmarkPreviewResponse(
        benchmark_id=benchmark_id,
        total_records=count,
        columns=[
            "record_id",
            "type",
            "class_or_category",
            "label_or_text",
            "source_doc",
            "page",
            "extra",
        ],
        records=records,
        format=fmt,
    )


def _preview_records(
    task_type: str, data: Any, limit: int
) -> tuple[list[BenchmarkPreviewRecord], int]:
    """Project dataset rows using the task's source fields."""
    if task_type == "retrieval":
        queries = competency_queries(data)
        return [
            BenchmarkPreviewRecord(
                record_id=query.id,
                type="query",
                class_or_category=query.category,
                label_or_text=query.query,
                source_doc=query.source_doc,
                extra={"target_nodes": query.gold_target_ids},
            )
            for query in queries[:limit]
        ], len(queries)
    if task_type == "graph_qa":
        reference = graph_qa_reference(data)
        return [
            BenchmarkPreviewRecord(
                record_id=item.query_id,
                type="query",
                class_or_category=reference.corpus_regime,
                label_or_text=item.query,
                source_doc=item.document_id,
                extra=item.model_dump(
                    mode="json", exclude={"query_id", "query", "document_id"}
                ),
            )
            for item in reference.items[:limit]
        ], len(reference.items)
    if task_type == "extraction":
        docs = scierc_documents(data)
        return [
            BenchmarkPreviewRecord(
                record_id=doc.doc_key,
                type="document",
                class_or_category="SciERC",
                label_or_text=" ".join(
                    " ".join(sentence) for sentence in doc.sentences
                ),
                source_doc=doc.doc_key,
                extra=doc.model_dump(mode="json", exclude={"doc_key", "sentences"}),
            )
            for doc in docs[:limit]
        ], len(docs)

    rows = stnb_rows(data)
    return [_stnb_record(item, index) for index, item in enumerate(rows[:limit])], len(
        rows
    )


def _stnb_record(item: dict[str, Any], index: int) -> BenchmarkPreviewRecord:
    """Project an STNB JSON-LD record or an explicit Studio relation row."""
    identifier = str(item.get("@id") or item.get("id") or f"rec_{index}")
    is_relation = "source" in item and "target" in item
    fallback_label = (
        f"{item['source']} -> {item['target']}" if is_relation else identifier
    )
    category = (
        item.get("predicate") or item.get("relation") or "specializes"
        if is_relation
        else item.get("@type") or item.get("class_name") or item.get("type") or "Node"
    )
    provenance = item.get("provenance") or {}
    anchor = stnb_anchor(item) or {}
    return BenchmarkPreviewRecord(
        record_id=identifier,
        type="relation" if is_relation else "atom",
        class_or_category=str(category),
        label_or_text=str(
            item.get("rdfs:label") or item.get("label") or fallback_label
        ),
        source_doc=anchor.get("sourceDocId") or provenance.get("doc_id"),
        page=anchor.get("page") or provenance.get("page"),
        bbox=anchor.get("bbox") or provenance.get("bbox"),
        extra={
            key: value
            for key, value in item.items()
            if key not in {"@id", "id", "rdfs:label", "label", "provenance", "@type"}
        },
    )
