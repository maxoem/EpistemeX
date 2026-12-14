"""Shared contracts for measured pre-Stage-1 robustness sweeps."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from episteme_contracts.evaluation import EvaluationDomain, EvaluationReport
from episteme_contracts.fingerprint import stable_fingerprint


class RDFPoint(BaseModel):
    """Direction-aware degradation and raw score delta at one intensity."""

    model_config = ConfigDict(frozen=True)

    metric_name: str
    domain: EvaluationDomain
    intensity: float
    higher_is_better: bool = True
    clean_value: float
    perturbed_value: float
    rdf: float | None = None
    raw_delta: float
    guard_reason: str | None = None


class RobustnessIntensityRun(BaseModel):
    """Evaluated end-to-end pipeline run at one perturbation intensity."""

    model_config = ConfigDict(frozen=True)

    intensity: float
    run_id: str
    source_fingerprint: str | None = None
    text_mutated: bool = False
    fingerprint_changed_from_clean: bool = False
    report: EvaluationReport
    rdf_points: tuple[RDFPoint, ...] = ()


class RobustnessSweepReport(BaseModel):
    """Complete pre-Stage-1 sweep with measured RDF and AUPC."""

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    perturbator_name: str
    perturbator_fingerprint: str
    truth_preserving: bool
    seed: int
    intensities: tuple[float, ...]
    clean_run_id: str
    clean_source_fingerprint: str | None = None
    runs: tuple[RobustnessIntensityRun, ...] = ()
    aupc_by_metric: dict[str, float] = Field(default_factory=dict)
    all_perturbed_fingerprints_distinct: bool = True


class RobustnessArtifact(BaseModel):
    """Versioned result for a completed evaluation across perturbation operators."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1]
    evaluation_id: str
    sweeps: tuple[RobustnessSweepReport, ...] = Field(min_length=1)


def robustness_artifact_filename(evaluation_id: str) -> str:
    """Map an evaluation identifier to a filename under the reports root."""
    return f"robustness_{stable_fingerprint(evaluation_id)}.json"
