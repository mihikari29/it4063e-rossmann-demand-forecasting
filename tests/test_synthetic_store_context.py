from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pytest

from rossmann_forecasting.features.contract import PREDICTOR_COLUMNS
from rossmann_forecasting.inventory.synthetic_store_context import (
    GENERATOR_VERSION,
    SCHEMA_VERSION,
    STORE_CONTEXT_SCHEMA,
    StoreContextIntegrityError,
    generate_store_context,
    generate_store_context_artifact,
    validate_store_context,
    validate_store_context_artifact,
)


def _records(table: pa.Table) -> dict[int, tuple[bool, bool, int | None]]:
    return {
        store: (weather, perishable, shelf_life)
        for store, weather, perishable, shelf_life in zip(
            table.column("Store").to_pylist(),
            table.column("WeatherSensitive").to_pylist(),
            table.column("PerishableAssortmentFlag").to_pylist(),
            table.column("ShelfLifeDays").to_pylist(),
            strict=True,
        )
    }


def test_generation_is_deterministic_and_input_order_invariant() -> None:
    store_ids = [17, 2, 1115, 8, 31, 1]
    first = generate_store_context(store_ids)
    repeated = generate_store_context(store_ids)
    reordered = generate_store_context(reversed(store_ids))

    assert first.equals(repeated, check_metadata=True)
    assert first.equals(reordered, check_metadata=True)
    assert first.column("Store").to_pylist() == [1, 2, 8, 17, 31, 1115]


def test_store_identity_is_stable_across_subsets() -> None:
    all_rows = _records(generate_store_context([1, 5, 9, 40, 1115]))
    subset_rows = _records(generate_store_context([1115, 5]))

    assert subset_rows == {store: all_rows[store] for store in (5, 1115)}


def test_schema_domains_null_rules_and_unique_store_ids() -> None:
    table = generate_store_context(range(1, 200))
    validate_store_context(table)

    assert table.schema.equals(STORE_CONTEXT_SCHEMA, check_metadata=True)
    assert table.column("Store").type == pa.int64()
    assert table.column("WeatherSensitive").type == pa.bool_()
    assert table.column("PerishableAssortmentFlag").type == pa.bool_()
    assert table.column("ShelfLifeDays").type == pa.int8()

    stores = table.column("Store").to_pylist()
    weather = table.column("WeatherSensitive").to_pylist()
    perishable = table.column("PerishableAssortmentFlag").to_pylist()
    shelf_life = table.column("ShelfLifeDays").to_pylist()
    assert len(stores) == len(set(stores))
    assert all(1 <= store <= 1115 for store in stores)
    assert all(isinstance(value, bool) for value in weather + perishable)
    assert all(
        (isinstance(days, int) and 3 <= days <= 14) if flag else days is None
        for flag, days in zip(perishable, shelf_life, strict=True)
    )


@pytest.mark.parametrize(
    "store_ids",
    [
        [],
        [1, 1],
        [0],
        [1116],
        [True],
        ["1"],
    ],
)
def test_invalid_store_rosters_are_rejected(store_ids: list[object]) -> None:
    with pytest.raises(StoreContextIntegrityError):
        generate_store_context(store_ids)  # type: ignore[arg-type]


def test_new_context_is_outside_frozen_predictor_contract() -> None:
    sidecar_columns = {
        "WeatherSensitive",
        "PerishableAssortmentFlag",
        "ShelfLifeDays",
    }
    assert len(PREDICTOR_COLUMNS) == 29
    assert sidecar_columns.isdisjoint(PREDICTOR_COLUMNS)


def test_manifest_schema_and_output_integrity(tmp_path: Path) -> None:
    for relative_path in (
        "src/rossmann_forecasting/inventory/synthetic_store_context.py",
        "scripts/generate_store_context.py",
    ):
        path = tmp_path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture source identity\n", encoding="utf-8")
    (tmp_path / "uv.lock").write_text("fixture lock identity\n", encoding="utf-8")

    result = generate_store_context_artifact(
        tmp_path,
        run_id="f02-test",
        command=["python", "scripts/generate_store_context.py", "--run-id", "f02-test"],
    )
    manifest = validate_store_context_artifact(result["run_directory"])

    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["generator_version"] == GENERATOR_VERSION
    assert manifest["summary"]["store_count"] == 1115
    assert manifest["configuration"]["store_roster"]["first_store"] == 1
    assert manifest["configuration"]["store_roster"]["last_store"] == 1115
    assert manifest["schema"]["fields"] == [
        {"name": "Store", "type": "int64", "nullable": False},
        {"name": "WeatherSensitive", "type": "bool", "nullable": False},
        {"name": "PerishableAssortmentFlag", "type": "bool", "nullable": False},
        {"name": "ShelfLifeDays", "type": "int8", "nullable": True},
    ]
    assert set(manifest["code"]["source_sha256"]) == {
        "generator_module",
        "command_entrypoint",
    }
    assert manifest["environment"]["uv_lock_sha256"]
    assert all(value == 0 for value in manifest["summary"]["invalid_value_counts"].values())
    assert (
        manifest["summary"]["missing_counts"]["ShelfLifeDays"]
        == manifest["summary"]["field_distributions"]["PerishableAssortmentFlag"]["false"]
    )

    output_path = result["run_directory"] / manifest["output"]["path"]
    assert output_path.stat().st_size == manifest["output"]["bytes"]
    with output_path.open("rb") as stream:
        assert stream.read(4) == b"PAR1"

    manifest_path = result["run_directory"] / "manifest.json"
    original_manifest_text = manifest_path.read_text(encoding="utf-8")
    broken_manifest = json.loads(original_manifest_text)
    broken_manifest["schema"]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(broken_manifest), encoding="utf-8")
    with pytest.raises(StoreContextIntegrityError, match="schema identity"):
        validate_store_context_artifact(result["run_directory"])
    manifest_path.write_text(original_manifest_text, encoding="utf-8")
    assert validate_store_context_artifact(result["run_directory"])["output"] == manifest["output"]

    with pytest.raises(FileExistsError):
        generate_store_context_artifact(
            tmp_path,
            run_id="f02-test",
            command=["python", "scripts/generate_store_context.py", "--run-id", "f02-test"],
        )
