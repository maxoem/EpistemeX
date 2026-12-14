"""Validate local benchmark datasets."""

from __future__ import annotations

from typing import Any

import networkx as nx
import yaml
from episteme_contracts.benchmarks import iter_stnb_edges

from episteme_studio.adapters.evaluation.benchmark_arguments import (
    argument_format,
    inspect_abstrct,
    inspect_grapat,
)
from episteme_studio.adapters.evaluation.benchmark_formats import (
    PAIRED_BENCHMARKS,
    benchmark_format,
    competency_queries,
    graph_qa_reference,
    parse_benchmark,
    scierc_documents,
    stnb_rows,
)
from episteme_studio.adapters.evaluation.benchmark_kg import inspect_kg_split
from episteme_studio.adapters.evaluation.benchmark_scifact import inspect_scifact
from episteme_studio.domain.evaluation import (
    BenchmarkValidationIssue,
    BenchmarkValidationResult,
)


def validate_benchmark(
    raw_content: str, companion_content: str | None = None
) -> BenchmarkValidationResult:
    """Validate local benchmark structure using the recognized source format."""
    kind = argument_format(raw_content)
    data = None
    if kind is None:
        try:
            data = parse_benchmark(raw_content)
        except yaml.YAMLError as error:
            return _invalid("SYNTAX_ERROR", str(error))
        kind = benchmark_format(data)
    if companion_content is not None and kind not in PAIRED_BENCHMARKS:
        return _invalid(
            "UNSUPPORTED_FORMAT",
            "Companion content requires a format with a separate declared resource.",
        )
    try:
        match kind:
            case "redocred" | "text2kgbench":
                _, _, entities, triples = inspect_kg_split(
                    kind, raw_content, companion_content
                )
                return BenchmarkValidationResult(
                    is_valid=True,
                    total_entities=entities,
                    total_triples=triples,
                )
            case "arg_microtexts" | "abstrct":
                if kind == "arg_microtexts":
                    _, atoms, relations = inspect_grapat(raw_content)
                else:
                    _, atoms, relations = inspect_abstrct(
                        raw_content, companion_content
                    )
                return BenchmarkValidationResult(
                    is_valid=True, total_entities=atoms, total_triples=relations
                )
            case "scifact":
                inspect_scifact(raw_content, companion_content)
            case "stnb":
                return _validate_stnb(stnb_rows(data))
            case "scierc":
                docs = scierc_documents(data)
                return BenchmarkValidationResult(
                    is_valid=True,
                    total_entities=sum(len(group) for doc in docs for group in doc.ner),
                    total_triples=sum(
                        len(group) for doc in docs for group in doc.relations
                    ),
                )
            case "graph_qa":
                graph_qa_reference(data)
            case "retrieval":
                competency_queries(data)
            case _:
                return _invalid(
                    "UNSUPPORTED_FORMAT", "Unrecognized benchmark dataset format."
                )
    except (ValueError, TypeError) as error:
        return _invalid("INVALID_RECORDS", str(error))
    return BenchmarkValidationResult(is_valid=True)


def _invalid(rule: str, message: str) -> BenchmarkValidationResult:
    """Return a structured validation error."""
    return BenchmarkValidationResult(
        is_valid=False, issues=[BenchmarkValidationIssue(rule_id=rule, message=message)]
    )


def _validate_stnb(rows: list[dict[str, Any]]) -> BenchmarkValidationResult:
    """Check record identifiers and the specialization poset of an STNB graph."""
    if not rows:
        return _invalid("EMPTY_GRAPH", "Benchmark contains no graph items.")

    issues: list[BenchmarkValidationIssue] = []
    seen: set[str] = set()
    nodes: set[str] = set()
    edges: set[tuple[str, str, str]] = set()
    for index, item in enumerate(rows):
        item_id = item.get("@id") or item.get("id")
        if not isinstance(item_id, str) or not item_id.strip():
            issues.append(
                BenchmarkValidationIssue(
                    rule_id="MISSING_ID",
                    message="Expected a graph identifier.",
                    location=str(index),
                )
            )
            continue
        if item_id in seen:
            issues.append(
                BenchmarkValidationIssue(
                    rule_id="DUPLICATE_ID",
                    message=f"Duplicate identifier {item_id!r}.",
                    location=item_id,
                )
            )
        seen.add(item_id)
        if "source" in item or "target" in item:
            source, target = item.get("source"), item.get("target")
            if (
                not isinstance(source, str)
                or not source
                or not isinstance(target, str)
                or not target
            ):
                issues.append(
                    BenchmarkValidationIssue(
                        rule_id="INVALID_ENDPOINT",
                        message="Expected source and target identifiers.",
                        location=item_id,
                    )
                )
                continue
            predicate = str(
                item.get("relation") or item.get("predicate") or "SPECIALIZES"
            )
            relation = predicate.upper()
            if relation == "SPECIALIZES_TO":
                relation = "SPECIALIZES"
            edges.add((source, target, relation))
        else:
            nodes.add(item_id)
            edges.update(
                (source, target, kind)
                for source, target, kind, _ in iter_stnb_edges(item)
            )

    for identifier in sorted(
        {endpoint for source, target, _ in edges for endpoint in (source, target)}
        - nodes
    ):
        severity = "warning" if any("source" in row for row in rows) else "error"
        issues.append(
            BenchmarkValidationIssue(
                severity=severity,
                rule_id="UNRESOLVED_ENDPOINT",
                message=f"Relation references undeclared node {identifier!r}.",
                location=identifier,
            )
        )

    dag = nx.DiGraph(
        (source, target)
        for source, target, kind in sorted(edges)
        if kind == "SPECIALIZES"
    )
    roots = [node for node, degree in dag.in_degree() if degree == 0]
    is_acyclic = nx.is_directed_acyclic_graph(dag)
    if not is_acyclic:
        cycle = nx.find_cycle(dag)
        issues.append(
            BenchmarkValidationIssue(
                rule_id="DAG_CYCLE_DETECTED",
                message="Specialization cycle: "
                + " -> ".join([source for source, _ in cycle] + [cycle[-1][1]]),
            )
        )
    return BenchmarkValidationResult(
        is_valid=all(issue.severity != "error" for issue in issues),
        total_entities=len(nodes),
        total_triples=len(edges),
        is_dag=is_acyclic,
        root_element=roots[0] if len(roots) == 1 else None,
        issues=issues,
    )
