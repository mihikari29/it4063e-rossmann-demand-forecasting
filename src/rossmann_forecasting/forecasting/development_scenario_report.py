"""Bounded WP1-C reporting from the accepted Phase 7 development artifacts.

This module does not prepare inputs, train models, read mixed-source data, or
use the synthetic-only WP1 fixture serializer. It accepts only the exact cached
development forecast and model-selection artifacts pinned below.
"""

from __future__ import annotations

import argparse
import hashlib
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
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.forecasting.metrics import summarize_forecast_metrics
from rossmann_forecasting.forecasting.model_selection import (
    CANDIDATE_IDS,
    EvidenceReviewRequired,
    validate_candidate_records,
)
from rossmann_forecasting.forecasting.validation import (
    APPROVED_DEVELOPMENT_WINDOWS,
    LAST_DEVELOPMENT_DATE,
)

_CANDIDATE_DIRECTORIES = {
    CANDIDATE_IDS[0]: "seasonal_naive",
    CANDIDATE_IDS[1]: "holt_winters",
    CANDIDATE_IDS[2]: "lightgbm",
}
_MANIFEST_KEYS = {
    CANDIDATE_IDS[0]: "seasonal_naive",
    CANDIDATE_IDS[1]: "holt_winters_additive_weekly",
    CANDIDATE_IDS[2]: "global_lightgbm_gbdt_regression_l1",
}
_MODEL_COMPARISON_PAIRS = (
    (CANDIDATE_IDS[1], CANDIDATE_IDS[0]),
    (CANDIDATE_IDS[2], CANDIDATE_IDS[0]),
    (CANDIDATE_IDS[2], CANDIDATE_IDS[1]),
)
_CANDIDATE_LABELS = {
    CANDIDATE_IDS[0]: "Seasonal Naive",
    CANDIDATE_IDS[1]: "Holt-Winters",
    CANDIDATE_IDS[2]: "LightGBM",
}
_METADATA_DIMENSIONS = (
    "Promo",
    "StoreType",
    "Assortment",
    "StateHoliday",
    "SchoolHoliday",
)
_PHASE7_METRIC_NAMES = (
    "eligible_rows",
    "forecast_available_rows",
    "mae",
    "mape",
    "mape_rows",
    "observed_target_rows",
    "open_label_forecast_available_rows",
    "open_label_forecast_coverage_rate",
    "open_label_rows",
    "raw_forecast_coverage_rate",
    "rmse",
    "wape",
    "wape_actual_denominator",
    "zero_actual_rows_excluded_from_mape",
)

# These are accepted Phase 7 artifact identities, not metric-result targets.
# The corresponding manifests also pin each forecast and comparison output.
_AUTHORIZED_PHASE7_INPUT_PATHS = (
    "processed/seasonal_naive/manifest.json",
    "processed/seasonal_naive/development_forecasts.parquet",
    "processed/holt_winters/manifest.json",
    "processed/holt_winters/development_forecasts.parquet",
    "processed/lightgbm/manifest.json",
    "processed/lightgbm/development_forecasts.parquet",
    "processed/lightgbm/configuration.json",
    "processed/model_selection/manifest.json",
    "processed/model_selection/model_comparison.csv",
)
_PHASE7_INPUT_IDENTITIES = (
    (
        "processed/seasonal_naive/manifest.json",
        "f5e3a18a0a8bff709cb06b4e6282e22cbe3f84668937d3c3e57245b7c76072e3",
    ),
    (
        "processed/seasonal_naive/development_forecasts.parquet",
        "50ccdd7e902bd78a6d7ef14617c7204ed88587e6256d5efc2f11847e8cfd7315",
    ),
    (
        "processed/holt_winters/manifest.json",
        "37b46babad1d197143bfda2f4f11aa65291c350b6b0687410bc4496b7171903b",
    ),
    (
        "processed/holt_winters/development_forecasts.parquet",
        "18eefbf1640e305df3531031d68d26ad7fd0489faab57fbbc39d0cf3efd9c3e1",
    ),
    (
        "processed/lightgbm/manifest.json",
        "ddd379fe4264dd90f618ba57791b97fcce3fd64199ffe95410c4f0d0695810c1",
    ),
    (
        "processed/lightgbm/development_forecasts.parquet",
        "47c569a9143d98ee155eb93a3968ca7570784d3cb2124147903483a99042f1f3",
    ),
    (
        "processed/lightgbm/configuration.json",
        "12a727a818e4bbbac03f18bad212a43d6006d15821fae4f2973849b1c418f42b",
    ),
    (
        "processed/model_selection/manifest.json",
        "03a1f26ba5855fd0576667bf280df938664c196a802de0a71e696a600b281cdc",
    ),
    (
        "processed/model_selection/model_comparison.csv",
        "c648e8e407dc367e56f26cb421656dabc8d742a9a3cd3d3b092b746a84b10357",
    ),
)
_PHASE7_SELECTION_RUN_ID = "365f22d4c3f94722a594ab934a22c4f6"


@dataclass(frozen=True)
class Group:
    """One deterministic report stratum over the original observed target rows."""

    scope: str
    group_key: str
    group_label: str
    mask: np.ndarray
    validation_window: str | None = None
    forecast_origin: pd.Timestamp | None = None
    horizon: int | None = None
    week_block_start_horizon: int | None = None
    week_block_end_horizon: int | None = None
    iso_weekday: int | None = None
    store: int | None = None

    def fields(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "group_key": self.group_key,
            "group_label": self.group_label,
            "validation_window": self.validation_window,
            "forecast_origin": self.forecast_origin,
            "horizon": self.horizon,
            "week_block_start_horizon": self.week_block_start_horizon,
            "week_block_end_horizon": self.week_block_end_horizon,
            "iso_weekday": self.iso_weekday,
            "Store": self.store,
        }


@dataclass(frozen=True)
class DevelopmentScenarioEvidence:
    """Validated tables and headline results for the bounded WP1-C report."""

    support: pd.DataFrame
    coverage: pd.DataFrame
    metrics: pd.DataFrame
    comparisons: pd.DataFrame
    phase7_metric_rows: pd.DataFrame
    summary: dict[str, Any]
    metadata_scenarios: dict[str, dict[str, str]]
    limitations: tuple[str, ...]
    phase7_reconciliation: dict[str, Any] | None = None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise EvidenceReviewRequired(
            f"Accepted manifest/configuration must be a JSON object: {path}."
        )
    return value


def _source_hashes(data_root: Path) -> dict[str, str]:
    identities = dict(_PHASE7_INPUT_IDENTITIES)
    if (
        len(identities) != len(_AUTHORIZED_PHASE7_INPUT_PATHS)
        or tuple(identities) != _AUTHORIZED_PHASE7_INPUT_PATHS
        or any(
            len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
            for value in identities.values()
        )
    ):
        raise EvidenceReviewRequired("The fixed Phase 7 input roster or identities are invalid.")

    paths = {
        relative_path: data_root / relative_path for relative_path in _AUTHORIZED_PHASE7_INPUT_PATHS
    }
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Required accepted Phase 7 artifact is missing: {missing[0]}.")

    actual: dict[str, str] = {}
    for relative_path in _AUTHORIZED_PHASE7_INPUT_PATHS:
        path = paths[relative_path]
        expected_sha256 = identities[relative_path]
        digest = _sha256_file(path)
        if digest != expected_sha256:
            raise EvidenceReviewRequired(
                f"Accepted Phase 7 artifact SHA-256 mismatch for {relative_path}: "
                f"{digest} != {expected_sha256}."
            )
        actual[relative_path] = digest
    return actual


def _validate_selection_identity(selection_manifest: dict[str, Any]) -> None:
    if selection_manifest.get("selection_run_id") != _PHASE7_SELECTION_RUN_ID:
        raise EvidenceReviewRequired("The Phase 7 selection run identity is not the accepted run.")
    if selection_manifest.get("selected_candidate_id") != CANDIDATE_IDS[2]:
        raise EvidenceReviewRequired("The Phase 7 selected candidate identity changed.")


def _validate_artifact_manifests(data_root: Path, hashes: dict[str, str]) -> dict[str, Any]:
    selection_manifest = _read_json(data_root / "processed/model_selection/manifest.json")
    _validate_selection_identity(selection_manifest)
    if selection_manifest.get("status") != "selected":
        raise EvidenceReviewRequired("The accepted Phase 7 model-selection status is not selected.")
    if selection_manifest.get("input_integrity_status") != "passed":
        raise EvidenceReviewRequired("The accepted Phase 7 input-integrity status did not pass.")
    if selection_manifest.get("record_integrity_status") != "passed":
        raise EvidenceReviewRequired("The accepted Phase 7 record-integrity status did not pass.")
    if selection_manifest.get("candidate_order") != list(CANDIDATE_IDS):
        raise EvidenceReviewRequired("The Phase 7 candidate order differs from the accepted order.")
    if selection_manifest.get("final_holdout_forecast_or_evaluation") is not False:
        raise EvidenceReviewRequired(
            "The Phase 7 selection manifest does not exclude final evaluation."
        )
    if selection_manifest.get("final_holdout_outcomes_read_or_hashed") is not False:
        raise EvidenceReviewRequired(
            "The Phase 7 manifest does not affirm the final-outcome firewall."
        )
    expected_last_date = LAST_DEVELOPMENT_DATE.date().isoformat()
    if (
        selection_manifest.get("date_bounds", {}).get("last_development_target")
        != expected_last_date
    ):
        raise EvidenceReviewRequired("The accepted Phase 7 development date ceiling changed.")

    selection_inputs = selection_manifest.get("input_manifests", {})
    candidate_provenance: dict[str, dict[str, Any]] = {}
    for candidate_id in CANDIDATE_IDS:
        directory = _CANDIDATE_DIRECTORIES[candidate_id]
        manifest_rel = f"processed/{directory}/manifest.json"
        forecast_rel = f"processed/{directory}/development_forecasts.parquet"
        manifest = _read_json(data_root / manifest_rel)
        selection_record = selection_inputs.get(_MANIFEST_KEYS[candidate_id], {})
        if selection_record.get("sha256") != hashes[manifest_rel]:
            raise EvidenceReviewRequired(
                f"Phase 7 selection manifest does not pin the {candidate_id} manifest."
            )
        if manifest.get("development_only_through") != expected_last_date:
            raise EvidenceReviewRequired(
                f"{candidate_id} manifest has a different development cutoff."
            )
        if manifest.get("final_holdout_forecast_or_evaluation") is not False:
            raise EvidenceReviewRequired(
                f"{candidate_id} manifest does not exclude final evaluation."
            )
        if candidate_id == CANDIDATE_IDS[2]:
            artifact_record = manifest.get("artifacts", {}).get(f"data/{forecast_rel}", {})
            config_rel = "processed/lightgbm/configuration.json"
            config_record = manifest.get("artifacts", {}).get(f"data/{config_rel}", {})
        else:
            artifact_record = manifest.get("outputs", {}).get("development_forecasts.parquet", {})
            config_rel = None
            config_record = {}
        if artifact_record.get("sha256") != hashes[forecast_rel]:
            raise EvidenceReviewRequired(
                f"{candidate_id} manifest does not pin its forecast artifact."
            )
        row_count = artifact_record.get("rows")
        if not isinstance(row_count, int) or row_count <= 0:
            raise EvidenceReviewRequired(
                f"{candidate_id} manifest has no positive forecast row count."
            )
        if row_count != selection_record.get("original_artifact_metadata", {}).get(
            "development_forecasts.parquet", {}
        ).get("rows", row_count):
            raise EvidenceReviewRequired(
                f"{candidate_id} forecast row counts disagree across accepted manifests."
            )
        if config_rel is not None and config_record.get("sha256") != hashes[config_rel]:
            raise EvidenceReviewRequired(
                "The LightGBM configuration hash disagrees with its manifest."
            )
        candidate_provenance[candidate_id] = {
            "manifest_path": manifest_rel,
            "manifest_sha256": hashes[manifest_rel],
            "forecast_path": forecast_rel,
            "forecast_sha256": hashes[forecast_rel],
            "forecast_rows": row_count,
            "legacy_code_revision": manifest.get("code_revision"),
            "legacy_worktree_modified": manifest.get("code_worktree_modified"),
            "configuration_path": config_rel,
            "configuration_sha256": hashes.get(config_rel) if config_rel else None,
        }

    selection_output = selection_manifest.get("outputs", {}).get("model_comparison.csv", {})
    if selection_output.get("sha256") != hashes["processed/model_selection/model_comparison.csv"]:
        raise EvidenceReviewRequired(
            "The Phase 7 selection manifest does not pin model_comparison.csv."
        )
    if not isinstance(selection_output.get("rows"), int) or selection_output["rows"] <= 0:
        raise EvidenceReviewRequired(
            "The Phase 7 model-comparison output has no positive row count."
        )

    return {
        "selection_run_id": selection_manifest.get("selection_run_id"),
        "selected_candidate_id": selection_manifest.get("selected_candidate_id"),
        "selection_status": selection_manifest["status"],
        "selection_manifest_path": "processed/model_selection/manifest.json",
        "selection_manifest_sha256": hashes["processed/model_selection/manifest.json"],
        "model_comparison_path": "processed/model_selection/model_comparison.csv",
        "model_comparison_sha256": hashes["processed/model_selection/model_comparison.csv"],
        "model_comparison_rows": selection_output["rows"],
        "date_bounds": selection_manifest["date_bounds"],
        "candidate_artifacts": candidate_provenance,
        "final_holdout_forecast_or_evaluation": False,
        "final_holdout_outcomes_read_or_hashed": False,
        "legacy_lineage_disclosure": selection_manifest.get("legacy_lineage_disclosure"),
        "phase7_configuration_sha256": selection_manifest.get("configuration_sha256"),
    }


def _allowed_paths(data_root: Path) -> tuple[dict[str, Path], Path]:
    forecast_paths = {
        candidate_id: data_root
        / "processed"
        / _CANDIDATE_DIRECTORIES[candidate_id]
        / "development_forecasts.parquet"
        for candidate_id in CANDIDATE_IDS
    }
    comparison_path = data_root / "processed/model_selection/model_comparison.csv"
    return forecast_paths, comparison_path


def load_authorized_phase7_artifacts(
    data_root: Path,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, dict[str, Any], dict[str, str]]:
    """Verify and read only the pinned Phase 7 forecast/comparison files and manifests."""

    hashes = _source_hashes(data_root)
    provenance = _validate_artifact_manifests(data_root, hashes)
    forecast_paths, comparison_path = _allowed_paths(data_root)
    records = {
        candidate_id: pd.read_parquet(forecast_paths[candidate_id])
        for candidate_id in CANDIDATE_IDS
    }
    model_comparison = pd.read_csv(comparison_path, low_memory=False)
    return records, model_comparison, provenance, hashes


def _group_specs(frame: pd.DataFrame) -> list[Group]:
    groups = [Group("pooled", "all", "All development targets", np.ones(len(frame), dtype=bool))]
    for window in APPROVED_DEVELOPMENT_WINDOWS:
        mask = frame["validation_window"].eq(window.name).to_numpy(dtype=bool)
        groups.append(
            Group(
                "origin",
                window.name,
                window.name,
                mask,
                validation_window=window.name,
                forecast_origin=window.forecast_origin,
            )
        )
    for first, last in ((1, 7), (8, 14)):
        mask = frame["horizon"].between(first, last).to_numpy(dtype=bool)
        label = f"H{first}-H{last}"
        groups.append(
            Group(
                "horizon_block",
                label,
                label,
                mask,
                week_block_start_horizon=first,
                week_block_end_horizon=last,
            )
        )
    for horizon in range(1, 15):
        mask = frame["horizon"].eq(horizon).to_numpy(dtype=bool)
        label = f"H{horizon}"
        groups.append(Group("horizon", label, label, mask, horizon=horizon))
    weekdays = frame["Date"].dt.isocalendar().day.astype("int8")
    for weekday in range(1, 8):
        mask = weekdays.eq(weekday).to_numpy(dtype=bool)
        weekday_name = pd.Timestamp("2024-01-01") + pd.Timedelta(days=weekday - 1)
        label = weekday_name.day_name()
        groups.append(Group("iso_weekday", str(weekday), label, mask, iso_weekday=weekday))
    for store in sorted(frame["Store"].unique().tolist()):
        mask = frame["Store"].eq(store).to_numpy(dtype=bool)
        groups.append(
            Group("store", str(int(store)), f"Store {int(store)}", mask, store=int(store))
        )
    return groups


def _key_digest(frame: pd.DataFrame) -> str:
    digest = hashlib.sha256()
    for row in frame[["Store", "forecast_origin", "Date"]].itertuples(index=False, name=None):
        store, origin, date = row
        digest.update(
            f"{int(store)}\t{pd.Timestamp(origin).date().isoformat()}\t"
            f"{pd.Timestamp(date).date().isoformat()}\n".encode("ascii")
        )
    return digest.hexdigest()


def _metric_frame(
    base: pd.DataFrame,
    raw_values: np.ndarray,
    selected: np.ndarray,
    *,
    available: np.ndarray,
    eligible: np.ndarray,
) -> pd.DataFrame:
    indexes = np.flatnonzero(selected)
    selected_available = available[indexes]
    selected_forecasts = raw_values[indexes].copy()
    selected_forecasts[~selected_available] = np.nan
    return pd.DataFrame(
        {
            "actual_sales": base.iloc[indexes]["actual_sales"].to_numpy(dtype="float64"),
            "source_open": base.iloc[indexes]["source_open"].to_numpy(dtype="float64"),
            "raw_baseline_forecast": selected_forecasts,
            "forecast_available": selected_available,
            "primary_evaluation_eligible": eligible[indexes],
            "horizon": base.iloc[indexes]["horizon"].to_numpy(dtype="int8"),
            "validation_window": base.iloc[indexes]["validation_window"].to_numpy(dtype=str),
        }
    )


def _metric_sufficient_statistics(
    metric_frame: pd.DataFrame,
    *,
    candidate_id: str,
    group: Group,
) -> tuple[dict[str, Any], dict[str, tuple[Any, Any, Any, str | None]]]:
    summary = summarize_forecast_metrics(
        metric_frame,
        scope="pooled_development" if group.scope == "pooled" else group.scope,
        validation_window=group.validation_window,
        horizon=group.horizon,
        forecast_column="raw_baseline_forecast",
    )
    eligible = metric_frame["primary_evaluation_eligible"].to_numpy(dtype=bool)
    actual = metric_frame.loc[eligible, "actual_sales"].to_numpy(dtype="float64")
    forecast = metric_frame.loc[eligible, "raw_baseline_forecast"].to_numpy(dtype="float64")
    error = actual - forecast
    absolute_sum = float(np.abs(error).sum()) if len(error) else None
    squared_sum = float(np.square(error).sum()) if len(error) else None
    percentage = actual > 0
    percentage_sum = (
        float((np.abs(error[percentage]) / actual[percentage]).sum()) if percentage.any() else None
    )
    signed_sum = math.fsum(float(value) for value in error)
    metric_values: dict[str, tuple[Any, Any, Any, str | None]] = {
        "mae": (
            summary["mae"],
            absolute_sum,
            summary["eligible_rows"],
            summary["metrics_unavailable_reason"],
        ),
        "rmse": (
            summary["rmse"],
            squared_sum,
            summary["eligible_rows"],
            summary["metrics_unavailable_reason"],
        ),
        "mape": (
            summary["mape"],
            percentage_sum,
            summary["mape_rows"],
            summary["mape_unavailable_reason"],
        ),
        "wape": (
            summary["wape"],
            absolute_sum,
            summary["wape_actual_denominator"],
            summary["wape_unavailable_reason"],
        ),
        "eligible_rows": (
            summary["eligible_rows"],
            summary["eligible_rows"],
            summary["observed_target_rows"],
            None,
        ),
        "observed_target_rows": (
            summary["observed_target_rows"],
            summary["observed_target_rows"],
            None,
            None,
        ),
        "forecast_available_rows": (
            summary["forecast_available_rows"],
            summary["forecast_available_rows"],
            summary["forecast_available_denominator_rows"],
            None,
        ),
        "raw_forecast_coverage_rate": (
            summary["raw_forecast_coverage_rate"],
            summary["forecast_available_rows"],
            summary["forecast_available_denominator_rows"],
            summary["raw_forecast_coverage_unavailable_reason"],
        ),
        "open_label_rows": (
            summary["open_label_rows"],
            summary["open_label_rows"],
            summary["open_label_coverage_denominator_rows"],
            None,
        ),
        "open_label_forecast_available_rows": (
            summary["open_label_forecast_available_rows"],
            summary["open_label_forecast_available_rows"],
            summary["open_label_rows"],
            None,
        ),
        "open_label_forecast_coverage_rate": (
            summary["open_label_forecast_coverage_rate"],
            summary["open_label_forecast_available_rows"],
            summary["open_label_coverage_denominator_rows"],
            summary["open_label_coverage_unavailable_reason"],
        ),
        "mape_rows": (
            summary["mape_rows"],
            summary["mape_rows"],
            summary["eligible_rows"],
            summary["mape_unavailable_reason"] if not summary["mape_rows"] else None,
        ),
        "zero_actual_rows_excluded_from_mape": (
            summary["zero_actual_rows_excluded_from_mape"],
            summary["zero_actual_rows_excluded_from_mape"],
            summary["eligible_rows"],
            None,
        ),
        "wape_actual_denominator": (
            summary["wape_actual_denominator"],
            summary["wape_actual_denominator"],
            None,
            summary["wape_unavailable_reason"] if summary["wape"] is None else None,
        ),
    }
    if set(metric_values) != set(_PHASE7_METRIC_NAMES):
        raise AssertionError("Internal Phase 7 metric order changed unexpectedly.")
    metrics = {
        "n": int(summary["eligible_rows"]),
        "mae": summary["mae"],
        "rmse": summary["rmse"],
        "mape": summary["mape"],
        "mape_rows": int(summary["mape_rows"]),
        "zero_actual_rows_excluded_from_mape": int(summary["zero_actual_rows_excluded_from_mape"]),
        "wape": summary["wape"],
        "wape_actual_denominator": float(summary["wape_actual_denominator"]),
        "sum_absolute_error": absolute_sum,
        "sum_squared_error": squared_sum,
        "sum_signed_error_actual_minus_forecast": signed_sum if len(error) else None,
        "bias_actual_minus_forecast": signed_sum / len(error) if len(error) else None,
        "underforecast_count": int((error > 0).sum()),
        "overforecast_count": int((error < 0).sum()),
        "exact_match_count": int((error == 0).sum()),
        "metrics_unavailable_reason": summary["metrics_unavailable_reason"],
        "mape_unavailable_reason": summary["mape_unavailable_reason"],
        "wape_unavailable_reason": summary["wape_unavailable_reason"],
    }
    return metrics, metric_values


def _optional_float(value: Any) -> float | None:
    return None if pd.isna(value) else float(value)


def _relative_mae_improvement_pct(
    candidate_mae: Any, reference_mae: Any
) -> tuple[float | None, str | None]:
    if pd.isna(candidate_mae) or pd.isna(reference_mae):
        return None, "no_common_rows"
    if float(reference_mae) == 0.0:
        return None, "zero_reference_mae"
    return 100.0 * (float(reference_mae) - float(candidate_mae)) / float(reference_mae), None


def build_development_scenario_evidence(
    records_by_candidate: dict[str, pd.DataFrame],
) -> DevelopmentScenarioEvidence:
    """Build descriptive scenario evidence on the exact accepted three-way population."""

    normalized = validate_candidate_records(records_by_candidate)
    reference = normalized[CANDIDATE_IDS[0]]
    expected_origins = {window.forecast_origin for window in APPROVED_DEVELOPMENT_WINDOWS}
    if set(reference["forecast_origin"].unique()) != expected_origins:
        raise EvidenceReviewRequired(
            "Forecast artifacts do not contain exactly the three approved origins."
        )
    expected_windows = {window.name for window in APPROVED_DEVELOPMENT_WINDOWS}
    if set(reference["validation_window"].unique()) != expected_windows:
        raise EvidenceReviewRequired(
            "Forecast artifacts do not contain exactly the approved windows."
        )
    if reference["Date"].gt(LAST_DEVELOPMENT_DATE).any():
        raise EvidenceReviewRequired("Forecast artifacts include a target after 2015-07-03.")

    base = reference[
        [
            "Store",
            "forecast_origin",
            "Date",
            "horizon",
            "validation_window",
            "actual_sales",
            "source_open",
        ]
    ].copy(deep=True)
    raw_values: dict[str, np.ndarray] = {}
    available_masks: dict[str, np.ndarray] = {}
    for candidate_id in CANDIDATE_IDS:
        frame = normalized[candidate_id]
        raw_values[candidate_id] = frame["raw_model_forecast"].to_numpy(
            dtype="float64", na_value=np.nan
        )
        available_masks[candidate_id] = frame["forecast_available"].to_numpy(dtype=bool)
    label_eligible = (base["source_open"].eq(1) & base["actual_sales"].notna()).to_numpy(dtype=bool)
    common_available = np.logical_and.reduce(
        [available_masks[candidate_id] for candidate_id in CANDIDATE_IDS]
    )
    common_eligible = label_eligible & common_available

    groups = _group_specs(base)
    support_rows: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    phase7_metric_rows: list[dict[str, Any]] = []

    for group in groups:
        selected = group.mask
        target_count = int(selected.sum())
        selected_labels = selected & label_eligible
        selected_common_available = selected & common_available
        selected_common = selected & common_eligible
        selected_frame = base.loc[selected]
        common_frame = base.loc[selected_common]
        group_fields = group.fields()
        support_rows.append(
            {
                **group_fields,
                "observed_target_rows": target_count,
                "open_label_rows": int(selected_labels.sum()),
                "three_way_common_available_rows": int(selected_common_available.sum()),
                "three_way_common_eligible_rows": int(selected_common.sum()),
                "observed_store_count": int(selected_frame["Store"].nunique()),
                "open_label_store_count": int(base.loc[selected_labels, "Store"].nunique()),
                "common_store_count": int(common_frame["Store"].nunique()),
                "common_date_count": int(common_frame["Date"].nunique()),
                "common_origin_count": int(common_frame["forecast_origin"].nunique()),
                "common_population_key_sha256": _key_digest(common_frame),
            }
        )
        for candidate_id in CANDIDATE_IDS:
            candidate_available = available_masks[candidate_id]
            available_count = int((selected & candidate_available).sum())
            open_available_count = int((selected_labels & candidate_available).sum())
            coverage_rows.append(
                {
                    **group_fields,
                    "candidate_id": candidate_id,
                    "candidate_label": _CANDIDATE_LABELS[candidate_id],
                    "forecast_available_rows": available_count,
                    "forecast_available_denominator_rows": target_count,
                    "raw_forecast_coverage_rate": (
                        available_count / target_count if target_count else None
                    ),
                    "forecast_unavailable_rows": target_count - available_count,
                    "open_label_forecast_available_rows": open_available_count,
                    "open_label_coverage_denominator_rows": int(selected_labels.sum()),
                    "open_label_forecast_coverage_rate": (
                        open_available_count / int(selected_labels.sum())
                        if selected_labels.any()
                        else None
                    ),
                    "standalone_eligible_rows": open_available_count,
                    "standalone_excluded_from_common_rows": int(
                        (selected_labels & candidate_available & ~common_available).sum()
                    ),
                    "three_way_common_available_rows": int(selected_common_available.sum()),
                    "three_way_common_eligible_rows": int(selected_common.sum()),
                }
            )

            metric_input = _metric_frame(
                base,
                raw_values[candidate_id],
                selected_common,
                available=common_available,
                eligible=common_eligible,
            )
            metrics, _ = _metric_sufficient_statistics(
                metric_input, candidate_id=candidate_id, group=group
            )
            metric_rows.append(
                {
                    **group_fields,
                    "candidate_id": candidate_id,
                    "candidate_label": _CANDIDATE_LABELS[candidate_id],
                    "population": "three_way_common_eligible",
                    **metrics,
                    "store_mae_rank": None,
                }
            )

            if group.scope == "iso_weekday":
                continue
            # Phase 7 comparison rows retain the full target universe while
            # masking every forecast unavailable to any of the three candidates.
            phase7_input = _metric_frame(
                base,
                raw_values[candidate_id],
                selected,
                available=common_available,
                eligible=common_eligible,
            )
            _, metric_values = _metric_sufficient_statistics(
                phase7_input, candidate_id=candidate_id, group=group
            )
            for metric_name, (value, numerator, denominator, reason) in metric_values.items():
                phase7_metric_rows.append(
                    {
                        "candidate_id": candidate_id,
                        "population": "three_way_common",
                        "scope": {
                            "origin": "validation_window",
                            "horizon_block": "week_block",
                        }.get(group.scope, group.scope),
                        "validation_window": group.validation_window,
                        "horizon": group.horizon,
                        "week_block_start_horizon": group.week_block_start_horizon,
                        "week_block_end_horizon": group.week_block_end_horizon,
                        "Store": group.store,
                        "metric": metric_name,
                        "value": value,
                        "numerator": numerator,
                        "denominator": denominator,
                        "unavailable_reason": reason,
                    }
                )

    metrics_frame = pd.DataFrame(metric_rows)
    store_rows = metrics_frame.loc[metrics_frame["scope"].eq("store")]
    store_win_counts = {candidate_id: 0 for candidate_id in CANDIDATE_IDS}
    tied_store_count = 0
    for _, rows in store_rows.groupby("Store", sort=True, dropna=True):
        valid = rows.loc[rows["n"].gt(0)]
        if valid.empty:
            continue
        minimum = float(valid["mae"].min())
        winners = valid.loc[valid["mae"].eq(minimum), "candidate_id"].tolist()
        if len(winners) == 1:
            store_win_counts[winners[0]] += 1
        else:
            tied_store_count += 1
        for index in rows.index:
            candidate_id = rows.loc[index, "candidate_id"]
            if rows.loc[index, "n"] == 0:
                rank = "no_common_rows"
            elif candidate_id in winners and len(winners) == 1:
                rank = "sole_minimum"
            elif candidate_id in winners:
                rank = "tied_minimum"
            else:
                rank = "not_minimum"
            metrics_frame.loc[index, "store_mae_rank"] = rank

    comparisons: list[dict[str, Any]] = []
    metric_lookup = {
        (row["scope"], row["group_key"], row["candidate_id"]): row
        for row in metrics_frame.to_dict(orient="records")
    }
    for group in groups:
        for candidate_id, reference_id in _MODEL_COMPARISON_PAIRS:
            candidate = metric_lookup[(group.scope, group.group_key, candidate_id)]
            reference_metrics = metric_lookup[(group.scope, group.group_key, reference_id)]
            n = int(candidate["n"])
            candidate_mae = candidate["mae"]
            reference_mae = reference_metrics["mae"]
            if n == 0:
                difference = improvement = None
                reason = "no_common_rows"
                relative_reason = "no_common_rows"
            elif float(reference_mae) == 0.0:
                difference = float(candidate_mae) - float(reference_mae)
                improvement = None
                reason = None
                relative_reason = "zero_reference_mae"
            else:
                difference = float(candidate_mae) - float(reference_mae)
                improvement = (
                    100.0 * (float(reference_mae) - float(candidate_mae)) / float(reference_mae)
                )
                reason = relative_reason = None
            comparisons.append(
                {
                    **group.fields(),
                    "population": "three_way_common_eligible",
                    "candidate_id": candidate_id,
                    "candidate_label": _CANDIDATE_LABELS[candidate_id],
                    "reference_candidate_id": reference_id,
                    "reference_candidate_label": _CANDIDATE_LABELS[reference_id],
                    "common_eligible_rows": n,
                    "candidate_mae": candidate_mae,
                    "reference_mae": reference_mae,
                    "candidate_minus_reference_mae": difference,
                    "relative_mae_improvement_pct": improvement,
                    "comparison_unavailable_reason": reason,
                    "relative_improvement_unavailable_reason": relative_reason,
                }
            )

    support = pd.DataFrame(support_rows)
    coverage = pd.DataFrame(coverage_rows)
    metrics_frame = metrics_frame.sort_values(
        ["scope", "group_key", "candidate_id"], kind="mergesort"
    ).reset_index(drop=True)
    coverage = coverage.sort_values(
        ["scope", "group_key", "candidate_id"], kind="mergesort"
    ).reset_index(drop=True)
    support = support.sort_values(["scope", "group_key"], kind="mergesort").reset_index(drop=True)
    comparisons_frame = (
        pd.DataFrame(comparisons)
        .sort_values(
            ["scope", "group_key", "candidate_id", "reference_candidate_id"], kind="mergesort"
        )
        .reset_index(drop=True)
    )
    phase7_rows_frame = pd.DataFrame(phase7_metric_rows)
    phase7_rows_frame = phase7_rows_frame.sort_values(
        [
            "candidate_id",
            "scope",
            "validation_window",
            "horizon",
            "week_block_start_horizon",
            "week_block_end_horizon",
            "Store",
            "metric",
        ],
        kind="mergesort",
        na_position="first",
    ).reset_index(drop=True)

    pooled = metrics_frame.loc[metrics_frame["scope"].eq("pooled")].set_index("candidate_id")
    pooled_comparison: dict[str, Any] = {}
    for reference_id, comparison_name in (
        (CANDIDATE_IDS[0], "lightgbm_vs_seasonal_naive"),
        (CANDIDATE_IDS[1], "lightgbm_vs_holt_winters"),
    ):
        improvement, unavailable_reason = _relative_mae_improvement_pct(
            pooled.loc[CANDIDATE_IDS[2], "mae"], pooled.loc[reference_id, "mae"]
        )
        pooled_comparison[f"{comparison_name}_relative_mae_improvement_pct"] = improvement
        if unavailable_reason is not None:
            pooled_comparison[f"{comparison_name}_relative_mae_improvement_unavailable_reason"] = (
                unavailable_reason
            )
    horizon_metrics = metrics_frame.loc[metrics_frame["scope"].eq("horizon")]
    lgb_horizons = horizon_metrics.loc[
        horizon_metrics["candidate_id"].eq(CANDIDATE_IDS[2])
    ].set_index("horizon")["mae"]
    sn_horizons = horizon_metrics.loc[
        horizon_metrics["candidate_id"].eq(CANDIDATE_IDS[0])
    ].set_index("horizon")["mae"]
    worse_horizons = [
        int(horizon)
        for horizon in sorted(lgb_horizons.index.tolist())
        if pd.notna(lgb_horizons.loc[horizon])
        and pd.notna(sn_horizons.loc[horizon])
        and float(lgb_horizons.loc[horizon]) > float(sn_horizons.loc[horizon])
    ]
    key_horizons: dict[str, Any] = {}
    for horizon in (2, 9, 10):
        row = support.loc[support["scope"].eq("horizon") & support["horizon"].eq(horizon)].iloc[0]
        candidate_mae = {
            candidate_id: _optional_float(
                metrics_frame.loc[
                    metrics_frame["scope"].eq("horizon")
                    & metrics_frame["horizon"].eq(horizon)
                    & metrics_frame["candidate_id"].eq(candidate_id),
                    "mae",
                ].iloc[0]
            )
            for candidate_id in CANDIDATE_IDS
        }
        key_horizon = {
            "common_eligible_rows": int(row["three_way_common_eligible_rows"]),
            "distinct_stores": int(row["common_store_count"]),
            "candidate_mae": candidate_mae,
        }
        unavailable_mae = {
            candidate_id: "no_common_rows"
            for candidate_id, value in candidate_mae.items()
            if value is None
        }
        if unavailable_mae:
            key_horizon["candidate_mae_unavailable_reasons"] = unavailable_mae
        key_horizons[f"H{horizon}"] = key_horizon
    origin_rows = support.loc[support["scope"].eq("origin")]
    pooled_metric_summary: dict[str, dict[str, Any]] = {}
    for candidate_id in CANDIDATE_IDS:
        row = pooled.loc[candidate_id]
        candidate_summary = {
            "mae": _optional_float(row["mae"]),
            "rmse": _optional_float(row["rmse"]),
            "mape_pct": _optional_float(row["mape"]),
            "wape": _optional_float(row["wape"]),
            "bias_actual_minus_forecast": _optional_float(row["bias_actual_minus_forecast"]),
            "common_eligible_rows": int(row["n"]),
        }
        for metric_name, reason_field in (
            ("metrics", "metrics_unavailable_reason"),
            ("mape", "mape_unavailable_reason"),
            ("wape", "wape_unavailable_reason"),
        ):
            reason = row[f"{reason_field}"]
            if pd.notna(reason):
                candidate_summary[f"{metric_name}_unavailable_reason"] = str(reason)
        zero_actual_rows = int(row["zero_actual_rows_excluded_from_mape"])
        if zero_actual_rows:
            candidate_summary["zero_actual_rows_excluded_from_mape"] = zero_actual_rows
        pooled_metric_summary[candidate_id] = candidate_summary
    summary = {
        "observed_target_rows": int(len(base)),
        "three_way_common_available_rows": int(common_available.sum()),
        "three_way_common_eligible_rows": int(common_eligible.sum()),
        "common_store_count": int(base.loc[common_eligible, "Store"].nunique()),
        "origins": [
            {
                "validation_window": window.name,
                "forecast_origin": window.forecast_origin.date().isoformat(),
                "target_start": window.target_start.date().isoformat(),
                "target_end": window.target_end.date().isoformat(),
                "common_eligible_rows": int(
                    origin_rows.loc[
                        origin_rows["validation_window"].eq(window.name),
                        "three_way_common_eligible_rows",
                    ].iloc[0]
                ),
            }
            for window in APPROVED_DEVELOPMENT_WINDOWS
        ],
        "pooled_metrics": pooled_metric_summary,
        **pooled_comparison,
        "lightgbm_horizons_with_higher_mae_than_seasonal_naive": worse_horizons,
        "key_horizons": key_horizons,
        "per_store_sole_minimum_mae_counts": store_win_counts,
        "per_store_tied_minimum_mae_count": tied_store_count,
        "per_store_evaluable_count": int(
            metrics_frame.loc[
                metrics_frame["scope"].eq("store")
                & metrics_frame["candidate_id"].eq(CANDIDATE_IDS[0])
                & metrics_frame["n"].gt(0),
                "Store",
            ].nunique()
        ),
        "group_counts": {
            scope: int(support["scope"].eq(scope).sum())
            for scope in ("pooled", "origin", "horizon", "horizon_block", "iso_weekday", "store")
        },
    }
    metadata_scenarios = {
        dimension: {
            "status": "unsupported",
            "reason": (
                "No independently verified, authorized development membership artifact is present "
                "in the allowed Phase 7 forecast/comparison inputs."
            ),
        }
        for dimension in _METADATA_DIMENSIONS
    }
    limitations = (
        (
            "This report recovers bounded evidence from accepted cached Phase 7 "
            "development outputs. "
            "WP1 L4 and its independent Sol 6.1 review remain pending."
        ),
        (
            "All target dates end by 2015-07-03. This analysis reads no protected July target "
            "or mixed-source dataset."
        ),
        (
            "The three forecast origins are Fridays, so horizon and weekday are deterministically "
            "confounded. Group differences are descriptive."
        ),
        (
            "Promo, StoreType, Assortment, StateHoliday, and SchoolHoliday are unsupported because "
            "no authorized, independently verified exact-key membership artifact is available."
        ),
        (
            "Per-Store metrics and minima summarize repeated Store-origin observations. They are "
            "not independent replications or per-Store deployment recommendations."
        ),
        (
            "Seasonal Naive and Holt-Winters retain legacy manifest lineage limits. The accepted "
            "Phase 7 plan records that the LightGBM manifest came from a modified worktree."
        ),
        (
            "Sales is monetary turnover. These metrics establish no physical demand, inventory "
            "quantities, business savings, or year-round generalization."
        ),
    )
    return DevelopmentScenarioEvidence(
        support=support,
        coverage=coverage,
        metrics=metrics_frame,
        comparisons=comparisons_frame,
        phase7_metric_rows=phase7_rows_frame,
        summary=summary,
        metadata_scenarios=metadata_scenarios,
        limitations=limitations,
    )


def _comparison_key(row: dict[str, Any]) -> tuple[Any, ...]:
    def optional_integer(value: Any) -> int | None:
        return None if pd.isna(value) else int(value)

    def optional_text(value: Any) -> str | None:
        return None if pd.isna(value) else str(value)

    return (
        str(row["candidate_id"]),
        str(row["scope"]),
        optional_text(row.get("validation_window")),
        optional_integer(row.get("horizon")),
        optional_integer(row.get("week_block_start_horizon")),
        optional_integer(row.get("week_block_end_horizon")),
        optional_integer(row.get("Store")),
        str(row["metric"]),
    )


def _value_matches(expected: Any, actual: Any) -> bool:
    if pd.isna(expected) and pd.isna(actual):
        return True
    if pd.isna(expected) or pd.isna(actual):
        return False
    if isinstance(expected, (float, int, np.number)) and isinstance(
        actual, (float, int, np.number)
    ):
        return math.isclose(float(expected), float(actual), rel_tol=1e-12, abs_tol=1e-10)
    return expected == actual


def reconcile_phase7_model_comparison(
    report: DevelopmentScenarioEvidence, model_comparison: pd.DataFrame
) -> dict[str, Any]:
    """Reconcile every accepted three-way common Phase 7 metric row."""

    required = {
        "candidate_id",
        "population",
        "scope",
        "validation_window",
        "horizon",
        "week_block_start_horizon",
        "week_block_end_horizon",
        "Store",
        "metric",
        "value",
        "numerator",
        "denominator",
        "unavailable_reason",
    }
    missing = required.difference(model_comparison.columns)
    if missing:
        raise EvidenceReviewRequired(
            f"Accepted model_comparison.csv is missing columns: {sorted(missing)}."
        )
    accepted = model_comparison.loc[model_comparison["population"].eq("three_way_common")].copy()
    if accepted.empty:
        raise EvidenceReviewRequired("model_comparison.csv has no three-way common metrics.")
    expected_rows = report.phase7_metric_rows
    expected_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in expected_rows.to_dict(orient="records"):
        key = _comparison_key(row)
        if key in expected_by_key:
            raise EvidenceReviewRequired(f"Duplicate expected Phase 7 metric key: {key}.")
        expected_by_key[key] = row
    actual_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in accepted.to_dict(orient="records"):
        key = _comparison_key(row)
        if key in actual_by_key:
            raise EvidenceReviewRequired(f"Duplicate accepted Phase 7 metric key: {key}.")
        actual_by_key[key] = row
    if set(expected_by_key) != set(actual_by_key):
        missing_keys = len(set(expected_by_key).difference(actual_by_key))
        extra_keys = len(set(actual_by_key).difference(expected_by_key))
        raise EvidenceReviewRequired(
            "Forecast-derived common metric identities disagree with accepted Phase 7 "
            f"model_comparison.csv (missing={missing_keys}, extra={extra_keys})."
        )
    max_absolute_difference = 0.0
    for key, expected in expected_by_key.items():
        actual = actual_by_key[key]
        for column in ("value", "numerator", "denominator", "unavailable_reason"):
            if not _value_matches(expected[column], actual[column]):
                raise EvidenceReviewRequired(
                    f"Phase 7 metric reconciliation failed for {key} field {column}: "
                    f"{expected[column]!r} != {actual[column]!r}."
                )
            if (
                column != "unavailable_reason"
                and pd.notna(expected[column])
                and pd.notna(actual[column])
            ):
                max_absolute_difference = max(
                    max_absolute_difference,
                    abs(float(expected[column]) - float(actual[column])),
                )
    return {
        "status": "passed",
        "matched_metric_rows": len(expected_by_key),
        "scopes": ["pooled", "origin", "horizon", "week_block", "store"],
        "metric_names": list(_PHASE7_METRIC_NAMES),
        "all_numeric_values_and_sufficient_statistics_within_tolerance": True,
        "relative_tolerance": 1e-12,
        "absolute_tolerance": 1e-10,
        "max_absolute_difference": max_absolute_difference,
    }


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return pd.Timestamp(value).date().isoformat()
    if isinstance(value, np.generic):
        return _json_value(value.item())
    if pd.isna(value):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def serialize_scenario_results(
    report: DevelopmentScenarioEvidence, provenance: dict[str, Any]
) -> bytes:
    payload = {
        "schema_version": "wp1-c-development-scenario-evidence-v1",
        "purpose": "bounded_development_forecast_scenario_evidence",
        "classification": "accepted cached Rossmann development forecast outputs",
        "tables": {
            "support": "scenario_analysis_support.csv",
            "coverage": "scenario_analysis_coverage.csv",
            "metrics": "scenario_analysis_metrics.csv",
            "comparisons": "scenario_analysis_comparisons.csv",
        },
        "metadata_scenarios": report.metadata_scenarios,
        "summary": report.summary,
        "phase7_reconciliation": report.phase7_reconciliation,
        "provenance": provenance,
        "limitations": list(report.limitations),
    }
    return (
        json.dumps(
            _json_value(payload),
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            indent=2,
        )
        + "\n"
    ).encode("utf-8")


def _markdown_summary(report: DevelopmentScenarioEvidence) -> str:
    def format_metric(value: Any, unavailable_reason: Any, *, scale: float = 1.0) -> str:
        if pd.isna(value):
            reason = (
                "metric unavailable" if pd.isna(unavailable_reason) else str(unavailable_reason)
            )
            return f"unavailable ({reason})"
        return f"{float(value) * scale:.2f}"

    pooled = report.metrics.loc[report.metrics["scope"].eq("pooled")].set_index("candidate_id")
    pooled_coverage = report.coverage.loc[
        report.coverage["scope"].eq("pooled") & report.coverage["group_key"].eq("all")
    ].set_index("candidate_id")
    availability_parts = []
    for candidate_id in CANDIDATE_IDS:
        coverage_row = pooled_coverage.loc[candidate_id]
        availability_parts.append(
            f"{_CANDIDATE_LABELS[candidate_id]} "
            f"{int(coverage_row['forecast_available_rows']):,}/"
            f"{int(coverage_row['forecast_available_denominator_rows']):,} raw; "
            f"{int(coverage_row['open_label_forecast_available_rows']):,}/"
            f"{int(coverage_row['open_label_coverage_denominator_rows']):,} eligible"
        )
    lines = [
        "# Bounded development scenario evidence (WP1-C)",
        "",
        (
            "This report reuses the exact accepted Phase 7 cached development forecasts. "
            "WP1 L4 and independent WP1 result review remain pending."
        ),
        "",
        "## Population",
        "",
        f"- Observed target rows: {report.summary['observed_target_rows']:,}.",
        (
            "- Three-way common, Open=1, observed-Sales rows: "
            f"{report.summary['three_way_common_eligible_rows']:,}."
        ),
        (
            "- Distinct Stores on the pooled common population: "
            f"{report.summary['common_store_count']:,}."
        ),
        ("- Forecast origins: 2015-05-22, 2015-06-05, 2015-06-19. Target dates end at 2015-07-03."),
        (
            "- Forecast availability: "
            + "; ".join(availability_parts)
            + " (raw target keys; eligible open-label keys)."
        ),
        "",
        "## Pooled common-population metrics",
        "",
        "| Candidate | MAE | RMSE | MAPE (%) | WAPE (%) | Bias (actual − forecast) | Common rows |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for candidate_id in CANDIDATE_IDS:
        row = pooled.loc[candidate_id]
        bias = format_metric(row["bias_actual_minus_forecast"], row["metrics_unavailable_reason"])
        lines.append(
            f"| {_CANDIDATE_LABELS[candidate_id]} | "
            f"{format_metric(row['mae'], row['metrics_unavailable_reason'])} | "
            f"{format_metric(row['rmse'], row['metrics_unavailable_reason'])} | "
            f"{format_metric(row['mape'], row['mape_unavailable_reason'])} | "
            f"{format_metric(row['wape'], row['wape_unavailable_reason'], scale=100.0)} | "
            f"{bias} | "
            f"{int(row['n']):,} |"
        )
    improvement_labels = (
        ("lightgbm_vs_seasonal_naive", "Seasonal Naive"),
        ("lightgbm_vs_holt_winters", "Holt-Winters"),
    )
    improvement_parts = []
    for comparison_name, reference_label in improvement_labels:
        improvement = report.summary[f"{comparison_name}_relative_mae_improvement_pct"]
        reason = report.summary.get(
            f"{comparison_name}_relative_mae_improvement_unavailable_reason"
        )
        if improvement is None:
            improvement_parts.append(
                f"unavailable ({reason or 'relative improvement unavailable'}) versus "
                f"{reference_label}"
            )
        else:
            improvement_parts.append(f"{improvement:.2f}% lower than {reference_label}")
    if all(
        report.summary[f"{comparison_name}_relative_mae_improvement_pct"] is not None
        for comparison_name, _ in improvement_labels
    ):
        comparison_summary = (
            f"On this pooled population, LightGBM MAE is {improvement_parts[0]} and "
            f"{improvement_parts[1]}. This summarizes three late-spring Friday origins."
        )
    else:
        comparison_summary = (
            "Pooled LightGBM MAE improvement is "
            f"{improvement_parts[0]} and {improvement_parts[1]}. "
            "This summarizes three late-spring Friday origins."
        )
    origin_rows = report.metrics.loc[
        report.metrics["scope"].eq("origin")
        & report.metrics["population"].eq("three_way_common_eligible")
    ]
    origin_mae = origin_rows.pivot(index="group_key", columns="candidate_id", values="mae")
    lightgbm_origin_wins = [
        group_key
        for group_key, row in origin_mae.iterrows()
        if pd.notna(row.get(CANDIDATE_IDS[2]))
        and all(
            pd.notna(row.get(candidate_id)) and row[CANDIDATE_IDS[2]] < row[candidate_id]
            for candidate_id in CANDIDATE_IDS[:2]
        )
    ]
    if len(lightgbm_origin_wins) == len(origin_mae) and lightgbm_origin_wins:
        comparison_summary += (
            " On each of the three individual origins, LightGBM also has lower common-row MAE "
            "than both comparators."
        )
    lines.extend(
        [
            "",
            comparison_summary,
            "",
            "## Horizon and weekday evidence",
            "",
            (
                "| Horizon | Common rows | Distinct Stores | Seasonal Naive MAE | "
                "Holt-Winters MAE | LightGBM MAE |"
            ),
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for horizon in (2, 8, 9, 10):
        details = report.support.loc[
            report.support["scope"].eq("horizon") & report.support["group_key"].eq(f"H{horizon}")
        ].iloc[0]
        horizon_metrics = report.metrics.loc[
            report.metrics["scope"].eq("horizon")
            & report.metrics["group_key"].eq(f"H{horizon}")
            & report.metrics["population"].eq("three_way_common_eligible")
        ].set_index("candidate_id")
        key_details = report.summary.get("key_horizons", {}).get(f"H{horizon}")
        if key_details is not None:
            unavailable_reasons = key_details.get("candidate_mae_unavailable_reasons", {})
            candidate_values = [
                format_metric(
                    key_details["candidate_mae"][candidate_id],
                    unavailable_reasons.get(candidate_id),
                )
                for candidate_id in CANDIDATE_IDS
            ]
        else:
            candidate_values = []
            for candidate_id in CANDIDATE_IDS:
                metric_row = horizon_metrics.loc[candidate_id]
                unavailable_reason = metric_row["metrics_unavailable_reason"]
                if pd.isna(metric_row["mae"]) and pd.isna(unavailable_reason):
                    unavailable_reason = "no_common_rows"
                candidate_values.append(format_metric(metric_row["mae"], unavailable_reason))
        lines.append(
            f"| H{horizon} | {int(details['three_way_common_eligible_rows']):,} "
            f"| {int(details['common_store_count']):,} | " + " | ".join(candidate_values) + " |"
        )
    lines.extend(
        [
            "",
            (
                "LightGBM leads both comparators on pooled MAE/RMSE/MAPE/WAPE and has lower "
                "common-row MAE at each of the three origins. Its MAE is higher than both "
                "comparators at H2 and H9 (97 and 96 rows across 33 and 32 Stores). At H8 it is "
                "slightly above Holt-Winters, and at H10 it is above Seasonal Naive. The pooled "
                "result therefore does not hold at every horizon."
            ),
            "",
            (
                "The generated CSVs include origin, H1–H14, H1–H7/H8–H14, ISO weekday, and "
                "Store tables. The Friday origins map each horizon to the same weekday, so these "
                "results do not identify separate weekday or feature effects."
            ),
            "",
            "## Descriptive Store-level minima",
            "",
            (
                f"Among {report.summary['per_store_evaluable_count']:,} Stores with common rows, "
                "strict minimum-MAE counts are "
            )
            + ", ".join(
                f"{_CANDIDATE_LABELS[candidate_id]} {count:,}"
                for candidate_id, count in report.summary[
                    "per_store_sole_minimum_mae_counts"
                ].items()
            )
            + (
                f"; {report.summary['per_store_tied_minimum_mae_count']:,} Stores have an exact "
                "tie. These are descriptive aggregates, not a routing or selection rule."
            ),
            "",
            "## Metadata scenarios",
            "",
            (
                "Promo, StoreType, Assortment, StateHoliday, and SchoolHoliday remain unsupported "
                "because no independently verified exact-key membership artifact is available. "
                "The local F03-A authorization did not supply the named-custodian records and "
                "exact one-use preparation packet required by CC-02; no real membership projection "
                "was prepared or loaded. WP1 L4 execution and independent Sol 6.1 result review "
                "remain pending. No subgroup metrics or inferred membership are reported; prior "
                "metadata-group metrics and promotion-causality claims are withdrawn from this "
                "evidence set."
            ),
            "",
            "## Phase 7 reconciliation and provenance",
            "",
            (
                f"All {report.phase7_reconciliation['matched_metric_rows']:,} common-population "
                "metric rows reconcile to the pinned Phase 7 model_comparison.csv. The generated "
                "manifest records input/output hashes, environment, code identity, and command."
            ),
            "",
            (
                "Seasonal Naive and Holt-Winters retain accepted legacy lineage limits. The "
                "Phase 7 plan records that the historical LightGBM manifest came from a modified "
                "worktree; this report preserves that disclosure."
            ),
            "",
            "## Regeneration",
            "",
            (
                "Required accepted artifacts are listed in data/README.md. Run this command "
                "from the repository root:"
            ),
            "",
            "    uv run --locked python scripts/run_scenario_analysis.py",
            "",
            (
                "The command reads only the three pinned development_forecasts.parquet files, "
                "their accepted manifests, the pinned LightGBM configuration, the Phase 7 "
                "selection manifest, and model_comparison.csv. It reads no train.parquet, "
                "retrains no model, and evaluates no July 4–31 outcome."
            ),
            "",
            "## Final report and slide corrections",
            "",
            (
                "Remove claims of universal StoreType/Assortment superiority, promotion dominance "
                "or promotion-covariate causation, a 97-Store Sunday cohort, and a post-Sunday "
                "causal mechanism. Replace the unqualified no-leakage statement with the bounded "
                "artifact provenance above. Use H2/H9 observation and Store counts and disclose "
                "Friday-origin horizon/weekday confounding. Final PDF and PPTX remain unchanged."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _git_identity(root: Path) -> tuple[str | None, bool | None]:
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        modified = bool(
            subprocess.run(
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        )
        return revision, modified
    except (OSError, subprocess.CalledProcessError):
        return None, None


def _runtime_identity(root: Path, command: str) -> dict[str, Any]:
    revision, modified = _git_identity(root)
    source_paths = (
        root / "src/rossmann_forecasting/forecasting/development_scenario_report.py",
        root / "scripts/run_scenario_analysis.py",
    )
    source_hashes = {
        str(path.relative_to(root).as_posix()): _sha256_file(path) for path in source_paths
    }
    versions: dict[str, str] = {}
    for package in ("numpy", "pandas", "pyarrow"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = "unavailable"
    return {
        "command": command,
        "code_revision": revision,
        "worktree_modified": modified,
        "source_code_sha256": source_hashes,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "dependencies": versions,
        "uv_lock_sha256": _sha256_file(root / "uv.lock"),
        "random_seed": "not_applicable_aggregation_only",
    }


def run_development_scenario_report() -> DevelopmentScenarioEvidence:
    """Run the pinned development-only analysis and publish generated evidence."""

    started = time.perf_counter()
    root = repository_root()
    resolved_data_root = root / "data"
    resolved_output_dir = root / "reports/generated/scenario_analysis"
    summary_path = root / "reports/scenario_analysis_summary.md"
    records, model_comparison, provenance, input_hashes = load_authorized_phase7_artifacts(
        resolved_data_root
    )
    report = build_development_scenario_evidence(records)
    report = DevelopmentScenarioEvidence(
        support=report.support,
        coverage=report.coverage,
        metrics=report.metrics,
        comparisons=report.comparisons,
        phase7_metric_rows=report.phase7_metric_rows,
        summary=report.summary,
        metadata_scenarios=report.metadata_scenarios,
        limitations=report.limitations,
        phase7_reconciliation=reconcile_phase7_model_comparison(report, model_comparison),
    )
    summary_bytes = _markdown_summary(report).encode("utf-8")
    results_bytes = serialize_scenario_results(report, provenance)
    csv_frames = {
        "scenario_analysis_support.csv": report.support,
        "scenario_analysis_coverage.csv": report.coverage,
        "scenario_analysis_metrics.csv": report.metrics,
        "scenario_analysis_comparisons.csv": report.comparisons,
    }
    csv_bytes = {
        name: frame.to_csv(
            index=False,
            lineterminator="\n",
            na_rep="",
            float_format="%.17g",
        ).encode("utf-8")
        for name, frame in csv_frames.items()
    }
    elapsed = time.perf_counter() - started

    resolved_output_dir.parent.mkdir(parents=True, exist_ok=True)
    resolved_output_dir.mkdir(parents=True, exist_ok=True)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = resolved_output_dir.parent
    with tempfile.TemporaryDirectory(
        prefix=".scenario-analysis-stage-", dir=stage_parent
    ) as stage_name:
        stage = Path(stage_name)
        staged_outputs = {
            **csv_bytes,
            "scenario_analysis_results.json": results_bytes,
        }
        for name, contents in staged_outputs.items():
            (stage / name).write_bytes(contents)
        staged_summary = stage / "scenario_analysis_summary.md"
        staged_summary.write_bytes(summary_bytes)

        final_input_hashes = _source_hashes(resolved_data_root)
        if final_input_hashes != input_hashes:
            raise EvidenceReviewRequired("An authorized Phase 7 input changed during analysis.")
        runtime = _runtime_identity(root, "uv run --locked python scripts/run_scenario_analysis.py")
        output_hashes = {
            f"{resolved_output_dir.relative_to(root).as_posix()}/{name}": hashlib.sha256(
                contents
            ).hexdigest()
            for name, contents in staged_outputs.items()
        }
        output_hashes[summary_path.relative_to(root).as_posix()] = hashlib.sha256(
            summary_bytes
        ).hexdigest()
        manifest = {
            "schema_version": "wp1-c-scenario-analysis-manifest-v1",
            "purpose": "bounded_development_forecast_scenario_evidence",
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "command": runtime["command"],
            "configuration": {
                "candidate_order": list(CANDIDATE_IDS),
                "metric_population": "exact three-way available, observed Open=1, observed Sales",
                "origin_scope": "three approved Phase 7 Friday development origins",
                "maximum_target_date": LAST_DEVELOPMENT_DATE.date().isoformat(),
                "metadata_dimensions": "unsupported_without_verified_membership_artifacts",
            },
            "source_artifacts": provenance,
            "source_file_sha256": input_hashes,
            "output_file_sha256": output_hashes,
            "summary": report.summary,
            "phase7_reconciliation": report.phase7_reconciliation,
            "limitations": list(report.limitations),
            "runtime": runtime,
            "analysis_runtime_seconds": elapsed,
        }
        manifest_bytes = (
            json.dumps(manifest, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
            + "\n"
        ).encode("utf-8")
        (stage / "scenario_analysis_manifest.json").write_bytes(manifest_bytes)

        for name in staged_outputs:
            os.replace(stage / name, resolved_output_dir / name)
        os.replace(staged_summary, summary_path)
        os.replace(
            stage / "scenario_analysis_manifest.json",
            resolved_output_dir / "scenario_analysis_manifest.json",
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Regenerate bounded WP1-C evidence from pinned Phase 7 development artifacts."
    )
    parser.add_argument(
        "--metadata",
        action="store_true",
        help=(
            "Request metadata scenarios, currently unsupported without verified membership "
            "artifacts."
        ),
    )
    args = parser.parse_args(argv)
    if args.metadata:
        parser.error(
            "Metadata scenarios are unsupported: no independently verified, authorized exact-key "
            "membership artifact is available. The legacy mixed-source train.parquet path "
            "is disabled."
        )
    report = run_development_scenario_report()
    print(
        "WP1-C evidence written to reports/generated/scenario_analysis "
        f"({report.summary['three_way_common_eligible_rows']:,} common eligible rows)."
    )
    return 0
