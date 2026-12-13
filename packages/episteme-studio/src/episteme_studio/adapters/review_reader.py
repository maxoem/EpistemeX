"""Pure read-plane adapter for unified HITL /review queues and non-destructive staging."""

from __future__ import annotations

import json
import os
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from episteme_contracts.curation import EpistemicCurationLedger, RelationOverride
from episteme_contracts.fingerprint import stable_fingerprint
from pydantic import ValidationError

from episteme_studio.domain.graph import GraphView, StudioEdge, StudioNode
from episteme_studio.domain.review import (
    BDUProjection,
    ExportCurationLedgerRequest,
    ExportCurationLedgerResponse,
    ReviewEvidenceAnchor,
    ReviewItemStatus,
    ReviewQueueCount,
    ReviewQueueItem,
    ReviewQueueKind,
    ReviewQueuePage,
    ReviewStagingState,
    ReviewSummary,
    StagedReviewOperation,
    StageReviewRequest,
)
from episteme_studio.ports.evaluation import EvaluationReadPort
from episteme_studio.ports.read import EvaluationArtifactPort

_ALL_QUEUES: tuple[ReviewQueueKind, ...] = (
    "conformal_borderline",
    "dialectical_conflict",
    "entity_resolution",
    "unmapped_predicates",
    "argument_harvesting",
    "eval_adjudication",
)

_CONFLICT_PREDICATES: frozenset[str] = frozenset(
    {"ATTACKS", "UNDERCUTS", "CONTRADICTS", "REBUTS", "DISPUTES", "REFUTES"}
)


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Atomically write JSON to ``path`` via temporary file and ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, default=str)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _clamp01(value: float) -> float:
    """Clamp a floating-point score into ``[0.0, 1.0]``."""
    return max(0.0, min(1.0, float(value)))


def _build_chunk_lookup(
    catalog: EvaluationArtifactPort,
    run_id: str,
) -> dict[str, ReviewEvidenceAnchor]:
    """Index L1 chunks for a run to resolve evidence previews without full-graph scans."""
    lookup: dict[str, ReviewEvidenceAnchor] = {}
    for doc_summary in catalog.list_documents(run_id):
        detail = catalog.get_document(run_id, doc_summary.doc_id)
        if detail is None:
            continue
        for chunk in detail.chunks:
            lookup[chunk.chunk_id] = ReviewEvidenceAnchor(
                chunk_id=chunk.chunk_id,
                doc_id=detail.doc_id,
                doc_title=detail.title or detail.doc_id,
                text=chunk.text,
            )
    return lookup


def _anchors_from_refs(
    refs: list[str],
    chunk_lookup: dict[str, ReviewEvidenceAnchor],
    highlight: str | None = None,
) -> list[ReviewEvidenceAnchor]:
    """Resolve chunk/anchor references into ``ReviewEvidenceAnchor`` instances."""
    anchors: list[ReviewEvidenceAnchor] = []
    seen: set[str] = set()
    for ref in refs:
        if not ref or ref in seen:
            continue
        seen.add(ref)
        hit = chunk_lookup.get(ref)
        if hit is not None:
            anchors.append(hit.model_copy(update={"highlight_substring": highlight}))
        else:
            anchors.append(
                ReviewEvidenceAnchor(
                    chunk_id=ref,
                    text=f"Source chunk {ref}",
                    highlight_substring=highlight,
                )
            )
    return anchors[:3]


def _extract_source_anchors(
    props: dict[str, Any],
    chunk_lookup: dict[str, ReviewEvidenceAnchor],
    highlight: str | None = None,
) -> list[ReviewEvidenceAnchor]:
    """Extract grounded L1 ``ReviewEvidenceAnchor`` objects from node/edge properties."""
    raw_anchors = props.get("source_anchors")
    anchors: list[ReviewEvidenceAnchor] = []
    if isinstance(raw_anchors, list):
        for entry in raw_anchors[:3]:
            if isinstance(entry, dict):
                chunk_id = str(entry.get("chunk_id") or entry.get("id") or "")
                if not chunk_id:
                    continue
                doc_match = chunk_lookup.get(chunk_id)
                text = str(
                    entry.get("text")
                    or (doc_match.text if doc_match else "")
                    or f"Source chunk {chunk_id}"
                )
                doc_id = (
                    str(entry["doc_id"])
                    if entry.get("doc_id")
                    else (doc_match.doc_id if doc_match else None)
                )
                doc_title = (
                    str(entry["doc_title"])
                    if entry.get("doc_title")
                    else (doc_match.doc_title if doc_match else None)
                )
                start_char = (
                    int(entry["start_char"])
                    if isinstance(entry.get("start_char"), int)
                    else None
                )
                end_char = (
                    int(entry["end_char"])
                    if isinstance(entry.get("end_char"), int)
                    else None
                )
                anchors.append(
                    ReviewEvidenceAnchor(
                        chunk_id=chunk_id,
                        doc_id=doc_id,
                        doc_title=doc_title,
                        text=text,
                        start_char=start_char,
                        end_char=end_char,
                        highlight_substring=highlight,
                    )
                )
    if anchors:
        return anchors
    chunk_ids: list[str] = []
    raw_chunks = props.get("chunk_ids") or props.get("evidence_chunks")
    if isinstance(raw_chunks, list):
        chunk_ids.extend(str(c) for c in raw_chunks if c)
    if props.get("chunk_id"):
        chunk_ids.append(str(props["chunk_id"]))
    return _anchors_from_refs(chunk_ids, chunk_lookup, highlight=highlight)


class ReviewQueueReader:
    """Pure read-plane projection of 6 epistemic HITL queues and non-destructive staging.

    Parameters
    ----------
    catalog : EvaluationArtifactPort
        Read-plane artifact catalog and graph projection port.
    reports : EvaluationReadPort
        Read-plane evaluation report port for ``eval_adjudication`` links.
    storage_root : Path or None, optional
        Base directory for non-destructive staging files and exported ledgers.
    """

    def __init__(
        self,
        catalog: EvaluationArtifactPort,
        reports: EvaluationReadPort,
        storage_root: Path | None = None,
    ) -> None:
        self._catalog = catalog
        self._reports = reports
        self._storage_root = storage_root or Path(".")

    def _run_curation_dir(self, run_id: str) -> Path:
        """Return the run-scoped directory for non-destructive staging & ledgers."""
        safe_run = run_id.replace("/", "_").replace("\\", "_")
        return self._storage_root / ".studio_curation" / safe_run

    def _staging_path(self, run_id: str) -> Path:
        """Return the path to the run-scoped staging JSON file."""
        return self._run_curation_dir(run_id) / "review_staging.json"

    def _load_staged_map(self, run_id: str) -> dict[str, StagedReviewOperation]:
        """Load staged operations keyed by ``item_id``."""
        path = self._staging_path(run_id)
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        items = raw.get("staged_operations", []) if isinstance(raw, dict) else []
        out: dict[str, StagedReviewOperation] = {}
        for entry in items:
            try:
                op = StagedReviewOperation.model_validate(entry)
                out[op.item_id] = op
            except ValidationError:
                continue
        return out

    def _save_staged_map(
        self, run_id: str, staged: dict[str, StagedReviewOperation]
    ) -> None:
        """Persist staged operations to the run-scoped sidecar file."""
        ordered = [staged[k].model_dump(mode="json") for k in sorted(staged)]
        _atomic_write_json(
            self._staging_path(run_id),
            {"run_id": run_id, "staged_operations": ordered},
        )

    def _is_t0_root(self, node: StudioNode) -> bool:
        """Return True if the node represents a foundational T0 axiom root."""
        props = node.props
        return bool(
            props.get("is_t0_root")
            or props.get("stratum") == "T0"
            or props.get("is_foundational")
            or node.type in {"T0Axiom", "FoundationalAxiom"}
        )

    def _compute_bdu(
        self,
        edge: StudioEdge,
        src_node: StudioNode | None,
        tgt_node: StudioNode | None,
    ) -> BDUProjection:
        """Project neutral 3-state ⟨B, D, U⟩ values from node/edge epistemic signals."""
        props = edge.props
        b_raw = props.get("b_score")
        d_raw = props.get("d_score")
        u_raw = props.get("u_score")
        if (
            isinstance(b_raw, (int, float))
            and isinstance(d_raw, (int, float))
            and isinstance(u_raw, (int, float))
        ):
            total = max(1e-9, float(b_raw) + float(d_raw) + float(u_raw))
            return BDUProjection(
                b=_clamp01(float(b_raw) / total),
                d=_clamp01(float(d_raw) / total),
                u=_clamp01(float(u_raw) / total),
                worldview=str(props.get("worldview") or "grounded"),
                controversy_volatility=float(
                    props.get("controversy_volatility") or 0.0
                ),
            )
        src_strength = (
            float(src_node.qbaf_tau)
            if src_node and src_node.qbaf_tau is not None
            else (
                float(src_node.modal_strength)
                if src_node and src_node.modal_strength is not None
                else 0.5
            )
        )
        tgt_strength = (
            float(tgt_node.qbaf_tau)
            if tgt_node and tgt_node.qbaf_tau is not None
            else (
                float(tgt_node.modal_strength)
                if tgt_node and tgt_node.modal_strength is not None
                else 0.5
            )
        )
        weight = float(edge.weight) if edge.weight is not None else 0.5
        belief = _clamp01((src_strength + (1.0 - tgt_strength)) * 0.35)
        disbelief = _clamp01(weight * 0.45)
        uncertainty = _clamp01(max(0.1, 1.0 - belief - disbelief))
        total = max(1e-9, belief + disbelief + uncertainty)
        volatility = _clamp01(
            (
                src_node.volatility_index
                if src_node and src_node.volatility_index is not None
                else 0.0
            )
            or (abs(src_strength - tgt_strength) + weight * 0.25)
        )
        return BDUProjection(
            b=round(belief / total, 4),
            d=round(disbelief / total, 4),
            u=round(uncertainty / total, 4),
            worldview="grounded",
            controversy_volatility=round(volatility, 4),
        )

    def _project_items(self, run_id: str) -> list[ReviewQueueItem]:
        """Project all 6 epistemic queues deterministically for ``run_id``."""
        run = self._catalog.get_run(run_id)
        if run is None:
            raise KeyError(run_id)

        graph: GraphView = self._catalog.get_graph(run_id, budget=2500)
        chunk_lookup = _build_chunk_lookup(self._catalog, run_id)
        staged_map = self._load_staged_map(run_id)

        node_by_id: dict[str, StudioNode] = {n.id: n for n in graph.nodes}
        degree: dict[str, int] = defaultdict(int)
        for edge in graph.edges:
            degree[edge.source] += 1
            degree[edge.target] += 1
        max_degree = max(degree.values(), default=1)

        items: list[ReviewQueueItem] = []

        # 1. Conformal borderline items (|C(X)| > 1)
        for node in graph.nodes:
            raw_set = node.props.get("conformal_set")
            set_list = [str(x) for x in raw_set] if isinstance(raw_set, list) else []
            set_size = node.conformal_set_size or (
                len(set_list) if len(set_list) > 1 else None
            )
            if set_size is not None and set_size > 1:
                is_t0 = self._is_t0_root(node)
                deg_norm = degree[node.id] / max(1, max_degree)
                impact = _clamp01(
                    0.45
                    + 0.12 * min(set_size - 1, 3)
                    + 0.2 * deg_norm
                    + (0.2 if is_t0 else 0.0)
                )
                item_id = f"conformal:{stable_fingerprint([run_id, node.id])[:16]}"
                items.append(
                    ReviewQueueItem(
                        item_id=item_id,
                        run_id=run_id,
                        queue="conformal_borderline",
                        title=f"Conformal ambiguity on {node.label or node.id}",
                        rationale=(
                            f"System-1/System-2 conformal prediction set |C(X)| = {set_size}"
                            + (f" ({', '.join(set_list)})" if set_list else "")
                        ),
                        impact_score=round(impact, 4),
                        is_t0_root=is_t0,
                        conformal_set_size=set_size,
                        conformal_set=set_list,
                        node_ids=[node.id],
                        candidate_actions=["conformal_resolve", "retire_spurious"],
                        evidence=_extract_source_anchors(
                            node.props, chunk_lookup, highlight=node.label
                        ),
                    )
                )

        # 2. Dialectical conflicts (<B, D, U> neutral projection)
        for edge in graph.edges:
            pred_upper = (edge.type or "").upper()
            is_conflict = (
                pred_upper in _CONFLICT_PREDICATES
                or edge.polarity == -1
                or bool(edge.props.get("dialectical_tension"))
            )
            if not is_conflict:
                continue
            src_node = node_by_id.get(edge.source)
            tgt_node = node_by_id.get(edge.target)
            is_t0 = bool(
                (src_node and self._is_t0_root(src_node))
                or (tgt_node and self._is_t0_root(tgt_node))
            )
            bdu = self._compute_bdu(edge, src_node, tgt_node)
            deg_norm = (degree[edge.source] + degree[edge.target]) / max(
                1, 2 * max_degree
            )
            impact = _clamp01(
                0.4
                + 0.25 * bdu.controversy_volatility
                + 0.15 * deg_norm
                + (0.2 if is_t0 else 0.0)
            )
            src_label = src_node.label if src_node else edge.source
            tgt_label = tgt_node.label if tgt_node else edge.target
            item_id = f"conflict:{stable_fingerprint([run_id, edge.id])[:16]}"
            items.append(
                ReviewQueueItem(
                    item_id=item_id,
                    run_id=run_id,
                    queue="dialectical_conflict",
                    title=f"{src_label} -[{edge.type}]-> {tgt_label}",
                    rationale=(
                        f"Dialectical tension ⟨B={bdu.b:.2f}, D={bdu.d:.2f}, U={bdu.u:.2f}⟩ "
                        f"(volatility {bdu.controversy_volatility:.2f}). Preserve paradigm tension or adjudicate."
                    ),
                    impact_score=round(impact, 4),
                    is_t0_root=is_t0,
                    bdu=bdu,
                    node_ids=[edge.source, edge.target],
                    edge_id=edge.id,
                    predicate=edge.type,
                    candidate_actions=[
                        "mark_paradigm_tension",
                        "invert_polarity",
                        "retire_spurious",
                    ],
                    evidence=_extract_source_anchors(
                        edge.props, chunk_lookup, highlight=edge.type
                    ),
                )
            )

        # 3. Entity resolution candidates (lexical/alias collisions among L2 entities)
        l2_nodes = [n for n in graph.nodes if n.layer == 2]
        by_norm: dict[str, list[StudioNode]] = defaultdict(list)
        for node in l2_nodes:
            norm = "".join(ch.lower() for ch in (node.label or node.id) if ch.isalnum())
            if norm:
                by_norm[norm].append(node)
        seen_pairs: set[tuple[str, str]] = set()
        for norm_key, group in sorted(by_norm.items()):
            if len(group) < 2:
                continue
            for idx in range(len(group) - 1):
                a, b = group[idx], group[idx + 1]
                pair = (min(a.id, b.id), max(a.id, b.id))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                is_t0 = self._is_t0_root(a) or self._is_t0_root(b)
                deg_norm = (degree[a.id] + degree[b.id]) / max(1, 2 * max_degree)
                impact = _clamp01(0.5 + 0.3 * deg_norm + (0.2 if is_t0 else 0.0))
                item_id = (
                    f"entity:{stable_fingerprint([run_id, pair[0], pair[1]])[:16]}"
                )
                items.append(
                    ReviewQueueItem(
                        item_id=item_id,
                        run_id=run_id,
                        queue="entity_resolution",
                        title=f"Candidate merge: {a.label} ↔ {b.label}",
                        rationale=(
                            f"Normalized surface form '{norm_key}' collides across L2 nodes "
                            f"{a.id} ({a.type}) and {b.id} ({b.type})."
                        ),
                        impact_score=round(impact, 4),
                        is_t0_root=is_t0,
                        node_ids=[a.id, b.id],
                        candidate_actions=["merge", "split", "retire_spurious"],
                        evidence=_extract_source_anchors(
                            a.props, chunk_lookup, highlight=a.label
                        ),
                    )
                )

        # 4. Unmapped predicates (polarity is None or flagged unmapped)
        unmapped_groups: dict[str, list[StudioEdge]] = defaultdict(list)
        for edge in graph.edges:
            if edge.polarity is None or edge.props.get("is_unmapped"):
                unmapped_groups[edge.type or "UNKNOWN"].append(edge)
        for pred, edges in sorted(unmapped_groups.items()):
            freq = len(edges)
            rep = edges[0]
            impact = _clamp01(0.35 + min(0.5, freq * 0.08))
            item_id = f"unmapped:{stable_fingerprint([run_id, pred])[:16]}"
            items.append(
                ReviewQueueItem(
                    item_id=item_id,
                    run_id=run_id,
                    queue="unmapped_predicates",
                    title=f"Unmapped predicate: {pred}",
                    rationale=(
                        f"Predicate '{pred}' appears {freq} time(s) without canonical schema polarity."
                    ),
                    impact_score=round(impact, 4),
                    node_ids=[rep.source, rep.target],
                    edge_id=rep.id,
                    predicate=pred,
                    frequency=freq,
                    candidate_actions=[
                        "map_predicate",
                        "invert_polarity",
                        "retire_spurious",
                    ],
                    evidence=_extract_source_anchors(
                        rep.props, chunk_lookup, highlight=pred
                    ),
                )
            )

        # 5. Argument harvesting (unanswered Critical Questions / CommitmentStore)
        for env, _path in self._catalog.list_envelopes(run_id):
            kind = str(env.get("kind") or "")
            if kind not in {
                "critical_question",
                "commitment_store",
                "argument_harvesting",
            }:
                continue
            payload = (
                env.get("payload") if isinstance(env.get("payload"), dict) else env
            )
            if payload.get("answered") is True:
                continue
            cq_id = str(
                payload.get("cq_id") or payload.get("id") or env.get("id") or "cq"
            )
            question = str(payload.get("question") or payload.get("title") or cq_id)
            target_node_id = str(
                payload.get("target_node_id") or payload.get("atom_id") or ""
            )
            impact = _clamp01(float(payload.get("impact_score") or 0.65))
            item_id = f"harvest:{stable_fingerprint([run_id, cq_id])[:16]}"
            items.append(
                ReviewQueueItem(
                    item_id=item_id,
                    run_id=run_id,
                    queue="argument_harvesting",
                    title=f"Unanswered CQ: {question[:72]}",
                    rationale=str(
                        payload.get("rationale")
                        or "Initiative-shifting Critical Question requires warrant harvesting or tension preservation."
                    ),
                    impact_score=round(impact, 4),
                    is_t0_root=bool(payload.get("is_t0_root")),
                    node_ids=[target_node_id] if target_node_id else [],
                    candidate_actions=[
                        "harvest_warrant",
                        "mark_paradigm_tension",
                        "retire_spurious",
                    ],
                    evidence=_extract_source_anchors(
                        payload, chunk_lookup, highlight=question[:40]
                    ),
                )
            )

        # 6. Evaluation adjudication links
        for report in self._reports.list_reports(run_id=run_id):
            item_id = f"eval:{stable_fingerprint([run_id, report.evaluation_id])[:16]}"
            items.append(
                ReviewQueueItem(
                    item_id=item_id,
                    run_id=run_id,
                    queue="eval_adjudication",
                    title=f"Eval adjudication: {report.dataset_ref or report.evaluation_id}",
                    rationale=(
                        f"Evaluation report {report.evaluation_id} ({report.outcome.value}) "
                        f"has open alignment adjudication items."
                    ),
                    impact_score=0.6,
                    evaluation_report_id=report.evaluation_id,
                    candidate_actions=[],
                )
            )

        # Apply staged state overlay without mutating L1-L3 artifacts
        hydrated: list[ReviewQueueItem] = []
        for item in items:
            staged = staged_map.get(item.item_id)
            if staged is not None:
                next_status: ReviewItemStatus = (
                    "preserved"
                    if staged.action == "mark_paradigm_tension"
                    else "staged"
                )
                hydrated.append(
                    item.model_copy(
                        update={"status": next_status, "staged_operation": staged}
                    )
                )
            else:
                hydrated.append(item)

        hydrated.sort(key=lambda it: (-it.impact_score, it.queue, it.item_id))
        return hydrated

    def get_review_summary(self, run_id: str) -> ReviewSummary:
        """Compute triage counters and top impact bottlenecks for a run."""
        items = self._project_items(run_id)
        counts: dict[ReviewQueueKind, ReviewQueueCount] = {
            q: ReviewQueueCount(queue=q) for q in _ALL_QUEUES
        }
        total_open = 0
        total_staged = 0
        total_resolved = 0
        total_preserved = 0
        high_impact = 0
        for item in items:
            bucket = counts[item.queue]
            if item.status == "open":
                bucket.open_count += 1
                total_open += 1
            elif item.status == "staged":
                bucket.staged_count += 1
                total_staged += 1
            elif item.status == "resolved":
                bucket.resolved_count += 1
                total_resolved += 1
            elif item.status == "preserved":
                bucket.preserved_count += 1
                total_preserved += 1
            if item.impact_score >= 0.7 or item.is_t0_root:
                high_impact += 1

        staged_map = self._load_staged_map(run_id)
        top_bottlenecks = [it for it in items if it.status == "open"][:5]

        return ReviewSummary(
            run_id=run_id,
            total_open=total_open,
            total_staged=total_staged,
            total_resolved=total_resolved,
            total_preserved=total_preserved,
            high_impact_count=high_impact,
            staged_ledger_delta_count=len(staged_map),
            krippendorff_alpha=None,
            queues=[counts[q] for q in _ALL_QUEUES],
            top_bottlenecks=top_bottlenecks,
        )

    def list_review_items(
        self,
        run_id: str,
        queue: ReviewQueueKind | None = None,
        status: ReviewItemStatus | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> ReviewQueuePage:
        """List prioritized review items for a run with optional queue/status filters."""
        items = self._project_items(run_id)
        if queue is not None:
            items = [it for it in items if it.queue == queue]
        if status is not None:
            items = [it for it in items if it.status == status]
        total = len(items)
        offset = 0
        if cursor is not None:
            try:
                offset = max(0, int(cursor))
            except ValueError:
                offset = 0
        bounded_limit = max(1, min(limit, 200))
        page_items = items[offset : offset + bounded_limit]
        next_cursor = (
            str(offset + bounded_limit) if offset + bounded_limit < total else None
        )
        return ReviewQueuePage(
            run_id=run_id,
            items=page_items,
            total=total,
            next_cursor=next_cursor,
        )

    def _summarize_staging(
        self, run_id: str, staged: dict[str, StagedReviewOperation]
    ) -> ReviewStagingState:
        """Summarize staged operations into ledger delta counts."""
        ops = [staged[k] for k in sorted(staged)]
        must_link = sum(1 for o in ops if o.action == "merge")
        cannot_link = sum(1 for o in ops if o.action == "split")
        rel_override = sum(
            1
            for o in ops
            if o.action in {"invert_polarity", "retire_spurious", "map_predicate"}
        )
        modality = sum(
            1 for o in ops if o.action in {"conformal_resolve", "harvest_warrant"}
        )
        aliases = sum(1 for o in ops if o.action == "map_predicate")
        preserved = sum(1 for o in ops if o.action == "mark_paradigm_tension")
        return ReviewStagingState(
            run_id=run_id,
            staged_operations=ops,
            must_link_count=must_link,
            cannot_link_count=cannot_link,
            relation_override_count=rel_override,
            modality_override_count=modality,
            predicate_alias_count=aliases,
            preserved_tension_count=preserved,
        )

    def get_staging_state(self, run_id: str) -> ReviewStagingState:
        """Return the current non-destructive staging buffer for a run."""
        if self._catalog.get_run(run_id) is None:
            raise KeyError(run_id)
        return self._summarize_staging(run_id, self._load_staged_map(run_id))

    def stage_operations(
        self,
        run_id: str,
        request: StageReviewRequest,
    ) -> ReviewStagingState:
        """Stage or unstage non-destructive curation operations for a run."""
        if self._catalog.get_run(run_id) is None:
            raise KeyError(run_id)
        staged = self._load_staged_map(run_id)
        now = datetime.now(UTC)
        for op_in in request.operations:
            if op_in.action == "unstage":
                staged.pop(op_in.item_id, None)
                continue
            op_id = stable_fingerprint(
                [run_id, op_in.item_id, op_in.action, op_in.reviewer_id]
            )[:16]
            staged[op_in.item_id] = StagedReviewOperation(
                operation_id=op_id,
                item_id=op_in.item_id,
                action=op_in.action,
                queue=op_in.queue,
                target_ids=op_in.target_ids,
                source_id=op_in.source_id,
                target_id=op_in.target_id,
                predicate=op_in.predicate,
                mapped_predicate=op_in.mapped_predicate,
                polarity=op_in.polarity,
                rationale=op_in.rationale,
                reviewer_id=op_in.reviewer_id,
                staged_at=now,
            )
        self._save_staged_map(run_id, staged)
        return self._summarize_staging(run_id, staged)

    def export_ledger(
        self,
        run_id: str,
        request: ExportCurationLedgerRequest,
    ) -> ExportCurationLedgerResponse:
        """Compile staged operations into a deterministic EpistemicCurationLedger."""
        if self._catalog.get_run(run_id) is None:
            raise KeyError(run_id)
        staged = self._load_staged_map(run_id)
        must_link: set[tuple[str, str]] = set()
        cannot_link: set[tuple[str, str]] = set()
        relation_overrides: dict[str, RelationOverride] = {}
        modality_overrides: dict[str, float] = {}

        for op in [staged[k] for k in sorted(staged)]:
            if op.action == "merge" and len(op.target_ids) >= 2:
                a, b = op.target_ids[0], op.target_ids[1]
                pair = (a, b) if a <= b else (b, a)
                must_link.add(pair)
            elif op.action == "split" and len(op.target_ids) >= 2:
                a, b = op.target_ids[0], op.target_ids[1]
                pair = (a, b) if a <= b else (b, a)
                cannot_link.add(pair)
            elif op.action in {"invert_polarity", "retire_spurious", "map_predicate"}:
                src = op.source_id or (
                    op.target_ids[0] if len(op.target_ids) >= 1 else op.item_id
                )
                tgt = op.target_id or (
                    op.target_ids[1] if len(op.target_ids) >= 2 else op.item_id
                )
                key = f"{src}::{tgt}"
                rel_type = (
                    "REJECTED"
                    if op.action == "retire_spurious"
                    else (op.mapped_predicate or op.predicate or "RELATED_TO")
                )
                relation_overrides[key] = RelationOverride(
                    source_id=src,
                    target_id=tgt,
                    relation_type=rel_type,
                    polarity=op.polarity,
                    rationale=op.rationale
                    or f"Staged via Studio /review ({op.action})",
                    adjudicated_by=op.reviewer_id or request.reviewer_id,
                    adjudicated_at=op.staged_at,
                )
            elif op.action in {"conformal_resolve", "harvest_warrant"}:
                for tid in op.target_ids:
                    modality_overrides[tid] = 0.95

        ledger = EpistemicCurationLedger(
            must_link_entities=must_link,
            cannot_link_entities=cannot_link,
            relation_overrides=relation_overrides,
            modality_overrides=modality_overrides,
        )
        ledger_payload = ledger.model_dump(mode="json")
        fingerprint = stable_fingerprint(ledger_payload)
        filename = (
            Path(request.output_filename).name
            if request.output_filename
            else f"curation_ledger_{fingerprint[:12]}.json"
        )
        out_path = self._run_curation_dir(run_id) / filename
        _atomic_write_json(out_path, ledger_payload)
        return ExportCurationLedgerResponse(
            run_id=run_id,
            ledger_path=str(out_path),
            ledger_fingerprint=fingerprint,
            ledger=ledger_payload,
            operation_count=len(staged),
        )
