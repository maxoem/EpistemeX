"""Read benchmark split metadata and specialization descriptors."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import networkx as nx
import yaml

from episteme_studio.domain.evaluation import (
    BenchmarkDescriptor,
    BenchmarkSplitResource,
    BourbakiInvariantsSummary,
    ExtractionSpecialization,
    PosetPreviewEdge,
    PosetPreviewGraph,
    PosetPreviewNode,
    RetrievalSpecialization,
    StructuralistSpecialization,
)

logger = logging.getLogger(__name__)


def enrich_benchmark_descriptor(b: BenchmarkDescriptor) -> BenchmarkDescriptor:
    """Enrich benchmark descriptor with splits, domain metadata, and dynamic specialization payloads.

    Parameters
    ----------
    b : BenchmarkDescriptor
        Raw benchmark descriptor.

    Returns
    -------
    BenchmarkDescriptor
        Enriched benchmark descriptor with dynamic structural/retrieval stats.
    """
    splits: dict[str, BenchmarkSplitResource] = {}
    gold_path = Path(b.gold_standard_path) if b.gold_standard_path else None
    queries_path = Path(b.queries_path) if b.queries_path else None

    if gold_path and gold_path.is_file():
        stat = gold_path.stat()
        splits["gold"] = BenchmarkSplitResource(
            name="gold",
            path=str(gold_path),
            format=gold_path.suffix.lstrip(".").lower() or "jsonld",
            size_bytes=stat.st_size,
        )

    if queries_path and queries_path.is_file():
        stat = queries_path.stat()
        splits["queries"] = BenchmarkSplitResource(
            name="queries",
            path=str(queries_path),
            format=queries_path.suffix.lstrip(".").lower() or "yaml",
            size_bytes=stat.st_size,
        )

    b.splits = splits

    bid = b.id.lower()
    if "festinger" in bid or "carlsmith" in bid:
        b.domain = "Social Psychology"
        b.level = 4
        b.license = "CC-BY-4.0"
        b.citation = "Festinger, L., & Carlsmith, J. M. (1959). Cognitive consequences of forced compliance. J. Abnorm. Soc. Psychol., 58(2), 203–210."
        b.version = "v1.0-gold"
    elif "cognitive_dissonance" in bid:
        b.domain = "Cognitive Science"
        b.level = 4
        b.license = "CC-BY-4.0"
        b.citation = "Festinger, L. (1957). A Theory of Cognitive Dissonance. Stanford University Press."
        b.version = "v1.0-gold"
    elif "cpm" in bid:
        b.domain = "Classical Mechanics"
        b.level = 4
        b.license = "Open Data"
        b.citation = "Newton, I. (1687). Philosophiae Naturalis Principia Mathematica. Balzer et al. (1987)."
        b.version = "v1.0-gold"
    elif "competency" in bid:
        b.domain = "Classical Mechanics"
        b.level = 2
        b.license = "Open Data"
        b.citation = (
            "Episteme Principia Downstream Competency Retrieval Query Suite (2026)."
        )
        b.version = "v1.0-gold"
    elif "scierc" in bid:
        b.domain = "Computer Science / NLP"
        b.level = 1
        b.license = "CC-BY-4.0"
        b.citation = "Luan, Y., et al. (2018). Multi-Task Identification of Entities, Relations, and Coreference. EMNLP."
        b.version = "v1.0"
    else:
        b.domain = "General Science"
        b.level = 4 if b.task_type == "structuralist" else 1

    if b.task_type == "structuralist" and gold_path and gold_path.is_file():
        try:
            with open(gold_path, "r", encoding="utf-8") as f:
                content = f.read()
                data = (
                    json.loads(content)
                    if gold_path.suffix in [".jsonld", ".json"]
                    else yaml.safe_load(content)
                )

            graph_items = (
                data.get("@graph", [])
                if isinstance(data, dict)
                else (data if isinstance(data, list) else [])
            )
            if "gold" in b.splits:
                b.splits["gold"].item_count = len(graph_items)

            mp_c = 0
            m_c = 0
            mpp_c = 0
            c_c = 0
            i_c = 0
            total_atoms = 0
            total_relations = 0
            bound_doc = None
            bound_pages = None
            bbox_count = 0

            dag = nx.DiGraph()
            nodes_by_id: dict[str, dict[str, Any]] = {}

            for item in graph_items:
                item_id = item.get("@id") or item.get("id") or ""
                prov = item.get("provenance") or {}
                if prov.get("doc_id") and not bound_doc:
                    bound_doc = prov.get("doc_id")
                if prov.get("page") and (
                    bound_pages is None or prov.get("page") > bound_pages
                ):
                    bound_pages = prov.get("page")
                if prov.get("bbox"):
                    bbox_count += 1

                if "source" in item and "target" in item:
                    total_relations += 1
                    pred = (
                        item.get("predicate") or item.get("relation") or "specializes"
                    )
                    dag.add_edge(item["source"], item["target"], predicate=pred)
                else:
                    total_atoms += 1
                    cls_name = str(
                        item.get("class_name")
                        or item.get("type")
                        or item.get("@type")
                        or ""
                    )
                    nodes_by_id[item_id] = {
                        "id": item_id,
                        "label": item.get("label") or item_id.split(":")[-1],
                        "class_name": cls_name,
                    }
                    if cls_name in ["Mp", "PotentialModel", "TheoryCore"]:
                        mp_c += 1
                    elif cls_name in ["M", "ActualModel"]:
                        m_c += 1
                    elif cls_name in ["Mpp", "PartialPotentialModel"]:
                        mpp_c += 1
                    elif cls_name in ["C", "Constraint"]:
                        c_c += 1
                    elif cls_name in ["I", "IntendedApplication", "I0"]:
                        i_c += 1
                    else:
                        if "core" in item_id.lower() or "axiom" in item_id.lower():
                            mp_c += 1
                        elif "intended" in item_id.lower():
                            i_c += 1
                        else:
                            m_c += 1

            is_dag = nx.is_directed_acyclic_graph(dag) if len(dag.edges) > 0 else True
            roots = (
                [n for n in dag.nodes if dag.in_degree(n) == 0]
                if len(dag.nodes) > 0
                else list(nodes_by_id.keys())[:1]
            )
            depth = 0
            if is_dag and len(dag.nodes) > 0:
                try:
                    depth = nx.dag_longest_path_length(dag)
                except Exception:  # noqa: BLE001 baseline
                    depth = 1

            poset_nodes: list[PosetPreviewNode] = []
            poset_edges: list[PosetPreviewEdge] = []
            for n_id, n_data in list(nodes_by_id.items())[:8]:
                poset_nodes.append(
                    PosetPreviewNode(
                        id=n_id,
                        label=n_data["label"],
                        class_name=n_data["class_name"]
                        if n_data["class_name"] in ["Mp", "M", "Mpp", "C", "I"]
                        else "M",
                        level=0 if n_id in roots else 1,
                    )
                )
            for u, v, d in list(dag.edges(data=True))[:10]:
                poset_edges.append(
                    PosetPreviewEdge(
                        source=u,
                        target=v,
                        predicate=d.get("predicate", "specializes"),
                    )
                )

            b.structuralist_details = StructuralistSpecialization(
                formal_framework="bourbaki",
                invariants=BourbakiInvariantsSummary(
                    mp_count=mp_c or 1,
                    m_count=m_c,
                    mpp_count=mpp_c,
                    c_count=c_c,
                    i_count=i_c,
                    total_atoms=total_atoms,
                    total_relations=total_relations,
                    is_dag=is_dag,
                    root_elements=roots[:3],
                    specialization_depth=depth,
                ),
                poset_preview=PosetPreviewGraph(nodes=poset_nodes, edges=poset_edges),
                bound_document_id=bound_doc or "treatise_source.pdf",
                bound_document_pages=bound_pages or 1,
                annotated_bbox_count=bbox_count,
            )
            b.target_metrics = ["MCC", "AOR", "PFS", "GM-GBS"]
        except Exception as e:  # noqa: BLE001 baseline
            logger.warning(f"Failed to enrich structuralist benchmark {b.id}: {e}")

    if queries_path and queries_path.is_file():
        try:
            with open(queries_path, "r", encoding="utf-8") as f:
                q_data = yaml.safe_load(f) or []
            queries = q_data if isinstance(q_data, list) else q_data.get("queries", [])
            if "queries" in b.splits:
                b.splits["queries"].item_count = len(queries)

            cats = sorted(
                {q.get("category", "General") for q in queries if isinstance(q, dict)}
            )
            b.retrieval_details = RetrievalSpecialization(
                query_count=len(queries),
                query_categories=cats,
                target_metrics=["mrr", "hits@1", "hits@10", "ndcg@10"],
                sample_queries=[
                    {
                        "id": q.get("id", f"q_{idx}"),
                        "text": q.get("text", q.get("query", "")),
                        "category": q.get("category", "General"),
                        "target_nodes": q.get("target_nodes", []),
                    }
                    for idx, q in enumerate(queries[:5])
                    if isinstance(q, dict)
                ],
            )
            if b.task_type == "retrieval":
                b.target_metrics = ["MRR", "Hits@1", "Hits@10", "nDCG@10"]
        except Exception as e:  # noqa: BLE001 baseline
            logger.warning(f"Failed to enrich retrieval queries for {b.id}: {e}")

    if b.task_type == "extraction":
        b.extraction_details = ExtractionSpecialization(
            entity_types=[
                "Task",
                "Method",
                "Metric",
                "Material",
                "OtherScientificTerm",
            ],
            relation_types=[
                "USED-FOR",
                "FEATURE-OF",
                "EVALUATE-FOR",
                "COMPARE",
                "CONJUNCTION",
            ],
            document_count=500,
            sentence_count=3200,
        )
        b.target_metrics = ["GM-GBS", "F1", "Precision", "Recall"]

    return b
