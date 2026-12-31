"""Independent synthetic public demonstration profile.

This module has no dependency on canonical Rossmann artifacts or data readers. It builds an
artificial Store-by-date turnover panel, fits a small LightGBM model to that panel, and serves
bounded recursive inference from the generated history.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import subprocess
import sys
from collections.abc import Iterator, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    import lightgbm as lgb

PROFILE_ID = "independent-synthetic-lightgbm-v1"
PROFILE_LABEL = "Independent synthetic demonstration"
SEED = 4063
STORE_IDS = tuple(range(101, 113))
TRAIN_START = date(2024, 1, 1)
TRAINING_CUTOFF = date(2025, 10, 31)
LATEST_HISTORY_DATE = date(2025, 12, 26)
MAX_HORIZON = 14
EVALUATION_ORIGINS = (
    date(2025, 10, 31),
    date(2025, 11, 14),
    date(2025, 11, 28),
    date(2025, 12, 12),
)
FEATURE_NAMES = (
    "store_id",
    "weekday",
    "day_of_year_sin",
    "day_of_year_cos",
    "trend_day",
    "promo",
    "lag_1",
    "lag_7",
    "lag_14",
    "mean_7",
    "mean_28",
)
MODEL_FILENAME = "synthetic_lightgbm.txt"
MODEL_TREE_FILENAME = "synthetic_lightgbm_trees.json"
HISTORY_FILENAME = "synthetic_history.csv"
EVALUATION_FILENAME = "synthetic_evaluation.json"
MANIFEST_FILENAME = "synthetic_profile_manifest.json"


class PublicDemoProfileError(ValueError):
    """A generated profile failed its schema or content-integrity checks."""


class _PortableLightGBM:
    """Evaluate a numeric LightGBM tree dump without native runtime libraries."""

    def __init__(self, model_dump: dict[str, Any]) -> None:
        if model_dump.get("objective") != "regression_l1":
            raise PublicDemoProfileError("The portable model objective is unsupported.")
        if model_dump.get("average_output") is not False:
            raise PublicDemoProfileError("The portable model output scaling is unsupported.")
        if model_dump.get("num_tree_per_iteration") != 1:
            raise PublicDemoProfileError("The portable model tree layout is unsupported.")
        feature_names = model_dump.get("feature_names")
        trees = model_dump.get("tree_info")
        if not isinstance(feature_names, list) or feature_names != list(FEATURE_NAMES):
            raise PublicDemoProfileError("The portable model feature order is unsupported.")
        if not isinstance(trees, list) or not trees:
            raise PublicDemoProfileError("The portable model contains no trees.")
        self._feature_names = tuple(feature_names)
        self._tree_roots = tuple(tree["tree_structure"] for tree in trees)

    def feature_name(self) -> list[str]:
        return list(self._feature_names)

    def num_trees(self) -> int:
        return len(self._tree_roots)

    def predict(self, feature_values: dict[str, float]) -> float:
        try:
            values = tuple(float(feature_values[name]) for name in self._feature_names)
        except (KeyError, TypeError, ValueError) as exc:
            raise PublicDemoProfileError(
                "Portable model inputs do not match the feature contract."
            ) from exc
        prediction = 0.0
        for root in self._tree_roots:
            node = root
            while "leaf_value" not in node:
                if node.get("decision_type") != "<=":
                    raise PublicDemoProfileError("The portable model split type is unsupported.")
                feature_index = int(node["split_feature"])
                if not 0 <= feature_index < len(values):
                    raise PublicDemoProfileError("The portable model split feature is invalid.")
                child_name = (
                    "left_child"
                    if values[feature_index] <= float(node["threshold"])
                    else "right_child"
                )
                node = node[child_name]
            prediction += float(node["leaf_value"])
        return prediction


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _write_json(path: Path, value: Any) -> None:
    path.write_bytes(_canonical_json(value) + b"\n")


def _git_value(root: Path, *args: str, fallback: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=root, check=True, capture_output=True, text=True
        )
    except (OSError, subprocess.CalledProcessError):
        return fallback
    return result.stdout.strip()


def generate_synthetic_panel() -> pd.DataFrame:
    """Create a deterministic retail-like panel with no external or Rossmann source values."""
    random = np.random.default_rng(SEED)
    dates = pd.date_range(TRAIN_START, LATEST_HISTORY_DATE, freq="D")
    weekday_profile = (0.91, 0.95, 0.98, 1.02, 1.10, 1.20, 0.0)
    rows: list[dict[str, Any]] = []
    for store_id in STORE_IDS:
        store_base = 5_400.0 + (store_id - STORE_IDS[0]) * 235.0
        for trend_day, timestamp in enumerate(dates):
            day = timestamp.date()
            open_flag = day.weekday() != 6
            promo = int(
                open_flag
                and day.weekday() in (3, 4, 5)
                and (day.toordinal() + store_id * 7) % 19 in (0, 1, 2)
            )
            yearly_phase = 2.0 * math.pi * (day.timetuple().tm_yday / 365.25)
            seasonal = 1.0 + 0.075 * math.sin(yearly_phase + store_id * 0.013)
            trend = 1.0 + 0.00013 * trend_day
            expected = (
                store_base
                * weekday_profile[day.weekday()]
                * seasonal
                * trend
                * (1.0 + 0.14 * promo)
            )
            noise = float(random.normal(0.0, store_base * 0.035)) if open_flag else 0.0
            turnover = max(0.0, expected + noise) if open_flag else 0.0
            rows.append(
                {
                    "store_id": store_id,
                    "date": day.isoformat(),
                    "turnover_value": round(turnover, 4),
                    "synthetic_open": int(open_flag),
                    "synthetic_promo": promo,
                }
            )
    return pd.DataFrame(rows)


def _feature_values(
    store_id: int,
    target_date: date,
    promo: int,
    history: Sequence[float],
) -> dict[str, float]:
    if len(history) < 28:
        raise PublicDemoProfileError("At least 28 generated history days are required.")
    day_number = (target_date - TRAIN_START).days
    annual_phase = 2.0 * math.pi * (target_date.timetuple().tm_yday / 365.25)
    return {
        "store_id": float(store_id),
        "weekday": float(target_date.weekday() + 1),
        "day_of_year_sin": math.sin(annual_phase),
        "day_of_year_cos": math.cos(annual_phase),
        "trend_day": float(day_number),
        "promo": float(promo),
        "lag_1": float(history[-1]),
        "lag_7": float(history[-7]),
        "lag_14": float(history[-14]),
        "mean_7": float(np.mean(history[-7:])),
        "mean_28": float(np.mean(history[-28:])),
    }


def _training_table(panel: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray]:
    cutoff_text = TRAINING_CUTOFF.isoformat()
    features: list[dict[str, float]] = []
    targets: list[float] = []
    for store_id, group in panel.groupby("store_id", sort=True):
        values = group["turnover_value"].to_numpy(dtype=np.float64)
        group_dates = pd.to_datetime(group["date"], format="%Y-%m-%d")
        promos = group["synthetic_promo"].to_numpy(dtype=np.int8)
        for index, timestamp in enumerate(group_dates):
            if index < 28 or timestamp.date().isoformat() > cutoff_text:
                continue
            target_date = timestamp.date()
            features.append(
                _feature_values(int(store_id), target_date, int(promos[index]), values[:index])
            )
            targets.append(float(values[index]))
    if not features:
        raise PublicDemoProfileError("The generated panel did not produce training rows.")
    return pd.DataFrame(features, columns=FEATURE_NAMES), np.asarray(targets, dtype=np.float64)


def _metric_summary(actual: list[float], predicted: list[float]) -> dict[str, float | int]:
    actual_array = np.asarray(actual, dtype=np.float64)
    predicted_array = np.asarray(predicted, dtype=np.float64)
    errors = predicted_array - actual_array
    denominator = float(np.sum(np.abs(actual_array)))
    return {
        "eligible_open_rows": int(actual_array.size),
        "mae": float(np.mean(np.abs(errors))),
        "rmse": float(np.sqrt(np.mean(np.square(errors)))),
        "wape": float(np.sum(np.abs(errors)) / denominator) if denominator > 0 else 0.0,
    }


def _walk_forward_evaluation(model: lgb.Booster, panel: pd.DataFrame) -> dict[str, Any]:
    indexed = {(int(row.store_id), row.date): row for row in panel.itertuples(index=False)}
    block_summaries: list[dict[str, Any]] = []
    overall_actual: dict[str, list[float]] = {"synthetic_lightgbm": [], "weekly_reference": []}
    overall_prediction: dict[str, list[float]] = {
        "synthetic_lightgbm": [],
        "weekly_reference": [],
    }
    for block_index, origin in enumerate(EVALUATION_ORIGINS, start=1):
        by_model_actual = {key: [] for key in overall_actual}
        by_model_prediction = {key: [] for key in overall_prediction}
        first_target = origin + timedelta(days=1)
        last_target = origin + timedelta(days=MAX_HORIZON)
        for store_id in STORE_IDS:
            history_rows = panel.loc[
                panel["store_id"].eq(store_id) & panel["date"].le(origin.isoformat())
            ]
            history = history_rows["turnover_value"].to_list()
            model_predictions: list[float] = []
            weekly_predictions: list[float] = []
            for horizon in range(1, MAX_HORIZON + 1):
                target_date = origin + timedelta(days=horizon)
                target_row = indexed[(store_id, target_date.isoformat())]
                feature_row = _feature_values(
                    store_id,
                    target_date,
                    int(target_row.synthetic_promo),
                    [*history, *model_predictions],
                )
                model_value = max(
                    0.0,
                    float(
                        model.predict(
                            pd.DataFrame([feature_row], columns=FEATURE_NAMES),
                            num_threads=1,
                        )[0]
                    ),
                )
                weekly_value = (
                    float(history[-7 + horizon - 1])
                    if horizon <= 7
                    else weekly_predictions[horizon - 8]
                )
                model_predictions.append(model_value)
                weekly_predictions.append(weekly_value)
                if int(target_row.synthetic_open) == 1:
                    actual_value = float(target_row.turnover_value)
                    by_model_actual["synthetic_lightgbm"].append(actual_value)
                    by_model_prediction["synthetic_lightgbm"].append(model_value)
                    by_model_actual["weekly_reference"].append(actual_value)
                    by_model_prediction["weekly_reference"].append(weekly_value)
                    overall_actual["synthetic_lightgbm"].append(actual_value)
                    overall_prediction["synthetic_lightgbm"].append(model_value)
                    overall_actual["weekly_reference"].append(actual_value)
                    overall_prediction["weekly_reference"].append(weekly_value)
        model_metrics = {
            key: _metric_summary(by_model_actual[key], by_model_prediction[key])
            for key in by_model_actual
        }
        block_summaries.append(
            {
                "block_id": f"generated_holdout_{block_index}",
                "origin": origin.isoformat(),
                "start_date": first_target.isoformat(),
                "end_date": last_target.isoformat(),
                "metrics": model_metrics,
                "mae_change_vs_first_block_pct": None,
            }
        )
    first_mae = float(block_summaries[0]["metrics"]["synthetic_lightgbm"]["mae"])
    for block in block_summaries[1:]:
        current_mae = float(block["metrics"]["synthetic_lightgbm"]["mae"])
        block["mae_change_vs_first_block_pct"] = (
            100.0 * (current_mae - first_mae) / first_mae if first_mae else 0.0
        )
    overall = {
        key: _metric_summary(overall_actual[key], overall_prediction[key]) for key in overall_actual
    }
    return {
        "evidence_kind": "independent_synthetic_walk_forward",
        "training_cutoff": TRAINING_CUTOFF.isoformat(),
        "forecast_horizon_days": MAX_HORIZON,
        "blocks": block_summaries,
        "overall_metrics": overall,
        "interpretation": (
            "Metrics compare generated synthetic values only. They are not Rossmann model "
            "performance or evidence of business effect."
        ),
    }


def build_public_demo_profile(
    output_dir: Path,
    *,
    repository_root: Path,
    command: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Train and write a complete deterministic public profile from artificial values only."""
    import lightgbm as lgb

    output_dir = output_dir.resolve(strict=False)
    if output_dir.exists():
        raise FileExistsError(f"Synthetic profile output already exists: {output_dir}")
    output_dir.mkdir(parents=True)
    root = repository_root.resolve(strict=True)
    panel = generate_synthetic_panel()
    training_features, training_targets = _training_table(panel)
    dataset = lgb.Dataset(
        training_features,
        label=training_targets,
        feature_name=list(FEATURE_NAMES),
        free_raw_data=False,
    )
    model = lgb.train(
        {
            "objective": "regression_l1",
            "metric": "mae",
            "learning_rate": 0.045,
            "num_leaves": 15,
            "min_data_in_leaf": 24,
            "feature_fraction": 0.92,
            "verbosity": -1,
            "seed": SEED,
            "feature_fraction_seed": SEED,
            "data_random_seed": SEED,
            "deterministic": True,
            "force_col_wise": True,
            "num_threads": 2,
        },
        dataset,
        num_boost_round=80,
    )
    model_path = output_dir / MODEL_FILENAME
    model.save_model(str(model_path))
    model_tree_path = output_dir / MODEL_TREE_FILENAME
    _write_json(model_tree_path, model.dump_model())
    history_path = output_dir / HISTORY_FILENAME
    panel.to_csv(history_path, index=False, lineterminator="\n", float_format="%.4f")
    evaluation = _walk_forward_evaluation(model, panel)
    evaluation_path = output_dir / EVALUATION_FILENAME
    _write_json(evaluation_path, evaluation)
    module_path = root / "src" / "rossmann_forecasting" / "app" / "public_demo.py"
    build_script_path = root / "scripts" / "build_independent_demo_profile.py"
    source_hash = _sha256(module_path)
    build_script_hash = _sha256(build_script_path)
    lock_path = root / "uv.lock"
    lock_hash = _sha256(lock_path)
    profile_manifest = {
        "schema_version": "independent-synthetic-profile-v1",
        "profile_id": PROFILE_ID,
        "profile_label": PROFILE_LABEL,
        "created_for_public_demonstration": True,
        "source_declaration": {
            "kind": "deterministically_generated_artificial_panel",
            "rossmann_data_included": False,
            "external_data_sources": [],
            "source_files_included": False,
            "rossmann_derived_outputs_included": False,
        },
        "seed": SEED,
        "generation": {
            "start_date": TRAIN_START.isoformat(),
            "latest_history_date": LATEST_HISTORY_DATE.isoformat(),
            "store_ids": list(STORE_IDS),
            "daily_rows": int(len(panel)),
            "training_cutoff": TRAINING_CUTOFF.isoformat(),
            "training_rows": int(len(training_features)),
            "training_features": list(FEATURE_NAMES),
            "training_configuration": {
                "objective": "regression_l1",
                "num_boost_round": 80,
                "num_leaves": 15,
                "learning_rate": 0.045,
                "min_data_in_leaf": 24,
                "num_threads": 2,
            },
        },
        "artifacts": {
            MODEL_FILENAME: {"sha256": _sha256(model_path), "bytes": model_path.stat().st_size},
            MODEL_TREE_FILENAME: {
                "sha256": _sha256(model_tree_path),
                "bytes": model_tree_path.stat().st_size,
            },
            HISTORY_FILENAME: {
                "sha256": _sha256(history_path),
                "bytes": history_path.stat().st_size,
            },
            EVALUATION_FILENAME: {
                "sha256": _sha256(evaluation_path),
                "bytes": evaluation_path.stat().st_size,
            },
        },
        "model": {
            "model_id": f"independent-synthetic-lightgbm-{_sha256(model_path)[:12]}",
            "num_trees": int(model.num_trees()),
            "feature_names": list(model.feature_name()),
            "inference_origin": LATEST_HISTORY_DATE.isoformat(),
            "future_sales_used": False,
            "request_time_training": False,
        },
        "evaluation_summary": evaluation["overall_metrics"],
        "code": {
            "revision": _git_value(root, "rev-parse", "HEAD", fallback="unavailable"),
            "branch": _git_value(root, "branch", "--show-current", fallback="unavailable"),
            "working_tree": (
                "clean"
                if not _git_value(root, "status", "--porcelain", fallback="unavailable")
                else "dirty"
            ),
            "source_files": {
                "src/rossmann_forecasting/app/public_demo.py": source_hash,
                "scripts/build_independent_demo_profile.py": build_script_hash,
            },
            "build_command": list(
                command or ("python", "scripts/build_independent_demo_profile.py")
            ),
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "lightgbm": lgb.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "uv_lock_sha256": lock_hash,
        },
        "limitations": [
            "Every observation and model input in this profile was generated artificially.",
            "The trained model and synthetic holdout metrics say nothing about Rossmann accuracy.",
            "Forecast uncertainty is unavailable; no empirical calibration is included.",
            "Inventory output is a user-parameterized turnover-equivalent value simulation.",
            "No instructor acceptance of this profile as a course substitute is claimed.",
        ],
    }
    manifest_path = output_dir / MANIFEST_FILENAME
    _write_json(manifest_path, profile_manifest)
    return {
        "output_dir": str(output_dir),
        "profile_id": PROFILE_ID,
        "manifest_sha256": _sha256(manifest_path),
        "artifact_count": len(profile_manifest["artifacts"]) + 1,
        "daily_rows": int(len(panel)),
        "training_rows": int(len(training_features)),
        "model_id": profile_manifest["model"]["model_id"],
        "evaluation": evaluation["overall_metrics"],
    }


class PublicDemoRuntime:
    """Verified read and inference service for the independent generated profile."""

    def __init__(
        self,
        *,
        profile_dir: Path,
        manifest: dict[str, Any],
        model: _PortableLightGBM,
        history: pd.DataFrame,
        evaluation: dict[str, Any],
    ) -> None:
        self.profile_dir = profile_dir
        self.manifest = manifest
        self.model = model
        self.history_frame = history
        self.evaluation = evaluation
        self._history_by_store = {
            int(store_id): group.sort_values("date", kind="mergesort").reset_index(drop=True)
            for store_id, group in history.groupby("store_id", sort=True)
        }

    @classmethod
    def open(
        cls, profile_dir: Path, *, expected_manifest_sha256: str | None = None
    ) -> PublicDemoRuntime:
        profile_dir = profile_dir.resolve(strict=True)
        manifest_path = profile_dir / MANIFEST_FILENAME
        if expected_manifest_sha256 and _sha256(manifest_path) != expected_manifest_sha256:
            raise PublicDemoProfileError(
                "The pinned synthetic profile manifest hash does not match."
            )
        manifest = json.loads(manifest_path.read_bytes())
        if manifest.get("profile_id") != PROFILE_ID:
            raise PublicDemoProfileError("The synthetic profile identity is unsupported.")
        declaration = manifest.get("source_declaration", {})
        if declaration.get("rossmann_data_included") is not False:
            raise PublicDemoProfileError("The public synthetic profile must exclude Rossmann data.")
        for filename, record in manifest.get("artifacts", {}).items():
            artifact = profile_dir / filename
            if not artifact.is_file() or _sha256(artifact) != record.get("sha256"):
                raise PublicDemoProfileError(
                    f"Synthetic profile artifact failed verification: {filename}"
                )
        model_dump = json.loads((profile_dir / MODEL_TREE_FILENAME).read_bytes())
        model = _PortableLightGBM(model_dump)
        history = pd.read_csv(profile_dir / HISTORY_FILENAME, parse_dates=["date"])
        evaluation = json.loads((profile_dir / EVALUATION_FILENAME).read_bytes())
        required = {"store_id", "date", "turnover_value", "synthetic_open", "synthetic_promo"}
        if not required.issubset(history.columns) or history.empty:
            raise PublicDemoProfileError("The generated history table is missing required fields.")
        if model.feature_name() != list(FEATURE_NAMES):
            raise PublicDemoProfileError(
                "The loaded model feature order differs from the profile manifest."
            )
        return cls(
            profile_dir=profile_dir,
            manifest=manifest,
            model=model,
            history=history,
            evaluation=evaluation,
        )

    @property
    def model_id(self) -> str:
        return str(self.manifest["model"]["model_id"])

    @property
    def origin(self) -> date:
        return LATEST_HISTORY_DATE

    def catalog(self) -> dict[str, Any]:
        generation = self.manifest["generation"]
        return {
            "profile_id": PROFILE_ID,
            "profile_label": PROFILE_LABEL,
            "evidence_kind": "independent_synthetic_demonstration",
            "source_declaration": self.manifest["source_declaration"],
            "model": {
                **self.manifest["model"],
                "training_cutoff": generation["training_cutoff"],
                "training_rows": generation["training_rows"],
            },
            "history": {
                "start_date": generation["start_date"],
                "end_date": generation["latest_history_date"],
                "daily_rows": generation["daily_rows"],
            },
            "stores": [
                {"store_id": store_id, "name": f"Synthetic store {store_id}"}
                for store_id in generation["store_ids"]
            ],
            "forecast_origin": self.origin.isoformat(),
            "maximum_horizon": MAX_HORIZON,
            "supported": {
                "historical_exploration": True,
                "on_demand_forecasting": True,
                "ndjson_progress": True,
                "inventory_recalculation": True,
                "synthetic_monitoring_replay": True,
                "forecast_uncertainty": False,
                "rossmann_evidence": False,
            },
            "limitations": self.manifest["limitations"],
        }

    def history(self, store_id: int, start_date: date, end_date: date) -> list[dict[str, Any]]:
        if store_id not in self._history_by_store:
            raise PublicDemoProfileError("The requested synthetic store is unsupported.")
        if end_date < start_date:
            raise PublicDemoProfileError("The history date range is invalid.")
        group = self._history_by_store[store_id]
        selected = group.loc[
            group["date"].dt.date.ge(start_date) & group["date"].dt.date.le(end_date)
        ]
        return [
            {
                "store_id": store_id,
                "date": row.date.date().isoformat(),
                "turnover_value": float(row.turnover_value),
                "synthetic_open": int(row.synthetic_open),
                "synthetic_promo": int(row.synthetic_promo),
            }
            for row in selected.itertuples(index=False)
        ]

    def eda(self, store_id: int) -> dict[str, Any]:
        if store_id not in self._history_by_store:
            raise PublicDemoProfileError("The requested synthetic store is unsupported.")
        group = self._history_by_store[store_id].copy()
        open_rows = group.loc[group["synthetic_open"].eq(1)]
        group["weekday"] = group["date"].dt.day_name()
        weekday_order = (
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday",
        )
        weekday_values = []
        for name in weekday_order:
            rows = group.loc[group["weekday"].eq(name)]
            weekday_values.append(
                {
                    "weekday": name,
                    "mean_turnover_value": float(rows["turnover_value"].mean()),
                    "open_observations": int(rows["synthetic_open"].sum()),
                }
            )
        return {
            "store_id": store_id,
            "evidence_kind": "generated_synthetic_descriptive_summary",
            "start_date": group["date"].min().date().isoformat(),
            "end_date": group["date"].max().date().isoformat(),
            "calendar_rows": int(len(group)),
            "open_rows": int(len(open_rows)),
            "mean_open_turnover_value": float(open_rows["turnover_value"].mean()),
            "weekday_summary": weekday_values,
        }

    def comparison(self) -> dict[str, Any]:
        return self.evaluation

    def monitoring(self) -> dict[str, Any]:
        return {
            "evidence_kind": self.evaluation["evidence_kind"],
            "model_id": self.model_id,
            "training_cutoff": self.evaluation["training_cutoff"],
            "blocks": self.evaluation["blocks"],
            "overall_metrics": self.evaluation["overall_metrics"],
            "interpretation": self.evaluation["interpretation"],
        }

    def forecast_events(
        self,
        *,
        store_id: int,
        horizon: int,
        promo_plan: Sequence[int],
        open_schedule: Sequence[int | None],
    ) -> Iterator[dict[str, Any]]:
        if store_id not in self._history_by_store:
            raise PublicDemoProfileError("The requested synthetic store is unsupported.")
        if not 1 <= horizon <= MAX_HORIZON:
            raise PublicDemoProfileError("The requested horizon must be between 1 and 14 days.")
        if len(promo_plan) != horizon or len(open_schedule) != horizon:
            raise PublicDemoProfileError("Planning arrays must contain one value per horizon day.")
        if any(type(value) is not int or value not in (0, 1) for value in promo_plan):
            raise PublicDemoProfileError("Synthetic promotion plans must be binary.")
        if any(value not in (0, 1, None) for value in open_schedule):
            raise PublicDemoProfileError("Planned open values must be open, closed, or unknown.")
        group = self._history_by_store[store_id]
        if group["date"].max().date() != self.origin:
            raise PublicDemoProfileError(
                "The synthetic inference history does not end at its pinned origin."
            )
        values = group["turnover_value"].to_list()
        yield {"event": "request_validated", "store_id": store_id, "horizon_days": horizon}
        yield {"event": "model_loaded", "model_id": self.model_id}
        yield {
            "event": "history_context_ready",
            "store_id": store_id,
            "rows": len(values),
            "through": self.origin.isoformat(),
        }
        points: list[dict[str, Any]] = []
        for index in range(horizon):
            target = self.origin + timedelta(days=index + 1)
            feature = _feature_values(store_id, target, promo_plan[index], values)
            prediction = self.model.predict(feature)
            raw = max(0.0, prediction)
            scheduled_open = open_schedule[index]
            operational = 0.0 if scheduled_open == 0 else raw if scheduled_open == 1 else None
            point = {
                "date": target.isoformat(),
                "horizon": index + 1,
                "raw_forecast": raw,
                "operational_forecast": operational,
                "forecast_available": True,
                "open_schedule": scheduled_open,
                "synthetic_promo_plan": promo_plan[index],
            }
            points.append(point)
            values.append(raw)
            yield {
                "event": "horizon_completed",
                "horizon": index + 1,
                "raw_forecast": raw,
            }
        result = {
            "state": "available",
            "mode": "on_demand_recursive",
            "profile_id": PROFILE_ID,
            "evidence_kind": "independent_synthetic_demonstration",
            "store_id": store_id,
            "forecast_origin": self.origin.isoformat(),
            "horizon_days": horizon,
            "model": {
                "model_id": self.model_id,
                "model_version": PROFILE_ID,
                "num_trees": int(self.model.num_trees()),
                "training_cutoff": self.manifest["generation"]["training_cutoff"],
                "predictor_contract": "independent_synthetic_features_v1",
            },
            "points": points,
            "uncertainty": {
                "state": "unavailable",
                "reason": (
                    "This independent synthetic model has no empirical uncertainty calibration."
                ),
            },
            "inventory_recommendation": {
                "state": "not_requested",
                "reason": (
                    "Inventory values are recalculated separately from explicit user assumptions."
                ),
            },
            "interpretation": (
                "The fitted LightGBM trees are evaluated from their portable tree dump on an "
                "independent generated profile; raw turnover prediction is completed before "
                "separate planned-open routing."
            ),
        }
        yield {"event": "forecast_result", "result": result}
        yield {"event": "completed", "completed_horizons": len(points)}


def recalculate_inventory(
    *,
    forecast_values: Sequence[float],
    lead_time_days: int,
    review_period_days: int,
    initial_inventory_value: float,
    safety_buffer_pct: float,
) -> dict[str, Any]:
    """Recalculate a turnover-equivalent value target from explicit demo assumptions."""
    if not forecast_values or len(forecast_values) > MAX_HORIZON:
        raise PublicDemoProfileError("Inventory recalculation requires 1 to 14 forecast values.")
    if not 0 <= lead_time_days <= MAX_HORIZON or not 1 <= review_period_days <= MAX_HORIZON:
        raise PublicDemoProfileError("Lead time and review period are outside the supported range.")
    if not math.isfinite(initial_inventory_value) or initial_inventory_value < 0:
        raise PublicDemoProfileError(
            "Initial inventory value must be a finite non-negative number."
        )
    if not math.isfinite(safety_buffer_pct) or not 0 <= safety_buffer_pct <= 100:
        raise PublicDemoProfileError("Safety buffer must be between zero and 100 percent.")
    if any(not math.isfinite(value) or value < 0 for value in forecast_values):
        raise PublicDemoProfileError("Forecast values must be finite and non-negative.")
    protection_days = min(len(forecast_values), lead_time_days + review_period_days)
    protection_turnover = float(sum(forecast_values[:protection_days]))
    target_value = protection_turnover * (1.0 + safety_buffer_pct / 100.0)
    replenishment_value = max(0.0, target_value - initial_inventory_value)
    return {
        "evidence_kind": "user_parameterized_synthetic_inventory_value_simulation",
        "protection_days": protection_days,
        "protection_turnover_value": protection_turnover,
        "safety_buffer_pct": safety_buffer_pct,
        "target_inventory_value": target_value,
        "initial_inventory_value": initial_inventory_value,
        "replenishment_value": replenishment_value,
        "shortfall_to_target_value": max(0.0, target_value - initial_inventory_value),
        "interpretation": (
            "Turnover-equivalent monetary values under user inputs; not SKU quantities, "
            "physical stock, actual procurement, savings, or a service guarantee."
        ),
    }
