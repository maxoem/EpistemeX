"""Build and persist Studio views of newly executed reports."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from episteme_contracts.evaluation import (
    EvaluationReport,
    EvaluationSliceResult,
    GraphAlignment,
    ProvenanceBinding,
)

from episteme_studio.adapters.evaluation.report_projection import (
    parse_model_decomposition_table,
    parse_polarity_detail,
    parse_poset_detail,
    parse_retrieval_detail,
)
from episteme_studio.domain.evaluation import (
    ComparativeMetricDelta,
    EvaluationLevelResult,
    EvaluationMetricValue,
    EvaluationOutcome,
    EvaluationReportDetail,
    RetrievalEvaluationDetail,
)

logger = logging.getLogger(__name__)


def _map_slices_to_detail(
    *,
    evaluation_id: str,
    run_id: str,
    dataset_ref: str,
    dataset_type: str,
    slices: Sequence[EvaluationSliceResult],
    summary_markdown: str = "",
    retrieval_detail: RetrievalEvaluationDetail | None = None,
    comparative_deltas: list[ComparativeMetricDelta] | None = None,
    alignment: GraphAlignment | None = None,
) -> EvaluationReportDetail:
    """Translate ``episteme_eval`` slice results into Studio ``EvaluationReportDetail``."""
    key_metrics: dict[str, float] = {}
    stage_results: list[EvaluationLevelResult] = []
    now = datetime.now(UTC)

    for sl in slices:
        m_vals: list[EvaluationMetricValue] = []
        for m in sl.metrics:
            passes: bool | None = None
            if m.threshold is not None:
                passes = (
                    m.value >= m.threshold
                    if m.higher_is_better
                    else m.value <= m.threshold
                )
            ev_m = EvaluationMetricValue(
                name=m.name,
                value=float(m.value),
                unit=m.unit,
                threshold=m.threshold,
                passes_threshold=passes,
            )
            m_vals.append(ev_m)
            key_metrics[m.name] = float(m.value)
            if m.name == "component_completeness":
                mcc_alias = EvaluationMetricValue(
                    name="mcc",
                    value=float(m.value),
                    unit=m.unit,
                    threshold=m.threshold,
                    passes_threshold=passes,
                )
                m_vals.append(mcc_alias)
                key_metrics["mcc"] = float(m.value)

        threshold_checks = [
            mv.passes_threshold for mv in m_vals if mv.passes_threshold is not None
        ]
        slice_outcome = (
            EvaluationOutcome.PASS if all(threshold_checks) else EvaluationOutcome.FAIL
        )
        stage_results.append(
            EvaluationLevelResult(
                run_id=run_id,
                level="stage",
                phase_name=sl.evaluator_name,
                dataset_ref=dataset_ref,
                outcome=slice_outcome,
                metrics=m_vals,
                notes={},
                evaluated_at=now,
            )
        )

    results_by_lvl: dict[str, list[EvaluationLevelResult]] = {"stage": stage_results}
    overall_outcome = (
        EvaluationOutcome.PASS
        if stage_results
        and all(
            r.outcome in (EvaluationOutcome.PASS, EvaluationOutcome.WARNING)
            for r in stage_results
        )
        else EvaluationOutcome.FAIL
    )

    decomp = parse_model_decomposition_table(summary_markdown)
    poset = parse_poset_detail(summary_markdown, key_metrics)
    retrieval = retrieval_detail or parse_retrieval_detail(
        summary_markdown, key_metrics
    )
    polarity = parse_polarity_detail(key_metrics)
    deltas = comparative_deltas or []

    return EvaluationReportDetail(
        contract_report=EvaluationReport(
            evaluation_id=evaluation_id,
            dataset_id=dataset_ref,
            provenance=ProvenanceBinding(run_id=run_id, authoritative=False),
            slices=tuple(slices),
            alignments=(alignment,) if alignment is not None else (),
            outcome=overall_outcome.value,
            summary=summary_markdown,
            created_at=now,
        ),
        evaluation_id=evaluation_id,
        run_ids=[run_id],
        dataset_ref=dataset_ref,
        dataset_type=dataset_type,
        outcome=overall_outcome,
        created_at=now,
        key_metrics=key_metrics,
        has_markdown=bool(summary_markdown),
        has_baseline=bool(deltas),
        results_by_level=results_by_lvl,
        model_decomposition=decomp,
        poset_detail=poset,
        polarity_detail=polarity,
        retrieval_detail=retrieval,
        comparative_deltas=deltas,
        summary_markdown=summary_markdown,
    )


def _persist_evaluation_report(
    reports_dir: Path, detail: EvaluationReportDetail, full_markdown: str
) -> None:
    """Persist generated report JSON and Markdown into reports_dir."""
    try:
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_name = detail.run_ids[0] if detail.run_ids else detail.evaluation_id
        json_file = reports_dir / f"report_{report_name}.json"
        md_file = reports_dir / f"report_{report_name}.md"

        with open(json_file, "w", encoding="utf-8") as f:
            f.write(detail.model_dump_json(indent=2))

        if detail.structuralist_replay is None:
            with open(md_file, "w", encoding="utf-8") as f:
                f.write(full_markdown)
    except Exception as e:  # noqa: BLE001 baseline
        logger.error("Failed to persist evaluation report to %s: %s", reports_dir, e)
