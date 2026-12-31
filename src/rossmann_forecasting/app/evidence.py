"""Verified local EDA and historical-monitoring evidence views."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from rossmann_forecasting.data.paths import repository_root

F03_RUN_ID = "f03-dev-20261229"
F03_STL_MANIFEST_SHA256 = "a1b848c5be7618c60f800b741418a1241c42e8f5e5e0c54acd6673a3396221fc"
F03_METADATA_MANIFEST_SHA256 = "cfbe298ad05db1fd926abb96f188a273fce726bdd85ac511de26eccdd9bf4ad1"
F03C_RUN_ID = "f03c-dev-20261230-rerun"
F03C_MANIFEST_SHA256 = "78e3521e8b6c2e8eb877c63a3052712130e45f902aef05405e0dd45a0b3e2583"
F02_EDA_RUN_ID = "f03-f08-synthetic-eda-20261229"
F02_EDA_MANIFEST_SHA256 = "1f77961c27d8d44f2e64e49729d14c2fd550367484da4ed7d4a687f0bc4e0d73"
MONITORING_MANIFEST_SHA256 = "429f621c03bb2bb3a44bb7d6093064a93585d915c86bbee7d0173a4aa28c865e"
_METADATA_DIMENSIONS = {"Promo", "StoreType", "Assortment", "StateHoliday", "SchoolHoliday"}
_SCENARIO_DIMENSIONS = _METADATA_DIMENSIONS | {"all", "horizon", "horizon_block", "iso_weekday"}
_SCENARIO_SCOPES = {"pooled", "origin"}
_SCENARIO_GROUP_FIELDS = (
    "scope",
    "validation_window",
    "forecast_origin",
    "dimension",
    "level_status",
    "level_value",
)
_F03C_FAMILIES = {
    "calendar_closure",
    "coupled_peak_delay",
    "demand_slump",
    "long_lead_low_stock",
    "promo_peak",
    "synthetic_base",
    "trend_ramp",
    "zero_turnover",
}


class LocalEvidenceUnavailable(RuntimeError):
    """Raised when a pinned local descriptive artifact is missing or changed."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _records_with_json_nulls(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Keep source-missing CSV values as JSON nulls; json_safe still rejects infinities."""
    return frame.astype(object).where(pd.notna(frame), None).to_dict(orient="records")


def _read_pinned_manifest(path: Path, expected_sha256: str) -> dict[str, Any]:
    try:
        if not path.is_file() or _sha256(path) != expected_sha256:
            raise ValueError("Manifest hash mismatch.")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("Manifest root is not an object.")
        return manifest
    except Exception as error:
        raise LocalEvidenceUnavailable(
            "The local evidence manifest is unavailable or invalid."
        ) from error


def _verified_csv(
    directory: Path,
    manifest: dict[str, Any],
    filename: str,
    *,
    output_map: str,
) -> pd.DataFrame:
    try:
        outputs = manifest[output_map]
        if isinstance(outputs, list):
            identity = next(item for item in outputs if item.get("path") == filename)
            expected_size = identity["bytes"]
            expected_hash = identity["sha256"]
        else:
            identity = outputs[filename]
            if isinstance(identity, str):
                expected_size = None
                expected_hash = identity
            else:
                expected_size = identity["bytes"]
                expected_hash = identity["sha256"]
        path = directory / filename
        if (
            not path.is_file()
            or (expected_size is not None and path.stat().st_size != expected_size)
            or _sha256(path) != expected_hash
        ):
            raise ValueError("Output file identity mismatch.")
        return pd.read_csv(path, low_memory=False)
    except Exception as error:
        raise LocalEvidenceUnavailable(
            "A local evidence table is unavailable or invalid."
        ) from error


def _stl_serial_diagnostics(selected: pd.DataFrame) -> tuple[dict[str, Any], dict[str, Any]]:
    sales = selected["ObservedSales"].astype("float64")
    values = sales.to_numpy(copy=False)
    acf_rows: list[dict[str, Any]] = []
    for lag in range(1, min(28, len(sales) - 1) + 1):
        correlation = pd.Series(values[:-lag]).corr(pd.Series(values[lag:]))
        acf_rows.append(
            {
                "lag": lag,
                "autocorrelation": None if pd.isna(correlation) else float(correlation),
                "pairs": len(sales) - lag,
            }
        )
    residual = selected["Residual"].astype("float64")
    lower_quartile, upper_quartile = residual.quantile([0.25, 0.75]).tolist()
    interquartile_range = float(upper_quartile - lower_quartile)
    lower_fence = float(lower_quartile - 1.5 * interquartile_range)
    upper_fence = float(upper_quartile + 1.5 * interquartile_range)
    unusual = selected.loc[residual.lt(lower_fence) | residual.gt(upper_fence)].copy()
    unusual["Direction"] = unusual["Residual"].map(
        lambda value: "high" if float(value) > upper_fence else "low"
    )
    unusual = unusual.sort_values("Residual", key=lambda values: values.abs(), ascending=False)
    candidates = unusual.loc[:, ["Date", "ObservedSales", "Residual", "Direction"]]
    return (
        {
            "method": (
                "Pearson autocorrelation of observed Sales; no detrending or seasonal removal"
            ),
            "rows": acf_rows,
            "interpretation": (
                "Descriptive autocorrelation for 112 contiguous development observations; "
                "trend and weekly structure contribute to these values."
            ),
        },
        {
            "method": "Tukey 1.5-IQR screen on robust STL residuals",
            "lower_fence": lower_fence,
            "upper_fence": upper_fence,
            "candidate_count": int(len(candidates)),
            "candidates": candidates.to_dict(orient="records"),
            "interpretation": (
                "Review candidates only; the screen does not classify source Sales as errors "
                "or remove observations."
            ),
        },
    )


class LocalEvidenceRuntime:
    """Load only the fixed local output runs recorded in the F03/F02 manifests."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or repository_root()).resolve()

    def stl_components(self, store_id: int) -> dict[str, Any]:
        if store_id not in (1, 2, 3):
            raise ValueError("The current local STL evidence covers Stores 1, 2, and 3.")
        directory = self.root / "reports/generated/f03_local" / F03_RUN_ID / "stl"
        manifest = _read_pinned_manifest(directory / "manifest.json", F03_STL_MANIFEST_SHA256)
        frame = _verified_csv(directory, manifest, "components.csv", output_map="outputs")
        selected = frame.loc[frame["Store"].eq(store_id)].sort_values("Date", kind="mergesort")
        if len(selected) != 112 or selected["Date"].max() > "2015-07-03":
            raise LocalEvidenceUnavailable("The local STL component population changed.")
        rows = selected.to_dict(orient="records")
        autocorrelation, residual_outliers = _stl_serial_diagnostics(selected)
        return {
            "state": "available",
            "store_id": store_id,
            "method": "robust_weekly_STL",
            "period_days": 7,
            "observations": len(rows),
            "start_date": rows[0]["Date"],
            "end_date": rows[-1]["Date"],
            "interpretation": (
                "retrospective development-only decomposition; not a forecast or causal estimate"
            ),
            "autocorrelation": autocorrelation,
            "residual_outlier_screen": residual_outliers,
            "rows": rows,
        }

    def metadata_scenarios(
        self,
        *,
        dimension: str,
        scope: str,
        candidate_id: str | None = None,
        validation_window: str | None = None,
        horizon: int | None = None,
        limit: int = 200,
    ) -> dict[str, Any]:
        if dimension not in _SCENARIO_DIMENSIONS or scope not in _SCENARIO_SCOPES:
            raise ValueError("The requested metadata comparison dimension or scope is unsupported.")
        if horizon is not None and dimension != "horizon":
            raise ValueError("The horizon filter is supported only for the horizon dimension.")
        directory = (
            self.root
            / "reports/generated/f03_local"
            / F03_RUN_ID
            / "metadata-horizon-mape-20261230-v3"
        )
        manifest = _read_pinned_manifest(directory / "manifest.json", F03_METADATA_MANIFEST_SHA256)
        if manifest.get("maximum_target_date") != "2015-07-03":
            raise LocalEvidenceUnavailable("Metadata evidence crosses the development cutoff.")
        frame = _verified_csv(directory, manifest, "metrics.csv", output_map="outputs")
        support = _verified_csv(directory, manifest, "support.csv", output_map="outputs")
        coverage = _verified_csv(directory, manifest, "forecast_coverage.csv", output_map="outputs")
        mape = _verified_csv(directory, manifest, "mape.csv", output_map="outputs")
        selected = frame.loc[frame["dimension"].eq(dimension) & frame["scope"].eq(scope)]
        mape_selected = mape.loc[mape["dimension"].eq(dimension) & mape["scope"].eq(scope)]
        if candidate_id is not None:
            selected = selected.loc[selected["candidate_id"].eq(candidate_id)]
            mape_selected = mape_selected.loc[mape_selected["candidate_id"].eq(candidate_id)]
        if validation_window is not None:
            selected = selected.loc[selected["validation_window"].eq(validation_window)]
            mape_selected = mape_selected.loc[
                mape_selected["validation_window"].eq(validation_window)
            ]
        if horizon is not None:
            level_value = f"H{horizon}"
            selected = selected.loc[selected["level_value"].eq(level_value)]
            mape_selected = mape_selected.loc[mape_selected["level_value"].eq(level_value)]
        mape_selected = mape_selected.rename(
            columns={
                "common_rows": "mape_common_rows",
                "mape_rows": "mape_positive_actual_rows",
                "zero_actual_rows_excluded": "mape_zero_actual_rows_excluded",
                "unavailable_reason": "mape_unavailable_reason",
            }
        )
        if not selected.empty:
            selected = selected.merge(
                support[
                    [
                        *_SCENARIO_GROUP_FIELDS,
                        "observed_target_rows",
                        "open_label_rows",
                        "three_way_common_rows",
                    ]
                ],
                on=list(_SCENARIO_GROUP_FIELDS),
                how="left",
                validate="many_to_one",
            )
            selected = selected.merge(
                coverage[
                    [
                        *_SCENARIO_GROUP_FIELDS,
                        "candidate_id",
                        "forecast_available_rows",
                        "forecast_unavailable_rows",
                        "standalone_eligible_rows",
                        "raw_forecast_coverage_rate",
                        "open_label_forecast_coverage_rate",
                        "common_open_label_coverage_rate",
                    ]
                ],
                on=[*_SCENARIO_GROUP_FIELDS, "candidate_id"],
                how="left",
                validate="one_to_one",
            )
        if not selected.empty and not mape_selected.empty:
            selected = selected.merge(
                mape_selected[
                    [
                        *_SCENARIO_GROUP_FIELDS,
                        "candidate_id",
                        "mape_common_rows",
                        "mape_positive_actual_rows",
                        "mape_zero_actual_rows_excluded",
                        "mape_percent",
                        "mape_unavailable_reason",
                    ]
                ],
                on=[*_SCENARIO_GROUP_FIELDS, "candidate_id"],
                how="left",
                validate="one_to_one",
            )
        selected = selected.head(limit)
        rows = selected.astype(object).where(pd.notna(selected), None).to_dict(orient="records")
        return {
            "state": "available" if not selected.empty else "empty",
            "dimension": dimension,
            "scope": scope,
            "rows": rows,
            "observed_membership_keys": manifest["observed_membership_keys"],
            "common_eligible_rows": manifest["three_way_common_eligible_metric_rows"],
            "maximum_target_date": manifest["maximum_target_date"],
            "interpretation": (
                "retrospective metadata grouping; not a causal effect or "
                "origin-availability assertion"
            ),
        }

    def synthetic_context(self) -> dict[str, Any]:
        directory = self.root / "reports/generated/synthetic_context_eda" / F02_EDA_RUN_ID
        manifest = _read_pinned_manifest(directory / "manifest.json", F02_EDA_MANIFEST_SHA256)
        frame = _verified_csv(
            directory,
            manifest,
            "weather_perishability_crosstab.csv",
            output_map="output_file_sha256",
        )
        return {
            "state": "available",
            "store_count": manifest["summary"]["store_count"],
            "seed": manifest["input_artifact"]["seed"],
            "cross_tab": frame.to_dict(orient="records"),
            "interpretation": (
                "synthetic Store-context assumptions; not observed Rossmann attributes or "
                "causal effects"
            ),
        }

    def cross_model_inventory(self, family: str | None = None) -> dict[str, Any]:
        """Return the pinned F03-C matched, synthetic point-only inventory comparison."""
        if family is not None and family not in _F03C_FAMILIES:
            raise ValueError("The requested synthetic operating family is unsupported.")
        directory = self.root / "reports/generated/f03c_local" / F03C_RUN_ID
        manifest = _read_pinned_manifest(directory / "manifest.json", F03C_MANIFEST_SHA256)
        assumptions = manifest.get("paired_assumptions", {})
        if (
            manifest.get("schema_version") != "f03-c-matched-point-only-inventory-v1"
            or manifest.get("execution_scope") != "local_development_synthetic_only"
            or manifest.get("phase7_population")
            != {"common_eligible_rows": 38553, "membership_rows": 46830}
            or manifest.get("phase7_candidates")
            != [
                "seasonal_naive",
                "holt_winters_additive_weekly",
                "global_lightgbm_gbdt_regression_l1",
            ]
            or assumptions.get("synthetic_scenario_draws") != 80
            or assumptions.get("uncertainty_buffer_value") != 0.0
            or assumptions.get("same_scenario_draws_and_open_schedule") is not True
            or assumptions.get("same_initial_inventory_lead_time_and_cost_inputs") is not True
        ):
            raise LocalEvidenceUnavailable("The local F03-C comparison contract changed.")
        comparisons = _verified_csv(
            directory,
            manifest,
            "paired_inventory_comparisons.csv",
            output_map="outputs",
        )
        inventory = _verified_csv(
            directory, manifest, "inventory_metrics.csv", output_map="outputs"
        )
        forecast = _verified_csv(directory, manifest, "forecast_metrics.csv", output_map="outputs")
        support = _verified_csv(directory, manifest, "episode_support.csv", output_map="outputs")
        if family is not None:
            comparisons = comparisons.loc[comparisons["family"].eq(family)]
            inventory = inventory.loc[inventory["family"].eq(family)]
            support = support.loc[support["family"].eq(family)]
        for frame in (comparisons, inventory, forecast, support):
            if frame.empty:
                raise LocalEvidenceUnavailable("The pinned F03-C comparison is incomplete.")
        if not support["matched_complete_episodes"].eq(11150).all():
            raise LocalEvidenceUnavailable("The pinned F03-C episode support changed.")

        def clean(frame: pd.DataFrame) -> list[dict[str, Any]]:
            return frame.astype(object).where(pd.notna(frame), None).to_dict(orient="records")

        return {
            "state": "available",
            "run_id": F03C_RUN_ID,
            "families": sorted(_F03C_FAMILIES),
            "family": family,
            "forecast_metrics": clean(forecast),
            "paired_comparisons": clean(comparisons),
            "inventory_metrics": clean(inventory),
            "episode_support": clean(support),
            "uncertainty_buffer_value": 0.0,
            "synthetic_scenario_draws": 80,
            "interpretation": (
                "matched synthetic retail-turnover diagnostic; not physical inventory, "
                "observed Rossmann stock, realized savings, or a nominal service guarantee"
            ),
            "limitation": (
                "The full Phase 10 input verifier is unavailable because its legacy pinned "
                "Phase 7 paired_forecasts.parquet input is absent. Phase 7 candidate artifacts "
                "and exact Phase 9 inputs were independently verified for this point-only run."
            ),
        }

    def monitoring_replay(self) -> dict[str, Any]:
        base = self.root / "reports/generated/development_monitoring"
        try:
            pointer = json.loads((base / "current.json").read_text(encoding="utf-8"))
            execution_id = pointer["execution_id"]
            if (
                pointer.get("schema_version") != "development_replay_monitoring_current_v1"
                or re.fullmatch(r"\d{8}T\d{6}\.\d{6}Z", execution_id, re.ASCII) is None
            ):
                raise ValueError("Invalid monitoring pointer.")
            directory = base / execution_id
            manifest = _read_pinned_manifest(
                directory / "manifest.json", MONITORING_MANIFEST_SHA256
            )
            if (
                manifest.get("execution_id") != execution_id
                or manifest.get("configuration", {}).get("current_end") != "2015-07-03"
                or manifest.get("input_artifacts", {}).get("final_holdout_outcomes_read_or_hashed")
                is not False
            ):
                raise ValueError("Monitoring artifact is outside the approved replay boundary.")
        except LocalEvidenceUnavailable:
            raise
        except Exception as error:
            raise LocalEvidenceUnavailable(
                "The local monitoring replay is unavailable or invalid."
            ) from error
        summary_path = "monitoring_summary.json"
        performance = _verified_csv(
            directory, manifest, "monitoring_performance.csv", output_map="output_file_identity"
        )
        alerts = _verified_csv(
            directory, manifest, "monitoring_alerts.csv", output_map="output_file_identity"
        )
        quality = _verified_csv(
            directory, manifest, "monitoring_data_quality.csv", output_map="output_file_identity"
        )
        store_performance = _verified_csv(
            directory, manifest, "monitoring_stores.csv", output_map="output_file_identity"
        )
        distributions = _verified_csv(
            directory, manifest, "monitoring_distributions.csv", output_map="output_file_identity"
        )
        summary_file = directory / summary_path
        expected = manifest["output_file_identity"][summary_path]
        if (
            not summary_file.is_file()
            or summary_file.stat().st_size != expected["bytes"]
            or _sha256(summary_file) != expected["sha256"]
        ):
            raise LocalEvidenceUnavailable("The monitoring summary identity changed.")
        summary = json.loads(summary_file.read_text(encoding="utf-8"))
        daily = performance.loc[
            performance["metric_scope"].eq("daily") & performance["period"].eq("current")
        ].copy()
        daily["window_end_date"] = daily["window_end_date"].astype(str)
        dates = sorted(daily["window_end_date"].unique().tolist())
        current_alerts = alerts.loc[alerts["evaluation_date"].isin(dates)]
        return {
            "state": "available",
            "mode": "historical_development_replay",
            "execution_id": execution_id,
            "start_date": dates[0] if dates else None,
            "end_date": dates[-1] if dates else None,
            "dates": dates,
            "performance": _records_with_json_nulls(performance),
            "alerts": _records_with_json_nulls(current_alerts),
            "data_quality": _records_with_json_nulls(quality),
            "store_count": int(store_performance["Store"].nunique()),
            "distributions": _records_with_json_nulls(distributions),
            "summary": {
                "data_quality": summary["data_quality"],
                "distribution_monitoring": summary["distribution_monitoring"],
                "human_review_policy": summary["human_review_policy"],
            },
            "interpretation": (
                "precomputed retrospective development replay; no live production feed"
            ),
        }

    def monitoring_store_performance(self, store_id: int) -> dict[str, Any]:
        """Return only one Store's rows for the bounded historical replay detail view."""
        base = self.root / "reports/generated/development_monitoring"
        try:
            pointer = json.loads((base / "current.json").read_text(encoding="utf-8"))
            execution_id = pointer["execution_id"]
            if (
                pointer.get("schema_version") != "development_replay_monitoring_current_v1"
                or re.fullmatch(r"\d{8}T\d{6}\.\d{6}Z", execution_id, re.ASCII) is None
            ):
                raise ValueError("Invalid monitoring pointer.")
            directory = base / execution_id
            manifest = _read_pinned_manifest(
                directory / "manifest.json", MONITORING_MANIFEST_SHA256
            )
            if (
                manifest.get("execution_id") != execution_id
                or manifest.get("configuration", {}).get("current_end") != "2015-07-03"
                or manifest.get("input_artifacts", {}).get("final_holdout_outcomes_read_or_hashed")
                is not False
            ):
                raise ValueError("Monitoring artifact is outside the approved replay boundary.")
            stores = _verified_csv(
                directory,
                manifest,
                "monitoring_stores.csv",
                output_map="output_file_identity",
            )
        except LocalEvidenceUnavailable:
            raise
        except Exception as error:
            raise LocalEvidenceUnavailable(
                "The local monitoring replay is unavailable or invalid."
            ) from error
        selected = stores.loc[stores["Store"].eq(store_id)]
        return {
            "state": "available",
            "execution_id": execution_id,
            "store_id": store_id,
            "rows": _records_with_json_nulls(selected),
        }
