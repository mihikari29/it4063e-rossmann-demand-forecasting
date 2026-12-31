"""Summarize the approved synthetic Store-context sidecar without Rossmann inputs."""

from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from rossmann_forecasting.inventory.synthetic_store_context import (
    SCHEMA_VERSION as INPUT_SCHEMA_VERSION,
)
from rossmann_forecasting.inventory.synthetic_store_context import (
    STORE_MAX,
    STORE_MIN,
    validate_store_context_artifact,
)

EXPECTED_RUN_ID = "f02-store-context-20261229-v5"
EXPECTED_LOGICAL_SHA256 = "b48098b662412b27754b7ed9755db06e166946456ea02de5333ebd312da0ce77"
OUTPUT_VERSION = "f03-a-synthetic-context-eda-v1"
OUTPUT_PARENT = Path("reports/generated/synthetic_context_eda")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _code_identity() -> dict[str, Any]:
    root = _repository_root()
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=root,
                capture_output=True,
                check=True,
                text=True,
            ).stdout.strip()
        )
    except (OSError, subprocess.CalledProcessError):
        revision = None
        dirty = None
    source_paths = (
        root / "src/rossmann_forecasting/analysis/synthetic_store_context_eda.py",
        root / "scripts/analyze_synthetic_store_context.py",
    )
    return {
        "revision": revision,
        "working_tree_dirty": dirty,
        "source_sha256": {
            str(path.relative_to(root).as_posix()): _sha256_file(path)
            for path in source_paths
            if path.is_file()
        },
        "uv_lock_sha256": _sha256_file(root / "uv.lock"),
    }


def _validated_input(input_directory: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest = validate_store_context_artifact(input_directory)
    if manifest.get("schema_version") != INPUT_SCHEMA_VERSION:
        raise ValueError("Input Store-context schema version is not the accepted v1 schema.")
    if manifest.get("run_id") != EXPECTED_RUN_ID:
        raise ValueError(f"Input artifact must be the accepted {EXPECTED_RUN_ID} run.")
    if manifest.get("output", {}).get("logical_sha256") != EXPECTED_LOGICAL_SHA256:
        raise ValueError("Input Store-context logical SHA-256 does not match the accepted v5.")

    table = pq.read_table(input_directory / manifest["output"]["path"])
    frame = table.to_pandas()
    expected_stores = list(range(STORE_MIN, STORE_MAX + 1))
    if frame["Store"].tolist() != expected_stores:
        raise ValueError("Input Store roster is not the exact approved 1-to-1,115 range.")
    return frame, manifest


def _summary_tables(frame: pd.DataFrame) -> dict[str, pd.DataFrame]:
    store_count = len(frame)
    perishable_count = int(frame["PerishableAssortmentFlag"].sum())
    distributions: list[dict[str, Any]] = []
    for field in ("WeatherSensitive", "PerishableAssortmentFlag"):
        counts = frame[field].value_counts(dropna=False).reindex([False, True], fill_value=0)
        for value, count in counts.items():
            distributions.append(
                {
                    "field": field,
                    "value": str(bool(value)),
                    "count": int(count),
                    "denominator": store_count,
                    "percent": 100.0 * int(count) / store_count,
                }
            )
    shelf_counts = frame.loc[frame["PerishableAssortmentFlag"], "ShelfLifeDays"].value_counts()
    for days in range(3, 15):
        count = int(shelf_counts.get(days, 0))
        distributions.append(
            {
                "field": "ShelfLifeDays among perishable Stores",
                "value": str(days),
                "count": count,
                "denominator": perishable_count,
                "percent": 100.0 * count / perishable_count if perishable_count else 0.0,
            }
        )

    validity = []
    field_specs = {
        "Store": lambda values: values.notna() & values.between(STORE_MIN, STORE_MAX),
        "WeatherSensitive": lambda values: values.map(lambda value: isinstance(value, bool)),
        "PerishableAssortmentFlag": lambda values: values.map(
            lambda value: isinstance(value, bool)
        ),
    }
    for field, valid_mask in field_specs.items():
        values = frame[field]
        valid = valid_mask(values)
        validity.append(
            {
                "field": field,
                "rows": store_count,
                "non_null": int(values.notna().sum()),
                "missing": int(values.isna().sum()),
                "invalid": int((~valid).sum()),
                "unique_values": int(values.nunique(dropna=True)),
            }
        )
    shelf = frame["ShelfLifeDays"]
    shelf_valid = (frame["PerishableAssortmentFlag"] & shelf.between(3, 14)) | (
        ~frame["PerishableAssortmentFlag"] & shelf.isna()
    )
    validity.append(
        {
            "field": "ShelfLifeDays (conditional rule)",
            "rows": store_count,
            "non_null": int(shelf.notna().sum()),
            "missing": int(shelf.isna().sum()),
            "invalid": int((~shelf_valid).sum()),
            "unique_values": int(shelf.nunique(dropna=True)),
        }
    )
    validity.append(
        {
            "field": "Store coverage",
            "rows": store_count,
            "non_null": int(frame["Store"].notna().sum()),
            "missing": int(frame["Store"].isna().sum()),
            "invalid": int(frame["Store"].tolist() != list(range(STORE_MIN, STORE_MAX + 1))),
            "unique_values": int(frame["Store"].nunique()),
        }
    )

    conditional = []
    for flag, group in frame.groupby("PerishableAssortmentFlag", sort=True):
        values = group["ShelfLifeDays"]
        allowed = values.between(3, 14) if flag else values.isna()
        conditional.append(
            {
                "PerishableAssortmentFlag": bool(flag),
                "stores": len(group),
                "shelf_life_non_null": int(values.notna().sum()),
                "shelf_life_missing": int(values.isna().sum()),
                "conditional_invalid": int((~allowed).sum()),
            }
        )

    cross = pd.crosstab(
        frame["WeatherSensitive"].rename("WeatherSensitive"),
        frame["PerishableAssortmentFlag"].rename("PerishableAssortmentFlag"),
        dropna=False,
    ).reindex(index=[False, True], columns=[False, True], fill_value=0)
    cross.index.name = "WeatherSensitive"
    cross.columns = pd.Index(["PerishableFalse", "PerishableTrue"], name=None)
    cross["Total"] = cross.sum(axis=1)
    cross.loc["Total"] = cross.sum(axis=0)

    return {
        "field_distribution": pd.DataFrame(distributions),
        "field_validity": pd.DataFrame(validity),
        "conditional_missingness": pd.DataFrame(conditional),
        "weather_perishability_crosstab": cross.reset_index(),
    }


def _make_figure(frame: pd.DataFrame, crosstab: pd.DataFrame, path: Path) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7.2), constrained_layout=True)
    axes = axes.ravel()
    store_count = len(frame)
    flags = ("WeatherSensitive", "PerishableAssortmentFlag")
    labels = ("Weather-sensitive", "Perishable assortment")
    colors = ("#4c78a8", "#f58518")
    for axis, field, label, color in zip(axes[:2], flags, labels, colors, strict=True):
        counts = frame[field].value_counts().reindex([False, True], fill_value=0)
        bars = axis.bar(["False", "True"], counts.to_numpy(), color=color, width=0.62)
        axis.set_title(label, loc="left", fontweight="bold")
        axis.set_ylabel("Illustrative Stores")
        axis.set_ylim(0, max(counts.max() * 1.20, 1))
        axis.grid(axis="y", alpha=0.22)
        for bar, count in zip(bars, counts.to_numpy(), strict=True):
            axis.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height(),
                f"{count:,}\n{100 * count / store_count:.1f}%",
                ha="center",
                va="bottom",
                fontsize=8,
            )

    axis = axes[2]
    days = frame.loc[frame["PerishableAssortmentFlag"], "ShelfLifeDays"].value_counts()
    shelf_counts = days.reindex(range(3, 15), fill_value=0)
    bars = axis.bar(
        [str(day) for day in shelf_counts.index], shelf_counts.to_numpy(), color="#54a24b"
    )
    axis.set_title("Shelf life among flagged Stores", loc="left", fontweight="bold")
    axis.set_xlabel("Illustrative shelf-life days")
    axis.set_ylabel("Stores")
    axis.grid(axis="y", alpha=0.22)
    axis.tick_params(axis="x", labelsize=8)
    for bar, count in zip(bars, shelf_counts.to_numpy(), strict=True):
        axis.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            str(count),
            ha="center",
            va="bottom",
            fontsize=7,
        )

    axis = axes[3]
    matrix = (
        crosstab.set_index("WeatherSensitive")[["PerishableFalse", "PerishableTrue"]]
        .reindex([False, True])
        .to_numpy()
    )
    image = axis.imshow(matrix, cmap="Blues", aspect="auto")
    axis.set_title("Flag cross-tabulation", loc="left", fontweight="bold")
    axis.set_xlabel("Perishable assortment flag")
    axis.set_ylabel("Weather-sensitive flag")
    axis.set_xticks([0, 1], labels=["False", "True"])
    axis.set_yticks([0, 1], labels=["False", "True"])
    for row in range(matrix.shape[0]):
        for column in range(matrix.shape[1]):
            count = int(matrix[row, column])
            axis.text(
                column,
                row,
                f"{count:,}\n{100 * count / store_count:.1f}%",
                ha="center",
                va="center",
                color="white" if matrix[row, column] > matrix.max() / 2 else "black",
                fontsize=9,
            )
    fig.colorbar(image, ax=axis, label="Illustrative Stores", fraction=0.046, pad=0.04)

    fig.suptitle(
        "Synthetic Store context: distributions, conditional values and cross-tab", fontsize=13
    )
    fig.text(
        0.5,
        -0.015,
        (
            "Illustrative generated attributes for 1,115 Store IDs; not observed Rossmann "
            "or product data."
        ),
        ha="center",
        fontsize=8,
    )
    fig.savefig(
        path, dpi=200, bbox_inches="tight", metadata={"Title": "Synthetic Store context EDA"}
    )
    plt.close(fig)


def _markdown_report(tables: dict[str, pd.DataFrame], input_manifest: dict[str, Any]) -> str:
    def markdown_table(frame: pd.DataFrame) -> str:
        headers = [str(column) for column in frame.columns]
        rows = [headers, ["---"] * len(headers)]
        for values in frame.itertuples(index=False, name=None):
            rows.append(
                [f"{value:.1f}" if isinstance(value, float) else str(value) for value in values]
            )
        return "\n".join("| " + " | ".join(row) + " |" for row in rows)

    field_table = markdown_table(tables["field_distribution"])
    validity_table = markdown_table(tables["field_validity"])
    conditional_table = markdown_table(tables["conditional_missingness"])
    cross_table = markdown_table(tables["weather_perishability_crosstab"])
    return "\n".join(
        [
            "# Synthetic Store-context EDA",
            "",
            (
                "This report describes the versioned F02 synthetic sidecar. Its Boolean flags "
                "and shelf-life values are illustrative generated context, not observed Rossmann "
                "Store, weather, product or inventory properties."
            ),
            "",
            (
                f"Input run: `{input_manifest['run_id']}`; "
                f"logical identity: `{input_manifest['output']['logical_sha256']}`."
            ),
            "",
            "## Field distributions",
            "",
            field_table,
            "",
            (
                "Shelf-life percentages use only Stores with `PerishableAssortmentFlag = true` "
                "as the denominator. Boolean percentages use all 1,115 Stores."
            ),
            "",
            "## Coverage and validity",
            "",
            validity_table,
            "",
            "## Conditional missingness",
            "",
            conditional_table,
            "",
            "## Weather-sensitivity by perishability",
            "",
            cross_table,
            "",
            (
                "Row margins reproduce the WeatherSensitive distribution; column margins "
                "reproduce PerishableAssortmentFlag. The four interior cells sum to 1,115 Stores."
            ),
            "",
            (
                "The fields are deterministic synthetic assumptions. These marginal distributions "
                "and cross-tabulations do not establish causal weather effects, observed "
                "perishability, product shelf life or inventory outcomes."
            ),
            "",
        ]
    )


def generate_synthetic_context_eda_artifact(
    repository_root: str | Path,
    input_directory: str | Path,
    *,
    run_id: str = OUTPUT_VERSION,
    command: list[str] | None = None,
) -> dict[str, Any]:
    """Verify the approved v5 sidecar and create immutable tables, figure and manifest."""

    if not isinstance(run_id, str) or re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", run_id) is None:
        raise ValueError("run_id must be a lowercase identifier with at most 64 characters.")
    root = Path(repository_root).resolve()
    input_path = Path(input_directory).resolve()
    frame, input_manifest = _validated_input(input_path)
    output_directory = root / OUTPUT_PARENT / run_id
    if output_directory.exists():
        raise FileExistsError(f"Output directory must be new and immutable: {output_directory}")
    output_directory.mkdir(parents=True)

    tables = _summary_tables(frame)
    output_names = {
        "field_distribution": "field_distribution.csv",
        "field_validity": "field_validity.csv",
        "conditional_missingness": "conditional_missingness.csv",
        "weather_perishability_crosstab": "weather_perishability_crosstab.csv",
    }
    for key, filename in output_names.items():
        tables[key].to_csv(output_directory / filename, index=False, lineterminator="\n")
    _make_figure(frame, tables["weather_perishability_crosstab"], output_directory / "overview.png")
    (output_directory / "report.md").write_text(
        _markdown_report(tables, input_manifest), encoding="utf-8", newline="\n"
    )

    code = _code_identity()
    output_hashes = {
        path.name: _sha256_file(path)
        for path in sorted(output_directory.iterdir())
        if path.is_file()
    }
    input_manifest_path = input_path / "manifest.json"
    input_data_path = input_path / input_manifest["output"]["path"]
    manifest = {
        "schema_version": "f03-a-synthetic-store-context-eda-v1",
        "run_id": run_id,
        "purpose": "descriptive analysis of approved synthetic Store context",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "command": command or ["python", "scripts/analyze_synthetic_store_context.py"],
        "input_artifact": {
            "run_id": input_manifest["run_id"],
            "schema_version": input_manifest["schema_version"],
            "manifest_sha256": _sha256_file(input_manifest_path),
            "parquet_sha256": _sha256_file(input_data_path),
            "logical_sha256": input_manifest["output"]["logical_sha256"],
            "schema_sha256": input_manifest["schema"]["sha256"],
            "store_count": len(frame),
            "store_min": int(frame["Store"].min()),
            "store_max": int(frame["Store"].max()),
            "seed": input_manifest["configuration"]["seed"],
        },
        "configuration": {
            "roster": "exact integer Store IDs 1 through 1,115",
            "randomness": "none; analysis reuses the immutable input sidecar",
            "expected_input_logical_sha256": EXPECTED_LOGICAL_SHA256,
        },
        "summary": {
            "store_count": len(frame),
            "weather_sensitive_true": int(frame["WeatherSensitive"].sum()),
            "weather_sensitive_false": int((~frame["WeatherSensitive"]).sum()),
            "perishable_assortment_true": int(frame["PerishableAssortmentFlag"].sum()),
            "perishable_assortment_false": int((~frame["PerishableAssortmentFlag"]).sum()),
            "shelf_life_non_null": int(frame["ShelfLifeDays"].notna().sum()),
            "flag_cross_tab_total": len(frame),
            "conditional_invalid_values": int(
                tables["field_validity"]
                .loc[
                    tables["field_validity"]["field"].eq("ShelfLifeDays (conditional rule)"),
                    "invalid",
                ]
                .iloc[0]
            ),
        },
        "output_file_sha256": output_hashes,
        "code": code,
        "environment": {
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
            "pandas_version": pd.__version__,
            "pyarrow_version": pa.__version__,
            "matplotlib_version": matplotlib.__version__,
        },
        "limitations": [
            "Fields are illustrative synthetic assumptions, not observed Rossmann attributes.",
            (
                "No causal weather effect, product-level inventory, spoilage or business outcome "
                "is inferred."
            ),
            "The analysis does not change Phase 9 artifacts or the frozen 29-predictor contract.",
        ],
    }
    manifest_path = output_directory / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return {"run_directory": output_directory, "manifest": manifest}
