from __future__ import annotations

import copy
import math
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from rossmann_forecasting.forecasting import development_monitoring as monitoring
from rossmann_forecasting.forecasting.model_selection import CANDIDATE_IDS, FORECAST_COLUMNS


def _synthetic_candidate_records(store_count: int = 2) -> dict[str, pd.DataFrame]:
    windows = (
        ("validation_1", pd.Timestamp("2015-05-22"), pd.Timestamp("2015-05-23"), 14),
        ("validation_2", pd.Timestamp("2015-06-05"), pd.Timestamp("2015-06-06"), 14),
        ("validation_3", pd.Timestamp("2015-06-19"), pd.Timestamp("2015-06-20"), 14),
    )
    records: dict[str, list[dict[str, object]]] = {candidate: [] for candidate in CANDIDATE_IDS}
    offsets = {
        CANDIDATE_IDS[0]: 10.0,
        CANDIDATE_IDS[1]: 5.0,
        CANDIDATE_IDS[2]: 2.0,
    }
    for validation_window, origin, first_date, horizon_count in windows:
        for horizon in range(1, horizon_count + 1):
            day = first_date + pd.Timedelta(days=horizon - 1)
            for store in range(1, store_count + 1):
                source_open = 0 if day.weekday() == 6 else 1
                sales = 0.0 if source_open == 0 else float(1_000 + store + day.day)
                if source_open == 1 and store == 1 and day == pd.Timestamp("2015-05-26"):
                    sales = 0.0
                for candidate_id in CANDIDATE_IDS:
                    forecast = sales + offsets[candidate_id]
                    records[candidate_id].append(
                        {
                            "Store": store,
                            "forecast_origin": origin,
                            "Date": day,
                            "horizon": horizon,
                            "validation_window": validation_window,
                            "actual_sales": sales,
                            "source_open": source_open,
                            FORECAST_COLUMNS[candidate_id]: forecast,
                            "forecast_available": True,
                            "primary_evaluation_eligible": source_open == 1,
                        }
                    )
    return {candidate: pd.DataFrame(rows) for candidate, rows in records.items()}


def _policy_population(
    *,
    store_count: int = 150,
    forecast_error: float = 300.0,
    unavailable_dates: set[pd.Timestamp] | None = None,
) -> pd.DataFrame:
    unavailable_dates = unavailable_dates or set()
    rows = []
    for day in pd.date_range("2015-06-20", "2015-07-03", freq="D"):
        for store in range(1, store_count + 1):
            rows.append(
                {
                    "Store": store,
                    "Date": day,
                    "period": "current",
                    "actual_sales": 1_000.0,
                    "global_lightgbm_gbdt_regression_l1_forecast": 1_000.0 - forecast_error,
                    "common_eligible": day not in unavailable_dates,
                }
            )
    return pd.DataFrame(rows)


def _threshold_policy_population(rolling_mae: float) -> pd.DataFrame:
    population = _policy_population(forecast_error=0.0)
    population["actual_sales"] = rolling_mae
    population["global_lightgbm_gbdt_regression_l1_forecast"] = 0.0
    return population.loc[population["Date"].le("2015-06-28")].reset_index(drop=True)


def test_pinned_phase7_loader_is_reused_for_read_and_post_run_recheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path
    data_root = root / "data"
    data_root.mkdir()
    calls: list[object] = []
    fake_evidence = SimpleNamespace()
    fake_hashes = {"accepted-input": "a" * 64}

    def fake_loader(data_path: object) -> tuple[dict, pd.DataFrame, dict, dict]:
        calls.append(data_path)
        return {}, pd.DataFrame(), {}, fake_hashes

    monkeypatch.setattr(monitoring, "repository_root", lambda: root)
    monkeypatch.setattr(monitoring, "load_authorized_phase7_artifacts", fake_loader)
    monkeypatch.setattr(monitoring, "build_development_scenario_evidence", lambda _: object())
    monkeypatch.setattr(
        monitoring, "reconcile_phase7_model_comparison", lambda *_: {"status": "passed"}
    )
    monkeypatch.setattr(
        monitoring, "build_development_monitoring_evidence", lambda _: fake_evidence
    )
    monkeypatch.setattr(monitoring, "_assert_accepted_population", lambda _: None)
    monkeypatch.setattr(monitoring, "_write_run", lambda _root, *_args, **_kwargs: root / "run")

    result = monitoring.run_development_monitoring()

    assert result == root / "run"
    assert calls == [data_root, data_root]


def test_population_uses_exact_dates_common_rows_and_zero_metric_contract() -> None:
    records = _synthetic_candidate_records()
    evidence = monitoring.build_development_monitoring_evidence(records)
    population = evidence.population

    assert len(population) == 84
    assert population["Store"].nunique() == 2
    assert population["Date"].nunique() == 42
    assert population["Date"].min() == pd.Timestamp("2015-05-23")
    assert population["Date"].max() == pd.Timestamp("2015-07-03")
    assert set(population["period"]) == {"reference", "current"}

    current = evidence.performance.loc[
        evidence.performance["metric_scope"].eq("period")
        & evidence.performance["period"].eq("current")
        & evidence.performance["candidate_id"].eq(CANDIDATE_IDS[2])
    ].iloc[0]
    current_population = population.loc[
        population["period"].eq("current") & population["common_eligible"]
    ]
    expected_error = (
        current_population["actual_sales"].to_numpy()
        - current_population[f"{CANDIDATE_IDS[2]}_forecast"].to_numpy()
    )
    assert current["eligible_rows"] == len(current_population)
    assert current["sum_absolute_error"] == pytest.approx(np.abs(expected_error).sum())
    assert current["sum_squared_error"] == pytest.approx(np.square(expected_error).sum())
    assert current["zero_actual_rows_excluded_from_mape"] == int(
        current_population["actual_sales"].eq(0).sum()
    )
    assert current["mape_rows"] == int(current_population["actual_sales"].gt(0).sum())


def test_missing_labels_and_unavailable_forecasts_remain_distinct() -> None:
    records = _synthetic_candidate_records()
    target = (records[CANDIDATE_IDS[0]]["Date"] == pd.Timestamp("2015-05-26")) & (
        records[CANDIDATE_IDS[0]]["Store"] == 1
    )
    records[CANDIDATE_IDS[0]].loc[target, "actual_sales"] = np.nan
    records[CANDIDATE_IDS[1]].loc[target, "actual_sales"] = np.nan
    records[CANDIDATE_IDS[2]].loc[target, "actual_sales"] = np.nan
    for candidate in CANDIDATE_IDS:
        records[candidate].loc[target, "primary_evaluation_eligible"] = False

    missing_open = (records[CANDIDATE_IDS[0]]["Date"] == pd.Timestamp("2015-05-27")) & (
        records[CANDIDATE_IDS[0]]["Store"] == 2
    )
    for candidate in CANDIDATE_IDS:
        records[candidate].loc[missing_open, "source_open"] = np.nan
        records[candidate].loc[missing_open, "primary_evaluation_eligible"] = False

    unavailable = (records[CANDIDATE_IDS[0]]["Date"] == pd.Timestamp("2015-06-22")) & (
        records[CANDIDATE_IDS[0]]["Store"] == 1
    )
    records[CANDIDATE_IDS[2]].loc[unavailable, FORECAST_COLUMNS[CANDIDATE_IDS[2]]] = np.nan
    records[CANDIDATE_IDS[2]].loc[unavailable, "forecast_available"] = False
    records[CANDIDATE_IDS[2]].loc[unavailable, "primary_evaluation_eligible"] = False

    evidence = monitoring.build_development_monitoring_evidence(records)
    quality = evidence.data_quality.loc[evidence.data_quality["period"].eq("all")]
    count = quality.set_index("diagnostic")["value"].to_dict()

    assert count["missing_sales_rows"] == 1
    assert count["missing_open_rows"] == 1
    assert count["zero_actual_rows"] >= 1
    assert count["closed_observed_label_rows"] > 0
    assert count["common_eligible_rows"] < count["open_observed_label_rows"]
    assert evidence.summary["data_quality"]["missing_sales_rows"] == 1
    assert evidence.summary["data_quality"]["missing_open_rows"] == 1
    assert evidence.alerts["alert_type"].eq("source_missing_sales").any()
    assert evidence.alerts["alert_type"].eq("source_missing_open").any()
    assert evidence.alerts["alert_type"].eq("forecast_availability_gap").any()


def test_missing_store_date_and_post_cutoff_rows_fail_closed() -> None:
    records = _synthetic_candidate_records()
    for candidate in CANDIDATE_IDS:
        records[candidate] = records[candidate].iloc[1:].reset_index(drop=True)
    with pytest.raises(monitoring.EvidenceReviewRequired, match="complete Store-date grid"):
        monitoring.build_development_monitoring_evidence(records)

    records = _synthetic_candidate_records()
    for candidate in CANDIDATE_IDS:
        row = records[candidate].iloc[-1].copy()
        row["Date"] = pd.Timestamp("2015-07-04")
        row["horizon"] = 15
        records[candidate] = pd.concat([records[candidate], pd.DataFrame([row])], ignore_index=True)
    with pytest.raises(monitoring.EvidenceReviewRequired):
        monitoring.build_development_monitoring_evidence(records)


def test_invalid_source_value_fails_closed_with_investigation_message() -> None:
    records = _synthetic_candidate_records()
    target = (records[CANDIDATE_IDS[0]]["Date"] == pd.Timestamp("2015-06-23")) & (
        records[CANDIDATE_IDS[0]]["Store"] == 1
    )
    for candidate in CANDIDATE_IDS:
        records[candidate].loc[target, "actual_sales"] = -1.0

    with pytest.raises(
        monitoring.EvidenceReviewRequired,
        match="integrity investigation alert; monitoring stopped",
    ):
        monitoring.build_development_monitoring_evidence(records)


def test_ks_diagnostic_is_a_two_sample_cdf_distance() -> None:
    assert monitoring._ks_distance(np.array([0.0, 1.0]), np.array([0.0, 1.0])) == 0.0
    assert monitoring._ks_distance(np.array([0.0, 0.0]), np.array([1.0, 1.0])) == 1.0
    assert monitoring._ks_distance(np.array([]), np.array([1.0])) is None


def test_zero_denominators_leave_ratios_unavailable_but_keep_mae_rmse() -> None:
    metrics = monitoring._metric_summary(
        np.array([0.0, 0.0]),
        np.array([10.0, 0.0]),
    )

    assert metrics["eligible_rows"] == 2
    assert metrics["mae"] == 5.0
    assert metrics["rmse"] == pytest.approx(np.sqrt(50.0))
    assert metrics["mape"] is None
    assert metrics["mape_rows"] == 0
    assert metrics["wape"] is None
    assert metrics["wape_actual_denominator"] == 0.0


def test_alert_fixture_escalates_only_after_three_valid_degraded_dates() -> None:
    alerts = monitoring._evaluate_human_review_policy(
        _policy_population(forecast_error=300.0),
        reference_mae=200.0,
    )
    escalations = alerts.loc[alerts["status"].eq("human_review_required")]

    assert alerts.iloc[0]["status"] == "unavailable"
    assert (
        alerts.loc[alerts["evaluation_date"].eq("2015-06-26"), "consecutive_degraded_dates"].iloc[0]
        == 1
    )
    assert escalations["evaluation_date"].tolist()[0] == "2015-06-28"
    assert alerts.iloc[-1]["consecutive_degraded_dates"] == 8
    assert (alerts["status"] != "automatic_retraining").all()


def test_synthetic_trigger_fixture_does_not_change_development_evidence() -> None:
    evidence = monitoring.build_development_monitoring_evidence(_synthetic_candidate_records())
    original_summary = copy.deepcopy(evidence.summary)

    fixture_alerts = monitoring._evaluate_human_review_policy(
        _policy_population(forecast_error=300.0),
        reference_mae=200.0,
    )

    assert fixture_alerts["status"].eq("human_review_required").any()
    assert evidence.summary == original_summary
    assert not evidence.alerts["status"].eq("human_review_required").any()


def test_alert_fixture_negative_and_insufficient_support_cases_are_not_healthy_claims() -> None:
    negative = monitoring._evaluate_human_review_policy(
        _policy_population(forecast_error=0.0),
        reference_mae=200.0,
    )
    unsupported = monitoring._evaluate_human_review_policy(
        _policy_population(store_count=50, forecast_error=300.0),
        reference_mae=200.0,
    )

    assert negative.iloc[0]["status"] == "unavailable"
    assert negative.loc[negative["valid_window"], "status"].eq("not_triggered").all()
    assert not negative["status"].eq("human_review_required").any()
    assert unsupported["status"].eq("unavailable").all()
    assert unsupported["reason"].str.contains("Insufficient common support").any()


def test_alert_fixture_interruption_resets_persistence_and_future_values_do_not_leak() -> None:
    interruption_date = pd.Timestamp("2015-06-25")
    full = _policy_population(
        forecast_error=300.0,
        unavailable_dates={interruption_date},
    )
    alerts = monitoring._evaluate_human_review_policy(full, reference_mae=200.0)
    through_june_28 = alerts.loc[alerts["evaluation_date"].le("2015-06-28")].reset_index(drop=True)
    modified_future = full.copy()
    future = modified_future["Date"].gt(pd.Timestamp("2015-06-28"))
    modified_future.loc[future, "actual_sales"] = 9_000_000.0
    modified_future.loc[future, "global_lightgbm_gbdt_regression_l1_forecast"] = 0.0
    alerts_with_changed_future = monitoring._evaluate_human_review_policy(
        modified_future,
        reference_mae=200.0,
    )
    same_prefix = alerts_with_changed_future.loc[
        alerts_with_changed_future["evaluation_date"].le("2015-06-28")
    ].reset_index(drop=True)

    pd.testing.assert_frame_equal(through_june_28, same_prefix)
    assert not alerts["status"].eq("human_review_required").any()
    assert alerts.loc[alerts["evaluation_date"].eq("2015-06-28"), "status"].iloc[0] == "unavailable"


def test_structured_evidence_is_deterministic_for_identical_fixture_inputs() -> None:
    records = _synthetic_candidate_records()
    first = monitoring.build_development_monitoring_evidence(records)
    second = monitoring.build_development_monitoring_evidence(records)

    pd.testing.assert_frame_equal(first.performance, second.performance)
    pd.testing.assert_frame_equal(first.stores, second.stores)
    pd.testing.assert_frame_equal(first.data_quality, second.data_quality)
    pd.testing.assert_frame_equal(first.distributions, second.distributions)
    pd.testing.assert_frame_equal(first.alerts, second.alerts)
    assert first.summary == second.summary


def test_html_report_is_self_contained_and_marks_feature_drift_unavailable() -> None:
    evidence = monitoring.build_development_monitoring_evidence(_synthetic_candidate_records())
    report = monitoring._html_report(evidence, "synthetic-test-run")

    assert "<svg" in report
    assert "origin-safe predictor values" in report
    assert "not statistically validated" in report
    assert "<script src=" not in report
    assert "http://" not in report
    assert "https://" not in report


def test_degradation_threshold_is_strict_at_decimal_boundary() -> None:
    assert not monitoring._exceeds_degradation_threshold(math.nextafter(115.0, 0.0), 100.0)
    assert not monitoring._exceeds_degradation_threshold(115.0, 100.0)
    assert monitoring._exceeds_degradation_threshold(math.nextafter(115.0, math.inf), 100.0)


def test_three_exact_threshold_dates_do_not_escalate_but_above_threshold_does() -> None:
    at_threshold = monitoring._evaluate_human_review_policy(
        _threshold_policy_population(115.0),
        reference_mae=100.0,
    )
    valid_at_threshold = at_threshold.loc[at_threshold["valid_window"]]
    assert len(valid_at_threshold) == 3
    assert valid_at_threshold["status"].eq("not_triggered").all()
    assert valid_at_threshold["degraded"].eq(False).all()
    assert valid_at_threshold["consecutive_degraded_dates"].eq(0).all()
    assert not at_threshold["status"].eq("human_review_required").any()

    above_threshold = monitoring._evaluate_human_review_policy(
        _threshold_policy_population(115.000001),
        reference_mae=100.0,
    )
    valid_above_threshold = above_threshold.loc[above_threshold["valid_window"]]
    assert len(valid_above_threshold) == 3
    assert valid_above_threshold["degraded"].all()
    assert valid_above_threshold["consecutive_degraded_dates"].tolist() == [1, 2, 3]
    assert valid_above_threshold.iloc[:2]["status"].eq("degraded_persistence_pending").all()
    assert valid_above_threshold.iloc[-1]["status"] == "human_review_required"


def test_html_reference_lines_use_lightgbm_baseline_independent_of_row_order() -> None:
    evidence = monitoring.build_development_monitoring_evidence(_synthetic_candidate_records())
    baseline = evidence.summary["human_review_policy"]["fixed_reference_lightgbm_mae"]
    report = monitoring._html_report(evidence, "order-test")
    reordered = replace(
        evidence,
        performance=evidence.performance.iloc[::-1].reset_index(drop=True),
    )
    assert monitoring._html_report(reordered, "order-test") == report
    assert report.count(f"LightGBM ref {baseline:,.0f}") == 2
    threshold = baseline * (1.0 + monitoring.PERFORMANCE_INCREASE_THRESHOLD)
    assert report.count(f"15% threshold {threshold:,.0f}") == 2

    svg_blocks = re.findall(r"<svg[^>]*>(.*?)</svg>", report, re.DOTALL)
    assert len(svg_blocks) == 2
    charts = [
        evidence.performance.loc[
            evidence.performance["metric_scope"].eq(scope)
            & evidence.performance["period"].eq("current")
        ]
        for scope in ("daily", "rolling_7_calendar_day")
    ]
    for svg, chart in zip(svg_blocks, charts, strict=True):
        baseline_line = re.search(r'<line[^>]*y1="([\d.]+)"[^>]*stroke="#334155"', svg)
        threshold_line = re.search(r'<line[^>]*y1="([\d.]+)"[^>]*stroke="#d97706"', svg)
        assert baseline_line is not None
        assert threshold_line is not None
        values = chart["mae"].dropna().to_numpy(dtype=float)
        threshold = baseline * (1.0 + monitoring.PERFORMANCE_INCREASE_THRESHOLD)
        scale = np.concatenate((values, np.array([baseline, threshold])))
        minimum, maximum = float(scale.min()), float(scale.max())
        spread = maximum - minimum
        if spread == 0:
            spread = max(abs(maximum) * 0.1, 1.0)
        y_min = max(0.0, minimum - spread * 0.15)
        y_max = maximum + spread * 0.15
        y_bottom, y_span = 255.0, 221.0
        expected_baseline_y = y_bottom - y_span * (baseline - y_min) / (y_max - y_min)
        expected_threshold_y = y_bottom - y_span * (threshold - y_min) / (y_max - y_min)
        assert float(baseline_line.group(1)) == pytest.approx(expected_baseline_y, abs=0.051)
        assert float(threshold_line.group(1)) == pytest.approx(expected_threshold_y, abs=0.051)
        assert float(threshold_line.group(1)) < float(baseline_line.group(1))


def test_html_hides_threshold_when_lightgbm_reference_is_unavailable() -> None:
    evidence = monitoring.build_development_monitoring_evidence(_synthetic_candidate_records())
    summary = copy.deepcopy(evidence.summary)
    summary["human_review_policy"]["fixed_reference_lightgbm_mae"] = None
    unavailable = replace(evidence, summary=summary)

    report = monitoring._html_report(unavailable, "unavailable-reference-test")

    assert "Fixed LightGBM reference unavailable; threshold not shown" in report
    assert 'stroke="#334155"' not in report
    assert 'stroke="#d97706"' not in report
