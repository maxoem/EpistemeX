"""Parent-chain artifact hydration and deterministic deduplication service."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import (
    ArtifactReportEntry,
    InvalidationDecision,
    RunManifest,
)
from episteme_contracts.schema import SchemaConfig

from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    EpistemicStateView,
)
from episteme_pipeline.runtime.manifest_tracker import artifact_kind_str

if TYPE_CHECKING:
    from episteme_pipeline.protocols.artifact_store import ArtifactStoreProtocol
    from episteme_pipeline.protocols.manifest_store import ManifestStoreProtocol
    from episteme_pipeline.runtime.workflow_dag import WorkflowDAG, WorkflowNode


class RunHydrationService:
    """Single-responsibility service walking parent-run chains and hydrating artifacts.

    Parameters
    ----------
    workflow : WorkflowDAG
        Declarative forward workflow DAG.
    manifest_store : ManifestStoreProtocol
        Run manifest persistence store.
    artifact_store : ArtifactStoreProtocol
        Artifact persistence store.
    """

    def __init__(
        self,
        *,
        workflow: WorkflowDAG,
        manifest_store: ManifestStoreProtocol,
        artifact_store: ArtifactStoreProtocol,
    ) -> None:
        self.workflow = workflow
        self.manifest_store = manifest_store
        self.artifact_store = artifact_store

    async def hydrate_previous_collection(
        self,
        phase_number: int = 1,
        source_run_id: str | None = None,
        wanted_phase_names: set[str] | None = None,
    ) -> ArtifactCollection | None:
        """Rebuild the artifact collection expected by ``phase_number``.

        Walks the parent-run chain nearest-first so reused artifacts from
        ancestor runs are recovered without re-persisting them on every hop.

        Parameters
        ----------
        phase_number : int, default 1
            The 1-based index of the phase to hydrate up to.
        source_run_id : str or None, optional
            Specific run ID to hydrate artifacts from; defaults to latest run.
        wanted_phase_names : set of str or None, optional
            Explicit set of phase names to hydrate. When ``None``, defaults to
            all phases strictly preceding ``phase_number``.

        Returns
        -------
        ArtifactCollection or None
            Hydrated artifact collection, or ``None`` if no matching artifacts exist.
        """
        if phase_number <= 1 and wanted_phase_names is None:
            return None
        run_id = source_run_id
        if run_id is None:
            latest = self.manifest_store.latest_manifest()
            if latest is None:
                return None
            run_id = latest.run_id

        if wanted_phase_names is None:
            wanted_phase_names = {
                self.workflow.nodes[idx - 1].name for idx in range(1, phase_number)
            }
        chain_artifacts = await self.collect_parent_chain_artifacts(run_id)
        source_manifest = self.manifest_store.read_manifest(run_id)
        all_artifacts = self.dedup_chain_artifacts(
            chain_artifacts,
            allowed_phase_names=wanted_phase_names,
            phase_order=self.phase_order_map(source_manifest),
            preserve_per_phase=True,
        )
        if not all_artifacts:
            return None
        return ArtifactCollection(all_artifacts)

    @staticmethod
    def build_phase_input(
        *,
        entry: WorkflowNode,
        pipeline_input: PipelineInput,
        previous: ArtifactCollection | None,
        schema: SchemaConfig | None = None,
    ) -> Any:
        """Build the phase-specific input expected by ``entry.runner``.

        Parameters
        ----------
        entry : WorkflowNode
            Phase node to build input for.
        pipeline_input : PipelineInput
            Original pipeline invocation input.
        previous : ArtifactCollection or None
            Artifact collection accumulated by preceding phases.
        schema : SchemaConfig or None, optional
            Active schema configuration forwarded to :class:`EpistemicStateView`
            hydration.

        Returns
        -------
        Any
            Input payload or artifact view appropriate for the phase.
        """
        if entry.input_view is None:
            return pipeline_input
        collection = previous or ArtifactCollection([])
        if isinstance(entry.input_view, type) and issubclass(
            entry.input_view, EpistemicStateView
        ):
            return entry.input_view.from_collection(collection, schema=schema)
        return entry.input_view.from_collection(collection)

    async def reused_artifact_entries(
        self,
        decision: InvalidationDecision,
        reused_phase_names: set[str],
    ) -> list[ArtifactReportEntry]:
        """Build report entries for artifacts reused from a prior run.

        Parameters
        ----------
        decision : InvalidationDecision
            Cache invalidation decision.
        reused_phase_names : set of str
            Display names of phases selected for reuse.

        Returns
        -------
        list of ArtifactReportEntry
            Report entries for reused artifacts.
        """
        if not decision.resume_point.run_id or not decision.reused_phase_ordinals:
            return []

        source_manifest = self.manifest_store.read_manifest(
            decision.resume_point.run_id
        )
        if source_manifest is None:
            return []

        source_phase_names = {
            record.phase_name for record in source_manifest.phase_records
        }
        matched_names = reused_phase_names & source_phase_names
        if not matched_names:
            return []

        chain_artifacts = await self.collect_parent_chain_artifacts(
            decision.resume_point.run_id
        )
        artifacts = self.dedup_chain_artifacts(
            chain_artifacts,
            allowed_phase_names=matched_names,
            phase_order=self.phase_order_map(source_manifest),
        )

        return [
            ArtifactReportEntry(
                artifact_id=artifact.artifact_id,
                identity_key=artifact.identity_key or artifact.artifact_id,
                kind=artifact_kind_str(artifact.kind),
                phase_name=artifact.phase_name,
                run_id=artifact.run_id,
                reused=True,
            )
            for artifact in artifacts
        ]

    async def collect_parent_chain_artifacts(self, run_id: str) -> list[Any]:
        """Load persisted artifact envelopes across ``run_id`` and its parent chain.

        Parameters
        ----------
        run_id : str
            Starting run identifier.

        Returns
        -------
        list of Any
            Raw artifact envelopes ordered from ``run_id`` outward through ancestors.
        """
        all_artifacts = list(await self.artifact_store.list_run_artifacts(run_id))
        visited_runs = {run_id}
        manifest = self.manifest_store.read_manifest(run_id)
        if manifest:
            current_parent = manifest.parent_run_id
            while current_parent and current_parent not in visited_runs:
                visited_runs.add(current_parent)
                all_artifacts.extend(
                    await self.artifact_store.list_run_artifacts(current_parent)
                )
                parent_manifest = self.manifest_store.read_manifest(current_parent)
                if parent_manifest is None:
                    break
                current_parent = parent_manifest.parent_run_id
        return all_artifacts

    def phase_order_map(self, manifest: RunManifest | None = None) -> dict[str, int]:
        """Build a mapping from phase display name to workflow execution ordinal.

        Parameters
        ----------
        manifest : RunManifest or None, optional
            Optional run manifest supplying historical or post-forward phase records.

        Returns
        -------
        dict of str to int
            Mapping from ``phase_name`` to 1-based execution ordinal.
        """
        order: dict[str, int] = {node.name: node.index for node in self.workflow.nodes}
        if manifest is not None:
            for rec in manifest.phase_records:
                order.setdefault(rec.phase_name, rec.phase_ordinal)
        return order

    @staticmethod
    def dedup_chain_artifacts(
        chain_artifacts: Sequence[Any],
        *,
        allowed_phase_names: set[str] | None = None,
        phase_order: dict[str, int] | None = None,
        preserve_per_phase: bool = False,
    ) -> list[Any]:
        """Deduplicate parent-chain artifacts deterministically.

        Preserves child-run precedence over parent runs while preferring higher
        ``provenance.refinement_pass`` and later workflow ordinals when multiple
        forward versions exist within the same ``run_id``.

        Parameters
        ----------
        chain_artifacts : Sequence of Any
            Artifact envelopes collected from child to parent runs.
        allowed_phase_names : set of str or None, optional
            Optional phase-name filter applied prior to identity deduplication.
        phase_order : dict of str to int or None, optional
            Optional mapping from ``phase_name`` to workflow ordinal used to rank
            same-pass forward updates and order per-phase hydration output.
        preserve_per_phase : bool, default False
            When ``True``, retains one latest envelope per ``(phase_name, identity_key)``
            sorted in topological phase and pass order.

        Returns
        -------
        list of Any
            Deduplicated artifact envelopes ordered deterministically.
        """
        if preserve_per_phase:
            per_phase_unique: dict[tuple[str, str], Any] = {}
            for art in chain_artifacts:
                if (
                    allowed_phase_names is not None
                    and art.phase_name not in allowed_phase_names
                ):
                    continue
                ident = art.identity_key or art.artifact_id
                dedup_key = (art.phase_name, ident)
                existing = per_phase_unique.get(dedup_key)
                if existing is None:
                    per_phase_unique[dedup_key] = art
                    continue
                if art.run_id == existing.run_id and (
                    art.provenance.refinement_pass,
                    art.artifact_id,
                ) > (
                    existing.provenance.refinement_pass,
                    existing.artifact_id,
                ):
                    per_phase_unique[dedup_key] = art
            return sorted(
                per_phase_unique.values(),
                key=lambda a: (
                    a.provenance.refinement_pass,
                    phase_order.get(a.phase_name, 10**9)
                    if phase_order is not None
                    else 0,
                    a.identity_key or a.artifact_id,
                    a.artifact_id,
                ),
            )

        unique_artifacts: dict[str, Any] = {}
        for art in chain_artifacts:
            if (
                allowed_phase_names is not None
                and art.phase_name not in allowed_phase_names
            ):
                continue
            key = art.identity_key or art.artifact_id
            existing = unique_artifacts.get(key)
            if existing is None:
                unique_artifacts[key] = art
                continue
            art_phase_rank = (
                phase_order.get(art.phase_name, -1) if phase_order is not None else 0
            )
            existing_phase_rank = (
                phase_order.get(existing.phase_name, -1)
                if phase_order is not None
                else 0
            )
            if art.run_id == existing.run_id and (
                art.provenance.refinement_pass,
                art_phase_rank,
                art.artifact_id,
            ) > (
                existing.provenance.refinement_pass,
                existing_phase_rank,
                existing.artifact_id,
            ):
                unique_artifacts[key] = art
        return [unique_artifacts[key] for key in sorted(unique_artifacts)]

    async def get_run_artifacts_raw(self, run_id: str) -> list[Any]:
        """Retrieve all artifacts visible from ``run_id``, walking parent-run chains.

        Parameters
        ----------
        run_id : str
            Starting run identifier.

        Returns
        -------
        list of Any
            Deduplicated artifact envelopes ordered deterministically by identity key.
        """
        chain_artifacts = await self.collect_parent_chain_artifacts(run_id)
        manifest = self.manifest_store.read_manifest(run_id)
        return self.dedup_chain_artifacts(
            chain_artifacts,
            phase_order=self.phase_order_map(manifest),
        )

    @staticmethod
    def collect_run_artifact_entries(
        artifacts: list[Any],
        manifest: RunManifest | None,
        run_id: str,
        *,
        phase_name: str | None = None,
        kind: str | None = None,
    ) -> list[ArtifactReportEntry]:
        """Collect and tag :class:`ArtifactReportEntry` items indicating reuse status.

        Parameters
        ----------
        artifacts : list of Any
            Artifact envelopes to process.
        manifest : RunManifest or None
            Associated run manifest containing phase records.
        run_id : str
            Current run identifier.
        phase_name : str or None, optional
            Filter for specific phase name.
        kind : str or None, optional
            Filter for specific artifact kind.

        Returns
        -------
        list of ArtifactReportEntry
            Processed and tagged artifact report entries.
        """
        entries: list[ArtifactReportEntry] = []
        for a in artifacts:
            if phase_name is not None and a.phase_name != phase_name:
                continue

            kind_str = artifact_kind_str(a.kind)
            if kind is not None and kind_str != kind:
                continue

            is_reused = False
            if a.run_id != run_id:
                is_reused = True
            elif manifest is not None:
                for rec in manifest.phase_records:
                    if rec.reused and a.artifact_id in rec.artifact_ids:
                        is_reused = True
                        break
                else:
                    for rec in manifest.phase_records:
                        if (
                            rec.phase_name == a.phase_name
                            and rec.reused
                            and not rec.artifact_ids
                        ):
                            is_reused = True
                            break

            entries.append(
                ArtifactReportEntry(
                    artifact_id=a.artifact_id,
                    identity_key=a.identity_key or a.artifact_id,
                    kind=kind_str,
                    phase_name=a.phase_name,
                    run_id=a.run_id,
                    reused=is_reused,
                )
            )
        return entries

    async def get_run_artifacts(
        self,
        run_id: str,
        *,
        phase_name: str | None = None,
        kind: str | None = None,
    ) -> list[ArtifactReportEntry]:
        """Retrieve all report-level artifact entries associated with a run.

        Parameters
        ----------
        run_id : str
            Unique run identifier.
        phase_name : str or None, optional
            Optional phase name filter.
        kind : str or None, optional
            Optional artifact kind filter.

        Returns
        -------
        list of ArtifactReportEntry
            Matching artifact report entries.
        """
        manifest = self.manifest_store.read_manifest(run_id)
        artifacts = await self.get_run_artifacts_raw(run_id)
        return self.collect_run_artifact_entries(
            artifacts, manifest, run_id, phase_name=phase_name, kind=kind
        )
