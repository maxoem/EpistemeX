"""Validate local benchmark datasets."""

from __future__ import annotations

import json
import logging

import networkx as nx
import yaml

from episteme_studio.domain.evaluation import (
    BenchmarkValidationIssue,
    BenchmarkValidationResult,
)

logger = logging.getLogger(__name__)


def validate_benchmark(raw_content: str) -> BenchmarkValidationResult:
    """Pre-flight lint and validate benchmark dataset structure, uniqueness, and DAG acyclicity.

    Parameters
    ----------
    raw_content : str
        JSON-LD or YAML dataset content.

    Returns
    -------
    BenchmarkValidationResult
        Verification results with detected issues and root element conformity.
    """
    issues: list[BenchmarkValidationIssue] = []
    try:
        data = json.loads(raw_content)
    except Exception:  # noqa: BLE001 baseline
        try:
            data = yaml.safe_load(raw_content) or {}
        except Exception as e:  # noqa: BLE001 baseline
            return BenchmarkValidationResult(
                is_valid=False,
                issues=[
                    BenchmarkValidationIssue(
                        severity="error",
                        rule_id="SYNTAX_ERROR",
                        message=f"Invalid JSON/YAML: {e}",
                    )
                ],
            )

    graph_items = (
        data.get("@graph", [])
        if isinstance(data, dict)
        else (data if isinstance(data, list) else [])
    )
    if not graph_items:
        issues.append(
            BenchmarkValidationIssue(
                severity="error",
                rule_id="EMPTY_GRAPH",
                message="Benchmark contains no graph items.",
            )
        )
        return BenchmarkValidationResult(is_valid=False, issues=issues)

    # Check entity ID uniqueness and build specialization hierarchy
    seen_ids: set[str] = set()
    entities_count = 0
    triples_count = 0
    dag = nx.DiGraph()

    for idx, item in enumerate(graph_items):
        item_id = item.get("@id") or item.get("id")
        if not item_id:
            issues.append(
                BenchmarkValidationIssue(
                    severity="warning",
                    rule_id="MISSING_ID",
                    message=f"Item at index {idx} has no @id.",
                    location=str(idx),
                )
            )
            continue

        if item_id in seen_ids:
            issues.append(
                BenchmarkValidationIssue(
                    severity="error",
                    rule_id="DUPLICATE_ID",
                    message=f"Duplicate entity identifier '{item_id}'.",
                    location=item_id,
                )
            )
        seen_ids.add(item_id)

        if "source" in item and "target" in item:
            triples_count += 1
            dag.add_edge(
                item["source"],
                item["target"],
                predicate=item.get("relation", "SPECIALIZES_TO"),
            )
        else:
            entities_count += 1
            dag.add_node(item_id)

    # Check DAG acyclicity
    is_acyclic = nx.is_directed_acyclic_graph(dag)
    if not is_acyclic:
        try:
            cycle = nx.find_cycle(dag, orientation="original")
            cycle_str = " -> ".join(f"{u}" for u, v, _ in cycle)
            issues.append(
                BenchmarkValidationIssue(
                    severity="error",
                    rule_id="DAG_CYCLE_DETECTED",
                    message=f"Specialization hierarchy contains cyclic dependencies: {cycle_str}",
                )
            )
        except Exception:  # noqa: BLE001 baseline
            issues.append(
                BenchmarkValidationIssue(
                    severity="error",
                    rule_id="DAG_CYCLE_DETECTED",
                    message="Specialization hierarchy contains cycles.",
                )
            )

    # Root element detection
    roots = [n for n in dag.nodes if dag.in_degree(n) == 0]
    root_elem = roots[0] if len(roots) == 1 else None
    if len(roots) > 1:
        issues.append(
            BenchmarkValidationIssue(
                severity="warning",
                rule_id="MULTIPLE_ROOTS",
                message=f"Poset has {len(roots)} roots ({', '.join(roots[:3])}). Root conformity recommends a single T_0.",
            )
        )

    is_valid = not any(issue.severity == "error" for issue in issues)
    return BenchmarkValidationResult(
        is_valid=is_valid,
        total_entities=entities_count,
        total_triples=triples_count,
        is_dag=is_acyclic,
        root_element=root_elem,
        issues=issues,
    )
