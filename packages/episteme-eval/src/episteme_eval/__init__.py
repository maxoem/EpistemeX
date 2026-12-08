"""Standalone scientific evaluation and benchmarking engine for Episteme."""

from __future__ import annotations

from episteme_eval.alignment import (
    GraphAlignmentCache,
    OptimalBipartiteTripleAligner,
    OptimalStructuralistAligner,
    PRFSummary,
    ThresholdCalibrationResult,
    TokenOverlapAnchorResult,
    calibrate_aligner_thresholds,
    calibrate_similarity_threshold,
    compute_roc_auc,
    compute_split_tolerant_node_prf,
    compute_strict_node_prf,
    compute_token_overlap_soft_f1,
    l2_triple_edge_key,
    load_calibration_fixture,
    solve_cardinality_prioritized_assignment,
    solve_unthresholded_assignment,
)
from episteme_eval.hydration import (
    InMemoryEmbeddingGraphReader,
    JsonArtifactReader,
    JsonRunManifestReader,
    RunSnapshot,
    RunSnapshotLoader,
    SnapshotHydrationError,
    load_external_prediction,
)
from episteme_eval.observability import (
    ObservableAlignerDecorator,
    ObservableEvaluatorDecorator,
    ObservableRetrieverDecorator,
    ensure_observable_aligner,
    ensure_observable_evaluator,
    use_evaluation_context,
)
from episteme_eval.orchestration import (
    EvaluationSuite,
    EvaluationSuiteBuilder,
)

__version__ = "0.1.0"

__all__ = [
    "EvaluationSuite",
    "EvaluationSuiteBuilder",
    "GraphAlignmentCache",
    "InMemoryEmbeddingGraphReader",
    "JsonArtifactReader",
    "JsonRunManifestReader",
    "ObservableAlignerDecorator",
    "ObservableEvaluatorDecorator",
    "ObservableRetrieverDecorator",
    "OptimalBipartiteTripleAligner",
    "OptimalStructuralistAligner",
    "PRFSummary",
    "RunSnapshot",
    "RunSnapshotLoader",
    "SnapshotHydrationError",
    "ThresholdCalibrationResult",
    "TokenOverlapAnchorResult",
    "__version__",
    "calibrate_aligner_thresholds",
    "calibrate_similarity_threshold",
    "compute_roc_auc",
    "compute_split_tolerant_node_prf",
    "compute_strict_node_prf",
    "compute_token_overlap_soft_f1",
    "ensure_observable_aligner",
    "ensure_observable_evaluator",
    "l2_triple_edge_key",
    "load_calibration_fixture",
    "load_external_prediction",
    "solve_cardinality_prioritized_assignment",
    "solve_unthresholded_assignment",
    "use_evaluation_context",
]
