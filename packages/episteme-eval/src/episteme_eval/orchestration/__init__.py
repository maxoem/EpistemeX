"""Evaluation suite builders, comparators, ablation, transfer, and robustness runners."""

from __future__ import annotations

from episteme_eval.orchestration.ablation import (
    AblationStudyResult,
    AblationTableRow,
    AblationVariantResult,
    AblationVariantSpec,
    ComparisonAxis,
    OracleVsCompoundedResult,
    RunnablePipeline,
    StageAblationOrchestrator,
)
from episteme_eval.orchestration.comparison import (
    ComparisonCommensurabilityError,
    EvaluationComparator,
)
from episteme_eval.orchestration.incremental import (
    IncrementalIngestionRunner,
    IncrementalStabilityReport,
    IncrementalStepSnapshot,
    OrderPairInvariance,
)
from episteme_eval.orchestration.robustness import (
    CuratedSurfaceEquivalencePerturbator,
    DistractorProsePerturbator,
    EndToEndRobustnessRunner,
    InputPerturbator,
    RDFPoint,
    RobustnessIntensityRun,
    RobustnessSweepReport,
    SentenceShufflePerturbator,
    TypoNoisePerturbator,
    UnverifiedLexicalShiftProbe,
    compute_aupc,
    compute_rdf,
)
from episteme_eval.orchestration.suite_builder import (
    EvaluationSuite,
    EvaluationSuiteBuilder,
)
from episteme_eval.orchestration.transfer import (
    CrossSchemaTransferReport,
    CrossSchemaTransferRunner,
    DomainTransferSplit,
)

__all__ = [
    "AblationStudyResult",
    "AblationTableRow",
    "AblationVariantResult",
    "AblationVariantSpec",
    "ComparisonAxis",
    "ComparisonCommensurabilityError",
    "CrossSchemaTransferReport",
    "CrossSchemaTransferRunner",
    "CuratedSurfaceEquivalencePerturbator",
    "DistractorProsePerturbator",
    "DomainTransferSplit",
    "EndToEndRobustnessRunner",
    "EvaluationComparator",
    "EvaluationSuite",
    "EvaluationSuiteBuilder",
    "IncrementalIngestionRunner",
    "IncrementalStabilityReport",
    "IncrementalStepSnapshot",
    "InputPerturbator",
    "OracleVsCompoundedResult",
    "OrderPairInvariance",
    "RDFPoint",
    "RobustnessIntensityRun",
    "RobustnessSweepReport",
    "RunnablePipeline",
    "SentenceShufflePerturbator",
    "StageAblationOrchestrator",
    "TypoNoisePerturbator",
    "UnverifiedLexicalShiftProbe",
    "compute_aupc",
    "compute_rdf",
]
