"""Fixture-only reconciliation tests for the WP3-A reporting command."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from rossmann_forecasting.app.artifacts import CANONICAL_RUNS
from rossmann_forecasting.app.contracts import Phase
from rossmann_forecasting.inventory import impact
from rossmann_forecasting.inventory.simulation import (
    COMPARISON_SCHEMA,
    POLICY_IDS,
    _comparison_rows,
)


@pytest.fixture
def evidence() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    summaries, targets = [], []
    for family, replicate, demand, served, stock_sums, positive_days, stockout_days, cycles in (
        ("synthetic_base", 0, 100, (80, 70), (140, 112), 5, (1, 2), ((2, 1), (0, 0))),
        ("synthetic_base", 1, 300, (270, 150), (168, 98), 10, (2, 5), ((3, 2), (2, 1))),
        ("demand_slump", 0, 10, (10, 10), (280, 210), 1, (0, 0), ((0, 0), (0, 0))),
        ("zero_turnover", 0, 0, (0, 0), (0, 0), 0, (0, 0), ((0, 0), (0, 0))),
    ):
        scenario = f"{family}-20150605-r{replicate:02d}"
        initial_stock = 30 if demand else 0
        mean = 10 if demand else 0
        for index, policy in enumerate(POLICY_IDS):
            context = {
                "case_id": f"{scenario}--reference",
                "scenario_id": scenario,
                "Store": 1,
                "forecast_origin": date(2015, 6, 5),
                "family": family,
                "mode": "synthetic_stress",
                "replicate": replicate,
                "sensitivity_variant": "reference",
                "policy_id": policy,
                "target_available": True,
                "availability_reason": None,
            }
            fulfilled = served[index]
            unmet = demand - fulfilled
            holding = 0.6 * 0.2 / 365 * stock_sums[index]
            penalty = (1 - 0.6 + 0.2) * unmet
            terminal = min(initial_stock, max(0, initial_stock - fulfilled))
            pipeline = 8 if family == "synthetic_base" else 0
            cycle_count, cycle_hits = cycles[index]
            summaries.append(
                {
                    **context,
                    "episode_status": "complete",
                    "episode_complete": True,
                    "valid_matched_comparison": True,
                    "historical_open_assumption_violation": False,
                    "common_input_identity": scenario,
                    "calendar_days": 14,
                    "demand_total": demand,
                    "fulfilled_total": fulfilled,
                    "unmet_total": unmet,
                    "positive_demand_days": positive_days,
                    "positive_demand_stockout_days": stockout_days[index],
                    "ending_inventory_sum": stock_sums[index],
                    "holding_cost_total": holding,
                    "unmet_penalty_total": penalty,
                    "SimulatedHoldingPlusShortfallCost": holding + penalty,
                    "completed_positive_demand_cycles": cycle_count,
                    "zero_unmet_positive_demand_cycles": cycle_hits,
                    "initial_left_censored_intervals": 1,
                    "terminal_right_censored_intervals": 1,
                    "terminal_on_hand_value": terminal,
                    "terminal_on_order_value": pipeline,
                    "TerminalStockCostValue": 0.6 * terminal,
                    "OutstandingProcurementCommitment": 0.6 * pipeline,
                    "late_order_count": int(pipeline > 0),
                    "late_order_value": pipeline,
                }
            )
            targets.append(
                {
                    **context,
                    "SupplierLeadTime": 2,
                    "ReviewPeriod": 1,
                    "ProtectionPeriod": 3,
                    "buffer_probability": 0.95,
                    "mean_open_sales_value": mean,
                    "open_days_in_protection_period": 2,
                    "forecast_protection_demand_value": 1.2 * mean if index else None,
                    "safety_stock_value": 0.4 * mean if index else None,
                    "target_value": 1.6 * mean if index else 2 * mean,
                    "initial_stock_value": initial_stock,
                    "ProcurementCostRatio": 0.6,
                    "AnnualHoldingRate": 0.2,
                    "GoodwillPenaltyRate": 0.2,
                    "fit_id": "A",
                    "model_id": "global_lightgbm_gbdt_regression_l1",
                    "upstream_identity": "fixture",
                    "synthetic": True,
                    "calibration_transport_valid": False,
                    "schedule_assumption": "synthetic_planned_weekly_v1",
                }
            )
    return (
        pd.DataFrame(summaries),
        pd.DataFrame(targets),
        {
            "policy_ids": list(POLICY_IDS),
            "horizon_days": 14,
            "inputs": {"store_count": 1},
        },
    )


def _metric(rows: list[dict], family: str, metric: str) -> dict:
    return next(row for row in rows if row["family"] == family and row["metric"] == metric)


def test_pooled_metrics_cost_components_and_nulls(evidence) -> None:
    summaries, targets, config = evidence
    cases, families = impact.summarize_impact(summaries, targets, config)
    fill = _metric(families, "synthetic_base", "ValueFillRate")
    assert fill["matched_case_store_pairs"] == 2
    assert fill["baseline_numerator"] == 350 and fill["baseline_denominator"] == 400
    assert fill["forecast_numerator"] == 220 and fill["forecast_denominator"] == 400
    assert fill["baseline_value"] == pytest.approx(0.875)
    assert fill["forecast_value"] == pytest.approx(0.55)
    cycle = _metric(families, "synthetic_base", "CompletedPositiveDemandReceiptCycleServiceRate")
    assert cycle["baseline_value"] == pytest.approx(3 / 5)
    assert cycle["forecast_value"] == pytest.approx(1 / 2)
    first_cycle = _metric(cases, "synthetic_base", "CompletedPositiveDemandReceiptCycleServiceRate")
    assert first_cycle["baseline_denominator"] == 2 and first_cycle["forecast_denominator"] == 0
    assert first_cycle["baseline_value"] is None and first_cycle["forecast_value"] is None
    assert first_cycle["null_reason"] == "zero_denominator"

    holding = _metric(families, "synthetic_base", "SimulatedHoldingCost")
    shortfall = _metric(families, "synthetic_base", "SimulatedUnmetPenalty")
    total = _metric(families, "synthetic_base", impact.COST_METRIC)
    assert holding["forecast_minus_baseline"] < 0 < shortfall["forecast_minus_baseline"]
    assert total["forecast_minus_baseline"] == pytest.approx(
        holding["forecast_minus_baseline"] + shortfall["forecast_minus_baseline"]
    )
    assert _metric(families, "synthetic_base", "MeanSafetyStockValue")["baseline_value"] == 0
    assert total["forecast_target_below_baseline_pairs"] == 2
    orders = _metric(families, "synthetic_base", "MeanOrderValuePerPermittedReview")
    assert orders["baseline_numerator"] == 350 - 60 + 16
    assert orders["baseline_denominator"] == 28

    for metric in (
        "ValueFillRate",
        "PositiveDemandStockoutRate",
        "CompletedPositiveDemandReceiptCycleServiceRate",
    ):
        row = _metric(families, "zero_turnover", metric)
        assert row["baseline_denominator"] == row["forecast_denominator"] == 0
        assert (
            row["baseline_value"] is row["forecast_value"] is row["forecast_minus_baseline"] is None
        )
        assert row["null_reason"] == "zero_denominator"
    zero_cost = _metric(families, "zero_turnover", impact.COST_METRIC)
    assert zero_cost["forecast_minus_baseline_relative"] is None
    assert zero_cost["relative_difference_null_reason"] == "zero_baseline_cost"
    outcomes = impact._cost_outcomes(cases, families)
    slump = next(row for row in outcomes if row["family"] == "demand_slump")
    assert slump["forecast_lower_cost_cases"] == 1
    assert slump["forecast_minus_baseline_cost"] < 0


def test_case_reconciliation_matches_existing_phase10_comparison_contract(evidence) -> None:
    summary, targets, config = evidence
    rows, _ = impact.summarize_impact(summary, targets, config)
    published = pd.DataFrame(
        [
            row
            for case, group in summary.groupby("case_id")
            for row in _comparison_rows(case, group.to_dict("records"))
        ],
        columns=COMPARISON_SCHEMA.names,
    )
    impact.reconcile_case_comparisons(rows, published)
    published.loc[published.index[0], "forecast_value"] += 1
    with pytest.raises(impact.InventoryImpactError, match="forecast_value"):
        impact.reconcile_case_comparisons(rows, published)


def test_family_reconciliation_uses_pooled_headline_statistics(evidence) -> None:
    _, families = impact.summarize_impact(*evidence)
    families = [row for row in families if row["family"] == "synthetic_base"]
    h = 0.6 * 0.2 / 365
    b = 1 - 0.6 + 0.2
    baseline_cost = h * (140 + 168) + b * 50
    forecast_cost = h * (112 + 98) + b * 180
    headline = {
        "mode": "synthetic_stress",
        "family": "synthetic_base",
        "sensitivity_variant": "reference",
        "matched_store_tracks": 2,
        "baseline_cost": baseline_cost,
        "forecast_cost": forecast_cost,
        "forecast_minus_baseline_cost": forecast_cost - baseline_cost,
        "baseline_demand": 400,
        "forecast_demand": 400,
        "baseline_fulfilled": 350,
        "forecast_fulfilled": 220,
        "baseline_unmet": 50,
        "forecast_unmet": 180,
        "baseline_value_fill_rate": 350 / 400,
        "forecast_value_fill_rate": 220 / 400,
        "baseline_terminal_stock": 0,
        "forecast_terminal_stock": 0,
        "baseline_terminal_pipeline": 16,
        "forecast_terminal_pipeline": 16,
        "baseline_terminal_stock_cost": 0,
        "forecast_terminal_stock_cost": 0,
        "baseline_commitment": 0.6 * 16,
        "forecast_commitment": 0.6 * 16,
    }
    impact.reconcile_family_comparisons(families, {"headline_comparisons": [headline]})
    headline["forecast_unmet"] += 1
    with pytest.raises(impact.InventoryImpactError, match="Family forecast unmet"):
        impact.reconcile_family_comparisons(families, {"headline_comparisons": [headline]})


def test_order_determinism_and_nonmutation(evidence) -> None:
    summary, targets, config = evidence
    original_summary, original_targets = summary.copy(deep=True), targets.copy(deep=True)
    expected = impact.summarize_impact(summary, targets, config)
    actual = impact.summarize_impact(
        summary.sample(frac=1, random_state=8), targets.sample(frac=1, random_state=9), config
    )
    assert actual == expected
    pd.testing.assert_frame_equal(summary, original_summary)
    pd.testing.assert_frame_equal(targets, original_targets)


@pytest.mark.parametrize(
    "mutation, message",
    [
        ("cost", "Holding-plus-shortfall cost"),
        ("initial_stock", "same case-store inputs"),
        ("incomplete", "unavailable or invalid"),
        ("duplicate", "Duplicate policy track"),
        ("origin", "Non-development origin"),
    ],
)
def test_rejects_inconsistent_complete_evidence(evidence, mutation, message) -> None:
    summary, targets, config = evidence
    if mutation == "cost":
        summary.loc[0, "holding_cost_total"] += 1
    elif mutation == "initial_stock":
        targets.loc[0, "initial_stock_value"] += 1
    elif mutation == "incomplete":
        summary.loc[0, "episode_complete"] = False
    elif mutation == "duplicate":
        summary = pd.concat([summary, summary.iloc[:1]], ignore_index=True)
    elif mutation == "origin":
        summary.loc[0, "forecast_origin"] = date(2015, 7, 17)
    with pytest.raises(impact.InventoryImpactError, match=message):
        impact.summarize_impact(summary, targets, config)


def test_cancellation_tolerance_only_allows_roundoff() -> None:
    impact._same_values(0, 7.450581e-09, "difference", difference_scale=4.1e7)
    with pytest.raises(impact.InventoryImpactError, match="does not reconcile"):
        impact._same_values(0, 0.001, "difference", difference_scale=4.1e7)


def test_wrong_manifest_fails_before_parquet_read(tmp_path: Path, monkeypatch) -> None:
    identity = CANONICAL_RUNS[Phase.PHASE10]
    path = tmp_path / identity.manifest_relative_path
    path.parent.mkdir(parents=True)
    path.write_bytes(b"{}")

    def forbidden(*args, **kwargs):
        pytest.fail("Invalid manifest must fail before any Parquet file is opened")

    monkeypatch.setattr(pq, "ParquetFile", forbidden)
    with pytest.raises(impact.InventoryImpactError, match="SHA-256 mismatch"):
        impact._load_evidence(tmp_path.resolve())


def test_parquet_preflight_rejects_unsupported_origin(tmp_path: Path) -> None:
    schema = pa.schema([pa.field("forecast_origin", pa.date32(), nullable=False)])
    path = tmp_path / "fixture.parquet"
    pq.write_table(
        pa.Table.from_pylist([{"forecast_origin": date(2015, 7, 3)}], schema=schema), path
    )
    with pytest.raises(impact.InventoryImpactError, match="development-origin footer"):
        impact._preflight_parquet(path, schema, 1)
