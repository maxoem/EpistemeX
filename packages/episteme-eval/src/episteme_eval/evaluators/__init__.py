"""Scoped domain evaluators across L1–L4, calibration, retrieval, and confusion."""

from __future__ import annotations

from episteme_eval.evaluators.argument_hypergraph import ArgumentHypergraphEvaluator
from episteme_eval.evaluators.calibration import (
    CalibrationEvaluator,
    CalibrationReference,
    compute_calibration_metrics,
)
from episteme_eval.evaluators.confusion import (
    ClassificationConfusionEvaluator,
    ClassificationRecord,
    ConfusionTask,
    compute_cohens_kappa,
    compute_confusion_matrix_result,
    compute_gorodkin_mcc,
    compute_reasoning_faithfulness_matrix,
)
from episteme_eval.evaluators.grounding import MultiModalGroundingEvaluator
from episteme_eval.evaluators.knowledge_graph import (
    ConsolidationClusterEvaluator,
    GraphEditRateScorer,
    GraphHealthCheck,
    LiteratureGBSEvaluator,
    PolarityConcordanceEvaluator,
    SchemaDefaultCollapseCheck,
    SemanticTripleAlignScorer,
    SpotSampleResult,
    StrictExactTripleEvaluator,
    TokenOverlapTripleScorer,
)
from episteme_eval.evaluators.retrieval import (
    RetrievalQuerySpec,
    SubgraphRetrievalEvaluator,
)
from episteme_eval.evaluators.theory_net import (
    ReferenceFreeVirtueEvaluator,
    SpecializationPosetEvaluator,
    StructuralistSubsumptionEvaluator,
)

__all__ = [
    "ArgumentHypergraphEvaluator",
    "CalibrationEvaluator",
    "CalibrationReference",
    "ClassificationConfusionEvaluator",
    "ClassificationRecord",
    "ConfusionTask",
    "ConsolidationClusterEvaluator",
    "GraphEditRateScorer",
    "GraphHealthCheck",
    "LiteratureGBSEvaluator",
    "MultiModalGroundingEvaluator",
    "PolarityConcordanceEvaluator",
    "ReferenceFreeVirtueEvaluator",
    "RetrievalQuerySpec",
    "SchemaDefaultCollapseCheck",
    "SemanticTripleAlignScorer",
    "SpecializationPosetEvaluator",
    "SpotSampleResult",
    "StrictExactTripleEvaluator",
    "StructuralistSubsumptionEvaluator",
    "SubgraphRetrievalEvaluator",
    "TokenOverlapTripleScorer",
    "compute_calibration_metrics",
    "compute_cohens_kappa",
    "compute_confusion_matrix_result",
    "compute_gorodkin_mcc",
    "compute_reasoning_faithfulness_matrix",
]
