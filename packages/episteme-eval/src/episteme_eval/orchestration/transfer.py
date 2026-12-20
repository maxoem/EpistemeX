"""Cross-schema / out-of-domain zero-tuning transfer runner.

Addresses the relation-shift generalization collapse highlighted by
Ghanem & Cruz (2025): freezes pipeline prompts, extraction hyperparameters, and
calibrated aligner thresholds tuned on a source domain/schema, swaps **only**
the injected target :class:`~episteme_contracts.schema.SchemaConfig`, and
reports source-vs-target retention ratios alongside ``T-F1``, ``G-F1``,
``Soft F1``, ``empty_prediction_rate``, and ``schema_parse_failure_rate``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from episteme_contracts.evaluation import (
    EvaluationComparison,
    EvaluationDomain,
    EvaluationReport,
    PromptRegime,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.phase import PipelineInput
from episteme_contracts.schema import SchemaConfig
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.alignment.structuralist_aligner import OptimalStructuralistAligner
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.hydration.loader import RunSnapshotLoader
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.observability.decorators import ObservableAlignerDecorator
from episteme_eval.orchestration.ablation import RunnablePipeline
from episteme_eval.orchestration.comparison import EvaluationComparator
from episteme_eval.orchestration.suite_builder import EvaluationSuite


@dataclass(frozen=True, slots=True)
class DomainTransferSplit:
    """Typed source or target benchmark split paired with its ``SchemaConfig``.

    Parameters
    ----------
    dataset_id : str
        Benchmark or domain split identifier (e.g., ``"webnlg_source"``,
        ``"kelm_sub_target"``).
    schema : SchemaConfig
        Domain schema injected into pipeline and aligners/evaluators.
    pipeline_input : PipelineInput
        Input corpus for this split.
    references : Mapping of EvaluationDomain to Any
        Gold reference views keyed by :class:`EvaluationDomain`.
    run_id : str or None, optional
        Optional explicit run ID for this split.
    """

    dataset_id: str
    schema: SchemaConfig
    pipeline_input: PipelineInput
    references: Mapping[EvaluationDomain, Any]
    run_id: str | None = None


class CrossSchemaTransferReport(BaseModel):
    """Source-to-target zero-tuning transfer evaluation report."""

    model_config = ConfigDict(frozen=True)

    source_dataset_id: str
    target_dataset_id: str
    source_schema_version: str
    target_schema_version: str
    source_schema_fingerprint: str
    target_schema_fingerprint: str
    prompts_frozen_verified: bool
    thresholds_frozen_verified: bool
    prompt_regime: PromptRegime = "zero_tuning_schema_only"
    episteme_prompt_fp: str | None = None
    source_report: EvaluationReport
    target_report: EvaluationReport
    comparison: EvaluationComparison
    primary_metric_name: str
    source_primary_score: float
    target_primary_score: float
    transfer_retention_ratio: float | None = None
    retention_guard_reason: str | None = None
    source_metrics: dict[str, float] = Field(default_factory=dict)
    target_metrics: dict[str, float] = Field(default_factory=dict)
    empty_prediction_rate_delta: float = 0.0
    schema_parse_failure_rate_delta: float = 0.0


def _extract_aligner_hyperparams(
    suite: EvaluationSuite,
) -> dict[str, dict[str, Any]]:
    """Extract schema-independent aligner threshold parameters without ``getattr``."""
    extracted: dict[str, dict[str, Any]] = {}
    for domain, aligner_wrap in sorted(
        suite.aligners.items(), key=lambda item: item[0].value
    ):
        target: Any = (
            aligner_wrap.inner
            if isinstance(aligner_wrap, ObservableAlignerDecorator)
            else aligner_wrap
        )
        if isinstance(target, OptimalBipartiteTripleAligner):
            extracted[domain.value] = {
                "class": "OptimalBipartiteTripleAligner",
                "node_sim_threshold": target.node_sim_threshold,
                "edge_sim_threshold": target.edge_sim_threshold,
                "exact_match_threshold": target.exact_match_threshold,
                "borderline_margin": target.borderline_margin,
                "enable_split_partition": target.enable_split_partition,
                "split_span_containment_threshold": target.split_span_containment_threshold,
                "nli_entailment_threshold": target.nli_entailment_threshold,
                "enable_enthymeme_2hop": target.enable_enthymeme_2hop,
                "calibration_version": target.calibration_version,
                "calibration_language": target.calibration_language,
                "triple_scope": target.triple_scope,
            }
        elif isinstance(target, OptimalStructuralistAligner):
            extracted[domain.value] = {
                "class": "OptimalStructuralistAligner",
                "sim_threshold": target.sim_threshold,
                "exact_match_threshold": target.exact_match_threshold,
            }
        else:
            raw_fp = target.fingerprint()
            if isinstance(raw_fp, Mapping):
                extracted[domain.value] = {
                    str(k): v
                    for k, v in raw_fp.items()
                    if k not in {"schema_fp", "schema_version", "schema"}
                }
            else:
                extracted[domain.value] = {"fingerprint": raw_fp}
    return extracted


def _flat_metric_map(report: EvaluationReport) -> dict[str, float]:
    """Flatten slice metrics keyed by ``'<domain>.<metric_name>'``."""
    out: dict[str, float] = {}
    for sl in report.slices:
        for m in sl.metrics:
            out.setdefault(f"{m.domain.value}.{m.name}", float(m.value))
    return out


def _resolve_metric_value(
    report: EvaluationReport,
    metric_name: str,
    domain: EvaluationDomain | None = None,
) -> float | None:
    """Resolve scalar metric value by name and optional domain."""
    mv = report.metric_by_name(metric_name, domain=domain)
    return float(mv.value) if mv is not None else None


def _resolve_empty_and_parse_rates(
    snapshot: RunSnapshot, report: EvaluationReport
) -> tuple[float, float]:
    """Read ``empty_prediction_rate`` and ``schema_parse_failure_rate`` from report or snapshot."""
    empty_mv = report.metric_by_name("empty_prediction_rate")
    parse_mv = report.metric_by_name("schema_parse_failure_rate")
    if empty_mv is not None:
        empty_rate = float(empty_mv.value)
    else:
        has_nodes = bool(
            snapshot.knowledge_graph.entities()
            or snapshot.knowledge_graph.triples("all")
            or snapshot.argument_graph.atoms()
        )
        empty_rate = 0.0 if has_nodes else 1.0
    parse_rate = float(parse_mv.value) if parse_mv is not None else 0.0
    return empty_rate, parse_rate


class CrossSchemaTransferRunner:
    """Evaluates zero-tuning cross-schema / out-of-domain transfer retention.

    Swaps only the injected :class:`SchemaConfig` between source and target
    splits while enforcing frozen prompt fingerprints and frozen aligner
    thresholds.

    Parameters
    ----------
    snapshot_loader : RunSnapshotLoader
        Port-injected run snapshot loader.
    comparator : EvaluationComparator or None, optional
        Strict commensurability comparator; defaults to a fresh instance.
    require_disjoint_schemas : bool, default True
        When ``True``, rejects identical source and target ``SchemaConfig``s.
    require_frozen_prompts : bool, default True
        When ``True``, raises ``ValueError`` if ``manifest.prompts_fingerprints``
        changed between source and target executions.
    require_frozen_thresholds : bool, default True
        When ``True``, raises ``ValueError`` if aligner thresholds differ between
        source and target suites.
    """

    def __init__(
        self,
        *,
        snapshot_loader: RunSnapshotLoader,
        comparator: EvaluationComparator | None = None,
        require_disjoint_schemas: bool = True,
        require_frozen_prompts: bool = True,
        require_frozen_thresholds: bool = True,
    ) -> None:
        """Initialize the cross-schema zero-tuning transfer runner."""
        self.snapshot_loader = snapshot_loader
        self.comparator = comparator or EvaluationComparator()
        self.require_disjoint_schemas = bool(require_disjoint_schemas)
        self.require_frozen_prompts = bool(require_frozen_prompts)
        self.require_frozen_thresholds = bool(require_frozen_thresholds)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable runner fingerprint."""
        return {
            "class": type(self).__name__,
            "require_disjoint_schemas": self.require_disjoint_schemas,
            "require_frozen_prompts": self.require_frozen_prompts,
            "require_frozen_thresholds": self.require_frozen_thresholds,
        }

    async def run_transfer(
        self,
        *,
        source: DomainTransferSplit,
        target: DomainTransferSplit,
        pipeline_factory: Callable[[SchemaConfig], RunnablePipeline],
        suite_factory: Callable[[SchemaConfig], EvaluationSuite],
        primary_metric_name: str = "t_f1",
        primary_domain: EvaluationDomain = EvaluationDomain.KNOWLEDGE_GRAPH,
        prompt_regime: PromptRegime = "zero_tuning_schema_only",
    ) -> CrossSchemaTransferReport:
        """Execute source-to-target zero-tuning transfer evaluation.

        Parameters
        ----------
        source : DomainTransferSplit
            Source domain corpus, schema, and gold references.
        target : DomainTransferSplit
            Unseen target domain corpus, schema, and gold references.
        pipeline_factory : Callable[[SchemaConfig], RunnablePipeline]
            Factory injecting ONLY ``schema`` while freezing prompts and model ports.
        suite_factory : Callable[[SchemaConfig], EvaluationSuite]
            Factory building an :class:`EvaluationSuite` for ``schema`` with
            frozen aligner thresholds.
        primary_metric_name : str, default "t_f1"
            Metric used to compute ``transfer_retention_ratio = target / source``.
        primary_domain : EvaluationDomain, default EvaluationDomain.KNOWLEDGE_GRAPH
            Domain scoping ``primary_metric_name``.
        prompt_regime : PromptRegime, default "zero_tuning_schema_only"
            Prompting regime under which the transfer run is declared. When
            ``require_frozen_prompts=True``, only ``"zero_tuning_schema_only"``
            is accepted.

        Returns
        -------
        CrossSchemaTransferReport
            Frozen transfer comparison, retention ratio, and error-rate deltas.
        """
        if self.require_frozen_prompts and prompt_regime != "zero_tuning_schema_only":
            raise ValueError(
                "CrossSchemaTransferRunner with require_frozen_prompts=True requires "
                "prompt_regime='zero_tuning_schema_only'."
            )
        src_schema_fp = stable_fingerprint(source.schema.model_dump(mode="json"))
        tgt_schema_fp = stable_fingerprint(target.schema.model_dump(mode="json"))
        if self.require_disjoint_schemas and src_schema_fp == tgt_schema_fp:
            raise ValueError(
                "CrossSchemaTransferRunner requires distinct source and target "
                "SchemaConfig definitions when require_disjoint_schemas=True."
            )

        src_run_id = source.run_id or f"transfer-src-{source.dataset_id}"
        tgt_run_id = target.run_id or f"transfer-tgt-{target.dataset_id}"

        src_pipe = pipeline_factory(source.schema)
        tgt_pipe = pipeline_factory(target.schema)

        src_exec = await src_pipe.run(source.pipeline_input, run_id=src_run_id)
        tgt_exec = await tgt_pipe.run(target.pipeline_input, run_id=tgt_run_id)

        src_prompt_fps = {
            **{
                f"manifest:{k}": v
                for k, v in src_exec.manifest.prompts_fingerprints.items()
            },
            **{
                k: v
                for k, v in src_exec.manifest.method_fingerprints.items()
                if ".prompt." in k
            },
        }
        tgt_prompt_fps = {
            **{
                f"manifest:{k}": v
                for k, v in tgt_exec.manifest.prompts_fingerprints.items()
            },
            **{
                k: v
                for k, v in tgt_exec.manifest.method_fingerprints.items()
                if ".prompt." in k
            },
        }
        prompts_frozen = bool(src_prompt_fps) and (src_prompt_fps == tgt_prompt_fps)
        episteme_prompt_fp = (
            stable_fingerprint(src_prompt_fps) if prompts_frozen else None
        )
        if self.require_frozen_prompts and not prompts_frozen:
            if not src_prompt_fps or not tgt_prompt_fps:
                raise ValueError(
                    "Cross-schema transfer cannot verify frozen prompts because "
                    "source or target RunManifest emitted no prompt fingerprints."
                )
            raise ValueError(
                "Cross-schema transfer violated frozen-prompt invariant: "
                f"source={src_prompt_fps} vs target={tgt_prompt_fps}."
            )

        src_suite = suite_factory(source.schema)
        tgt_suite = suite_factory(target.schema)

        src_thresholds = _extract_aligner_hyperparams(src_suite)
        tgt_thresholds = _extract_aligner_hyperparams(tgt_suite)
        has_aligners = bool(src_suite.aligners or tgt_suite.aligners)
        thresholds_frozen = src_suite.aligners.keys() == tgt_suite.aligners.keys() and (
            not has_aligners
            or (bool(src_thresholds) and src_thresholds == tgt_thresholds)
        )
        if self.require_frozen_thresholds and not thresholds_frozen:
            raise ValueError(
                "Cross-schema transfer violated frozen-threshold invariant: "
                f"source={src_thresholds} vs target={tgt_thresholds}."
            )

        src_snap = await self.snapshot_loader.load_snapshot(
            src_run_id, execution_result=src_exec, schema=source.schema
        )
        tgt_snap = await self.snapshot_loader.load_snapshot(
            tgt_run_id, execution_result=tgt_exec, schema=target.schema
        )

        src_report = await src_suite.evaluate_snapshot(
            src_snap,
            references=source.references,
            dataset_id=source.dataset_id,
            evaluation_id=f"eval-{src_run_id}",
        )
        tgt_report = await tgt_suite.evaluate_snapshot(
            tgt_snap,
            references=target.references,
            dataset_id=target.dataset_id,
            evaluation_id=f"eval-{tgt_run_id}",
        )

        comparison = self.comparator.compare_reports(
            src_report,
            tgt_report,
            axis="cross_schema_transfer",
        )

        src_primary = _resolve_metric_value(
            src_report, primary_metric_name, primary_domain
        )
        tgt_primary = _resolve_metric_value(
            tgt_report, primary_metric_name, primary_domain
        )
        if src_primary is None or tgt_primary is None:
            raise ValueError(
                f"Primary transfer metric ({primary_domain.value}, {primary_metric_name!r}) "
                "must be present in both source and target EvaluationReports."
            )

        if abs(src_primary) <= 1e-12:
            retention_ratio: float | None = None
            guard_reason: str | None = "undefined_zero_source_baseline"
        else:
            retention_ratio = round(tgt_primary / src_primary, 6)
            guard_reason = None

        src_empty, src_parse = _resolve_empty_and_parse_rates(src_snap, src_report)
        tgt_empty, tgt_parse = _resolve_empty_and_parse_rates(tgt_snap, tgt_report)

        return CrossSchemaTransferReport(
            source_dataset_id=source.dataset_id,
            target_dataset_id=target.dataset_id,
            source_schema_version=source.schema.version,
            target_schema_version=target.schema.version,
            source_schema_fingerprint=src_schema_fp,
            target_schema_fingerprint=tgt_schema_fp,
            prompts_frozen_verified=prompts_frozen,
            thresholds_frozen_verified=thresholds_frozen,
            prompt_regime=prompt_regime,
            episteme_prompt_fp=episteme_prompt_fp,
            source_report=src_report,
            target_report=tgt_report,
            comparison=comparison,
            primary_metric_name=primary_metric_name,
            source_primary_score=round(src_primary, 6),
            target_primary_score=round(tgt_primary, 6),
            transfer_retention_ratio=retention_ratio,
            retention_guard_reason=guard_reason,
            source_metrics=_flat_metric_map(src_report),
            target_metrics=_flat_metric_map(tgt_report),
            empty_prediction_rate_delta=round(tgt_empty - src_empty, 6),
            schema_parse_failure_rate_delta=round(tgt_parse - src_parse, 6),
        )


__all__ = [
    "CrossSchemaTransferReport",
    "CrossSchemaTransferRunner",
    "DomainTransferSplit",
]
