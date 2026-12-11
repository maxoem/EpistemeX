"""Compute graph trajectories for pipeline runs and explicit snapshots."""

from __future__ import annotations

from typing import Any

import epistemetrics as em
import networkx as nx
from episteme_contracts.domain import (
    TheoryNet,
)
from epistemetrics.adapters.contracts import theory_graph_from_theory_net

from episteme_studio.adapters.evaluation.worker_targets import (
    _load_run_evaluation_target,
)
from episteme_studio.domain.evaluation import (
    DynamicsStepDetail,
    DynamicsTrajectoryRequest,
    DynamicsTrajectoryResponse,
)
from episteme_studio.ports.read import EvaluationArtifactPort


def evaluate_trajectory(
    request: DynamicsTrajectoryRequest,
    reader: EvaluationArtifactPort | None = None,
) -> DynamicsTrajectoryResponse:
    """Evaluate longitudinal diachronic theory evolution and Lakatosian degeneration.

    Parameters
    ----------
    request : DynamicsTrajectoryRequest
        Request specifying run identifiers or explicit snapshot representations.
    reader : EvaluationArtifactPort or None, optional
        Active artifact reader used when extracting snapshots from run IDs.

    Returns
    -------
    DynamicsTrajectoryResponse
        Trajectory metrics including epoch-by-epoch steps, DI progression,
        immunization indices, and pre-formatted chart data.
    """
    snapshots: list[Any] = []

    if request.snapshots:
        snapshots = list(request.snapshots)
    elif request.run_ids:
        if not reader:
            raise ValueError(
                "EvaluationArtifactPort is required when evaluating trajectory by run_ids."
            )
        for rid in request.run_ids:
            target = _load_run_evaluation_target(rid, reader)
            if isinstance(target, TheoryNet):
                snapshots.append(theory_graph_from_theory_net(target))
            elif isinstance(target, (nx.DiGraph, em.TheoryGraph)):
                snapshots.append(target)
            else:
                snapshots.append(target)

    core_ids = set(request.core_node_ids) if request.core_node_ids else None
    dyn_res = em.evaluate_diachronic_dynamics(
        snapshots,
        epsilon=request.epsilon,
        core_node_ids=core_ids,
    )

    steps = [
        DynamicsStepDetail(
            step=str(s.get("step", "")),
            delta_auxiliary=int(s.get("delta_auxiliary", 0)),
            anomalies_count=int(s.get("anomalies_count", 0)),
            delta_empirical=int(s.get("delta_empirical", 0)),
            step_degeneration_index=float(s.get("step_degeneration_index", 0.0)),
        )
        for s in dyn_res.trajectory
    ]

    chart_data = {
        "epochs": [f"T_{i}" for i in range(len(snapshots))],
        "steps": [s.step for s in steps],
        "di_series": [s.step_degeneration_index for s in steps],
        "delta_auxiliary_series": [s.delta_auxiliary for s in steps],
        "delta_empirical_series": [s.delta_empirical for s in steps],
        "anomalies_series": [s.anomalies_count for s in steps],
        "overall_degeneration_index": dyn_res.degeneration_index,
        "progressive_threshold": 1.0,
        "is_progressive": dyn_res.is_progressive,
        "core_invariant": dyn_res.core_invariant,
    }

    return DynamicsTrajectoryResponse(
        degeneration_index=dyn_res.degeneration_index,
        is_progressive=dyn_res.is_progressive,
        core_invariant=dyn_res.core_invariant,
        delta_auxiliary=dyn_res.delta_auxiliary,
        anomalies_count=dyn_res.anomalies_count,
        delta_empirical_content=dyn_res.delta_empirical_content,
        violated_invariance=dyn_res.violated_invariance,
        node_immunization_scores=dyn_res.node_immunization_scores,
        trajectory=steps,
        chart_data=chart_data,
        summary_markdown=dyn_res.to_markdown(),
    )
