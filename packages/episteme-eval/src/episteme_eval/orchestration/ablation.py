"""Controlled stage ablation orchestrator built on ``pipeline.run_from_stage()``.

Reuses upstream Stages ``1 .. (k - 1)`` from a shared ``base_run_id``, verifies
byte-identical upstream phase reuse via ``reused_phase_ordinals`` and
``output_fingerprint`` parity, hydrates variants via
:class:`~episteme_eval.hydration.loader.RunSnapshotLoader`, and reports
marginal accuracy vs. :class:`~episteme_contracts.evaluation.CostLatencyProfile`
deltas along with paired Oracle-Upstream vs. End-to-End Compounded comparisons
(Al-Khatib et al., 2020).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from episteme_contracts.ablation import (
    AblationArtifact,
    AblationRunTelemetry,
    AblationStudyResult,
    AblationTableRow,
    AblationVariantResult,
    ComparisonAxis,
    OracleVsCompoundedResult,
    ablation_artifact_filename,
)
from episteme_contracts.evaluation import (
    EvaluationComparison,
    EvaluationDomain,
    EvaluationReport,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.runs import ExecutionResult
from pydantic import JsonValue

from episteme_eval.hydration.loader import RunSnapshotLoader
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.orchestration.comparison import EvaluationComparator
from episteme_eval.orchestration.suite_builder import EvaluationSuite

if TYPE_CHECKING:
    from episteme_contracts.evaluation import (
        BenchmarkRunManifestConfig,
        PromptLockManifest,
    )

    from episteme_eval.benchmarks.base import BenchmarkBundle
    from episteme_eval.orchestration.benchmark_runner import (
        PromptArchitectureAblationReport,
        PromptArchitectureCellSpec,
    )
    from episteme_eval.statistics.bootstrap import StatisticalComparisonEngine
    from episteme_eval.statistics.pareto import ParetoEfficiencyEvaluator

logger = logging.getLogger(__name__)


@runtime_checkable
class RunnablePipeline(Protocol):
    """Minimal structural protocol satisfied by ``episteme_pipeline.Pipeline``."""

    async def run(
        self,
        input: PipelineInput,
        run_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> ExecutionResult:
        """Execute the full pipeline workflow."""
        ...

    async def run_from_stage(
        self,
        stage_key: str,
        input: PipelineInput | None = None,
        run_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> ExecutionResult:
        """Execute or resume the workflow starting from ``stage_key``."""
        ...


@dataclass(frozen=True, slots=True)
class AblationVariantSpec:
    """Specification of a single experimental ablation variant.

    Parameters
    ----------
    name : str
        Unique variant label (e.g., ``"csls_disabled"``, ``"alpha_0.05"``).
    axis : ComparisonAxis
        Experimental axis this variant probes.
    pipeline_factory : Callable[[int], RunnablePipeline]
        Factory receiving a deterministic integer seed and returning a configured
        :class:`RunnablePipeline` sharing the orchestrator's manifest/artifact stores.
    description : str, default ""
        Optional human-readable description of the variant change.
    is_baseline : bool, default False
        Marks this variant as the reference baseline for paired deltas.
    expected_reused_ordinals : tuple of int or None, optional
        Optional explicit check for ``ExecutionResult.report.reused_phase_ordinals``.
    is_post_forward : bool, default False
        When ``True``, executes via ``run(..., parent_run_id=base_run_id)`` so
        all forward stages are reused before executing post-forward changes
        (e.g., ``refinement`` cycle sweeps).
    metadata : dict of str to JsonValue, optional
        Auxiliary variant parameters (e.g., ``{"alpha": 0.05}``).
    """

    name: str
    axis: ComparisonAxis
    pipeline_factory: Callable[[int], RunnablePipeline]
    description: str = ""
    is_baseline: bool = False
    expected_reused_ordinals: tuple[int, ...] | None = None
    is_post_forward: bool = False
    metadata: dict[str, JsonValue] = field(default_factory=dict)


def _extract_guardrail_rates(
    snapshot: RunSnapshot, report: EvaluationReport
) -> tuple[float, float]:
    """Extract ``(empty_prediction_rate, schema_parse_failure_rate)`` from report or snapshot."""
    empty_metric = report.metric_by_name("empty_prediction_rate")
    parse_metric = report.metric_by_name("schema_parse_failure_rate")
    if empty_metric is not None:
        empty_rate = float(empty_metric.value)
    else:
        has_content = bool(
            snapshot.knowledge_graph.entities()
            or snapshot.knowledge_graph.triples("all")
            or snapshot.argument_graph.atoms()
            or snapshot.theory_net.theory_net().atoms
        )
        empty_rate = 0.0 if has_content else 1.0
    parse_rate = float(parse_metric.value) if parse_metric is not None else 0.0
    return empty_rate, parse_rate


def _verify_upstream_reuse(
    *,
    base_exec: ExecutionResult,
    variant_exec: ExecutionResult,
    stage_key: str,
    is_post_forward: bool,
    expected_reused_ordinals: tuple[int, ...] | None,
) -> tuple[tuple[int, ...], bool]:
    """Check reported reuse and return whether all output fingerprints were present."""
    reused = tuple(sorted(variant_exec.report.reused_phase_ordinals))
    if expected_reused_ordinals is not None and reused != tuple(
        sorted(expected_reused_ordinals)
    ):
        raise AssertionError(
            f"Ablation stage '{stage_key}' expected reused_phase_ordinals="
            f"{tuple(sorted(expected_reused_ordinals))}, got {reused}."
        )
    if (stage_key != "ingestion" or is_post_forward) and not reused:
        raise AssertionError(
            f"Ablation from stage '{stage_key}' produced empty reused_phase_ordinals; "
            "upstream stages were not reused."
        )

    base_by_ordinal = {
        rec.phase_ordinal: rec
        for rec in base_exec.manifest.phase_records
        if rec.refinement_pass == 0
    }
    var_by_ordinal = {
        rec.phase_ordinal: rec
        for rec in variant_exec.manifest.phase_records
        if rec.refinement_pass == 0
    }
    fingerprints_verified = True
    for ordinal in reused:
        base_rec = base_by_ordinal.get(ordinal)
        var_rec = var_by_ordinal.get(ordinal)
        if base_rec is None or var_rec is None:
            raise AssertionError(
                f"Reused phase ordinal {ordinal} missing from manifest phase_records."
            )
        if not var_rec.reused:
            raise AssertionError(
                f"Phase ordinal {ordinal} listed in reused_phase_ordinals but "
                "manifest phase_record.reused is False."
            )
        if base_rec.output_fingerprint is None or var_rec.output_fingerprint is None:
            fingerprints_verified = False
        elif base_rec.output_fingerprint != var_rec.output_fingerprint:
            raise AssertionError(
                f"Upstream phase ordinal {ordinal} output_fingerprint drifted: "
                f"base={base_rec.output_fingerprint} vs variant={var_rec.output_fingerprint}."
            )
    return reused, fingerprints_verified


def _run_telemetry(snapshot: RunSnapshot) -> AblationRunTelemetry:
    """Capture observed usage and timing without promoting profile defaults."""
    manifest = snapshot.manifest
    profile = snapshot.cost_profile
    has_run_timing = (
        manifest is not None
        and manifest.started_at is not None
        and manifest.completed_at is not None
    )
    return AblationRunTelemetry(
        usage_summary=manifest.usage_summary if manifest is not None else None,
        wall_clock_seconds=(
            profile.wall_clock_seconds
            if has_run_timing or profile.stage_latencies_seconds
            else None
        ),
    )


def _telemetry_mean(values: Sequence[float | None]) -> float | None:
    """Use the full seed cohort for a mean, or signal incomplete telemetry."""
    observed = [value for value in values if value is not None]
    return sum(observed) / len(values) if len(observed) == len(values) else None


def _telemetry_delta(value: float | None, baseline: float | None) -> float | None:
    """Return a marginal difference when both cohorts have observations."""
    return value - baseline if value is not None and baseline is not None else None


def _round_telemetry(value: float | None, digits: int) -> float | None:
    """Round an observed value with the study table's display precision."""
    return round(value, digits) if value is not None else None


def _mean_and_std(values: Sequence[float]) -> tuple[float, float]:
    """Compute sample mean and population/sample standard deviation."""
    if not values:
        return 0.0, 0.0
    mean_v = sum(values) / float(len(values))
    if len(values) < 2:
        return mean_v, 0.0
    var = sum((v - mean_v) ** 2 for v in values) / float(len(values) - 1)
    return mean_v, math.sqrt(max(0.0, var))


class StageAblationOrchestrator:
    """Orchestrates controlled ``run_from_stage()`` ablations and Oracle-vs-Compounded runs.

    Executes upstream stages once per seed under ``base_run_id``, invokes
    ``run_from_stage(stage_key, parent_run_id=base_run_id)`` per variant,
    verifies byte-identical upstream phase reuse, hydrates each run via
    :class:`RunSnapshotLoader`, and computes strict domain-commensurable
    accuracy and cost deltas.

    Parameters
    ----------
    snapshot_loader : RunSnapshotLoader
        Port-injected snapshot loader reading from the shared manifest/artifact stores.
    suite : EvaluationSuite
        Configured observable evaluation suite.
    comparator : EvaluationComparator or None, optional
        Strict commensurability comparator; defaults to a fresh instance.
    verify_upstream_reuse : bool, default True
        When ``True``, asserts non-empty ``reused_phase_ordinals`` and identical
        upstream ``output_fingerprint``s when ``stage_key != "ingestion"``.
    reports_dir : str or Path or None, optional
        Studio reports directory for completed study artifacts. Reusing a study
        ID atomically replaces its saved result after a successful execution.
    """

    def __init__(
        self,
        *,
        snapshot_loader: RunSnapshotLoader,
        suite: EvaluationSuite,
        comparator: EvaluationComparator | None = None,
        verify_upstream_reuse: bool = True,
        reports_dir: str | Path | None = None,
    ) -> None:
        """Initialize the stage ablation orchestrator."""
        self.snapshot_loader = snapshot_loader
        self.suite = suite
        self.comparator = comparator or EvaluationComparator()
        self.verify_upstream_reuse = bool(verify_upstream_reuse)
        self.reports_dir = Path(reports_dir) if reports_dir is not None else None

    def _persist(self, result: AblationStudyResult | OracleVsCompoundedResult) -> None:
        """Publish the complete study atomically when a reports directory is set."""
        if self.reports_dir is None:
            return
        artifact = AblationArtifact(schema_version=1, result=result)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        path = self.reports_dir / ablation_artifact_filename(result.study_id)
        with TemporaryDirectory(dir=self.reports_dir) as staging:
            temporary = Path(staging) / path.name
            temporary.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
            temporary.replace(path)
        logger.info("Saved ablation study %s to %s", result.study_id, path)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable orchestrator fingerprint."""
        return {
            "class": type(self).__name__,
            "verify_upstream_reuse": self.verify_upstream_reuse,
            "suite_components": self.suite.component_fingerprints(),
        }

    async def run_ablation(
        self,
        *,
        stage_key: str,
        pipeline_input: PipelineInput,
        base_pipeline_factory: Callable[[int], RunnablePipeline],
        variants: Sequence[AblationVariantSpec],
        references: Mapping[EvaluationDomain, Any],
        dataset_id: str,
        seeds: Sequence[int] = (42,),
        study_id: str | None = None,
    ) -> AblationStudyResult:
        """Execute a controlled multi-seed stage ablation study.

        Parameters
        ----------
        stage_key : str
            Canonical stage machine key where variant divergence begins
            (e.g., ``"global_relations"``, ``"entity_consolidation"``,
            ``"argument_mining"``, ``"refinement"``).
        pipeline_input : PipelineInput
            Shared source input passed to base and variant runs.
        base_pipeline_factory : Callable[[int], RunnablePipeline]
            Factory building the base pipeline whose upstream Stages
            ``1 .. (k - 1)`` are computed once per seed.
        variants : Sequence of AblationVariantSpec
            Experimental variants to evaluate from ``stage_key``.
        references : Mapping of EvaluationDomain to Any
            Gold reference views keyed by :class:`EvaluationDomain`.
        dataset_id : str
            Evaluated dataset identifier.
        seeds : Sequence of int, default (42,)
            Deterministic seeds evaluated per variant.
        study_id : str or None, optional
            Identifier for the saved study and prefix for generated run IDs.

        Returns
        -------
        AblationStudyResult
            Structured ablation table, variant reports, and paired comparisons.
        """
        if not variants:
            raise ValueError(
                "run_ablation() requires at least one AblationVariantSpec."
            )
        if not seeds or len(set(seeds)) != len(seeds):
            raise ValueError("Ablation seeds must be non-empty and distinct.")
        variant_names = {variant.name for variant in variants}
        if "base" in variant_names or len(variant_names) != len(variants):
            raise ValueError(
                "Ablation variant names must be distinct and exclude 'base'."
            )
        prefix = (
            study_id
            or f"ablation-{stage_key}-{stable_fingerprint({'dataset_id': dataset_id})[:6]}"
        )

        base_run_ids: dict[int, str] = {}
        variant_runs: list[AblationVariantResult] = []
        runs_by_variant: dict[str, list[AblationVariantResult]] = {
            v.name: [] for v in variants
        }

        for seed in seeds:
            base_run_id = f"{prefix}-base-s{seed}"
            base_pipeline = base_pipeline_factory(seed)
            base_exec = await base_pipeline.run(pipeline_input, run_id=base_run_id)
            base_run_ids[seed] = base_run_id

            for variant in variants:
                var_run_id = f"{prefix}-{variant.name}-s{seed}"
                var_pipeline = variant.pipeline_factory(seed)
                if variant.is_post_forward:
                    var_exec = await var_pipeline.run(
                        pipeline_input,
                        run_id=var_run_id,
                        parent_run_id=base_run_id,
                    )
                else:
                    var_exec = await var_pipeline.run_from_stage(
                        stage_key,
                        input=pipeline_input,
                        run_id=var_run_id,
                        parent_run_id=base_run_id,
                    )

                if self.verify_upstream_reuse:
                    reused, verified = _verify_upstream_reuse(
                        base_exec=base_exec,
                        variant_exec=var_exec,
                        stage_key=stage_key,
                        is_post_forward=variant.is_post_forward,
                        expected_reused_ordinals=variant.expected_reused_ordinals,
                    )
                else:
                    reused = tuple(sorted(var_exec.report.reused_phase_ordinals))
                    verified = False

                snapshot = await self.snapshot_loader.load_snapshot(
                    var_run_id, execution_result=var_exec
                )
                report = await self.suite.evaluate_snapshot(
                    snapshot,
                    references=references,
                    dataset_id=dataset_id,
                    evaluation_id=f"eval-{var_run_id}",
                )
                empty_rate, parse_rate = _extract_guardrail_rates(snapshot, report)
                var_res = AblationVariantResult(
                    variant_name=variant.name,
                    axis=variant.axis,
                    seed=seed,
                    run_id=var_run_id,
                    parent_run_id=base_run_id,
                    reused_phase_ordinals=reused,
                    invalidated_phase_ordinals=tuple(
                        sorted(var_exec.report.invalidated_phase_ordinals)
                    ),
                    is_post_forward=variant.is_post_forward,
                    upstream_artifacts_verified=verified,
                    empty_prediction_rate=empty_rate,
                    schema_parse_failure_rate=parse_rate,
                    telemetry=_run_telemetry(snapshot),
                    report=report,
                )
                variant_runs.append(var_res)
                runs_by_variant[variant.name].append(var_res)

        baseline_spec = next((v for v in variants if v.is_baseline), variants[0])
        baseline_runs = runs_by_variant[baseline_spec.name]

        comparisons: list[EvaluationComparison] = []
        for variant in variants:
            if variant.name == baseline_spec.name:
                continue
            for base_res, cand_res in zip(
                baseline_runs, runs_by_variant[variant.name], strict=True
            ):
                comparisons.append(
                    self.comparator.compare_reports(
                        base_res.report,
                        cand_res.report,
                        axis=variant.axis.value,
                    )
                )

        # Aggregate multi-seed metrics per variant.
        raw_means: dict[str, dict[str, float]] = {}
        raw_stds: dict[str, dict[str, float]] = {}
        cost_means: dict[
            str,
            tuple[float | None, float | None, float | None, float | None, float | None],
        ] = {}

        for variant in variants:
            v_runs = runs_by_variant[variant.name]
            metric_buckets: dict[str, list[float]] = {}
            for r in v_runs:
                for sl in r.report.slices:
                    for m in sl.metrics:
                        key = f"{m.domain.value}.{m.name}"
                        metric_buckets.setdefault(key, []).append(float(m.value))
            v_means: dict[str, float] = {}
            v_stds: dict[str, float] = {}
            for key, vals in sorted(metric_buckets.items()):
                mu, sd = _mean_and_std(vals)
                v_means[key] = round(mu, 6)
                v_stds[key] = round(sd, 6)
            raw_means[variant.name] = v_means
            raw_stds[variant.name] = v_stds
            usage = [r.telemetry.usage_summary for r in v_runs]
            cost_means[variant.name] = (
                _telemetry_mean([r.telemetry.wall_clock_seconds for r in v_runs]),
                _telemetry_mean(
                    [
                        u.estimated_billed_cost_usd if u is not None else None
                        for u in usage
                    ]
                ),
                _telemetry_mean(
                    [
                        u.estimated_total_cost_usd if u is not None else None
                        for u in usage
                    ]
                ),
                _telemetry_mean(
                    [u.prompt_tokens if u is not None else None for u in usage]
                ),
                _telemetry_mean(
                    [u.completion_tokens if u is not None else None for u in usage]
                ),
            )

        base_means = raw_means[baseline_spec.name]
        base_wall, _, base_total_cost, _, _ = cost_means[baseline_spec.name]
        table_rows: list[AblationTableRow] = []
        for variant in variants:
            v_runs = runs_by_variant[variant.name]
            v_means = raw_means[variant.name]
            wall, billed, total_c, p_tok, c_tok = cost_means[variant.name]
            deltas = {
                k: round(v_means[k] - base_means[k], 6)
                for k in sorted(v_means.keys() & base_means.keys())
            }
            n = float(len(v_runs))
            table_rows.append(
                AblationTableRow(
                    variant_name=variant.name,
                    axis=variant.axis,
                    is_baseline=(variant.name == baseline_spec.name),
                    num_seeds=len(v_runs),
                    variant_metadata=variant.metadata,
                    mean_metrics=v_means,
                    std_metrics=raw_stds[variant.name],
                    marginal_deltas_vs_baseline=deltas,
                    mean_wall_clock_seconds=_round_telemetry(wall, 6),
                    mean_billed_cost_usd=_round_telemetry(billed, 8),
                    mean_total_cost_usd=_round_telemetry(total_c, 8),
                    mean_prompt_tokens=_round_telemetry(p_tok, 2),
                    mean_completion_tokens=_round_telemetry(c_tok, 2),
                    marginal_cost_usd_delta=_round_telemetry(
                        _telemetry_delta(total_c, base_total_cost), 8
                    ),
                    marginal_wall_clock_delta=_round_telemetry(
                        _telemetry_delta(wall, base_wall), 6
                    ),
                    empty_prediction_rate=round(
                        sum(r.empty_prediction_rate for r in v_runs) / n, 6
                    ),
                    schema_parse_failure_rate=round(
                        sum(r.schema_parse_failure_rate for r in v_runs) / n, 6
                    ),
                    reused_phase_ordinals=v_runs[0].reused_phase_ordinals,
                )
            )

        result = AblationStudyResult(
            study_id=prefix,
            stage_key=stage_key,
            dataset_id=dataset_id,
            seeds=tuple(seeds),
            base_run_ids_by_seed=base_run_ids,
            variant_runs=tuple(variant_runs),
            table=tuple(table_rows),
            comparisons_vs_baseline=tuple(comparisons),
        )
        self._persist(result)
        return result

    async def run_oracle_vs_compounded(
        self,
        *,
        stage_key: str,
        oracle_pipeline: RunnablePipeline,
        compounded_pipeline: RunnablePipeline,
        oracle_input: PipelineInput,
        compounded_input: PipelineInput,
        references: Mapping[EvaluationDomain, Any],
        dataset_id: str,
        oracle_run_id: str = "ablation-oracle-upstream",
        compounded_run_id: str = "ablation-compounded-e2e",
        study_id: str | None = None,
    ) -> OracleVsCompoundedResult:
        """Compare isolated Oracle-Upstream execution against full Compounded execution.

        Explicitly quantifies multi-stage upstream error propagation loss
        (Al-Khatib et al., 2020) as ``oracle_score - compounded_score`` (or
        ``compounded_score - oracle_score`` for ``higher_is_better=False`` error
        metrics).

        Parameters
        ----------
        study_id : str or None, optional
            Identifier for the saved comparison. Defaults to an identifier
            derived from the dataset, stage, and both run IDs.
        """
        if oracle_run_id == compounded_run_id:
            raise ValueError("Oracle and compounded runs must have distinct IDs.")
        oracle_exec = await oracle_pipeline.run(oracle_input, run_id=oracle_run_id)
        compounded_exec = await compounded_pipeline.run(
            compounded_input, run_id=compounded_run_id
        )
        oracle_snap = await self.snapshot_loader.load_snapshot(
            oracle_run_id, execution_result=oracle_exec
        )
        compounded_snap = await self.snapshot_loader.load_snapshot(
            compounded_run_id, execution_result=compounded_exec
        )
        oracle_report = await self.suite.evaluate_snapshot(
            oracle_snap,
            references=references,
            dataset_id=dataset_id,
            evaluation_id=f"eval-{oracle_run_id}",
        )
        compounded_report = await self.suite.evaluate_snapshot(
            compounded_snap,
            references=references,
            dataset_id=dataset_id,
            evaluation_id=f"eval-{compounded_run_id}",
        )
        comparison = self.comparator.compare_reports(
            oracle_report,
            compounded_report,
            axis="oracle_vs_compounded",
        )
        propagation_loss: dict[str, float] = {}
        for delta in comparison.deltas:
            key = f"{delta.domain.value}.{delta.metric_name}"
            loss = (
                delta.baseline_value - delta.candidate_value
                if delta.higher_is_better
                else delta.candidate_value - delta.baseline_value
            )
            propagation_loss[key] = round(loss, 6)

        result = OracleVsCompoundedResult(
            study_id=study_id
            or "oracle-vs-compounded-"
            + stable_fingerprint(
                (stage_key, dataset_id, oracle_run_id, compounded_run_id)
            ),
            stage_key=stage_key,
            dataset_id=dataset_id,
            oracle_run_id=oracle_run_id,
            compounded_run_id=compounded_run_id,
            oracle_report=oracle_report,
            compounded_report=compounded_report,
            oracle_telemetry=_run_telemetry(oracle_snap),
            compounded_telemetry=_run_telemetry(compounded_snap),
            comparison=comparison,
            propagation_loss_by_metric=propagation_loss,
        )
        self._persist(result)
        return result

    async def run_prompt_architecture_2x2_preset(
        self,
        *,
        bundle: BenchmarkBundle,
        zero_tuning_manifest: BenchmarkRunManifestConfig,
        dev_adapted_manifest: BenchmarkRunManifestConfig,
        cells: PromptArchitectureCellSpec,
        zero_tuning_prompt_lock: PromptLockManifest | None = None,
        dev_adapted_prompt_lock: PromptLockManifest | None = None,
        stats_engine: StatisticalComparisonEngine | None = None,
        pareto_evaluator: ParetoEfficiencyEvaluator | None = None,
        checkpoint_dir: Path | None = None,
        primary_metric_name: str | None = None,
        reference_builder: Callable[[BenchmarkBundle], Mapping[EvaluationDomain, Any]]
        | None = None,
        base_dir: Path | None = None,
        canonical_neutral_bundle_path: Path | None = None,
    ) -> PromptArchitectureAblationReport:
        """Run the 2x2 ``{Tier-1 Single-Pass, Episteme} × {zero_tuning, dev_adapted}`` preset.

        Delegates to :meth:`PerDocumentBenchmarkRunner.run_prompt_architecture_ablation`
        using this orchestrator's configured :class:`EvaluationSuite`.

        Parameters
        ----------
        bundle : BenchmarkBundle
            Target benchmark bundle partitioned per document.
        zero_tuning_manifest : BenchmarkRunManifestConfig
            Manifest declaring ``prompt_regime="zero_tuning_schema_only"``.
        dev_adapted_manifest : BenchmarkRunManifestConfig
            Manifest declaring ``prompt_regime="dev_adapted_prompt"``.
        cells : PromptArchitectureCellSpec
            Four system specifications forming the 2x2 factorial matrix.
        zero_tuning_prompt_lock : PromptLockManifest or None, optional
            Optional pre-test prompt lock for ``zero_tuning_schema_only``.
        dev_adapted_prompt_lock : PromptLockManifest or None, optional
            Optional pre-test prompt lock for ``dev_adapted_prompt``.
        stats_engine : StatisticalComparisonEngine or None, optional
            Optional shared statistical inference engine.
        pareto_evaluator : ParetoEfficiencyEvaluator or None, optional
            Optional shared multi-objective Pareto evaluator.
        checkpoint_dir : Path or None, optional
            Optional root directory storing per-regime checkpoints.
        primary_metric_name : str or None, optional
            Optional primary metric name highlighted in rows and lift summary.
        reference_builder : Callable or None, optional
            Optional custom gold role-view builder per document slice.
        base_dir : Path or None, optional
            Optional base directory for resolving relative bundle/few-shot paths.
        canonical_neutral_bundle_path : Path or None, optional
            Optional override path to ``prompts_domain_neutral.yaml``.

        Returns
        -------
        PromptArchitectureAblationReport
            Four-row matrix, exact lift decompositions, and paired comparisons.
        """
        from episteme_eval.orchestration.benchmark_runner import (
            PerDocumentBenchmarkRunner,
        )

        return await PerDocumentBenchmarkRunner.run_prompt_architecture_ablation(
            bundle=bundle,
            suite=self.suite,
            zero_tuning_manifest=zero_tuning_manifest,
            dev_adapted_manifest=dev_adapted_manifest,
            cells=cells,
            zero_tuning_prompt_lock=zero_tuning_prompt_lock,
            dev_adapted_prompt_lock=dev_adapted_prompt_lock,
            stats_engine=stats_engine,
            pareto_evaluator=pareto_evaluator,
            checkpoint_dir=checkpoint_dir,
            primary_metric_name=primary_metric_name,
            reference_builder=reference_builder,
            base_dir=base_dir,
            canonical_neutral_bundle_path=canonical_neutral_bundle_path,
        )


__all__ = [
    "AblationStudyResult",
    "AblationTableRow",
    "AblationVariantResult",
    "AblationVariantSpec",
    "ComparisonAxis",
    "OracleVsCompoundedResult",
    "RunnablePipeline",
    "StageAblationOrchestrator",
]
