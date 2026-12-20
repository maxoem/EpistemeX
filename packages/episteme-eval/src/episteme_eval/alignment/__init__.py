"""Exact Kuhn-Munkres bipartite graph aligners, calibration, and caching."""

from __future__ import annotations

from episteme_contracts.evaluation import l2_triple_edge_key

from episteme_eval.alignment.cache import GraphAlignmentCache
from episteme_eval.alignment.calibration import (
    DEFAULT_CALIBRATION_FIXTURE_VERSION,
    HARD_NEGATIVE_KINDS,
    CalibrationFixtureVersion,
    CalibrationLanguage,
    ThresholdCalibrationResult,
    calibrate_aligner_thresholds,
    calibrate_similarity_threshold,
    compute_hard_negative_fpr,
    compute_roc_auc,
    load_calibration_fixture,
)
from episteme_eval.alignment.solver import (
    solve_cardinality_prioritized_assignment,
    solve_unthresholded_assignment,
)
from episteme_eval.alignment.structuralist_aligner import OptimalStructuralistAligner
from episteme_eval.alignment.triple_aligner import (
    OptimalBipartiteTripleAligner,
    PRFSummary,
    TokenOverlapAnchorResult,
    compute_split_tolerant_node_prf,
    compute_strict_node_prf,
    compute_token_overlap_soft_f1,
)

__all__ = [
    "DEFAULT_CALIBRATION_FIXTURE_VERSION",
    "HARD_NEGATIVE_KINDS",
    "CalibrationFixtureVersion",
    "CalibrationLanguage",
    "GraphAlignmentCache",
    "OptimalBipartiteTripleAligner",
    "OptimalStructuralistAligner",
    "PRFSummary",
    "ThresholdCalibrationResult",
    "TokenOverlapAnchorResult",
    "calibrate_aligner_thresholds",
    "calibrate_similarity_threshold",
    "compute_hard_negative_fpr",
    "compute_roc_auc",
    "compute_split_tolerant_node_prf",
    "compute_strict_node_prf",
    "compute_token_overlap_soft_f1",
    "l2_triple_edge_key",
    "load_calibration_fixture",
    "solve_cardinality_prioritized_assignment",
    "solve_unthresholded_assignment",
]
