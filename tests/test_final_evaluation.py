"""Synthetic-only regressions for corrected Phase 13 evaluation contracts."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
import test_phase13_adapters as adapter_fixtures
from pandas.testing import assert_frame_equal

from rossmann_forecasting.forecasting.model_selection import CANDIDATE_IDS
from rossmann_forecasting.phase13.contracts import (
    HORIZON,
    STORE_ROSTER,
    AvailabilityAssumption,
    Phase13InputError,
    RecursiveHistoryInputs,
    RequestedForecastGrid,
    SourceProvenance,
)
from rossmann_forecasting.phase13.evaluation import (
    Phase13EvaluationError,
    Phase13SeasonalNaiveIssuance,
    PointForecastEvaluation,
    _standalone_summary,
    compare_point_forecast_blocks,
    compare_point_forecasts,
    evaluate_lightgbm_daily_intervals,
    evaluate_point_forecasts,
    issue_seasonal_naive_forecasts,
    pool_point_forecast_evaluations,
)
from scripts.run_final_evaluation import _run_seasonal_naive_block, run_final_evaluation

ORIGIN = pd.Timestamp("2015-07-03")


def _grid(store_ids: tuple[int, ...] = (1, 2), origin: pd.Timestamp = ORIGIN):
    return RequestedForecastGrid(origin.date(), store_ids)


def _keys(grid: RequestedForecastGrid) -> pd.DataFrame:
    frame = grid.to_frame()
    frame["forecast_origin"] = pd.Timestamp(grid.origin.value)
    frame["horizon"] = (frame["Date"] - pd.Timestamp(grid.origin.value)).dt.days
    return frame


def _history_inputs(grid: RequestedForecastGrid, frame: pd.DataFrame) -> RecursiveHistoryInputs:
    return RecursiveHistoryInputs(
        frame.loc[:, ["Store", "Date", "Sales"]],
        origin=grid.origin,
        store_ids=grid.store_ids,
        provenance=SourceProvenance(
            source_id="wp2a-test.recursive-history",
            version="fixture-v1",
            provenance="Artificial in-memory history created for a focused fixture test.",
            availability_assumption=AvailabilityAssumption.OBSERVED_THROUGH_ORIGIN,
        ),
    )


def _seasonal(
    grid: RequestedForecastGrid,
    values: dict[tuple[int, int], float] | None = None,
):
    values = values or {}
    rows = []
    for store in grid.store_ids:
        for horizon in range(1, 8):
            day = pd.Timestamp(grid.origin.value) + pd.Timedelta(days=horizon - 7)
            value = values.get((store, horizon), float(store * 100 + horizon * 10))
            rows.append((store, day, value))
    history = pd.DataFrame(rows, columns=["Store", "Date", "Sales"])
    return issue_seasonal_naive_forecasts(grid, _history_inputs(grid, history))


def _raw(
    grid: RequestedForecastGrid,
    available: set[tuple[int, int]] | None = None,
):
    if tuple(grid.store_ids) != tuple(adapter_fixtures.STORES):
        raise AssertionError("The adapter fixture uses its declared two-store roster.")
    unavailable = None
    if available is not None:
        unavailable = {
            (store, horizon)
            for store in grid.store_ids
            for horizon in range(1, HORIZON + 1)
            if (store, horizon) not in available
        }
    return adapter_fixtures._raw_issuance(grid.origin.value, unavailable=unavailable)


def _raw_with_values(
    grid: RequestedForecastGrid,
    values: dict[tuple[int, int], float],
    available: set[tuple[int, int]] | None = None,
):
    issuance = _raw(grid, available=available)
    frame = issuance.to_frame()
    for (store, horizon), value in values.items():
        selected = frame["Store"].eq(store) & frame["horizon"].eq(horizon)
        assert selected.sum() == 1
        for column in ("raw_forecast", "unclipped_forecast", "recursive_state_value"):
            frame.loc[selected, column] = value
    unavailable = None
    if available is not None:
        unavailable = {
            (store, horizon)
            for store in grid.store_ids
            for horizon in range(1, HORIZON + 1)
            if (store, horizon) not in available
        }
    return adapter_fixtures._raw_issuance(
        grid.origin.value,
        unavailable=unavailable,
        records_override=frame,
    )


def _outcomes(
    keys: pd.DataFrame,
    sales: list[float | None],
    opened: list[int | None] | None = None,
) -> pd.DataFrame:
    frame = keys.loc[:, ["Store", "Date", "forecast_origin"]].copy()
    frame["Sales"] = sales
    frame["Open"] = [1] * len(frame) if opened is None else opened
    return frame


def _evaluate(grid, issuance, outcomes):
    return evaluate_point_forecasts(grid, issuance, outcomes)


def test_seasonal_naive_helper_uses_recursive_core_and_returns_typed_h14_issuance():
    grid = _grid()
    history = pd.DataFrame(
        [
            (1, ORIGIN - pd.Timedelta(days=6), 71.0),
            (1, ORIGIN - pd.Timedelta(days=5), 81.0),
            (2, ORIGIN - pd.Timedelta(days=5), 181.0),
        ],
        columns=["Store", "Date", "Sales"],
    )
    dates = [pd.Timestamp(value) for value in grid.dates]
    issued = _run_seasonal_naive_block(ORIGIN, dates, _history_inputs(grid, history), [1, 2])
    frame = issued.to_frame()
    assert len(frame) == 28
    assert frame["model"].eq(CANDIDATE_IDS[0]).all()
    assert frame["requested_grid_identity"].eq(grid.identity).all()
    assert frame["forecast_available"].sum() == 6
    assert frame.loc[~frame["forecast_available"], "unavailable_reason"].notna().all()
    store_one = frame.loc[frame["Store"].eq(1)].sort_values("horizon")
    np.testing.assert_allclose(
        store_one["raw_forecast"].to_numpy(dtype=float),
        [71.0, 81.0, *([np.nan] * 5), 71.0, 81.0, *([np.nan] * 5)],
        equal_nan=True,
    )
    assert frame["raw_forecast"].notna().equals(frame["forecast_available"])


def test_seasonal_naive_helper_rejects_future_history_and_non_h14_request():
    dates = [ORIGIN + pd.Timedelta(days=step) for step in range(1, 15)]
    second_grid = _grid(origin=pd.Timestamp("2015-07-17"))
    other_origin_history = _history_inputs(
        second_grid,
        pd.DataFrame([(1, pd.Timestamp("2015-07-16"), 100.0)], columns=["Store", "Date", "Sales"]),
    )
    with pytest.raises(Phase13EvaluationError, match="history origin or declared Store roster"):
        _run_seasonal_naive_block(ORIGIN, dates, other_origin_history, [1, 2])
    with pytest.raises(ValueError, match="exact ordered H14"):
        _run_seasonal_naive_block(
            ORIGIN,
            dates[:-1],
            _history_inputs(
                _grid(),
                pd.DataFrame(
                    [(1, ORIGIN - pd.Timedelta(days=1), 100.0)],
                    columns=["Store", "Date", "Sales"],
                ),
            ),
            [1, 2],
        )


def test_legacy_real_evaluation_entrypoint_fails_before_file_access_or_output(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        pd,
        "read_parquet",
        lambda *_args, **_kwargs: pytest.fail("legacy runner attempted a parquet read"),
    )
    out_dir = tmp_path / "never-created"
    with pytest.raises(RuntimeError, match="Legacy final evaluation is disabled"):
        run_final_evaluation(output_dir=out_dir)
    assert not out_dir.exists()


def test_r01_requested_coverage_and_observed_metric_denominators_are_separate():
    grid = _grid()
    issuance = _raw(grid, available={(1, 1), (1, 2)})
    keys = _keys(grid)
    labels = _outcomes(
        keys.loc[
            (keys["Store"].eq(1) & keys["horizon"].eq(1))
            | (keys["Store"].eq(2) & keys["horizon"].eq(1))
        ],
        [11.0, 30.0],
    )
    result = _evaluate(grid, issuance, labels)

    assert result.summary["requested_grid_rows"] == 28
    assert result.summary["requested_grid_forecast_available_rows"] == 2
    assert result.summary["requested_grid_forecast_coverage_rate"] == pytest.approx(2 / 28)
    assert result.summary["observed_target_rows"] == 2
    assert result.summary["observed_sales_rows"] == 2
    assert result.summary["forecast_available_on_observed_target_rows"] == 1
    assert result.summary["forecast_available_denominator_rows"] == 2
    assert result.summary["raw_forecast_coverage_rate"] == pytest.approx(1 / 2)
    assert result.summary["eligible_available_forecast_rows"] == 1
    assert result.summary["missing_forecast_on_eligible_label_rows"] == 1
    assert result.summary["mae"] == pytest.approx(1.0)
    review_shape = pd.DataFrame(
        {
            "forecast_record_present": [True, True, True],
            "forecast_available": [True, False, True],
            "raw_forecast": [8.0, np.nan, 30.0],
            "outcome_record_present": [True, True, False],
            "actual_sales": [10.0, 20.0, np.nan],
            "source_open": [1.0, 1.0, np.nan],
            "primary_evaluation_eligible": [True, False, False],
            "label_eligible": [True, True, False],
            "horizon": [1, 1, 1],
            "validation_window": ["phase13"] * 3,
        }
    )
    exact_review_fixture = _standalone_summary(review_shape, CANDIDATE_IDS[2])
    assert exact_review_fixture["requested_grid_rows"] == 3
    assert exact_review_fixture["requested_grid_forecast_available_rows"] == 2
    assert exact_review_fixture["requested_grid_forecast_coverage_rate"] == pytest.approx(2 / 3)
    assert exact_review_fixture["observed_target_rows"] == 2
    assert exact_review_fixture["forecast_available_rows"] == 1
    assert exact_review_fixture["forecast_available_denominator_rows"] == 2
    assert exact_review_fixture["raw_forecast_coverage_rate"] == pytest.approx(1 / 2)
    states = result.records.set_index(["Store", "horizon"])["evaluation_state"]
    assert states.loc[(1, 1)] == "evaluated"
    assert states.loc[(1, 2)] == "missing_outcome"
    assert states.loc[(2, 1)] == "missing_forecast"

    empty_labels = _outcomes(keys.iloc[0:0], [])
    no_observations = _evaluate(grid, issuance, empty_labels)
    assert no_observations.summary["observed_target_rows"] == 0
    assert no_observations.summary["raw_forecast_coverage_rate"] is None
    assert no_observations.summary["mae"] is None
    assert no_observations.summary["requested_grid_forecast_coverage_rate"] == pytest.approx(2 / 28)


@pytest.mark.parametrize("invalid_store", [1116, True, np.uint64(2**63 + 1)])
def test_r02_grid_contract_rejects_unsupported_store_identifiers(invalid_store):
    with pytest.raises(Phase13InputError):
        RequestedForecastGrid(ORIGIN, (invalid_store,))


def test_r02_grid_contract_rejects_invalid_origin_horizons_and_mismatched_grid():
    with pytest.raises(Phase13InputError, match="Unsupported Phase 13 forecast origin"):
        RequestedForecastGrid("2015-07-10", (1, 2))
    grid = _grid()
    labels = _outcomes(_keys(grid).iloc[[0]], [10.0])
    issuance = _raw(grid)
    for invalid_horizon in (0, 15, 14):
        tampered = issuance.to_frame()
        tampered.loc[0, "horizon"] = invalid_horizon
        forged = replace(issuance, _records=tampered)
        with pytest.raises(Phase13EvaluationError, match="M2|horizon|grid"):
            _evaluate(grid, forged, labels)
    other_grid = _grid(origin=pd.Timestamp("2015-07-17"))
    with pytest.raises(Phase13EvaluationError, match="identity differs"):
        _evaluate(other_grid, issuance, labels)
    with pytest.raises(Phase13EvaluationError, match="typed RequestedForecastGrid"):
        evaluate_point_forecasts(grid.to_frame(), issuance, labels)


def test_r02_full_authorized_synthetic_grid_has_31120_keys_across_both_origins():
    grids = [
        RequestedForecastGrid(origin, STORE_ROSTER)
        for origin in (date(2015, 7, 3), date(2015, 7, 17))
    ]
    assert [grid.requested_key_count for grid in grids] == [15_610, 15_610]
    assert sum(grid.requested_key_count for grid in grids) == 31_220
    assert [len(grid.to_frame()) for grid in grids] == [15_610, 15_610]


def test_standalone_metrics_keep_zero_actual_and_report_populations():
    grid = _grid()
    keys = _keys(grid)
    metric_labels = _outcomes(keys.loc[keys["horizon"].eq(1)], [0.0, 10.0])
    metric_result = _evaluate(
        grid,
        _raw_with_values(grid, {(1, 1): 5.0, (2, 1): 8.0}),
        metric_labels,
    )
    assert metric_result.summary["mae"] == pytest.approx(3.5)
    assert metric_result.summary["rmse"] == pytest.approx(np.sqrt(14.5))
    assert metric_result.summary["mape"] == pytest.approx(20.0)
    assert metric_result.summary["wape"] == pytest.approx(0.7)
    assert metric_result.summary["mean_forecast_bias"] == pytest.approx(1.5)

    selected = keys.loc[
        ((keys["Store"].eq(1) | keys["Store"].eq(2)) & keys["horizon"].eq(1))
        | (keys["Store"].eq(1) & keys["horizon"].eq(2))
        | (keys["Store"].eq(2) & keys["horizon"].eq(2))
    ]
    outcomes = _outcomes(selected, [0.0, 50.0, 10.0, None], [1, 0, 1, 1])
    result = _evaluate(grid, _raw(grid), outcomes)
    summary = result.summary
    assert summary["requested_grid_rows"] == 28
    assert summary["observed_target_rows"] == 4
    assert summary["observed_sales_rows"] == 3
    assert summary["observed_source_open_rows"] == 2
    assert summary["eligible_available_forecast_rows"] == 2
    assert summary["mae"] == pytest.approx(5.0)
    assert summary["rmse"] == pytest.approx(np.sqrt(50.0))
    assert summary["mape"] == pytest.approx(0.0)
    assert summary["mape_rows"] == 1
    assert summary["zero_actual_rows_excluded_from_mape"] == 1
    assert summary["wape"] == pytest.approx(1.0)
    assert summary["mean_forecast_bias"] == pytest.approx(5.0)


def test_r03_typed_seasonal_issuance_joins_common_evaluator():
    grid = _grid()
    keys = _keys(grid)
    labels = _outcomes(keys.loc[keys["horizon"].eq(1)], [10.0, 20.0])
    lightgbm = _evaluate(grid, _raw(grid), labels)
    seasonal = _evaluate(
        grid,
        _seasonal(grid, {(1, 1): 10.0, (2, 1): 20.0}),
        labels,
    )
    compared = compare_point_forecasts(lightgbm, seasonal)
    assert compared["summary"]["matched_comparison_rows"] == 2
    assert compared["summary"]["lightgbm_common_mae"] == pytest.approx(5.0)
    assert compared["summary"]["seasonal_naive_common_mae"] == 0.0
    assert compared["summary"]["lightgbm_common_rmse"] is not None
    assert compared["summary"]["seasonal_naive_common_wape"] is not None


def test_r04_candidate_identity_and_raw_forecast_semantics_are_bound_to_typed_issuance():
    grid = _grid()
    raw, _, _, m3 = adapter_fixtures._issue()
    raw_frame = raw.to_frame()
    selected = raw_frame.loc[raw_frame["Store"].eq(1) & raw_frame["horizon"].eq(2)].iloc[0]
    assert selected["raw_forecast"] > 0
    operational = m3.operational_forecasts_to_frame()
    operational_row = operational.loc[
        operational["Store"].eq(1) & operational["horizon"].eq(2)
    ].iloc[0]
    assert operational_row["planned_open"] is False or not bool(operational_row["planned_open"])
    assert operational_row["raw_forecast"] == selected["raw_forecast"]
    assert operational_row["operational_forecast"] == 0.0

    labels = _outcomes(
        raw_frame.loc[raw_frame["Store"].eq(1) & raw_frame["horizon"].eq(2)],
        [float(selected["raw_forecast"])],
    )
    correct = _evaluate(grid, raw, labels)
    assert correct.summary["mae"] == 0.0
    with pytest.raises(Phase13EvaluationError, match="typed LightGBM M2 or Seasonal Naive"):
        _evaluate(grid, m3, labels)
    with pytest.raises(Phase13EvaluationError, match="typed LightGBM M2 or Seasonal Naive"):
        _evaluate(grid, operational, labels)
    with pytest.raises(TypeError):
        evaluate_point_forecasts(grid, raw, labels, model_name=CANDIDATE_IDS[0])
    with pytest.raises(TypeError):
        evaluate_point_forecasts(grid, raw, labels, forecast_column="operational_forecast")
    with pytest.raises(Phase13EvaluationError, match="M2 model identity"):
        _evaluate(grid, replace(raw, model_name=CANDIDATE_IDS[0]), labels)
    with pytest.raises(Phase13EvaluationError, match="recipe identity"):
        _evaluate(grid, replace(raw, recipe_identity="0" * 64), labels)
    with pytest.raises(Phase13EvaluationError, match="candidate identity"):
        compare_point_forecasts(correct, correct)


def test_r08_seasonal_naive_values_are_bound_to_validated_history_and_core_output():
    grid = _grid()
    raw, _, _, m3 = adapter_fixtures._issue()
    genuine = _seasonal(grid)
    frame = genuine.to_frame()
    operational = m3.operational_forecasts_to_frame()
    forged_value = operational.loc[
        operational["Store"].eq(1) & operational["horizon"].eq(2), "operational_forecast"
    ].iloc[0]
    selected = frame["Store"].eq(1) & frame["horizon"].eq(2)
    frame.loc[selected, "raw_forecast"] = forged_value
    with pytest.raises(TypeError):
        Phase13SeasonalNaiveIssuance(
            origin=genuine.origin,
            grid_identity=genuine.grid_identity,
            recipe_identity=genuine.recipe_identity,
            model_identity=genuine.model_identity,
            _records=frame,
        )

    labels = _outcomes(
        _keys(grid).loc[_keys(grid)["Store"].eq(1) & _keys(grid)["horizon"].eq(2)], [120.0]
    )
    lightgbm = _evaluate(grid, raw, labels)
    seasonal = _evaluate(grid, genuine, labels)
    assert lightgbm.summary["mae"] == 0.0
    assert seasonal.summary["mae"] == 0.0
    assert (
        compare_point_forecasts(lightgbm, seasonal)["summary"]["relative_mae_improvement_percent"]
        is None
    )


@pytest.mark.parametrize("metadata_field", ["origin", "store_ids"])
def test_r08_seasonal_issuance_keeps_an_independent_recursive_history_snapshot(metadata_field):
    grid = _grid()
    history_frame = pd.DataFrame(
        [(store, ORIGIN - pd.Timedelta(days=7), float(store * 100)) for store in grid.store_ids],
        columns=["Store", "Date", "Sales"],
    )
    history = _history_inputs(grid, history_frame)
    issuance = issue_seasonal_naive_forecasts(grid, history)
    labels = _outcomes(_keys(grid).iloc[[0]], [100.0])
    evaluated = _evaluate(grid, issuance, labels)
    expected_records = evaluated.records
    expected_summary = evaluated.summary

    if metadata_field == "origin":
        history.origin = _grid(origin=pd.Timestamp("2015-07-17")).origin
    else:
        history.store_ids = (1,)

    assert_frame_equal(evaluated.records, expected_records, check_exact=True)
    assert evaluated.summary == expected_summary


@pytest.mark.parametrize("mutation", ["origin", "store_ids"])
def test_r08_new_seasonal_issuance_rejects_stale_recursive_history_identity(mutation):
    if mutation == "origin":
        original_grid = _grid()
        history_frame = pd.DataFrame(
            [(store, ORIGIN - pd.Timedelta(days=7), float(store * 100)) for store in (1, 2)],
            columns=["Store", "Date", "Sales"],
        )
        history = _history_inputs(original_grid, history_frame)
        changed_grid = _grid(origin=pd.Timestamp("2015-07-17"))
        history.origin = changed_grid.origin
    else:
        original_grid = _grid(store_ids=(1,))
        history_frame = pd.DataFrame(
            [(1, ORIGIN - pd.Timedelta(days=7), 100.0)],
            columns=["Store", "Date", "Sales"],
        )
        history = _history_inputs(original_grid, history_frame)
        changed_grid = _grid()
        history.store_ids = changed_grid.store_ids

    with pytest.raises(Phase13EvaluationError, match="identity"):
        issue_seasonal_naive_forecasts(changed_grid, history)


@pytest.mark.parametrize(
    ("raw_value", "unclipped_value", "state_value", "clipped"),
    [
        (0.0, 120.0, 120.0, False),
        (120.0, 120.0, 0.0, False),
        (120.0, 120.0, 120.0, True),
    ],
)
def test_r08_m3_adapter_rejects_inconsistent_m2_forecast_diagnostics(
    raw_value, unclipped_value, state_value, clipped
):
    raw, schedule, quantiles, _ = adapter_fixtures._issue()
    records = raw.to_frame()
    selected = records["Store"].eq(1) & records["horizon"].eq(2)
    records.loc[
        selected,
        ["raw_forecast", "unclipped_forecast", "recursive_state_value", "forecast_was_clipped"],
    ] = [raw_value, unclipped_value, state_value, clipped]
    inconsistent = replace(raw, _records=records)

    with pytest.raises(
        adapter_fixtures.Phase13AdapterError,
        match="raw forecasts|recursive state|clipping flags",
    ):
        adapter_fixtures.Phase13M3Adapter().issue(inconsistent, schedule, quantiles)


@pytest.mark.parametrize(
    ("raw_value", "unclipped_value", "state_value", "clipped"),
    [(0.0, 120.0, 120.0, False), (120.0, 120.0, 0.0, False), (120.0, 120.0, 120.0, True)],
)
def test_r08_lightgbm_raw_clipping_and_recursive_state_must_reconcile(
    raw_value, unclipped_value, state_value, clipped
):
    grid = _grid()
    issuance = _raw(grid)
    frame = issuance.to_frame()
    selected = frame["Store"].eq(1) & frame["horizon"].eq(2)
    frame.loc[
        selected,
        ["raw_forecast", "unclipped_forecast", "recursive_state_value", "forecast_was_clipped"],
    ] = [raw_value, unclipped_value, state_value, clipped]
    inconsistent = replace(issuance, _records=frame)
    labels = _outcomes(_keys(grid).loc[_keys(grid)["horizon"].eq(2)], [120.0, 220.0])
    with pytest.raises(Phase13EvaluationError, match="accepted M2 contract"):
        _evaluate(grid, inconsistent, labels)


def test_common_comparison_uses_exact_intersection_and_all_supplementary_metrics():
    grid = _grid()
    keys = _keys(grid)
    labels = _outcomes(keys.loc[keys["horizon"].eq(1)], [10.0, 20.0])
    lightgbm = _evaluate(grid, _raw_with_values(grid, {(1, 1): 1.0, (2, 1): 80.0}), labels)
    sparse_history = pd.DataFrame(
        [(2, ORIGIN - pd.Timedelta(days=6), 10.0)],
        columns=["Store", "Date", "Sales"],
    )
    seasonal = _evaluate(
        grid, issue_seasonal_naive_forecasts(grid, _history_inputs(grid, sparse_history)), labels
    )
    compared = compare_point_forecasts(lightgbm, seasonal)
    summary = compared["summary"]
    assert len(compared["records"]) == 1
    assert compared["records"].iloc[0]["Store"] == 2
    assert summary["common_requested_key_rows"] == 28
    assert summary["common_observed_sales_rows"] == 2
    assert summary["matched_comparison_rows"] == 1
    for prefix in ("lightgbm_common", "seasonal_naive_common"):
        assert summary[f"{prefix}_mae"] is not None
        assert summary[f"{prefix}_rmse"] is not None
        assert summary[f"{prefix}_mape"] is not None
        assert summary[f"{prefix}_wape"] is not None
        assert summary[f"{prefix}_mean_forecast_bias"] is not None
        assert summary[f"{prefix}_eligible_rows"] == 1
    assert summary["lightgbm_common_mae"] == pytest.approx(60.0)
    assert summary["seasonal_naive_common_mae"] == pytest.approx(10.0)
    assert summary["relative_mae_improvement_percent"] == pytest.approx(-500.0)


def test_common_comparison_with_both_candidates_available_keeps_full_grid():
    grid = _grid()
    keys = _keys(grid)
    labels = _outcomes(keys, [10.0] * len(keys))
    compared = compare_point_forecasts(
        _evaluate(grid, _raw(grid), labels),
        _evaluate(grid, _seasonal(grid), labels),
    )
    assert compared["summary"]["matched_comparison_rows"] == grid.requested_key_count
    assert compared["summary"]["lightgbm_requested_grid_forecast_availability_rate"] == 1.0
    assert compared["summary"]["seasonal_naive_requested_grid_forecast_availability_rate"] == 1.0
    assert compared["summary"]["joint_forecast_requested_availability_rate"] == 1.0
    assert compared["summary"]["joint_forecast_requested_denominator_rows"] == 28

    no_outcomes = _outcomes(keys.iloc[0:0], [])
    empty_comparison = compare_point_forecasts(
        _evaluate(grid, _raw(grid), no_outcomes),
        _evaluate(grid, _seasonal(grid), no_outcomes),
    )["summary"]
    assert empty_comparison["joint_forecast_available_requested_rows"] == 28
    assert empty_comparison["joint_forecast_requested_denominator_rows"] == 28
    assert empty_comparison["joint_forecast_requested_availability_rate"] == 1.0
    assert empty_comparison["joint_forecast_available_on_observed_outcome_rows"] == 0
    assert empty_comparison["joint_observed_outcome_denominator_rows"] == 0
    assert empty_comparison["joint_forecast_availability_on_observed_outcome_rate"] is None
    assert (
        empty_comparison["joint_forecast_availability_on_observed_outcome_unavailable_reason"]
        == "No observed outcome records."
    )
    assert empty_comparison["common_eligible_observation_count"] == 0


def test_r10_joint_availability_uses_requested_and_observed_denominators():
    grid = _grid()
    keys = _keys(grid)
    labels = _outcomes(keys.iloc[[0]], [10.0])
    common = compare_point_forecasts(
        _evaluate(grid, _raw(grid), labels),
        _evaluate(grid, _seasonal(grid), labels),
    )["summary"]
    assert common["lightgbm_requested_grid_forecast_available_rows"] == 28
    assert common["seasonal_naive_requested_grid_forecast_available_rows"] == 28
    assert common["joint_forecast_available_requested_rows"] == 28
    assert common["joint_forecast_requested_denominator_rows"] == 28
    assert common["joint_forecast_requested_availability_rate"] == 1.0
    assert common["lightgbm_forecast_available_on_observed_outcome_rows"] == 1
    assert common["seasonal_naive_forecast_available_on_observed_outcome_rows"] == 1
    assert common["joint_forecast_available_on_observed_outcome_rows"] == 1
    assert common["joint_observed_outcome_denominator_rows"] == 1
    assert common["joint_forecast_availability_on_observed_outcome_rate"] == 1.0
    assert common["joint_forecast_available_on_observed_sales_rows"] == 1
    assert common["joint_observed_sales_denominator_rows"] == 1
    assert common["joint_forecast_availability_on_observed_sales_rate"] == 1.0
    assert common["common_eligible_observation_count"] == 1
    assert common["common_eligible_observation_denominator_rows"] == 1

    first_day_labels = _outcomes(keys.loc[keys["horizon"].eq(1)], [10.0, 20.0])
    exact = compare_point_forecasts(
        _evaluate(
            grid,
            _raw_with_values(
                grid,
                {(1, 1): 9.0, (2, 1): 19.0},
                available={(1, 1), (2, 1)},
            ),
            first_day_labels,
        ),
        _evaluate(
            grid,
            _seasonal(grid, {(1, 1): 8.0, (2, 1): 18.0}),
            first_day_labels,
        ),
    )
    assert exact["summary"]["matched_comparison_rows"] == 2
    assert exact["summary"]["relative_mae_improvement_percent"] == pytest.approx(50.0)


def test_untyped_forecast_tables_with_labels_or_missing_availability_fail_closed():
    grid = _grid()
    labels = _outcomes(_keys(grid).iloc[[0]], [10.0])
    raw = _raw(grid).to_frame()
    with_embedded_sales = raw.assign(Sales=10.0)
    without_availability = raw.drop(columns="forecast_available")
    for frame in (with_embedded_sales, without_availability):
        with pytest.raises(Phase13EvaluationError, match="typed LightGBM M2 or Seasonal Naive"):
            _evaluate(grid, frame, labels)


def test_empty_and_zero_denominator_populations_are_unavailable_not_zero():
    grid = _grid()
    keys = _keys(grid)
    all_zero = _evaluate(
        grid,
        _raw_with_values(grid, {(1, 1): 0.0, (2, 1): 0.0}, available={(1, 1), (2, 1)}),
        _outcomes(keys.loc[keys["horizon"].eq(1)], [0.0, 0.0]),
    )
    assert all_zero.summary["mae"] == 0.0
    assert all_zero.summary["rmse"] == 0.0
    assert all_zero.summary["mape"] is None
    assert all_zero.summary["mape_unavailable_reason"]
    assert all_zero.summary["wape"] is None
    assert all_zero.summary["wape_unavailable_reason"]

    unavailable = _evaluate(
        grid,
        _raw(grid, available=set()),
        _outcomes(keys.loc[keys["horizon"].eq(1)], [0.0, 0.0]),
    )
    assert unavailable.summary["eligible_label_rows"] == 2
    assert unavailable.summary["eligible_available_forecast_rows"] == 0
    assert unavailable.summary["mae"] is None
    assert unavailable.summary["rmse"] is None


def test_duplicate_inconsistent_and_out_of_grid_labels_fail_closed():
    grid = _grid()
    keys = _keys(grid)
    duplicate = pd.concat([_outcomes(keys.iloc[[0]], [9.0]), _outcomes(keys.iloc[[0]], [9.0])])
    with pytest.raises(Phase13EvaluationError, match="duplicate"):
        _evaluate(grid, _raw(grid), duplicate)
    outside = keys.iloc[[0]].copy()
    outside["Store"] = 3
    with pytest.raises(Phase13EvaluationError, match="outside the requested grid"):
        _evaluate(grid, _raw(grid), _outcomes(outside, [10.0]))
    for invalid_store in (1116, True, np.uint64(2**63 + 1)):
        invalid = keys.iloc[[0]].copy()
        invalid["Store"] = invalid_store
        with pytest.raises(Phase13EvaluationError):
            _evaluate(grid, _raw(grid), _outcomes(invalid, [10.0]))


def test_r05_interval_width_uses_only_eligible_labels_with_available_intervals():
    raw, _, _, issuance = adapter_fixtures._issue()
    records = raw.to_frame()
    first_two = records.loc[
        records["Store"].eq(1) & records["horizon"].isin([1, 2]),
        ["Store", "Date", "forecast_origin"],
    ].copy()
    labels = _outcomes(first_two, [0.0, 130.0])
    scored = evaluate_lightgbm_daily_intervals(issuance, labels)
    assert scored["requested_grid_rows"] == 28
    assert scored["model"] == adapter_fixtures.MODEL_NAME
    assert scored["transport_status"] == "unvalidated_june_fit_b_to_july_assumption"
    assert scored["available_daily_interval_rows"] == 28
    assert scored["observed_open_label_rows"] == 2
    assert scored["daily_interval_coverage"] == pytest.approx(0.5)
    assert scored["interval_width_rows"] == 2
    assert scored["mean_daily_interval_width"] == pytest.approx(10.0)
    assert scored["median_daily_interval_width"] == pytest.approx(10.0)

    full_labels = records.loc[:, ["Store", "Date", "forecast_origin"]].copy()
    full_labels["Sales"] = records["raw_forecast"]
    full_labels["Open"] = 1
    full = evaluate_lightgbm_daily_intervals(issuance, full_labels)
    intervals = issuance.daily_intervals_to_frame()
    assessed_widths = intervals.loc[intervals["raw_interval_available"], "raw_interval_width"]
    assert full["coverage_denominator_rows"] == len(assessed_widths)
    assert full["interval_width_rows"] == len(assessed_widths)
    assert full["mean_daily_interval_width"] == pytest.approx(assessed_widths.mean())
    assert full["median_daily_interval_width"] == pytest.approx(assessed_widths.median())

    empty = evaluate_lightgbm_daily_intervals(
        issuance,
        _outcomes(records.iloc[0:0].loc[:, ["Store", "Date", "forecast_origin"]], []),
    )
    assert empty["interval_width_rows"] == 0
    assert empty["mean_daily_interval_width"] is None
    assert empty["median_daily_interval_width"] is None
    assert empty["width_unavailable_reason"]


def test_daily_interval_evaluation_keeps_unsupported_horizons_unavailable():
    raw = adapter_fixtures._raw_issuance()
    fixture = adapter_fixtures._fixture(raw, daily_unsupported={2})
    issuance = adapter_fixtures.Phase13M3Adapter().issue(
        raw, adapter_fixtures._planned_open(), fixture
    )
    labels = raw.to_frame().loc[:, ["Store", "Date", "forecast_origin"]].copy()
    labels["Sales"] = raw.to_frame()["raw_forecast"]
    labels["Open"] = 1
    scored = evaluate_lightgbm_daily_intervals(issuance, labels)
    horizon_two = scored["records"].loc[lambda frame: frame["horizon"].eq(2)]
    assert not horizon_two["raw_interval_available"].any()
    assert scored["coverage_denominator_rows"] == len(labels) - len(adapter_fixtures.STORES)


def test_interval_evaluation_rejects_non_m3_or_wrong_candidate_outputs():
    with pytest.raises(Phase13EvaluationError, match="typed LightGBM"):
        evaluate_lightgbm_daily_intervals(pd.DataFrame(), pd.DataFrame())


def test_r06_public_records_and_summary_are_copy_safe_for_common_comparison():
    grid = _grid()
    keys = _keys(grid)
    labels = _outcomes(keys.loc[keys["Store"].eq(1) & keys["horizon"].isin([1, 2])], [10.0, 20.0])
    lightgbm = _evaluate(grid, _raw(grid, available={(1, 1)}), labels)
    seasonal = _evaluate(grid, _seasonal(grid), labels)
    before = compare_point_forecasts(lightgbm, seasonal)
    assert before["summary"]["matched_comparison_rows"] == 1

    public_records = lightgbm.records
    target = public_records["Store"].eq(1) & public_records["horizon"].eq(2)
    public_records.loc[target, "raw_forecast"] = 20.0
    public_records.loc[target, "forecast_available"] = True
    public_records.loc[target, "primary_evaluation_eligible"] = True
    public_records.loc[target, "label_eligible"] = True
    public_summary = lightgbm.summary
    public_summary["eligible_available_forecast_rows"] = 999
    public_summary["mae"] = 0.0

    after = compare_point_forecasts(lightgbm, seasonal)
    assert after["summary"]["matched_comparison_rows"] == 1
    assert lightgbm.summary["eligible_available_forecast_rows"] == 1
    assert lightgbm.summary["mae"] == 0.0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("raw_forecast_coverage_rate", 1.0),
        ("forecast_available_rows", 999),
        ("forecast_available_denominator_rows", 999),
        ("wape_actual_denominator", 999),
        ("grid_identity", "wrong-grid"),
    ],
)
def test_r09_public_evaluation_cannot_accept_caller_supplied_summary(field, value):
    grid = _grid()
    keys = _keys(grid)
    labels = _outcomes(keys.loc[keys["horizon"].eq(1)], [10.0, 20.0])
    evaluated = _evaluate(grid, _raw(grid), labels)
    summary = evaluated.summary
    summary[field] = value
    with pytest.raises(TypeError):
        PointForecastEvaluation(
            records=evaluated.records,
            summary=summary,
            candidate_id=CANDIDATE_IDS[0],
        )


def test_r09_candidate_identity_cannot_be_relabelled_through_evaluation_construction():
    grid = _grid()
    labels = _outcomes(_keys(grid).iloc[[0]], [10.0])
    lightgbm = _evaluate(grid, _raw(grid), labels)
    forged_summary = lightgbm.summary
    forged_summary["model"] = CANDIDATE_IDS[0]
    with pytest.raises(TypeError):
        PointForecastEvaluation(lightgbm.records, forged_summary, CANDIDATE_IDS[0])
    with pytest.raises(Phase13EvaluationError, match="candidate identity"):
        compare_point_forecasts(lightgbm, lightgbm)


def test_r09_evaluation_is_derived_from_parent_snapshots_and_copies_input_labels():
    grid = _grid()
    keys = _keys(grid)
    labels = _outcomes(keys.loc[keys["horizon"].eq(1)], [10.0, 20.0])
    evaluated = _evaluate(grid, _raw(grid), labels)
    expected = evaluated.records
    labels["Sales"] = 999999.0
    records_copy = evaluated.records
    records_copy["raw_forecast"] = 0.0
    summary_copy = evaluated.summary
    summary_copy["mae"] = 999999.0
    np.testing.assert_allclose(
        evaluated.records["actual_sales"].to_numpy(dtype=float),
        expected["actual_sales"].to_numpy(dtype=float),
        equal_nan=True,
    )
    assert evaluated.records["raw_forecast"].tolist() == expected["raw_forecast"].tolist()
    assert evaluated.summary["mae"] == pytest.approx(5.0)
    wrong_grid = _grid(origin=pd.Timestamp("2015-07-17"))
    with pytest.raises(Phase13EvaluationError, match="origin or requested-grid identity"):
        _evaluate(grid, _raw(wrong_grid), _outcomes(keys.iloc[0:0], []))


@pytest.mark.parametrize(
    "identity_column",
    ["fit_identity", "model_identity", "recipe_identity", "requested_grid_identity"],
)
@pytest.mark.parametrize(
    "null_layout", ["one_object_null", "all_nullable_string_null", "one_nullable_string_null"]
)
def test_r09_m2_rejects_nullable_required_row_identity_columns(identity_column, null_layout):
    grid = _grid()
    issuance = _raw(grid)
    records = issuance.to_frame()
    if null_layout == "one_object_null":
        records[identity_column] = records[identity_column].astype(object)
        records.loc[records.index[0], identity_column] = pd.NA
    elif null_layout == "all_nullable_string_null":
        records[identity_column] = pd.Series(pd.NA, index=records.index, dtype="string")
    else:
        records[identity_column] = records[identity_column].astype("string")
        records.loc[records.index[0], identity_column] = pd.NA
    assert records[identity_column].isna().any()

    malformed = replace(issuance, _records=records)
    labels = _outcomes(_keys(grid).iloc[0:0], [])
    with pytest.raises(Phase13EvaluationError, match="accepted M2 contract"):
        _evaluate(grid, malformed, labels)


@pytest.mark.parametrize(
    "consumer", ["standalone_summary", "pairwise_comparison", "pooled_reporting"]
)
def test_r09_nullable_provenance_is_rechecked_before_every_public_evaluation_output(consumer):
    grid = _grid()
    issuance = _raw(grid)
    labels = _outcomes(_keys(grid).iloc[0:0], [])
    evaluated = _evaluate(grid, issuance, labels)

    records = issuance.to_frame()
    records["fit_identity"] = records["fit_identity"].astype("string")
    records.loc[records.index[0], "fit_identity"] = pd.NA
    object.__setattr__(issuance, "_records", records)

    with pytest.raises(Phase13EvaluationError, match="accepted M2 contract"):
        if consumer == "standalone_summary":
            _ = evaluated.summary
        elif consumer == "pairwise_comparison":
            seasonal = _evaluate(grid, _seasonal(grid), labels)
            compare_point_forecasts(evaluated, seasonal)
        else:
            second_grid = _grid(origin=pd.Timestamp("2015-07-17"))
            second_labels = _outcomes(_keys(second_grid).iloc[0:0], [])
            second = _evaluate(second_grid, _raw(second_grid), second_labels)
            pool_point_forecast_evaluations((evaluated, second))


def test_r09_daily_interval_evaluation_rejects_nullable_fit_b_provenance():
    grid = _grid()
    _raw_issuance, _schedule, _fixture, issuance = adapter_fixtures._issue()
    records = issuance.to_frame()
    records["calibration_run_id"] = records["calibration_run_id"].astype("string")
    records.loc[records.index[0], "calibration_run_id"] = pd.NA
    object.__setattr__(issuance, "_records", records)
    labels = _outcomes(_keys(grid).iloc[0:0], [])

    with pytest.raises(
        Phase13EvaluationError,
        match="Daily interval frozen calibration identity mismatch: calibration_run_id",
    ):
        evaluate_lightgbm_daily_intervals(issuance, labels)


def _pool_fixture(origin: pd.Timestamp, values: dict[tuple[int, int], float], label_rows):
    grid = _grid(origin=origin)
    history = []
    for store in grid.store_ids:
        for horizon in range(1, 8):
            source_date = origin + pd.Timedelta(days=horizon - 7)
            history.append(
                (
                    store,
                    source_date,
                    values.get((store, horizon), float(store * 100 + horizon * 10)),
                )
            )
    seasonal = issue_seasonal_naive_forecasts(
        grid,
        _history_inputs(grid, pd.DataFrame(history, columns=["Store", "Date", "Sales"])),
    )
    raw = _raw(grid)
    keys = _keys(grid)
    selected = keys.loc[
        keys.apply(lambda row: (int(row["Store"]), int(row["horizon"])) in label_rows, axis=1)
    ]
    outcomes = _outcomes(
        selected,
        [label_rows[(int(row.Store), int(row.horizon))] for row in selected.itertuples()],
    )
    return (
        _evaluate(grid, raw, outcomes),
        _evaluate(grid, seasonal, outcomes),
    )


def test_r07_two_blocks_pool_rows_and_compare_only_exact_common_population():
    lgb_one, sn_one = _pool_fixture(
        ORIGIN,
        {(1, 1): 20.0},
        {(1, 1): 10.0},
    )
    second_origin = pd.Timestamp("2015-07-17")
    lgb_two, sn_two = _pool_fixture(
        second_origin,
        {(1, 1): 111.0, (1, 2): 217.0, (1, 3): 225.0},
        {(1, 1): 110.0, (1, 2): 220.0, (1, 3): 230.0},
    )
    result = compare_point_forecast_blocks((lgb_one, lgb_two), (sn_one, sn_two))

    assert result["block_1"]["lightgbm_standalone"]["mae"] == 0.0
    assert result["block_2"]["lightgbm_standalone"]["mae"] == pytest.approx(100.0)
    assert result["pooled"]["lightgbm_standalone"]["observed_target_rows"] == 4
    assert result["pooled"]["lightgbm_standalone"]["mae"] == pytest.approx(75.0)
    assert result["pooled"]["lightgbm_standalone"]["mae"] != pytest.approx((0.0 + 100.0) / 2)
    assert result["pooled"]["lightgbm_standalone"]["rmse"] == pytest.approx(np.sqrt(7500.0))
    assert result["pooled"]["lightgbm_standalone"]["wape"] == pytest.approx(300.0 / 570.0)
    assert result["pooled"]["seasonal_naive_standalone"]["mae"] == pytest.approx(4.75)
    assert result["pooled"]["seasonal_naive_standalone"]["rmse"] == pytest.approx(
        np.sqrt(135.0 / 4)
    )
    common = result["pooled"]["common"]
    assert common["matched_comparison_rows"] == 4
    assert common["lightgbm_common_mae"] == pytest.approx(75.0)
    assert common["seasonal_naive_common_mae"] == pytest.approx(4.75)
    assert common["relative_mae_improvement_percent"] == pytest.approx((4.75 - 75.0) / 4.75 * 100)
    assert common["lightgbm_requested_grid_forecast_available_rows"] == 56
    assert common["lightgbm_requested_grid_forecast_availability_denominator_rows"] == 56
    assert common["seasonal_naive_requested_grid_forecast_available_rows"] == 56
    assert common["joint_forecast_available_requested_rows"] == 56
    assert common["joint_forecast_requested_denominator_rows"] == 56
    assert common["joint_forecast_requested_availability_rate"] == 1.0
    assert common["lightgbm_forecast_available_on_observed_outcome_rows"] == 4
    assert common["seasonal_naive_forecast_available_on_observed_outcome_rows"] == 4
    assert common["joint_forecast_available_on_observed_outcome_rows"] == 4
    assert common["joint_observed_outcome_denominator_rows"] == 4
    assert common["joint_forecast_availability_on_observed_outcome_rate"] == 1.0
    assert common["joint_forecast_available_on_observed_sales_rows"] == 4
    assert common["joint_observed_sales_denominator_rows"] == 4
    assert common["joint_forecast_availability_on_observed_sales_rate"] == 1.0
    assert common["common_eligible_observation_count"] == 4
    assert common["common_eligible_observation_denominator_rows"] == 4

    pooled_evaluation = pool_point_forecast_evaluations((lgb_one, lgb_two))
    pooled_summary = pooled_evaluation.summary
    identity_map = pooled_summary["model_identity_by_origin"]
    identity_map["2015-07-03"] = "mutated-public-copy"
    fit_map = pooled_summary["fit_identity_by_origin"]
    fit_map["2015-07-17"] = "mutated-public-copy"
    assert pooled_evaluation.summary["model_identity_by_origin"]["2015-07-03"] != (
        "mutated-public-copy"
    )
    assert pooled_evaluation.summary["fit_identity_by_origin"]["2015-07-17"] != (
        "mutated-public-copy"
    )

    with pytest.raises(Phase13EvaluationError, match="each accepted origin once"):
        pool_point_forecast_evaluations((lgb_one, lgb_one))


def test_r11_pooling_rejects_roster_changes_across_authorized_origins():
    first_origin = _grid()
    second_origin = _grid(store_ids=(3,), origin=pd.Timestamp("2015-07-17"))
    first_labels = _outcomes(_keys(first_origin).iloc[0:0], [])
    second_labels = _outcomes(_keys(second_origin).iloc[0:0], [])
    first = _evaluate(first_origin, _seasonal(first_origin), first_labels)
    second = _evaluate(second_origin, _seasonal(second_origin), second_labels)
    with pytest.raises(Phase13EvaluationError, match="same declared Store roster"):
        pool_point_forecast_evaluations((first, second))


@pytest.mark.parametrize("identity_kind", ["model", "fit"])
def test_r11_pooling_rejects_reused_lightgbm_model_and_fresh_fit_identities(identity_kind):
    first_grid = _grid()
    second_grid = _grid(origin=pd.Timestamp("2015-07-17"))
    first_issuance = _raw(first_grid)
    second_issuance = _raw(second_grid)
    second_records = second_issuance.to_frame()
    metadata = {}
    if identity_kind == "model":
        second_records["model_identity"] = first_issuance.model_identity
        metadata["model_identity"] = first_issuance.model_identity
    else:
        second_records["fit_identity"] = first_issuance.fit_identity
        metadata["fit_identity"] = first_issuance.fit_identity
    reused = replace(
        second_issuance,
        **metadata,
        _records=second_records,
    )
    with pytest.raises(Phase13EvaluationError, match="fit identity does not reconcile"):
        _evaluate(second_grid, reused, _outcomes(_keys(second_grid).iloc[0:0], []))


def test_common_comparison_rejects_inconsistent_released_labels():
    grid = _grid()
    keys = _keys(grid).iloc[[0]]
    lightgbm = _evaluate(grid, _raw(grid), _outcomes(keys, [10.0]))
    changed = _evaluate(grid, _seasonal(grid), _outcomes(keys, [11.0]))
    with pytest.raises(Phase13EvaluationError, match="outcomes disagree"):
        compare_point_forecasts(lightgbm, changed)
