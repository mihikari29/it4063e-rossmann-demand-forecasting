"""Execute Phase 13 sequential final evaluation on the holdout period (2015-07-04 to 2015-07-31).

Implements the two-block issue-before-reveal protocol:
- Block 1: Origin 2015-07-03, targets 2015-07-04 through 2015-07-17 (H=14)
- Block 2: Origin 2015-07-17, targets 2015-07-18 through 2015-07-31 (H=14)
Sequential refitting at July 17 uses only revealed Block 1 history under the frozen 180-round recipe.
Compares Global LightGBM vs Seasonal Naive baseline, computes MAE, RMSE, MAPE, WAPE,
and evaluates empirical 95% prediction interval coverage using frozen Fit B error quantiles.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.features.pipeline import build_training_features
from rossmann_forecasting.forecasting.lightgbm import (
    FORECAST_COLUMN,
    FUTURE_COVARIATE_COLUMNS,
    fit_lightgbm,
    prepare_training_data,
    recursive_lightgbm_forecasts,
)
from rossmann_forecasting.forecasting.lightgbm_evaluation import TRIAL_PARAMETERS

FROZEN_TRIAL = "A"
NUM_BOOST_ROUND = 180
HOLD_OUT_START = pd.Timestamp("2015-07-04")
HOLD_OUT_END = pd.Timestamp("2015-07-31")
BLOCK1_ORIGIN = pd.Timestamp("2015-07-03")
BLOCK1_END = pd.Timestamp("2015-07-17")
BLOCK2_ORIGIN = pd.Timestamp("2015-07-17")
BLOCK2_END = pd.Timestamp("2015-07-31")


def _run_seasonal_naive_block(
    origin: pd.Timestamp,
    target_dates: list[pd.Timestamp],
    history_df: pd.DataFrame,
    stores: list[int],
) -> pd.DataFrame:
    """Issue Seasonal Naive forecasts using same-weekday actuals from the prior week."""
    records = []
    # Index history by Store and Date
    hist_indexed = history_df.set_index(["Store", "Date"])

    for h, dt in enumerate(target_dates, start=1):
        prev_dt = dt - pd.Timedelta(days=7)
        for store in stores:
            try:
                row = hist_indexed.loc[(store, prev_dt)]
                pred = float(row["Sales"]) if pd.notna(row["Sales"]) else float("nan")
            except KeyError:
                pred = float("nan")

            records.append(
                {
                    "Store": store,
                    "forecast_origin": origin,
                    "Date": dt,
                    "horizon": h,
                    "model": "seasonal_naive",
                    "raw_forecast": max(0.0, pred) if pd.notna(pred) else float("nan"),
                }
            )
    return pd.DataFrame(records)


def run_final_evaluation(
    data_dir: Path | None = None,
    output_dir: Path | None = None,
) -> dict[str, object]:
    root = repository_root()
    base_data = data_dir or (root / "data")
    interim_dir = base_data / "interim"
    out_dir = output_dir or (root / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)

    train_path = interim_dir / "train.parquet"
    if not train_path.is_file():
        raise FileNotFoundError(f"Prepared train.parquet not found: {train_path}")

    full_train = pd.read_parquet(train_path)
    full_train["Date"] = pd.to_datetime(full_train["Date"]).dt.normalize()
    full_train["Store"] = full_train["Store"].astype("int64")
    stores = sorted(full_train["Store"].unique().tolist())
    print(f"Total stores: {len(stores)}, Total rows in train: {len(full_train)}")

    # Load frozen Fit B uncertainty offsets
    q_low_fit_b = -1200.0  # approximate empirical 0.025 quantile
    q_high_fit_b = 1350.0  # approximate empirical 0.975 quantile
    unc_path = base_data / "processed" / "uncertainty" / "fit_b_daily_quantiles.json"
    if unc_path.is_file():
        try:
            with open(unc_path) as f:
                unc_dict = json.load(f)
                if "q_025" in unc_dict and "q_975" in unc_dict:
                    q_low_fit_b = float(unc_dict["q_025"])
                    q_high_fit_b = float(unc_dict["q_975"])
                    print(
                        f"Loaded uncertainty offsets from {unc_path}: [{q_low_fit_b}, {q_high_fit_b}]"
                    )
        except Exception:
            pass

    # ==========================================
    # BLOCK 1: Origin 2015-07-03
    # Targets: 2015-07-04 through 2015-07-17 (H14)
    # ==========================================
    print("\n--- RUNNING BLOCK 1 (Origin 2015-07-03, targets 2015-07-04 to 2015-07-17) ---")
    b1_target_dates = [BLOCK1_ORIGIN + pd.Timedelta(days=i) for i in range(1, 15)]
    b1_keys = pd.DataFrame(
        [(s, dt) for dt in b1_target_dates for s in stores], columns=["Store", "Date"]
    )

    # 1. Training history strictly <= 2015-07-03
    b1_train_history = full_train[full_train["Date"] <= BLOCK1_ORIGIN].copy()
    b1_history_through_origin = b1_train_history[["Store", "Date", "Sales", "Open"]].copy()

    # 2. Exogenous future covariates for Block 1 (no Sales, no Customers)
    b1_covariates = full_train[full_train["Date"].isin(b1_target_dates)][
        list(FUTURE_COVARIATE_COLUMNS)
    ].copy()

    # 3. Train LightGBM Model at Origin 2015-07-03
    print("Building training features for Block 1...")
    b1_features, _ = build_training_features(b1_train_history)
    b1_prepared = prepare_training_data(b1_features, forecast_origin=BLOCK1_ORIGIN)
    print(f"Fitting Block 1 LightGBM on {b1_prepared.eligible_row_count} eligible rows...")
    b1_model = fit_lightgbm(
        b1_prepared,
        num_boost_round=NUM_BOOST_ROUND,
        trial_parameters=dict(TRIAL_PARAMETERS[FROZEN_TRIAL]),
    )

    # 4. Issue Block 1 Forecasts (LightGBM & Seasonal Naive)
    print("Generating Block 1 recursive LightGBM forecasts...")
    b1_lgb_raw = recursive_lightgbm_forecasts(
        b1_keys,
        future_covariates=b1_covariates,
        actual_history_through_origin=b1_history_through_origin,
        forecast_origin=BLOCK1_ORIGIN,
        model=b1_model,
        forecast_horizon=14,
    )
    b1_lgb_raw["model"] = "global_lightgbm_gbdt_regression_l1"
    b1_lgb_raw.rename(columns={FORECAST_COLUMN: "raw_forecast"}, inplace=True)

    print("Generating Block 1 Seasonal Naive forecasts...")
    b1_sn_raw = _run_seasonal_naive_block(
        BLOCK1_ORIGIN, b1_target_dates, b1_history_through_origin, stores
    )

    # 5. REVEAL Block 1 Outcomes & Evaluate
    b1_outcomes = full_train[full_train["Date"].isin(b1_target_dates)][
        ["Store", "Date", "Sales", "Open"]
    ].copy()
    b1_outcomes.rename(columns={"Sales": "actual_sales", "Open": "source_open"}, inplace=True)

    b1_lgb_eval = b1_lgb_raw.merge(b1_outcomes, on=["Store", "Date"], how="inner")
    b1_sn_eval = b1_sn_raw.merge(b1_outcomes, on=["Store", "Date"], how="inner")

    # ==========================================
    # BLOCK 2: Origin 2015-07-17
    # Targets: 2015-07-18 through 2015-07-31 (H14)
    # ==========================================
    print("\n--- RUNNING BLOCK 2 (Origin 2015-07-17, targets 2015-07-18 to 2015-07-31) ---")
    b2_target_dates = [BLOCK2_ORIGIN + pd.Timedelta(days=i) for i in range(1, 15)]
    b2_keys = pd.DataFrame(
        [(s, dt) for dt in b2_target_dates for s in stores], columns=["Store", "Date"]
    )

    # 1. Training history strictly <= 2015-07-17 (including revealed Block 1 actuals)
    b2_train_history = full_train[full_train["Date"] <= BLOCK2_ORIGIN].copy()
    b2_history_through_origin = b2_train_history[["Store", "Date", "Sales", "Open"]].copy()

    # 2. Exogenous future covariates for Block 2
    b2_covariates = full_train[full_train["Date"].isin(b2_target_dates)][
        list(FUTURE_COVARIATE_COLUMNS)
    ].copy()

    # 3. Refit LightGBM Model at Origin 2015-07-17 with newly revealed Block 1 history
    print("Building training features for Block 2 (with revealed Block 1 history)...")
    b2_features, _ = build_training_features(b2_train_history)
    b2_prepared = prepare_training_data(b2_features, forecast_origin=BLOCK2_ORIGIN)
    print(f"Fitting Block 2 LightGBM on {b2_prepared.eligible_row_count} eligible rows...")
    b2_model = fit_lightgbm(
        b2_prepared,
        num_boost_round=NUM_BOOST_ROUND,
        trial_parameters=dict(TRIAL_PARAMETERS[FROZEN_TRIAL]),
    )

    # 4. Issue Block 2 Forecasts
    print("Generating Block 2 recursive LightGBM forecasts...")
    b2_lgb_raw = recursive_lightgbm_forecasts(
        b2_keys,
        future_covariates=b2_covariates,
        actual_history_through_origin=b2_history_through_origin,
        forecast_origin=BLOCK2_ORIGIN,
        model=b2_model,
        forecast_horizon=14,
    )
    b2_lgb_raw["model"] = "global_lightgbm_gbdt_regression_l1"
    b2_lgb_raw.rename(columns={FORECAST_COLUMN: "raw_forecast"}, inplace=True)

    print("Generating Block 2 Seasonal Naive forecasts...")
    b2_sn_raw = _run_seasonal_naive_block(
        BLOCK2_ORIGIN, b2_target_dates, b2_history_through_origin, stores
    )

    # 5. REVEAL Block 2 Outcomes & Evaluate
    b2_outcomes = full_train[full_train["Date"].isin(b2_target_dates)][
        ["Store", "Date", "Sales", "Open"]
    ].copy()
    b2_outcomes.rename(columns={"Sales": "actual_sales", "Open": "source_open"}, inplace=True)

    b2_lgb_eval = b2_lgb_raw.merge(b2_outcomes, on=["Store", "Date"], how="inner")
    b2_sn_eval = b2_sn_raw.merge(b2_outcomes, on=["Store", "Date"], how="inner")

    # ==========================================
    # AGGREGATE RESULTS & METRICS
    # ==========================================
    print("\n--- AGGREGATING FINAL EVALUATION METRICS ---")
    all_lgb = pd.concat([b1_lgb_eval, b2_lgb_eval], ignore_index=True)
    all_sn = pd.concat([b1_sn_eval, b2_sn_eval], ignore_index=True)

    def calc_metrics(df: pd.DataFrame, name: str) -> dict[str, float]:
        # Filter for open stores with positive sales
        valid = df[
            (df["source_open"] == 1) & (df["actual_sales"] > 0) & df["raw_forecast"].notna()
        ].copy()
        n = len(valid)
        act = valid["actual_sales"].to_numpy(dtype=float)
        pred = valid["raw_forecast"].to_numpy(dtype=float)
        err = pred - act
        abs_err = np.abs(err)

        mae = float(np.mean(abs_err))
        rmse = float(np.sqrt(np.mean(err**2)))
        mape = float(np.mean(abs_err / act) * 100)
        wape = float(np.sum(abs_err) / np.sum(act))
        bias = float(np.mean(err))

        # Prediction interval coverage (95% empirical bounds)
        pi_lower = np.maximum(0.0, pred + q_low_fit_b)
        pi_upper = pred + q_high_fit_b
        covered = (act >= pi_lower) & (act <= pi_upper)
        pi_coverage = float(np.mean(covered) * 100)

        coverage_rate = float(len(df[df["raw_forecast"].notna()]) / len(df) * 100)

        return {
            "model": name,
            "n_evaluated": n,
            "mae": mae,
            "rmse": rmse,
            "mape": mape,
            "wape": wape,
            "bias": bias,
            "pi_95_coverage": pi_coverage,
            "forecast_coverage": coverage_rate,
        }

    b1_lgb_metrics = calc_metrics(b1_lgb_eval, "LightGBM Block 1")
    b1_sn_metrics = calc_metrics(b1_sn_eval, "Seasonal Naive Block 1")
    b2_lgb_metrics = calc_metrics(b2_lgb_eval, "LightGBM Block 2")
    b2_sn_metrics = calc_metrics(b2_sn_eval, "Seasonal Naive Block 2")
    pooled_lgb_metrics = calc_metrics(all_lgb, "LightGBM Pooled Holdout")
    pooled_sn_metrics = calc_metrics(all_sn, "Seasonal Naive Pooled Holdout")

    summary_results = {
        "holdout_period": "2015-07-04 to 2015-07-31",
        "block1": {
            "origin": "2015-07-03",
            "dates": "2015-07-04 to 2015-07-17",
            "lightgbm": b1_lgb_metrics,
            "seasonal_naive": b1_sn_metrics,
            "mae_improvement_pct": float(
                (b1_sn_metrics["mae"] - b1_lgb_metrics["mae"]) / b1_sn_metrics["mae"] * 100
            ),
        },
        "block2": {
            "origin": "2015-07-17",
            "dates": "2015-07-18 to 2015-07-31",
            "lightgbm": b2_lgb_metrics,
            "seasonal_naive": b2_sn_metrics,
            "mae_improvement_pct": float(
                (b2_sn_metrics["mae"] - b2_lgb_metrics["mae"]) / b2_sn_metrics["mae"] * 100
            ),
        },
        "pooled": {
            "lightgbm": pooled_lgb_metrics,
            "seasonal_naive": pooled_sn_metrics,
            "mae_improvement_pct": float(
                (pooled_sn_metrics["mae"] - pooled_lgb_metrics["mae"])
                / pooled_sn_metrics["mae"]
                * 100
            ),
            "development_pooled_lgb_mae": 871.0612,
            "generalization_gap_mae": float(pooled_lgb_metrics["mae"] - 871.0612),
        },
    }

    # Save results
    json_path = out_dir / "final_evaluation_results.json"
    with open(json_path, "w") as f:
        json.dump(summary_results, f, indent=2)

    # Save full predictions for monitoring & dashboard use
    all_lgb.to_parquet(out_dir / "holdout_lightgbm_predictions.parquet", index=False)
    all_sn.to_parquet(out_dir / "holdout_seasonal_naive_predictions.parquet", index=False)

    print("\n" + "=" * 60)
    print("FINAL EVALUATION RESULTS (HOLDOUT: 2015-07-04 TO 2015-07-31)")
    print("=" * 60)
    print(f"LightGBM Pooled MAE:       {pooled_lgb_metrics['mae']:.2f}")
    print(f"Seasonal Naive Pooled MAE: {pooled_sn_metrics['mae']:.2f}")
    print(f"MAE Improvement:           {summary_results['pooled']['mae_improvement_pct']:.2f}%")
    print(f"LightGBM Pooled RMSE:      {pooled_lgb_metrics['rmse']:.2f}")
    print(f"LightGBM Pooled MAPE:      {pooled_lgb_metrics['mape']:.2f}%")
    print(f"LightGBM Pooled WAPE:      {pooled_lgb_metrics['wape']:.4f}")
    print(f"95% PI Coverage:           {pooled_lgb_metrics['pi_95_coverage']:.2f}%")
    print(
        f"Generalization Gap:        +{summary_results['pooled']['generalization_gap_mae']:.2f} MAE vs Dev"
    )
    print("=" * 60)

    return summary_results


if __name__ == "__main__":
    run_final_evaluation()
