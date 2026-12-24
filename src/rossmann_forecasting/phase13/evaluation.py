"""Fixture-safe point and daily-interval evaluation for issued Phase 13 forecasts.

This module evaluates already issued, label-free forecast records against outcomes
provided separately after issuance. It never loads data or creates LightGBM forecasts.
Seasonal Naive issuance delegates to the accepted recursive forecast core.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from numbers import Integral, Real
from typing import Any

import numpy as np
import pandas as pd

from rossmann_forecasting.features.keys import canonicalize_store_date_keys
from rossmann_forecasting.forecasting.lightgbm import MODEL_NAME
from rossmann_forecasting.forecasting.metrics import summarize_forecast_metrics
from rossmann_forecasting.forecasting.model_selection import CANDIDATE_IDS
from rossmann_forecasting.forecasting.seasonal_naive import forecast_seasonal_naive
from rossmann_forecasting.phase13.adapters import (
    FROZEN_FIT_B_METADATA,
    Phase13AdapterError,
    Phase13M3Issuance,
    _required_identity_matches,
    _validate_raw_issuance,
)
from rossmann_forecasting.phase13.contracts import (
    HORIZON,
    STORE_ROSTER,
    SUPPORTED_ORIGINS,
    Phase13InputError,
    RecursiveHistoryInputs,
    RequestedForecastGrid,
)
from rossmann_forecasting.phase13.issuer import RawForecastIssuance

KEY_COLUMNS = ("Store", "forecast_origin", "Date")
_LABEL_COLUMNS = {"Sales", "Open", "actual_sales", "source_open", "Customers"}
_PRIMARY_CANDIDATES = (CANDIDATE_IDS[0], CANDIDATE_IDS[2])
_SEASONAL_NAIVE_RECIPE_ID = hashlib.sha256(
    json.dumps(
        {
            "candidate": CANDIDATE_IDS[0],
            "forecast": "same-Store d-minus-7 actuals at h1-7, then raw predictions at h8-14",
            "horizon": HORIZON,
            "missing_history": "unavailable_without_substitution_interpolation_or_zero_fill",
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
).hexdigest()


class Phase13EvaluationError(ValueError):
    """Raised when forecast issuance and separately supplied labels are inconsistent."""


@dataclass(frozen=True, slots=True, init=False)
class Phase13SeasonalNaiveIssuance:
    """Copy-safe H14 issuance derived from a typed, origin-censored history parent."""

    _grid: RequestedForecastGrid = field(repr=False)
    _history: RecursiveHistoryInputs = field(repr=False)
    _records: pd.DataFrame = field(repr=False)

    def __init__(self, grid: RequestedForecastGrid, history: RecursiveHistoryInputs) -> None:
        history_snapshot = _validated_recursive_history_snapshot(history)
        records = _seasonal_naive_records(grid, history_snapshot, validate_history_identity=False)
        object.__setattr__(self, "_grid", grid)
        object.__setattr__(self, "_history", history_snapshot)
        object.__setattr__(self, "_records", records.copy(deep=True))

    @property
    def origin(self) -> date:
        return self._grid.origin.value

    @property
    def grid_identity(self) -> str:
        return self._grid.identity

    @property
    def model_identity(self) -> str:
        return str(self._records["model_identity"].iloc[0])

    @property
    def model_name(self) -> str:
        return CANDIDATE_IDS[0]

    @property
    def recipe_identity(self) -> str:
        return _SEASONAL_NAIVE_RECIPE_ID

    def to_frame(self) -> pd.DataFrame:
        """Return an independent copy of the label-free requested-grid records."""

        return self._records.copy(deep=True)


def issue_seasonal_naive_forecasts(
    grid: RequestedForecastGrid,
    actual_history_through_origin: RecursiveHistoryInputs,
) -> Phase13SeasonalNaiveIssuance:
    """Issue H14 from a validated origin-censored history snapshot."""

    if not isinstance(grid, RequestedForecastGrid):
        raise Phase13EvaluationError("Seasonal Naive issuance requires a typed H14 requested grid.")
    if not isinstance(actual_history_through_origin, RecursiveHistoryInputs):
        raise Phase13EvaluationError(
            "Seasonal Naive issuance requires typed, origin-censored RecursiveHistoryInputs."
        )
    return Phase13SeasonalNaiveIssuance(grid, actual_history_through_origin)


@dataclass(frozen=True, slots=True, init=False)
class PointForecastEvaluation:
    """Evaluation derived only from typed issuance and a separately supplied outcome snapshot."""

    _blocks: tuple[_PointEvaluationBlock, ...] = field(repr=False)

    def __init__(
        self,
        *,
        requested_grid: RequestedForecastGrid,
        issued_forecasts: RawForecastIssuance | Phase13SeasonalNaiveIssuance,
        revealed_outcomes: pd.DataFrame,
    ) -> None:
        if not isinstance(requested_grid, RequestedForecastGrid):
            raise Phase13EvaluationError("Point evaluation requires a typed RequestedForecastGrid.")
        _verified_issued_frame(requested_grid, issued_forecasts)
        outcomes = _outcome_frame(revealed_outcomes, grid=requested_grid)
        label_snapshot = outcomes.loc[:, [*KEY_COLUMNS, "actual_sales", "source_open"]].copy()
        block = _PointEvaluationBlock(requested_grid, issued_forecasts, label_snapshot)
        _records_for_block(block)
        object.__setattr__(self, "_blocks", (block,))

    @classmethod
    def _from_blocks(cls, blocks: tuple[_PointEvaluationBlock, ...]) -> PointForecastEvaluation:
        if not blocks or any(not isinstance(block, _PointEvaluationBlock) for block in blocks):
            raise Phase13EvaluationError("Evaluation snapshots require validated issuance parents.")
        _records_for_blocks(blocks)
        if len(blocks) > 1:
            _validate_pooled_block_consistency(blocks)
        result = object.__new__(cls)
        object.__setattr__(result, "_blocks", blocks)
        return result

    def _snapshot(self) -> tuple[pd.DataFrame, str]:
        return _records_for_blocks(self._blocks)

    @property
    def records(self) -> pd.DataFrame:
        """Return an independently derived table; callers cannot edit parent snapshots."""

        return self._snapshot()[0].copy(deep=True)

    @property
    def summary(self) -> dict[str, Any]:
        """Derive every summary value from the validated immutable parent snapshots."""

        records, candidate = self._snapshot()
        summary = _standalone_summary(records, candidate)
        if len(self._blocks) == 1:
            block = self._blocks[0]
            summary.update(
                {
                    "forecast_origin": block.grid.origin.value.isoformat(),
                    "grid_identity": block.grid.identity,
                    "model_identity": _identity_by_origin(records, "model_identity")[
                        block.grid.origin.value.isoformat()
                    ],
                    "recipe_identity": _identity_by_origin(records, "recipe_identity")[
                        block.grid.origin.value.isoformat()
                    ],
                    "fit_identity": _identity_by_origin(records, "fit_identity")[
                        block.grid.origin.value.isoformat()
                    ],
                }
            )
        else:
            summary.update(
                {
                    "forecast_origin": None,
                    "grid_identity": None,
                    "grid_identity_by_origin": _identity_by_origin(
                        records, "requested_grid_identity"
                    ),
                    "model_identity": None,
                    "model_identity_by_origin": _identity_by_origin(records, "model_identity"),
                    "recipe_identity": None,
                    "recipe_identity_by_origin": _identity_by_origin(records, "recipe_identity"),
                    "fit_identity": None,
                    "fit_identity_by_origin": _identity_by_origin(records, "fit_identity"),
                }
            )
        return summary

    @property
    def candidate_id(self) -> str:
        return self._snapshot()[1]


def evaluate_point_forecasts(
    requested_grid: RequestedForecastGrid,
    issued_forecasts: RawForecastIssuance | Phase13SeasonalNaiveIssuance,
    revealed_outcomes: pd.DataFrame,
) -> PointForecastEvaluation:
    """Score one validated issuance on standalone observed and requested populations.

    The typed grid is authoritative and must be complete H14 for its declared store roster.
    LightGBM issuance is revalidated through the existing M2 contract. Seasonal Naive is
    validated against the same origin, grid, key, availability, and raw-value rules.
    """

    return PointForecastEvaluation(
        requested_grid=requested_grid,
        issued_forecasts=issued_forecasts,
        revealed_outcomes=revealed_outcomes,
    )


def compare_point_forecasts(
    lightgbm: PointForecastEvaluation,
    seasonal_naive: PointForecastEvaluation,
) -> dict[str, Any]:
    """Compare both accepted candidates on exact common observed Open=1 keys."""

    left = _validated_evaluation_records(lightgbm, expected_candidate=CANDIDATE_IDS[2])
    right = _validated_evaluation_records(seasonal_naive, expected_candidate=CANDIDATE_IDS[0])
    _require_same_requested_population(left, right)
    if not _same_nullable_values(left["actual_sales"], right["actual_sales"]):
        raise Phase13EvaluationError("Candidate outcomes disagree on requested forecast keys.")
    if not _same_nullable_values(left["source_open"], right["source_open"]):
        raise Phase13EvaluationError("Candidate source Open labels disagree on requested keys.")
    if not left["outcome_record_present"].equals(right["outcome_record_present"]):
        raise Phase13EvaluationError("Candidate outcome record populations disagree.")

    eligible = left["primary_evaluation_eligible"] & right["primary_evaluation_eligible"]
    matched_left = left.loc[eligible].copy()
    matched_right = right.loc[eligible].copy()
    lgb_metrics = _metrics_on_records(matched_left, scope="phase13_common")
    sn_metrics = _metrics_on_records(matched_right, scope="phase13_common")
    lgb_mae = lgb_metrics["mae"]
    sn_mae = sn_metrics["mae"]
    if lgb_mae is None or sn_mae is None:
        improvement = None
        improvement_reason = "No common primary evaluation-eligible rows."
    elif sn_mae == 0:
        improvement = None
        improvement_reason = "Seasonal Naive common-row MAE is zero."
    else:
        improvement = float((sn_mae - lgb_mae) / sn_mae * 100.0)
        improvement_reason = None

    result_records = matched_left.loc[
        :, [*KEY_COLUMNS, "horizon", "actual_sales", "source_open"]
    ].copy()
    result_records["lightgbm_forecast"] = matched_left["raw_forecast"].to_numpy()
    result_records["seasonal_naive_forecast"] = matched_right["raw_forecast"].to_numpy()
    requested_rows = len(left)
    observed_outcomes = left["outcome_record_present"]
    observed_outcome_rows = int(observed_outcomes.sum())
    observed_sales = left["actual_sales"].notna()
    observed_sales_rows = int(observed_sales.sum())
    joint_available = left["forecast_available"] & right["forecast_available"]
    joint_requested_rows = int(joint_available.sum())
    lgb_observed_available = int((left["forecast_available"] & observed_outcomes).sum())
    sn_observed_available = int((right["forecast_available"] & observed_outcomes).sum())
    joint_observed_available = int((joint_available & observed_outcomes).sum())
    lgb_observed_sales_available = int((left["forecast_available"] & observed_sales).sum())
    sn_observed_sales_available = int((right["forecast_available"] & observed_sales).sum())
    joint_observed_sales_available = int((joint_available & observed_sales).sum())
    label_rows = int(left["label_eligible"].sum())
    matched_rows = int(eligible.sum())
    summary: dict[str, Any] = {
        "common_requested_key_rows": requested_rows,
        "common_observed_outcome_rows": observed_outcome_rows,
        "common_observed_sales_rows": observed_sales_rows,
        "common_open_label_rows": label_rows,
        "lightgbm_requested_grid_forecast_available_rows": int(left["forecast_available"].sum()),
        "lightgbm_requested_grid_forecast_availability_denominator_rows": requested_rows,
        "lightgbm_requested_grid_forecast_availability_rate": int(left["forecast_available"].sum())
        / requested_rows
        if requested_rows
        else None,
        "seasonal_naive_requested_grid_forecast_available_rows": int(
            right["forecast_available"].sum()
        ),
        "seasonal_naive_requested_grid_forecast_availability_denominator_rows": requested_rows,
        "seasonal_naive_requested_grid_forecast_availability_rate": int(
            right["forecast_available"].sum()
        )
        / requested_rows
        if requested_rows
        else None,
        "joint_forecast_available_requested_rows": joint_requested_rows,
        "joint_forecast_requested_denominator_rows": requested_rows,
        "joint_forecast_requested_availability_rate": joint_requested_rows / requested_rows
        if requested_rows
        else None,
        "joint_forecast_requested_availability_unavailable_reason": None
        if requested_rows
        else "No requested forecast keys.",
        "lightgbm_forecast_available_on_observed_outcome_rows": lgb_observed_available,
        "lightgbm_observed_outcome_denominator_rows": observed_outcome_rows,
        "lightgbm_forecast_availability_on_observed_outcome_rate": lgb_observed_available
        / observed_outcome_rows
        if observed_outcome_rows
        else None,
        "lightgbm_forecast_availability_on_observed_outcome_unavailable_reason": None
        if observed_outcome_rows
        else "No observed outcome records.",
        "seasonal_naive_forecast_available_on_observed_outcome_rows": sn_observed_available,
        "seasonal_naive_observed_outcome_denominator_rows": observed_outcome_rows,
        "seasonal_naive_forecast_availability_on_observed_outcome_rate": sn_observed_available
        / observed_outcome_rows
        if observed_outcome_rows
        else None,
        "seasonal_naive_forecast_availability_on_observed_outcome_unavailable_reason": None
        if observed_outcome_rows
        else "No observed outcome records.",
        "joint_forecast_available_on_observed_outcome_rows": joint_observed_available,
        "joint_observed_outcome_denominator_rows": observed_outcome_rows,
        "joint_forecast_availability_on_observed_outcome_rate": joint_observed_available
        / observed_outcome_rows
        if observed_outcome_rows
        else None,
        "joint_forecast_availability_on_observed_outcome_unavailable_reason": None
        if observed_outcome_rows
        else "No observed outcome records.",
        "lightgbm_forecast_available_on_observed_sales_rows": lgb_observed_sales_available,
        "lightgbm_observed_sales_denominator_rows": observed_sales_rows,
        "lightgbm_forecast_availability_on_observed_sales_rate": lgb_observed_sales_available
        / observed_sales_rows
        if observed_sales_rows
        else None,
        "lightgbm_forecast_availability_on_observed_sales_unavailable_reason": None
        if observed_sales_rows
        else "No observed Sales values.",
        "seasonal_naive_forecast_available_on_observed_sales_rows": sn_observed_sales_available,
        "seasonal_naive_observed_sales_denominator_rows": observed_sales_rows,
        "seasonal_naive_forecast_availability_on_observed_sales_rate": sn_observed_sales_available
        / observed_sales_rows
        if observed_sales_rows
        else None,
        "seasonal_naive_forecast_availability_on_observed_sales_unavailable_reason": None
        if observed_sales_rows
        else "No observed Sales values.",
        "joint_forecast_available_on_observed_sales_rows": joint_observed_sales_available,
        "joint_observed_sales_denominator_rows": observed_sales_rows,
        "joint_forecast_availability_on_observed_sales_rate": joint_observed_sales_available
        / observed_sales_rows
        if observed_sales_rows
        else None,
        "joint_forecast_availability_on_observed_sales_unavailable_reason": None
        if observed_sales_rows
        else "No observed Sales values.",
        "common_eligible_observation_count": matched_rows,
        "common_eligible_observation_denominator_rows": label_rows,
        "common_eligible_observation_rate": matched_rows / label_rows if label_rows else None,
        "common_eligible_observation_unavailable_reason": None
        if label_rows
        else "No observed source Open=1 labels with Sales.",
        "matched_comparison_rows": matched_rows,
        "common_open_label_forecast_availability_rate": matched_rows / label_rows
        if label_rows
        else None,
        "common_open_label_forecast_availability_denominator_rows": label_rows,
        "common_open_label_forecast_availability_unavailable_reason": None
        if label_rows
        else "No observed source Open=1 labels with Sales.",
        **_prefixed_metrics("lightgbm_common", lgb_metrics, matched_left),
        **_prefixed_metrics("seasonal_naive_common", sn_metrics, matched_right),
        "relative_mae_improvement_percent": improvement,
        "relative_mae_improvement_unavailable_reason": improvement_reason,
    }
    return {"records": result_records.reset_index(drop=True), "summary": summary}


def pool_point_forecast_evaluations(
    evaluations: Sequence[PointForecastEvaluation],
) -> PointForecastEvaluation:
    """Pool both authorized block snapshots by records and accepted metric definitions."""

    items = tuple(evaluations)
    if len(items) != len(SUPPORTED_ORIGINS):
        raise Phase13EvaluationError(
            "Pooled Phase 13 evaluation requires exactly two forecast blocks."
        )
    if any(not isinstance(item, PointForecastEvaluation) for item in items):
        raise Phase13EvaluationError(
            "Pooled evaluations must be immutable point-evaluation snapshots."
        )
    candidates = {item.candidate_id for item in items}
    if len(candidates) != 1:
        raise Phase13EvaluationError("Pooled evaluations must belong to one consistent candidate.")
    candidate = next(iter(candidates))
    if candidate not in _PRIMARY_CANDIDATES:
        raise Phase13EvaluationError("Pooled evaluation candidate is outside the frozen pair.")
    validated = [
        _validated_evaluation_records(item, expected_candidate=candidate) for item in items
    ]
    origins = [tuple(frame["forecast_origin"].drop_duplicates()) for frame in validated]
    if any(len(origin) != 1 for origin in origins):
        raise Phase13EvaluationError("Each block evaluation must contain exactly one origin.")
    origin_values = tuple(pd.Timestamp(origin[0]).date() for origin in origins)
    if len(set(origin_values)) != len(origin_values) or set(origin_values) != set(
        SUPPORTED_ORIGINS
    ):
        raise Phase13EvaluationError("Pooled evaluations must contain each accepted origin once.")
    blocks = tuple(
        block
        for index in sorted(range(len(items)), key=lambda i: origin_values[i])
        for block in items[index]._blocks
    )
    if len(blocks) != len(SUPPORTED_ORIGINS):
        raise Phase13EvaluationError("Pooling requires one validated issuance per accepted origin.")
    return PointForecastEvaluation._from_blocks(blocks)


def compare_point_forecast_blocks(
    lightgbm_blocks: Sequence[PointForecastEvaluation],
    seasonal_naive_blocks: Sequence[PointForecastEvaluation],
) -> dict[str, Any]:
    """Return each accepted block and pooled standalone/common point summaries."""

    lgb_items = tuple(lightgbm_blocks)
    sn_items = tuple(seasonal_naive_blocks)
    if len(lgb_items) != 2 or len(sn_items) != 2:
        raise Phase13EvaluationError("Block comparison requires two evaluations per candidate.")
    lgb_by_origin = _evaluations_by_origin(lgb_items, CANDIDATE_IDS[2])
    sn_by_origin = _evaluations_by_origin(sn_items, CANDIDATE_IDS[0])
    if set(lgb_by_origin) != set(SUPPORTED_ORIGINS) or set(sn_by_origin) != set(SUPPORTED_ORIGINS):
        raise Phase13EvaluationError("Block comparison requires each accepted origin exactly once.")

    blocks: dict[str, Any] = {}
    for index, origin in enumerate(SUPPORTED_ORIGINS, start=1):
        lgb_eval = lgb_by_origin[origin]
        sn_eval = sn_by_origin[origin]
        compared = compare_point_forecasts(lgb_eval, sn_eval)
        blocks[f"block_{index}"] = {
            "forecast_origin": origin.isoformat(),
            "lightgbm_standalone": lgb_eval.summary,
            "seasonal_naive_standalone": sn_eval.summary,
            "common": compared["summary"],
        }

    pooled_lgb = pool_point_forecast_evaluations(tuple(lgb_by_origin.values()))
    pooled_sn = pool_point_forecast_evaluations(tuple(sn_by_origin.values()))
    pooled_common = compare_point_forecasts(pooled_lgb, pooled_sn)
    return {
        **blocks,
        "pooled": {
            "lightgbm_standalone": pooled_lgb.summary,
            "seasonal_naive_standalone": pooled_sn.summary,
            "common": pooled_common["summary"],
        },
    }


def evaluate_lightgbm_daily_intervals(
    issuance: Phase13M3Issuance,
    revealed_outcomes: pd.DataFrame,
) -> dict[str, Any]:
    """Score daily marginal intervals from one validated LightGBM M3 issuance.

    Primary interval coverage and width use observed source-Open=1 labels with an
    available issued interval. The typed M3 object binds output to the frozen Fit B
    fixture metadata; the canonical quantile table loader remains fail-closed.
    """

    if not isinstance(issuance, Phase13M3Issuance):
        raise Phase13EvaluationError(
            "Daily intervals require a typed LightGBM Phase 13 M3 issuance."
        )
    if issuance.calibration_metadata != FROZEN_FIT_B_METADATA:
        raise Phase13EvaluationError(
            "Daily interval calibration identity differs from frozen Fit B."
        )
    if issuance.transport_status != "unvalidated_june_fit_b_to_july_assumption":
        raise Phase13EvaluationError(
            "Daily interval transport status is not the frozen assumption."
        )
    model_records = issuance.to_frame()
    if model_records.empty or not _required_identity_matches(model_records["model"], MODEL_NAME):
        raise Phase13EvaluationError(
            "Daily Fit B intervals are bound to the selected LightGBM model only."
        )
    stores = tuple(sorted(int(value) for value in model_records["Store"].unique()))
    try:
        grid = RequestedForecastGrid(issuance.origin, stores)
    except (Phase13InputError, TypeError, ValueError) as error:
        raise Phase13EvaluationError(
            "Daily interval issuance has an invalid requested grid."
        ) from error
    if grid.identity != issuance.grid_identity:
        raise Phase13EvaluationError("Daily interval requested-grid identity is inconsistent.")

    intervals = issuance.daily_intervals_to_frame()
    metadata_columns = {
        "calibration_fit_identity": FROZEN_FIT_B_METADATA.calibration_fit_id,
        "calibration_run_id": FROZEN_FIT_B_METADATA.run_id,
        "manifest_sha256": FROZEN_FIT_B_METADATA.manifest_sha256,
        "daily_table_sha256": FROZEN_FIT_B_METADATA.daily_table_sha256,
        "cumulative_table_sha256": FROZEN_FIT_B_METADATA.cumulative_table_sha256,
        "policy_config_sha256": FROZEN_FIT_B_METADATA.policy_config_sha256,
        "calibration_config_sha256": FROZEN_FIT_B_METADATA.calibration_config_sha256,
        "fresh_model_fit_identity": issuance.fresh_model_fit_identity,
        "transport_status": issuance.transport_status,
    }
    for column, expected in metadata_columns.items():
        if column not in intervals or not _required_identity_matches(intervals[column], expected):
            raise Phase13EvaluationError(
                f"Daily interval frozen calibration identity mismatch: {column}."
            )
    intervals = _key_frame(intervals, name="daily interval issuance", grid=grid)
    _require_complete_grid(intervals, grid, name="daily interval issuance")
    outcomes = _outcome_frame(revealed_outcomes, grid=grid)
    _require_subset(outcomes, grid, name="revealed outcomes")
    scored = intervals.merge(
        outcomes, on=list(KEY_COLUMNS), how="left", validate="one_to_one", sort=False
    )
    scored["outcome_record_present"] = scored["outcome_record_present"].fillna(False).astype(bool)
    available = _explicit_boolean(scored["raw_interval_available"], "Daily interval availability")
    lower = pd.to_numeric(scored["raw_interval_lower"], errors="coerce")
    upper = pd.to_numeric(scored["raw_interval_upper"], errors="coerce")
    width = pd.to_numeric(scored["raw_interval_width"], errors="coerce")
    if available.any():
        lower_values = lower.loc[available].to_numpy(dtype=np.float64)
        upper_values = upper.loc[available].to_numpy(dtype=np.float64)
        width_values = width.loc[available].to_numpy(dtype=np.float64)
        if (
            not np.isfinite(lower_values).all()
            or not np.isfinite(upper_values).all()
            or not np.isfinite(width_values).all()
            or (lower_values < 0).any()
            or (lower_values > upper_values).any()
            or not np.allclose(width_values, upper_values - lower_values, rtol=0.0, atol=1e-9)
        ):
            raise Phase13EvaluationError("Available daily interval bounds or widths are invalid.")
    eligible_labels = scored["source_open"].eq(1) & scored["actual_sales"].notna()
    usable = eligible_labels & available
    if usable.any():
        actual = scored.loc[usable, "actual_sales"].to_numpy(dtype=np.float64)
        lower_values = lower.loc[usable].to_numpy(dtype=np.float64)
        upper_values = upper.loc[usable].to_numpy(dtype=np.float64)
        coverage: float | None = float(((actual >= lower_values) & (actual <= upper_values)).mean())
        coverage_reason = None
        assessed_widths = width.loc[usable].to_numpy(dtype=np.float64)
        mean_width: float | None = float(assessed_widths.mean())
        median_width: float | None = float(np.median(assessed_widths))
        width_reason = None
    else:
        coverage = None
        coverage_reason = "No observed source Open=1 labels have an available daily interval."
        assessed_widths = np.empty(0, dtype=np.float64)
        mean_width = None
        median_width = None
        width_reason = "No observed source Open=1 labels have an available daily interval."
    return {
        "model": MODEL_NAME,
        "uncertainty": "frozen_fit_b_daily_marginal_interval",
        "transport_status": issuance.transport_status,
        "requested_grid_rows": len(intervals),
        "observed_outcome_rows": int(scored["outcome_record_present"].sum()),
        "observed_open_label_rows": int(eligible_labels.sum()),
        "available_daily_interval_rows": int(available.sum()),
        "available_daily_interval_denominator_rows": len(intervals),
        "open_label_interval_available_rows": int(usable.sum()),
        "coverage_denominator_rows": int(usable.sum()),
        "daily_interval_coverage": coverage,
        "coverage_unavailable_reason": coverage_reason,
        "interval_width_rows": int(len(assessed_widths)),
        "mean_daily_interval_width": mean_width,
        "median_daily_interval_width": median_width,
        "width_unavailable_reason": width_reason,
        "records": scored,
    }


@dataclass(frozen=True, slots=True)
class _PointEvaluationBlock:
    grid: RequestedForecastGrid
    issuance: RawForecastIssuance | Phase13SeasonalNaiveIssuance
    outcomes: pd.DataFrame = field(repr=False)


def _candidate_for_issuance(
    issuance: RawForecastIssuance | Phase13SeasonalNaiveIssuance,
) -> str:
    if isinstance(issuance, RawForecastIssuance):
        return CANDIDATE_IDS[2]
    if isinstance(issuance, Phase13SeasonalNaiveIssuance):
        return CANDIDATE_IDS[0]
    raise Phase13EvaluationError(
        "Point evaluation requires a typed LightGBM M2 or Seasonal Naive issuance."
    )


def _seasonal_naive_records(
    grid: RequestedForecastGrid,
    history: RecursiveHistoryInputs,
    *,
    validate_history_identity: bool = True,
) -> pd.DataFrame:
    if not isinstance(grid, RequestedForecastGrid):
        raise Phase13EvaluationError("Seasonal Naive issuance requires a typed H14 requested grid.")
    if not isinstance(history, RecursiveHistoryInputs):
        raise Phase13EvaluationError(
            "Seasonal Naive issuance requires typed, origin-censored recursive history."
        )
    if validate_history_identity:
        history = _validated_recursive_history_snapshot(history)
    if history.origin != grid.origin or history.store_ids != grid.store_ids:
        raise Phase13EvaluationError(
            "Seasonal Naive history origin or declared Store roster differs from its grid."
        )
    try:
        issued = forecast_seasonal_naive(
            grid.to_frame(),
            actual_history_through_origin=history.to_frame(),
            forecast_origin=grid.origin.value,
            horizon=HORIZON,
        ).rename(columns={"raw_baseline_forecast": "raw_forecast"})
    except (TypeError, ValueError) as error:
        raise Phase13EvaluationError(
            f"Seasonal Naive issuance failed its input contract: {error}"
        ) from error

    model_identity = _seasonal_naive_model_identity(grid, history.identity)
    issued["model"] = CANDIDATE_IDS[0]
    issued["forecast_available"] = issued["raw_forecast"].notna().astype(bool)
    issued["unavailable_reason"] = np.where(
        issued["forecast_available"], None, "missing_exact_weekly_history"
    )
    issued["model_identity"] = model_identity
    issued["recipe_identity"] = _SEASONAL_NAIVE_RECIPE_ID
    issued["requested_grid_identity"] = grid.identity
    issued["recursive_history_identity"] = history.identity
    issued["fit_identity"] = None
    return issued.reset_index(drop=True)


def _validated_recursive_history_snapshot(
    history: RecursiveHistoryInputs,
) -> RecursiveHistoryInputs:
    """Rebuild a sealed copy and verify metadata against its canonical history identity."""

    if not isinstance(history, RecursiveHistoryInputs):
        raise Phase13EvaluationError(
            "Seasonal Naive issuance requires typed, origin-censored recursive history."
        )
    try:
        snapshot = RecursiveHistoryInputs(
            history.to_frame(),
            origin=history.origin,
            store_ids=history.store_ids,
            provenance=history.provenance,
        )
    except (Phase13InputError, TypeError, ValueError, OverflowError) as error:
        raise Phase13EvaluationError(
            "Seasonal Naive recursive history content or metadata is invalid."
        ) from error
    if snapshot.identity != history.identity:
        raise Phase13EvaluationError(
            "Seasonal Naive recursive history metadata or content disagrees "
            "with its canonical identity."
        )
    return snapshot


def _records_for_block(block: _PointEvaluationBlock) -> tuple[pd.DataFrame, str]:
    forecasts, candidate, _, _, _ = _verified_issued_frame(block.grid, block.issuance)
    outcomes = _outcome_frame(block.outcomes, grid=block.grid)
    grid_frame = block.grid.to_frame()
    grid_frame["forecast_origin"] = pd.Timestamp(block.grid.origin.value)
    records = grid_frame.merge(
        forecasts,
        on=list(KEY_COLUMNS),
        how="left",
        validate="one_to_one",
        sort=False,
    ).merge(outcomes, on=list(KEY_COLUMNS), how="left", validate="one_to_one", sort=False)
    records["forecast_record_present"] = records["model_identity"].notna().astype(bool)
    records["forecast_available"] = records["forecast_available"].fillna(False).astype(bool)
    records["outcome_record_present"] = records["outcome_record_present"].fillna(False).astype(bool)
    records["primary_evaluation_eligible"] = (
        records["source_open"].eq(1)
        & records["actual_sales"].notna()
        & records["forecast_available"]
    )
    records["label_eligible"] = records["source_open"].eq(1) & records["actual_sales"].notna()
    records["evaluation_state"] = _evaluation_states(records)
    records["horizon"] = (
        pd.to_datetime(records["Date"]) - pd.to_datetime(records["forecast_origin"])
    ).dt.days.astype("int64")
    records["validation_window"] = "phase13"
    return records, candidate


def _records_for_blocks(blocks: tuple[_PointEvaluationBlock, ...]) -> tuple[pd.DataFrame, str]:
    if not blocks:
        raise Phase13EvaluationError("Evaluation snapshot has no validated issuance parents.")
    built = [_records_for_block(block) for block in blocks]
    candidates = {candidate for _, candidate in built}
    if len(candidates) != 1:
        raise Phase13EvaluationError("Pooled evaluations must belong to one consistent candidate.")
    records = pd.concat([frame for frame, _ in built], ignore_index=True)
    if records.duplicated(list(KEY_COLUMNS)).any():
        raise Phase13EvaluationError("Pooled evaluations contain duplicate forecast keys.")
    if len(blocks) > 1:
        _validate_pooled_block_consistency(blocks)
    return records, next(iter(candidates))


def _validate_pooled_block_consistency(blocks: tuple[_PointEvaluationBlock, ...]) -> None:
    if len(blocks) != len(SUPPORTED_ORIGINS):
        raise Phase13EvaluationError(
            "Pooled Phase 13 evaluation requires exactly two forecast blocks."
        )
    origins = tuple(block.grid.origin.value for block in blocks)
    if len(set(origins)) != len(origins) or set(origins) != set(SUPPORTED_ORIGINS):
        raise Phase13EvaluationError("Pooled evaluations must contain each accepted origin once.")
    rosters = tuple(block.grid.store_ids for block in blocks)
    if rosters[0] != rosters[1]:
        raise Phase13EvaluationError(
            "Pooled Phase 13 blocks must use the same declared Store roster."
        )

    identities: list[tuple[str, str, str | None]] = []
    candidates: set[str] = set()
    for block in blocks:
        _, candidate, model_identity, recipe_identity, fit_identity = _verified_issued_frame(
            block.grid, block.issuance
        )
        candidates.add(candidate)
        identities.append((model_identity, recipe_identity, fit_identity))
    if len(candidates) != 1:
        raise Phase13EvaluationError("Pooled evaluations must belong to one consistent candidate.")
    if identities[0][1] != identities[1][1]:
        raise Phase13EvaluationError(
            "Pooled blocks must preserve the same frozen candidate recipe."
        )
    if identities[0][0] == identities[1][0]:
        raise Phase13EvaluationError(
            "Pooled blocks require distinct origin-specific model identities."
        )
    candidate = next(iter(candidates))
    if candidate == CANDIDATE_IDS[2]:
        fits = (identities[0][2], identities[1][2])
        if any(not isinstance(value, str) or not value for value in fits):
            raise Phase13EvaluationError("LightGBM pooled blocks require preserved fit identities.")
        if fits[0] == fits[1]:
            raise Phase13EvaluationError(
                "LightGBM pooled blocks require distinct fresh-fit identities."
            )
    elif any(value is not None for _, _, value in identities):
        raise Phase13EvaluationError("Seasonal Naive pooled blocks do not have fit identities.")


def _verified_issued_frame(
    grid: RequestedForecastGrid,
    issuance: RawForecastIssuance | Phase13SeasonalNaiveIssuance,
) -> tuple[pd.DataFrame, str, str, str, str | None]:
    if isinstance(issuance, RawForecastIssuance):
        try:
            frame, verified_grid = _validate_raw_issuance(issuance)
        except (Phase13AdapterError, TypeError, ValueError, OverflowError) as error:
            raise Phase13EvaluationError(
                f"LightGBM issuance failed the accepted M2 contract: {error}"
            ) from error
        if verified_grid.identity != grid.identity or issuance.grid_identity != grid.identity:
            raise Phase13EvaluationError(
                "LightGBM issuance origin or requested-grid identity differs."
            )
        candidate = CANDIDATE_IDS[2]
        model_identity = issuance.model_identity
        recipe_identity = issuance.recipe_identity
        fit_identity: str | None = issuance.fit_identity
        if not isinstance(fit_identity, str) or not fit_identity.strip():
            raise Phase13EvaluationError("LightGBM issuance fit identity is missing.")
    elif isinstance(issuance, Phase13SeasonalNaiveIssuance):
        if issuance._grid.identity != grid.identity or issuance._grid.origin != grid.origin:
            raise Phase13EvaluationError(
                "Seasonal Naive issuance origin or requested-grid identity differs."
            )
        if issuance.recipe_identity != _SEASONAL_NAIVE_RECIPE_ID:
            raise Phase13EvaluationError("Seasonal Naive issuance recipe identity is not accepted.")
        candidate = CANDIDATE_IDS[0]
        model_identity = _seasonal_naive_model_identity(grid, issuance._history.identity)
        recipe_identity = issuance.recipe_identity
        fit_identity = None
        if issuance.model_identity != model_identity:
            raise Phase13EvaluationError("Seasonal Naive model identity is inconsistent.")
        frame = issuance.to_frame()
        expected_frame = _seasonal_naive_records(grid, issuance._history)
        if not frame.reset_index(drop=True).equals(expected_frame.reset_index(drop=True)):
            raise Phase13EvaluationError(
                "Seasonal Naive records differ from validated history and recursive core output."
            )
    else:
        raise Phase13EvaluationError(
            "Point evaluation requires a typed LightGBM M2 or Seasonal Naive issuance."
        )

    required = {
        "Store",
        "forecast_origin",
        "Date",
        "horizon",
        "model",
        "raw_forecast",
        "forecast_available",
        "unavailable_reason",
        "model_identity",
        "recipe_identity",
        "requested_grid_identity",
        "fit_identity",
    }
    missing = required.difference(frame.columns)
    if missing:
        raise Phase13EvaluationError(
            f"Issued forecast records are missing fields: {sorted(missing)}."
        )
    forbidden = {
        column
        for column in frame.columns
        if column.casefold() in {name.casefold() for name in _LABEL_COLUMNS}
        or "customer" in column.casefold()
        or column.casefold() == "open_resolved"
        or column.casefold() == "operational_forecast"
    }
    if forbidden:
        raise Phase13EvaluationError(
            f"Issued forecast records must contain raw forecasts only: {sorted(forbidden)}."
        )
    if not _required_identity_matches(frame["model"], candidate):
        raise Phase13EvaluationError("Issued model identity does not match the frozen candidate.")
    if not _required_identity_matches(frame["model_identity"], model_identity):
        raise Phase13EvaluationError(
            "Issued model identity column disagrees with its typed snapshot."
        )
    if not _required_identity_matches(frame["recipe_identity"], recipe_identity):
        raise Phase13EvaluationError(
            "Issued recipe identity column disagrees with its typed snapshot."
        )
    if not _required_identity_matches(frame["requested_grid_identity"], grid.identity):
        raise Phase13EvaluationError(
            "Issued grid identity column disagrees with the requested grid."
        )
    if fit_identity is None:
        if frame["fit_identity"].notna().any():
            raise Phase13EvaluationError("Seasonal Naive issuance cannot claim a fit identity.")
    elif not _required_identity_matches(frame["fit_identity"], fit_identity):
        raise Phase13EvaluationError(
            "LightGBM fit identity column disagrees with its typed snapshot."
        )

    data = _key_frame(frame, name="issued_forecasts", grid=grid)
    _require_complete_grid(data, grid, name="issued_forecasts")
    availability = _explicit_boolean(data["forecast_available"], "forecast_available")
    values = _numeric_values(data["raw_forecast"], name="raw_forecast", non_negative=True)
    if not availability.reset_index(drop=True).equals(values.notna().reset_index(drop=True)):
        raise Phase13EvaluationError("forecast_available must match raw forecast nullness.")
    reasons = data["unavailable_reason"]
    if (
        reasons.loc[availability].notna().any()
        or reasons.loc[~availability]
        .map(lambda value: not isinstance(value, str) or not value.strip())
        .any()
    ):
        raise Phase13EvaluationError(
            "Forecast availability and unavailable reasons are inconsistent."
        )
    data["raw_forecast"] = values.astype("float64")
    data["forecast_available"] = availability.astype(bool)
    data["model"] = candidate
    data["model_identity"] = model_identity
    data["recipe_identity"] = recipe_identity
    data["requested_grid_identity"] = grid.identity
    return (
        data.loc[
            :,
            [
                *KEY_COLUMNS,
                "horizon",
                "model",
                "raw_forecast",
                "forecast_available",
                "unavailable_reason",
                "model_identity",
                "recipe_identity",
                "requested_grid_identity",
                "fit_identity",
            ],
        ].reset_index(drop=True),
        candidate,
        model_identity,
        recipe_identity,
        fit_identity,
    )


def _standalone_summary(records: pd.DataFrame, candidate_id: str) -> dict[str, Any]:
    observed = records.loc[records["outcome_record_present"]].copy()
    metrics = _metrics_on_records(observed, scope="phase13_standalone")
    eligible = records["primary_evaluation_eligible"]
    if eligible.any():
        error = records.loc[eligible, "raw_forecast"].to_numpy(dtype=np.float64) - records.loc[
            eligible, "actual_sales"
        ].to_numpy(dtype=np.float64)
        bias: float | None = float(error.mean())
        bias_reason = None
    else:
        bias = None
        bias_reason = "No primary evaluation-eligible rows."
    requested_count = len(records)
    requested_available = int(records["forecast_available"].sum())
    requested_coverage = requested_available / requested_count if requested_count else None
    sales_observed = records["actual_sales"].notna()
    summary = {
        "model": candidate_id,
        "requested_grid_rows": requested_count,
        "issued_forecast_record_rows": int(records["forecast_record_present"].sum()),
        "missing_forecast_record_rows": int((~records["forecast_record_present"]).sum()),
        "requested_grid_forecast_available_rows": requested_available,
        "requested_grid_forecast_availability_denominator_rows": requested_count,
        "requested_grid_forecast_coverage_rate": requested_coverage,
        "requested_grid_forecast_coverage_unavailable_reason": None
        if requested_count
        else "No requested forecast keys.",
        "outcome_record_rows": int(records["outcome_record_present"].sum()),
        "observed_sales_rows": int(sales_observed.sum()),
        "observed_source_open_rows": int(records["label_eligible"].sum()),
        "eligible_label_rows": int(records["label_eligible"].sum()),
        "forecast_available_on_observed_outcome_rows": int(
            (records["outcome_record_present"] & records["forecast_available"]).sum()
        ),
        "forecast_available_on_observed_target_rows": int(
            (records["actual_sales"].notna() & records["forecast_available"]).sum()
        ),
        "forecast_available_on_observed_open_label_rows": int(eligible.sum()),
        "eligible_available_forecast_rows": int(eligible.sum()),
        "missing_forecast_on_eligible_label_rows": int(
            (records["label_eligible"] & ~records["forecast_available"]).sum()
        ),
        "mean_forecast_bias": bias,
        "forecast_bias_rows": int(eligible.sum()),
        "forecast_bias_unavailable_reason": bias_reason,
        **metrics,
    }
    return summary


def _metrics_on_records(records: pd.DataFrame, *, scope: str) -> dict[str, Any]:
    metric_frame = records.rename(columns={"raw_forecast": "raw_baseline_forecast"}).copy()
    return summarize_forecast_metrics(
        metric_frame,
        scope=scope,
        forecast_column="raw_baseline_forecast",
    )


def _prefixed_metrics(
    prefix: str, metrics: dict[str, Any], records: pd.DataFrame
) -> dict[str, Any]:
    keys = (
        "eligible_rows",
        "mae",
        "rmse",
        "mape",
        "mape_rows",
        "zero_actual_rows_excluded_from_mape",
        "mape_coverage",
        "mape_unavailable_reason",
        "wape",
        "wape_actual_denominator",
        "wape_unavailable_reason",
    )
    result = {f"{prefix}_{key}": metrics[key] for key in keys}
    result[f"{prefix}_mean_forecast_bias"] = _mean_forecast_bias(records)
    return result


def _mean_forecast_bias(records: pd.DataFrame) -> float | None:
    eligible = records["primary_evaluation_eligible"].astype(bool)
    if not eligible.any():
        return None
    error = records.loc[eligible, "raw_forecast"].to_numpy(dtype=np.float64) - records.loc[
        eligible, "actual_sales"
    ].to_numpy(dtype=np.float64)
    return float(error.mean())


def _validated_evaluation_records(
    evaluation: PointForecastEvaluation,
    *,
    expected_candidate: str,
) -> pd.DataFrame:
    if not isinstance(evaluation, PointForecastEvaluation):
        raise Phase13EvaluationError("Comparison requires immutable point-evaluation snapshots.")
    records, candidate = evaluation._snapshot()
    if candidate != expected_candidate:
        raise Phase13EvaluationError("Point evaluation candidate identity does not match its role.")
    return records


def _evaluations_by_origin(
    evaluations: tuple[PointForecastEvaluation, ...], expected_candidate: str
) -> dict[date, PointForecastEvaluation]:
    result: dict[date, PointForecastEvaluation] = {}
    for evaluation in evaluations:
        records = _validated_evaluation_records(evaluation, expected_candidate=expected_candidate)
        origins = tuple(records["forecast_origin"].drop_duplicates())
        if len(origins) != 1:
            raise Phase13EvaluationError("Block-level evaluation must contain exactly one origin.")
        origin = pd.Timestamp(origins[0]).date()
        if origin in result:
            raise Phase13EvaluationError("Block-level evaluation contains duplicate origins.")
        result[origin] = evaluation
    return result


def _require_same_requested_population(left: pd.DataFrame, right: pd.DataFrame) -> None:
    if (
        not left.loc[:, list(KEY_COLUMNS)]
        .reset_index(drop=True)
        .equals(right.loc[:, list(KEY_COLUMNS)].reset_index(drop=True))
    ):
        raise Phase13EvaluationError("Candidate requested forecast grids differ.")
    if (
        not left["requested_grid_identity"]
        .reset_index(drop=True)
        .equals(right["requested_grid_identity"].reset_index(drop=True))
    ):
        raise Phase13EvaluationError("Candidate requested-grid identities differ.")


def _key_frame(
    frame: pd.DataFrame,
    *,
    name: str,
    grid: RequestedForecastGrid | None,
) -> pd.DataFrame:
    if not isinstance(frame, pd.DataFrame) or not {"Store", "Date"}.issubset(frame.columns):
        raise Phase13EvaluationError(f"{name} must include Store and Date keys.")
    data = frame.copy(deep=True)
    try:
        keys = canonicalize_store_date_keys(data.loc[:, ["Store", "Date"]], name=name)
    except (TypeError, ValueError, OverflowError) as error:
        raise Phase13EvaluationError(f"{name} has invalid Store/Date keys: {error}") from error
    if not keys["Store"].isin(STORE_ROSTER).all():
        raise Phase13EvaluationError(f"{name} contains a Store outside the fixed 1..1115 roster.")
    data["Store"] = keys["Store"].to_numpy(dtype=np.int64)
    data["Date"] = keys["Date"].to_numpy(dtype="datetime64[ns]")
    if "forecast_origin" in data:
        origins = []
        for value in data["forecast_origin"]:
            try:
                timestamp = pd.Timestamp(value)
            except (TypeError, ValueError) as error:
                raise Phase13EvaluationError(f"{name} has an invalid forecast origin.") from error
            if pd.isna(timestamp) or timestamp.tz is not None or timestamp != timestamp.normalize():
                raise Phase13EvaluationError(f"{name} forecast origins must be date-only values.")
            origins.append(timestamp.normalize())
        data["forecast_origin"] = pd.to_datetime(origins)
    elif grid is not None:
        data["forecast_origin"] = pd.Timestamp(grid.origin.value)
    else:
        raise Phase13EvaluationError(f"{name} must include forecast_origin.")
    if grid is not None:
        if not data["forecast_origin"].eq(pd.Timestamp(grid.origin.value)).all():
            raise Phase13EvaluationError(
                f"{name} forecast origins do not match the requested grid."
            )
        if not data["Store"].isin(grid.store_ids).all():
            raise Phase13EvaluationError(f"{name} contains a Store outside the requested grid.")
        if not data["Date"].isin(pd.to_datetime(grid.dates)).all():
            raise Phase13EvaluationError(f"{name} contains a Date outside the requested H14 block.")
    if "horizon" in data:
        horizons = [
            _strict_integer(value, f"{name} horizon", minimum=1, maximum=HORIZON)
            for value in data["horizon"]
        ]
        expected = (data["Date"] - data["forecast_origin"]).dt.days.to_numpy(dtype=np.int64)
        if not np.array_equal(np.asarray(horizons, dtype=np.int64), expected):
            raise Phase13EvaluationError(f"{name} horizon disagrees with forecast origin and Date.")
        data["horizon"] = np.asarray(horizons, dtype=np.int8)
    if data.duplicated(list(KEY_COLUMNS)).any():
        raise Phase13EvaluationError(f"{name} contains duplicate Store/origin/Date keys.")
    return data


def _outcome_frame(frame: pd.DataFrame, *, grid: RequestedForecastGrid) -> pd.DataFrame:
    if not isinstance(frame, pd.DataFrame):
        raise Phase13EvaluationError("revealed_outcomes must be a pandas DataFrame.")
    if "Customers" in frame:
        raise Phase13EvaluationError("Outcome evaluation must not read or use Customers.")
    allowed_columns = {
        "Store",
        "Date",
        "forecast_origin",
        "Sales",
        "Open",
        "actual_sales",
        "source_open",
    }
    unexpected = set(frame.columns).difference(allowed_columns)
    if unexpected:
        raise Phase13EvaluationError(
            "revealed_outcomes contains fields outside its fixed label schema: "
            f"{sorted(unexpected)}."
        )
    if {"Sales", "actual_sales"}.issubset(frame.columns) or {"Open", "source_open"}.issubset(
        frame.columns
    ):
        raise Phase13EvaluationError("revealed_outcomes contains ambiguous duplicate label fields.")
    sales_column = "actual_sales" if "actual_sales" in frame else "Sales"
    open_column = "source_open" if "source_open" in frame else "Open"
    if sales_column not in frame or open_column not in frame:
        raise Phase13EvaluationError("revealed_outcomes requires Sales and source Open labels.")
    data = _key_frame(frame, name="revealed_outcomes", grid=grid)
    actual = _numeric_values(data[sales_column], name="revealed_outcomes Sales", non_negative=True)
    opened = _numeric_values(
        data[open_column], name="revealed_outcomes source Open", non_negative=False
    )
    if not opened.dropna().isin([0, 1]).all():
        raise Phase13EvaluationError("revealed_outcomes source Open must be 0, 1, or missing.")
    result = data.loc[:, list(KEY_COLUMNS)].copy()
    result["actual_sales"] = actual.astype("float64")
    result["source_open"] = opened.astype("float64")
    result["outcome_record_present"] = True
    _require_subset(result, grid, name="revealed outcomes")
    return result


def _require_subset(part: pd.DataFrame, grid: RequestedForecastGrid, *, name: str) -> None:
    allowed = grid.to_frame()
    allowed["forecast_origin"] = pd.Timestamp(grid.origin.value)
    allowed = allowed.loc[:, list(KEY_COLUMNS)]
    check = part.loc[:, list(KEY_COLUMNS)].merge(
        allowed.assign(_requested=True),
        on=list(KEY_COLUMNS),
        how="left",
        validate="one_to_one",
    )
    if check["_requested"].isna().any():
        raise Phase13EvaluationError(f"{name} contain keys outside the requested forecast grid.")


def _require_complete_grid(frame: pd.DataFrame, grid: RequestedForecastGrid, *, name: str) -> None:
    actual_keys = tuple(
        (int(store), pd.Timestamp(origin).date(), pd.Timestamp(day).date())
        for store, origin, day in frame.loc[:, list(KEY_COLUMNS)].itertuples(index=False, name=None)
    )
    expected_keys = tuple((store, grid.origin.value, day) for store, day in grid.keys)
    if actual_keys != expected_keys:
        raise Phase13EvaluationError(f"{name} must equal the complete ordered H14 requested grid.")


def _explicit_boolean(values: pd.Series, name: str) -> pd.Series:
    if (
        values.isna().any()
        or not values.map(lambda value: isinstance(value, (bool, np.bool_))).all()
    ):
        raise Phase13EvaluationError(f"{name} must contain explicit Boolean values.")
    return values.astype(bool)


def _numeric_values(values: pd.Series, *, name: str, non_negative: bool) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    if values.notna().ne(numeric.notna()).any():
        raise Phase13EvaluationError(f"{name} must be numeric or missing.")
    actual = numeric.dropna().to_numpy(dtype=np.float64)
    if not np.isfinite(actual).all() or (non_negative and (actual < 0).any()):
        qualifier = "finite and non-negative" if non_negative else "finite"
        raise Phase13EvaluationError(f"{name} must be {qualifier} when present.")
    return numeric.astype("float64")


def _strict_integer(value: object, name: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, (bool, np.bool_)):
        raise Phase13EvaluationError(f"{name} must be an integer in {minimum}..{maximum}.")
    if isinstance(value, Integral):
        integer = int(value)
    elif isinstance(value, Real) and np.isfinite(value) and float(value).is_integer():
        integer = int(value)
    else:
        raise Phase13EvaluationError(f"{name} must be an integer in {minimum}..{maximum}.")
    if not minimum <= integer <= maximum:
        raise Phase13EvaluationError(f"{name} must be an integer in {minimum}..{maximum}.")
    return integer


def _evaluation_states(records: pd.DataFrame) -> pd.Series:
    states = pd.Series("ineligible", index=records.index, dtype="object")
    states.loc[~records["outcome_record_present"]] = "missing_outcome"
    states.loc[records["outcome_record_present"] & records["source_open"].isna()] = (
        "unknown_source_open"
    )
    states.loc[records["source_open"].notna() & records["actual_sales"].isna()] = "missing_sales"
    states.loc[records["source_open"].eq(0) & records["actual_sales"].notna()] = "closed_label"
    eligible = records["source_open"].eq(1) & records["actual_sales"].notna()
    states.loc[eligible & ~records["forecast_available"]] = "missing_forecast"
    states.loc[eligible & records["forecast_available"]] = "evaluated"
    return states


def _seasonal_naive_model_identity(grid: RequestedForecastGrid, history_identity: str) -> str:
    payload = {
        "model": CANDIDATE_IDS[0],
        "recipe_identity": _SEASONAL_NAIVE_RECIPE_ID,
        "origin": grid.origin.value.isoformat(),
        "grid_identity": grid.identity,
        "recursive_history_identity": history_identity,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _identity_by_origin(records: pd.DataFrame, column: str) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for origin, part in records.groupby("forecast_origin", sort=True):
        values = part[column].drop_duplicates()
        if len(values) != 1:
            raise Phase13EvaluationError(f"Pooled {column} is inconsistent within an origin.")
        value = values.iloc[0]
        result[pd.Timestamp(origin).date().isoformat()] = None if pd.isna(value) else str(value)
    return result


def _same_nullable_values(left: pd.Series, right: pd.Series) -> bool:
    both_missing = left.isna() & right.isna()
    both_present_equal = left.notna() & right.notna() & left.eq(right)
    return bool((both_missing | both_present_equal).all())


def _same_scalar(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, (int, float, np.integer, np.floating)) and isinstance(
        right, (int, float, np.integer, np.floating)
    ):
        return bool(np.isclose(left, right, rtol=0.0, atol=1e-12, equal_nan=True))
    return left == right
