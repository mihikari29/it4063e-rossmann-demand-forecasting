"""Deterministic, versioned synthetic Store context sidecar for F02."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterable
from numbers import Integral
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

SCHEMA_VERSION = "f02-store-context-v1"
GENERATOR_VERSION = "f02-store-context-generator-v1"
MASTER_SEED = 4209
STORE_MIN = 1
STORE_MAX = 1115
APPROVED_STORE_IDS = tuple(range(STORE_MIN, STORE_MAX + 1))
WEATHER_PROBABILITY = (3, 10)
PERISHABLE_PROBABILITY = (1, 4)
SHELF_LIFE_MIN_DAYS = 3
SHELF_LIFE_MAX_DAYS = 14
_OUTPUT_FILENAME = "store_context.parquet"
_RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
_UINT64_RANGE = 1 << 64

STORE_CONTEXT_SCHEMA = pa.schema(
    [
        pa.field("Store", pa.int64(), nullable=False),
        pa.field("WeatherSensitive", pa.bool_(), nullable=False),
        pa.field("PerishableAssortmentFlag", pa.bool_(), nullable=False),
        pa.field("ShelfLifeDays", pa.int8(), nullable=True),
    ],
    metadata={
        b"schema_version": SCHEMA_VERSION.encode("ascii"),
        b"generator_version": GENERATOR_VERSION.encode("ascii"),
    },
)


class StoreContextIntegrityError(ValueError):
    """Raised when a Store context input or artifact violates its contract."""


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _draw_integer(store_id: int, field_name: str, counter: int = 0) -> int:
    if counter < 0:
        raise ValueError("Draw counter must be nonnegative.")
    key = [SCHEMA_VERSION, MASTER_SEED, store_id, field_name, counter]
    digest = hashlib.sha256(
        json.dumps(key, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=False)


def _bernoulli(store_id: int, field_name: str, probability: tuple[int, int]) -> bool:
    numerator, denominator = probability
    value = _draw_integer(store_id, field_name)
    return value * denominator < numerator * _UINT64_RANGE


def _shelf_life_days(store_id: int) -> int:
    count = SHELF_LIFE_MAX_DAYS - SHELF_LIFE_MIN_DAYS + 1
    limit = (_UINT64_RANGE // count) * count
    counter = 0
    while True:
        value = _draw_integer(store_id, "ShelfLifeDays", counter)
        if value < limit:
            return SHELF_LIFE_MIN_DAYS + value % count
        counter += 1


def _normalize_store_ids(store_ids: Iterable[int]) -> tuple[int, ...]:
    if isinstance(store_ids, (str, bytes)):
        raise StoreContextIntegrityError("Store identifiers must be an iterable of integers.")
    try:
        raw_ids = list(store_ids)
    except TypeError as exc:
        raise StoreContextIntegrityError(
            "Store identifiers must be an iterable of integers."
        ) from exc
    if not raw_ids:
        raise StoreContextIntegrityError("At least one Store identifier is required.")

    normalized: list[int] = []
    for store_id in raw_ids:
        if isinstance(store_id, bool) or not isinstance(store_id, Integral):
            raise StoreContextIntegrityError(f"Store identifier must be an integer: {store_id!r}.")
        value = int(store_id)
        if value < STORE_MIN or value > STORE_MAX:
            raise StoreContextIntegrityError(
                f"Store identifier is outside the approved roster: {value}."
            )
        normalized.append(value)
    if len(set(normalized)) != len(normalized):
        raise StoreContextIntegrityError("Store identifiers must be unique.")
    return tuple(sorted(normalized))


def generate_store_context(
    store_ids: Iterable[int] = APPROVED_STORE_IDS,
) -> pa.Table:
    """Generate sorted context rows for explicit IDs from the approved Store roster."""

    normalized_ids = _normalize_store_ids(store_ids)
    weather_sensitive = [
        _bernoulli(store_id, "WeatherSensitive", WEATHER_PROBABILITY) for store_id in normalized_ids
    ]
    perishable = [
        _bernoulli(store_id, "PerishableAssortmentFlag", PERISHABLE_PROBABILITY)
        for store_id in normalized_ids
    ]
    shelf_life = [
        _shelf_life_days(store_id) if is_perishable else None
        for store_id, is_perishable in zip(normalized_ids, perishable, strict=True)
    ]
    table = pa.Table.from_arrays(
        [
            pa.array(normalized_ids, type=pa.int64()),
            pa.array(weather_sensitive, type=pa.bool_()),
            pa.array(perishable, type=pa.bool_()),
            pa.array(shelf_life, type=pa.int8()),
        ],
        schema=STORE_CONTEXT_SCHEMA,
    )
    validate_store_context(table)
    return table


def validate_store_context(table: pa.Table) -> None:
    """Validate exact Arrow schema, ordering, uniqueness, domains and conditional nulls."""

    if not isinstance(table, pa.Table):
        raise StoreContextIntegrityError("Store context must be a PyArrow table.")
    if not table.schema.equals(STORE_CONTEXT_SCHEMA, check_metadata=True):
        raise StoreContextIntegrityError("Store context schema or version metadata is invalid.")
    if table.num_rows == 0:
        raise StoreContextIntegrityError("Store context must contain at least one row.")

    stores = table.column("Store").to_pylist()
    weather = table.column("WeatherSensitive").to_pylist()
    perishable = table.column("PerishableAssortmentFlag").to_pylist()
    shelf_life = table.column("ShelfLifeDays").to_pylist()

    if any(value is None for value in stores):
        raise StoreContextIntegrityError("Store identifiers cannot be null.")
    if stores != sorted(stores):
        raise StoreContextIntegrityError("Store context must be sorted by Store identity.")
    if len(stores) != len(set(stores)):
        raise StoreContextIntegrityError("Store identities must be unique.")
    if any(
        not isinstance(value, int) or value < STORE_MIN or value > STORE_MAX for value in stores
    ):
        raise StoreContextIntegrityError("Store identities must be inside the approved roster.")
    if any(value is None or not isinstance(value, bool) for value in weather + perishable):
        raise StoreContextIntegrityError("Boolean context fields must be non-null Booleans.")

    for is_perishable, days in zip(perishable, shelf_life, strict=True):
        if is_perishable:
            if not isinstance(days, int) or not (
                SHELF_LIFE_MIN_DAYS <= days <= SHELF_LIFE_MAX_DAYS
            ):
                raise StoreContextIntegrityError(
                    "Perishable rows require ShelfLifeDays in the inclusive range 3 to 14."
                )
        elif days is not None:
            raise StoreContextIntegrityError("Nonperishable rows require null ShelfLifeDays.")


def _schema_descriptor() -> list[dict[str, Any]]:
    return [
        {"name": field.name, "type": str(field.type), "nullable": field.nullable}
        for field in STORE_CONTEXT_SCHEMA
    ]


def _logical_sha256(table: pa.Table) -> str:
    rows = list(
        zip(
            table.column("Store").to_pylist(),
            table.column("WeatherSensitive").to_pylist(),
            table.column("PerishableAssortmentFlag").to_pylist(),
            table.column("ShelfLifeDays").to_pylist(),
            strict=True,
        )
    )
    payload = {
        "schema_version": SCHEMA_VERSION,
        "records": [list(row) for row in rows],
    }
    return _sha256_bytes(_canonical_json_bytes(payload))


def _summary(table: pa.Table) -> dict[str, Any]:
    stores = table.column("Store").to_pylist()
    weather = table.column("WeatherSensitive").to_pylist()
    perishable = table.column("PerishableAssortmentFlag").to_pylist()
    shelf_life = table.column("ShelfLifeDays").to_pylist()
    shelf_counts = {
        str(days): sum(value == days for value in shelf_life)
        for days in range(SHELF_LIFE_MIN_DAYS, SHELF_LIFE_MAX_DAYS + 1)
    }
    invalid_shelf = sum(
        (
            is_perishable
            and (value is None or not SHELF_LIFE_MIN_DAYS <= value <= SHELF_LIFE_MAX_DAYS)
        )
        or (not is_perishable and value is not None)
        for is_perishable, value in zip(perishable, shelf_life, strict=True)
    )
    return {
        "store_count": len(stores),
        "field_distributions": {
            "WeatherSensitive": {
                "true": sum(weather),
                "false": len(weather) - sum(weather),
            },
            "PerishableAssortmentFlag": {
                "true": sum(perishable),
                "false": len(perishable) - sum(perishable),
            },
            "ShelfLifeDays": shelf_counts,
        },
        "missing_counts": {
            "Store": table.column("Store").null_count,
            "WeatherSensitive": table.column("WeatherSensitive").null_count,
            "PerishableAssortmentFlag": table.column("PerishableAssortmentFlag").null_count,
            "ShelfLifeDays": table.column("ShelfLifeDays").null_count,
        },
        "invalid_value_counts": {
            "Store": sum(value < STORE_MIN or value > STORE_MAX for value in stores),
            "WeatherSensitive": sum(not isinstance(value, bool) for value in weather),
            "PerishableAssortmentFlag": sum(not isinstance(value, bool) for value in perishable),
            "ShelfLifeDays": invalid_shelf,
            "duplicate_store_ids": len(stores) - len(set(stores)),
        },
    }


def _git_identity(root: Path) -> dict[str, Any]:
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        capture_output=True,
        check=False,
        text=True,
    )
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=normal"],
        cwd=root,
        capture_output=True,
        check=False,
        text=True,
    )
    if revision.returncode != 0 or status.returncode != 0:
        return {
            "revision": None,
            "working_tree_dirty": None,
            "status_sha256": None,
        }
    status_bytes = status.stdout.encode("utf-8")
    return {
        "revision": revision.stdout.strip(),
        "working_tree_dirty": bool(status.stdout.strip()),
        "status_sha256": _sha256_bytes(status_bytes),
    }


def _environment_identity(root: Path) -> dict[str, Any]:
    lockfile = root / "uv.lock"
    return {
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "pyarrow_version": pa.__version__,
        "uv_lock_sha256": _sha256_file(lockfile) if lockfile.is_file() else None,
    }


def _source_identity(root: Path) -> dict[str, str]:
    source_paths = {
        "generator_module": Path("src/rossmann_forecasting/inventory/synthetic_store_context.py"),
        "command_entrypoint": Path("scripts/generate_store_context.py"),
    }
    result: dict[str, str] = {}
    for name, relative_path in source_paths.items():
        path = root / relative_path
        if not path.is_file():
            raise StoreContextIntegrityError(f"Generator source is missing: {relative_path}.")
        result[name] = _sha256_file(path)
    return result


def _manifest_for(
    root: Path,
    run_id: str,
    table: pa.Table,
    output_path: Path,
    command: list[str],
) -> dict[str, Any]:
    roster_bytes = _canonical_json_bytes(list(range(STORE_MIN, STORE_MAX + 1)))
    output = {
        "path": _OUTPUT_FILENAME,
        "bytes": output_path.stat().st_size,
        "sha256": _sha256_file(output_path),
        "logical_sha256": _logical_sha256(table),
    }
    schema_metadata = {
        "schema_version": SCHEMA_VERSION,
        "generator_version": GENERATOR_VERSION,
    }
    schema_payload = {
        "fields": _schema_descriptor(),
        "metadata": schema_metadata,
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "generator_version": GENERATOR_VERSION,
        "run_id": run_id,
        "command": command,
        "configuration": {
            "seed": MASTER_SEED,
            "store_roster": {
                "definition": "approved Phase 9 contract integer range",
                "first_store": STORE_MIN,
                "last_store": STORE_MAX,
                "count": STORE_MAX - STORE_MIN + 1,
                "sha256": _sha256_bytes(roster_bytes),
            },
            "probabilities": {
                "WeatherSensitive": "3/10",
                "PerishableAssortmentFlag": "1/4",
            },
            "shelf_life_days": {
                "minimum_inclusive": SHELF_LIFE_MIN_DAYS,
                "maximum_inclusive": SHELF_LIFE_MAX_DAYS,
                "algorithm": "uint64 rejection sampling, modulo 12 after acceptance",
            },
            "draw_key": {
                "encoding": "compact UTF-8 JSON array",
                "elements": [
                    SCHEMA_VERSION,
                    MASTER_SEED,
                    "Store",
                    "field_name",
                    "counter",
                ],
                "digest": "SHA-256; first 8 bytes unsigned big-endian",
                "counter_start": 0,
                "field_roles": [
                    "WeatherSensitive",
                    "PerishableAssortmentFlag",
                    "ShelfLifeDays",
                ],
            },
        },
        "input_identities": {
            "store_roster": {
                "kind": "approved integer range; no source-file reads",
                "count": STORE_MAX - STORE_MIN + 1,
                "sha256": _sha256_bytes(roster_bytes),
            }
        },
        "schema": {
            **schema_payload,
            "sha256": _sha256_bytes(_canonical_json_bytes(schema_payload)),
        },
        "output": output,
        "summary": _summary(table),
        "code": {
            **_git_identity(root),
            "source_sha256": _source_identity(root),
        },
        "environment": _environment_identity(root),
    }


def generate_store_context_artifact(
    root: Path,
    *,
    run_id: str,
    command: list[str] | None = None,
) -> dict[str, Any]:
    """Publish the complete approved roster to a new immutable local run directory."""

    if not _RUN_ID_PATTERN.fullmatch(run_id):
        raise StoreContextIntegrityError(
            "run_id must contain only letters, digits, dot, underscore or hyphen."
        )
    repository_root = root.resolve()
    output_parent = repository_root / "data" / "processed" / "synthetic_store_context"
    run_directory = output_parent / run_id
    output_parent.mkdir(parents=True, exist_ok=True)
    if run_directory.exists():
        raise FileExistsError(f"Refusing to overwrite existing run: {run_directory}")

    staging_directory = output_parent / f".stage-{run_id}-{uuid.uuid4().hex}"
    staging_directory.mkdir(parents=False, exist_ok=False)
    try:
        table = generate_store_context()
        output_path = staging_directory / _OUTPUT_FILENAME
        pq.write_table(
            table,
            output_path,
            compression="zstd",
            use_dictionary=False,
            write_statistics=True,
            row_group_size=4096,
        )
        reread = pq.read_table(output_path)
        validate_store_context(reread)
        if _logical_sha256(reread) != _logical_sha256(table):
            raise StoreContextIntegrityError("Parquet readback differs from generated context.")

        manifest = _manifest_for(
            repository_root,
            run_id,
            reread,
            output_path,
            command if command is not None else sys.argv.copy(),
        )
        manifest_path = staging_directory / "manifest.json"
        manifest_temp = staging_directory / ".manifest.json.tmp"
        manifest_temp.write_text(
            json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        os.replace(manifest_temp, manifest_path)
        if run_directory.exists():
            raise FileExistsError(f"Refusing to overwrite existing run: {run_directory}")
        os.rename(staging_directory, run_directory)
    except Exception:
        shutil.rmtree(staging_directory, ignore_errors=True)
        raise

    manifest_path = run_directory / "manifest.json"
    return {
        "run_id": run_id,
        "run_directory": run_directory,
        "manifest_sha256": _sha256_file(manifest_path),
        "manifest": json.loads(manifest_path.read_text(encoding="utf-8")),
    }


def validate_store_context_artifact(run_directory: Path) -> dict[str, Any]:
    """Verify output bytes, manifest structure, Arrow schema and logical record identity."""

    manifest_path = run_directory / "manifest.json"
    output_path = run_directory / _OUTPUT_FILENAME
    if not manifest_path.is_file() or not output_path.is_file():
        raise StoreContextIntegrityError(
            "Store context artifact is missing its manifest or Parquet file."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        manifest.get("schema_version") != SCHEMA_VERSION
        or manifest.get("generator_version") != GENERATOR_VERSION
    ):
        raise StoreContextIntegrityError("Store context artifact version is unsupported.")

    expected_metadata = {
        "schema_version": SCHEMA_VERSION,
        "generator_version": GENERATOR_VERSION,
    }
    schema_payload = {
        "fields": _schema_descriptor(),
        "metadata": expected_metadata,
    }
    expected_schema = {
        **schema_payload,
        "sha256": _sha256_bytes(_canonical_json_bytes(schema_payload)),
    }
    if manifest.get("schema") != expected_schema:
        raise StoreContextIntegrityError("Store context manifest schema identity is invalid.")

    roster_bytes = _canonical_json_bytes(list(range(STORE_MIN, STORE_MAX + 1)))
    expected_roster = {
        "kind": "approved integer range; no source-file reads",
        "count": STORE_MAX - STORE_MIN + 1,
        "sha256": _sha256_bytes(roster_bytes),
    }
    if manifest.get("input_identities", {}).get("store_roster") != expected_roster:
        raise StoreContextIntegrityError("Store context roster identity is invalid.")

    output = manifest.get("output", {})
    if (
        output.get("path") != _OUTPUT_FILENAME
        or output.get("bytes") != output_path.stat().st_size
        or output.get("sha256") != _sha256_file(output_path)
    ):
        raise StoreContextIntegrityError("Store context output bytes do not match the manifest.")
    table = pq.read_table(output_path)
    validate_store_context(table)
    if output.get("logical_sha256") != _logical_sha256(table):
        raise StoreContextIntegrityError(
            "Store context logical identity does not match the manifest."
        )
    if manifest.get("summary") != _summary(table):
        raise StoreContextIntegrityError("Store context summary does not match the artifact.")
    return manifest
