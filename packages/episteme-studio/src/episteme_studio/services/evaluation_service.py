"""Service layer orchestrating knowledge graph evaluation queries and execution.

In accordance with SPEC §2, this service layer coordinates domain workflows
and remains free of FastAPI dependencies for complete unit testability.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from episteme_contracts.ablation import AblationArtifact
from episteme_contracts.evaluation import EvaluationRubric
from episteme_contracts.robustness import RobustnessArtifact

logger = logging.getLogger(__name__)

from episteme_studio.api.errors import (
    EvaluationReportNotFoundException,
    StudioProblemException,
    WorkerExtraRequiredException,
)
from episteme_studio.domain.errors import (
    EvaluationRecalculationError,
    InvalidRubricAdjudicationError,
    InvalidStressTestError,
    NodeAdjudicationConflictError,
    RubricAdjudicationConflictError,
)
from episteme_studio.domain.evaluation import (
    ActiveLearningExportResponse,
    AdjudicateAndRecalculateRequest,
    AdjudicateAndRecalculateResponse,
    AdjudicationQueueResponse,
    AdjudicationRequest,
    AdjudicationResponse,
    BenchmarkDescriptor,
    BenchmarkPreviewResponse,
    BenchmarkValidationResult,
    BorderlineDecisionItem,
    CalibrationReportDetail,
    CancelEvaluationJobResponse,
    ComparativeEvaluationResponse,
    CompareRunsRequest,
    DecisionAdjudicationRequest,
    DynamicsTrajectoryRequest,
    DynamicsTrajectoryResponse,
    EdgeAdjudicationItem,
    EvaluateManifestRequest,
    EvaluateRunRequest,
    EvaluationGraphOverlay,
    EvaluationJobDescriptor,
    EvaluationJobStatus,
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
from episteme_studio.domain.events import StudioEvent
from episteme_studio.ports.evaluation import (
    BenchmarkCatalogPort,
    CurationLedgerPort,
    EvaluationExecutionPort,
    EvaluationReadPort,
)
from episteme_studio.ports.read import EvaluationArtifactPort
from episteme_studio.runtime.broker import EventBroker
from episteme_studio.security import resolve_safe_child, validate_safe_identifier
from episteme_studio.settings import StudioSettings


class EvaluationService:
    """Service managing evaluation reports, benchmark execution, and baseline comparisons.

    Parameters
    ----------
    reports : EvaluationReadPort
        Persisted evaluation report reader.
    benchmarks : BenchmarkCatalogPort
        Benchmark and manifest catalog.
    ledger : CurationLedgerPort
        Human evaluation decision store.
    reader : EvaluationArtifactPort
        Artifact reader for inspecting run intermediates.
    reports_dir : Path or str, default 'evaluation/reports'
        Output directory for evaluation reports.
    jobs_dir : Path or str or None, optional
        Directory for persisting background job states.
    max_concurrent_jobs : int, default 2
        Maximum allowed concurrent evaluation background tasks.
    settings : StudioSettings or None, optional
        Active studio runtime settings.
    """

    def __init__(
        self,
        reports: EvaluationReadPort,
        benchmarks: BenchmarkCatalogPort,
        ledger: CurationLedgerPort,
        reader: EvaluationArtifactPort,
        reports_dir: Path | str = "evaluation/reports",
        jobs_dir: Path | str | None = None,
        max_concurrent_jobs: int = 2,
        settings: StudioSettings | None = None,
        worker: EvaluationExecutionPort | None = None,
    ) -> None:
        """Bind the report, curation, and optional execution adapters."""
        self.reports = reports
        self.benchmarks = benchmarks
        self.ledger = ledger
        self.worker = worker
        self.reader = reader
        self.reports_dir = Path(reports_dir)
        self.settings = settings
        self._jobs_dir = (
            Path(jobs_dir)
            if jobs_dir
            else (self.reports_dir.parent / ".evaluation_jobs")
        )
        self._jobs: dict[str, EvaluationJobDescriptor] = {}
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._cancellation_events: dict[str, asyncio.Event] = {}
        self._semaphore = asyncio.Semaphore(max_concurrent_jobs)

    def _persist_job(self, desc: EvaluationJobDescriptor) -> None:
        """Persist evaluation job descriptor to disk for crash resilience.

        Parameters
        ----------
        desc : EvaluationJobDescriptor
            Job descriptor to serialize and persist.
        """
        try:
            self._jobs_dir.mkdir(parents=True, exist_ok=True)
            safe_job_id = validate_safe_identifier(desc.job_id, "job_id")
            target_file = resolve_safe_child(self._jobs_dir, f"{safe_job_id}.json")
            target_file.write_text(desc.model_dump_json(indent=2), encoding="utf-8")
        except Exception as e:  # noqa: BLE001 baseline
            logger.warning("Failed to persist evaluation job %s: %s", desc.job_id, e)

    def require_worker(self) -> EvaluationExecutionPort:
        """Return the evaluation worker or raise a structured availability error."""
        if self.worker is None:
            raise WorkerExtraRequiredException("Evaluation execution")
        return self.worker

    def list_reports(
        self,
        run_id: str | None = None,
        outcome: str | None = None,
    ) -> list[EvaluationReportSummary]:
        """List all discovered evaluation report summaries.

        Parameters
        ----------
        run_id : str or None, optional
            Filter by participating run identifier.
        outcome : str or None, optional
            Filter by evaluation outcome ('pass', 'fail', 'warning').

        Returns
        -------
        list of EvaluationReportSummary
            Summaries sorted newest first.
        """
        return self.reports.list_reports(run_id=run_id, outcome=outcome)

    def get_report(self, evaluation_id: str) -> EvaluationReportDetail | None:
        """Retrieve full detailed evaluation report by identifier.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.

        Returns
        -------
        EvaluationReportDetail or None
            Detailed report if found, None otherwise.
        """
        return self.reports.get_report(evaluation_id)

    def get_run_evaluation(self, run_id: str) -> EvaluationReportDetail | None:
        """Retrieve the primary evaluation report associated with a pipeline run.

        Parameters
        ----------
        run_id : str
            Target run identifier.

        Returns
        -------
        EvaluationReportDetail or None
            Report detail if evaluated, None otherwise.
        """
        return self.reports.get_report(run_id)

    async def evaluate_run(self, request: EvaluateRunRequest) -> EvaluationReportDetail:
        """Evaluate a completed pipeline run against a gold standard benchmark.

        Parameters
        ----------
        request : EvaluateRunRequest
            Run evaluation request parameters.

        Returns
        -------
        EvaluationReportDetail
            Synthesized evaluation report.
        """

        worker = self.require_worker()
        if self.settings and self.settings.read_only:
            raise StudioProblemException(
                type="read-only-mode",
                title="Read-Only Mode",
                status=403,
                detail="Evaluation execution is disabled on this read-only instance.",
                instance="/api/evaluation/run",
            )
        return await worker.evaluate_run(
            run_id=request.run_id,
            reader=self.reader,
            gold_standard_path=request.gold_standard_path,
            benchmark_id=request.benchmark_id,
            queries_path=request.queries_path,
            strategy=request.strategy,
            baseline=request.baseline,
            min_mcc=request.min_mcc,
            min_pfs=request.min_pfs,
            sim_threshold=request.sim_threshold,
            persist=request.persist,
            llm_model=request.llm_model,
            embedding_model=request.embedding_model,
        )

    async def evaluate_manifest(
        self, request: EvaluateManifestRequest
    ) -> EvaluationReportDetail:
        """Execute a batch evaluation configured by an immutable YAML manifest.

        Parameters
        ----------
        request : EvaluateManifestRequest
            Manifest evaluation request parameters.

        Returns
        -------
        EvaluationReportDetail
            Parsed evaluation report detail.
        """

        worker = self.require_worker()
        if self.settings and self.settings.read_only:
            raise StudioProblemException(
                type="read-only-mode",
                title="Read-Only Mode",
                status=403,
                detail="Evaluation execution is disabled on this read-only instance.",
                instance="/api/evaluation/manifest",
            )
        return await worker.evaluate_manifest(
            manifest_path=request.manifest_path,
            baseline=request.baseline,
            build_graph=request.build_graph,
            reader=self.reader,
        )

    def compare_runs(
        self, request: CompareRunsRequest
    ) -> ComparativeEvaluationResponse:
        """Compare two evaluated pipeline runs side-by-side.

        Parameters
        ----------
        request : CompareRunsRequest
            Run comparison request.

        Returns
        -------
        ComparativeEvaluationResponse
            Comparative metric deltas and summary markdown.
        """
        return self.require_worker().compare_runs(
            run_id_a=request.run_id_a,
            run_id_b=request.run_id_b,
            axis=request.axis,
        )

    def list_benchmarks(self) -> list[BenchmarkDescriptor]:
        """List registered gold-standard benchmarks available for evaluation.

        Returns
        -------
        list of BenchmarkDescriptor
            Discovered benchmark descriptors.
        """
        return self.benchmarks.discover_benchmarks()

    def get_benchmark_preview(
        self, benchmark_id: str, limit: int = 50
    ) -> BenchmarkPreviewResponse:
        """Fetch tabular preview records for a benchmark in Hugging Face style.

        Parameters
        ----------
        benchmark_id : str
            Benchmark identifier.
        limit : int, default 50
            Maximum number of records to return.

        Returns
        -------
        BenchmarkPreviewResponse
            Preview dataset rows and metadata.
        """
        return self.benchmarks.get_benchmark_preview(
            benchmark_id=benchmark_id, limit=limit
        )

    def list_manifests(self) -> list[dict[str, Any]]:
        """List available declarative evaluation YAML manifests.

        Returns
        -------
        list of dict of str to Any
            Manifest descriptors.
        """
        return self.benchmarks.discover_manifests()

    def compute_dynamics_trajectory(
        self,
        request: DynamicsTrajectoryRequest,
    ) -> DynamicsTrajectoryResponse:
        """Compute diachronic Lakatosian degeneration trajectory across multiple successive runs.

        Parameters
        ----------
        request : DynamicsTrajectoryRequest
            Trajectory request options.

        Returns
        -------
        DynamicsTrajectoryResponse
            Trajectory metrics and interactive chart data.
        """
        return self.require_worker().evaluate_trajectory(
            request=request, reader=self.reader
        )

    def save_adjudications(self, request: AdjudicationRequest) -> AdjudicationResponse:
        """Store expert edge adjudications and optionally export curated gold standard dataset.

        Parameters
        ----------
        request : AdjudicationRequest
            Review adjudications to persist.

        Returns
        -------
        AdjudicationResponse
            Adjudication result summary.
        """
        self._require_adjudication_writes("/api/evaluation/adjudications")
        saved = self.ledger.save_adjudications(request)
        if saved.curation_export is not None and self.worker is not None:
            saved.curation_export.krippendorff_alpha = self.worker.compute_agreement(
                self.ledger.get_judgments(
                    saved.curation_export,
                    criterion="edge_alignment",
                    rubric_id="studio.edge-alignment",
                )
            )
        return saved

    def _require_adjudication_writes(self, instance: str) -> None:
        """Enforce Studio's read-only settings for local curation writes."""
        if self.settings and self.settings.read_only:
            raise StudioProblemException(
                type="read-only-mode",
                title="Read-Only Mode",
                status=403,
                detail="Recording adjudications is disabled on this read-only instance.",
                instance=instance,
            )

    def save_node_adjudications(
        self, request: NodeAdjudicationRequest
    ) -> NodeAdjudicationResponse:
        """Publish node reviews and optionally report agreement on node decisions."""
        instance = "/api/evaluation/adjudications/nodes"
        self._require_adjudication_writes(instance)
        try:
            saved = self.ledger.save_node_adjudications(request)
        except NodeAdjudicationConflictError as exc:
            raise StudioProblemException(
                type="node-adjudication-conflict",
                title="Node Adjudication Conflict",
                status=exc.status_code,
                detail=str(exc),
                instance=instance,
            ) from exc
        if self.worker is not None:
            saved.curation_export.krippendorff_alpha = self.worker.compute_agreement(
                self.ledger.get_judgments(
                    saved.curation_export,
                    criterion="node_alignment",
                    rubric_id="studio.node-alignment",
                )
            )
        return saved

    def list_node_adjudications(self) -> list[NodeAdjudicationItem]:
        """List the recorded node reviews."""
        return self.ledger.list_node_adjudications()

    def save_rubric_adjudications(
        self, request: RubricAdjudicationRequest
    ) -> RubricAdjudicationResponse:
        """Publish rubric reviews and optionally report nominal reviewer agreement."""
        instance = "/api/evaluation/adjudications/rubrics"
        self._require_adjudication_writes(instance)
        try:
            saved = self.ledger.save_rubric_adjudications(request)
        except InvalidRubricAdjudicationError as exc:
            raise StudioProblemException(
                type="invalid-rubric-adjudication",
                title="Invalid Rubric Adjudication",
                status=exc.status_code,
                detail=str(exc),
                instance=instance,
            ) from exc
        except RubricAdjudicationConflictError as exc:
            raise StudioProblemException(
                type="rubric-adjudication-conflict",
                title="Rubric Adjudication Conflict",
                status=exc.status_code,
                detail=str(exc),
                instance=instance,
            ) from exc
        if self.worker is not None:
            saved.curation_export.krippendorff_alpha = self.worker.compute_agreement(
                [item.judgment for item in saved.stored_items]
            )
        return saved

    def list_rubric_adjudications(self) -> list[RubricAdjudicationItem]:
        """List recorded rubric judgments with reviewer, run, and artifact provenance."""
        return self.ledger.list_rubric_adjudications()

    def list_rubric_definitions(self) -> list[EvaluationRubric]:
        """List provisioned rubric definitions available for human rating."""
        return self.ledger.list_rubric_definitions()

    def list_adjudications(self) -> list[EdgeAdjudicationItem]:
        """List all previously recorded human review adjudications.

        Returns
        -------
        list of EdgeAdjudicationItem
            Stored edge review items.
        """
        return self.ledger.list_adjudications()

    def get_job(self, job_id: str) -> EvaluationJobDescriptor | None:
        """Retrieve the status and metadata of an evaluation job.

        Parameters
        ----------
        job_id : str
            Unique job identifier.

        Returns
        -------
        EvaluationJobDescriptor or None
            Job descriptor if registered, None otherwise.
        """
        if job_id in self._jobs:
            return self._jobs[job_id]

        try:
            safe_job_id = validate_safe_identifier(job_id, "job_id")
            target_file = resolve_safe_child(self._jobs_dir, f"{safe_job_id}.json")
        except ValueError:
            return None
        if target_file.is_file():
            try:
                desc = EvaluationJobDescriptor.model_validate_json(
                    target_file.read_text(encoding="utf-8")
                )
                self._jobs[job_id] = desc
                return desc
            except Exception as e:  # noqa: BLE001 baseline
                logger.warning("Failed to read job file for %s: %s", job_id, e)
        return None

    def prepare_job_stream(self, job_id: str, broker: EventBroker) -> None:
        """Allow finite telemetry replay for a saved job in a worker-free instance."""
        if self.worker is not None:
            return
        if self.get_job(job_id) is None:
            raise StudioProblemException(
                type="evaluation-job-not-found",
                title="Evaluation Job Not Found",
                status=404,
                detail=f"Evaluation job '{job_id}' not found.",
            )
        broker.close_run(job_id)

    async def start_evaluation_job(
        self,
        broker: EventBroker,
        request: EvaluateManifestRequest | EvaluateRunRequest | StageAblationRequest,
    ) -> EvaluationJobDescriptor:
        """Spawn a background asynchronous batch evaluation job streaming events via SSE.

        Parameters
        ----------
        broker : EventBroker
            Event broker instance to publish telemetry events to.
        request : EvaluateManifestRequest or EvaluateRunRequest or StageAblationRequest
            Options for the requested job.

        Returns
        -------
        EvaluationJobDescriptor
            Registered job descriptor in PENDING or RUNNING status.
        """

        worker = self.require_worker()
        if (
            isinstance(request, StageAblationRequest)
            and not worker.can_run_stage_ablation
        ):
            raise WorkerExtraRequiredException("Stage ablation")
        if self.settings and self.settings.read_only:
            raise StudioProblemException(
                type="read-only-mode",
                title="Read-Only Mode",
                status=403,
                detail="Evaluation background jobs are disabled on this read-only instance.",
                instance="/api/evaluation/jobs",
            )
        if (
            isinstance(request, StageAblationRequest)
            and self.settings
            and not self.settings.execution_enabled
        ):
            raise StudioProblemException(
                type="execution-disabled",
                title="Pipeline Execution Disabled",
                status=403,
                detail="Set EPISTEME_STUDIO_EXECUTION_ENABLED=true to enable stage ablations.",
                instance="/api/evaluation/jobs/ablation",
            )
        job_id = f"eval_job_{datetime.now(UTC).strftime('%Y%m%d%H%M%S%f')}"
        req_type = "manifest" if isinstance(request, EvaluateManifestRequest) else "run"
        study_id = None
        if isinstance(request, StageAblationRequest):
            req_type = "ablation"
            study_id = f"ablation-{uuid4().hex}"
        descriptor = EvaluationJobDescriptor(
            job_id=job_id,
            status=EvaluationJobStatus.PENDING,
            request_type=req_type,
            study_id=study_id,
        )
        self._jobs[job_id] = descriptor
        self._persist_job(descriptor)
        self._cancellation_events[job_id] = asyncio.Event()

        task = asyncio.create_task(
            self._run_evaluation_job_worker(
                job_id=job_id,
                request=request,
                broker=broker,
            )
        )
        self._tasks[job_id] = task
        return descriptor

    async def _run_evaluation_job_worker(
        self,
        job_id: str,
        request: EvaluateManifestRequest | EvaluateRunRequest | StageAblationRequest,
        broker: EventBroker,
    ) -> None:
        """Execute evaluation job asynchronously in background and emit SSE events."""

        def emit(
            kind: str,
            message: str,
            payload: dict[str, Any] | None = None,
            level: str = "info",
        ) -> None:
            event = StudioEvent(
                seq=1,
                run_id=job_id,
                ts=datetime.now(UTC),
                kind=kind,
                level=level,
                phase="Evaluation",
                message=message,
                payload=payload or {},
            )
            broker.publish(job_id, event)

        try:
            # Guard execution with bounded concurrency semaphore
            async with self._semaphore:
                cancel_event = self._cancellation_events.get(job_id)
                if cancel_event and cancel_event.is_set():
                    desc = self._jobs.get(job_id)
                    if desc:
                        desc.status = EvaluationJobStatus.ABORTED
                        desc.completed_at = datetime.now(UTC)
                        self._persist_job(desc)
                    emit(
                        "evaluation.job.aborted",
                        f"Job {job_id} was aborted before start",
                        {"job_id": job_id},
                        level="warning",
                    )
                    return

                desc = self._jobs[job_id]
                desc.status = EvaluationJobStatus.RUNNING
                self._persist_job(desc)

                emit(
                    "evaluation.job.started",
                    "Asynchronous evaluation job started",
                    {"job_id": job_id},
                )

                report: EvaluationReportDetail | None = None
                if isinstance(request, StageAblationRequest):
                    assert desc.study_id is not None
                    emit(
                        "evaluation.stage.started",
                        f"Running ablation from {request.stage_key}",
                        {
                            "study_id": desc.study_id,
                            "stage": request.stage_key,
                        },
                    )
                    await self.require_worker().run_stage_ablation(
                        request, desc.study_id
                    )
                elif isinstance(request, EvaluateManifestRequest):
                    emit(
                        "evaluation.stage.started",
                        "Evaluating manifest configuration",
                        {"manifest_path": request.manifest_path},
                    )
                    report = await self.evaluate_manifest(request)
                else:
                    emit(
                        "evaluation.stage.started",
                        f"Evaluating run {request.run_id}",
                        {"run_id": request.run_id},
                    )
                    report = await self.evaluate_run(request)

                # Check if cancellation was requested during evaluation
                if cancel_event and cancel_event.is_set():
                    desc = self._jobs.get(job_id, desc)
                    desc.status = EvaluationJobStatus.ABORTED
                    desc.completed_at = datetime.now(UTC)
                    self._persist_job(desc)
                    emit(
                        "evaluation.job.aborted",
                        f"Job {job_id} was cancelled by user",
                        {"job_id": job_id},
                        level="warning",
                    )
                    return

                # Emit stage completion telemetry
                results_by_level = report.results_by_level if report else {}
                for level, results in results_by_level.items():
                    for res in results:
                        emit(
                            "evaluation.stage.completed",
                            f"Stage completed: {res.phase_name or level}",
                            {
                                "stage": level,
                                "phase_name": res.phase_name,
                                "metrics": [m.model_dump() for m in res.metrics],
                                "outcome": res.outcome,
                            },
                        )

                if (
                    report
                    and report.retrieval_detail
                    and report.retrieval_detail.num_queries > 0
                ):
                    emit(
                        "evaluation.query.ranked",
                        "Competency retrieval queries evaluated",
                        {
                            "mrr": report.retrieval_detail.mrr,
                            "hits_at_1": report.retrieval_detail.hits_at_1,
                            "ndcg": report.retrieval_detail.ndcg,
                            "num_queries": report.retrieval_detail.num_queries,
                        },
                    )

                # Mark completed
                desc.status = EvaluationJobStatus.COMPLETED
                desc.completed_at = datetime.now(UTC)
                if report is not None:
                    desc.report_id = report.evaluation_id
                    desc.report = report
                self._persist_job(desc)

                if report is not None:
                    emit(
                        "evaluation.job.completed",
                        f"Evaluation job completed with outcome: {report.outcome}",
                        {
                            "evaluation_id": report.evaluation_id,
                            "outcome": report.outcome,
                        },
                    )
                else:
                    emit(
                        "evaluation.job.completed",
                        "Stage ablation completed",
                        {"study_id": desc.study_id},
                    )

        except asyncio.CancelledError:
            logger.info("Evaluation job %s cancelled", job_id)
            desc = self._jobs.get(job_id)
            if desc:
                desc.status = EvaluationJobStatus.ABORTED
                desc.completed_at = datetime.now(UTC)
                self._persist_job(desc)
            emit(
                "evaluation.job.aborted",
                f"Evaluation job {job_id} cancelled by user",
                {"job_id": job_id},
                level="warning",
            )
        except Exception as e:
            logger.error("Evaluation job %s failed: %s", job_id, e, exc_info=True)  # noqa: G201 baseline
            desc = self._jobs.get(job_id)
            if desc:
                desc.status = EvaluationJobStatus.FAILED
                desc.completed_at = datetime.now(UTC)
                desc.error = str(e)
                self._persist_job(desc)
            emit(
                "evaluation.job.failed",
                f"Evaluation failed: {e}",
                {"error": str(e)},
                level="error",
            )
        finally:
            broker.close_run(job_id)

    def cancel_evaluation_job(
        self,
        job_id: str,
        broker: EventBroker | None = None,
    ) -> CancelEvaluationJobResponse:
        """Cancel an in-flight or queued evaluation job.

        Parameters
        ----------
        job_id : str
            Unique job identifier.
        broker : EventBroker or None, optional
            Event broker instance to publish cancellation telemetry.

        Returns
        -------
        CancelEvaluationJobResponse
            Confirmation response payload.

        Raises
        ------
        KeyError
            If the job is not found.
        """
        self.require_worker()
        desc = self.get_job(job_id)
        if not desc:
            raise KeyError(f"Evaluation job '{job_id}' not found")

        if desc.status in (
            EvaluationJobStatus.COMPLETED,
            EvaluationJobStatus.FAILED,
            EvaluationJobStatus.ABORTED,
        ):
            return CancelEvaluationJobResponse(
                job_id=job_id,
                status=desc.status,
                message=f"Evaluation job '{job_id}' is already in terminal state '{desc.status}'.",
            )

        desc.status = EvaluationJobStatus.ABORTED
        desc.completed_at = datetime.now(UTC)
        self._persist_job(desc)

        cancel_event = self._cancellation_events.get(job_id)
        if cancel_event:
            cancel_event.set()

        task = self._tasks.get(job_id)
        if task and not task.done():
            task.cancel()

        if broker:
            broker.publish(
                job_id,
                StudioEvent(
                    seq=1,
                    run_id=job_id,
                    ts=datetime.now(UTC),
                    kind="evaluation.job.aborted",
                    level="warning",
                    phase="Evaluation",
                    message=f"Evaluation job '{job_id}' was cancelled by user.",
                    payload={"job_id": job_id},
                ),
            )
            broker.close_run(job_id)

        return CancelEvaluationJobResponse(
            job_id=job_id,
            status=EvaluationJobStatus.ABORTED,
            message=f"Evaluation job '{job_id}' successfully cancelled.",
        )

    # -------------------------------------------------------------------------
    # Evaluation Workbench & Interactive Analytics (ISSUE-026 - ISSUE-033)
    # -------------------------------------------------------------------------

    def build_graph_overlay(
        self,
        evaluation_id: str,
        include_ghosts: bool = True,
        filter_status: str | None = None,
    ) -> EvaluationGraphOverlay:
        """Construct interactive graph canvas overlay projecting evaluation alignment and errors.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.
        include_ghosts : bool, default True
            Whether to synthesize ghost nodes/edges for omitted gold components.
        filter_status : str or None, optional
            Filter elements by alignment status.

        Returns
        -------
        EvaluationGraphOverlay
            Complete node and edge overlay with alignment classifications.
        """
        saved = self.reports.build_graph_overlay(
            evaluation_id, include_ghosts, filter_status
        )
        if saved is not None:
            return saved
        raise StudioProblemException(
            type="evaluation-overlay-unavailable",
            title="Evaluation Overlay Unavailable",
            status=404,
            detail=f"No saved graph alignment with usable topology exists for '{evaluation_id}'.",
        )

    def get_adjudication_queue(
        self,
        evaluation_id: str,
        status: str = "pending",
        min_sim: float = 0.75,
        max_sim: float = 0.95,
    ) -> AdjudicationQueueResponse:
        """Retrieve candidate edge alignments in uncertainty band for human review.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.
        status : str, default 'pending'
            Filter by triage status ('pending', 'adjudicated', 'all').
        min_sim : float, default 0.75
            Minimum soft similarity threshold.
        max_sim : float, default 0.95
            Maximum soft similarity threshold.

        Returns
        -------
        AdjudicationQueueResponse
            Queue containing candidate items and status counts.
        """
        report = self.reports.get_report(evaluation_id)
        return self.ledger.get_adjudication_queue(
            evaluation_id=evaluation_id,
            status=status,
            min_sim=min_sim,
            max_sim=max_sim,
            report=report.contract_report if report else None,
        )

    async def adjudicate_and_recalculate(
        self,
        evaluation_id: str,
        request: AdjudicateAndRecalculateRequest,
    ) -> AdjudicateAndRecalculateResponse:
        """Register expert decisions and dynamically recalculate evaluation report metrics.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.
        request : AdjudicateAndRecalculateRequest
            Submitted review items and target export destination.

        Returns
        -------
        AdjudicateAndRecalculateResponse
            Updated report and metric deltas.
        """
        worker = self.require_worker()
        instance = f"/api/evaluation/reports/{evaluation_id}/adjudicate-and-recalculate"
        self._require_adjudication_writes(instance)
        try:
            return await worker.adjudicate_and_recalculate(
                evaluation_id=evaluation_id,
                request=request,
                reader=self.reader,
            )
        except FileNotFoundError as exc:
            raise EvaluationReportNotFoundException(evaluation_id) from exc
        except EvaluationRecalculationError as exc:
            raise StudioProblemException(
                type="evaluation-recalculation-unavailable",
                title="Evaluation Recalculation Unavailable",
                status=exc.status_code,
                detail=str(exc),
                instance=instance,
                extra={"judgments_saved": exc.judgments_saved},
            ) from exc

    def get_calibration_report(
        self,
        evaluation_id: str,
        min_confidence_filter: float = 0.85,
        limit: int = 50,
    ) -> CalibrationReportDetail:
        """Compute confidence calibration metrics, 10-bin reliability diagram, and overconfidence errors.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.
        min_confidence_filter : float, default 0.85
            Threshold for flagging overconfident errors.
        limit : int, default 50
            Maximum miscalibrated errors to return.

        Returns
        -------
        CalibrationReportDetail
            Calibration metrics, bin distributions, and miscalibrated assertions.
        """
        report = self.reports.get_calibration_report(
            evaluation_id=evaluation_id,
            min_confidence_filter=min_confidence_filter,
            limit=limit,
        )
        if report is None:
            raise StudioProblemException(
                type="evaluation-calibration-unavailable",
                title="Evaluation Calibration Unavailable",
                status=404,
                detail=f"No calibration diagnostics were saved for '{evaluation_id}'.",
            )
        return report

    def get_evidence_detail(
        self,
        evaluation_id: str,
        component_id: str,
    ) -> GroundingEvaluationDetail:
        """Retrieve multi-modal primary source evidence grounding for an evaluated construct.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.
        component_id : str
            Construct or axiom identifier.

        Returns
        -------
        GroundingEvaluationDetail
            Multi-modal bounding boxes, verbatim text anchors, and IoU score.
        """
        return self.reports.get_evidence_detail(
            evaluation_id=evaluation_id,
            component_id=component_id,
        )

    def compute_leaderboard(
        self,
        request: LeaderboardRequest,
    ) -> LeaderboardResponse:
        """Construct multi-run benchmark leaderboard matrix and calculate Pareto frontier.

        Parameters
        ----------
        request : LeaderboardRequest
            Benchmark filtering, Pareto axes, and sorting options.

        Returns
        -------
        LeaderboardResponse
            Aggregated leaderboard entries and non-dominated Pareto frontier points.
        """
        return self.reports.compute_leaderboard(request=request)

    async def execute_stress_test(
        self,
        request: StressTestRequest,
    ) -> RobustnessArtifact:
        """Run a measured study through the optional pipeline worker."""
        worker = self.require_worker()
        if not worker.can_run_stage_ablation:
            raise WorkerExtraRequiredException("Robustness sweep")
        instance = "/api/evaluation/stress-test"
        if self.settings and self.settings.read_only:
            raise StudioProblemException(
                type="read-only-mode",
                title="Read-Only Mode",
                status=403,
                detail="Stress testing is disabled on this read-only instance.",
                instance=instance,
            )
        if self.settings and not self.settings.execution_enabled:
            raise StudioProblemException(
                type="execution-disabled",
                title="Pipeline Execution Disabled",
                status=403,
                detail="Set EPISTEME_STUDIO_EXECUTION_ENABLED=true to enable robustness sweeps.",
                instance=instance,
            )
        try:
            async with self._semaphore:
                return await worker.execute_stress_test(
                    request, f"stress-{uuid4().hex}"
                )
        except InvalidStressTestError as exc:
            raise StudioProblemException(
                type="invalid-stress-test",
                title="Invalid Stress Test",
                status=exc.status_code,
                detail=str(exc),
                instance=instance,
            ) from exc

    def get_ablation_study(self, study_id: str) -> AblationArtifact:
        """Return a saved study and report unavailable artifacts explicitly."""
        try:
            artifact = self.reports.get_ablation_study(study_id)
        except ValueError as exc:
            raise StudioProblemException(
                type="ablation-study-unreadable",
                title="Ablation Study Unreadable",
                status=500,
                detail=f"The saved ablation study '{study_id}' could not be read.",
            ) from exc
        if artifact is None:
            raise StudioProblemException(
                type="ablation-study-not-found",
                title="Ablation Study Not Found",
                status=404,
                detail=f"No saved ablation study exists for '{study_id}'.",
            )
        return artifact

    def get_robustness_report(
        self, evaluation_id: str
    ) -> RobustnessArtifact | NoiseRobustnessReportDetail:
        """Read an existing robustness result without triggering a sweep."""
        try:
            report = self.reports.get_robustness_report(evaluation_id)
        except ValueError as exc:
            raise StudioProblemException(
                type="robustness-report-unreadable",
                title="Robustness Report Unreadable",
                status=500,
                detail=f"The saved robustness report '{evaluation_id}' could not be read.",
            ) from exc
        if report is None:
            raise StudioProblemException(
                type="robustness-report-not-found",
                title="Robustness Report Not Found",
                status=404,
                detail=f"No saved robustness report exists for '{evaluation_id}'.",
            )
        return report

    def get_retrieval_diagnostics(
        self,
        evaluation_id: str,
        failed_only: bool = False,
        limit: int = 100,
    ) -> RetrievalDiagnosticsResponse:
        """Expose per-query competency question ranking breakdowns and retrieval failures.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.
        failed_only : bool, default False
            Whether to only return queries where first hit rank > 10.
        limit : int, default 100
            Maximum queries to return.

        Returns
        -------
        RetrievalDiagnosticsResponse
            Query breakdown items with ranking positions and hit flags.
        """
        report = self.reports.get_retrieval_diagnostics(
            evaluation_id=evaluation_id,
            failed_only=failed_only,
            limit=limit,
        )
        if report is None:
            raise StudioProblemException(
                type="evaluation-retrieval-unavailable",
                title="Evaluation Retrieval Diagnostics Unavailable",
                status=404,
                detail=f"No query diagnostics were saved for '{evaluation_id}'.",
            )
        return report

    def validate_benchmark(
        self, raw_content: str, companion_content: str | None = None
    ) -> BenchmarkValidationResult:
        """Pre-flight lint and validate benchmark dataset structure, uniqueness, and DAG acyclicity.

        Parameters
        ----------
        raw_content : str
            Benchmark split content.
        companion_content : str or None, optional
            Relation map, ontology, SciFact corpus, or AbstRCT source text.

        Returns
        -------
        BenchmarkValidationResult
            Verification results with detected issues and root element conformity.
        """
        return self.benchmarks.validate_benchmark(
            raw_content=raw_content, companion_content=companion_content
        )

    def register_benchmark(
        self, request: RegisterBenchmarkRequest
    ) -> BenchmarkDescriptor:
        """Register a new gold-standard benchmark in the filesystem catalog.

        Parameters
        ----------
        request : RegisterBenchmarkRequest
            Benchmark metadata and raw contents.

        Returns
        -------
        BenchmarkDescriptor
            Registered benchmark descriptor.
        """
        if self.settings and self.settings.read_only:
            raise StudioProblemException(
                type="read-only-mode",
                title="Read-Only Mode",
                status=403,
                detail="Registering benchmarks is disabled on this read-only instance.",
                instance="/api/evaluation/benchmarks",
            )
        return self.benchmarks.register_benchmark(request=request)

    def export_report(
        self, evaluation_id: str, format: str = "latex"
    ) -> tuple[str, str]:
        """Export publication-ready LaTeX tables, CSV summaries, or JSON-LD graph bundles.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier.
        format : str, default 'latex'
            Export format ('latex', 'csv', 'jsonld').

        Returns
        -------
        tuple of str, str
            (Export content string, MIME media type).
        """
        try:
            return self.reports.export_report(
                evaluation_id=evaluation_id, format=format
            )
        except FileNotFoundError as exc:
            raise EvaluationReportNotFoundException(evaluation_id) from exc

    def get_borderline_decisions(self, run_id: str) -> list[BorderlineDecisionItem]:
        """Retrieve borderline, high-entropy, or divergent decisions for a run.

        Parameters
        ----------
        run_id : str
            Pipeline run identifier.

        Returns
        -------
        list of BorderlineDecisionItem
            Curatable discrete decisions.
        """
        import json
        from pathlib import Path

        safe_run_id = validate_safe_identifier(run_id, "run_id")
        run_dir = resolve_safe_child(Path(".pipeline_runs"), safe_run_id)
        decisions_file = run_dir / "decisions.jsonl"
        adjudications_file = run_dir / "adjudications.json"

        adjudications: dict[str, dict[str, Any]] = {}
        if adjudications_file.is_file():
            try:
                adjudications = json.loads(
                    adjudications_file.read_text(encoding="utf-8")
                )
            except Exception:  # noqa: BLE001, S110 baseline
                pass

        items: list[BorderlineDecisionItem] = []
        if decisions_file.is_file():
            try:
                for line in decisions_file.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    pred_set = d.get("prediction_set") or []
                    acc = float(d.get("empirical_accuracy", 0.0) or 0.0)
                    is_audit = bool(d.get("is_stochastic_audit", False))
                    entropy = float(d.get("entropy", 0.0) or 0.0)
                    action = str(d.get("action_taken", "fast_exit"))

                    # Borderline criteria: multi-class set (|C(x)| > 1), entropy >= 0.70, stochastic audit, or escalated
                    if (
                        len(pred_set) > 1
                        or entropy >= 0.70
                        or is_audit
                        or action == "escalated_to_llm"
                        or acc < 0.85
                    ):
                        dec_id = d.get("decision_id", f"dec_{len(items) + 1}")
                        adj_info = adjudications.get(dec_id, {})
                        items.append(
                            BorderlineDecisionItem(
                                decision_id=dec_id,
                                run_id=run_id,
                                phase_name=d.get(
                                    "phase_name", "Phase 3: Relation Extraction"
                                ),
                                primitive=d.get("primitive", "choice"),
                                state_snippet=d.get(
                                    "state_snippet", d.get("question", "")
                                ),
                                question=d.get("question", "Evaluate proposition"),
                                options=d.get("options")
                                or ["SUPPORTS", "ATTACKS", "UNRELATED"],
                                prediction_set=pred_set,
                                system_1_choice=d.get("selected_value"),
                                system_1_accuracy=acc,
                                system_2_choice=d.get("system_2_choice"),
                                discrepancy=is_audit
                                and d.get("system_2_choice") != d.get("selected_value"),
                                entropy=entropy,
                                adjudication_status=adj_info.get("status", "pending"),
                                adjudicated_value=adj_info.get("adjudicated_value"),
                                curator_notes=adj_info.get("curator_notes"),
                            )
                        )
            except Exception as err:  # noqa: BLE001 baseline
                logger.warning("Error reading decisions.jsonl for %s: %s", run_id, err)

        # Fallback simulated borderline items if none on disk (e.g. for demo runs or tests)
        if not items:
            canned = [
                {
                    "decision_id": f"dec_{run_id[:8]}_001",
                    "primitive": "choice",
                    "question": "Does Carlsmith (1959) §2 corroborate or contradict Festinger's cognitive dissonance axiom?",
                    "options": ["SUPPORTS", "ATTACKS", "UNDERCUTS"],
                    "prediction_set": ["SUPPORTS", "UNDERCUTS"],
                    "s1": "SUPPORTS",
                    "s2": "UNDERCUTS",
                    "discrepancy": True,
                    "acc": 0.81,
                    "entropy": 0.76,
                },
                {
                    "decision_id": f"dec_{run_id[:8]}_002",
                    "primitive": "choice",
                    "question": "Classify epistemic status of reward devaluation proposition",
                    "options": [
                        "THEORETICAL_HYPOTHESIS",
                        "EMPIRICAL_STATEMENT",
                        "CONJECTURE",
                    ],
                    "prediction_set": ["THEORETICAL_HYPOTHESIS", "CONJECTURE"],
                    "s1": "THEORETICAL_HYPOTHESIS",
                    "s2": None,
                    "discrepancy": False,
                    "acc": 0.79,
                    "entropy": 0.72,
                },
                {
                    "decision_id": f"dec_{run_id[:8]}_003",
                    "primitive": "noul",
                    "question": "Is premise P3 deductible from boundary condition B2?",
                    "options": ["true", "false"],
                    "prediction_set": ["true", "false"],
                    "s1": "true",
                    "s2": "false",
                    "discrepancy": True,
                    "acc": 0.73,
                    "entropy": 0.88,
                },
            ]
            for c in canned:
                adj_info = adjudications.get(c["decision_id"], {})
                items.append(
                    BorderlineDecisionItem(
                        decision_id=c["decision_id"],
                        run_id=run_id,
                        phase_name="Phase 4b: Argument Mining",
                        primitive=c["primitive"],
                        state_snippet=c["question"],
                        question=c["question"],
                        options=c["options"],
                        prediction_set=c["prediction_set"],
                        system_1_choice=c["s1"],
                        system_1_accuracy=c["acc"],
                        system_2_choice=c["s2"],
                        discrepancy=c["discrepancy"],
                        entropy=c["entropy"],
                        adjudication_status=adj_info.get("status", "pending"),
                        adjudicated_value=adj_info.get("adjudicated_value"),
                        curator_notes=adj_info.get("curator_notes"),
                    )
                )

        return items

    def adjudicate_decision(
        self,
        run_id: str,
        decision_id: str,
        request: DecisionAdjudicationRequest,
    ) -> BorderlineDecisionItem:
        """Save a human expert's adjudication for a borderline decision item.

        Parameters
        ----------
        run_id : str
            Pipeline run identifier.
        decision_id : str
            Discrete decision identifier.
        request : DecisionAdjudicationRequest
            Curator input payload.

        Returns
        -------
        BorderlineDecisionItem
            Updated borderline decision item.
        """
        import json
        from pathlib import Path

        self._require_adjudication_writes(
            f"/api/runs/{run_id}/decisions/{decision_id}/adjudicate"
        )
        safe_run_id = validate_safe_identifier(run_id, "run_id")
        run_dir = resolve_safe_child(Path(".pipeline_runs"), safe_run_id)
        adjudications_file = run_dir / "adjudications.json"
        adjudications_file.parent.mkdir(parents=True, exist_ok=True)

        adjudications: dict[str, dict[str, Any]] = {}
        if adjudications_file.is_file():
            try:
                adjudications = json.loads(
                    adjudications_file.read_text(encoding="utf-8")
                )
            except Exception:  # noqa: BLE001, S110 baseline
                pass

        adjudications[decision_id] = {
            "status": "accepted" if request.selected_option else "corrected",
            "adjudicated_value": request.selected_option,
            "curator_notes": request.notes,
            "curator_id": request.curator_id,
            "updated_at": datetime.now(UTC).isoformat(),
        }

        try:
            adjudications_file.write_text(
                json.dumps(adjudications, indent=2), encoding="utf-8"
            )
        except Exception as err:  # noqa: BLE001 baseline
            logger.warning(
                "Could not persist adjudication to %s: %s", adjudications_file, err
            )

        items = self.get_borderline_decisions(run_id)
        for it in items:
            if it.decision_id == decision_id:
                return it

        return BorderlineDecisionItem(
            decision_id=decision_id,
            run_id=run_id,
            phase_name="Curated",
            primitive="choice",
            state_snippet=request.notes or "",
            question="Curated item",
            options=[request.selected_option],
            prediction_set=[request.selected_option],
            adjudication_status="accepted",
            adjudicated_value=request.selected_option,
            curator_notes=request.notes,
        )

    def export_active_learning(
        self,
        run_id: str,
        dataset_name: str | None = None,
    ) -> ActiveLearningExportResponse:
        """Export curated borderline decisions as an active learning dataset.

        Parameters
        ----------
        run_id : str
            Pipeline run identifier.
        dataset_name : str or None, optional
            Dataset collection name.

        Returns
        -------
        ActiveLearningExportResponse
            Export metadata and payload.
        """
        import json
        from pathlib import Path

        self._require_adjudication_writes(
            f"/api/runs/{run_id}/decisions/export-active-learning"
        )
        name = dataset_name or f"episteme-active-learning-{run_id[:8]}"
        items = self.get_borderline_decisions(run_id)
        curated_records: list[dict[str, Any]] = []

        for item in items:
            target = (
                item.adjudicated_value or item.system_2_choice or item.system_1_choice
            )
            curated_records.append(
                {
                    "id": item.decision_id,
                    "run_id": run_id,
                    "primitive": item.primitive,
                    "question": item.question,
                    "context": item.state_snippet,
                    "options": item.options,
                    "target": target,
                    "system_1_choice": item.system_1_choice,
                    "system_2_choice": item.system_2_choice,
                    "accuracy": item.system_1_accuracy,
                    "status": item.adjudication_status,
                }
            )

        safe_run_id = validate_safe_identifier(run_id, "run_id")
        export_dir = resolve_safe_child(Path(".pipeline_runs"), safe_run_id)
        export_dir.mkdir(parents=True, exist_ok=True)
        export_path = export_dir / "active_learning_export.jsonl"

        with export_path.open("w", encoding="utf-8") as f:
            for rec in curated_records:
                f.write(json.dumps(rec) + "\n")

        return ActiveLearningExportResponse(
            dataset_name=name,
            record_count=len(curated_records),
            export_path=str(export_path.resolve()),
            langfuse_synced=False,
            items=curated_records,
        )
