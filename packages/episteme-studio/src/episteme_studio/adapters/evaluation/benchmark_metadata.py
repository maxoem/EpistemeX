"""Read benchmark split metadata and specialization descriptors."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import networkx as nx
import yaml
from episteme_contracts.benchmarks import SCIERC_SCHEMA, iter_stnb_edges, stnb_anchor

from episteme_studio.adapters.evaluation.benchmark_formats import (
    competency_queries,
    graph_qa_reference,
    parse_benchmark,
    scierc_documents,
    stnb_rows,
)
from episteme_studio.domain.evaluation import (
    BenchmarkDescriptor,
    BenchmarkSplitResource,
    BourbakiInvariantsSummary,
    ExtractionSpecialization,
    GraphQASpecialization,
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
            format="jsonl"
            if b.task_type == "extraction"
            else gold_path.suffix.lstrip(".").lower(),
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
        b.level = {"structuralist": 4, "graph_qa": 2}.get(b.task_type, 1)

    if b.task_type == "structuralist" and gold_path and gold_path.is_file():
        try:
            data = parse_benchmark(gold_path.read_text(encoding="utf-8"))
            graph_items = stnb_rows(data)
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
                anchor = stnb_anchor(item) or {}
                bound_doc = bound_doc or anchor.get("sourceDocId") or prov.get("doc_id")
                page = anchor.get("page") or prov.get("page")
                if isinstance(page, int):
                    bound_pages = max(bound_pages or 0, page)
                if anchor.get("bbox") or prov.get("bbox"):
                    bbox_count += 1

                for source, target, relation, label in iter_stnb_edges(item):
                    total_relations += 1
                    if relation == "SPECIALIZES":
                        dag.add_edge(source, target, predicate=label)

                if "source" in item and "target" in item:
                    total_relations += 1
                    pred = (
                        item.get("predicate") or item.get("relation") or "specializes"
                    )
                    if pred.upper() in {"SPECIALIZES", "SPECIALIZES_TO"}:
                        dag.add_edge(item["source"], item["target"], predicate=pred)
                else:
                    total_atoms += 1
                    cls_name = str(
                        item.get("@type")
                        or item.get("class_name")
                        or item.get("type")
                        or ""
                    )
                    nodes_by_id[item_id] = {
                        "id": item_id,
                        "label": item.get("rdfs:label") or item.get("label") or item_id,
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

            is_dag = nx.is_directed_acyclic_graph(dag) if len(dag.edges) > 0 else True
            roots = (
                [n for n in dag.nodes if dag.in_degree(n) == 0]
                if len(dag.nodes) > 0
                else []
            )
            depth = nx.dag_longest_path_length(dag) if is_dag and dag else 0

            poset_nodes: list[PosetPreviewNode] = []
            poset_edges: list[PosetPreviewEdge] = []
            component_labels = {
                "TheoryElement": "Mp",
                "PotentialModel": "Mp",
                "ActualModel": "M",
                "PartialPotentialModel": "Mpp",
                "Constraint": "C",
                "Paradigm": "I",
            }
            poset_ids = list(dag)[:8]
            visible_ids = set(poset_ids)
            for node_id in poset_ids:
                if node_id not in nodes_by_id:
                    continue
                node = nodes_by_id[node_id]
                kind = node["class_name"]
                poset_nodes.append(
                    PosetPreviewNode(
                        id=node_id,
                        label=node["label"],
                        class_name=component_labels.get(kind, kind),
                        level=0 if node_id in roots else 1,
                    )
                )
            for u, v, d in list(
                dag.subgraph(visible_ids & nodes_by_id.keys()).edges(data=True)
            )[:10]:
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
                    mp_count=mp_c,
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
                bound_document_id=bound_doc,
                bound_document_pages=bound_pages,
                annotated_bbox_count=bbox_count,
            )
            b.target_metrics = ["MCC", "AOR", "PFS", "GM-GBS"]
        except Exception as e:  # noqa: BLE001 baseline
            logger.warning(f"Failed to enrich structuralist benchmark {b.id}: {e}")

    if queries_path and queries_path.is_file():
        try:
            queries = competency_queries(
                parse_benchmark(queries_path.read_text(encoding="utf-8"))
            )
            b.splits["queries"].item_count = len(queries)
            b.retrieval_details = RetrievalSpecialization(
                query_count=len(queries),
                query_categories=sorted({query.category for query in queries}),
                sample_queries=[
                    {
                        "id": query.id,
                        "text": query.query,
                        "category": query.category,
                        "target_nodes": query.gold_target_ids,
                    }
                    for query in queries[:5]
                ],
            )
            if b.task_type == "retrieval":
                b.target_metrics = ["MRR", "Hits@1", "Hits@10", "nDCG@10"]
        except Exception as e:  # noqa: BLE001 baseline
            logger.warning(f"Failed to enrich retrieval queries for {b.id}: {e}")

    if b.task_type == "extraction" and gold_path and "gold" in b.splits:
        try:
            docs = scierc_documents(
                parse_benchmark(gold_path.read_text(encoding="utf-8"))
            )
            b.splits["gold"].item_count = len(docs)
            b.extraction_details = ExtractionSpecialization(
                entity_types=SCIERC_SCHEMA.node_types,
                relation_types=SCIERC_SCHEMA.relation_types,
                document_count=len(docs),
                sentence_count=sum(len(doc.sentences) for doc in docs),
            )
            b.target_metrics = ["GM-GBS", "F1", "Precision", "Recall"]
        except (OSError, TypeError, ValueError, yaml.YAMLError) as error:
            logger.warning("Failed to enrich SciERC benchmark %s: %s", b.id, error)

    if (
        (b.task_type == "graph_qa" or b.dataset_type == "graph_qa")
        and gold_path
        and "gold" in b.splits
    ):
        try:
            reference = graph_qa_reference(
                parse_benchmark(gold_path.read_text(encoding="utf-8"))
            )
            b.splits["gold"].item_count = len(reference.items)
            mask = reference.canonical_closed_book_mask
            b.graph_qa_details = GraphQASpecialization(
                dataset_id=reference.dataset_id,
                corpus_regime=reference.corpus_regime,
                upper_bound_kind=reference.upper_bound_kind,
                has_canonical_closed_book_mask=mask is not None,
                canonical_closed_book_mask_size=len(mask) if mask is not None else 0,
                canonical_mask_reader_fingerprint=reference.canonical_mask_reader_fingerprint,
                item_count=len(reference.items),
            )
            if not b.target_metrics:
                b.target_metrics = ["EM", "F1", "Support F1"]
        except (OSError, TypeError, ValueError, yaml.YAMLError) as error:
            logger.warning("Failed to enrich Graph-QA benchmark %s: %s", b.id, error)

    return b
