"""Bounded descriptive monitoring over the accepted Phase 7 development forecasts."""

# Embedded standalone HTML has intentionally long markup lines.
# ruff: noqa: E501

from __future__ import annotations

import hashlib
import html
import importlib.metadata
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.forecasting.development_scenario_report import (
    build_development_scenario_evidence,
    load_authorized_phase7_artifacts,
    reconcile_phase7_model_comparison,
)
from rossmann_forecasting.forecasting.model_selection import (
    CANDIDATE_IDS,
    EvidenceReviewRequired,
    validate_candidate_records,
)

REFERENCE_START = pd.Timestamp("2015-05-23")
REFERENCE_END = pd.Timestamp("2015-06-19")
CURRENT_START = pd.Timestamp("2015-06-20")
CURRENT_END = pd.Timestamp("2015-07-03")
DEVELOPMENT_CUTOFF = pd.Timestamp("2015-07-03")
EXPECTED_STORE_COUNT = 1_115
EXPECTED_OBSERVED_ROWS = 46_830
EXPECTED_COMMON_ROWS = 38_553
EXPECTED_REFERENCE_COMMON_ROWS = 25_116
EXPECTED_CURRENT_COMMON_ROWS = 13_437

PERFORMANCE_INCREASE_THRESHOLD = 0.15
PERSISTENCE_DAYS = 3
ROLLING_WINDOW_DAYS = 7
MIN_ROLLING_COMMON_ROWS = 1_000
MIN_ROLLING_STORES = 100
MIN_STORE_PERIOD_ROWS = 10


def _exceeds_degradation_threshold(rolling_mae: float, reference_mae: float) -> bool:
    """Compare decimal representations of metric values at the strict 15% boundary."""

    factor = Decimal("1") + Decimal(str(PERFORMANCE_INCREASE_THRESHOLD))
    return Decimal(str(rolling_mae)) > Decimal(str(reference_mae)) * factor


_LABELS = {
    CANDIDATE_IDS[0]: "Seasonal Naive",
    CANDIDATE_IDS[1]: "Holt-Winters",
    CANDIDATE_IDS[2]: "LightGBM",
}
_KEYS = ["Store", "forecast_origin", "Date"]
_BASE_COLUMNS = [
    "Store",
    "forecast_origin",
    "Date",
    "horizon",
    "validation_window",
    "actual_sales",
    "source_open",
]
_PERIODS = {
    "reference": (REFERENCE_START, REFERENCE_END),
    "current": (CURRENT_START, CURRENT_END),
}
_OUTPUT_NAMES = (
    "monitoring_summary.json",
    "monitoring_performance.csv",
    "monitoring_stores.csv",
    "monitoring_data_quality.csv",
    "monitoring_distributions.csv",
    "monitoring_alerts.csv",
    "model_monitoring_report.html",
)
_CODE_PATHS = (
    "src/rossmann_forecasting/forecasting/development_monitoring.py",
    "scripts/generate_monitoring_artifacts.py",
    "notebooks/03_model_monitoring_evidently.ipynb",
    "scripts/build_hf_space_app.py",
    "tests/test_development_monitoring.py",
)


@dataclass(frozen=True)
class DevelopmentMonitoringEvidence:
    """Validated data products for one development-only replay."""

    population: pd.DataFrame
    performance: pd.DataFrame
    stores: pd.DataFrame
    data_quality: pd.DataFrame
    distributions: pd.DataFrame
    alerts: pd.DataFrame
    summary: dict[str, Any]


def _period_name(value: pd.Timestamp) -> str:
    if REFERENCE_START <= value <= REFERENCE_END:
        return "reference"
    if CURRENT_START <= value <= CURRENT_END:
        return "current"
    raise EvidenceReviewRequired(
        f"Monitoring target date is outside the approved windows: {value}."
    )


def _build_population(records_by_candidate: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Align the accepted candidate rows and enforce the complete approved Store-date grid."""

    try:
        normalized = validate_candidate_records(records_by_candidate)
    except EvidenceReviewRequired as exc:
        raise EvidenceReviewRequired(
            f"Input integrity investigation alert; monitoring stopped: {exc}"
        ) from exc
    first = normalized[CANDIDATE_IDS[0]]
    population = first.loc[:, _BASE_COLUMNS].copy(deep=True)
    for candidate_id in CANDIDATE_IDS:
        candidate = normalized[candidate_id]
        forecast = candidate.loc[
            :,
            _KEYS
            + [
                "raw_model_forecast",
                "forecast_available",
                "forecast_unavailable_reason",
            ],
        ].rename(
            columns={
                "raw_model_forecast": f"{candidate_id}_forecast",
                "forecast_available": f"{candidate_id}_available",
                "forecast_unavailable_reason": f"{candidate_id}_unavailable_reason",
            }
        )
        population = population.merge(forecast, on=_KEYS, how="left", validate="one_to_one")

    population = population.sort_values(["Date", "Store"], kind="mergesort").reset_index(drop=True)
    population["Date"] = pd.to_datetime(population["Date"]).dt.normalize()
    population["forecast_origin"] = pd.to_datetime(population["forecast_origin"]).dt.normalize()
    expected_dates = pd.date_range(REFERENCE_START, CURRENT_END, freq="D")
    actual_dates = pd.DatetimeIndex(population["Date"].unique()).sort_values()
    if not actual_dates.equals(expected_dates):
        raise EvidenceReviewRequired(
            "Input integrity investigation alert; forecasts do not cover the exact "
            "2015-05-23 through 2015-07-03 date grid."
        )
    if population.duplicated(["Store", "Date"]).any():
        raise EvidenceReviewRequired(
            "Input integrity investigation alert; duplicate Store-date keys were found."
        )

    stores = sorted(int(value) for value in population["Store"].unique())
    expected_keys = {(store, day) for store in stores for day in expected_dates}
    actual_keys = set(
        zip(
            population["Store"].astype(int),
            population["Date"],
            strict=True,
        )
    )
    if actual_keys != expected_keys:
        missing = len(expected_keys - actual_keys)
        extra = len(actual_keys - expected_keys)
        raise EvidenceReviewRequired(
            "Input integrity investigation alert; the complete Store-date grid is not preserved "
            f"(missing={missing}, extra={extra})."
        )

    if population["Date"].gt(DEVELOPMENT_CUTOFF).any():
        raise EvidenceReviewRequired(
            "Input integrity investigation alert; a target occurs after 2015-07-03."
        )
    population["period"] = population["Date"].map(_period_name)
    label_eligible = population["source_open"].eq(1) & population["actual_sales"].notna()
    available_columns = [f"{candidate}_available" for candidate in CANDIDATE_IDS]
    population["common_forecast_available"] = population[available_columns].all(axis=1)
    population["common_eligible"] = label_eligible & population["common_forecast_available"]
    population["open_label_eligible"] = label_eligible
    population["iso_weekday"] = population["Date"].dt.isocalendar().day.astype("int8")
    return population


def _metric_summary(actual_values: np.ndarray, forecast_values: np.ndarray) -> dict[str, Any]:
    actual = np.asarray(actual_values, dtype=np.float64)
    forecast = np.asarray(forecast_values, dtype=np.float64)
    if len(actual) != len(forecast):
        raise EvidenceReviewRequired("Metric actual and forecast arrays are not aligned.")
    if not len(actual):
        return {
            "eligible_rows": 0,
            "mae": None,
            "rmse": None,
            "mape": None,
            "mape_rows": 0,
            "zero_actual_rows_excluded_from_mape": 0,
            "wape": None,
            "wape_actual_denominator": 0.0,
            "bias_actual_minus_forecast": None,
            "sum_absolute_error": None,
            "sum_squared_error": None,
            "sum_signed_error_actual_minus_forecast": None,
            "underforecast_count": 0,
            "overforecast_count": 0,
            "exact_match_count": 0,
            "metrics_unavailable_reason": "No three-way common eligible observations.",
            "mape_unavailable_reason": "No three-way common eligible observations.",
            "wape_unavailable_reason": "No three-way common eligible observations.",
        }

    error = actual - forecast
    absolute_error = np.abs(error)
    positive_actual = actual > 0
    absolute_sum = float(absolute_error.sum())
    squared_sum = float(np.square(error).sum())
    signed_sum = math.fsum(float(value) for value in error)
    mape_rows = int(positive_actual.sum())
    wape_denominator = float(actual.sum())
    return {
        "eligible_rows": len(actual),
        "mae": float(absolute_error.mean()),
        "rmse": float(np.sqrt(np.square(error).mean())),
        "mape": (
            float((absolute_error[positive_actual] / actual[positive_actual]).mean() * 100.0)
            if mape_rows
            else None
        ),
        "mape_rows": mape_rows,
        "zero_actual_rows_excluded_from_mape": int((actual == 0).sum()),
        "wape": absolute_sum / wape_denominator if wape_denominator > 0 else None,
        "wape_actual_denominator": wape_denominator,
        "bias_actual_minus_forecast": signed_sum / len(actual),
        "sum_absolute_error": absolute_sum,
        "sum_squared_error": squared_sum,
        "sum_signed_error_actual_minus_forecast": signed_sum,
        "underforecast_count": int((error > 0).sum()),
        "overforecast_count": int((error < 0).sum()),
        "exact_match_count": int((error == 0).sum()),
        "metrics_unavailable_reason": None,
        "mape_unavailable_reason": None if mape_rows else "No positive actual Sales values.",
        "wape_unavailable_reason": (
            None if wape_denominator > 0 else "Sum of actual Sales is zero."
        ),
    }


def _performance_row(
    frame: pd.DataFrame,
    *,
    candidate_id: str,
    metric_scope: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    reference_mae: float | None = None,
) -> dict[str, Any]:
    common = frame["common_eligible"].to_numpy(dtype=bool)
    actual = frame.loc[common, "actual_sales"].to_numpy(dtype=np.float64)
    forecast = frame.loc[common, f"{candidate_id}_forecast"].to_numpy(dtype=np.float64)
    metrics = _metric_summary(actual, forecast)
    open_labels = frame["open_label_eligible"].to_numpy(dtype=bool)
    available = frame[f"{candidate_id}_available"].to_numpy(dtype=bool)
    output: dict[str, Any] = {
        "metric_scope": metric_scope,
        "window_start_date": start.date().isoformat(),
        "window_end_date": end.date().isoformat(),
        "candidate_id": candidate_id,
        "candidate_label": _LABELS[candidate_id],
        "comparison_population": "three_way_common_observed_Open_1",
        "target_rows": len(frame),
        "forecast_available_rows": int(available.sum()),
        "forecast_availability_denominator_rows": len(frame),
        "open_label_rows": int(open_labels.sum()),
        "open_label_forecast_available_rows": int((open_labels & available).sum()),
        "open_label_forecast_availability_denominator_rows": int(open_labels.sum()),
        **metrics,
        "reference_period_mae": reference_mae,
        "mae_change_from_reference_pct": (
            100.0 * (float(metrics["mae"]) - reference_mae) / reference_mae
            if reference_mae is not None and reference_mae > 0 and metrics["mae"] is not None
            else None
        ),
    }
    return output


def _performance_table(population: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    reference = population.loc[population["period"].eq("reference")]
    current = population.loc[population["period"].eq("current")]
    reference_mae: dict[str, float | None] = {}
    for candidate_id in CANDIDATE_IDS:
        row = _performance_row(
            reference,
            candidate_id=candidate_id,
            metric_scope="period",
            start=REFERENCE_START,
            end=REFERENCE_END,
        )
        reference_mae[candidate_id] = row["mae"]
        row["period"] = "reference"
        rows.append(row)
        current_row = _performance_row(
            current,
            candidate_id=candidate_id,
            metric_scope="period",
            start=CURRENT_START,
            end=CURRENT_END,
            reference_mae=reference_mae[candidate_id],
        )
        current_row["period"] = "current"
        rows.append(current_row)

    for _, day_frame in population.groupby("Date", sort=True):
        day = pd.Timestamp(day_frame["Date"].iloc[0])
        for candidate_id in CANDIDATE_IDS:
            row = _performance_row(
                day_frame,
                candidate_id=candidate_id,
                metric_scope="daily",
                start=day,
                end=day,
                reference_mae=reference_mae[candidate_id]
                if _period_name(day) == "current"
                else None,
            )
            row["period"] = _period_name(day)
            rows.append(row)

    for period, (period_start, period_end) in _PERIODS.items():
        period_frame = population.loc[population["period"].eq(period)]
        dates = pd.date_range(period_start, period_end, freq="D")
        for end_index in range(ROLLING_WINDOW_DAYS - 1, len(dates)):
            end = dates[end_index]
            start = dates[end_index - ROLLING_WINDOW_DAYS + 1]
            window = period_frame.loc[period_frame["Date"].between(start, end)]
            if window["Date"].nunique() != ROLLING_WINDOW_DAYS:
                raise EvidenceReviewRequired(
                    "A rolling monitoring window is missing a calendar day."
                )
            for candidate_id in CANDIDATE_IDS:
                row = _performance_row(
                    window,
                    candidate_id=candidate_id,
                    metric_scope="rolling_7_calendar_day",
                    start=start,
                    end=end,
                    reference_mae=reference_mae[candidate_id] if period == "current" else None,
                )
                row["period"] = period
                rows.append(row)
    return pd.DataFrame(rows)


def _data_quality_table(population: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for period in ("reference", "current", "all"):
        frame = population if period == "all" else population.loc[population["period"].eq(period)]
        denominator = len(frame)
        open_known = frame["source_open"].notna()
        open_labels = frame["source_open"].eq(1) & frame["actual_sales"].notna()
        closed_labels = frame["source_open"].eq(0) & frame["actual_sales"].notna()
        zero_sales = frame["actual_sales"].eq(0)
        counts = [
            ("requested_store_date_rows", denominator, denominator, "validated"),
            (
                "observed_store_date_rows",
                frame[["Store", "Date"]].drop_duplicates().shape[0],
                denominator,
                "validated",
            ),
            ("missing_store_date_keys", 0, denominator, "validated"),
            (
                "duplicate_store_date_keys",
                int(frame.duplicated(["Store", "Date"]).sum()),
                denominator,
                "validated",
            ),
            ("store_count", frame["Store"].nunique(), None, "observed"),
            ("calendar_date_count", frame["Date"].nunique(), None, "observed"),
            (
                "missing_sales_rows",
                int(frame["actual_sales"].isna().sum()),
                denominator,
                "reported_source_missingness",
            ),
            ("invalid_sales_rows", 0, denominator, "passed_fail_closed_validation"),
            (
                "missing_open_rows",
                int(frame["source_open"].isna().sum()),
                denominator,
                "reported_source_missingness",
            ),
            ("invalid_open_rows", 0, denominator, "passed_fail_closed_validation"),
            ("open_observed_label_rows", int(open_labels.sum()), denominator, "observed"),
            ("closed_observed_label_rows", int(closed_labels.sum()), denominator, "observed"),
            (
                "unknown_open_rows",
                int((~open_known).sum()),
                denominator,
                "reported_source_missingness",
            ),
            ("zero_actual_rows", int(zero_sales.sum()), denominator, "observed_zero_not_missing"),
            (
                "open_zero_actual_rows",
                int((frame["source_open"].eq(1) & zero_sales).sum()),
                denominator,
                "eligible_for_mae_rmse",
            ),
            (
                "closed_positive_sales_rows",
                int((frame["source_open"].eq(0) & frame["actual_sales"].gt(0)).sum()),
                denominator,
                "reported_without_repair",
            ),
        ]
        for metric, value, metric_denominator, status in counts:
            rows.append(
                {
                    "period": period,
                    "diagnostic": metric,
                    "candidate_id": None,
                    "value": value,
                    "denominator": metric_denominator,
                    "rate": value / metric_denominator if metric_denominator else None,
                    "status": status,
                }
            )
        for candidate_id in CANDIDATE_IDS:
            available = frame[f"{candidate_id}_available"].to_numpy(dtype=bool)
            label_mask = open_labels.to_numpy(dtype=bool)
            candidate_values = [
                ("forecast_available_rows", int(available.sum()), denominator),
                ("forecast_unavailable_rows", int((~available).sum()), denominator),
                (
                    "open_label_forecast_available_rows",
                    int((available & label_mask).sum()),
                    int(label_mask.sum()),
                ),
                (
                    "common_eligible_rows",
                    int((frame["common_eligible"]).sum()),
                    int(label_mask.sum()),
                ),
            ]
            for metric, value, metric_denominator in candidate_values:
                rows.append(
                    {
                        "period": period,
                        "diagnostic": metric,
                        "candidate_id": candidate_id,
                        "value": value,
                        "denominator": metric_denominator,
                        "rate": value / metric_denominator if metric_denominator else None,
                        "status": "observed_availability",
                    }
                )
    return pd.DataFrame(rows)


def _ks_distance(left: np.ndarray, right: np.ndarray) -> float | None:
    """Return the two-sample Kolmogorov-Smirnov D statistic, without a p-value."""

    if not len(left) or not len(right):
        return None
    left_sorted = np.sort(np.asarray(left, dtype=np.float64))
    right_sorted = np.sort(np.asarray(right, dtype=np.float64))
    values = np.sort(np.concatenate((left_sorted, right_sorted)))
    left_cdf = np.searchsorted(left_sorted, values, side="right") / len(left_sorted)
    right_cdf = np.searchsorted(right_sorted, values, side="right") / len(right_sorted)
    return float(np.max(np.abs(left_cdf - right_cdf)))


def _distribution_stats(values: pd.Series, denominator: int) -> dict[str, Any]:
    numeric = pd.to_numeric(values, errors="coerce")
    finite = numeric.dropna().to_numpy(dtype=np.float64)
    finite = finite[np.isfinite(finite)]
    if not len(finite):
        return {
            "n": 0,
            "missing_rows": denominator,
            "mean": None,
            "median": None,
            "q25": None,
            "q75": None,
            "q90": None,
            "q95": None,
            "minimum": None,
            "maximum": None,
        }
    quantiles = np.quantile(finite, [0.25, 0.5, 0.75, 0.9, 0.95])
    return {
        "n": len(finite),
        "missing_rows": max(0, denominator - len(finite)),
        "mean": float(finite.mean()),
        "median": float(quantiles[1]),
        "q25": float(quantiles[0]),
        "q75": float(quantiles[2]),
        "q90": float(quantiles[3]),
        "q95": float(quantiles[4]),
        "minimum": float(finite.min()),
        "maximum": float(finite.max()),
    }


def _distribution_table(population: pd.DataFrame) -> pd.DataFrame:
    columns: list[tuple[str, str, pd.Series]] = [
        ("observed_sales", "all observed Sales labels", population["actual_sales"]),
        ("source_open", "source Open proportion", population["source_open"]),
        ("horizon", "forecast horizon", population["horizon"]),
        ("weekday_iso", "ISO weekday", population["iso_weekday"]),
    ]
    for candidate_id in CANDIDATE_IDS:
        columns.extend(
            [
                (
                    f"forecast_{candidate_id}",
                    f"{_LABELS[candidate_id]} precomputed forecast",
                    population[f"{candidate_id}_forecast"],
                ),
                (
                    f"availability_{candidate_id}",
                    f"{_LABELS[candidate_id]} forecast availability",
                    population[f"{candidate_id}_available"].astype("float64"),
                ),
                (
                    f"error_{candidate_id}",
                    f"{_LABELS[candidate_id]} actual-minus-forecast error on common rows",
                    (population["actual_sales"] - population[f"{candidate_id}_forecast"]).where(
                        population["common_eligible"]
                    ),
                ),
            ]
        )

    rows: list[dict[str, Any]] = []
    for field, label, series in columns:
        by_period: dict[str, tuple[pd.Series, dict[str, Any]]] = {}
        for period in ("reference", "current"):
            mask = population["period"].eq(period)
            values = series.loc[mask]
            stats = _distribution_stats(values, int(mask.sum()))
            by_period[period] = (values, stats)
        reference_values, reference_stats = by_period["reference"]
        current_values, current_stats = by_period["current"]
        reference_array = (
            pd.to_numeric(reference_values, errors="coerce").dropna().to_numpy(dtype=np.float64)
        )
        current_array = (
            pd.to_numeric(current_values, errors="coerce").dropna().to_numpy(dtype=np.float64)
        )
        reference_array = reference_array[np.isfinite(reference_array)]
        current_array = current_array[np.isfinite(current_array)]
        row: dict[str, Any] = {
            "field": field,
            "label": label,
            "reference_target_rows": int(population["period"].eq("reference").sum()),
            "current_target_rows": int(population["period"].eq("current").sum()),
            "ks_two_sample_d": _ks_distance(reference_array, current_array),
            "ks_p_value": None,
            "status": "descriptive_distribution_comparison",
            "unavailable_reason": None,
        }
        for period, stats in (("reference", reference_stats), ("current", current_stats)):
            row.update({f"{period}_{key}": value for key, value in stats.items()})
        rows.append(row)

    rows.append(
        {
            "field": "origin_safe_predictor_features",
            "label": "actual input-feature drift",
            "reference_target_rows": int(population["period"].eq("reference").sum()),
            "current_target_rows": int(population["period"].eq("current").sum()),
            "ks_two_sample_d": None,
            "ks_p_value": None,
            "status": "unavailable",
            "unavailable_reason": (
                "The exact nine-file Phase 7 input contract contains no origin-safe predictor "
                "value artifact. Feature-level drift cannot be assessed."
            ),
        }
    )
    return pd.DataFrame(rows)


def _evaluate_human_review_policy(
    population: pd.DataFrame,
    *,
    reference_mae: float | None,
    minimum_common_rows: int = MIN_ROLLING_COMMON_ROWS,
    minimum_stores: int = MIN_ROLLING_STORES,
) -> pd.DataFrame:
    """Replay current outcomes one calendar date at a time without future rows."""

    rows: list[dict[str, Any]] = []
    degraded_streak = 0
    for evaluated_date in pd.date_range(CURRENT_START, CURRENT_END, freq="D"):
        window_start = evaluated_date - pd.Timedelta(days=ROLLING_WINDOW_DAYS - 1)
        if window_start < CURRENT_START:
            degraded_streak = 0
            rows.append(
                {
                    "alert_type": "illustrative_performance_review",
                    "evaluation_date": evaluated_date.date().isoformat(),
                    "window_start_date": window_start.date().isoformat(),
                    "window_end_date": evaluated_date.date().isoformat(),
                    "status": "unavailable",
                    "valid_window": False,
                    "common_eligible_rows": 0,
                    "distinct_stores": 0,
                    "reference_mae": reference_mae,
                    "rolling_7d_mae": None,
                    "change_from_reference_pct": None,
                    "degraded": None,
                    "consecutive_degraded_dates": 0,
                    "threshold_pct": PERFORMANCE_INCREASE_THRESHOLD * 100.0,
                    "required_consecutive_dates": PERSISTENCE_DAYS,
                    "reason": "A complete seven-calendar-day window within the current period is not yet available.",
                }
            )
            continue

        # Restrict each batch explicitly to outcomes available through the report date.
        available_through_date = population.loc[
            population["Date"].between(window_start, evaluated_date)
            & population["Date"].le(evaluated_date)
            & population["period"].eq("current")
        ]
        if available_through_date["Date"].nunique() != ROLLING_WINDOW_DAYS:
            degraded_streak = 0
            status = "unavailable"
            reason = "The rolling batch does not contain all seven calendar dates."
            rolling_mae = None
            common_count = 0
            store_count = 0
            change_pct = None
            degraded = None
        else:
            common = available_through_date["common_eligible"].to_numpy(dtype=bool)
            common_count = int(common.sum())
            store_count = int(available_through_date.loc[common, "Store"].nunique())
            actual = available_through_date.loc[common, "actual_sales"].to_numpy(dtype=np.float64)
            forecast = available_through_date.loc[common, f"{CANDIDATE_IDS[2]}_forecast"].to_numpy(
                dtype=np.float64
            )
            rolling_mae = float(np.abs(actual - forecast).mean()) if common_count else None
            enough_support = common_count >= minimum_common_rows and store_count >= minimum_stores
            if reference_mae is None or reference_mae <= 0:
                enough_support = False
                reason = "The fixed pooled reference MAE is unavailable or zero."
            elif not enough_support:
                reason = (
                    "Insufficient common support: require at least "
                    f"{minimum_common_rows} rows and {minimum_stores} distinct Stores."
                )
            else:
                reason = "Supported complete current-period seven-calendar-day window."

            if not enough_support:
                degraded_streak = 0
                status = "unavailable"
                change_pct = None
                degraded = None
            else:
                change_pct = 100.0 * (float(rolling_mae) - reference_mae) / reference_mae
                degraded = _exceeds_degradation_threshold(float(rolling_mae), reference_mae)
                if degraded:
                    degraded_streak += 1
                    status = (
                        "human_review_required"
                        if degraded_streak >= PERSISTENCE_DAYS
                        else "degraded_persistence_pending"
                    )
                    reason = (
                        "Trailing MAE exceeds 115% of the fixed reference baseline; "
                        f"valid degraded-date streak is {degraded_streak}."
                    )
                else:
                    degraded_streak = 0
                    status = "not_triggered"
                    reason = "Supported rolling MAE does not exceed the 15% threshold."

        rows.append(
            {
                "alert_type": "illustrative_performance_review",
                "evaluation_date": evaluated_date.date().isoformat(),
                "window_start_date": window_start.date().isoformat(),
                "window_end_date": evaluated_date.date().isoformat(),
                "status": status,
                "valid_window": status != "unavailable",
                "common_eligible_rows": common_count,
                "distinct_stores": store_count,
                "reference_mae": reference_mae,
                "rolling_7d_mae": rolling_mae,
                "change_from_reference_pct": change_pct,
                "degraded": degraded,
                "consecutive_degraded_dates": degraded_streak,
                "threshold_pct": PERFORMANCE_INCREASE_THRESHOLD * 100.0,
                "required_consecutive_dates": PERSISTENCE_DAYS,
                "reason": reason,
            }
        )
    return pd.DataFrame(rows)


def _quality_alerts(population: pd.DataFrame) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for evaluated_date, frame in population.groupby("Date", sort=True):
        date_text = pd.Timestamp(evaluated_date).date().isoformat()
        missing_sales = int(frame["actual_sales"].isna().sum())
        missing_open = int(frame["source_open"].isna().sum())
        closed_positive = int((frame["source_open"].eq(0) & frame["actual_sales"].gt(0)).sum())
        for alert_type, value, reason in (
            (
                "source_missing_sales",
                missing_sales,
                "Source Sales label is missing for requested Store-date rows.",
            ),
            (
                "source_missing_open",
                missing_open,
                "Source Open label is missing for requested Store-date rows.",
            ),
            (
                "closed_positive_sales",
                closed_positive,
                "Open=0 with positive Sales is retained and flagged for investigation.",
            ),
        ):
            if value:
                rows.append(
                    {
                        "alert_type": alert_type,
                        "evaluation_date": date_text,
                        "candidate_id": None,
                        "status": "investigate",
                        "value": value,
                        "denominator": len(frame),
                        "reason": reason,
                    }
                )
        label = frame["source_open"].eq(1) & frame["actual_sales"].notna()
        for candidate_id in CANDIDATE_IDS:
            available = frame[f"{candidate_id}_available"]
            unavailable_open = int((label & ~available).sum())
            if unavailable_open:
                rows.append(
                    {
                        "alert_type": "forecast_availability_gap",
                        "evaluation_date": date_text,
                        "candidate_id": candidate_id,
                        "status": "investigate",
                        "value": unavailable_open,
                        "denominator": int(label.sum()),
                        "reason": (
                            "Precomputed forecast unavailable on observed Open=1 labels; "
                            "availability is not excluded from the diagnostic."
                        ),
                    }
                )
    return rows


def _store_table(population: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for store, store_frame in population.groupby("Store", sort=True):
        periods = {name: store_frame.loc[store_frame["period"].eq(name)] for name in _PERIODS}
        for candidate_id in CANDIDATE_IDS:
            period_stats: dict[str, dict[str, Any]] = {}
            availability_gap = False
            for period, frame in periods.items():
                label = frame["open_label_eligible"].to_numpy(dtype=bool)
                available = frame[f"{candidate_id}_available"].to_numpy(dtype=bool)
                common = frame["common_eligible"].to_numpy(dtype=bool)
                actual = frame.loc[common, "actual_sales"].to_numpy(dtype=np.float64)
                forecast = frame.loc[common, f"{candidate_id}_forecast"].to_numpy(dtype=np.float64)
                metrics = _metric_summary(actual, forecast)
                available_count = int(available.sum())
                open_available = int((label & available).sum())
                open_count = int(label.sum())
                availability_gap = availability_gap or open_available < open_count
                period_stats[period] = {
                    "target_rows": len(frame),
                    "open_label_rows": open_count,
                    "forecast_available_rows": available_count,
                    "open_label_forecast_available_rows": open_available,
                    "open_label_forecast_availability": (
                        open_available / open_count if open_count else None
                    ),
                    "common_eligible_rows": int(common.sum()),
                    **metrics,
                }
            reference_mae = period_stats["reference"]["mae"]
            current_mae = period_stats["current"]["mae"]
            mae_change = (
                float(current_mae) - float(reference_mae)
                if current_mae is not None and reference_mae is not None
                else None
            )
            mae_change_pct = (
                100.0 * mae_change / float(reference_mae)
                if mae_change is not None and float(reference_mae) > 0
                else None
            )
            sufficient = (
                period_stats["reference"]["common_eligible_rows"] >= MIN_STORE_PERIOD_ROWS
                and period_stats["current"]["common_eligible_rows"] >= MIN_STORE_PERIOD_ROWS
            )
            performance_review = (
                candidate_id == CANDIDATE_IDS[2]
                and sufficient
                and mae_change_pct is not None
                and mae_change_pct > PERFORMANCE_INCREASE_THRESHOLD * 100.0
            )
            review_reasons = []
            if availability_gap:
                review_reasons.append("forecast_availability_gap")
            if performance_review:
                review_reasons.append("lightgbm_store_mae_increase_over_15pct")
            rows.append(
                {
                    "Store": int(store),
                    "candidate_id": candidate_id,
                    "candidate_label": _LABELS[candidate_id],
                    **{
                        f"reference_{key}": value
                        for key, value in period_stats["reference"].items()
                    },
                    **{f"current_{key}": value for key, value in period_stats["current"].items()},
                    "mae_change_current_minus_reference": mae_change,
                    "mae_change_pct": mae_change_pct,
                    "store_support_rule": (
                        f"at least {MIN_STORE_PERIOD_ROWS} common eligible rows in each period"
                    ),
                    "store_support_sufficient": sufficient,
                    "investigation_candidate": bool(review_reasons),
                    "investigation_reasons": ";".join(review_reasons),
                }
            )
    return pd.DataFrame(rows)


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if value is None:
        return None
    if not isinstance(value, (str, bytes)) and pd.isna(value):
        return None
    return value


def _period_metric_lookup(performance: pd.DataFrame) -> dict[str, dict[str, dict[str, Any]]]:
    result: dict[str, dict[str, dict[str, Any]]] = {}
    selected = performance.loc[performance["metric_scope"].eq("period")]
    for period, period_frame in selected.groupby("period", sort=True):
        result[str(period)] = {
            str(row["candidate_id"]): _json_safe(row)
            for row in period_frame.to_dict(orient="records")
        }
    return result


def _summary(
    population: pd.DataFrame,
    performance: pd.DataFrame,
    stores: pd.DataFrame,
    data_quality: pd.DataFrame,
    distributions: pd.DataFrame,
    policy: pd.DataFrame,
    *,
    provenance: dict[str, Any],
    source_hashes: dict[str, str],
    phase7_reconciliation: dict[str, Any],
) -> dict[str, Any]:
    current_rows = policy.to_dict(orient="records")
    valid_dates = [row["evaluation_date"] for row in current_rows if row["valid_window"]]
    escalations = [
        row["evaluation_date"] for row in current_rows if row["status"] == "human_review_required"
    ]
    latest = current_rows[-1] if current_rows else {}
    quality_counts = {
        str(row["diagnostic"]): int(row["value"])
        for row in data_quality.loc[data_quality["period"].eq("all")].to_dict(orient="records")
        if pd.isna(row["candidate_id"])
    }
    distribution_unavailable = distributions.loc[distributions["status"].eq("unavailable")]
    summary = {
        "schema_version": "development_replay_monitoring_summary_v1",
        "scope": {
            "type": "bounded_historical_development_replay",
            "reference_period": {
                "start": REFERENCE_START.date().isoformat(),
                "end": REFERENCE_END.date().isoformat(),
                "origins": ["2015-05-22", "2015-06-05"],
            },
            "current_period": {
                "start": CURRENT_START.date().isoformat(),
                "end": CURRENT_END.date().isoformat(),
                "origin": "2015-06-19",
            },
            "maximum_target_date": DEVELOPMENT_CUTOFF.date().isoformat(),
            "candidate_order": list(CANDIDATE_IDS),
            "monitored_candidate": CANDIDATE_IDS[2],
            "contextual_candidates": list(CANDIDATE_IDS[:2]),
            "forecast_generation_or_fitting_during_replay": False,
            "production_monitoring": False,
        },
        "population": {
            "observed_store_date_rows": int(len(population)),
            "store_count": int(population["Store"].nunique()),
            "calendar_date_count": int(population["Date"].nunique()),
            "common_eligible_rows": int(population["common_eligible"].sum()),
            "reference_common_eligible_rows": int(
                (population["period"].eq("reference") & population["common_eligible"]).sum()
            ),
            "current_common_eligible_rows": int(
                (population["period"].eq("current") & population["common_eligible"]).sum()
            ),
        },
        "period_metrics": _period_metric_lookup(performance),
        "rolling_metrics": [
            _json_safe(row)
            for row in performance.loc[
                performance["metric_scope"].eq("rolling_7_calendar_day")
                & performance["period"].eq("current")
            ].to_dict(orient="records")
        ],
        "data_quality": quality_counts,
        "human_review_policy": {
            "status": (
                "human_review_escalated"
                if escalations
                else "degradation_persistence_pending_human_review_not_escalated"
                if latest.get("status") == "degraded_persistence_pending"
                else "not_triggered_in_supported_replay"
                if valid_dates
                else "unavailable"
            ),
            "first_escalation_date": escalations[0] if escalations else None,
            "evaluated_dates": [row["evaluation_date"] for row in current_rows],
            "valid_evaluated_dates": valid_dates,
            "threshold": {
                "comparison": "trailing 7-calendar-day LightGBM MAE > 1.15 × fixed pooled reference MAE",
                "increase_fraction": PERFORMANCE_INCREASE_THRESHOLD,
                "required_consecutive_valid_degraded_calendar_dates": PERSISTENCE_DAYS,
            },
            "support_rule": {
                "complete_calendar_window_days": ROLLING_WINDOW_DAYS,
                "minimum_three_way_common_eligible_rows": MIN_ROLLING_COMMON_ROWS,
                "minimum_distinct_stores": MIN_ROLLING_STORES,
                "population": "observed Open=1 and Sales; all three forecasts available",
            },
            "fixed_reference_lightgbm_mae": _period_metric_lookup(performance)
            .get("reference", {})
            .get(CANDIDATE_IDS[2], {})
            .get("mae"),
            "latest_valid_or_unavailable_reason": latest.get("reason"),
            "latest_consecutive_degraded_dates": latest.get("consecutive_degraded_dates", 0),
            "automatic_retraining_authorized": False,
            "threshold_validation_claim": "illustrative course demonstration rule; not statistically validated",
        },
        "distribution_monitoring": {
            "feature_level_drift_status": "unavailable",
            "feature_level_drift_reason": (
                "No origin-safe predictor values are present in the accepted nine-file input contract."
            ),
            "distance_diagnostic": "two-sample Kolmogorov-Smirnov D statistic; no p-value",
            "unavailable_diagnostics": [
                {
                    "field": row["field"],
                    "reason": row["unavailable_reason"],
                }
                for row in distribution_unavailable.to_dict(orient="records")
            ],
            "limitations": [
                "Stores and outcomes on shared dates are dependent.",
                "Reference and current periods are different calendar windows; seasonality and weekday composition can differ.",
                "Distribution distances are descriptive and do not establish causal change or statistical significance.",
            ],
        },
        "store_monitoring": {
            "rows": int(len(stores)),
            "investigation_candidates": int(stores["investigation_candidate"].sum()),
            "performance_flag_rule": (
                f"LightGBM current Store MAE > 1.15 × reference Store MAE with at least "
                f"{MIN_STORE_PERIOD_ROWS} common eligible rows in each period."
            ),
            "interpretation": "Descriptive screening candidates require human review; not individual concept-drift claims.",
        },
        "phase7_reconciliation": phase7_reconciliation,
        "input_contract": {
            "loader": "load_authorized_phase7_artifacts",
            "input_file_count": len(source_hashes),
            "source_file_sha256": source_hashes,
            "source_artifacts": provenance,
        },
    }
    return _json_safe(summary)


def build_development_monitoring_evidence(
    records_by_candidate: dict[str, pd.DataFrame],
) -> DevelopmentMonitoringEvidence:
    """Build validated descriptive monitoring evidence from already issued forecasts."""

    population = _build_population(records_by_candidate)
    performance = _performance_table(population)
    stores = _store_table(population)
    data_quality = _data_quality_table(population)
    distributions = _distribution_table(population)
    reference_mae = _period_metric_lookup(performance)["reference"][CANDIDATE_IDS[2]]["mae"]
    policy = _evaluate_human_review_policy(population, reference_mae=reference_mae)
    alerts = pd.concat(
        [
            pd.DataFrame(_quality_alerts(population)),
            policy,
        ],
        ignore_index=True,
        sort=False,
    )
    summary = _summary(
        population,
        performance,
        stores,
        data_quality,
        distributions,
        policy,
        provenance={},
        source_hashes={},
        phase7_reconciliation={"status": "not_run_by_in_memory_builder"},
    )
    return DevelopmentMonitoringEvidence(
        population=population,
        performance=performance,
        stores=stores,
        data_quality=data_quality,
        distributions=distributions,
        alerts=alerts,
        summary=summary,
    )


def _svg_chart(
    rows: pd.DataFrame,
    *,
    series: list[tuple[str, str, str]],
    title: str,
    monitored_reference_mae: float | None,
    width: int = 900,
    height: int = 300,
) -> str:
    chart = rows.loc[rows["mae"].notna()].copy()
    if chart.empty:
        return f'<p class="empty">{html.escape(title)}: no eligible metric values.</p>'
    dates = sorted(chart["window_end_date"].unique())
    values = pd.to_numeric(chart["mae"], errors="coerce").dropna().to_numpy(dtype=float)
    if not len(values):
        return f'<p class="empty">{html.escape(title)}: no eligible metric values.</p>'
    baseline = (
        float(monitored_reference_mae)
        if monitored_reference_mae is not None
        and math.isfinite(float(monitored_reference_mae))
        and float(monitored_reference_mae) > 0
        else None
    )
    scale_values = (
        np.concatenate((values, [baseline, baseline * (1.0 + PERFORMANCE_INCREASE_THRESHOLD)]))
        if baseline is not None
        else values
    )
    x_left, x_right, y_top, y_bottom = 58, width - 20, 34, height - 45
    minimum, maximum = float(scale_values.min()), float(scale_values.max())
    spread = maximum - minimum
    if spread == 0:
        spread = max(abs(maximum) * 0.1, 1.0)
    y_min = max(0.0, minimum - spread * 0.15)
    y_max = maximum + spread * 0.15
    if y_max == y_min:
        y_max = y_min + 1.0

    def x_value(day: str) -> float:
        index = dates.index(day)
        return x_left + (x_right - x_left) * index / max(len(dates) - 1, 1)

    def y_value(value: float) -> float:
        return y_bottom - (y_bottom - y_top) * (value - y_min) / (y_max - y_min)

    bits = [
        f'<section class="chart"><h3>{html.escape(title)}</h3>',
        f'<svg role="img" aria-label="{html.escape(title)}" viewBox="0 0 {width} {height}">',
        f'<line x1="{x_left}" y1="{y_bottom}" x2="{x_right}" y2="{y_bottom}" class="axis"/>',
        f'<line x1="{x_left}" y1="{y_top}" x2="{x_left}" y2="{y_bottom}" class="axis"/>',
        f'<text x="4" y="{y_top + 4}" class="tick">{y_max:,.0f}</text>',
        f'<text x="4" y="{y_bottom}" class="tick">{y_min:,.0f}</text>',
    ]
    if baseline is None:
        bits.append(
            f'<text x="{x_left + 6}" y="{y_top + 16}" class="tick">'
            "Fixed LightGBM reference unavailable; threshold not shown</text>"
        )
    legend_count = len(series) + (2 if baseline is not None else 0)
    legend_step = (x_right - x_left) / max(legend_count, 1)
    legend_index = 0
    if baseline is not None:
        baseline_y = y_value(baseline)
        threshold_y = y_value(baseline * (1.0 + PERFORMANCE_INCREASE_THRESHOLD))
        bits.extend(
            [
                f'<line x1="{x_left}" y1="{baseline_y:.1f}" x2="{x_right}" y2="{baseline_y:.1f}" '
                'stroke="#334155" stroke-width="1.5" stroke-dasharray="5 4"/>',
                f'<line x1="{x_left}" y1="{threshold_y:.1f}" x2="{x_right}" y2="{threshold_y:.1f}" '
                'stroke="#d97706" stroke-width="1.5" stroke-dasharray="2 4"/>',
                f'<text x="{x_left + legend_step * legend_index:.1f}" y="{height - 10}" '
                'class="legend" fill="#334155">'
                f"LightGBM ref {baseline:,.0f}</text>",
            ]
        )
        legend_index += 1
        bits.append(
            f'<text x="{x_left + legend_step * legend_index:.1f}" y="{height - 10}" '
            'class="legend" fill="#d97706">'
            f"15% threshold {baseline * (1.0 + PERFORMANCE_INCREASE_THRESHOLD):,.0f}</text>"
        )
        legend_index += 1
    for candidate_id, label, color in series:
        selected = chart.loc[chart["candidate_id"].eq(candidate_id)].sort_values("window_end_date")
        points = [
            (x_value(str(row["window_end_date"])), y_value(float(row["mae"])))
            for row in selected.to_dict(orient="records")
        ]
        if not points:
            continue
        point_text = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        bits.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{point_text}"/>'
        )
        for x, y in points:
            bits.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{color}"/>')
        bits.append(
            f'<text x="{x_left + legend_step * legend_index:.1f}" y="{height - 10}" '
            f'class="legend" fill="{color}">'
            f"{html.escape(label)}</text>"
        )
        legend_index += 1
    tick_indexes = sorted(
        set([0, len(dates) - 1] + list(range(0, len(dates), max(1, len(dates) // 5))))
    )
    for index in tick_indexes:
        if 0 <= index < len(dates):
            bits.append(
                f'<text x="{x_value(dates[index]):.1f}" y="{height - 27}" '
                f'text-anchor="middle" class="tick">{html.escape(dates[index][5:])}</text>'
            )
    bits.append("</svg></section>")
    return "".join(bits)


def _format_value(value: Any) -> str:
    if value is None or pd.isna(value):
        return "Unavailable"
    if isinstance(value, (int, np.integer)):
        return f"{int(value):,}"
    if isinstance(value, (float, np.floating)):
        return f"{float(value):,.4f}"
    return html.escape(str(value))


def _html_table(frame: pd.DataFrame, columns: list[tuple[str, str]]) -> str:
    headers = "".join(f"<th>{html.escape(label)}</th>" for _, label in columns)
    body: list[str] = []
    for row in frame.to_dict(orient="records"):
        cells = "".join(f"<td>{_format_value(row.get(key))}</td>" for key, _ in columns)
        body.append(f"<tr>{cells}</tr>")
    return f"<table><thead><tr>{headers}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def _html_report(evidence: DevelopmentMonitoringEvidence, run_id: str) -> str:
    summary = evidence.summary
    periods = summary["period_metrics"]
    metric_rows = []
    for candidate_id in CANDIDATE_IDS:
        reference = periods["reference"][candidate_id]
        current = periods["current"][candidate_id]
        metric_rows.append(
            {
                "candidate": _LABELS[candidate_id],
                "reference_n": reference["eligible_rows"],
                "reference_mae": reference["mae"],
                "current_n": current["eligible_rows"],
                "current_mae": current["mae"],
                "change_pct": current["mae_change_from_reference_pct"],
                "current_rmse": current["rmse"],
                "current_mape": current["mape"],
                "current_wape": current["wape"],
                "current_bias": current["bias_actual_minus_forecast"],
            }
        )
    metric_frame = pd.DataFrame(metric_rows)
    daily = evidence.performance.loc[
        evidence.performance["metric_scope"].eq("daily")
        & evidence.performance["period"].eq("current")
    ]
    rolling = evidence.performance.loc[
        evidence.performance["metric_scope"].eq("rolling_7_calendar_day")
        & evidence.performance["period"].eq("current")
    ]
    lightgbm = CANDIDATE_IDS[2]
    monitored_reference_mae = summary["human_review_policy"].get("fixed_reference_lightgbm_mae")
    alerts_table = evidence.alerts.loc[
        evidence.alerts["alert_type"].eq("illustrative_performance_review")
    ]
    flagged_stores = evidence.stores.loc[evidence.stores["investigation_candidate"]].head(30)
    distributions = evidence.distributions.loc[
        evidence.distributions["field"].isin(
            [
                "observed_sales",
                "source_open",
                f"forecast_{lightgbm}",
                f"error_{lightgbm}",
                "horizon",
                "weekday_iso",
                "origin_safe_predictor_features",
            ]
        )
    ]
    policy = summary["human_review_policy"]
    if policy["status"] == "human_review_escalated":
        alert_label = "Human review escalated"
    elif policy["status"] == "degradation_persistence_pending_human_review_not_escalated":
        alert_label = (
            f"Review pending, {policy['latest_consecutive_degraded_dates']} "
            f"of {PERSISTENCE_DAYS} degraded dates"
        )
    elif policy["status"] == "not_triggered_in_supported_replay":
        alert_label = "No review threshold exceeded"
    else:
        alert_label = "Unavailable"
    cards = [
        ("Observed Store-date rows", summary["population"]["observed_store_date_rows"]),
        ("Common eligible rows", summary["population"]["common_eligible_rows"]),
        ("Stores", summary["population"]["store_count"]),
        ("Current alert result", alert_label),
    ]
    card_html = "".join(
        f'<div class="card"><span>{html.escape(label)}</span><strong>{html.escape(str(value))}</strong></div>'
        for label, value in cards
    )
    distribution_columns = [
        ("label", "Distribution"),
        ("reference_n", "Reference n"),
        ("reference_mean", "Ref mean"),
        ("reference_median", "Ref median"),
        ("current_n", "Current n"),
        ("current_mean", "Current mean"),
        ("current_median", "Current median"),
        ("ks_two_sample_d", "KS D"),
        ("status", "Status"),
    ]
    alert_columns = [
        ("evaluation_date", "Date"),
        ("status", "Result"),
        ("common_eligible_rows", "Common n"),
        ("rolling_7d_mae", "Trailing 7-day MAE"),
        ("reference_mae", "Reference MAE"),
        ("change_from_reference_pct", "Change %"),
        ("consecutive_degraded_dates", "Streak"),
        ("reason", "Reason"),
    ]
    store_columns = [
        ("Store", "Store"),
        ("candidate_label", "Candidate"),
        ("reference_common_eligible_rows", "Reference n"),
        ("current_common_eligible_rows", "Current n"),
        ("mae_change_pct", "MAE change %"),
        ("investigation_reasons", "Review reason"),
    ]
    quality_columns = [
        ("diagnostic", "Diagnostic"),
        ("value", "Count"),
        ("denominator", "Denominator"),
        ("status", "Meaning"),
    ]
    all_quality = evidence.data_quality.loc[evidence.data_quality["period"].eq("all")]
    style = """
    :root{color-scheme:light;font-family:Segoe UI,Arial,sans-serif;color:#172033;background:#f5f7fb}
    body{margin:0}.wrap{max-width:1200px;margin:0 auto;padding:28px}h1{margin:0 0 8px}
    h2{margin-top:34px;border-bottom:1px solid #d9e1ee;padding-bottom:8px}h3{font-size:1rem}
    .sub,.note{color:#53627a;line-height:1.55}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:20px 0}
    .card,.panel{background:white;border:1px solid #dce3ed;border-radius:10px;padding:16px}
    .card span{display:block;color:#63718a;font-size:.82rem}.card strong{display:block;margin-top:8px;font-size:1.2rem}
    .charts{display:grid;grid-template-columns:1fr;gap:14px}.chart{background:white;border:1px solid #dce3ed;border-radius:10px;padding:14px;overflow:auto}
    svg{width:100%;height:auto;min-width:660px}.axis{stroke:#9aa8bb}.tick{font-size:11px;fill:#53627a}.legend{font-size:11px}
    table{border-collapse:collapse;width:100%;background:white;font-size:.85rem;margin:12px 0 22px}
    th,td{border:1px solid #dce3ed;padding:8px;text-align:left;vertical-align:top}th{background:#eef2f8;white-space:nowrap}
    .scroll{overflow:auto}.notice{border-left:4px solid #d08a1f;background:#fff8e9;padding:12px 15px;margin:16px 0}
    .ok{border-left-color:#4a7b69;background:#eff8f3}.empty{color:#63718a}.links a{margin-right:14px}
    """
    report = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Development Replay Monitoring</title><style>{style}</style></head><body><main class="wrap">
<h1>Corrective Development Replay Monitoring</h1>
<p class="sub">Retrospective development evidence from precomputed forecasts issued at origins 2015-05-22, 2015-06-05, and 2015-06-19. The replay ends on 2015-07-03.</p>
<div class="notice">This is a bounded course demonstration over historical development data. It does not monitor a production feed, fit or recalibrate models, or retrain automatically. The 15% and three-date rule is illustrative, not statistically validated.</div>
<section class="cards">{card_html}</section>
<div class="links"><a href="monitoring_performance.csv">Performance CSV</a><a href="monitoring_stores.csv">Store CSV</a><a href="monitoring_data_quality.csv">Data-quality CSV</a><a href="monitoring_distributions.csv">Distribution CSV</a><a href="monitoring_alerts.csv">Alert CSV</a></div>
<h2>Reference and current performance</h2><p class="note">All candidate metrics use the same three-way common rows within each period. Bias is actual minus forecast: positive means underforecast. MAE and RMSE include zero Sales; MAPE excludes zero actuals; WAPE is sum absolute error divided by sum actual Sales.</p>
<div class="scroll">{_html_table(metric_frame, [("candidate", "Candidate"), ("reference_n", "Reference n"), ("reference_mae", "Reference MAE"), ("current_n", "Current n"), ("current_mae", "Current MAE"), ("change_pct", "MAE change %"), ("current_rmse", "Current RMSE"), ("current_mape", "Current MAPE %"), ("current_wape", "Current WAPE"), ("current_bias", "Current bias")])}</div>
<section class="charts">{_svg_chart(daily, series=[(candidate, _LABELS[candidate], color) for candidate, color in [(CANDIDATE_IDS[0], "#c05245"), (CANDIDATE_IDS[1], "#7970bd"), (CANDIDATE_IDS[2], "#2671b8")]], title="Daily MAE on the three-way common population", monitored_reference_mae=monitored_reference_mae)}{_svg_chart(rolling, series=[(lightgbm, "LightGBM rolling 7-day MAE", "#2671b8")], title="Trailing seven-calendar-day LightGBM MAE", monitored_reference_mae=monitored_reference_mae)}</section>
<h2>Data quality and availability</h2><p class="note">Missing labels, observed closures, zero Sales, and unavailable forecasts remain distinct. Invalid values or key/date integrity failures stop the run.</p><div class="scroll">{_html_table(all_quality, quality_columns)}</div>
<h2>Distribution diagnostics</h2><p class="note">KS D is the two-sample Kolmogorov-Smirnov distance; no p-value or significance claim is reported. Windows differ in season and depend across Stores and shared dates.</p><div class="scroll">{_html_table(distributions, distribution_columns)}</div>
<p class="notice">Actual input-feature drift is unavailable because the accepted nine-file forecast contract contains no origin-safe predictor values. Sales, forecasts, errors, Open, horizon, weekday, and forecast availability are descriptive distributions only.</p>
<h2>Illustrative human-review policy</h2><p class="note">Compare current-period trailing seven-calendar-day LightGBM MAE with the fixed pooled reference LightGBM MAE. A window is supported with at least {MIN_ROLLING_COMMON_ROWS:,} common eligible rows and {MIN_ROLLING_STORES} distinct Stores. Escalation requires more than 15% degradation on three consecutive valid calendar dates. Unsupported windows and interruptions reset persistence.</p><div class="scroll">{_html_table(alerts_table, alert_columns)}</div>
<h2>Store-level screening</h2><p class="note">A Store is a screening candidate only with at least {MIN_STORE_PERIOD_ROWS} common eligible rows in both periods and a LightGBM current MAE increase above 15%, or when its candidate forecast is unavailable on an observed Open=1 label. These flags request investigation; they do not establish Store-level concept drift.</p><div class="scroll">{_html_table(flagged_stores, store_columns)}</div>
<h2>Scope and provenance</h2><p class="note">Run: {html.escape(run_id)}. Input hashes, accepted artifact identities, code/lock/environment identities, output hashes, metric conventions, and thresholds are recorded in <code>manifest.json</code>. Phase 7 metric reconciliation: {html.escape(str(summary["phase7_reconciliation"].get("status")))}.</p>
</main></body></html>"""
    return report


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_value(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip() or None


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _assert_accepted_population(evidence: DevelopmentMonitoringEvidence) -> None:
    population = evidence.population
    counts = {
        "observed_rows": len(population),
        "stores": population["Store"].nunique(),
        "common_rows": int(population["common_eligible"].sum()),
        "reference_common_rows": int(
            (population["period"].eq("reference") & population["common_eligible"]).sum()
        ),
        "current_common_rows": int(
            (population["period"].eq("current") & population["common_eligible"]).sum()
        ),
    }
    expected = {
        "observed_rows": EXPECTED_OBSERVED_ROWS,
        "stores": EXPECTED_STORE_COUNT,
        "common_rows": EXPECTED_COMMON_ROWS,
        "reference_common_rows": EXPECTED_REFERENCE_COMMON_ROWS,
        "current_common_rows": EXPECTED_CURRENT_COMMON_ROWS,
    }
    if counts != expected:
        raise EvidenceReviewRequired(
            f"Pinned Phase 7 monitoring population differs from the accepted support: {counts}."
        )


def _csv_bytes(frame: pd.DataFrame) -> bytes:
    return frame.to_csv(
        index=False,
        lineterminator="\n",
        na_rep="",
        float_format="%.17g",
    ).encode("utf-8")


def _write_run(
    root: Path,
    evidence: DevelopmentMonitoringEvidence,
    *,
    provenance: dict[str, Any],
    input_hashes: dict[str, str],
    phase7_reconciliation: dict[str, Any],
    elapsed_seconds: float,
) -> Path:
    output_root = root / "reports/generated/development_monitoring"
    output_root.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    run_dir = output_root / run_id
    if run_dir.exists():
        raise FileExistsError(f"Refusing to overwrite monitoring run directory: {run_dir}.")

    summary = _summary(
        evidence.population,
        evidence.performance,
        evidence.stores,
        evidence.data_quality,
        evidence.distributions,
        evidence.alerts.loc[evidence.alerts["alert_type"].eq("illustrative_performance_review")],
        provenance=provenance,
        source_hashes=input_hashes,
        phase7_reconciliation=phase7_reconciliation,
    )
    evidence = DevelopmentMonitoringEvidence(
        population=evidence.population,
        performance=evidence.performance,
        stores=evidence.stores,
        data_quality=evidence.data_quality,
        distributions=evidence.distributions,
        alerts=evidence.alerts,
        summary=summary,
    )
    payloads = {
        "monitoring_summary.json": (
            json.dumps(summary, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
            + "\n"
        ).encode("utf-8"),
        "monitoring_performance.csv": _csv_bytes(evidence.performance),
        "monitoring_stores.csv": _csv_bytes(evidence.stores),
        "monitoring_data_quality.csv": _csv_bytes(evidence.data_quality),
        "monitoring_distributions.csv": _csv_bytes(evidence.distributions),
        "monitoring_alerts.csv": _csv_bytes(evidence.alerts),
        "model_monitoring_report.html": _html_report(evidence, run_id).encode("utf-8"),
    }
    runtime = {
        "python": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "packages": {
            name: _package_version(name) for name in ("numpy", "pandas", "pyarrow", "nbclient")
        },
        "uv_lock_sha256": _sha256(root / "uv.lock"),
    }
    code_hashes = {path: _sha256(root / path) for path in _CODE_PATHS if (root / path).is_file()}
    output_hashes = {
        name: {"sha256": hashlib.sha256(contents).hexdigest(), "bytes": len(contents)}
        for name, contents in payloads.items()
    }
    manifest = {
        "schema_version": "development_replay_monitoring_manifest_v1",
        "purpose": "bounded_development_replay_monitoring",
        "execution_id": run_id,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "command": "uv run --locked python scripts/generate_monitoring_artifacts.py",
        "configuration": {
            "reference_start": REFERENCE_START.date().isoformat(),
            "reference_end": REFERENCE_END.date().isoformat(),
            "current_start": CURRENT_START.date().isoformat(),
            "current_end": CURRENT_END.date().isoformat(),
            "development_cutoff": DEVELOPMENT_CUTOFF.date().isoformat(),
            "candidate_order": list(CANDIDATE_IDS),
            "metric_population": "three-way common observed Open=1 and observed Sales",
            "bias": "actual minus forecast; positive means underforecast",
            "mape": "positive actual Sales only; zero actual rows remain eligible for MAE and RMSE",
            "wape": "sum absolute error / sum actual Sales on the common eligible rows",
            "rolling_window_calendar_days": ROLLING_WINDOW_DAYS,
            "minimum_rolling_common_rows": MIN_ROLLING_COMMON_ROWS,
            "minimum_rolling_distinct_stores": MIN_ROLLING_STORES,
            "degradation_increase_fraction": PERFORMANCE_INCREASE_THRESHOLD,
            "required_consecutive_valid_degraded_dates": PERSISTENCE_DAYS,
            "minimum_store_period_rows": MIN_STORE_PERIOD_ROWS,
            "automatic_retraining": False,
            "random_seed": "not_applicable_read_only_aggregation",
        },
        "input_artifacts": provenance,
        "input_file_sha256": input_hashes,
        "phase7_reconciliation": phase7_reconciliation,
        "code_revision": _git_value(root, "rev-parse", "HEAD"),
        "code_worktree_modified": _git_value(root, "status", "--porcelain") != "",
        "code_file_sha256": code_hashes,
        "environment": runtime,
        "analysis_runtime_seconds": elapsed_seconds,
        "output_file_identity": output_hashes,
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")

    with tempfile.TemporaryDirectory(prefix=".monitoring-stage-", dir=output_root) as stage_name:
        stage = Path(stage_name)
        for name, contents in payloads.items():
            (stage / name).write_bytes(contents)
        (stage / "manifest.json").write_bytes(manifest_bytes)
        run_dir.parent.mkdir(parents=True, exist_ok=True)
        os.replace(stage, run_dir)
    pointer = {
        "schema_version": "development_replay_monitoring_current_v1",
        "execution_id": run_id,
        "run_directory": run_id,
    }
    pointer_temp = output_root / f".current-{run_id}.tmp"
    pointer_temp.write_text(
        json.dumps(pointer, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(pointer_temp, output_root / "current.json")
    return run_dir


def run_development_monitoring() -> Path:
    """Load the pinned Phase 7 artifacts, reconcile, and publish one immutable local report run."""

    started = time.perf_counter()
    root = repository_root()
    records, model_comparison, provenance, input_hashes = load_authorized_phase7_artifacts(
        root / "data"
    )
    scenario = build_development_scenario_evidence(records)
    phase7_reconciliation = reconcile_phase7_model_comparison(scenario, model_comparison)
    evidence = build_development_monitoring_evidence(records)
    _assert_accepted_population(evidence)
    verified_again = load_authorized_phase7_artifacts(root / "data")
    if verified_again[3] != input_hashes:
        raise EvidenceReviewRequired(
            "A pinned Phase 7 input changed during monitoring aggregation."
        )
    elapsed = time.perf_counter() - started
    return _write_run(
        root,
        evidence,
        provenance=provenance,
        input_hashes=input_hashes,
        phase7_reconciliation=phase7_reconciliation,
        elapsed_seconds=elapsed,
    )


def main() -> int:
    run_dir = run_development_monitoring()
    print(f"Development replay monitoring written to {run_dir.relative_to(repository_root())}")
    return 0
