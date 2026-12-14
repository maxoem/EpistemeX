"""Resolve leaderboard telemetry from saved profiles and run manifests."""

from __future__ import annotations

import logging
from math import isfinite
from typing import Any

from episteme_contracts.evaluation import CostLatencyProfile, EvaluationReport
from episteme_contracts.runs import RunManifest
from pydantic import ValidationError

logger = logging.getLogger(__name__)

_USAGE_FIELDS = (
    "estimated_total_cost_usd",
    "estimated_billed_cost_usd",
    "prompt_tokens",
    "completion_tokens",
)


def _profile_values(report: EvaluationReport) -> dict[str, float]:
    """Read observed fields and recognize fully serialized placeholder profiles."""
    profile = report.cost_profile
    fields = profile.model_fields_set
    values = profile.model_dump()
    dense_profile = fields == set(values)
    # Older writers serialized default zeros even when they had no usage or timing.
    observed_usage = any(
        (
            profile.estimated_total_cost_usd,
            profile.estimated_billed_cost_usd,
            profile.prompt_tokens,
            profile.completion_tokens,
            profile.billed_prompt_tokens,
            profile.billed_completion_tokens,
            profile.cached_prompt_tokens,
            profile.cached_completion_tokens,
            profile.cached_llm_hits,
        )
    )
    observed = {
        field: values[field]
        for field in _USAGE_FIELDS
        if field in fields and (observed_usage or not dense_profile)
    }
    if "wall_clock_seconds" in fields and (
        profile.wall_clock_seconds != 0.0 or not dense_profile
    ):
        observed["wall_clock_seconds"] = profile.wall_clock_seconds
    elif profile.stage_latencies_seconds:
        observed["wall_clock_seconds"] = sum(profile.stage_latencies_seconds.values())
    if profile.peak_memory_mb is not None:
        observed["peak_memory_mb"] = profile.peak_memory_mb
    return observed


def _manifest_values(run_id: str, data: dict[str, Any] | None) -> dict[str, float]:
    """Project persisted usage and timing through the canonical cost profile."""
    if not isinstance(data, dict):
        return {}
    try:
        manifest = RunManifest.model_validate(data)
    except ValidationError:
        logger.debug("Ignoring invalid run manifest telemetry for %s", run_id)
        return {}
    if manifest.run_id != run_id:
        return {}

    started, completed = manifest.started_at, manifest.completed_at
    duration = None
    if (
        started is not None
        and completed is not None
        and (started.utcoffset() is None) == (completed.utcoffset() is None)
    ):
        duration = (completed - started).total_seconds()
    usage = manifest.usage_summary
    observed: dict[str, float] = {}
    if usage is not None:
        profile = CostLatencyProfile.from_usage_summary(usage)
        values = profile.model_dump()
        observed.update(
            {
                field: values[field]
                for field in _USAGE_FIELDS
                if field in usage.model_fields_set
            }
        )
        if duration is None and usage.stage_latencies_seconds:
            duration = profile.wall_clock_seconds
    if duration is not None:
        observed["wall_clock_seconds"] = duration
    return observed


def project_telemetry(
    report: EvaluationReport, manifest: dict[str, Any] | None
) -> dict[str, float]:
    """Use saved report observations first and fill gaps from the matching run."""
    observed: dict[str, float] = {}
    for values in (
        _manifest_values(report.provenance.run_id, manifest),
        _profile_values(report),
    ):
        observed.update(
            {
                key: value
                for key, value in values.items()
                if isfinite(value) and value >= 0
            }
        )
    if "prompt_tokens" in observed and "completion_tokens" in observed:
        observed["total_tokens"] = (
            observed["prompt_tokens"] + observed["completion_tokens"]
        )
    return observed
