"""Preview local benchmark resources."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import yaml

from episteme_studio.domain.evaluation import (
    BenchmarkDescriptor,
    BenchmarkPreviewRecord,
    BenchmarkPreviewResponse,
)

logger = logging.getLogger(__name__)


def get_benchmark_preview(
    benchmarks: list[BenchmarkDescriptor], benchmark_id: str, limit: int = 50
) -> BenchmarkPreviewResponse:
    """Fetch tabular preview records for a benchmark in Hugging Face style.

    Parameters
    ----------
    benchmark_id : str
        Benchmark identifier.
    limit : int, default 50
        Maximum number of records to return.

    Returns
    -------
    BenchmarkPreviewResponse
        Preview dataset rows and metadata.
    """
    target = next((b for b in benchmarks if b.id == benchmark_id), None)
    if not target:
        raise ValueError(f"Benchmark '{benchmark_id}' not found.")

    records: list[BenchmarkPreviewRecord] = []
    fmt = "jsonld"

    gold_path = Path(target.gold_standard_path) if target.gold_standard_path else None
    queries_path = Path(target.queries_path) if target.queries_path else None

    if target.task_type == "retrieval" and queries_path and queries_path.is_file():
        fmt = "yaml"
        try:
            with open(queries_path, "r", encoding="utf-8") as f:
                q_data = yaml.safe_load(f) or []
            queries = q_data if isinstance(q_data, list) else q_data.get("queries", [])
            for idx, q in enumerate(queries[:limit]):
                if isinstance(q, dict):
                    records.append(
                        BenchmarkPreviewRecord(
                            record_id=str(q.get("id", f"q_{idx}")),
                            type="query",
                            class_or_category=str(q.get("category", "retrieval")),
                            label_or_text=str(q.get("text", q.get("query", ""))),
                            source_doc=str(q.get("source_doc") or ""),
                            extra={"target_nodes": q.get("target_nodes", [])},
                        )
                    )
            return BenchmarkPreviewResponse(
                benchmark_id=benchmark_id,
                total_records=len(queries),
                columns=[
                    "record_id",
                    "type",
                    "class_or_category",
                    "label_or_text",
                    "extra",
                ],
                records=records,
                format=fmt,
            )
        except Exception as e:  # noqa: BLE001 baseline
            logger.error(f"Error parsing queries for preview: {e}")

    if gold_path and gold_path.is_file():
        fmt = gold_path.suffix.lstrip(".").lower()
        try:
            with open(gold_path, "r", encoding="utf-8") as f:
                content = f.read()
                data = (
                    json.loads(content)
                    if fmt in ["jsonld", "json"]
                    else yaml.safe_load(content)
                )

            graph_items = (
                data.get("@graph", [])
                if isinstance(data, dict)
                else (data if isinstance(data, list) else [])
            )
            for idx, item in enumerate(graph_items[:limit]):
                if isinstance(item, dict):
                    item_id = str(item.get("@id") or item.get("id") or f"rec_{idx}")
                    is_rel = "source" in item and "target" in item
                    rec_type = "relation" if is_rel else "atom"
                    cls_name = str(
                        item.get("predicate")
                        if is_rel
                        else (item.get("class_name") or item.get("type") or "Node")
                    )
                    label = str(
                        item.get("label")
                        or f"{item.get('source')} -> {item.get('target')}"
                    )
                    prov = item.get("provenance") or {}
                    records.append(
                        BenchmarkPreviewRecord(
                            record_id=item_id,
                            type=rec_type,
                            class_or_category=cls_name,
                            label_or_text=label,
                            source_doc=prov.get("doc_id"),
                            page=prov.get("page"),
                            bbox=prov.get("bbox"),
                            extra={
                                k: v
                                for k, v in item.items()
                                if k
                                not in ["@id", "id", "label", "provenance", "@type"]
                            },
                        )
                    )
            return BenchmarkPreviewResponse(
                benchmark_id=benchmark_id,
                total_records=len(graph_items),
                columns=[
                    "record_id",
                    "type",
                    "class_or_category",
                    "label_or_text",
                    "source_doc",
                    "page",
                ],
                records=records,
                format=fmt,
            )
        except Exception as e:  # noqa: BLE001 baseline
            logger.error(f"Error parsing gold file for preview: {e}")

    return BenchmarkPreviewResponse(
        benchmark_id=benchmark_id,
        total_records=0,
        columns=["record_id", "type", "class_or_category", "label_or_text"],
        records=[],
        format=fmt,
    )
