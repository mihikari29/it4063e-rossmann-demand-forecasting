"""Prepare the owner-authorized, development-only F03 local projections."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import subprocess
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.forecasting.development_scenario_report import (
    load_authorized_phase7_artifacts,
)
from rossmann_forecasting.forecasting.scenario_evaluation import build_scenario_population

DEVELOPMENT_CUTOFF = date(2015, 7, 3)
SOURCE_IDENTITIES = {
    "train.csv": {
        "bytes": 38_057_952,
        "sha256": "f6e4597c142d7d909a13d53b68a8e85c00b9a4c7b5ff40adbb37d6829cc1f4cc",
    },
    "store.csv": {
        "bytes": 45_010,
        "sha256": "f56bd124a2849489e6bbb5c000f5fc9640204355e316475c918ae4d089afb344",
    },
}
TRAIN_FIELDS = ("Store", "Date", "Sales", "Promo", "StateHoliday", "SchoolHoliday")
STORE_FIELDS = ("Store", "StoreType", "Assortment")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_source(path: Path, filename: str) -> str:
    expected = SOURCE_IDENTITIES[filename]
    if not path.is_file() or path.stat().st_size != expected["bytes"]:
        raise ValueError(
            f"The documented official {filename} snapshot is missing or has wrong size."
        )
    digest = _sha256(path)
    if digest != expected["sha256"]:
        raise ValueError(f"The documented official {filename} snapshot has the wrong SHA-256.")
    return digest


def _parse_binary(value: str, *, field: str, row_number: int) -> int:
    if value not in {"0", "1"}:
        raise ValueError(f"Invalid {field} value in eligible train row {row_number}.")
    return int(value)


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


def prepare_f03_local_projections(root: Path, run_id: str) -> Path:
    """Read only the authorized development fields and publish immutable local projections."""
    if not run_id or any(
        character not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for character in run_id
    ):
        raise ValueError(
            "run_id must contain lowercase ASCII letters, digits, hyphens, or underscores."
        )

    source_root = root / "data/raw/rossmann"
    train_path = source_root / "train.csv"
    store_path = source_root / "store.csv"
    train_hash = _verify_source(train_path, "train.csv")
    store_hash = _verify_source(store_path, "store.csv")

    records, _, phase7_provenance, phase7_hashes = load_authorized_phase7_artifacts(root / "data")
    population = build_scenario_population(records)
    observed = population.loc[:, ["Store", "forecast_origin", "Date"]].copy()
    if observed.duplicated(["Store", "forecast_origin", "Date"]).any():
        raise ValueError("Pinned Phase 7 artifacts contain duplicate observed membership keys.")
    if pd.to_datetime(observed["Date"]).gt(pd.Timestamp(DEVELOPMENT_CUTOFF)).any():
        raise ValueError(
            "Pinned Phase 7 membership contains a target beyond the development cutoff."
        )
    target_store_dates = {
        (int(store), pd.Timestamp(target).date())
        for store, target in observed[["Store", "Date"]]
        .drop_duplicates()
        .itertuples(index=False, name=None)
    }
    target_dates = {target for _, target in target_store_dates}

    development_sales: list[tuple[int, pd.Timestamp, int]] = []
    seen_development_keys: set[tuple[int, date]] = set()
    metadata_by_store_date: dict[tuple[int, date], tuple[int, str, int]] = {}
    with train_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader, None)
        if header is None or len(header) != len(set(header)):
            raise ValueError("train.csv has a missing or duplicated header.")
        missing = set(TRAIN_FIELDS).difference(header)
        if missing:
            raise ValueError(f"train.csv is missing authorized fields: {sorted(missing)}.")
        indexes = {field: header.index(field) for field in TRAIN_FIELDS}
        expected_width = len(header)
        for row_number, row in enumerate(reader, start=2):
            if len(row) != expected_width:
                raise ValueError(f"Malformed CSV row width at train.csv line {row_number}.")
            try:
                target_date = date.fromisoformat(row[indexes["Date"]])
            except ValueError as error:
                raise ValueError(f"Invalid Date in train.csv line {row_number}.") from error
            if target_date > DEVELOPMENT_CUTOFF:
                continue

            try:
                store = int(row[indexes["Store"]])
                sales = int(row[indexes["Sales"]])
            except ValueError as error:
                raise ValueError(
                    f"Invalid Store or Sales in eligible train row {row_number}."
                ) from error
            if not 1 <= store <= 1115 or sales < 0:
                raise ValueError(
                    f"Out-of-domain Store or Sales in eligible train row {row_number}."
                )
            key = (store, target_date)
            if key in seen_development_keys:
                raise ValueError(
                    f"Duplicate eligible Store-Date key in train.csv line {row_number}."
                )
            seen_development_keys.add(key)
            development_sales.append((store, pd.Timestamp(target_date), sales))

            if target_date in target_dates and key in target_store_dates:
                promo = _parse_binary(row[indexes["Promo"]], field="Promo", row_number=row_number)
                school = _parse_binary(
                    row[indexes["SchoolHoliday"]], field="SchoolHoliday", row_number=row_number
                )
                state_holiday = row[indexes["StateHoliday"]]
                if not state_holiday:
                    raise ValueError(f"Empty StateHoliday in matched train row {row_number}.")
                metadata_by_store_date[key] = (promo, state_holiday, school)

    missing_target_keys = sorted(target_store_dates.difference(metadata_by_store_date))
    if missing_target_keys:
        raise ValueError(
            f"Development source lacks {len(missing_target_keys)} Phase 7 Store-Date keys."
        )

    store_metadata: dict[int, tuple[str, str]] = {}
    with store_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader, None)
        if header is None or len(header) != len(set(header)):
            raise ValueError("store.csv has a missing or duplicated header.")
        missing = set(STORE_FIELDS).difference(header)
        if missing:
            raise ValueError(f"store.csv is missing authorized fields: {sorted(missing)}.")
        indexes = {field: header.index(field) for field in STORE_FIELDS}
        expected_width = len(header)
        for row_number, row in enumerate(reader, start=2):
            if len(row) != expected_width:
                raise ValueError(f"Malformed CSV row width at store.csv line {row_number}.")
            try:
                store = int(row[indexes["Store"]])
            except ValueError as error:
                raise ValueError(f"Invalid Store in store.csv line {row_number}.") from error
            if store in store_metadata:
                raise ValueError(f"Duplicate Store metadata in store.csv line {row_number}.")
            store_type = row[indexes["StoreType"]]
            assortment = row[indexes["Assortment"]]
            if not store_type or not assortment:
                raise ValueError(f"Missing StoreType or Assortment in store.csv line {row_number}.")
            store_metadata[store] = (store_type, assortment)

    target_stores = set(observed["Store"].astype(int).unique())
    if not target_stores.issubset(store_metadata):
        raise ValueError("store.csv does not cover every Store in the observed Phase 7 roster.")

    sales_projection = (
        pd.DataFrame(development_sales, columns=["Store", "Date", "Sales"])
        .sort_values(["Store", "Date"], kind="mergesort")
        .reset_index(drop=True)
    )
    if sales_projection.empty or sales_projection["Date"].max().date() > DEVELOPMENT_CUTOFF:
        raise ValueError("Development Sales projection is empty or exceeds its date ceiling.")

    membership_rows: list[dict[str, Any]] = []
    for store, origin, target in observed.itertuples(index=False, name=None):
        store_id = int(store)
        target_date = pd.Timestamp(target).date()
        promo, holiday, school = metadata_by_store_date[(store_id, target_date)]
        store_type, assortment = store_metadata[store_id]
        membership_rows.append(
            {
                "Store": store_id,
                "forecast_origin": pd.Timestamp(origin),
                "Date": pd.Timestamp(target),
                "Promo": promo,
                "StoreType": store_type,
                "Assortment": assortment,
                "StateHoliday": holiday,
                "SchoolHoliday": school,
            }
        )
    membership = (
        pd.DataFrame(membership_rows)
        .sort_values(["Store", "forecast_origin", "Date"], kind="mergesort")
        .reset_index(drop=True)
    )
    if membership.duplicated(["Store", "forecast_origin", "Date"]).any():
        raise ValueError("Prepared metadata membership is not unique on the observed roster.")
    actual_keys = set(
        membership[["Store", "forecast_origin", "Date"]].itertuples(index=False, name=None)
    )
    expected_keys = set(
        observed[["Store", "forecast_origin", "Date"]].itertuples(index=False, name=None)
    )
    if actual_keys != expected_keys:
        raise ValueError(
            "Prepared metadata membership does not exactly match Phase 7 observed keys."
        )

    base = root / "data/interim/f03_local"
    destination = base / run_id
    base.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Immutable F03 projection destination already exists: {destination}")
    stage = Path(tempfile.mkdtemp(prefix=f".{run_id}-", dir=base))
    try:
        sales_path = stage / "sales_projection.parquet"
        membership_path = stage / "metadata_membership.parquet"
        sales_projection.to_parquet(sales_path, index=False)
        membership.to_parquet(membership_path, index=False)
        code = _git_identity(root)
        outputs = {
            sales_path.name: {"bytes": sales_path.stat().st_size, "sha256": _sha256(sales_path)},
            membership_path.name: {
                "bytes": membership_path.stat().st_size,
                "sha256": _sha256(membership_path),
            },
        }
        manifest = {
            "schema_version": "f03-local-projections-v1",
            "run_id": run_id,
            "purpose": (
                "owner-authorized F03-A weekly STL and F03-B retrospective metadata scenarios"
            ),
            "decision_reference": "ADR-032",
            "development_cutoff": DEVELOPMENT_CUTOFF.isoformat(),
            "protected_period_policy": (
                "rows after the cutoff were discarded after Date classification; "
                "no later values were interpreted"
            ),
            "source_snapshots": {
                "train.csv": {
                    "bytes": SOURCE_IDENTITIES["train.csv"]["bytes"],
                    "sha256": train_hash,
                },
                "store.csv": {
                    "bytes": SOURCE_IDENTITIES["store.csv"]["bytes"],
                    "sha256": store_hash,
                },
            },
            "phase7_artifacts": {"sha256": phase7_hashes, "provenance": phase7_provenance},
            "sales_projection": {
                "fields": ["Store", "Date", "Sales"],
                "rows": len(sales_projection),
                "maximum_date": sales_projection["Date"].max().date().isoformat(),
            },
            "metadata_membership": {
                "fields": [
                    "Store",
                    "forecast_origin",
                    "Date",
                    "Promo",
                    "StoreType",
                    "Assortment",
                    "StateHoliday",
                    "SchoolHoliday",
                ],
                "observed_membership_keys": len(membership),
                "unique_store_date_keys": len(target_store_dates),
                "distinct_stores": int(membership["Store"].nunique()),
                "maximum_target_date": membership["Date"].max().date().isoformat(),
                "exact_key_reconciliation": "passed against all Phase 7 observed membership keys",
                "availability_interpretation": (
                    "retrospective grouping only; not a causal or origin-known claim"
                ),
            },
            "outputs": outputs,
            "runtime": {"python": platform.python_version(), "platform": platform.platform()},
            "code": code,
            "random_seed": None,
            "randomness": "none; deterministic projection",
        }
        (stage / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(stage, destination)
    except BaseException:
        if stage.exists():
            for child in stage.iterdir():
                child.unlink(missing_ok=True)
            stage.rmdir()
        raise
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    arguments = parser.parse_args()
    destination = prepare_f03_local_projections(repository_root(), arguments.run_id)
    print(f"F03 local projections prepared: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
