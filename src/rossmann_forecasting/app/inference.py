"""Local-only loading and request-time inference for the pinned June 19 Booster."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.features.contract import PREDICTOR_COLUMNS
from rossmann_forecasting.forecasting.lightgbm import (
    CATEGORICAL_COLUMNS,
    FittedLightGBM,
    recursive_lightgbm_forecasts,
    vocabulary_hashes,
)

DEFAULT_RUN_ID = "f04-local-20261229"
F04_MANIFEST_SHA256 = "a80d5ad925c6d279c52a6ca1143f399f036100bba2380c604d8fd9d0b89a73cd"
PHASE7_MODEL_SHA256 = "9df29b1b8ecfed732638c393960b3ac2c11d3f188a5f32abafa1f322b88e4142"
SUPPORTED_ORIGIN = date(2015, 6, 19)
MAX_STORE_ID = 1115
_STATIC_FIELDS = (
    "StoreType",
    "Assortment",
    "CompetitionDistance",
    "CompetitionOpenSinceMonth",
    "CompetitionOpenSinceYear",
    "Promo2",
    "Promo2SinceWeek",
    "Promo2SinceYear",
    "PromoInterval",
)
_NULLABLE_STATIC_NUMERIC_FIELDS = (
    "CompetitionDistance",
    "CompetitionOpenSinceMonth",
    "CompetitionOpenSinceYear",
    "Promo2SinceWeek",
    "Promo2SinceYear",
)
_PLANNING_FIELDS = ("Promo", "StateHoliday", "SchoolHoliday")
_PUBLIC_RELEASE_SCHEMA = "rossmann-canonical-development-release-v1"
_PUBLIC_RELEASE_PROFILE = "canonical_development_through_2015-07-03"


class LocalInferenceUnavailable(RuntimeError):
    """Raised when no verified local F04 artifact can support an inference request."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _emit(
    callback: Callable[[Mapping[str, Any]], None] | None,
    event: str,
    **values: Any,
) -> None:
    if callback is not None:
        callback({"event": event, **values})


class LocalInferenceRuntime:
    """Lazily verify local model/context files and run bounded recursive paths."""

    def __init__(
        self,
        root: str | Path | None = None,
        run_id: str | None = None,
        *,
        release_manifest_path: str | Path | None = None,
        expected_release_manifest_sha256: str | None = None,
    ) -> None:
        self.root = Path(root or repository_root()).resolve()
        self.run_id = run_id or DEFAULT_RUN_ID
        if (release_manifest_path is None) != (expected_release_manifest_sha256 is None):
            raise ValueError("A public release manifest path and hash must be supplied together.")
        if expected_release_manifest_sha256 is not None and not re.fullmatch(
            r"[0-9a-f]{64}", expected_release_manifest_sha256, flags=re.ASCII
        ):
            raise ValueError("The public release manifest hash must be a lowercase SHA-256.")
        self.release_manifest_path = (
            None if release_manifest_path is None else Path(release_manifest_path).resolve()
        )
        self.expected_release_manifest_sha256 = expected_release_manifest_sha256
        self.bundle_dir = self.root / "data/interim/f04_local" / self.run_id
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()
        self._loaded = False
        self._load_failure: str | None = None
        self._model: FittedLightGBM | None = None
        self._history: pd.DataFrame | None = None
        self._store_context: pd.DataFrame | None = None
        self._manifest: dict[str, Any] | None = None
        self._metadata: dict[str, Any] | None = None
        self._release: dict[str, Any] | None = None

    def _read_public_release_manifest(self) -> dict[str, Any] | None:
        if self.release_manifest_path is None:
            return None
        if _sha256(self.release_manifest_path) != self.expected_release_manifest_sha256:
            raise ValueError("The public release manifest identity is not pinned.")
        release = json.loads(self.release_manifest_path.read_text(encoding="utf-8"))
        if (
            not isinstance(release, dict)
            or release.get("schema_version") != _PUBLIC_RELEASE_SCHEMA
            or release.get("release_profile") != _PUBLIC_RELEASE_PROFILE
            or release.get("public_distribution_authorized") is not True
            or not isinstance(release.get("release_id"), str)
            or re.fullmatch(r"f07-canonical-dev-[0-9a-f]{12}", release["release_id"], re.ASCII)
            is None
            or not re.fullmatch(
                r"[0-9a-f]{64}", release.get("artifact_inventory_sha256", ""), re.ASCII
            )
            or release.get("inference_manifest_sha256") != F04_MANIFEST_SHA256
            or release.get("model_sha256") != PHASE7_MODEL_SHA256
            or release.get("forecast_origin") != SUPPORTED_ORIGIN.isoformat()
            or release.get("development_cutoff") != "2015-07-03"
            or release.get("protected_period_outcomes_included") is not False
            or release.get("authorization_record") != "ADR-035"
        ):
            raise ValueError("The public release manifest is outside the approved scope.")
        return release

    def _load(self) -> None:
        if self._loaded:
            return
        if self._load_failure is not None:
            raise LocalInferenceUnavailable(self._load_failure)
        with self._load_lock:
            if self._loaded:
                return
            if self._load_failure is not None:
                raise LocalInferenceUnavailable(self._load_failure)
            try:
                release = self._read_public_release_manifest()
                manifest_path = self.bundle_dir / "manifest.json"
                if (
                    not re.fullmatch(r"[a-z0-9_-]{1,64}", self.run_id, flags=re.ASCII)
                    or self.run_id != DEFAULT_RUN_ID
                    or _sha256(manifest_path) != F04_MANIFEST_SHA256
                ):
                    raise ValueError("The local inference manifest identity is not pinned.")
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if (
                    manifest.get("schema_version") != "f04-local-inference-v1"
                    or manifest.get("decision_reference") != "ADR-034"
                    or manifest.get("execution_scope") != "local_only"
                ):
                    raise ValueError("The local inference manifest is outside its accepted scope.")
                paths = {
                    "model_validation_3.txt": self.bundle_dir / "model_validation_3.txt",
                    "origin_history.parquet": self.bundle_dir / "origin_history.parquet",
                    "static_store_context.parquet": self.bundle_dir
                    / "static_store_context.parquet",
                    "model_metadata.json": self.bundle_dir / "model_metadata.json",
                }
                for name, path in paths.items():
                    expected = manifest["outputs"][name]
                    if not path.is_file() or path.stat().st_size != expected["bytes"]:
                        raise ValueError(f"Local inference artifact is missing or changed: {name}.")
                    if _sha256(path) != expected["sha256"]:
                        raise ValueError(f"Local inference artifact hash mismatch: {name}.")
                metadata = json.loads(paths["model_metadata.json"].read_text(encoding="utf-8"))
                if (
                    metadata.get("model_id") != "global_lightgbm_gbdt_regression_l1"
                    or metadata.get("model_version") != "phase7-validation_3-trial_A-180_rounds"
                    or metadata.get("model_sha256") != PHASE7_MODEL_SHA256
                    or metadata.get("forecast_origin") != SUPPORTED_ORIGIN.isoformat()
                    or metadata.get("source_sales_history_through_origin_only") is not True
                    or metadata.get("training_history_cutoff") != SUPPORTED_ORIGIN.isoformat()
                    or manifest.get("public_distribution_authorized") is not False
                ):
                    raise ValueError(
                        "Local inference metadata differs from the pinned model scope."
                    )
                booster = lgb.Booster(model_file=str(paths["model_validation_3.txt"]))
                if (
                    booster.num_feature() != len(PREDICTOR_COLUMNS)
                    or booster.num_trees() != metadata["num_trees"]
                    or tuple(booster.feature_name()) != PREDICTOR_COLUMNS
                ):
                    raise ValueError("June 19 Booster does not match its frozen feature contract.")
                category_values = booster.pandas_categorical
                if category_values is None or len(category_values) != len(CATEGORICAL_COLUMNS):
                    raise ValueError("June 19 Booster categorical metadata is unavailable.")
                vocabularies = {
                    name: tuple(values)
                    for name, values in zip(CATEGORICAL_COLUMNS, category_values, strict=True)
                }
                if vocabulary_hashes(vocabularies) != metadata["category_vocabulary_hashes"]:
                    raise ValueError("June 19 Booster category vocabulary hash mismatch.")
                origin = pd.Timestamp(metadata["forecast_origin"])
                if origin.date() != SUPPORTED_ORIGIN:
                    raise ValueError("Local inference bundle has an unsupported fit origin.")
                model = FittedLightGBM(
                    booster=booster,
                    category_vocabularies=vocabularies,
                    fit_row_count=0,
                    forecast_origin=origin,
                    model_parameters={"num_threads": 4},
                )
                history = pd.read_parquet(paths["origin_history.parquet"])
                if list(history.columns) != ["Store", "Date", "Sales"]:
                    raise ValueError("Origin history schema differs from the accepted projection.")
                history["Date"] = pd.to_datetime(history["Date"], errors="raise").dt.normalize()
                if history.empty or history["Date"].gt(origin).any():
                    raise ValueError(
                        "Origin history contains no data or includes Sales after origin."
                    )
                stores = pd.read_parquet(paths["static_store_context.parquet"])
                expected_store_fields = ["Store", *_STATIC_FIELDS]
                if list(stores.columns) != expected_store_fields or len(stores) != MAX_STORE_ID:
                    raise ValueError(
                        "Static Store catalog schema or count differs from the manifest."
                    )
                if stores["Store"].duplicated().any() or set(stores["Store"].astype(int)) != set(
                    range(1, MAX_STORE_ID + 1)
                ):
                    raise ValueError("Static Store catalog does not match the supported roster.")
                for field in _NULLABLE_STATIC_NUMERIC_FIELDS:
                    original = stores[field]
                    numeric = pd.to_numeric(original, errors="coerce")
                    present = original.notna()
                    if (
                        numeric.loc[present].isna().any()
                        or not np.isfinite(numeric.loc[present].to_numpy(dtype="float64")).all()
                    ):
                        raise ValueError(f"Static Store field {field} contains invalid numbers.")
                promo2 = pd.to_numeric(stores["Promo2"], errors="coerce")
                if promo2.isna().any() or not promo2.isin((0, 1)).all():
                    raise ValueError("Static Store Promo2 values must be binary.")
                for field in ("StoreType", "Assortment"):
                    if (
                        stores[field].isna().any()
                        or not stores[field]
                        .map(lambda value: isinstance(value, str) and bool(value))
                        .all()
                    ):
                        raise ValueError(f"Static Store field {field} is invalid.")
            except Exception as error:
                self._load_failure = (
                    "The pinned local June 19 inference bundle is unavailable or invalid."
                )
                raise LocalInferenceUnavailable(self._load_failure) from error
            self._manifest = manifest
            self._metadata = metadata
            self._release = release
            self._model = model
            self._history = history
            self._store_context = stores.set_index("Store", drop=False)
            self._loaded = True

    def status(self) -> dict[str, Any]:
        try:
            self._load()
        except LocalInferenceUnavailable:
            return {
                "state": "unavailable",
                "artifact_run_id": self.run_id,
                "reason": self._load_failure,
                "scope": "local_only",
            }
        assert self._metadata is not None
        return {
            "state": "available",
            "artifact_run_id": self.run_id,
            "model_id": self._metadata["model_id"],
            "model_version": self._metadata["model_version"],
            "forecast_origin": self._metadata["forecast_origin"],
            "supported_stores": MAX_STORE_ID,
            "maximum_horizon_days": 14,
            "scope": (
                "public_canonical_development" if self._release is not None else "local_only"
            ),
            "release_id": None if self._release is None else self._release["release_id"],
        }

    def sales_history(self, store_id: int, start_date: date, end_date: date) -> dict[str, Any]:
        self._load()
        assert self._history is not None
        if not 1 <= store_id <= MAX_STORE_ID or start_date > end_date:
            raise ValueError("History request is outside the supported range.")
        start = pd.Timestamp(start_date)
        end = pd.Timestamp(end_date)
        if start < self._history["Date"].min() or end > pd.Timestamp(SUPPORTED_ORIGIN):
            return {
                "state": "unavailable",
                "reason": "local_history_is_censored_at_the_supported_2015-06-19_origin",
                "supported_start_date": self._history["Date"].min().date().isoformat(),
                "supported_end_date": SUPPORTED_ORIGIN.isoformat(),
                "rows": [],
            }
        selected = self._history.loc[
            self._history["Store"].eq(store_id) & self._history["Date"].between(start, end)
        ]
        return {
            "state": "available" if not selected.empty else "empty",
            "store_id": store_id,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "supported_end_date": SUPPORTED_ORIGIN.isoformat(),
            "rows": [
                {"date": row.Date.date().isoformat(), "sales": float(row.Sales)}
                for row in selected.itertuples(index=False)
            ],
            "interpretation": "observed monetary Sales through the June 19 fit origin",
        }

    def store_catalog(self, store_id: int | None = None) -> dict[str, Any]:
        """Return supported static Store metadata for the local data explorer."""
        self._load()
        assert self._store_context is not None
        if store_id is not None and not 1 <= store_id <= MAX_STORE_ID:
            raise ValueError("Store is outside the supported range.")
        selected = (
            self._store_context.loc[[store_id]] if store_id is not None else self._store_context
        )
        metadata = selected.loc[:, ["Store", *_STATIC_FIELDS]]
        records = metadata.astype(object).where(pd.notna(metadata), None).to_dict(orient="records")
        return {
            "state": "available",
            "store_count": len(selected),
            "rows": records,
            "interpretation": (
                "static Store metadata from the documented local source snapshot; "
                "historical publication availability was not empirically verified"
            ),
        }

    def forecast(
        self,
        *,
        store_id: int,
        forecast_origin: date,
        horizon: int,
        promo: list[int],
        state_holiday: list[str],
        school_holiday: list[int],
        open_schedule: list[int | None],
        progress_callback: Callable[[Mapping[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        self._load()
        if forecast_origin != SUPPORTED_ORIGIN:
            raise ValueError("Only the verified June 19, 2015 forecast origin is supported.")
        if not 1 <= store_id <= MAX_STORE_ID or not 1 <= horizon <= 14:
            raise ValueError("Store or horizon is outside the supported range.")
        if any(
            len(values) != horizon
            for values in (promo, state_holiday, school_holiday, open_schedule)
        ):
            raise ValueError("Each future planning array must have exactly horizon values.")
        if any(value not in (0, 1) for value in promo + school_holiday):
            raise ValueError("Promo and SchoolHoliday values must be binary.")
        if any(value not in (0, 1, None) for value in open_schedule):
            raise ValueError("Open routing values must be 0, 1, or unknown.")
        if any(value not in {"0", "a", "b", "c"} for value in state_holiday):
            raise ValueError("StateHoliday values must use supported source codes.")
        assert self._history is not None and self._store_context is not None
        assert self._model is not None and self._metadata is not None
        origin = pd.Timestamp(forecast_origin)
        with self._inference_lock:
            _emit(progress_callback, "model_loaded", model_id=self._metadata["model_id"])
            history = self._history.loc[
                self._history["Store"].eq(store_id) & self._history["Date"].le(origin),
                ["Store", "Date", "Sales"],
            ].copy()
            if history.empty or history["Date"].gt(origin).any():
                raise LocalInferenceUnavailable("Origin-censored Store history is unavailable.")
            _emit(
                progress_callback,
                "history_context_ready",
                store_id=store_id,
                rows=len(history),
                through=origin.date().isoformat(),
            )
            static = self._store_context.loc[store_id]
            future_rows = []
            for index in range(horizon):
                target_date = origin + pd.Timedelta(days=index + 1)
                row = {
                    "Store": store_id,
                    "Date": target_date,
                    "DayOfWeek": target_date.isoweekday(),
                    "Promo": promo[index],
                    "StateHoliday": state_holiday[index],
                    "SchoolHoliday": school_holiday[index],
                }
                row.update({field: static[field] for field in _STATIC_FIELDS})
                future_rows.append(row)
            future_covariates = pd.DataFrame(future_rows)
            requested = future_covariates[["Store", "Date"]].copy()
            _emit(
                progress_callback,
                "future_plan_validated",
                horizon_days=horizon,
                store_id=store_id,
            )
            path = recursive_lightgbm_forecasts(
                requested,
                future_covariates=future_covariates,
                actual_history_through_origin=history,
                forecast_origin=origin,
                model=self._model,
                forecast_horizon=horizon,
                progress_callback=progress_callback,
            )
            points: list[dict[str, Any]] = []
            for row in path.sort_values("horizon", kind="mergesort").itertuples(index=False):
                schedule = open_schedule[int(row.horizon) - 1]
                raw = (
                    None if pd.isna(row.raw_lightgbm_forecast) else float(row.raw_lightgbm_forecast)
                )
                operational = 0.0 if schedule == 0 else (raw if schedule == 1 else None)
                points.append(
                    {
                        "date": row.Date.date().isoformat(),
                        "horizon": int(row.horizon),
                        "raw_forecast": raw,
                        "forecast_available": bool(row.forecast_available),
                        "unavailable_reason": row.unavailable_reason,
                        "open_schedule": schedule,
                        "operational_forecast": operational,
                    }
                )
        _emit(
            progress_callback,
            "uncertainty_unavailable",
            reason="custom_future_planning_assumptions_are_not_calibrated_by_phase_8",
        )
        _emit(
            progress_callback,
            "inventory_recommendation_unavailable",
            reason="custom_future_planning_assumptions_have_no_approved_inventory_buffer_profile",
        )
        _emit(progress_callback, "completed", completed_horizons=len(points))
        return {
            "state": "available"
            if all(point["forecast_available"] for point in points)
            else "partial",
            "mode": "on_demand_recursive",
            "store_id": store_id,
            "forecast_origin": forecast_origin.isoformat(),
            "horizon_days": horizon,
            "model": {
                "model_id": self._metadata["model_id"],
                "model_version": self._metadata["model_version"],
                "num_trees": self._metadata["num_trees"],
                "predictor_contract": self._metadata["predictor_contract"],
                "model_sha256": self._metadata["model_sha256"],
            },
            "points": points,
            "uncertainty": {
                "state": "unavailable",
                "reason": (
                    "on_demand_planning_assumptions_are_not_calibrated_by_the_saved_Phase_8_fit"
                ),
            },
            "inventory_recommendation": {
                "state": "unavailable",
                "reason": "no_approved_inventory_buffer_profile_for_custom_on_demand_assumptions",
            },
            "interpretation": (
                "raw recursive Sales forecast is computed before separate Open routing; "
                "all outputs are monetary turnover values"
            ),
        }
