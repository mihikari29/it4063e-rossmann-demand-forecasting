from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from rossmann_forecasting.analysis.synthetic_store_context_eda import (
    EXPECTED_LOGICAL_SHA256,
    generate_synthetic_context_eda_artifact,
)
from rossmann_forecasting.inventory.synthetic_store_context import (
    generate_store_context_artifact,
)


def _input_artifact(root: Path) -> Path:
    for relative_path in (
        "src/rossmann_forecasting/inventory/synthetic_store_context.py",
        "scripts/generate_store_context.py",
    ):
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture source identity\n", encoding="utf-8")
    (root / "uv.lock").write_text("fixture lock identity\n", encoding="utf-8")
    result = generate_store_context_artifact(root, run_id="f02-store-context-20261229-v5")
    assert result["manifest"]["output"]["logical_sha256"] == EXPECTED_LOGICAL_SHA256
    return result["run_directory"]


def test_synthetic_context_eda_exports_verified_tables_figure_and_manifest(tmp_path: Path) -> None:
    input_directory = _input_artifact(tmp_path)
    result = generate_synthetic_context_eda_artifact(
        tmp_path,
        input_directory,
        run_id="f03-a-test-eda-v1",
    )

    output = result["run_directory"]
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    records = pq.read_table(input_directory / "store_context.parquet").to_pandas()
    assert manifest["input_artifact"]["logical_sha256"] == EXPECTED_LOGICAL_SHA256
    assert manifest["summary"] == {
        "store_count": 1115,
        "weather_sensitive_true": 346,
        "weather_sensitive_false": 769,
        "perishable_assortment_true": 294,
        "perishable_assortment_false": 821,
        "shelf_life_non_null": 294,
        "flag_cross_tab_total": 1115,
        "conditional_invalid_values": 0,
    }
    assert manifest["output_file_sha256"].keys() == {
        "conditional_missingness.csv",
        "field_distribution.csv",
        "field_validity.csv",
        "overview.png",
        "report.md",
        "weather_perishability_crosstab.csv",
    }
    assert all(
        hashlib.sha256((output / filename).read_bytes()).hexdigest() == digest
        for filename, digest in manifest["output_file_sha256"].items()
    )
    cross_tab = pd.read_csv(output / "weather_perishability_crosstab.csv")
    body = cross_tab[cross_tab["WeatherSensitive"].astype(str).isin({"False", "True"})]
    totals = cross_tab[cross_tab["WeatherSensitive"].astype(str).eq("Total")].iloc[0]
    assert int(body[["PerishableFalse", "PerishableTrue"]].to_numpy().sum()) == len(records)
    assert int(totals["Total"]) == len(records)

    for weather_value in (False, True):
        expected = int(records["WeatherSensitive"].eq(weather_value).sum())
        row = cross_tab[cross_tab["WeatherSensitive"].astype(str).eq(str(weather_value))].iloc[0]
        assert int(row["Total"]) == expected
        assert int(row["PerishableFalse"] + row["PerishableTrue"]) == expected

    for perishable_value, column in (
        (False, "PerishableFalse"),
        (True, "PerishableTrue"),
    ):
        expected = int(records["PerishableAssortmentFlag"].eq(perishable_value).sum())
        assert int(totals[column]) == expected
        assert int(body[column].sum()) == expected

    for weather_value in (False, True):
        for perishable_value, column in (
            (False, "PerishableFalse"),
            (True, "PerishableTrue"),
        ):
            row = cross_tab[cross_tab["WeatherSensitive"].astype(str).eq(str(weather_value))].iloc[
                0
            ]
            expected = int(
                (
                    records["WeatherSensitive"].eq(weather_value)
                    & records["PerishableAssortmentFlag"].eq(perishable_value)
                ).sum()
            )
            assert int(row[column]) == expected

    assert (output / "overview.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert "not observed Rossmann" in (output / "report.md").read_text(encoding="utf-8")

    with pytest.raises(FileExistsError, match="immutable"):
        generate_synthetic_context_eda_artifact(
            tmp_path,
            input_directory,
            run_id="f03-a-test-eda-v1",
        )


def test_synthetic_context_eda_rejects_wrong_input_identity(tmp_path: Path) -> None:
    input_directory = _input_artifact(tmp_path)
    manifest_path = input_directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["run_id"] = "other-sidecar"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="accepted f02-store-context"):
        generate_synthetic_context_eda_artifact(
            tmp_path,
            input_directory,
            run_id="f03-a-test-eda-v2",
        )
