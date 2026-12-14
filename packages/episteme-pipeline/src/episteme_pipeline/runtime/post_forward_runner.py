"""Generic post-forward stage runner replacing hardcoded refinement branching."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import (
    ArtifactReportEntry,
    RunManifest,
    RunPhaseRecord,
    RunReport,
    RunStatus,
)

from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    ArtifactExecutionContext,
)
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.events import (
    ContextualEventEmitter,
    EventEmitter,
    PhaseReused,
    RunFailed,
    use_event_emitter,
)
from episteme_pipeline.protocols.post_forward import PostForwardStage
from episteme_pipeline.runtime.manifest_tracker import (
    ManifestTracker,
    artifact_kind_str,
    increment_count,
)

if TYPE_CHECKING:
    from episteme_pipeline.protocols.artifact_store import ArtifactStoreProtocol
    from episteme_pipeline.protocols.manifest_store import ManifestStoreProtocol
    from episteme_pipeline.runtime.hydration_service import RunHydrationService
    from episteme_pipeline.runtime.projection_coordinator import ProjectionCoordinator

logger = logging.getLogger(__name__)


@runtime_checkable
class _NamedPostForwardStage(Protocol):
    """Optional protocol for stages exposing a human-readable telemetry phase label."""

    phase_display_name: str


class PostForwardRunner:
    """Uniformly executes ordered :class:`PostForwardStage` plugins after forward DAG completion.

    Parameters
    ----------
    config : PipelineConfig
        Active pipeline configuration.
    manifest_store : ManifestStoreProtocol
        Run manifest persistence store.
    artifact_store : ArtifactStoreProtocol
        Artifact persistence store.
    hydration_service : RunHydrationService
        Service hydrating parent-chain delta artifacts on stage cache hits.
    projection_coordinator : ProjectionCoordinator
        Service projecting latest delta overlays and sidecars.
    event_emitter : EventEmitter
        Domain event emitter.
    """

    def __init__(
        self,
        *,
        config: PipelineConfig,
        manifest_store: ManifestStoreProtocol,
        artifact_store: ArtifactStoreProtocol,
        hydration_service: RunHydrationService,
        projection_coordinator: ProjectionCoordinator,
        event_emitter: EventEmitter,
    ) -> None:
        self.config = config
        self.manifest_store = manifest_store
        self.artifact_store = artifact_store
        self.hydration_service = hydration_service
        self.projection_coordinator = projection_coordinator
        self.event_emitter = event_emitter

    @staticmethod
    def compute_stage_lineage_fingerprint(
        *,
        stage: PostForwardStage,
        config: PipelineConfig,
        manifest: RunManifest,
        upstream_collection: ArtifactCollection,
    ) -> str:
        """Compute deterministic SHA-256 lineage fingerprint for a post-forward stage.

        Derives the stage lineage hash directly from ``stage`` and ``config``
        (``stage.fingerprint()``, ``ManifestTracker.component_fingerprints_for(stage)``,
        and ``stage.config_fingerprint(config)``) plus upstream inputs and artifacts,
        without scraping ``manifest.method_fingerprints`` by string prefix.

        Parameters
        ----------
        stage : PostForwardStage
            Post-forward stage instance whose dependencies are hashed.
        config : PipelineConfig
            Active pipeline configuration.
        manifest : RunManifest
            Current run manifest supplying ``input_fingerprint``.
        upstream_collection : ArtifactCollection
            Collection entering this post-forward stage.

        Returns
        -------
        str
            Deterministic lineage hash.
        """
        stage_key = stage.stage_key
        stage_cfg_fp = stage.config_fingerprint(config)
        if stage_cfg_fp is None:
            stage_cfg_fp = manifest.phase_config_fingerprints.get(stage_key)
        return stable_fingerprint(
            {
                "stage_key": stage_key,
                "input_fingerprint": manifest.input_fingerprint,
                "stage_fingerprint": stage.fingerprint(),
                "component_fingerprints": ManifestTracker.component_fingerprints_for(
                    stage
                ),
                "config_fingerprint": stage_cfg_fp,
                "upstream_fingerprint": ManifestTracker.fingerprint_collection(
                    upstream_collection
                ),
            }
        )

    async def run_stages(
        self,
        *,
        stages: Sequence[PostForwardStage],
        run_id: str,
        pipeline_input: PipelineInput,
        forward_collection: ArtifactCollection,
        manifest: RunManifest,
        report: RunReport,
        prior_artifacts: ArtifactCollection | None,
        prior_manifest: RunManifest | None,
    ) -> ArtifactCollection:
        """Execute all enabled ``stages`` sequentially over ``forward_collection``.

        Parameters
        ----------
        stages : Sequence of PostForwardStage
            Ordered post-forward stages to evaluate.
        run_id : str
            Active execution run identifier.
        pipeline_input : PipelineInput
            Pipeline input carrying sources, metadata, and curation ledger.
        forward_collection : ArtifactCollection
            Cumulative artifact collection produced by the forward workflow DAG.
        manifest : RunManifest
            Active run manifest updated with ``post_forward_lineage_fingerprints``.
        report : RunReport
            Active run report updated with delta artifacts and phase records.
        prior_artifacts : ArtifactCollection or None
            Optional prior-run artifact collection for resume lineage.
        prior_manifest : RunManifest or None
            Optional prior-run manifest for resume lineage.

        Returns
        -------
        ArtifactCollection
            Cumulative artifact collection after all enabled stages complete.
        """
        current_collection = forward_collection
        for stage in stages:
            if not stage.is_enabled(self.config):
                continue
            current_collection = await self._run_single_stage(
                stage=stage,
                run_id=run_id,
                pipeline_input=pipeline_input,
                upstream_collection=current_collection,
                manifest=manifest,
                report=report,
                prior_artifacts=prior_artifacts,
                prior_manifest=prior_manifest,
            )
        return current_collection

    async def _run_single_stage(
        self,
        *,
        stage: PostForwardStage,
        run_id: str,
        pipeline_input: PipelineInput,
        upstream_collection: ArtifactCollection,
        manifest: RunManifest,
        report: RunReport,
        prior_artifacts: ArtifactCollection | None,
        prior_manifest: RunManifest | None,
    ) -> ArtifactCollection:
        """Execute or reuse a single ``PostForwardStage``."""
        stage_key = stage.stage_key
        stage_lineage_fp = self.compute_stage_lineage_fingerprint(
            stage=stage,
            config=self.config,
            manifest=manifest,
            upstream_collection=upstream_collection,
        )

        if (
            self.config.execution.allow_phase_reuse
            and self.config.execution.allow_artifact_hydration
            and prior_manifest is not None
            and prior_manifest.status == RunStatus.COMPLETED
            and prior_manifest.post_forward_lineage_fingerprints.get(stage_key)
            == stage_lineage_fp
            and prior_manifest.phase_config_fingerprints.get(stage_key)
            == manifest.phase_config_fingerprints.get(stage_key)
        ):
            prior_stage_records = [
                rec
                for rec in prior_manifest.phase_records
                if rec.phase_key == stage_key
            ]
            if all(rec.status == RunStatus.COMPLETED for rec in prior_stage_records):
                reused_stage_artifacts: list[Any] = []
                stage_artifacts_complete = True
                if prior_stage_records:
                    stage_phase_names = {rec.phase_name for rec in prior_stage_records}
                    chain_artifacts = (
                        await self.hydration_service.collect_parent_chain_artifacts(
                            prior_manifest.run_id
                        )
                    )
                    reused_stage_artifacts = (
                        self.hydration_service.dedup_chain_artifacts(
                            chain_artifacts,
                            allowed_phase_names=stage_phase_names,
                            phase_order=self.hydration_service.phase_order_map(
                                prior_manifest
                            ),
                            preserve_per_phase=True,
                        )
                    )
                    expected_ids = {
                        aid
                        for rec in prior_stage_records
                        for aid in (rec.output_artifact_ids or rec.artifact_ids or [])
                    }
                    loaded_ids = {art.artifact_id for art in reused_stage_artifacts}
                    stage_artifacts_complete = expected_ids.issubset(loaded_ids)

                if stage_artifacts_complete:
                    for rec in prior_stage_records:
                        copied_rec = rec.model_copy(update={"reused": True})
                        manifest.phase_records.append(copied_rec)
                        self.event_emitter.emit(
                            PhaseReused(
                                phase_name=copied_rec.phase_name,
                                source_run_id=prior_manifest.run_id,
                                artifact_count=len(copied_rec.artifact_ids or []),
                                run_id=run_id,
                                phase=copied_rec.phase_name,
                            )
                        )
                    reused_max_pass = max(
                        (rec.refinement_pass for rec in prior_stage_records),
                        default=0,
                    )
                    if reused_max_pass > manifest.refinement_pass:
                        manifest.refinement_pass = reused_max_pass
                    elif (
                        not prior_stage_records
                        and prior_manifest.refinement_pass > manifest.refinement_pass
                    ):
                        manifest.refinement_pass = prior_manifest.refinement_pass
                    manifest.post_forward_lineage_fingerprints[stage_key] = (
                        stage_lineage_fp
                    )
                    report.phase_records = list(manifest.phase_records)
                    report.manifest = manifest

                    for art in reused_stage_artifacts:
                        kind_str = artifact_kind_str(art.kind)
                        increment_count(report.artifact_counts_by_kind, kind_str)
                        increment_count(report.artifact_counts_by_phase, art.phase_name)
                        increment_count(report.reused_artifact_counts_by_kind, kind_str)
                        increment_count(
                            report.reused_artifact_counts_by_phase, art.phase_name
                        )
                        report.artifact_entries.append(
                            ArtifactReportEntry(
                                artifact_id=art.artifact_id,
                                identity_key=art.identity_key or art.artifact_id,
                                kind=kind_str,
                                phase_name=art.phase_name,
                                run_id=art.run_id,
                                reused=True,
                            )
                        )

                    if reused_stage_artifacts:
                        await self.projection_coordinator.project_latest_overlays(
                            reused_stage_artifacts, batch_size=500
                        )

                    return ArtifactCollection(
                        upstream_collection.history + reused_stage_artifacts
                    )

        stage_context = ArtifactExecutionContext(
            run_id=run_id,
            manifest=manifest,
            pipeline_input=pipeline_input,
            previous=upstream_collection,
            lineage_fingerprint=stage_lineage_fp,
            prior_artifacts=prior_artifacts,
            prior_manifest=prior_manifest,
        )
        phase_label = (
            stage.phase_display_name
            if isinstance(stage, _NamedPostForwardStage)
            else stage_key
        )
        stage_emitter = ContextualEventEmitter(
            self.event_emitter,
            defaults={"run_id": run_id, "phase": phase_label},
        )
        stage_started_at = datetime.now(UTC)
        prior_record_count = len(manifest.phase_records)
        try:
            with use_event_emitter(stage_emitter):
                updated_collection = await stage.run(upstream_collection, stage_context)
                upstream_ids = {art.artifact_id for art in upstream_collection.history}
                new_stage_artifacts = [
                    art
                    for art in updated_collection.history
                    if art.artifact_id not in upstream_ids
                ]
                if self.config.execution.should_persist_artifacts(stage_key):
                    for art in new_stage_artifacts:
                        await self.artifact_store.write_artifact(art)

                await self.projection_coordinator.project_latest_overlays(
                    updated_collection.history,
                    exclude_ids=upstream_ids,
                    batch_size=500,
                )
        except Exception as exc:
            logger.exception("Post-forward stage '%s' failed", stage_key)
            fail_time = datetime.now(UTC)
            manifest.status = RunStatus.FAILED
            manifest.completed_at = fail_time
            report.status = RunStatus.FAILED
            report.completed_at = fail_time
            report.phase_records = list(manifest.phase_records)
            report.manifest = manifest
            total_run_duration = (
                (manifest.completed_at - report.started_at).total_seconds()
                if report.started_at and manifest.completed_at
                else 0.0
            )
            self.event_emitter.emit(
                RunFailed(
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    duration_seconds=total_run_duration,
                    run_id=run_id,
                )
            )
            self.event_emitter.flush()
            report.observer_telemetry = self.event_emitter.get_observer_telemetry()
            manifest.observer_telemetry = report.observer_telemetry
            if self.config.execution.persist_run_manifests:
                self.manifest_store.write_manifest(manifest)
            raise

        manifest.post_forward_lineage_fingerprints[stage_key] = stage_lineage_fp
        stage_recorded = any(
            rec.phase_key == stage_key
            for rec in manifest.phase_records[prior_record_count:]
        )
        if not stage_recorded and new_stage_artifacts:
            grouped: dict[str, list[Any]] = {}
            for art in new_stage_artifacts:
                grouped.setdefault(art.phase_name, []).append(art)
            cfg_fp = manifest.phase_config_fingerprints.get(stage_key)
            next_ordinal = (
                max(
                    (rec.phase_ordinal for rec in manifest.phase_records),
                    default=0,
                )
                + 1
            )
            for art_phase_name, phase_arts in grouped.items():
                phase_ids = [a.artifact_id for a in phase_arts]
                manifest.phase_records.append(
                    RunPhaseRecord(
                        phase_name=art_phase_name,
                        ordinal=next_ordinal,
                        phase_key=stage_key,
                        status=RunStatus.COMPLETED,
                        started_at=stage_started_at,
                        completed_at=datetime.now(UTC),
                        config_fingerprint=str(cfg_fp) if cfg_fp is not None else None,
                        input_fingerprint=stage_lineage_fp,
                        output_fingerprint=ManifestTracker.fingerprint_collection(
                            ArtifactCollection(phase_arts)
                        ),
                        input_artifact_ids=[
                            a.artifact_id for a in upstream_collection.history
                        ],
                        output_artifact_ids=phase_ids,
                        artifact_ids=phase_ids,
                        refinement_pass=max(
                            (a.provenance.refinement_pass for a in phase_arts),
                            default=0,
                        ),
                    )
                )
                next_ordinal += 1
        for rec in manifest.phase_records:
            if rec.phase_key == stage_key and rec.input_fingerprint is None:
                rec.input_fingerprint = stage_lineage_fp
        report.phase_records = list(manifest.phase_records)
        report.manifest = manifest

        ManifestTracker.record_new_artifacts_in_report(report, new_stage_artifacts)
        return updated_collection
