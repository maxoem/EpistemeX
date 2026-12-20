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
from episteme_eval.orchestration.benchmark_runner import (
    BenchmarkSystemSpec,
    DocumentCheckpointRecord,
    DocumentExecutionOutput,
    DocumentExecutor,
    PerDocumentBenchmarkReport,
    PerDocumentBenchmarkRunner,
    PerDocumentSystemSummary,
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
    "BenchmarkSystemSpec",
    "ComparisonAxis",
    "ComparisonCommensurabilityError",
    "CrossSchemaTransferReport",
    "CrossSchemaTransferRunner",
    "CuratedSurfaceEquivalencePerturbator",
    "DistractorProsePerturbator",
    "DocumentCheckpointRecord",
    "DocumentExecutionOutput",
    "DocumentExecutor",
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
    "PerDocumentBenchmarkReport",
    "PerDocumentBenchmarkRunner",
    "PerDocumentSystemSummary",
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
