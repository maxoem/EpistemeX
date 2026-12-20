"""Run manifest construction, lineage fingerprinting, and DAG reuse decisions."""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum
from typing import TYPE_CHECKING, Any

from episteme_contracts.fingerprint import (
    find_components,
    is_component,
    is_fingerprint_excluded,
    stable_fingerprint,
)
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import (
    ArtifactReportEntry,
    InvalidationDecision,
    ResumePoint,
    RunManifest,
    RunPhaseRecord,
    RunReport,
    RunStatus,
)
from episteme_contracts.schema_revisions import (
    compute_revision_id,
    compute_schema_fingerprint,
)
from pydantic import BaseModel

from episteme_pipeline.artifacts.invalidate import (
    ArtifactDependencyGraph,
    build_prior_fingerprints,
)
from episteme_pipeline.config import (
    CONFIG_ATTR_TO_STAGE_KEY,
    PipelineConfig,
    pipeline_config_json_schema,
)
from episteme_pipeline.prompts.models import StructuredPromptBundle
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.protocols.post_forward import (
    PostForwardMethodProvider,
    PostForwardStage,
)
from episteme_pipeline.runs.fingerprints import (
    compute_document_fingerprints,
    fingerprint_curation_ledger,
    fingerprint_existing_sources,
    fingerprint_method,
    fingerprint_phase_config,
    fingerprint_structural_anchor,
)

if TYPE_CHECKING:
    from episteme_pipeline.artifacts.execution import ArtifactCollection
    from episteme_pipeline.protocols.artifact_store import ArtifactStoreProtocol
    from episteme_pipeline.protocols.manifest_store import ManifestStoreProtocol
    from episteme_pipeline.runtime.hydration_service import RunHydrationService
    from episteme_pipeline.runtime.workflow_dag import WorkflowDAG, WorkflowNode


def artifact_kind_str(kind: Any) -> str:
    """Format an artifact kind value safely without reflection.

    Parameters
    ----------
    kind : Any
        Enum member or string representation of an artifact kind.

    Returns
    -------
    str
        Normalized string name of the artifact kind.
    """
    if isinstance(kind, Enum):
        return str(kind.value)
    return str(kind)


def increment_count(bucket: dict[str, int], key: str, amount: int = 1) -> None:
    """Increment a counter in ``bucket`` under ``key`` by ``amount``.

    Parameters
    ----------
    bucket : dict of str to int
        Counter dictionary to mutate.
    key : str
        Counter key.
    amount : int, default 1
        Increment value.
    """
    bucket[key] = bucket.get(key, 0) + amount


class ManifestTracker:
    """Single-responsibility service owning manifest assembly, fingerprinting, and reuse.

    Parameters
    ----------
    workflow : WorkflowDAG
        Declarative forward workflow DAG.
    config : PipelineConfig
        Pipeline configuration.
    manifest_store : ManifestStoreProtocol
        Run manifest persistence store.
    artifact_store : ArtifactStoreProtocol
        Artifact persistence store.
    decision_engine : Any, optional
        Optional System 1 decision engine whose fingerprints affect phase invalidation.
    post_forward_stages : Sequence of PostForwardStage, optional
        Ordered post-forward stages tracked in manifest fingerprints.
    extensions : dict of str to Any or None, optional
        Optional extension capability bundles registered via ``PipelineBuilder``.
    """

    def __init__(
        self,
        *,
        workflow: WorkflowDAG,
        config: PipelineConfig,
        manifest_store: ManifestStoreProtocol,
        artifact_store: ArtifactStoreProtocol,
        decision_engine: Any = None,
        post_forward_stages: Sequence[PostForwardStage] = (),
        extensions: dict[str, Any] | None = None,
    ) -> None:
        self.workflow = workflow
        self.config = config
        self.manifest_store = manifest_store
        self.artifact_store = artifact_store
        self.decision_engine = decision_engine
        self.post_forward_stages: list[PostForwardStage] = list(post_forward_stages)
        self.extensions: dict[str, Any] = dict(extensions or {})

    @staticmethod
    def component_fingerprints_for(root: Any) -> dict[str, str]:
        """Collect deterministic fingerprints for ``Fingerprintable`` components under ``root``.

        Traverses object attributes and ``@dataclass(slots=True)`` bundles via
        :func:`find_components`, skipping any collaborator marked
        :class:`FingerprintExcluded` or lacking a recognizable fingerprint.

        Parameters
        ----------
        root : Any
            Root stage, runner, or extension bundle to inspect.

        Returns
        -------
        dict of str to str
            Sorted mapping from dotted component paths to SHA-256 fingerprints.
        """
        fps: dict[str, str] = {}
        for comp_name, comp_obj in sorted(find_components(root).items()):
            if is_fingerprint_excluded(comp_obj):
                continue
            fp = fingerprint_method(comp_obj)
            if fp:
                fps[comp_name] = fp
        return fps

    def _is_stage_enabled(self, stage_key: str) -> bool:
        """Return whether any registered ``PostForwardStage`` for ``stage_key`` is enabled."""
        return any(
            stage.stage_key == stage_key and stage.is_enabled(self.config)
            for stage in self.post_forward_stages
        )

    def prompt_fingerprints(
        self, nodes: Sequence[WorkflowNode] | None = None
    ) -> dict[str, dict[str, str]]:
        """Discover and fingerprint prompt bundles across workflow phases.

        Parameters
        ----------
        nodes : Sequence of WorkflowNode or None, optional
            Explicit phase nodes to inspect; defaults to ``self.workflow.nodes``.

        Returns
        -------
        dict of str to dict of str to str
            Mapping from ``phase_key`` to ``{prompt_name: fingerprint}``.
        """
        active_nodes = self.workflow.nodes if nodes is None else nodes
        fps: dict[str, dict[str, str]] = {}
        registered_stage_keys = {stage.stage_key for stage in self.post_forward_stages}
        for attr_name, cfg in vars(self.config).items():
            if not isinstance(cfg, BaseModel):
                continue
            stage_key = CONFIG_ATTR_TO_STAGE_KEY.get(attr_name, attr_name)
            if stage_key in registered_stage_keys:
                if not self._is_stage_enabled(stage_key):
                    continue
            elif (
                stage_key == "refinement"
                and self.config.refinement.max_refinement_cycles <= 0
            ):
                continue
            prompts: dict[str, str] = {}
            for comp_name, comp_obj in find_components(cfg).items():
                if isinstance(comp_obj, StructuredPromptBundle):
                    pname = comp_obj.name or comp_name.split(".")[-1].removesuffix(
                        "_prompts"
                    )
                    prompts[pname] = stable_fingerprint(comp_obj.fingerprint())
            if prompts:
                fps[stage_key] = prompts

        for entry in active_nodes:
            runner = entry.runner
            comps = (
                runner.components()
                if isinstance(runner, PhaseRunner)
                else find_components(runner)
            )
            runner_prompts: dict[str, str] = {}
            for comp_name, comp_obj in comps.items():
                if isinstance(comp_obj, StructuredPromptBundle):
                    pname = comp_obj.name or comp_name.split(".")[-1].removesuffix(
                        "_prompts"
                    )
                    runner_prompts[pname] = stable_fingerprint(comp_obj.fingerprint())
            if runner_prompts:
                fps.setdefault(entry.phase_key, {}).update(runner_prompts)

        return fps

    def method_fingerprints(
        self,
        nodes: Sequence[WorkflowNode] | None = None,
        prompt_fps: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, str]:
        """Compute method and component fingerprints across workflow nodes and stages.

        Parameters
        ----------
        nodes : Sequence of WorkflowNode or None, optional
            Explicit phase nodes to inspect; defaults to ``self.workflow.nodes``.
        prompt_fps : dict of str to dict of str to str or None, optional
            Pre-computed prompt fingerprints; computed via :meth:`prompt_fingerprints`
            when omitted.

        Returns
        -------
        dict of str to str
            Mapping of dotted component paths to deterministic SHA-256 fingerprints.
        """
        active_nodes = self.workflow.nodes if nodes is None else nodes
        fps: dict[str, str] = {}
        resolved_prompt_fps = (
            prompt_fps
            if prompt_fps is not None
            else self.prompt_fingerprints(active_nodes)
        )

        for entry in active_nodes:
            runner = entry.runner
            prefix = (
                str(runner.name)
                if isinstance(runner, PhaseRunner) and runner.name
                else f"phase{entry.index}"
            )

            comps = (
                runner.components()
                if isinstance(runner, PhaseRunner)
                else find_components(runner)
            )

            for comp_name, comp_obj in comps.items():
                fp = fingerprint_method(comp_obj)
                if fp:
                    fps[f"{prefix}.{comp_name}"] = fp
            for pname, pfp in resolved_prompt_fps.get(entry.phase_key, {}).items():
                fps[f"{prefix}.prompt.{pname}"] = pfp
            for gate in entry.quality_gates:
                gate_fp = fingerprint_method(gate)
                if gate_fp:
                    fps[f"{entry.phase_key}.quality_gate.{gate.name}"] = gate_fp

        if self.decision_engine is not None:
            engine_comps = find_components(self.decision_engine)
            for comp_name, comp_obj in engine_comps.items():
                fp = fingerprint_method(comp_obj)
                if fp:
                    fps[f"decision_engine.{comp_name}"] = fp
            engine_fp = fingerprint_method(self.decision_engine)
            if engine_fp:
                fps["decision_engine"] = engine_fp

        for stage in self.post_forward_stages:
            if not stage.is_enabled(self.config):
                continue
            if isinstance(stage, PostForwardMethodProvider):
                fps.update(stage.method_fingerprints())
            else:
                for comp_name, comp_obj in find_components(stage).items():
                    fp = fingerprint_method(comp_obj)
                    if fp:
                        fps[f"{stage.stage_key}.{comp_name}"] = fp
                stage_fp = fingerprint_method(stage)
                if stage_fp:
                    fps[stage.stage_key] = stage_fp

        for ext_key, bundle in sorted(self.extensions.items()):
            if bundle is None or is_fingerprint_excluded(bundle):
                continue
            for comp_name, comp_obj in find_components(bundle).items():
                fp = fingerprint_method(comp_obj)
                if fp:
                    fps[f"extensions.{ext_key}.{comp_name}"] = fp
            if is_component(bundle):
                bundle_fp = fingerprint_method(bundle)
                if bundle_fp:
                    fps[f"extensions.{ext_key}"] = bundle_fp

        return fps

    def phase_config(self, entry: WorkflowNode) -> BaseModel | None:
        """Resolve the configuration block for a workflow node from ``phase_key``.

        Parameters
        ----------
        entry : WorkflowNode
            Workflow node to inspect.

        Returns
        -------
        BaseModel or None
            Phase configuration model or None.
        """
        return self.config.get_phase_config(entry.phase_key)

    def phase_config_fingerprints(
        self, nodes: Sequence[WorkflowNode] | None = None
    ) -> dict[str, str]:
        """Compute configuration fingerprints keyed by semantic ``phase_key``.

        Parameters
        ----------
        nodes : Sequence of WorkflowNode or None, optional
            Explicit phase nodes to inspect; defaults to ``self.workflow.nodes``.

        Returns
        -------
        dict of str to str
            Mapping from ``phase_key`` to its deterministic configuration fingerprint.
        """
        active_nodes = self.workflow.nodes if nodes is None else nodes
        fps: dict[str, str] = {}
        for entry in active_nodes:
            runner_fp = (
                entry.runner.config_fingerprint()
                if isinstance(entry.runner, PhaseRunner)
                else None
            )
            if runner_fp is not None:
                fps[entry.phase_key] = runner_fp
            else:
                cfg = self.phase_config(entry)
                if cfg is not None:
                    fps[entry.phase_key] = fingerprint_phase_config(cfg)

        if nodes is None:
            for stage in self.post_forward_stages:
                if not stage.is_enabled(self.config):
                    continue
                stage_cfg_fp = stage.config_fingerprint(self.config)
                if stage_cfg_fp is not None:
                    fps[stage.stage_key] = stage_cfg_fp
                else:
                    cfg = self.config.get_phase_config(stage.stage_key)
                    if cfg is not None:
                        fps[stage.stage_key] = fingerprint_phase_config(cfg)
        return fps

    def phase_dependencies(self) -> dict[str, set[str]]:
        """Compute direct upstream phase dependencies from the workflow DAG.

        Returns
        -------
        dict of str to set of str
            Mapping of ``phase_key`` to upstream ``phase_key`` dependencies.
        """
        return self.workflow.dependencies()

    @staticmethod
    def fingerprint_collection(collection: ArtifactCollection) -> str:
        """Fingerprint an artifact collection deterministically.

        Parameters
        ----------
        collection : ArtifactCollection
            Phase or cumulative artifact collection.

        Returns
        -------
        str
            Deterministic SHA-256 fingerprint of artifact identities and dependencies.
        """
        return stable_fingerprint(
            sorted(
                [
                    a.identity_key or a.artifact_id,
                    a.dependency_fingerprint or "",
                ]
                for a in collection.artifacts
            )
        )

    def build_manifest(
        self,
        *,
        run_id: str,
        pipeline_input: PipelineInput,
        method_fps: dict[str, str] | None = None,
        phase_cfg_fps: dict[str, str] | None = None,
    ) -> RunManifest:
        """Assemble a :class:`RunManifest` with fingerprints and config snapshot.

        Parameters
        ----------
        run_id : str
            Unique run identifier.
        pipeline_input : PipelineInput
            Input contract for the run.
        method_fps : dict of str to str or None, optional
            Optional pre-computed method fingerprints.
        phase_cfg_fps : dict of str to str or None, optional
            Optional pre-computed phase configuration fingerprints.

        Returns
        -------
        RunManifest
            Constructed run manifest initialized with ``RunStatus.RUNNING``.
        """
        resolved_method_fps = (
            method_fps if method_fps is not None else self.method_fingerprints()
        )
        resolved_phase_cfg_fps = (
            phase_cfg_fps
            if phase_cfg_fps is not None
            else self.phase_config_fingerprints()
        )
        source_fp = fingerprint_existing_sources(
            [str(p) for p in pipeline_input.source_paths],
            [str(p) for p in pipeline_input.bib_paths],
        )
        doc_fps = compute_document_fingerprints(
            [str(p) for p in pipeline_input.source_paths]
        )
        anchor_fp = fingerprint_structural_anchor(pipeline_input.structural_anchor)
        ledger = pipeline_input.resolved_curation_ledger()
        ledger_fp = fingerprint_curation_ledger(ledger)
        fp_payload: dict[str, Any] = {"source": source_fp}
        if anchor_fp is not None:
            fp_payload["anchor"] = anchor_fp
        if ledger_fp is not None:
            fp_payload["ledger"] = ledger_fp
        input_fp = stable_fingerprint(fp_payload) if len(fp_payload) > 1 else source_fp
        cfg_snapshot = self.config.model_dump(mode="json")
        anchor_dump = (
            pipeline_input.structural_anchor.model_dump(mode="json")
            if pipeline_input.structural_anchor
            else None
        )

        schema_fp = compute_schema_fingerprint(self.config.graph_schema)
        schema_rev_id = compute_revision_id(self.config.graph_schema)
        prompt_fps = self.prompt_fingerprints()
        flat_prompt_fps = {
            f"{phase_key}.{pname}": pfp
            for phase_key, bundles in sorted(prompt_fps.items())
            for pname, pfp in sorted(bundles.items())
        }

        return RunManifest(
            run_id=run_id,
            status=RunStatus.RUNNING,
            schema_version=self.config.graph_schema.version,
            schema_fingerprint=schema_fp,
            schema_revision_id=schema_rev_id,
            source_fingerprint=source_fp,
            document_fingerprints=doc_fps,
            curation_ledger_fingerprint=ledger_fp,
            input_fingerprint=input_fp,
            input_fingerprint_inputs={
                "source_paths": list(pipeline_input.source_paths),
                "bib_paths": list(pipeline_input.bib_paths),
                "metadata": dict(pipeline_input.metadata),
                "structural_anchor": anchor_dump,
                "source_fingerprint": source_fp,
                "structural_anchor_fingerprint": anchor_fp,
                "document_fingerprints": doc_fps,
                "curation_ledger_fingerprint": ledger_fp,
            },
            config_snapshot=cfg_snapshot,
            config_schema=pipeline_config_json_schema(),
            phase_config_fingerprints=dict(resolved_phase_cfg_fps),
            method_fingerprints=resolved_method_fps,
            prompts_fingerprints=flat_prompt_fps,
            input_sources=list(pipeline_input.source_paths),
            phase_records=[
                RunPhaseRecord(
                    phase_name=entry.runner.name,
                    ordinal=entry.index,
                    phase_key=entry.phase_key,
                )
                for entry in self.workflow.nodes
            ],
        )

    async def choose_reuse_source(
        self,
        current: RunManifest,
        *,
        ignore_decision_engine_before_ordinal: int | None = None,
    ) -> InvalidationDecision:
        """Select a prior run for reuse and compute per-phase invalidation decisions.

        Parameters
        ----------
        current : RunManifest
            Current run manifest containing fingerprints for this run.
        ignore_decision_engine_before_ordinal : int or None, optional
            When provided (e.g., via ``run_from_stage``), suppresses
            pipeline-wide ``decision_engine`` invalidation for phases with
            ordinal strictly less than this boundary so upstream stages remain
            reusable during conformal-alpha ablations.

        Returns
        -------
        InvalidationDecision
            Decision detailing reused and invalidated phase ordinals with reason.
        """
        if not self.config.execution.allow_phase_reuse:
            return InvalidationDecision(
                resume_point=ResumePoint(run_id=None),
                reused_phase_ordinals=[],
                invalidated_phase_ordinals=[e.index for e in self.workflow.nodes],
                reason="no-prior-or-reuse-disabled",
            )

        prior: RunManifest | None = None
        if current.parent_run_id:
            prior = self.manifest_store.read_manifest(current.parent_run_id)
        if prior is None:
            prior = self.manifest_store.latest_manifest()

        if not prior:
            return InvalidationDecision(
                resume_point=ResumePoint(run_id=None),
                reused_phase_ordinals=[],
                invalidated_phase_ordinals=[e.index for e in self.workflow.nodes],
                reason="no-prior-or-reuse-disabled",
            )
        resume_point = ResumePoint(run_id=prior.run_id)

        de_keys = {
            k
            for k in (set(current.method_fingerprints) | set(prior.method_fingerprints))
            if k == "decision_engine" or k.startswith("decision_engine.")
        }
        pipeline_wide_invalidation: str | None = None
        if any(
            prior.method_fingerprints.get(k) != current.method_fingerprints.get(k)
            for k in de_keys
        ):
            pipeline_wide_invalidation = "method-changed:decision_engine"

        input_changed = prior.input_fingerprint != current.input_fingerprint
        input_reason: str | None = None
        if input_changed:
            if (
                prior.curation_ledger_fingerprint != current.curation_ledger_fingerprint
                and prior.source_fingerprint == current.source_fingerprint
            ):
                input_reason = "curation-ledger-changed"
            elif prior.document_fingerprints and all(
                current.document_fingerprints.get(k) == v
                for k, v in prior.document_fingerprints.items()
            ):
                input_reason = "source-changed:incremental"
            else:
                input_reason = "source-changed"

        prior_by_key: dict[str, RunPhaseRecord] = {
            rec.phase_key: rec for rec in prior.phase_records if rec.phase_key
        }
        prior_by_name: dict[str, RunPhaseRecord] = {
            rec.phase_name: rec for rec in prior.phase_records
        }

        deps = self.phase_dependencies()
        all_method_keys = set(current.method_fingerprints) | set(
            prior.method_fingerprints
        )

        reused_keys: set[str] = set()
        invalidated_keys: set[str] = set()
        invalidation_reasons: dict[str, str] = {}

        for entry in self.workflow.topological_order():
            key = entry.phase_key

            if pipeline_wide_invalidation and (
                ignore_decision_engine_before_ordinal is None
                or entry.index >= ignore_decision_engine_before_ordinal
            ):
                invalidated_keys.add(key)
                invalidation_reasons[key] = pipeline_wide_invalidation
                continue

            if not deps[key] and input_changed:
                invalidated_keys.add(key)
                invalidation_reasons[key] = input_reason or "source-changed"
                continue

            upstream_invalid = [up for up in deps[key] if up in invalidated_keys]
            if upstream_invalid:
                invalidated_keys.add(key)
                invalidation_reasons[key] = (
                    f"upstream-invalidated:{upstream_invalid[0]}"
                )
                continue

            prior_rec = prior_by_key.get(key) or prior_by_name.get(entry.name)
            if prior_rec is None:
                invalidated_keys.add(key)
                invalidation_reasons[key] = f"phase-not-in-prior:{entry.name}"
                continue
            if prior_rec.status != RunStatus.COMPLETED:
                invalidated_keys.add(key)
                invalidation_reasons[key] = f"prior-phase-incomplete:{entry.name}"
                continue

            if prior.phase_config_fingerprints.get(
                key
            ) != current.phase_config_fingerprints.get(key):
                invalidated_keys.add(key)
                invalidation_reasons[key] = f"config-changed:{entry.name}"
                continue

            method_keys = [
                k
                for k in all_method_keys
                if k.startswith((f"{entry.name}.", f"{key}."))
            ]
            if any(
                prior.method_fingerprints.get(k) != current.method_fingerprints.get(k)
                for k in method_keys
            ):
                invalidated_keys.add(key)
                invalidation_reasons[key] = f"method-changed:{entry.name}"
                continue

            reused_keys.add(key)

        reused = [e.index for e in self.workflow.nodes if e.phase_key in reused_keys]
        invalidated = [
            e.index for e in self.workflow.nodes if e.phase_key in invalidated_keys
        ]

        if not invalidated:
            reason = "all-reused"
        else:
            first_invalid_key = next(
                e.phase_key
                for e in self.workflow.nodes
                if e.phase_key in invalidated_keys
            )
            reason = invalidation_reasons.get(first_invalid_key, "invalidated")

        return InvalidationDecision(
            resume_point=resume_point,
            reused_phase_ordinals=reused,
            invalidated_phase_ordinals=invalidated,
            reason=reason,
        )

    def reused_phase_names(self, decision: InvalidationDecision) -> set[str]:
        """Resolve display names of phases reused under ``decision``.

        Parameters
        ----------
        decision : InvalidationDecision
            Cache invalidation decision.

        Returns
        -------
        set of str
            Reused phase display names.
        """
        reused = set(decision.reused_phase_ordinals)
        return {entry.name for entry in self.workflow.nodes if entry.index in reused}

    def reused_phase_records(
        self, decision: InvalidationDecision
    ) -> list[RunPhaseRecord]:
        """Retrieve phase records for reused phases from the source manifest.

        Parameters
        ----------
        decision : InvalidationDecision
            Cache invalidation decision.

        Returns
        -------
        list of RunPhaseRecord
            Copied phase records marked with ``reused=True``.
        """
        if not decision.resume_point.run_id or not decision.reused_phase_ordinals:
            return []
        source_manifest = self.manifest_store.read_manifest(
            decision.resume_point.run_id
        )
        if source_manifest is None:
            return []
        wanted = self.reused_phase_names(decision)
        return [
            record.model_copy(update={"reused": True})
            for record in source_manifest.phase_records
            if record.phase_name in wanted
        ]

    @staticmethod
    def record_new_artifacts_in_report(
        report: RunReport,
        artifacts: Sequence[Any],
        *,
        phase_name_override: str | None = None,
    ) -> None:
        """Append newly produced artifact entries and increment report counters.

        Parameters
        ----------
        report : RunReport
            Mutable run report being populated for the active execution.
        artifacts : Sequence of Any
            Newly emitted artifact envelopes to record.
        phase_name_override : str or None, optional
            Explicit phase label for phase counters when recording a single
            forward phase. When ``None``, uses each artifact's ``phase_name``.
        """
        for art in artifacts:
            kind_str = artifact_kind_str(art.kind)
            entry_phase = phase_name_override or art.phase_name
            increment_count(report.artifact_counts_by_kind, kind_str)
            increment_count(report.artifact_counts_by_phase, entry_phase)
            increment_count(report.new_artifact_counts_by_kind, kind_str)
            increment_count(report.new_artifact_counts_by_phase, entry_phase)
            report.artifact_entries.append(
                ArtifactReportEntry(
                    artifact_id=art.artifact_id,
                    identity_key=art.identity_key or art.artifact_id,
                    kind=kind_str,
                    phase_name=art.phase_name,
                    run_id=art.run_id,
                    reused=False,
                )
            )

    async def diff_artifacts(
        self, run_id: str, baseline_run_id: str
    ) -> dict[str, list[str]]:
        """Compare artifacts of ``run_id`` against ``baseline_run_id``.

        Parameters
        ----------
        run_id : str
            Target run identifier.
        baseline_run_id : str
            Baseline run identifier to diff against.

        Returns
        -------
        dict of str to list of str
            Mapping ``{phase_name: [identity_key, ...]}`` of changed artifacts.
        """
        current_artifacts = await self.artifact_store.list_run_artifacts(run_id)
        baseline_artifacts = await self.artifact_store.list_run_artifacts(
            baseline_run_id
        )
        if not current_artifacts:
            return {}
        dag = ArtifactDependencyGraph.from_artifacts(current_artifacts)
        return dag.build_phase_staleness_map(
            build_prior_fingerprints(baseline_artifacts),
            prior_artifacts=baseline_artifacts,
        )

    async def get_run_report(
        self, run_id: str, hydration_service: RunHydrationService
    ) -> RunReport:
        """Assemble a complete :class:`RunReport` for a persisted run.

        Parameters
        ----------
        run_id : str
            Run identifier to inspect.
        hydration_service : RunHydrationService
            Service used to traverse parent-run chains and deduplicate artifacts.

        Returns
        -------
        RunReport
            Aggregated run report.

        Raises
        ------
        ValueError
            If no manifest exists for ``run_id``.
        """
        manifest = self.manifest_store.read_manifest(run_id)
        if manifest is None:
            raise ValueError(f"No manifest found for run_id={run_id}")

        chain_artifacts = await hydration_service.collect_parent_chain_artifacts(run_id)
        active_phase_names = {rec.phase_name for rec in manifest.phase_records}
        artifacts = hydration_service.dedup_chain_artifacts(
            chain_artifacts,
            allowed_phase_names=active_phase_names,
            phase_order=hydration_service.phase_order_map(manifest),
        )

        by_kind: dict[str, int] = {}
        by_phase: dict[str, int] = {}
        new_by_kind: dict[str, int] = {}
        new_by_phase: dict[str, int] = {}
        reused_by_kind: dict[str, int] = {}
        reused_by_phase: dict[str, int] = {}

        reused_phase_ordinals = [
            rec.phase_ordinal for rec in manifest.phase_records if rec.reused
        ]
        invalidated_phase_ordinals = [
            rec.phase_ordinal for rec in manifest.phase_records if not rec.reused
        ]

        entries = hydration_service.collect_run_artifact_entries(
            artifacts, manifest, run_id
        )
        for entry in entries:
            kind_val = entry.kind
            increment_count(by_kind, kind_val)
            increment_count(by_phase, entry.phase_name)

            if entry.reused:
                increment_count(reused_by_kind, kind_val)
                increment_count(reused_by_phase, entry.phase_name)
            else:
                increment_count(new_by_kind, kind_val)
                increment_count(new_by_phase, entry.phase_name)

        return RunReport(
            manifest=manifest,
            run_id=manifest.run_id,
            status=manifest.status,
            started_at=manifest.started_at,
            completed_at=manifest.completed_at,
            phase_records=manifest.phase_records,
            artifact_counts_by_kind=by_kind,
            artifact_counts_by_phase=by_phase,
            new_artifact_counts_by_kind=new_by_kind,
            new_artifact_counts_by_phase=new_by_phase,
            reused_artifact_counts_by_kind=reused_by_kind,
            reused_artifact_counts_by_phase=reused_by_phase,
            reused_phase_ordinals=reused_phase_ordinals,
            invalidated_phase_ordinals=invalidated_phase_ordinals,
            invalidation_reason=manifest.invalidation_reason,
            artifact_entries=entries,
            observer_telemetry=dict(manifest.observer_telemetry),
        )
