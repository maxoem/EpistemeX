"""Persist human evaluation decisions and export curation contracts."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any

from episteme_contracts.curation import EpistemicCurationLedger, RelationOverride
from episteme_contracts.evaluation import EvaluationJudgment, EvaluationReport
from episteme_contracts.fingerprint import stable_fingerprint
from pydantic import TypeAdapter

from episteme_studio.adapters.evaluation.adjudication_queue import (
    get_adjudication_queue,
)
from episteme_studio.domain.errors import NodeAdjudicationConflictError
from episteme_studio.domain.evaluation import (
    AdjudicationDecision,
    AdjudicationQueueResponse,
    AdjudicationRequest,
    AdjudicationResponse,
    EdgeAdjudicationItem,
    EvaluationCurationExport,
    NodeAdjudicationItem,
    NodeAdjudicationRequest,
    NodeAdjudicationResponse,
)

logger = logging.getLogger(__name__)

type AdjudicationItem = EdgeAdjudicationItem | NodeAdjudicationItem
_ADJUDICATIONS = TypeAdapter(list[EdgeAdjudicationItem | NodeAdjudicationItem])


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


def _adjudication_order(item: AdjudicationItem) -> tuple[datetime, str]:
    """Order reviews by time and use the ID to break timestamp ties."""
    timestamp = item.adjudicated_at
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return timestamp, item.adjudication_id


def _evaluation_judgment(item: AdjudicationItem) -> EvaluationJudgment:
    """Translate a review to an immutable judgment on its entity pair or edge."""
    if isinstance(item, NodeAdjudicationItem):
        return EvaluationJudgment(
            artifact_ref=stable_fingerprint([item.run_id, item.entity_ids]),
            rubric_id="studio.node-alignment",
            criterion="node_alignment",
            level=item.decision,
            score=float(item.decision == "must_link"),
            reviewer_id=item.adjudicated_by,
            run_id=item.run_id,
            notes=item.rationale,
            judged_at=item.adjudicated_at,
        )
    return EvaluationJudgment(
        artifact_ref=stable_fingerprint(
            [
                item.run_id or item.evaluation_id,
                item.predicted_edge.get("edge_key") or _edge_parts(item.predicted_edge),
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


def _export_curation(
    directory: Path, stored_items: list[AdjudicationItem]
) -> EvaluationCurationExport:
    """Publish content-addressed ledger and judgment snapshots."""
    ledger = EpistemicCurationLedger()
    ordered_items = sorted(stored_items, key=_adjudication_order)
    for item in ordered_items:
        if isinstance(item, NodeAdjudicationItem):
            if item.decision == "must_link":
                ledger.cannot_link_entities.discard(item.entity_ids)
                ledger.must_link_entities.add(item.entity_ids)
            else:
                ledger.must_link_entities.discard(item.entity_ids)
                ledger.cannot_link_entities.add(item.entity_ids)
            continue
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
    ledger_data["must_link_entities"] = sorted(ledger_data["must_link_entities"])
    ledger_data["cannot_link_entities"] = sorted(ledger_data["cannot_link_entities"])
    fingerprint = stable_fingerprint(ledger_data)
    ledger_path = directory / f"ledger_{fingerprint}.json"
    judgments = [
        _evaluation_judgment(item).model_dump(mode="json") for item in ordered_items
    ]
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
        return [
            item
            for item in self._read_adjudications()
            if isinstance(item, EdgeAdjudicationItem)
        ]

    def list_node_adjudications(self) -> list[NodeAdjudicationItem]:
        """Retrieve recorded node decisions with their reviewer provenance."""
        return [
            item
            for item in self._read_adjudications()
            if isinstance(item, NodeAdjudicationItem)
        ]

    def _read_adjudications(self) -> list[AdjudicationItem]:
        """Read the shared edge and node decision store."""
        path = self._get_adjudications_path()
        try:
            return _ADJUDICATIONS.validate_json(path.read_bytes())
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            logger.exception("Failed to load adjudications from %s", path)
            raise

    def _merge_adjudications(
        self, updates: Sequence[AdjudicationItem]
    ) -> list[AdjudicationItem]:
        """Merge decision records while retaining original timestamps on retries."""
        existing = {
            (type(item), item.adjudication_id): item
            for item in self._read_adjudications()
        }
        for item in updates:
            key = (type(item), item.adjudication_id)
            prior = existing.get(key)
            if prior is not None:
                retry = item
                if "adjudicated_at" not in item.model_fields_set:
                    retry = item.model_copy(update={"adjudicated_at": prior.adjudicated_at})
                if retry == prior:
                    continue
                if isinstance(item, NodeAdjudicationItem):
                    raise NodeAdjudicationConflictError(
                        f"Node adjudication '{item.adjudication_id}' already records a different review."
                    )
            existing[key] = item
        return list(existing.values())

    def _write_adjudications(self, items: list[AdjudicationItem]) -> None:
        """Atomically replace the current review records after publishing the revision."""
        _write_json(
            self._get_adjudications_path(),
            [item.model_dump(mode="json") for item in items],
        )

    def save_node_adjudications(
        self, request: NodeAdjudicationRequest
    ) -> NodeAdjudicationResponse:
        """Publish node reviews to the same ledger as existing edge decisions."""
        with self._lock:
            items = self._merge_adjudications(request.items)
            revision = _export_curation(self.directory, items)
            self._write_adjudications(items)
        return NodeAdjudicationResponse(
            adjudicated_count=len(request.items),
            stored_items=[
                item for item in items if isinstance(item, NodeAdjudicationItem)
            ],
            curation_export=revision,
        )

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
        stored_items = self._merge_adjudications(request.items)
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

        self._write_adjudications(stored_items)
        return AdjudicationResponse(
            adjudicated_count=len(request.items),
            stored_items=[
                item for item in stored_items if isinstance(item, EdgeAdjudicationItem)
            ],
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
        self, revision: EvaluationCurationExport, *, criterion: str | None = None
    ) -> list[EvaluationJudgment]:
        """Read the immutable judgment snapshot for a published revision."""
        data = json.loads(Path(revision.judgments_path).read_text(encoding="utf-8"))
        judgments = [EvaluationJudgment.model_validate(entry) for entry in data]
        return [
            judgment
            for judgment in judgments
            if criterion is None or judgment.criterion == criterion
        ]
