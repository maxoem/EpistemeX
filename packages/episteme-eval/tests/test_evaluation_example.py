"""Integration tests for the sovereign ``episteme-eval`` example walkthrough."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_EXAMPLE_PATH = Path(__file__).resolve().parents[1] / "examples" / "evaluation_run.py"
_SPEC = importlib.util.spec_from_file_location("episteme_eval_example", _EXAMPLE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_EXAMPLE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_EXAMPLE)


@pytest.mark.asyncio
async def test_sovereign_structuralist_demo() -> None:
    """Verify Bourbaki subsumption and poset metrics on full STNB Freud (1915) haystack."""
    sub_slice, poset_slice = await _EXAMPLE.run_structuralist_demo()
    sub_metrics = {m.name: m.value for m in sub_slice.metrics}
    pos_metrics = {m.name: m.value for m in poset_slice.metrics}

    assert sub_metrics["component_completeness"] == pytest.approx(1.0)
    assert sub_metrics["aor"] == pytest.approx(0.0)
    assert sub_metrics["pfs"] >= 0.8
    assert pos_metrics["is_dag"] == pytest.approx(1.0)
    assert pos_metrics["poset_f1"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_sovereign_kg_demo() -> None:
    """Verify exact, token-overlap, polarity, and edit-rate KG scorers run cleanly."""
    slices = await _EXAMPLE.run_kg_demo()
    assert {"exact", "token_overlap", "polarity", "edit_rate"} <= set(slices)
    exact_metrics = {m.name: m.value for m in slices["exact"].metrics}
    pol_metrics = {m.name: m.value for m in slices["polarity"].metrics}
    edit_metrics = {m.name: m.value for m in slices["edit_rate"].metrics}
    assert exact_metrics["t_f1"] == pytest.approx(0.5)
    assert pol_metrics["polarity_accuracy"] == pytest.approx(1.0)
    assert pol_metrics["aligned_edge_coverage_recall"] == pytest.approx(0.5)
    assert edit_metrics["spurious_error_rate"] == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_sovereign_retrieval_and_baseline_demos() -> None:
    """Verify retrieval and Tier-0 baseline comparison demos execute offline."""
    ret_slice = await _EXAMPLE.run_retrieval_demo()
    ret_metrics = {m.name: m.value for m in ret_slice.metrics}
    assert "mrr" in ret_metrics
    assert "ndcg_at_10" in ret_metrics

    baseline_res = await _EXAMPLE.run_baseline_and_stats_demo()
    assert baseline_res["cluster_comparison"].deltas[0].low_power is True
    assert _EXAMPLE.parse_args(["--mode", "kg"]).mode == "kg"
