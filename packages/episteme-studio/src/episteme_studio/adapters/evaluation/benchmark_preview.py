"""Preview local benchmark resources."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from episteme_contracts.benchmarks import stnb_anchor

from episteme_studio.adapters.evaluation.benchmark_arguments import (
    inspect_abstrct,
    inspect_grapat,
)
from episteme_studio.adapters.evaluation.benchmark_formats import (
    DECLARED_BENCHMARKS,
    competency_queries,
    graph_qa_reference,
    parse_benchmark,
    scierc_documents,
    stnb_rows,
)
from episteme_studio.adapters.evaluation.benchmark_kg import inspect_kg_split
from episteme_studio.adapters.evaluation.benchmark_scifact import inspect_scifact
from episteme_studio.domain.evaluation import (
    BenchmarkDescriptor,
    BenchmarkPreviewRecord,
    BenchmarkPreviewResponse,
)

_MAX_DECLARED_PREVIEW_RECORDS = 100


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
    if target.dataset_type in DECLARED_BENCHMARKS:
        try:
            records, count = _preview_declared(
                target, min(limit, _MAX_DECLARED_PREVIEW_RECORDS)
            )
        except (OSError, ValueError) as error:
            raise ValueError(
                f"Benchmark '{benchmark_id}' cannot be previewed: {error}"
            ) from error
    elif resource:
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


def _preview_declared(
    benchmark: BenchmarkDescriptor, limit: int
) -> tuple[list[BenchmarkPreviewRecord], int]:
    """Open declared gold and companion resources and dispatch by wire format."""
    kind = benchmark.dataset_type
    _, companion_name, _ = DECLARED_BENCHMARKS[kind]
    gold = benchmark.splits.get("gold")
    companion = benchmark.splits.get(companion_name) if companion_name else None
    if gold is None or (companion_name and companion is None):
        missing = [
            f"corpus.{field}_path"
            for field, resource in (
                ("gold_standard", gold),
                (companion_name, companion),
            )
            if field and resource is None
        ]
        raise ValueError(f"Declare existing local files for {', '.join(missing)}.")

    gold_path = Path(gold.path)
    content = gold_path.read_text(encoding="utf-8")
    # BRAT offsets refer to the source text's original line endings.
    companion_content = (
        Path(companion.path).read_bytes().decode("utf-8") if companion else None
    )
    match kind:
        case "arg_microtexts":
            records, atoms, relations = inspect_grapat(
                content, preview_limit=limit, source_doc=gold_path.stem
            )
            return records, atoms + relations
        case "abstrct":
            records, atoms, relations = inspect_abstrct(
                content,
                companion_content,
                preview_limit=limit,
                source_doc=gold_path.stem,
            )
            return records, atoms + relations
        case "scifact":
            return inspect_scifact(content, companion_content, preview_limit=limit)
        case _:
            records, count, _, _ = inspect_kg_split(
                kind, content, companion_content, preview_limit=limit
            )
            return records, count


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
