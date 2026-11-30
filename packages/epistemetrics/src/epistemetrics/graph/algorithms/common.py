"""
Shared utility functions for graph algorithm implementations.
"""

from __future__ import annotations

from typing import Any

import networkx as nx


def extract_nx_graph(graph: Any) -> nx.Graph:
    """Extract or unwrap an underlying NetworkX graph from domain containers.

    Parameters
    ----------
    graph : Any
        Graph instance, domain TheoryGraph, or NetworkX graph object.

    Returns
    -------
    nx.Graph
        Underlying NetworkX Graph, DiGraph, or MultiDiGraph.

    Raises
    ------
    TypeError
        If graph cannot be converted or unwrapped into a NetworkX graph.
    """
    if isinstance(graph, (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph)):
        return graph
    try:
        return graph.nx_graph
    except AttributeError:
        pass
    try:
        inner_graph = graph.graph
    except AttributeError:
        inner_graph = None
    if isinstance(inner_graph, (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph)):
        return inner_graph
    raise TypeError(
        f"Expected a NetworkX graph or TheoryGraph containing 'nx_graph', got {type(graph).__name__}"
    )


def resolve_gds_graph_name(
    graph: Any, default_name: str = "theory_graph_projection"
) -> str:
    """Resolve the target GDS projection name from a graph argument.

    Parameters
    ----------
    graph : Any
        Projection name string or domain graph object.
    default_name : str, optional
        Default projection name if graph has none (default: 'theory_graph_projection').

    Returns
    -------
    str
        Resolved GDS graph projection name.
    """
    if isinstance(graph, str) and graph:
        return graph
    try:
        projection_name = graph.projection_name
    except AttributeError:
        projection_name = None
    if projection_name:
        return projection_name
    try:
        name = graph.name
    except AttributeError:
        name = None
    if name:
        return name
    return default_name
