"""Scoped domain evaluators across L1–L4, calibration, retrieval, and confusion."""

from __future__ import annotations

from episteme_eval.evaluators.argument_hypergraph import ArgumentHypergraphEvaluator
from episteme_eval.evaluators.calibration import (
    CalibrationEvaluator,
    CalibrationReference,
    compute_calibration_metrics,
)
from episteme_eval.evaluators.conformal import (
    CalibrationLeakageError,
    ConformalCascadeEvaluator,
    EvaluatedCascadePair,
    compute_calibration_beta_summary,
    compute_clopper_pearson_ci,
    compute_document_cluster_bootstrap_ci,
    compute_ipw_miscoverage,
    select_one_per_document_subsample,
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
from episteme_eval.evaluators.graph_qa import (
    GRAPH_QA_READER_PROMPT,
    GraphQAReasoningEvaluator,
    compute_cluster_paired_delta_stats,
    compute_qa_exact_match,
    compute_qa_token_f1,
    discretize_tau_star,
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
    "GRAPH_QA_READER_PROMPT",
    "ArgumentHypergraphEvaluator",
    "CalibrationEvaluator",
    "CalibrationLeakageError",
    "CalibrationReference",
    "ClassificationConfusionEvaluator",
    "ClassificationRecord",
    "ConformalCascadeEvaluator",
    "ConfusionTask",
    "ConsolidationClusterEvaluator",
    "EvaluatedCascadePair",
    "GraphEditRateScorer",
    "GraphHealthCheck",
    "GraphQAReasoningEvaluator",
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
    "compute_calibration_beta_summary",
    "compute_calibration_metrics",
    "compute_clopper_pearson_ci",
    "compute_cluster_paired_delta_stats",
    "compute_cohens_kappa",
    "compute_confusion_matrix_result",
    "compute_document_cluster_bootstrap_ci",
    "compute_gorodkin_mcc",
    "compute_ipw_miscoverage",
    "compute_qa_exact_match",
    "compute_qa_token_f1",
    "compute_reasoning_faithfulness_matrix",
    "discretize_tau_star",
    "select_one_per_document_subsample",
]
