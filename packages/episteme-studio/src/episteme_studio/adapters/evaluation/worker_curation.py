"""Replay a saved evaluation with human edge correspondence constraints."""

from __future__ import annotations

import logging
from pathlib import Path
from stat import S_IMODE

from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.domain import TheoryNet
from episteme_contracts.evaluation import (
    AlignmentStatus,
    EdgeAlignment,
    EvaluationDomain,
    EvaluationJudgment,
    GraphAlignment,
)
from episteme_contracts.fingerprint import stable_fingerprint
from episteme_eval.alignment.structuralist_aligner import OptimalStructuralistAligner
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.benchmarks.structuralist import load_structuralist_benchmark
from episteme_eval.hydration.views import SnapshotTheoryNetView

from episteme_studio.adapters.evaluation.curation_bridge import (
    _adjudication_order,
    _write_json,
)
from episteme_studio.adapters.evaluation.worker_benchmarks import _load_benchmark_bundle
from episteme_studio.adapters.evaluation.worker_reports import _map_slices_to_detail
from episteme_studio.adapters.evaluation.worker_scoring import (
    build_structuralist_summary_markdown,
    knowledge_graph_fingerprint,
    knowledge_graph_view,
    score_knowledge_graph,
    score_structuralist,
    structuralist_scorers,
)
from episteme_studio.adapters.evaluation.worker_targets import (
    _load_run_evaluation_target,
)
from episteme_studio.domain.errors import EvaluationRecalculationError
from episteme_studio.domain.evaluation import (
    AdjudicateAndRecalculateRequest,
    AdjudicateAndRecalculateResponse,
    AdjudicationDecision,
    AdjudicationRequest,
    EdgeAdjudicationItem,
    EvaluationReportDetail,
)
from episteme_studio.ports.evaluation import CurationLedgerPort, EvaluationReadPort
from episteme_studio.ports.read import EvaluationArtifactPort
from episteme_studio.security import resolve_safe_child, validate_safe_identifier

logger = logging.getLogger(__name__)


def compute_agreement(judgments: list[EvaluationJudgment]) -> float | None:
    """Return nominal inter-reviewer agreement when judgments overlap."""
    from episteme_eval.statistics.agreement import InterAnnotatorAgreement

    result = InterAnnotatorAgreement().from_judgments(
        [judgment for judgment in judgments if judgment.reviewer_id],
        level_of_measurement="nominal",
    )
    return result.alpha if result.n_pairable_units else None


def _review_pair(item: EdgeAdjudicationItem) -> tuple[str, str]:
    """Read the directional predicted and reference keys from a review."""
    pred = item.predicted_edge.get("edge_key")
    ref = (item.reference_edge or {}).get("edge_key")
    return (pred if isinstance(pred, str) else "", ref if isinstance(ref, str) else "")


def _candidate_pairs(alignment: GraphAlignment) -> dict[tuple[str, str], EdgeAlignment]:
    """Index real binary edge pairs in the uncurated Suite 15 alignment."""
    return {
        (edge.pred_edge_key, edge.ref_edge_key): edge
        for edge in (
            *alignment.unthresholded_edge_alignments,
            *alignment.edge_alignments,
        )
        if edge.pred_edge_key
        and edge.ref_edge_key
        and edge.target_kind == "node"
        and len(edge.pred_premise_ids) == len(edge.ref_premise_ids) == 1
    }


def _validate_review(item: EdgeAdjudicationItem, edge: EdgeAlignment) -> None:
    """Bind the exported edge and any alias to the reviewed canonical pair."""
    if any(
        item.predicted_edge.get(field) != value
        for field, value in (
            ("source", edge.pred_premise_ids[0]),
            ("target", edge.pred_target_id),
            ("predicate", edge.pred_relation),
        )
    ):
        raise ValueError("The predicted edge descriptor does not match its edge key.")
    reference = item.reference_edge or {}
    if any(
        field in reference and reference[field] != value
        for field, value in (
            ("source", edge.ref_premise_ids[0]),
            ("target", edge.ref_target_id),
            ("predicate", edge.ref_relation),
        )
    ):
        raise ValueError("The reference edge descriptor does not match its edge key.")
    if item.decision == AdjudicationDecision.SCHEMA_ALIAS and (
        not item.alias_target or item.alias_target != edge.ref_relation
    ):
        raise ValueError("A schema alias must name the reviewed reference predicate.")


def _edge_constraints(
    items: list[EdgeAdjudicationItem],
    evaluation_id: str,
    run_id: str,
    pairs: dict[tuple[str, str], EdgeAlignment],
) -> EpistemicCurationLedger:
    """Compile the latest report-scoped decisions into Suite 15 edge masks."""
    latest: dict[tuple[str, str], EdgeAdjudicationItem] = {}
    for item in sorted(items, key=_adjudication_order):
        if item.evaluation_id == evaluation_id and item.run_id == run_id:
            pair = _review_pair(item)
            if pair in pairs:
                latest[pair] = item

    constraints = EpistemicCurationLedger()
    for pair, item in latest.items():
        _validate_review(item, pairs[pair])
        # Suite 15 uses the ledger's must-link and cannot-link sets for edge keys.
        if item.decision == AdjudicationDecision.FALSE_POSITIVE:
            constraints.cannot_link_entities.add(pair)
        else:
            constraints.must_link_entities.add(pair)
    return constraints


def _verify_constraints(
    alignment: GraphAlignment, constraints: EpistemicCurationLedger
) -> None:
    """Verify the scored edge assignment actually consumed the reviewed pairs."""
    curated = {
        (edge.pred_edge_key, edge.ref_edge_key)
        for edge in alignment.edge_alignments
        if edge.status == AlignmentStatus.CURATED_MATCH
    }
    assigned = {
        (edge.pred_edge_key, edge.ref_edge_key) for edge in alignment.edge_alignments
    }
    if (
        curated != constraints.must_link_entities
        or assigned & constraints.cannot_link_entities
    ):
        raise ValueError("Suite 15 could not honor the reviewed edge constraints.")


def _load_local_report(
    reports: EvaluationReadPort, reports_dir: Path, evaluation_id: str
) -> tuple[Path, EvaluationReportDetail]:
    """Require the Studio-written report in the configured writable report directory."""
    try:
        run_id = validate_safe_identifier(evaluation_id.removeprefix("eval_"), "run_id")
        path = resolve_safe_child(reports_dir, f"report_{run_id}.json")
        report = EvaluationReportDetail.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        if reports.get_report(evaluation_id) is None:
            raise
        raise EvaluationRecalculationError(
            "Recalculation requires a locally generated report."
        ) from None
    except (OSError, ValueError) as exc:
        raise EvaluationRecalculationError(
            "The local evaluation report could not be loaded."
        ) from exc
    if report.evaluation_id != evaluation_id or report.run_ids != [run_id]:
        raise EvaluationRecalculationError(
            "The report ID and run binding do not match."
        )
    return path, report


async def adjudicate_and_recalculate(
    reports: EvaluationReadPort,
    ledger: CurationLedgerPort,
    reports_dir: Path,
    evaluation_id: str,
    request: AdjudicateAndRecalculateRequest,
    reader: EvaluationArtifactPort,
) -> AdjudicateAndRecalculateResponse:
    """Preflight a canonical report, record its reviews, then rescore it from inputs."""
    path, report = _load_local_report(reports, reports_dir, evaluation_id)
    original = report.contract_report
    settings = report.structuralist_replay
    domain = (
        EvaluationDomain.THEORY_NET
        if settings is not None
        else EvaluationDomain.KNOWLEDGE_GRAPH
    )
    if (
        report.dataset_type != ("structuralist" if settings is not None else "scierc")
        or original is None
        or original.evaluation_id != evaluation_id
        or original.provenance.run_id != report.run_ids[0]
        or original.dataset_id != report.dataset_ref
        or not original.provenance.dataset_fingerprint
        or not original.provenance.input_fingerprint
        or not original.provenance.evaluator_fingerprints
        or len(original.alignments) != 1
    ):
        raise EvaluationRecalculationError(
            "The report lacks replay provenance. Generate a local SciERC or STNB "
            "run report without a baseline or retrieval queries."
        )
    if not request.items or request.export_dataset_path is not None:
        raise EvaluationRecalculationError(
            "Recalculation requires edge judgments and a separate request for dataset export."
        )

    provenance = original.provenance
    previous_alignment = original.alignments[0]
    run_id = provenance.run_id
    dataset_id = original.dataset_id
    try:
        if (
            not Path(dataset_id).is_absolute()
            or previous_alignment.run_id != run_id
            or previous_alignment.dataset_id != dataset_id
            or previous_alignment.domain != domain
            or previous_alignment.curation_ledger_fingerprint
            != provenance.curation_ledger_fingerprint
            or any(
                result.alignment_id != previous_alignment.alignment_id
                or result.domain != domain
                for result in original.slices
            )
            or {
                result.evaluator_name: result.evaluator_fingerprint
                for result in original.slices
            }
            != provenance.evaluator_fingerprints
        ):
            raise ValueError("The saved alignment is not bound to the report inputs.")
        target = _load_run_evaluation_target(run_id, reader)
        if settings is not None:
            if (
                Path(dataset_id).suffix.lower() != ".jsonld"
                or provenance.evaluation_regime != "oracle_span"
                or not isinstance(target, TheoryNet)
                or report.has_baseline
                or report.retrieval_detail is not None
            ):
                raise ValueError(
                    "STNB replay requires the saved TheoryNet and oracle-span JSON-LD reference."
                )
            bundle = load_structuralist_benchmark(dataset_id, regime="oracle_span")
            input_fingerprint = stable_fingerprint(target.model_dump(mode="json"))
        else:
            bundle = _load_benchmark_bundle(Path(dataset_id), dataset_type="scierc")
            predicted = knowledge_graph_view(target)
            input_fingerprint = knowledge_graph_fingerprint(predicted)
        if (
            bundle.schema_config.version != provenance.schema_version
            or bundle.dataset_fingerprint != provenance.dataset_fingerprint
            or input_fingerprint != provenance.input_fingerprint
        ):
            raise ValueError("The benchmark or saved run inputs have changed.")
        schema = bundle.schema_config
        if settings is not None:
            pred_net = SnapshotTheoryNetView(theory_net=target, schema=schema)
            ref_net = bundle.to_theory_net_view()
            structuralist_aligner = OptimalStructuralistAligner(
                schema=schema, sim_threshold=settings.sim_threshold
            )
            scorers = structuralist_scorers(structuralist_aligner, settings)
            if (
                len(original.slices) != len(scorers)
                or {
                    scorer.name: stable_fingerprint(scorer.fingerprint())
                    for scorer in scorers
                }
                != provenance.evaluator_fingerprints
            ):
                raise ValueError("The Suite 15 evaluator configuration has changed.")
            baseline = await structuralist_aligner.align(
                pred_net, ref_net, run_id=run_id, dataset_id=dataset_id
            )
        else:
            reference = bundle.to_knowledge_graph_view()
            baseline = await OptimalBipartiteTripleAligner(schema=schema).align(
                predicted, reference, run_id=run_id, dataset_id=dataset_id
            )
        if baseline.aligner_fingerprint != previous_alignment.aligner_fingerprint:
            raise ValueError("The Suite 15 aligner configuration has changed.")
        pairs = _candidate_pairs(baseline)
        for item in request.items:
            edge = pairs.get(_review_pair(item))
            if edge is None:
                raise ValueError(
                    "Each judgment must identify a predicted/reference edge pair from this evaluation."
                )
            _validate_review(item, edge)
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
        raise EvaluationRecalculationError(
            f"Could not validate the recalculation inputs: {exc}"
        ) from exc

    try:
        saved = ledger.save_adjudications(
            AdjudicationRequest(
                items=[
                    item.model_copy(
                        update={"evaluation_id": evaluation_id, "run_id": run_id}
                    )
                    for item in request.items
                ]
            )
        )
    except (OSError, ValueError) as exc:
        logger.exception("Could not record judgments for %s", evaluation_id)
        raise EvaluationRecalculationError(
            "The judgments could not be recorded."
        ) from exc
    try:
        constraints = _edge_constraints(
            saved.stored_items, evaluation_id, run_id, pairs
        )
        summary = original.summary
        if settings is not None:
            alignment = await OptimalStructuralistAligner(
                schema=schema,
                sim_threshold=settings.sim_threshold,
                curation_ledger=constraints,
            ).align(pred_net, ref_net, run_id=run_id, dataset_id=dataset_id)
            _verify_constraints(alignment, constraints)
            if alignment == previous_alignment:
                slices = original.slices
            else:
                structuralist_slices = await score_structuralist(
                    pred_net, ref_net, alignment, scorers
                )
                slices = structuralist_slices
                summary = build_structuralist_summary_markdown(*structuralist_slices)
        else:
            aligner = OptimalBipartiteTripleAligner(
                schema=schema, curation_ledger=constraints
            )
            alignment = await aligner.align(
                predicted, reference, run_id=run_id, dataset_id=dataset_id
            )
            _verify_constraints(alignment, constraints)
            slices = await score_knowledge_graph(
                predicted, reference, schema, alignment, aligner
            )
        if {
            result.evaluator_name: result.evaluator_fingerprint for result in slices
        } != provenance.evaluator_fingerprints:
            raise ValueError("The Suite 15 evaluator configuration has changed.")
        if saved.curation_export is not None:
            saved.curation_export.krippendorff_alpha = compute_agreement(
                ledger.get_judgments(
                    saved.curation_export,
                    criterion="edge_alignment",
                    rubric_id="studio.edge-alignment",
                )
            )

        updated = report
        if (alignment,) != original.alignments or tuple(slices) != original.slices:
            scored = _map_slices_to_detail(
                evaluation_id=evaluation_id,
                run_id=run_id,
                dataset_ref=dataset_id,
                dataset_type=report.dataset_type,
                slices=slices,
                summary_markdown=summary,
                alignment=alignment,
            )
            updated = report.model_copy(
                update={
                    "key_metrics": scored.key_metrics,
                    "results_by_level": scored.results_by_level,
                    "polarity_detail": scored.polarity_detail,
                    "model_decomposition": scored.model_decomposition,
                    "poset_detail": scored.poset_detail,
                    "summary_markdown": summary,
                    "outcome": scored.outcome,
                    "contract_report": original.model_copy(
                        update={
                            "provenance": provenance.model_copy(
                                update={
                                    "curation_ledger_fingerprint": alignment.curation_ledger_fingerprint
                                }
                            ),
                            "alignments": (alignment,),
                            "slices": tuple(slices),
                            "summary": summary,
                            "outcome": scored.outcome.value,
                        }
                    ),
                }
            )
            _write_json(
                path, updated.model_dump(mode="json"), mode=S_IMODE(path.stat().st_mode)
            )
    except (ValueError, RuntimeError) as exc:
        raise EvaluationRecalculationError(str(exc), judgments_saved=True) from exc
    except OSError as exc:
        logger.exception("Could not publish recalculated evaluation %s", evaluation_id)
        raise EvaluationRecalculationError(
            "The recalculated report could not be published.", judgments_saved=True
        ) from exc
    except Exception as exc:
        logger.exception("Could not rescore evaluation %s", evaluation_id)
        raise EvaluationRecalculationError(
            "The saved evaluation could not be rescored.", judgments_saved=True
        ) from exc

    return AdjudicateAndRecalculateResponse(
        evaluation_id=evaluation_id,
        adjudicated_count=len(request.items),
        updated_report=updated,
        curation_export=saved.curation_export,
        metric_deltas={
            name: value - report.key_metrics[name]
            for name, value in updated.key_metrics.items()
            if name in report.key_metrics
        },
        message=f"Recorded {len(request.items)} judgments and rescored the evaluation.",
    )
