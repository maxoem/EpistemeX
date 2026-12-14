"""Unit and integration tests for WP-4A ``ConformalCascadeEvaluator`` and ``CascadeView``."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest
from episteme_contracts.evaluation import (
    ConformalDecisionRecord,
    EvaluationDomain,
    UncensoredCascadeItem,
    UncensoredCascadeReference,
)
from episteme_contracts.events import (
    EvaluationCompleted,
    EvaluationStarted,
    EvaluatorSliceCompleted,
)
from episteme_contracts.protocols.decision import DecisionScore
from episteme_contracts.protocols.evaluation import CascadeView
from episteme_contracts.runs import (
    RunManifest,
    RunStatus,
    RunUsageSummary,
)
from episteme_eval.evaluators.conformal import (
    CalibrationLeakageError,
    ConformalCascadeEvaluator,
    EvaluatedCascadePair,
    compute_calibration_beta_summary,
    compute_clopper_pearson_ci,
    compute_document_cluster_bootstrap_ci,
    select_one_per_document_subsample,
)
from episteme_eval.evaluators.confusion import ClassificationConfusionEvaluator
from episteme_eval.hydration import (
    RunSnapshotLoader,
    SnapshotCascadeView,
    load_external_prediction,
)
from episteme_eval.observability import ensure_observable_evaluator
from episteme_eval.orchestration import EvaluationSuiteBuilder
from episteme_pipeline.artifacts.store import InMemoryArtifactStore
from episteme_pipeline.decision.conformal import ConformalCalibrator
from episteme_pipeline.decision.observable import ObservableDecisionEngine
from episteme_pipeline.events import UsageTelemetryObserver
from episteme_pipeline.runs.persistence import InMemoryRunManifestStore
from scipy import stats


class _RecordingEmitter:
    """In-memory event emitter capturing lifecycle events for verification."""

    def __init__(self) -> None:
        self.events: list[Any] = []

    def emit(self, event: Any) -> None:
        self.events.append(event)


def _metric_map(slice_result: Any) -> dict[str, Any]:
    """Index slice metrics by canonical metric name."""
    return {m.name: m for m in slice_result.metrics}


def _make_record(
    *,
    idx: int,
    phase_key: str = "argument_mining",
    task_id: str = "p4_arc",
    doc_id: str = "doc-1",
    language: str | None = "en",
    prediction_set: tuple[str, ...] = ("SUPPORTS_ARG",),
    selected_value: str | None = "SUPPORTS_ARG",
    fast_exit: bool = True,
    audited: bool = False,
    propensity_score: float = 1.0,
    escalated_to_system2: bool = False,
) -> ConformalDecisionRecord:
    """Build a deterministic ``ConformalDecisionRecord`` fixture."""
    return ConformalDecisionRecord(
        record_id=f"rec-{phase_key}-{task_id}-{idx}",
        phase_key=phase_key,
        task_id=task_id,
        document_id=doc_id,
        language=language,
        item_id=f"item-{idx}",
        prediction_set=prediction_set,
        selected_value=selected_value,
        class_probability=0.92 if len(prediction_set) == 1 else 0.52,
        empirical_accuracy=0.95,
        fast_exit=fast_exit,
        audited=audited,
        propensity_score=propensity_score,
        escalated_to_system2=escalated_to_system2,
    )


def test_clopper_pearson_matches_exact_beta_quantiles() -> None:
    """Verify exact Clopper-Pearson bounds numerically against scipy.stats.beta.ppf."""
    ci_zero = compute_clopper_pearson_ci(0, 10, confidence_level=0.95)
    assert ci_zero.method == "clopper_pearson"
    assert ci_zero.resamples == 0
    assert ci_zero.low_power is True
    assert ci_zero.lower == 0.0
    assert ci_zero.upper == pytest.approx(float(stats.beta.ppf(0.975, 1, 10)), abs=1e-6)

    ci_all = compute_clopper_pearson_ci(10, 10, confidence_level=0.95)
    assert ci_all.lower == pytest.approx(float(stats.beta.ppf(0.025, 10, 1)), abs=1e-6)
    assert ci_all.upper == 1.0

    ci_mid = compute_clopper_pearson_ci(5, 100, confidence_level=0.95)
    assert ci_mid.low_power is False
    assert ci_mid.lower == pytest.approx(float(stats.beta.ppf(0.025, 5, 96)), abs=1e-6)
    assert ci_mid.upper == pytest.approx(float(stats.beta.ppf(0.975, 6, 95)), abs=1e-6)

    ci_empty = compute_clopper_pearson_ci(0, 0)
    assert ci_empty.lower == 0.0
    assert ci_empty.upper == 1.0
    assert ci_empty.low_power is True


def test_document_cluster_bootstrap_preserves_intradoc_correlation() -> None:
    """Verify document-cluster bootstrap CI is much wider than naive item-level CI under correlation."""
    # 20 documents x 50 items each = 1000 items.
    # 2 entire documents fail (100% error), 18 documents succeed (0% error) -> R_hat = 0.10.
    clusters = [(50, 50), (50, 50)] + [(0, 50) for _ in range(18)]
    cluster_ci = compute_document_cluster_bootstrap_ci(
        clusters, confidence_level=0.95, resamples=5_000, seed=123
    )
    cluster_ci_repeat = compute_document_cluster_bootstrap_ci(
        clusters, confidence_level=0.95, resamples=5_000, seed=123
    )
    assert cluster_ci == cluster_ci_repeat
    assert cluster_ci.method == "cluster_bootstrap"
    assert cluster_ci.low_power is False

    naive_item_ci = compute_clopper_pearson_ci(100, 1000, confidence_level=0.95)
    cluster_width = cluster_ci.upper - cluster_ci.lower
    naive_width = naive_item_ci.upper - naive_item_ci.lower
    assert cluster_width > 4.0 * naive_width
    assert cluster_ci.lower <= 0.10 <= cluster_ci.upper

    # N < 20 documents triggers low_power=True
    small_ci = compute_document_cluster_bootstrap_ci(
        clusters[:10], confidence_level=0.95, resamples=1_000, seed=7
    )
    assert small_ci.low_power is True


def test_one_per_document_subsampler_is_order_invariant() -> None:
    """Verify 1-per-doc selection picks strictly one item per document regardless of input order."""
    pairs: list[EvaluatedCascadePair] = []
    for d in range(15):
        for k in range(4):
            idx = d * 4 + k
            rec = _make_record(idx=idx, doc_id=f"doc-{d:02d}")
            ref = UncensoredCascadeItem(
                item_id=rec.item_id,
                true_label="SUPPORTS_ARG",
                document_id=f"doc-{d:02d}",
            )
            pairs.append(
                EvaluatedCascadePair(
                    record=rec,
                    reference=ref,
                    document_id=f"doc-{d:02d}",
                    language="en",
                    task_id="p4_arc",
                    phase_key="argument_mining",
                    miscovered=0,
                    observed_in_production=False,
                )
            )

    sub_a = select_one_per_document_subsample(pairs, seed=99)
    shuffled = list(pairs)
    random.Random(7).shuffle(shuffled)
    sub_b = select_one_per_document_subsample(shuffled, seed=99)

    assert len(sub_a) == 15
    assert [p.record.item_id for p in sub_a] == [p.record.item_id for p in sub_b]
    assert len({p.document_id for p in sub_a}) == 15


def test_calibration_beta_variance_summary_matches_vovk_formula() -> None:
    """Verify conditional-on-D_cal Beta(n_cal + 1 - l, l) variance math."""
    summary = compute_calibration_beta_summary(n_cal=199, alpha=0.05)
    assert summary["ell"] == 10
    assert summary["beta_a"] == 190
    assert summary["beta_b"] == 10
    assert summary["expected_miscoverage"] == pytest.approx(10.0 / 200.0, abs=1e-6)
    assert summary["upper_95_conditional_miscoverage"] == pytest.approx(
        float(stats.beta.ppf(0.95, 10, 190)), abs=1e-6
    )

    degenerate = compute_calibration_beta_summary(n_cal=5, alpha=0.05)
    assert degenerate["ell"] == 0
    assert degenerate["expected_miscoverage"] == 0.0


@pytest.mark.asyncio
async def test_disjoint_split_enforcement_rejects_document_and_topic_leakage() -> None:
    """Verify topic/document overlap with D_cal raises CalibrationLeakageError when enforced."""
    rec = _make_record(idx=1, doc_id="doc-leaked")
    view = SnapshotCascadeView(conformal_records=(rec,))

    doc_leak_ref = UncensoredCascadeReference(
        items=(
            UncensoredCascadeItem(
                item_id="item-1",
                true_label="SUPPORTS_ARG",
                document_id="doc-leaked",
                topic_id="mechanics",
            ),
        ),
        calibration_document_ids=frozenset({"doc-leaked", "doc-cal-2"}),
    )
    evaluator = ConformalCascadeEvaluator(bootstrap_resamples=200)
    with pytest.raises(CalibrationLeakageError, match="overlapping_documents"):
        await evaluator.evaluate(view, doc_leak_ref)

    topic_leak_ref = UncensoredCascadeReference(
        items=(
            UncensoredCascadeItem(
                item_id="item-1",
                true_label="SUPPORTS_ARG",
                document_id="doc-test-only",
                topic_id="electromagnetism",
            ),
        ),
        calibration_document_ids=frozenset({"doc-cal-1"}),
        calibration_topic_ids=frozenset({"electromagnetism"}),
    )
    with pytest.raises(CalibrationLeakageError, match="overlapping_topics"):
        await evaluator.evaluate(
            SnapshotCascadeView(
                conformal_records=(_make_record(idx=1, doc_id="doc-test-only"),)
            ),
            topic_leak_ref,
        )

    # Diagnostic mode (enforce_disjoint_splits=False) records error bucket instead of raising
    diag_eval = ConformalCascadeEvaluator(
        enforce_disjoint_splits=False, bootstrap_resamples=200
    )
    res = await diag_eval.evaluate(view, doc_leak_ref)
    assert res.metadata["leakage_detected"] is True
    assert any(b.bucket == "calibration_split_leakage" for b in res.error_buckets)


@pytest.mark.asyncio
async def test_mondrian_stratum_support_guard_excludes_tiny_noisy_strata() -> None:
    """Verify n_g >= n_min guards worst_stratum_mondrian_coverage_gap across Stages 2-7."""
    records: list[ConformalDecisionRecord] = []
    ref_items: list[UncensoredCascadeItem] = []
    idx = 0

    # Powered stratum 1: Stage 2 entity_linking (p2_linking), lang="en", 25 docs x 2 items = 50 items
    # 2 miscoverages -> R_hat = 0.04 <= alpha = 0.05 (gap = 0.0)
    for d in range(25):
        for k in range(2):
            idx += 1
            is_err = d == 0
            rec = _make_record(
                idx=idx,
                phase_key="entity_linking",
                task_id="p2_linking",
                doc_id=f"doc-en-{d:02d}",
                language="en",
                prediction_set=("MATCH",),
                selected_value="MATCH",
                fast_exit=True,
                escalated_to_system2=False,
            )
            records.append(rec)
            ref_items.append(
                UncensoredCascadeItem(
                    item_id=rec.item_id,
                    true_label="NO_MATCH" if is_err else "MATCH",
                    document_id=f"doc-en-{d:02d}",
                    topic_id="test_topic_en",
                    phase_key="entity_linking",
                    task_id="p2_linking",
                    language="en",
                )
            )

    # Powered stratum 2: Stage 6 argument_mining (p4_arc), lang="de", 25 docs x 2 items = 50 items
    # 6 miscoverages -> R_hat = 0.12 vs stage_alpha = 0.04 -> gap = 0.08
    for d in range(25):
        for k in range(2):
            idx += 1
            is_err = d < 3
            rec = _make_record(
                idx=idx,
                phase_key="argument_mining",
                task_id="p4_arc",
                doc_id=f"doc-de-{d:02d}",
                language="de",
                prediction_set=("SUPPORTS_ARG",),
                selected_value="SUPPORTS_ARG",
                fast_exit=True,
                escalated_to_system2=False,
            )
            records.append(rec)
            ref_items.append(
                UncensoredCascadeItem(
                    item_id=rec.item_id,
                    true_label="ATTACKS" if is_err else "SUPPORTS_ARG",
                    document_id=f"doc-de-{d:02d}",
                    topic_id="test_topic_de",
                    phase_key="argument_mining",
                    task_id="p4_arc",
                    language="de",
                )
            )

    # Underpowered noisy stratum: Stage 7 cross_doc_fusion (p5_fusion), lang="fr", 3 items
    # ALL 3 fail (R_hat = 1.0, gap = 0.95) -> MUST be marked low_power=True & excluded from worst gap!
    for d in range(3):
        idx += 1
        rec = _make_record(
            idx=idx,
            phase_key="cross_doc_fusion",
            task_id="p5_fusion",
            doc_id=f"doc-fr-{d:02d}",
            language="fr",
            prediction_set=("MERGE",),
            selected_value="MERGE",
            fast_exit=True,
            escalated_to_system2=False,
        )
        records.append(rec)
        ref_items.append(
            UncensoredCascadeItem(
                item_id=rec.item_id,
                true_label="KEEP_SEPARATE",
                document_id=f"doc-fr-{d:02d}",
                topic_id="test_topic_fr",
                phase_key="cross_doc_fusion",
                task_id="p5_fusion",
                language="fr",
            )
        )

    view = SnapshotCascadeView(conformal_records=records)
    reference = UncensoredCascadeReference(
        items=tuple(ref_items),
        calibration_document_ids=frozenset({"cal-doc-1", "cal-doc-2"}),
        calibration_topic_ids=frozenset({"cal_topic"}),
        calibration_size=300,
        target_alpha=0.05,
        stage_alphas={"p2_linking": 0.05, "p4_arc": 0.04, "p5_fusion": 0.05},
    )

    evaluator = ConformalCascadeEvaluator(
        min_stratum_support=20,
        min_cluster_count=20,
        bootstrap_resamples=1_000,
        bootstrap_seed=42,
    )
    res = await evaluator.evaluate(view, reference)
    metrics = _metric_map(res)

    assert res.domain == EvaluationDomain.VERIFICATION_CASCADE
    assert metrics["empirical_miscoverage_rate"].ci is not None
    assert metrics["empirical_miscoverage_rate"].ci.method == "cluster_bootstrap"
    assert metrics["empirical_miscoverage_rate"].low_power is False
    assert metrics["one_per_doc_miscoverage_rate"].ci is not None
    assert metrics["one_per_doc_miscoverage_rate"].ci.method == "clopper_pearson"

    # Tiny p5_fusion / fr strata (gap=0.95) must NOT pollute worst_stratum_mondrian_coverage_gap!
    assert metrics["worst_stratum_mondrian_coverage_gap"].value == pytest.approx(
        0.08, abs=1e-6
    )
    assert metrics["worst_stratum_mondrian_coverage_gap"].low_power is False
    assert metrics["underpowered_stratum_count"].value >= 3.0
    assert "task=p5_fusion" in res.metadata["underpowered_strata_keys"]
    assert "lang=fr" in res.metadata["underpowered_strata_keys"]
    assert "task=p4_arc|lang=de" in res.metadata["powered_strata_keys"]
    assert "Beta(" in res.notes["calibration_scope"]

    # Stage-filtered evaluator isolates p4_arc with its allocated Bonferroni alpha=0.04
    stage_eval = ConformalCascadeEvaluator(
        stage_key="p4_arc", min_stratum_support=20, bootstrap_resamples=500
    )
    stage_res = await stage_eval.evaluate(view, reference)
    stage_metrics = _metric_map(stage_res)
    assert stage_res.metadata["evaluated_item_count"] == 50
    assert stage_res.metadata["target_alpha"] == pytest.approx(0.04)
    assert stage_metrics["empirical_miscoverage_rate"].value == pytest.approx(0.12)
    assert stage_metrics["empirical_miscoverage_rate"].passes_threshold is False


@pytest.mark.asyncio
async def test_ipw_vs_uncensored_bias_and_cascade_efficiency_profile() -> None:
    """Verify IPW bias exposes censored fast-exit false accepts and matches under valid propensities."""
    # Scenario A: Overconfident System 1 with ZERO stochastic auditing
    # 60 fast-exit singletons (12 hidden false accepts), 30 ambiguous escalated (3 errors),
    # 10 OOD empty sets escalated (10 errors -> always miscovered). Total = 100 items, 25 errors.
    records_censored: list[ConformalDecisionRecord] = []
    ref_items: list[UncensoredCascadeItem] = []

    for i in range(60):
        rec = _make_record(
            idx=i,
            doc_id=f"doc-{i % 25:02d}",
            prediction_set=("SUPPORTS_ARG",),
            selected_value="SUPPORTS_ARG",
            fast_exit=True,
            audited=False,
            propensity_score=1.0,
            escalated_to_system2=False,
        )
        records_censored.append(rec)
        ref_items.append(
            UncensoredCascadeItem(
                item_id=rec.item_id,
                true_label="ATTACKS" if i < 12 else "SUPPORTS_ARG",
                document_id=f"doc-{i % 25:02d}",
            )
        )

    for i in range(60, 90):
        rec = _make_record(
            idx=i,
            doc_id=f"doc-{i % 25:02d}",
            prediction_set=("SUPPORTS_ARG", "ATTACKS"),
            selected_value="SUPPORTS_ARG",
            fast_exit=False,
            audited=False,
            propensity_score=1.0,
            escalated_to_system2=True,
        )
        records_censored.append(rec)
        ref_items.append(
            UncensoredCascadeItem(
                item_id=rec.item_id,
                true_label="UNDERCUTS" if i < 63 else "SUPPORTS_ARG",
                document_id=f"doc-{i % 25:02d}",
            )
        )

    for i in range(90, 100):
        rec = _make_record(
            idx=i,
            doc_id=f"doc-{i % 25:02d}",
            prediction_set=(),
            selected_value=None,
            fast_exit=False,
            audited=False,
            propensity_score=1.0,
            escalated_to_system2=True,
        )
        records_censored.append(rec)
        ref_items.append(
            UncensoredCascadeItem(
                item_id=rec.item_id,
                true_label="ATTACKS",
                document_id=f"doc-{i % 25:02d}",
            )
        )

    reference = UncensoredCascadeReference(items=tuple(ref_items), target_alpha=0.10)
    evaluator = ConformalCascadeEvaluator(bootstrap_resamples=500)
    res_censored = await evaluator.evaluate(
        SnapshotCascadeView(conformal_records=records_censored), reference
    )
    m = _metric_map(res_censored)

    # Exact efficiency profile
    assert m["singleton_fast_exit_rate"].value == pytest.approx(0.60)
    assert m["ambiguous_escalation_rate"].value == pytest.approx(0.30)
    assert m["ood_empty_set_rate"].value == pytest.approx(0.10)
    assert m["stochastic_audit_rate"].value == pytest.approx(0.0)
    assert m["mean_prediction_set_size"].value == pytest.approx(
        (60 * 1 + 30 * 2 + 10 * 0) / 100.0
    )

    # Uncensored true miscoverage = (12 + 3 + 10) / 100 = 0.25
    assert m["empirical_miscoverage_rate"].value == pytest.approx(0.25)
    assert m["singleton_fast_exit_false_accept_rate"].value == pytest.approx(
        12.0 / 60.0
    )
    assert m["joint_fast_exit_error_rate"].value == pytest.approx(0.12)
    # HT IPW sees only escalated items (3 + 10 = 13) -> 13 / 100 = 0.13 -> bias = 0.12!
    assert m["ipw_miscoverage_rate"].value == pytest.approx(0.13)
    assert m["ipw_vs_uncensored_bias"].value == pytest.approx(0.12)
    # Naive escalated-only sees 13 / 40 = 0.325 -> selection bias = 0.075
    assert m["escalated_only_miscoverage_rate"].value == pytest.approx(13.0 / 40.0)
    assert m["escalated_only_selection_bias"].value == pytest.approx(0.075)

    # Scenario B: Well-specified 25% stochastic audit over the 60 singletons
    # Exactly 3 of the 12 false-accepts and 12 of the 48 true-accepts are audited (p=0.25)
    records_audited: list[ConformalDecisionRecord] = []
    for i, rec in enumerate(records_censored):
        if i < 60 and (i < 3 or (12 <= i < 24)):
            records_audited.append(
                rec.model_copy(
                    update={
                        "fast_exit": False,
                        "audited": True,
                        "propensity_score": 0.25,
                        "escalated_to_system2": True,
                    }
                )
            )
        else:
            records_audited.append(rec)

    res_audited = await evaluator.evaluate(
        SnapshotCascadeView(conformal_records=records_audited), reference
    )
    m_aud = _metric_map(res_audited)
    # HT IPW = (3 / 0.25 + 3 + 10) / 100 = 25 / 100 = 0.25 -> exact zero bias!
    assert m_aud["ipw_miscoverage_rate"].value == pytest.approx(0.25)
    assert m_aud["ipw_vs_uncensored_bias"].value == pytest.approx(0.0)
    assert m_aud["stochastic_audit_rate"].value == pytest.approx(0.15)


@pytest.mark.asyncio
async def test_triage_and_epistemic_router_confusion_and_faithfulness_matrices() -> (
    None
):
    """Verify triage, prediction, and EpistemicNodeRouter confusion + 2x2 faithfulness matrices."""
    routes = [
        ("FORMAL_CASCADE", "FORMAL_CASCADE", True, True),
        ("FORMAL_CASCADE", "DQBAF_ONLY", True, False),
        ("EMPIRICAL_WORLD", "EMPIRICAL_WORLD", True, True),
        ("BRIDGE_SYNTHESIS", "BRIDGE_SYNTHESIS", False, True),
        ("DQBAF_ONLY", "DQBAF_ONLY", True, False),  # right label, ungrounded shortcut!
    ]
    records: list[ConformalDecisionRecord] = []
    ref_items: list[UncensoredCascadeItem] = []
    for i, (gold_r, pred_r, is_fast, grounded) in enumerate(routes):
        rec = _make_record(
            idx=i,
            phase_key="epistemic_router",
            task_id="hume_fork_router",
            doc_id=f"doc-{i}",
            prediction_set=(pred_r,) if is_fast else (pred_r, "DQBAF_ONLY"),
            selected_value=pred_r,
            fast_exit=is_fast,
            escalated_to_system2=not is_fast,
        )
        records.append(rec)
        ref_items.append(
            UncensoredCascadeItem(
                item_id=rec.item_id,
                true_label=gold_r,
                document_id=f"doc-{i}",
                expected_route=gold_r,
                evidence_grounded=grounded,
            )
        )

    view = SnapshotCascadeView(conformal_records=records)
    reference = UncensoredCascadeReference(
        items=tuple(ref_items),
        router_labels=(
            "FORMAL_CASCADE",
            "EMPIRICAL_WORLD",
            "BRIDGE_SYNTHESIS",
            "DQBAF_ONLY",
        ),
    )

    evaluator = ConformalCascadeEvaluator(bootstrap_resamples=300)
    res = await evaluator.evaluate(view, reference)
    cm_by_task = {cm.task_name: cm for cm in res.confusion_matrices}
    assert {"cascade_triage", "cascade_prediction", "epistemic_router"} <= set(
        cm_by_task
    )
    router_cm = cm_by_task["epistemic_router"]
    assert router_cm.accuracy == pytest.approx(0.8)
    assert ("FORMAL_CASCADE", "DQBAF_ONLY", 1) in router_cm.top_confusions

    faith_by_task = {fm.task_name: fm for fm in res.faithfulness_matrices}
    router_faith = faith_by_task["epistemic_router"]
    assert router_faith.correct_and_grounded == 3
    assert router_faith.correct_and_ungrounded == 1
    assert router_faith.incorrect_and_ungrounded == 1
    assert router_faith.unfaithful_shortcut_rate == pytest.approx(0.25)

    # Also verify standalone ClassificationConfusionEvaluator on CascadeView
    standalone_router = ClassificationConfusionEvaluator(task="epistemic_router")
    router_slice = await standalone_router.evaluate(view, reference)
    assert router_slice.domain == EvaluationDomain.VERIFICATION_CASCADE
    assert router_slice.confusion_matrices[0].accuracy == pytest.approx(0.8)
    assert router_slice.faithfulness_matrices[0].correct_and_ungrounded == 1

    standalone_triage = ClassificationConfusionEvaluator(task="cascade_triage")
    triage_slice = await standalone_triage.evaluate(view, reference)
    assert triage_slice.domain == EvaluationDomain.VERIFICATION_CASCADE
    assert triage_slice.confusion_matrices[0].labels == (
        "fast_exit",
        "escalate_to_system2",
    )


@pytest.mark.asyncio
async def test_zero_pipeline_disk_hydration_suite_events_and_sidecar_defaults(
    tmp_path: Path,
) -> None:
    """Verify disk JSON hydration -> CascadeView -> EvaluationSuite -> lifecycle events & provenance."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    run_id = "cascade-disk-run-1"
    (artifacts_dir / run_id).mkdir(parents=True)

    manifest = RunManifest(
        run_id=run_id,
        status=RunStatus.COMPLETED,
        usage_summary=RunUsageSummary(
            billed_prompt_tokens=120,
            billed_completion_tokens=40,
            prompt_tokens=120,
            completion_tokens=40,
            estimated_billed_cost_usd=0.002,
            estimated_total_cost_usd=0.002,
        ),
        decision_metrics={
            "total_decisions": 24,
            "conformal_records_count": 24,
            "fast_exit_count": 20,
            "audited_count": 2,
            "escalated_count": 4,
            "fast_exit_rate": 20.0 / 24.0,
            "singleton_rate": 22.0 / 24.0,
            "mean_prediction_set_size": 26.0 / 24.0,
        },
    )
    (runs_dir / f"{run_id}.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )

    records: list[ConformalDecisionRecord] = []
    ref_items: list[UncensoredCascadeItem] = []
    for i in range(24):
        is_ambig = i >= 22
        is_aud = 20 <= i < 22
        rec = _make_record(
            idx=i,
            phase_key="relation_extraction",
            task_id="p3_gating",
            doc_id=f"doc-{i:02d}",
            language="en" if i % 2 == 0 else "de",
            prediction_set=("ACCEPT", "REJECT") if is_ambig else ("ACCEPT",),
            selected_value="ACCEPT",
            fast_exit=(not is_ambig and not is_aud),
            audited=is_aud,
            propensity_score=0.1 if is_aud else 1.0,
            escalated_to_system2=(is_ambig or is_aud),
        )
        records.append(rec)
        ref_items.append(
            UncensoredCascadeItem(
                item_id=rec.item_id,
                true_label="REJECT" if i == 0 else "ACCEPT",
                document_id=f"doc-{i:02d}",
                topic_id="holdout_topic",
                phase_key="relation_extraction",
                task_id="p3_gating",
                language="en" if i % 2 == 0 else "de",
            )
        )

    jsonl_path = artifacts_dir / run_id / "conformal_decisions.jsonl"
    jsonl_path.write_text(
        "\n".join(r.model_dump_json() for r in records) + "\n", encoding="utf-8"
    )

    emitter = _RecordingEmitter()
    evaluator = ConformalCascadeEvaluator(
        min_stratum_support=10, min_cluster_count=20, bootstrap_resamples=500
    )
    wrapped = ensure_observable_evaluator(evaluator)
    assert ensure_observable_evaluator(wrapped) is wrapped

    suite = (
        EvaluationSuiteBuilder.from_json_dirs(
            runs_dir=runs_dir,
            artifacts_dir=artifacts_dir,
            event_emitter=emitter,
        )
        .with_evaluator(evaluator)
        .build()
    )

    reference = UncensoredCascadeReference(
        items=tuple(ref_items),
        calibration_document_ids=frozenset({"cal-doc-00"}),
        calibration_topic_ids=frozenset({"cal_topic"}),
        calibration_size=200,
        target_alpha=0.10,
    )
    report = await suite.evaluate_run(
        run_id,
        references={EvaluationDomain.VERIFICATION_CASCADE: reference},
        dataset_id="stage3-conformal-holdout",
    )

    assert report.provenance.authoritative is True
    assert "evaluator.conformal_cascade" in report.provenance.evaluator_fingerprints
    assert report.cost_profile.billed_prompt_tokens == 120
    assert report.outcome == "pass"

    slice_res = report.slices[0]
    assert slice_res.metadata["manifest_decision_metrics"]["total_decisions"] == 24
    assert slice_res.metadata["phase_b_sidecars"] == {
        "verification_verdicts_count": 0,
        "has_signature_ledger": False,
        "operationalized_scenarios_count": 0,
    }

    event_types = [type(ev) for ev in emitter.events]
    assert EvaluationStarted in event_types
    assert EvaluatorSliceCompleted in event_types
    assert EvaluationCompleted in event_types

    # Unsupervised mode with per-item records and with manifest-only fallback
    assert suite.snapshot_loader is not None
    snapshot = await suite.snapshot_loader.load_snapshot(run_id)
    assert isinstance(snapshot.cascade, CascadeView)
    unsup = evaluator.evaluate_unsupervised(snapshot.cascade)
    assert _metric_map(unsup)["singleton_fast_exit_rate"].value == pytest.approx(
        20.0 / 24.0, abs=1e-6
    )

    manifest_only_view = SnapshotCascadeView(
        conformal_records=(),
        decision_metrics=manifest.decision_metrics,
    )
    unsup_fallback = evaluator.evaluate_unsupervised(manifest_only_view)
    assert _metric_map(unsup_fallback)["total_decision_count"].value == 24.0
    assert "telemetry_source" in unsup_fallback.notes

    # External prediction hydration with optional conformal_records
    ext_snap = load_external_prediction(
        {
            "run_id": "ext-cascade-1",
            "conformal_records": [r.model_dump(mode="json") for r in records[:4]],
            "decision_metrics": {"total_decisions": 4, "fast_exit_rate": 1.0},
        }
    )
    assert len(ext_snap.cascade.conformal_records()) == 4
    assert ext_snap.cascade.decision_metrics["total_decisions"] == 4


@pytest.mark.asyncio
async def test_live_observable_decision_engine_to_conformal_cascade_evaluator() -> None:
    """End-to-end test from pipeline ObservableDecisionEngine -> RunSnapshotLoader -> ConformalCascadeEvaluator."""

    class _StubDecisionEngine:
        name = "stub_decision_engine"

        async def evaluate_score(
            self,
            state: Any,
            question: str,
            levels: list[int] | list[str],
        ) -> DecisionScore:
            idx = int(str(state["claim"]).split("-")[-1])
            high_conf = idx % 4 != 0
            probs = (
                {"SUPPORTS_ARG": 0.96, "ATTACKS": 0.04}
                if high_conf
                else {"SUPPORTS_ARG": 0.55, "ATTACKS": 0.45}
            )
            return DecisionScore(
                selected_option="SUPPORTS_ARG",
                class_probability=probs["SUPPORTS_ARG"],
                empirical_accuracy=0.95,
                probabilities=probs,
                prediction_set=None,
            )

    calibrator = ConformalCalibrator(alpha=0.10)
    calibrator.calibrate(
        [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.45, 0.55, 0.60],
        task_id="p4_arc",
        language="en",
    )
    obs_engine = ObservableDecisionEngine(
        inner=_StubDecisionEngine(),  # type: ignore[arg-type]
        calibrator=calibrator,
        task_id="p4_arc",
        language="en",
        stochastic_audit_rate=0.0,
    )
    obs_engine.start_phase("argument_mining")

    usage_observer = UsageTelemetryObserver()

    for i in range(24):
        await obs_engine.evaluate_score(
            {"claim": f"claim-{i}"},
            "Classify argumentative relation",
            ["SUPPORTS_ARG", "ATTACKS"],
            document_id=f"live-doc-{i:02d}",
        )

    recorded = obs_engine.consume_decision_records()
    ref_items = [
        UncensoredCascadeItem(
            item_id=rec.item_id,
            true_label="ATTACKS" if idx == 1 else "SUPPORTS_ARG",
            document_id=rec.document_id,
            topic_id="live_test_topic",
            phase_key=rec.phase_key,
            task_id=rec.task_id,
            language=rec.language,
        )
        for idx, rec in enumerate(recorded)
    ]

    manifest_store = InMemoryRunManifestStore()
    artifact_store = InMemoryArtifactStore()
    run_id = "live-cascade-run-01"
    decision_metrics = usage_observer.build_decision_metrics(recorded)
    assert decision_metrics is not None
    manifest_store.write_manifest(
        RunManifest(
            run_id=run_id,
            status=RunStatus.COMPLETED,
            decision_metrics=decision_metrics,
        )
    )
    await artifact_store.write_conformal_decisions(run_id, recorded)

    loader = RunSnapshotLoader(
        manifest_reader=manifest_store,
        artifact_reader=artifact_store,
    )
    snapshot = await loader.load_snapshot(run_id)
    assert len(snapshot.cascade.conformal_records("argument_mining")) == 24
    assert snapshot.cascade.decision_metrics["total_decisions"] == 24

    evaluator = ConformalCascadeEvaluator(
        stage_key="argument_mining",
        min_stratum_support=20,
        min_cluster_count=20,
        bootstrap_resamples=500,
    )
    slice_res = await evaluator.evaluate(
        snapshot.cascade,
        UncensoredCascadeReference(
            items=tuple(ref_items),
            calibration_document_ids=frozenset({"cal-doc-1"}),
            calibration_topic_ids=frozenset({"cal_topic"}),
            calibration_size=10,
            target_alpha=0.10,
        ),
    )
    m = _metric_map(slice_res)
    assert m["empirical_miscoverage_rate"].value == pytest.approx(1.0 / 24.0, abs=1e-6)
    assert m["empirical_miscoverage_rate"].passes_threshold is True
    assert m["singleton_fast_exit_rate"].value == pytest.approx(18.0 / 24.0, abs=1e-6)
    assert m["ambiguous_escalation_rate"].value == pytest.approx(6.0 / 24.0, abs=1e-6)
    assert m["ipw_vs_uncensored_bias"].value == pytest.approx(1.0 / 24.0, abs=1e-6)


@pytest.mark.asyncio
async def test_empty_cascade_slice_does_not_pass_and_marks_suite_inconclusive() -> None:
    """Verify empty conformal slices set passes_threshold=None and suite outcome='inconclusive'."""
    from episteme_contracts.domain import TheoryNet
    from episteme_contracts.evaluation import CostLatencyProfile, ProvenanceBinding
    from episteme_contracts.schema import DEFAULT_SCHEMA
    from episteme_eval.hydration import RunSnapshot
    from episteme_eval.hydration.graph_reader import InMemoryEmbeddingGraphReader
    from episteme_eval.hydration.views import (
        SnapshotArgumentGraphView,
        SnapshotGroundingView,
        SnapshotKnowledgeGraphView,
        SnapshotRetrievalView,
        SnapshotTemporalTrajectoryView,
        SnapshotTheoryNetView,
    )

    evaluator = ConformalCascadeEvaluator(
        stage_key="nonexistent_stage", bootstrap_resamples=200
    )
    empty_view = SnapshotCascadeView(conformal_records=())
    ref = UncensoredCascadeReference(
        items=(
            UncensoredCascadeItem(
                item_id="item-1",
                true_label="ACCEPT",
                phase_key="argument_mining",
                task_id="p4_arc",
            ),
        )
    )
    res = await evaluator.evaluate(empty_view, ref)
    m = _metric_map(res)
    assert m["empirical_miscoverage_rate"].passes_threshold is None
    assert m["empirical_miscoverage_rate"].threshold is None
    assert any(b.bucket == "empty_cascade_slice" for b in res.error_buckets)
    # Unrelated phase_key in reference must NOT generate unmatched_reference_items for nonexistent_stage
    assert not any(b.bucket == "unmatched_reference_items" for b in res.error_buckets)

    snap = RunSnapshot(
        run_id="empty-cascade-run",
        manifest=None,
        provenance=ProvenanceBinding(run_id="empty-cascade-run"),
        cost_profile=CostLatencyProfile(),
        schema=DEFAULT_SCHEMA,
        grounding=SnapshotGroundingView(),
        knowledge_graph=SnapshotKnowledgeGraphView(),
        argument_graph=SnapshotArgumentGraphView(),
        theory_net=SnapshotTheoryNetView(theory_net=TheoryNet(atoms=[], relations=[])),
        cascade=empty_view,
        retrieval=SnapshotRetrievalView(
            graph_reader=InMemoryEmbeddingGraphReader(),
            cost_profile=CostLatencyProfile(),
        ),
        temporal_trajectory=SnapshotTemporalTrajectoryView(),
    )
    suite = EvaluationSuiteBuilder().with_evaluator(evaluator).build()
    report = await suite.evaluate_snapshot(
        snap,
        references={EvaluationDomain.VERIFICATION_CASCADE: ref},
        dataset_id="empty-cascade",
    )
    assert report.outcome == "inconclusive"


@pytest.mark.asyncio
async def test_missing_document_id_forces_low_power_and_suppresses_clopper_pearson() -> (
    None
):
    """Verify missing document_id suppresses invalid Clopper-Pearson bounds and forces low_power."""
    records = [
        ConformalDecisionRecord(
            record_id=f"rec-nodoc-{i}",
            phase_key="argument_mining",
            task_id="p4_arc",
            document_id=None,
            language="en",
            item_id=f"nodoc-{i}",
            prediction_set=("SUPPORTS_ARG",),
            selected_value="SUPPORTS_ARG",
            fast_exit=True,
        )
        for i in range(30)
    ]
    ref_items = [
        UncensoredCascadeItem(
            item_id=f"nodoc-{i}",
            true_label="ATTACKS" if i == 0 else "SUPPORTS_ARG",
            document_id=None,
            phase_key="argument_mining",
            task_id="p4_arc",
            language="en",
        )
        for i in range(30)
    ]
    evaluator = ConformalCascadeEvaluator(
        min_stratum_support=20, min_cluster_count=20, bootstrap_resamples=300
    )
    res = await evaluator.evaluate(
        SnapshotCascadeView(conformal_records=records),
        UncensoredCascadeReference(items=tuple(ref_items)),
    )
    m = _metric_map(res)
    assert res.metadata["missing_document_cluster_id_count"] == 30
    assert res.metadata["split_disjointness_status"] == "unverified"
    assert "unverified" in res.notes["split_disjointness"].lower()
    assert "not cluster-valid" in res.notes["bound_validity"]
    assert any(b.bucket == "missing_document_cluster_ids" for b in res.error_buckets)
    assert m["empirical_miscoverage_rate"].low_power is True
    assert m["empirical_miscoverage_rate"].ci is not None
    assert m["empirical_miscoverage_rate"].ci.low_power is True
    assert m["one_per_doc_miscoverage_rate"].ci is None
    assert m["document_any_miscoverage_rate"].ci is None
    assert res.metadata["one_per_doc_clopper_pearson_ci"] is None
    assert res.metadata["document_any_clopper_pearson_ci"] is None
    assert all(s["clopper_pearson_ci"] is None for s in res.metadata["strata"])
    assert all(s["low_power"] is True for s in res.metadata["strata"])


@pytest.mark.asyncio
async def test_split_disjointness_catches_ref_doc_leak_and_stage_filtering_isolation() -> (
    None
):
    """Verify reference-side doc leak detection, stage_key reference scoping, and cross-stage guards."""
    rec_stage2 = _make_record(
        idx=1,
        phase_key="entity_linking",
        task_id="p2_linking",
        doc_id="doc-clean",
        prediction_set=("MATCH",),
        selected_value="MATCH",
    ).model_copy(update={"item_id": "shared-item-id"})

    rec_stage6 = _make_record(
        idx=2,
        phase_key="argument_mining",
        task_id="p4_arc",
        doc_id="doc-clean",
        prediction_set=("SUPPORTS_ARG",),
        selected_value="SUPPORTS_ARG",
    ).model_copy(update={"item_id": "shared-item-id"})

    # 1. Reference carries leaked document_id even though record carries "doc-clean"
    leaked_ref = UncensoredCascadeReference(
        items=(
            UncensoredCascadeItem(
                item_id="shared-item-id",
                true_label="MATCH",
                document_id="doc-in-cal",
                topic_id="t1",
                phase_key="entity_linking",
                task_id="p2_linking",
            ),
        ),
        calibration_document_ids=frozenset({"doc-in-cal"}),
        calibration_topic_ids=frozenset({"cal_topic"}),
    )
    with pytest.raises(CalibrationLeakageError, match="doc-in-cal"):
        await ConformalCascadeEvaluator(
            stage_key="entity_linking", bootstrap_resamples=200
        ).evaluate(SnapshotCascadeView(conformal_records=(rec_stage2,)), leaked_ref)

    # 2. stage_key="argument_mining" ignores entity_linking reference items (0 false unmatched_refs)
    #    and refuses to match rec_stage6 against an entity_linking-only item sharing item_id.
    multi_stage_ref = UncensoredCascadeReference(
        items=(
            UncensoredCascadeItem(
                item_id="shared-item-id",
                true_label="MATCH",
                document_id="doc-clean",
                topic_id="test_topic",
                phase_key="entity_linking",
                task_id="p2_linking",
                language="en",
            ),
            UncensoredCascadeItem(
                item_id="shared-item-id",
                true_label="SUPPORTS_ARG",
                document_id="doc-clean",
                topic_id="test_topic",
                phase_key="argument_mining",
                task_id="p4_arc",
                language="en",
            ),
        ),
        calibration_document_ids=frozenset({"cal-doc"}),
        calibration_topic_ids=frozenset({"cal_topic"}),
        stage_alphas={"argument_mining": 0.04},
        stratum_calibration_sizes={"lang=en": 150},
    )
    stage6_eval = ConformalCascadeEvaluator(
        stage_key="argument_mining",
        min_stratum_support=1,
        min_cluster_count=1,
        bootstrap_resamples=200,
    )
    res6 = await stage6_eval.evaluate(
        SnapshotCascadeView(conformal_records=(rec_stage2, rec_stage6)),
        multi_stage_ref,
    )
    assert res6.metadata["evaluated_item_count"] == 1
    assert res6.metadata["split_disjointness_status"] == "verified"
    assert not any(
        b.bucket in {"unmatched_decision_records", "unmatched_reference_items"}
        for b in res6.error_buckets
    )
    strata_by_key = {s["stratum_key"]: s for s in res6.metadata["strata"]}
    assert strata_by_key["task=p4_arc"]["target_alpha"] == pytest.approx(0.04)
    assert strata_by_key["lang=en"]["calibration_variance"]["n_cal"] == 150

    # Cross-stage collision guard: rec_stage6 cannot pair with entity_linking-only ref item
    only_stage2_ref = UncensoredCascadeReference(
        items=(multi_stage_ref.items[0],),
    )
    res_mismatch = await ConformalCascadeEvaluator(
        stage_key="argument_mining", bootstrap_resamples=200
    ).evaluate(SnapshotCascadeView(conformal_records=(rec_stage6,)), only_stage2_ref)
    assert res_mismatch.metadata["evaluated_item_count"] == 0

    cm_eval = ClassificationConfusionEvaluator(
        task="cascade_triage", stage_key="argument_mining"
    )
    cm_slice = await cm_eval.evaluate(
        SnapshotCascadeView(conformal_records=(rec_stage2, rec_stage6)),
        multi_stage_ref,
    )
    assert sum(sum(row) for row in cm_slice.confusion_matrices[0].matrix) == 1
    assert cm_slice.confusion_matrices[0].accuracy == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_suite_unsupervised_fallback_and_stage_manifest_telemetry(
    tmp_path: Path,
) -> None:
    """Verify EvaluationSuite runs ConformalCascadeEvaluator unsupervised when references omit it."""
    runs_dir = tmp_path / "runs"
    artifacts_dir = tmp_path / "artifacts"
    runs_dir.mkdir()
    run_id = "unsup-cascade-run"
    (artifacts_dir / run_id).mkdir(parents=True)

    manifest = RunManifest(
        run_id=run_id,
        status=RunStatus.COMPLETED,
        usage_summary=RunUsageSummary(billed_prompt_tokens=10, prompt_tokens=10),
        decision_metrics={
            "total_decisions": 100,
            "fast_exit_rate": 0.90,
            "by_phase": {
                "argument_mining": {
                    "total": 10,
                    "fast_exit": 6,
                    "audited": 1,
                    "escalated": 4,
                }
            },
        },
    )
    (runs_dir / f"{run_id}.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )

    emitter = _RecordingEmitter()
    evaluator = ConformalCascadeEvaluator(stage_key="argument_mining")
    suite = (
        EvaluationSuiteBuilder.from_json_dirs(
            runs_dir=runs_dir,
            artifacts_dir=artifacts_dir,
            event_emitter=emitter,
        )
        .with_evaluator(evaluator)
        .build()
    )
    # References omit VERIFICATION_CASCADE -> triggers unsupervised fallback inside suite!
    report = await suite.evaluate_run(run_id, dataset_id="unsup-ds")
    assert report.outcome == "pass"
    m = _metric_map(report.slices[0])
    assert m["total_decision_count"].value == 10.0
    assert m["singleton_fast_exit_rate"].value == pytest.approx(0.6)
    assert m["total_escalation_rate"].value == pytest.approx(0.4)
    assert "argument_mining" in report.slices[0].notes["telemetry_source"]
    assert EvaluatorSliceCompleted in [type(ev) for ev in emitter.events]
