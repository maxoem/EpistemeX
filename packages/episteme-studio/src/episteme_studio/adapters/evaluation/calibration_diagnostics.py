"""Project the existing calibration diagnostics."""

from __future__ import annotations

import json

from episteme_contracts.evaluation import EvaluationReport
from pydantic import ValidationError

from episteme_studio.domain.evaluation import (
    CalibrationBinDetail,
    CalibrationReportDetail,
    EvaluationReportDetail,
)
from episteme_studio.fixtures import get_fixture_reports_dir


def get_calibration_report(
    evaluation_id: str,
    report: EvaluationReportDetail | None,
    min_confidence_filter: float = 0.85,
    limit: int = 50,
) -> CalibrationReportDetail | None:
    """Project saved calibration diagnostics or the bundled historical example.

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
    if report is not None and report.contract_report is not None:
        return project_saved_calibration(evaluation_id, report.contract_report)

    path = get_fixture_reports_dir() / "calibration_demo.json"
    fixture = json.loads(path.read_bytes())
    assertions = fixture.pop("high_confidence_hallucinations")
    scenario = (
        "dissonance"
        if any(
            k in evaluation_id.lower() for k in ("festinger", "cognitive", "dissonance")
        )
        else "historical"
    )
    run_id = report.run_ids[0] if report and report.run_ids else evaluation_id
    return CalibrationReportDetail.model_validate(
        {
            **fixture,
            "evaluation_id": evaluation_id,
            "run_id": run_id,
            "high_confidence_hallucinations": [
                {
                    **item,
                    "assertion_id": item["assertion_id"].format(
                        evaluation_id=evaluation_id
                    ),
                }
                for item in assertions[scenario][:limit]
            ],
        }
    )


def project_saved_calibration(
    evaluation_id: str, report: EvaluationReport
) -> CalibrationReportDetail | None:
    """Project scores and reliability bins from the same saved calibration slice."""
    for result in report.slices:
        raw_bins = result.metadata.get("reliability_bins")
        scores = {metric.name: metric for metric in result.metrics}
        if not isinstance(raw_bins, list) or not {"ece", "mce", "brier_score"}.issubset(
            scores
        ):
            continue
        try:
            bins = [
                CalibrationBinDetail(
                    bin_index=row["bin_index"],
                    bin_lower=row["lower"],
                    bin_upper=row["upper"],
                    sample_count=row["count"],
                    mean_confidence=row["mean_confidence"],
                    empirical_accuracy=row["empirical_accuracy"],
                    calibration_gap=row["gap"],
                )
                for row in raw_bins
            ]
        except (KeyError, TypeError, ValidationError):
            continue
        ece = scores["ece"]
        return CalibrationReportDetail(
            evaluation_id=evaluation_id,
            run_id=report.provenance.run_id,
            expected_calibration_error=ece.value,
            maximum_calibration_error=scores["mce"].value,
            brier_score=scores["brier_score"].value,
            is_well_calibrated=ece.passes_threshold,
            num_samples=ece.sample_size
            if ece.sample_size is not None
            else sum(item.sample_count for item in bins),
            bins=bins,
            chart_series={
                "categories": [
                    f"[{item.bin_lower:g}-{item.bin_upper:g}]" for item in bins
                ],
                "accuracies": [item.empirical_accuracy for item in bins],
                "confidences": [item.mean_confidence for item in bins],
                "counts": [item.sample_count for item in bins],
            },
        )
    return None
