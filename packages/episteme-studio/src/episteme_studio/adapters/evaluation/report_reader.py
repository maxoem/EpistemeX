"""Read saved evaluation reports and attached contracts."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from episteme_contracts.ablation import AblationArtifact, ablation_artifact_filename
from episteme_contracts.evaluation import EvaluationReport
from episteme_contracts.robustness import (
    RobustnessArtifact,
    robustness_artifact_filename,
)

from episteme_studio.domain.evaluation import (
    CalibrationReportDetail,
    EvaluationGraphOverlay,
    EvaluationReportDetail,
    EvaluationReportSummary,
    GroundingEvaluationDetail,
    LeaderboardRequest,
    LeaderboardResponse,
    NoiseRobustnessReportDetail,
    RetrievalDiagnosticsResponse,
)
from episteme_studio.fixtures import get_fixture_reports_dir

logger = logging.getLogger(__name__)


from episteme_studio.adapters.evaluation.calibration_diagnostics import (
    get_calibration_report,
)
from episteme_studio.adapters.evaluation.evidence_diagnostics import get_evidence_detail
from episteme_studio.adapters.evaluation.graph_overlay import (
    build_persisted_overlay,
    filter_overlay,
)
from episteme_studio.adapters.evaluation.report_export import export_report
from episteme_studio.adapters.evaluation.report_leaderboard import compute_leaderboard
from episteme_studio.adapters.evaluation.report_projection import (
    map_json_to_detail,
    map_json_to_summary,
)
from episteme_studio.adapters.evaluation.retrieval_diagnostics import (
    get_retrieval_diagnostics,
    project_saved_retrieval,
)
from episteme_studio.ports.read import CatalogIndexPort
from episteme_studio.security import resolve_safe_child


class EvaluationReportReader:
    """Read file-backed evaluation reports and robustness results."""

    def __init__(
        self,
        reports_dir: Path | str = "evaluation/reports",
        include_fixtures: bool = False,
        catalog: CatalogIndexPort | None = None,
    ) -> None:
        """Bind the reports directory and optional demo report source."""
        self.reports_dir = Path(reports_dir)
        self.include_fixtures = include_fixtures
        self.catalog = catalog

    def _resolve_search_reports_dirs(self) -> list[Path]:
        """Resolve all candidate directories hosting evaluation reports."""
        dirs: list[Path] = []
        if self.reports_dir.is_dir():
            dirs.append(self.reports_dir)
        if self.include_fixtures:
            try:
                f_rep = get_fixture_reports_dir()
                if f_rep.is_dir() and f_rep not in dirs:
                    dirs.append(f_rep)
            except Exception:  # noqa: BLE001, S110 baseline
                pass
        return dirs

    def list_reports(
        self,
        run_id: str | None = None,
        outcome: str | None = None,
    ) -> list[EvaluationReportSummary]:
        """Scan reports_dir and return summary descriptors for all serialized reports.

        Parameters
        ----------
        run_id : str or None, optional
            Filter by participating run identifier.
        outcome : str or None, optional
            Filter by evaluation outcome ('pass', 'fail', 'warning').

        Returns
        -------
        list of EvaluationReportSummary
            Summaries sorted by generation timestamp (newest first).
        """
        return [
            summary
            for summary, _ in self._iter_report_summaries(
                run_id=run_id, outcome=outcome
            )
        ]

    def _iter_report_summaries(
        self,
        *,
        run_id: str | None = None,
        outcome: str | None = None,
    ) -> Iterator[tuple[EvaluationReportSummary, dict[str, Any]]]:
        """Scan report JSON in catalog precedence order, deduplicated by ID."""
        seen_eval_ids: set[str] = set()

        for s_dir in self._resolve_search_reports_dirs():
            for p in sorted(
                s_dir.glob("report_*.json"),
                key=lambda f: f.stat().st_mtime,
                reverse=True,
            ):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    summary = map_json_to_summary(data, p)
                    if summary.evaluation_id in seen_eval_ids:
                        continue
                    if run_id and run_id not in summary.run_ids:
                        continue
                    if outcome and summary.outcome.value.lower() != outcome.lower():
                        continue

                    seen_eval_ids.add(summary.evaluation_id)
                    yield summary, data
                except Exception as e:  # noqa: BLE001 baseline
                    logger.debug("Error reading report JSON %s: %s", p, e)

    def get_report(self, evaluation_id: str) -> EvaluationReportDetail | None:
        """Load and parse the complete detailed report for an evaluation ID.

        Parameters
        ----------
        evaluation_id : str
            Evaluation identifier (e.g. 'eval_run_01' or 'run_01').

        Returns
        -------
        EvaluationReportDetail or None
            Detailed report if found, None otherwise.
        """
        target_file = self._find_report_file(evaluation_id)
        return self._read_report(target_file) if target_file is not None else None

    def _find_report_file(self, evaluation_id: str) -> Path | None:
        """Locate the selected report file using the configured directory precedence."""
        search_dirs = self._resolve_search_reports_dirs()
        if not search_dirs:
            return None

        # Clean search keys
        clean_id = evaluation_id.removeprefix("eval_")
        target_file: Path | None = None

        for s_dir in search_dirs:
            candidates = [
                s_dir / f"report_{clean_id}.json",
                s_dir / f"report_{evaluation_id}.json",
                s_dir / f"report_eval_{clean_id}.json",
            ]
            for cand in candidates:
                if cand.is_file():
                    target_file = cand
                    break
            if target_file:
                break

        if not target_file:
            # Fallback search across directory
            for s_dir in search_dirs:
                for p in s_dir.glob("*.json"):
                    if p.name.startswith("overlay_"):
                        continue
                    try:
                        with open(p, "r", encoding="utf-8") as f:
                            d = json.load(f)
                        if (
                            d.get("evaluation_id") == evaluation_id
                            or clean_id in d.get("run_ids", [])
                            or (d.get("provenance") or {}).get("run_id") == clean_id
                        ):
                            target_file = p
                            break
                    except Exception:  # noqa: BLE001, S112 baseline
                        continue
                if target_file:
                    break

        return target_file

    def _read_report(self, target_file: Path) -> EvaluationReportDetail | None:
        """Read a selected report and its companion Markdown file."""
        try:
            with open(target_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("structuralist_replay") is not None:
                return map_json_to_detail(data, target_file)
            md_path = target_file.with_suffix(".md")
            md_content = (
                md_path.read_text(encoding="utf-8") if md_path.is_file() else ""
            )
            return map_json_to_detail(data, target_file, md_content=md_content)
        except Exception as e:  # noqa: BLE001 baseline
            logger.error(
                "Failed to parse evaluation report detail from %s: %s", target_file, e
            )
            return None

    def get_robustness_report(
        self, evaluation_id: str
    ) -> RobustnessArtifact | NoiseRobustnessReportDetail | None:
        """Read a measured study by ID, or a bundled demo curve in demo mode."""
        try:
            path = resolve_safe_child(
                self.reports_dir, robustness_artifact_filename(evaluation_id)
            )
            artifact = RobustnessArtifact.model_validate_json(path.read_bytes())
            if artifact.evaluation_id != evaluation_id:
                raise ValueError("Robustness artifact ID does not match the request.")
        except FileNotFoundError:
            return (
                self._read_demo_robustness(evaluation_id)
                if self.include_fixtures
                else None
            )
        except (OSError, ValueError) as exc:
            logger.warning("Unable to read robustness study %s: %s", evaluation_id, exc)
            raise ValueError("Unreadable robustness study artifact.") from exc
        return artifact

    def _read_demo_robustness(
        self, evaluation_id: str
    ) -> NoiseRobustnessReportDetail | None:
        """Read an explicitly bundled, historical demo curve."""
        root = get_fixture_reports_dir()
        clean_id = evaluation_id.removeprefix("eval_")
        for demo_id in dict.fromkeys((evaluation_id, clean_id, f"eval_{clean_id}")):
            try:
                path = resolve_safe_child(root, f"robustness_{demo_id}.json")
                return NoiseRobustnessReportDetail.model_validate_json(
                    path.read_bytes()
                )
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                logger.warning(
                    "Unable to read demo robustness curve %s: %s", demo_id, exc
                )
        return None

    def get_ablation_study(self, study_id: str) -> AblationArtifact | None:
        """Read a canonical study by ID and reject invalid or mismatched artifacts."""
        try:
            path = resolve_safe_child(
                self.reports_dir, ablation_artifact_filename(study_id)
            )
            study = AblationArtifact.model_validate_json(path.read_bytes())
            if study.result.study_id != study_id:
                raise ValueError(
                    "Ablation artifact study ID does not match the request."
                )
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Unable to read ablation study %s: %s", study_id, exc)
            raise ValueError("Unreadable ablation study artifact.") from exc
        return study

    def build_graph_overlay(
        self,
        evaluation_id: str,
        include_ghosts: bool = True,
        filter_status: str | None = None,
    ) -> EvaluationGraphOverlay | None:
        """Project saved alignment or the selected bundled demo overlay."""
        path = self._find_report_file(evaluation_id)
        if path is None:
            return None
        report = self._read_report(path)
        if report is None:
            return None
        if report.contract_report is not None:
            return build_persisted_overlay(
                report.contract_report,
                include_ghosts=include_ghosts,
                filter_status=filter_status,
            )
        if not self.include_fixtures or path.parent != get_fixture_reports_dir():
            return None
        overlay_path = path.with_name(f"overlay_{path.name.removeprefix('report_')}")
        try:
            overlay = EvaluationGraphOverlay.model_validate_json(
                overlay_path.read_bytes()
            )
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Unable to read demo overlay %s: %s", overlay_path, exc)
            return None
        if (
            overlay.evaluation_id != report.evaluation_id
            or overlay.run_id not in report.run_ids
        ):
            return None
        return filter_overlay(overlay, filter_status)

    def get_calibration_report(
        self, evaluation_id: str, min_confidence_filter: float = 0.85, limit: int = 50
    ) -> CalibrationReportDetail | None:
        """Project calibration for the requested evaluation."""
        return get_calibration_report(
            evaluation_id, self.get_report(evaluation_id), min_confidence_filter, limit
        )

    def get_evidence_detail(
        self, evaluation_id: str, component_id: str
    ) -> GroundingEvaluationDetail:
        """Return the existing evidence view for a component."""
        return get_evidence_detail(evaluation_id, component_id)

    def get_retrieval_diagnostics(
        self, evaluation_id: str, failed_only: bool = False, limit: int = 100
    ) -> RetrievalDiagnosticsResponse | None:
        """Project saved query retrieval diagnostics when a contract is present."""
        report = self.get_report(evaluation_id)
        if report is not None and report.contract_report is not None:
            return project_saved_retrieval(
                evaluation_id, report.contract_report, failed_only, limit
            )
        return get_retrieval_diagnostics(evaluation_id, failed_only, limit)

    def compute_leaderboard(self, request: LeaderboardRequest) -> LeaderboardResponse:
        """Project legacy summaries and canonical report contracts onto the leaderboard."""
        reports: list[tuple[EvaluationReportSummary, EvaluationReport | None]] = []
        for summary, data in self._iter_report_summaries():
            if "provenance" in data and "dataset_id" in data:
                contract = data
            else:
                contract = data.get("contract_report")
            try:
                report = (
                    EvaluationReport.model_validate(contract)
                    if contract is not None
                    else None
                )
            except ValueError:
                logger.warning(
                    "Ignoring invalid report contract for %s", summary.evaluation_id
                )
                continue
            reports.append((summary, report))
        return compute_leaderboard(reports, request, self.catalog)

    def export_report(
        self, evaluation_id: str, format: str = "latex"
    ) -> tuple[str, str]:
        """Serialize an evaluation report in the requested external format."""
        return export_report(evaluation_id, self.get_report(evaluation_id), format)
