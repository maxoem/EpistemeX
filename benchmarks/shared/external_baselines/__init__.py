"""Reproducible external KG and Argument Graph baseline wrappers (ISSUE-179).

All wrappers operate strictly on ``StructuredLLM`` contracts and
``BenchmarkBundle`` splits with zero ``episteme_pipeline`` imports.
"""

from __future__ import annotations

from benchmarks.shared.external_baselines.arg_mining_wrapper import (
    ARG_MINING_WRAPPER_VERSION,
    ExternalArgComponent,
    ExternalArgMiningOutput,
    ExternalArgRelation,
    ExternalLLMArgMiningWrapper,
    run_arg_mining_wrapper_on_bundle,
)
from benchmarks.shared.external_baselines.kggen_wrapper import (
    KGGEN_WRAPPER_VERSION,
    KGGenBaselineWrapper,
    KGGenEntityListOutput,
    KGGenRelationListOutput,
    run_kggen_wrapper_on_bundle,
)

__all__ = [
    "ARG_MINING_WRAPPER_VERSION",
    "KGGEN_WRAPPER_VERSION",
    "ExternalArgComponent",
    "ExternalArgMiningOutput",
    "ExternalArgRelation",
    "ExternalLLMArgMiningWrapper",
    "KGGenBaselineWrapper",
    "KGGenEntityListOutput",
    "KGGenRelationListOutput",
    "run_arg_mining_wrapper_on_bundle",
    "run_kggen_wrapper_on_bundle",
]
