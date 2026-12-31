"""Prepare a local-only, origin-censored June 19 LightGBM inference bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import lightgbm as lgb
import pandas as pd

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.features.contract import PREDICTOR_COLUMNS, predictor_schema
from rossmann_forecasting.forecasting.lightgbm import CATEGORICAL_COLUMNS, vocabulary_hashes

ORIGIN = pd.Timestamp("2015-06-19")
SOURCE_HASHES = {
    "train.csv": "f6e4597c142d7d909a13d53b68a8e85c00b9a4c7b5ff40adbb37d6829cc1f4cc",
    "store.csv": "f56bd124a2849489e6bbb5c000f5fc9640204355e316475c918ae4d089afb344",
}
PHASE7_LIGHTGBM_MANIFEST_SHA256 = "ddd379fe4264dd90f618ba57791b97fcce3fd64199ffe95410c4f0d0695810c1"
STORE_CONTEXT_FIELDS = (
    "Store",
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_identity(root: Path) -> dict[str, Any]:
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    lock = root / "uv.lock"
    return {
        "revision": revision,
        "working_tree_dirty": bool(status.strip()),
        "uv_lock_sha256": _sha256(lock) if lock.is_file() else None,
    }


def prepare(root: Path, run_id: str) -> Path:
    if not run_id or any(
        character not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for character in run_id
    ):
        raise ValueError(
            "run_id must contain lowercase ASCII letters, digits, hyphens, or underscores."
        )
    phase7_manifest_path = root / "data/processed/lightgbm/manifest.json"
    if _sha256(phase7_manifest_path) != PHASE7_LIGHTGBM_MANIFEST_SHA256:
        raise ValueError("Pinned Phase 7 LightGBM manifest identity does not match.")
    phase7_manifest = json.loads(phase7_manifest_path.read_text(encoding="utf-8"))
    selection_manifest_path = root / "data/processed/model_selection/manifest.json"
    selection_manifest = json.loads(selection_manifest_path.read_text(encoding="utf-8"))
    model_identity = phase7_manifest["serialized_outer_models"]["validation_3"]
    model_source = root / model_identity["path"]
    if _sha256(model_source) != model_identity["sha256"]:
        raise ValueError("June 19 LightGBM Booster does not match its Phase 7 model identity.")
    config_path = root / "data/processed/lightgbm/configuration.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config.get("selected_boosting_rounds") != 180 or "2015-06-19" not in str(
        config.get("outer_windows")
    ):
        raise ValueError(
            "Pinned LightGBM configuration does not identify the June 19 180-round fit."
        )

    booster = lgb.Booster(model_file=str(model_source))
    if booster.num_feature() != len(PREDICTOR_COLUMNS) or booster.num_trees() != 180:
        raise ValueError("June 19 Booster feature or tree count differs from the accepted recipe.")
    categories = booster.pandas_categorical
    if categories is None or len(categories) != len(CATEGORICAL_COLUMNS):
        raise ValueError("June 19 Booster lacks the accepted ordered categorical vocabulary.")
    category_vocabularies = {
        name: tuple(values) for name, values in zip(CATEGORICAL_COLUMNS, categories, strict=True)
    }
    actual_vocabulary_hashes = vocabulary_hashes(category_vocabularies)
    expected_vocabulary_hashes = phase7_manifest["category_vocabulary_hashes_by_origin"][
        "validation_3"
    ]
    if actual_vocabulary_hashes != expected_vocabulary_hashes:
        raise ValueError("Booster categorical vocabulary hashes do not match Phase 7 provenance.")

    source_root = root / "data/raw/rossmann"
    for filename, expected_hash in SOURCE_HASHES.items():
        path = source_root / filename
        if not path.is_file() or _sha256(path) != expected_hash:
            raise ValueError(f"Documented official {filename} source identity is unavailable.")
    projection_dir = root / "data/interim/f03_local/f03-dev-20261229"
    projection_manifest_path = projection_dir / "manifest.json"
    projection_manifest = json.loads(projection_manifest_path.read_text(encoding="utf-8"))
    sales_path = projection_dir / "sales_projection.parquet"
    if _sha256(sales_path) != projection_manifest["outputs"][sales_path.name]["sha256"]:
        raise ValueError("F03 origin-history source projection hash mismatch.")
    source_history = pd.read_parquet(sales_path)
    history = source_history.loc[pd.to_datetime(source_history["Date"]).le(ORIGIN)].copy()
    history["Date"] = pd.to_datetime(history["Date"]).dt.normalize()
    if history.empty or history["Date"].gt(ORIGIN).any():
        raise ValueError("Origin-censored history is empty or contains later Sales.")

    store_path = source_root / "store.csv"
    header = pd.read_csv(store_path, nrows=0).columns.tolist()
    if not set(STORE_CONTEXT_FIELDS).issubset(header):
        raise ValueError("store.csv is missing required static predictor metadata.")
    store_context = pd.read_csv(store_path, usecols=list(STORE_CONTEXT_FIELDS))
    if store_context["Store"].duplicated().any() or len(store_context) != 1115:
        raise ValueError("Static Store context must contain exactly 1,115 unique Stores.")
    if store_context["StoreType"].isna().any() or store_context["Assortment"].isna().any():
        raise ValueError("Static categorical Store metadata must be complete.")

    destination = root / "data/interim/f04_local" / run_id
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Immutable F04 local inference bundle already exists: {destination}")
    stage = Path(tempfile.mkdtemp(prefix=f".{run_id}-", dir=destination.parent))
    try:
        staged_model = stage / "model_validation_3.txt"
        shutil.copyfile(model_source, staged_model)
        history_path = stage / "origin_history.parquet"
        stores_path = stage / "static_store_context.parquet"
        history.to_parquet(history_path, index=False)
        store_context.to_parquet(stores_path, index=False)
        model_metadata = {
            "model_id": "global_lightgbm_gbdt_regression_l1",
            "phase7_selection_run_id": selection_manifest["selection_run_id"],
            "fit_window": "validation_3",
            "forecast_origin": ORIGIN.date().isoformat(),
            "num_trees": booster.num_trees(),
            "num_predictors": booster.num_feature(),
            "predictor_contract": "phase-3-v1",
            "predictor_columns": list(PREDICTOR_COLUMNS),
            "predictor_schema": predictor_schema(),
            "category_vocabulary_hashes": actual_vocabulary_hashes,
            "model_sha256": model_identity["sha256"],
            "model_version": "phase7-validation_3-trial_A-180_rounds",
            "recipe": {
                "objective": config["objective"],
                "selected_trial": phase7_manifest["selected_trial"],
                "selected_trial_parameters": phase7_manifest["selected_trial_parameters"],
                "selected_boosting_rounds": phase7_manifest["selected_boosting_rounds"],
            },
            "future_covariate_assumption": config["future_covariate_availability_assumption"],
            "training_history_cutoff": ORIGIN.date().isoformat(),
            "source_sales_history_through_origin_only": True,
        }
        metadata_path = stage / "model_metadata.json"
        metadata_path.write_text(
            json.dumps(model_metadata, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        outputs = {
            path.name: {"bytes": path.stat().st_size, "sha256": _sha256(path)}
            for path in (staged_model, history_path, stores_path, metadata_path)
        }
        manifest = {
            "schema_version": "f04-local-inference-v1",
            "run_id": run_id,
            "decision_reference": "ADR-034",
            "execution_scope": "local_only",
            "model": model_metadata,
            "source_snapshots": SOURCE_HASHES,
            "phase7_manifest_sha256": _sha256(phase7_manifest_path),
            "phase7_selection_manifest_sha256": _sha256(selection_manifest_path),
            "phase7_configuration_sha256": _sha256(config_path),
            "f03_projection_manifest_sha256": _sha256(projection_manifest_path),
            "history": {
                "fields": ["Store", "Date", "Sales"],
                "rows": len(history),
                "stores": int(history["Store"].nunique()),
                "minimum_date": history["Date"].min().date().isoformat(),
                "maximum_date": history["Date"].max().date().isoformat(),
            },
            "store_context": {"fields": list(STORE_CONTEXT_FIELDS), "rows": len(store_context)},
            "future_planning_inputs": ["Promo", "StateHoliday", "SchoolHoliday"],
            "open_routing_input": "per-request separate schedule; not a predictor",
            "public_distribution_authorized": False,
            "outputs": outputs,
            "runtime": {"python": platform.python_version(), "platform": platform.platform()},
            "code": _git_identity(root),
            "random_seed": None,
            "randomness": "none; canonical accepted model and deterministic inference inputs",
        }
        (stage / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(stage, destination)
    except BaseException:
        if stage.exists():
            for path in stage.iterdir():
                path.unlink(missing_ok=True)
            stage.rmdir()
        raise
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    arguments = parser.parse_args()
    destination = prepare(repository_root(), arguments.run_id)
    print(f"Local F04 inference bundle prepared: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
