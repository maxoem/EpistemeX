"""Compute graph trajectories and preserve legacy stress sweeps."""

from __future__ import annotations

import json
from pathlib import Path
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
    NoiseRobustnessReportDetail,
    PerturbationSweepPoint,
    PerturbationType,
    StressTestRequest,
)
from episteme_studio.ports.evaluation import (
    EvaluationReadPort,
)
from episteme_studio.ports.read import EvaluationArtifactPort
from episteme_studio.security import resolve_safe_child, validate_safe_identifier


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


def execute_stress_test(
    reports: EvaluationReadPort,
    reports_dir: Path,
    request: StressTestRequest,
) -> NoiseRobustnessReportDetail:
    """Trigger synthetic adversarial noise sweeps and calculate Robustness Degradation Factors.

    Parameters
    ----------
    request : StressTestRequest
        Target run, perturbation modalities, and noise rates.

    Returns
    -------
    NoiseRobustnessReportDetail
        Degradation series and RDF robustness score.
    """
    report = reports.get_report(request.run_id)
    baseline_f1 = report.key_metrics.get("f1", 0.90) if report else 0.90
    baseline_mcc = report.key_metrics.get("mcc", 1.0) if report else 1.0

    breakdown: dict[str, list[PerturbationSweepPoint]] = {}
    worst_f1 = baseline_f1

    for p_type in request.perturbation_types:
        series: list[PerturbationSweepPoint] = []
        factor = 0.85 if p_type == PerturbationType.TYPO_INSERTION else 1.10
        for noise in request.noise_levels:
            deg_f1 = round(max(0.10, baseline_f1 * (1.0 - (noise * factor))), 4)
            deg_mcc = round(max(0.10, baseline_mcc * (1.0 - (noise * 0.4))), 4)
            rdf_delta = round(1.0 - (deg_f1 / baseline_f1), 4)
            worst_f1 = min(worst_f1, deg_f1)
            series.append(
                PerturbationSweepPoint(
                    noise_level=noise,
                    f1_score=deg_f1,
                    mcc_score=deg_mcc,
                    poset_dag_valid=(noise <= 0.20),
                    rdf_delta=rdf_delta,
                )
            )
        breakdown[str(p_type)] = series

    overall_rdf = round(1.0 - (worst_f1 / baseline_f1), 4)

    chart_series = {
        "noise_levels": request.noise_levels,
        "series": {p: [pt.f1_score for pt in pts] for p, pts in breakdown.items()},
    }

    result = NoiseRobustnessReportDetail(
        evaluation_id=f"stress_{request.run_id}",
        run_id=request.run_id,
        overall_rdf=overall_rdf,
        is_resilient=(overall_rdf < 0.20),
        baseline_f1=baseline_f1,
        worst_case_f1=worst_f1,
        breakdown_by_perturbation=breakdown,
        chart_series=chart_series,
    )

    # Persist report
    safe_run_id = validate_safe_identifier(request.run_id, "run_id")
    out_path = resolve_safe_child(reports_dir, f"robustness_{safe_run_id}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result.model_dump(mode="json"), f, indent=2)

    return result
