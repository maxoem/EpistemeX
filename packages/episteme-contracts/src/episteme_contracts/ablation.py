"""Versioned Suite 15 ablation results for offline diagnostic consumers."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from episteme_contracts.evaluation import EvaluationComparison, EvaluationReport
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.runs import RunUsageSummary


class ComparisonAxis(StrEnum):
    """Canonical experimental axes varied in stage ablation studies."""

    CSLS = "csls"
    CONSOLIDATION = "consolidation"
    CONFORMAL_ALPHA = "conformal_alpha"
    REFINEMENT = "refinement"
    PROMPT = "prompt"
    MODEL = "model"
    SCHEMA = "schema"
    STAGE_METHOD = "stage_method"
    OTHER = "other"


class AblationRunTelemetry(BaseModel):
    """Observed run telemetry, with nulls for unavailable usage or timing.

    The usage summary retains billed and cached token and cost attribution.
    Wall time uses the run timestamps or the phase timing available to Suite 15.
    These fields describe telemetry availability independently of the numeric
    defaults in embedded evaluation reports and comparisons.
    """

    model_config = ConfigDict(frozen=True)

    usage_summary: RunUsageSummary | None = None
    wall_clock_seconds: float | None = None


class AblationVariantResult(BaseModel):
    """Single-seed execution, hydration, and evaluation summary for one variant."""

    model_config = ConfigDict(frozen=True)

    variant_name: str
    axis: ComparisonAxis
    seed: int
    run_id: str
    parent_run_id: str
    reused_phase_ordinals: tuple[int, ...] = ()
    invalidated_phase_ordinals: tuple[int, ...] = ()
    is_post_forward: bool = False
    upstream_artifacts_verified: bool
    empty_prediction_rate: float = 0.0
    schema_parse_failure_rate: float = 0.0
    telemetry: AblationRunTelemetry
    report: EvaluationReport


class AblationTableRow(BaseModel):
    """Multi-seed aggregated summary row for one variant in an ablation study."""

    model_config = ConfigDict(frozen=True)

    variant_name: str
    axis: ComparisonAxis
    is_baseline: bool = False
    num_seeds: int
    variant_metadata: dict[str, JsonValue] = Field(default_factory=dict)
    mean_metrics: dict[str, float] = Field(default_factory=dict)
    std_metrics: dict[str, float] = Field(default_factory=dict)
    marginal_deltas_vs_baseline: dict[str, float] = Field(default_factory=dict)
    mean_wall_clock_seconds: float | None = None
    mean_billed_cost_usd: float | None = None
    mean_total_cost_usd: float | None = None
    mean_prompt_tokens: float | None = None
    mean_completion_tokens: float | None = None
    marginal_cost_usd_delta: float | None = None
    marginal_wall_clock_delta: float | None = None
    empty_prediction_rate: float = 0.0
    schema_parse_failure_rate: float = 0.0
    reused_phase_ordinals: tuple[int, ...] = ()


class AblationStudyResult(BaseModel):
    """Complete stage ablation study report with reuse verification and deltas."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["stage_ablation"] = "stage_ablation"
    study_id: str
    stage_key: str
    dataset_id: str
    seeds: tuple[int, ...]
    base_run_ids_by_seed: dict[int, str] = Field(default_factory=dict)
    variant_runs: tuple[AblationVariantResult, ...] = ()
    table: tuple[AblationTableRow, ...] = ()
    comparisons_vs_baseline: tuple[EvaluationComparison, ...] = ()


class OracleVsCompoundedResult(BaseModel):
    """Paired Oracle-Upstream vs. End-to-End Compounded error propagation report."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["oracle_vs_compounded"] = "oracle_vs_compounded"
    study_id: str
    stage_key: str
    dataset_id: str
    oracle_run_id: str
    compounded_run_id: str
    oracle_report: EvaluationReport
    compounded_report: EvaluationReport
    oracle_telemetry: AblationRunTelemetry
    compounded_telemetry: AblationRunTelemetry
    comparison: EvaluationComparison
    propagation_loss_by_metric: dict[str, float] = Field(default_factory=dict)


class AblationArtifact(BaseModel):
    """Versioned JSON envelope containing either complete ablation result."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1]
    result: AblationStudyResult | OracleVsCompoundedResult = Field(discriminator="kind")


def ablation_artifact_filename(study_id: str) -> str:
    """Map a study identifier to a deterministic filename under the reports root."""
    return f"ablation_{stable_fingerprint(study_id)}.json"
