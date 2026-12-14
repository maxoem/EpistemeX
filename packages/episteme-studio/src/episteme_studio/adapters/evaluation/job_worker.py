"""Implement the optional Studio evaluation execution port."""

from __future__ import annotations

from inspect import signature
from pathlib import Path
from typing import Any

from episteme_contracts.evaluation import (
    EvaluationDomain,
    EvaluationJudgment,
)
from episteme_contracts.robustness import RobustnessArtifact

from episteme_studio.adapters.evaluation.worker_comparison import compare_runs
from episteme_studio.adapters.evaluation.worker_curation import (
    adjudicate_and_recalculate,
    compute_agreement,
)
from episteme_studio.adapters.evaluation.worker_dynamics import evaluate_trajectory
from episteme_studio.adapters.evaluation.worker_manifest import evaluate_manifest
from episteme_studio.adapters.evaluation.worker_scoring import evaluate_run
from episteme_studio.domain.evaluation import (
    AdjudicateAndRecalculateRequest,
    AdjudicateAndRecalculateResponse,
    ComparativeEvaluationResponse,
    DynamicsTrajectoryRequest,
    DynamicsTrajectoryResponse,
    EvaluationReportDetail,
    StageAblationRequest,
    StressTestRequest,
)
from episteme_studio.ports.evaluation import (
    BenchmarkCatalogPort,
    CurationLedgerPort,
    EvaluationReadPort,
)
from episteme_studio.ports.read import EvaluationArtifactPort
from episteme_studio.settings import StudioSettings


class EvaluationWorker:
    """Run evaluations against the same files exposed by the read adapter."""

    def __init__(
        self,
        reports: EvaluationReadPort,
        benchmarks: BenchmarkCatalogPort,
        ledger: CurationLedgerPort,
        eval_data_dir: Path | str,
        settings: StudioSettings,
        can_run_stage_ablation: bool,
    ) -> None:
        """Bind the shared readers, ledger and worker output paths."""
        self.reports = reports
        self.benchmarks = benchmarks
        self.ledger = ledger
        self.reports_dir = settings.reports_dir
        self.eval_data_dir = Path(eval_data_dir)
        self.settings = settings
        self.can_run_stage_ablation = can_run_stage_ablation

    async def run_stage_ablation(
        self, request: StageAblationRequest, study_id: str
    ) -> None:
        """Run a Suite 15 stage study and publish the completed artifact."""
        from episteme_studio.adapters.evaluation.worker_ablation import (
            run_stage_ablation,
        )

        await run_stage_ablation(request, study_id, self.benchmarks, self.settings)

    def compute_agreement(self, judgments: list[EvaluationJudgment]) -> float | None:
        """Return nominal inter-reviewer agreement when judgments overlap."""
        return compute_agreement(judgments)

    def describe_registry(self) -> dict[str, Any]:
        """Discover benchmark IDs and descriptors from episteme-eval exports.

        Returns
        -------
        dict of str to Any
            Benchmark IDs, baseline IDs, and evaluator metadata. Constructor
            defaults describe configurable evaluator IDs and domains.
        """

        from episteme_eval import baselines, evaluators

        evaluator_descriptors = []
        for symbol in evaluators.__all__:
            exported = vars(evaluators)[symbol]
            if not isinstance(exported, type) or not (
                {"evaluate", "evaluate_unsupervised"} & vars(exported).keys()
            ):
                continue
            parameters = signature(exported).parameters
            name = parameters.get("name")
            domain = parameters.get("domain")
            evaluator_descriptors.append(
                {
                    "id": name.default
                    if name and isinstance(name.default, str)
                    else symbol,
                    "domain": vars(exported).get("domain")
                    or (
                        domain.default
                        if domain and isinstance(domain.default, EvaluationDomain)
                        else None
                    ),
                }
            )
        baseline_ids = []
        for symbol in baselines.__all__:
            exported = vars(baselines)[symbol]
            if not isinstance(exported, type):
                continue
            name = signature(exported).parameters.get("name")
            if name and isinstance(name.default, str):
                baseline_ids.append(name.default)
        return {
            "benchmark_ids": sorted(
                {descriptor.id for descriptor in self.benchmarks.discover_benchmarks()}
            ),
            "baseline_ids": sorted(set(baseline_ids)),
            "evaluators": sorted(evaluator_descriptors, key=lambda item: item["id"]),
        }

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
        return await evaluate_run(
            self.benchmarks,
            self.eval_data_dir,
            self.reports_dir,
            run_id,
            reader,
            gold_standard_path=gold_standard_path,
            benchmark_id=benchmark_id,
            queries_path=queries_path,
            strategy=strategy,
            baseline=baseline,
            min_mcc=min_mcc,
            min_pfs=min_pfs,
            sim_threshold=sim_threshold,
            persist=persist,
            llm_model=llm_model,
            embedding_model=embedding_model,
        )

    async def evaluate_manifest(
        self,
        manifest_path: str | Path,
        baseline: str | None = None,
        build_graph: bool = False,
        reader: EvaluationArtifactPort | None = None,
    ) -> EvaluationReportDetail:
        """Execute a manifest-driven evaluation run and return domain detail."""
        return await evaluate_manifest(
            self.benchmarks,
            self.eval_data_dir,
            self.reports_dir,
            manifest_path,
            baseline,
            build_graph,
            reader,
        )

    def compare_runs(
        self,
        run_id_a: str,
        run_id_b: str,
        axis: str = "method",
    ) -> ComparativeEvaluationResponse:
        """Compare two runs by looking up their evaluated reports."""
        return compare_runs(self.reports, run_id_a, run_id_b, axis)

    def evaluate_trajectory(
        self,
        request: DynamicsTrajectoryRequest,
        reader: EvaluationArtifactPort | None = None,
    ) -> DynamicsTrajectoryResponse:
        """Evaluate longitudinal diachronic theory evolution and Lakatosian degeneration."""
        return evaluate_trajectory(request, reader)

    async def adjudicate_and_recalculate(
        self,
        evaluation_id: str,
        request: AdjudicateAndRecalculateRequest,
        reader: EvaluationArtifactPort,
    ) -> AdjudicateAndRecalculateResponse:
        """Register expert decisions and dynamically recalculate evaluation report metrics."""
        return await adjudicate_and_recalculate(
            self.reports, self.ledger, self.reports_dir, evaluation_id, request, reader
        )

    async def execute_stress_test(
        self,
        request: StressTestRequest,
        evaluation_id: str,
    ) -> RobustnessArtifact:
        """Execute and publish a measured robustness experiment."""
        from episteme_studio.adapters.evaluation.worker_robustness import (
            execute_stress_test,
        )

        return await execute_stress_test(
            request, evaluation_id, self.benchmarks, self.settings
        )
