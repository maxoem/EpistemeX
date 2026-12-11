"""Persist human evaluation decisions and export curation contracts."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any

from episteme_contracts.curation import EpistemicCurationLedger, RelationOverride
from episteme_contracts.evaluation import EvaluationJudgment, EvaluationReport
from episteme_contracts.fingerprint import stable_fingerprint

from episteme_studio.adapters.evaluation.adjudication_queue import (
    get_adjudication_queue,
)
from episteme_studio.domain.evaluation import (
    AdjudicationDecision,
    AdjudicationQueueResponse,
    AdjudicationRequest,
    AdjudicationResponse,
    EdgeAdjudicationItem,
    EvaluationCurationExport,
)

logger = logging.getLogger(__name__)


def _edge_parts(edge: dict[str, Any]) -> tuple[str, str, str]:
    """Return the source, predicate, and target from supported edge payloads."""
    return (
        str(
            edge.get("source") or edge.get("source_id") or edge.get("subject_id") or ""
        ),
        str(
            edge.get("predicate")
            or edge.get("relation")
            or edge.get("relation_type")
            or ""
        ),
        str(edge.get("target") or edge.get("target_id") or edge.get("object_id") or ""),
    )


def _write_json(path: Path, payload: Any) -> None:
    """Atomically publish a whole JSON file in its destination directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def evaluation_judgments(items: list[EdgeAdjudicationItem]) -> list[EvaluationJudgment]:
    """Translate edge decisions to canonical judgments with reviewer provenance."""
    return [
        EvaluationJudgment(
            artifact_ref=stable_fingerprint(
                [
                    item.run_id or item.evaluation_id,
                    item.predicted_edge.get("edge_key")
                    or _edge_parts(item.predicted_edge),
                ]
            ),
            rubric_id="studio.edge-alignment",
            criterion="edge_alignment",
            level=item.decision.value,
            score=float(item.decision != AdjudicationDecision.FALSE_POSITIVE),
            reviewer_id=item.adjudicated_by or "",
            run_id=item.run_id,
            notes=item.rationale or "",
            judged_at=item.adjudicated_at,
        )
        for item in sorted(
            items, key=lambda item: (item.adjudicated_at, item.adjudication_id)
        )
    ]


def _export_curation(
    directory: Path, stored_items: list[EdgeAdjudicationItem]
) -> EvaluationCurationExport:
    """Publish content-addressed ledger and judgment snapshots."""
    ledger = EpistemicCurationLedger()
    for item in sorted(
        stored_items, key=lambda item: (item.adjudicated_at, item.adjudication_id)
    ):
        source, predicate, target = _edge_parts(item.predicted_edge)
        if item.decision == AdjudicationDecision.FALSE_POSITIVE:
            predicate = "REJECTED"
        elif item.decision == AdjudicationDecision.SCHEMA_ALIAS:
            predicate = item.alias_target or ""
        if source and target and predicate:
            ledger.relation_overrides[f"{source}::{target}"] = RelationOverride(
                source_id=source, target_id=target, relation_type=predicate
            )

    ledger_data = ledger.model_dump(mode="json")
    fingerprint = stable_fingerprint(ledger_data)
    ledger_path = directory / f"ledger_{fingerprint}.json"
    judgments = [j.model_dump(mode="json") for j in evaluation_judgments(stored_items)]
    judgments_path = directory / f"judgments_{stable_fingerprint(judgments)}.json"
    _write_json(ledger_path, ledger_data)
    _write_json(judgments_path, judgments)
    return EvaluationCurationExport(
        ledger_path=str(ledger_path.resolve()),
        judgments_path=str(judgments_path.resolve()),
        curation_ledger_fingerprint=fingerprint,
    )


class EvaluationCurationBridge:
    """Read and write file-backed curation artifacts."""

    def __init__(self, reports_dir: Path | str) -> None:
        """Bind the directory storing Studio curation artifacts."""
        self.directory = Path(reports_dir).parent / "adjudications"
        self._lock = Lock()

    def _get_adjudications_path(self) -> Path:
        """Resolve the persistent adjudications storage file path."""
        return self.directory / "adjudications.json"

    def list_adjudications(self) -> list[EdgeAdjudicationItem]:
        """Retrieve all registered human-in-the-loop edge review adjudications.

        Returns
        -------
        list of EdgeAdjudicationItem
            Stored adjudication records.
        """
        path = self._get_adjudications_path()
        if not path.is_file():
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return [EdgeAdjudicationItem.model_validate(item) for item in data]
        except Exception as e:  # noqa: BLE001 baseline
            logger.error("Failed to load adjudications from %s: %s", path, e)
            return []

    def save_adjudications(self, request: AdjudicationRequest) -> AdjudicationResponse:
        """Record human review adjudications and optionally export curated gold dataset.

        Parameters
        ----------
        request : AdjudicationRequest
            Submitted review items and target gold dataset destination.

        Returns
        -------
        AdjudicationResponse
            Summary of recorded adjudications and export status.
        """
        with self._lock:
            return self._save_adjudications(request)

    def _save_adjudications(self, request: AdjudicationRequest) -> AdjudicationResponse:
        """Publish a reviewed revision before updating the current decisions."""
        existing = {item.adjudication_id: item for item in self.list_adjudications()}
        for item in request.items:
            prior = existing.get(item.adjudication_id)
            if prior is not None and "adjudicated_at" not in item.model_fields_set:
                retry = item.model_copy(update={"adjudicated_at": prior.adjudicated_at})
                if retry == prior:
                    continue
            existing[item.adjudication_id] = item

        stored_items = list(existing.values())
        curation_export = (
            _export_curation(self.directory, stored_items) if stored_items else None
        )

        exported_path: str | None = None
        target_dest = request.export_dataset_path or request.gold_standard_path
        if target_dest:
            dest_file = Path(target_dest)
            dest_file.parent.mkdir(parents=True, exist_ok=True)

            gold_data: dict[str, Any] = {}
            if (
                request.gold_standard_path
                and Path(request.gold_standard_path).is_file()
            ):
                try:
                    with open(request.gold_standard_path, "r", encoding="utf-8") as gf:
                        gold_data = json.load(gf)
                except Exception:  # noqa: BLE001 baseline
                    gold_data = {}

            if "@graph" not in gold_data or not isinstance(gold_data["@graph"], list):
                gold_data = {
                    "@context": {
                        "@vocab": "https://episteme.ai/schema#",
                        "str": "https://episteme.ai/structuralist#",
                        "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
                    },
                    "@graph": [],
                }

            # Merge adjudications into gold standard graph
            for item in request.items:
                if item.decision == AdjudicationDecision.TRUE_POSITIVE:
                    src, pred, tgt = _edge_parts(item.predicted_edge)
                    if src and tgt and pred:
                        gold_data["@graph"].append(
                            {
                                "@id": f"{src}_{pred}_{tgt}",
                                "@type": "CuratedRelation",
                                "rdfs:label": pred,
                                "source": src,
                                "target": tgt,
                                "relation": pred,
                                "adjudicated_status": "true_positive",
                            }
                        )
                elif (
                    item.decision == AdjudicationDecision.SCHEMA_ALIAS
                    and item.alias_target
                ):
                    _, pred, _ = _edge_parts(item.predicted_edge)
                    if pred and isinstance(gold_data.get("@context"), dict):
                        gold_data["@context"][str(pred)] = str(item.alias_target)

            _write_json(dest_file, gold_data)
            exported_path = str(dest_file)

        _write_json(
            self._get_adjudications_path(),
            [item.model_dump(mode="json") for item in stored_items],
        )
        return AdjudicationResponse(
            adjudicated_count=len(request.items),
            stored_items=stored_items,
            exported_gold_path=exported_path,
            curation_export=curation_export,
            message=f"Recorded {len(request.items)} adjudications successfully.",
        )

    def get_adjudication_queue(
        self,
        evaluation_id: str,
        status: str = "pending",
        min_sim: float = 0.75,
        max_sim: float = 0.95,
        report: EvaluationReport | None = None,
    ) -> AdjudicationQueueResponse:
        """Combine queue candidates with the saved adjudication decisions."""
        return get_adjudication_queue(
            report.evaluation_id if report else evaluation_id,
            self.list_adjudications(),
            status,
            min_sim,
            max_sim,
            report,
        )

    def get_judgments(
        self, revision: EvaluationCurationExport
    ) -> list[EvaluationJudgment]:
        """Read the immutable judgment snapshot for a published revision."""
        data = json.loads(Path(revision.judgments_path).read_text(encoding="utf-8"))
        return [EvaluationJudgment.model_validate(entry) for entry in data]
