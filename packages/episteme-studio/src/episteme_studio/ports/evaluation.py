"""Ports for the evaluation catalog, curation files, and optional scoring."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from episteme_contracts.ablation import AblationArtifact
from episteme_contracts.evaluation import (
    EvaluationJudgment,
    EvaluationReport,
    EvaluationRubric,
)
from episteme_contracts.robustness import RobustnessArtifact

from episteme_studio.domain.evaluation import (
    AdjudicateAndRecalculateRequest,
    AdjudicateAndRecalculateResponse,
    AdjudicationQueueResponse,
    AdjudicationRequest,
    AdjudicationResponse,
    BenchmarkDescriptor,
    BenchmarkPreviewResponse,
    BenchmarkValidationResult,
    CalibrationReportDetail,
    ComparativeEvaluationResponse,
    DynamicsTrajectoryRequest,
    DynamicsTrajectoryResponse,
    EdgeAdjudicationItem,
    EvaluationCurationExport,
    EvaluationGraphOverlay,
    EvaluationReportDetail,
    EvaluationReportSummary,
    GroundingEvaluationDetail,
    LeaderboardRequest,
    LeaderboardResponse,
    NodeAdjudicationItem,
    NodeAdjudicationRequest,
    NodeAdjudicationResponse,
    NoiseRobustnessReportDetail,
    RegisterBenchmarkRequest,
    RetrievalDiagnosticsResponse,
    RubricAdjudicationItem,
    RubricAdjudicationRequest,
    RubricAdjudicationResponse,
    StageAblationRequest,
    StressTestRequest,
)
from episteme_studio.ports.read import EvaluationArtifactPort


class EvaluationReadPort(Protocol):
    """Read and project persisted evaluation reports."""

    def list_reports(
        self,
        run_id: str | None = None,
        outcome: str | None = None,
    ) -> list[EvaluationReportSummary]:
        """Scan reports_dir and return summary descriptors for all serialized reports."""
        ...

    def get_report(self, evaluation_id: str) -> EvaluationReportDetail | None:
        """Load and parse the complete detailed report for an evaluation ID."""
        ...

    def get_ablation_study(self, study_id: str) -> AblationArtifact | None:
        """Read a saved stage ablation or Oracle-vs-Compounded comparison."""
        ...

    def build_graph_overlay(
        self,
        evaluation_id: str,
        include_ghosts: bool = True,
        filter_status: str | None = None,
    ) -> EvaluationGraphOverlay | None:
        """Project a saved alignment when its graph topology is available."""
        ...

    def get_calibration_report(
        self,
        evaluation_id: str,
        min_confidence_filter: float = 0.85,
        limit: int = 50,
    ) -> CalibrationReportDetail | None:
        """Compute confidence calibration metrics, 10-bin reliability diagram, and overconfidence errors."""
        ...

    def get_evidence_detail(
        self,
        evaluation_id: str,
        component_id: str,
    ) -> GroundingEvaluationDetail:
        """Retrieve multi-modal primary source evidence grounding for an evaluated construct."""
        ...

    def compute_leaderboard(
        self,
        request: LeaderboardRequest,
    ) -> LeaderboardResponse:
        """Construct multi-run benchmark leaderboard matrix and calculate Pareto frontier."""
        ...

    def get_robustness_report(
        self, evaluation_id: str
    ) -> RobustnessArtifact | NoiseRobustnessReportDetail | None:
        """Retrieve a saved measured study or a bundled demo curve."""
        ...

    def get_retrieval_diagnostics(
        self,
        evaluation_id: str,
        failed_only: bool = False,
        limit: int = 100,
    ) -> RetrievalDiagnosticsResponse | None:
        """Expose per-query competency question ranking breakdowns and retrieval failures."""
        ...

    def export_report(
        self, evaluation_id: str, format: str = "latex"
    ) -> tuple[str, str]:
        """Export publication-ready LaTeX tables, CSV summaries, or JSON-LD graph bundles."""
        ...


class BenchmarkCatalogPort(Protocol):
    """Read and register local benchmark files and manifests."""

    def discover_benchmarks(self) -> list[BenchmarkDescriptor]:
        """Discover registered gold-standard benchmarks available on filesystem."""
        ...

    def get_benchmark_preview(
        self, benchmark_id: str, limit: int = 50
    ) -> BenchmarkPreviewResponse:
        """Fetch tabular preview records for a benchmark in Hugging Face style."""
        ...

    def discover_manifests(self) -> list[dict[str, Any]]:
        """Discover existing evaluation YAML manifests."""
        ...

    def validate_benchmark(
        self, raw_content: str, companion_content: str | None = None
    ) -> BenchmarkValidationResult:
        """Pre-flight lint and validate benchmark dataset structure, uniqueness, and DAG acyclicity."""
        ...

    def register_benchmark(
        self, request: RegisterBenchmarkRequest
    ) -> BenchmarkDescriptor:
        """Register a new gold-standard benchmark in the filesystem catalog."""
        ...


class CurationLedgerPort(Protocol):
    """Read and write curation records."""

    def get_adjudication_queue(
        self,
        evaluation_id: str,
        status: str = "pending",
        min_sim: float = 0.75,
        max_sim: float = 0.95,
        report: EvaluationReport | None = None,
    ) -> AdjudicationQueueResponse:
        """Retrieve candidate edge alignments in uncertainty band for human review."""
        ...

    def save_adjudications(self, request: AdjudicationRequest) -> AdjudicationResponse:
        """Record human review adjudications and optionally export curated gold dataset."""
        ...

    def list_adjudications(self) -> list[EdgeAdjudicationItem]:
        """Retrieve all registered human-in-the-loop edge review adjudications."""
        ...

    def save_node_adjudications(
        self, request: NodeAdjudicationRequest
    ) -> NodeAdjudicationResponse:
        """Persist node reviews and publish the resulting curation revision."""
        ...

    def list_node_adjudications(self) -> list[NodeAdjudicationItem]:
        """Retrieve persisted node reviews."""
        ...

    def save_rubric_adjudications(
        self, request: RubricAdjudicationRequest
    ) -> RubricAdjudicationResponse:
        """Validate and publish rubric reviews to the curation revision."""
        ...

    def list_rubric_adjudications(self) -> list[RubricAdjudicationItem]:
        """Retrieve persisted rubric reviews."""
        ...

    def list_rubric_definitions(self) -> list[EvaluationRubric]:
        """Discover and validate provisioned rubric definitions."""
        ...

    def get_judgments(
        self,
        revision: EvaluationCurationExport,
        *,
        criterion: str | None = None,
        rubric_id: str | None = None,
    ) -> list[EvaluationJudgment]:
        """Read canonical judgments for a revision, optionally by rubric and criterion."""
        ...


class EvaluationExecutionPort(Protocol):
    """Execute evaluation, comparison, and robustness jobs."""

    @property
    def can_run_stage_ablation(self) -> bool:
        """Indicate whether the pipeline worker is available for stage ablations."""
        ...

    async def run_stage_ablation(
        self, request: StageAblationRequest, study_id: str
    ) -> None:
        """Run a controlled stage study and persist its completed artifact."""
        ...

    def compute_agreement(self, judgments: list[EvaluationJudgment]) -> float | None:
        """Compute inter-reviewer agreement when judgments overlap."""
        ...

    def describe_registry(self) -> dict[str, Any]:
        """Return benchmark, baseline, and evaluator descriptors."""
        ...

    async def evaluate_run(
        self,
        run_id: str,
        reader: EvaluationArtifactPort,
        gold_standard_path: str | Path | None = None,
        benchmark_id: str | None = None,
        queries_path: str | Path | None = None,
        strategy: str | None = None,
        baseline: str | None = None,
        min_mcc: float = 1.0,
        min_pfs: float = 0.8,
        sim_threshold: float = 0.50,
        persist: bool = True,
        llm_model: str | None = None,
        embedding_model: str | None = None,
    ) -> EvaluationReportDetail:
        """Evaluate a completed pipeline run against a gold standard in-memory."""
        ...

    async def evaluate_manifest(
        self,
        manifest_path: str | Path,
        baseline: str | None = None,
        build_graph: bool = False,
        reader: EvaluationArtifactPort | None = None,
    ) -> EvaluationReportDetail:
        """Execute a manifest-driven evaluation run and return domain detail."""
        ...

    def compare_runs(
        self,
        run_id_a: str,
        run_id_b: str,
        axis: str = "method",
    ) -> ComparativeEvaluationResponse:
        """Compare two runs by looking up their evaluated reports."""
        ...

    def evaluate_trajectory(
        self,
        request: DynamicsTrajectoryRequest,
        reader: EvaluationArtifactPort | None = None,
    ) -> DynamicsTrajectoryResponse:
        """Evaluate longitudinal diachronic theory evolution and Lakatosian degeneration."""
        ...

    async def adjudicate_and_recalculate(
        self,
        evaluation_id: str,
        request: AdjudicateAndRecalculateRequest,
        reader: EvaluationArtifactPort,
    ) -> AdjudicateAndRecalculateResponse:
        """Register expert decisions and dynamically recalculate evaluation report metrics."""
        ...

    async def execute_stress_test(
        self,
        request: StressTestRequest,
        evaluation_id: str,
    ) -> RobustnessArtifact:
        """Run pre-Stage-1 perturbation experiments and publish measured results."""
        ...
