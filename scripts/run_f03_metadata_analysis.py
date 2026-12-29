"""Recompute exact-key retrospective metadata comparisons from pinned Phase 7 evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.forecasting.development_scenario_report import (
    build_development_scenario_evidence,
    load_authorized_phase7_artifacts,
    reconcile_phase7_model_comparison,
)
from rossmann_forecasting.forecasting.model_selection import CANDIDATE_IDS, FORECAST_COLUMNS
from rossmann_forecasting.forecasting.scenario_evaluation import (
    build_scenario_population,
    summarize_scenario_population,
)

METADATA_FIELDS = ("Promo", "StoreType", "Assortment", "StateHoliday", "SchoolHoliday")
GROUP_FIELDS = (
    "scope",
    "validation_window",
    "forecast_origin",
    "dimension",
    "level_status",
    "level_value",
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


def _mape_table(
    population: pd.DataFrame, membership: pd.DataFrame, metric_groups: pd.DataFrame
) -> pd.DataFrame:
    keys = ["Store", "forecast_origin", "Date"]
    joined = population.merge(membership, on=keys, validate="one_to_one")
    rows: list[dict[str, Any]] = []
    groups = metric_groups.loc[:, list(GROUP_FIELDS)].drop_duplicates()
    common = joined["three_way_common_eligible"].to_numpy(dtype=bool)
    weekday = joined["Date"].dt.dayofweek.to_numpy(dtype=np.int8) + 1
    horizons = joined["horizon"].to_numpy(dtype=np.int16)
    for group in groups.to_dict(orient="records"):
        group_mask = np.ones(len(joined), dtype=bool)
        if group["scope"] == "origin":
            group_mask &= (
                joined["validation_window"].eq(group["validation_window"]).to_numpy(dtype=bool)
            )
        dimension = str(group["dimension"])
        level = group["level_value"]
        if dimension == "horizon":
            group_mask &= horizons == int(str(level)[1:])
        elif dimension == "horizon_block":
            group_mask &= (horizons <= 7) if level == "H1-H7" else (horizons >= 8)
        elif dimension == "iso_weekday":
            group_mask &= weekday == int(level)
        elif dimension in METADATA_FIELDS:
            values = joined[dimension]
            group_mask &= (
                values.isna().to_numpy(dtype=bool)
                if group["level_status"] == "missing"
                else values.astype("string").eq(str(level)).to_numpy(dtype=bool)
            )
        elif dimension != "all":
            raise ValueError(f"Unsupported F03 MAPE dimension: {dimension}.")

        selected = joined.loc[group_mask & common]
        positive = selected.loc[selected["actual_sales"].gt(0)]
        actual = positive["actual_sales"].to_numpy(dtype=np.float64)
        for candidate_id, forecast_column in FORECAST_COLUMNS.items():
            forecast = positive[forecast_column].to_numpy(dtype=np.float64)
            if len(forecast) and not np.isfinite(forecast).all():
                raise ValueError("A common-eligible forecast is nonfinite in F03 MAPE.")
            value = (
                float((np.abs(actual - forecast) / actual).mean() * 100.0)
                if len(positive)
                else None
            )
            rows.append(
                {
                    **group,
                    "candidate_id": candidate_id,
                    "common_rows": int(len(selected)),
                    "mape_rows": int(len(positive)),
                    "zero_actual_rows_excluded": int(len(selected) - len(positive)),
                    "mape_percent": value,
                    "unavailable_reason": None if value is not None else "no_positive_actual_rows",
                }
            )
    return pd.DataFrame(
        rows,
        columns=[
            *GROUP_FIELDS,
            "candidate_id",
            "common_rows",
            "mape_rows",
            "zero_actual_rows_excluded",
            "mape_percent",
            "unavailable_reason",
        ],
    )


def _markdown_report(
    *,
    result: Any,
    reconciliation: dict[str, Any],
    pooled: pd.DataFrame,
    manifest_hash: str,
) -> str:
    base = result.metrics.loc[
        result.metrics["scope"].eq("pooled") & result.metrics["dimension"].eq("all")
    ]
    observed_rows = int(
        result.support.loc[
            result.support["scope"].eq("pooled") & result.support["dimension"].eq("all"),
            "observed_target_rows",
        ].iloc[0]
    )
    common_rows = int(base["n"].iloc[0])
    reconciled_rows = reconciliation["matched_metric_rows"]

    def fmt(value: Any) -> str:
        return "—" if pd.isna(value) else f"{float(value):.4f}"

    lines = [
        "# F03-B Metadata Scenario Comparison",
        "",
        (
            "Exact-key retrospective group comparisons using accepted Phase 7 Seasonal Naive, "
            "Holt-Winters, and LightGBM forecasts."
        ),
        "",
        f"- Observed membership keys: {observed_rows:,}",
        f"- Three-way common eligible metric rows: {common_rows:,}",
        f"- Phase 7 metric-row reconciliation: {reconciled_rows:,} rows passed",
        f"- Projection manifest SHA-256: `{manifest_hash}`",
        (
            "- Interpretation: metadata are retrospective group labels; these comparisons do not "
            "establish origin-time availability or causality."
        ),
        "",
        "## Overall reconciliation",
        "",
        "| Candidate | n | MAE | RMSE | WAPE |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in base.to_dict(orient="records"):
        lines.append(
            f"| {row['candidate_id']} | {int(row['n']):,} | {float(row['mae']):.4f} | "
            f"{float(row['rmse']):.4f} | {float(row['wape']):.6f} |"
        )
    lines.extend(
        [
            "",
            "## Pooled metadata groups",
            "",
            (
                "The CSV tables contain every supported category, origin, horizon, support, "
                "forecast-availability, MAE, RMSE, WAPE, and MAPE result. Sparse or empty groups "
                "retain their support counts and unavailable metrics."
            ),
            "",
            (
                "| Field | Level | Observed rows | Open Sales labels | Common rows | Candidate | "
                "MAE | RMSE | WAPE | MAPE |"
            ),
            "|---|---|---:|---:|---:|---|---:|---:|---:|---:|",
        ]
    )
    metric = result.metrics.loc[
        result.metrics["scope"].eq("pooled") & result.metrics["dimension"].isin(METADATA_FIELDS)
    ]
    support = result.support.loc[
        result.support["scope"].eq("pooled") & result.support["dimension"].isin(METADATA_FIELDS)
    ]
    coverage = result.coverage.loc[
        result.coverage["scope"].eq("pooled") & result.coverage["dimension"].isin(METADATA_FIELDS)
    ]
    mape = pooled.loc[pooled["scope"].eq("pooled")]
    join_fields = [
        "scope",
        "validation_window",
        "forecast_origin",
        "dimension",
        "level_status",
        "level_value",
    ]
    all_rows = metric.merge(
        support[join_fields + ["observed_target_rows", "open_label_rows"]],
        on=join_fields,
        validate="many_to_one",
    )
    all_rows = all_rows.merge(
        coverage[
            join_fields + ["candidate_id", "forecast_available_rows", "forecast_unavailable_rows"]
        ],
        on=join_fields + ["candidate_id"],
        validate="one_to_one",
    )
    all_rows = all_rows.merge(
        mape,
        on=[*join_fields, "candidate_id"],
        validate="one_to_one",
    )
    for row in all_rows.sort_values(
        ["dimension", "level_status", "level_value", "candidate_id"], kind="mergesort"
    ).to_dict(orient="records"):
        lines.append(
            f"| {row['dimension']} | "
            f"{row['level_value'] if pd.notna(row['level_value']) else '(missing)'} | "
            f"{int(row['observed_target_rows']):,} | {int(row['open_label_rows']):,} | "
            f"{int(row['n']):,} | {row['candidate_id']} | {fmt(row['mae'])} | "
            f"{fmt(row['rmse'])} | {fmt(row['wape'])} | {fmt(row['mape_percent'])} |"
        )
    lines.extend(
        [
            "",
            "## LightGBM MAE comparison and availability",
            "",
            "Positive improvement means lower LightGBM MAE than the named comparator.",
            "",
            (
                "| Field | Level | Common rows | Available / observed | MAE | "
                "vs Seasonal Naive | vs Holt-Winters | MAPE |"
            ),
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    support_groups = result.support.loc[
        result.support["scope"].eq("pooled") & result.support["dimension"].isin(METADATA_FIELDS)
    ]
    light_metrics = result.metrics.loc[
        result.metrics["scope"].eq("pooled")
        & result.metrics["dimension"].isin(METADATA_FIELDS)
        & result.metrics["candidate_id"].eq(CANDIDATE_IDS[2])
    ]
    light_coverage = result.coverage.loc[
        result.coverage["scope"].eq("pooled")
        & result.coverage["dimension"].isin(METADATA_FIELDS)
        & result.coverage["candidate_id"].eq(CANDIDATE_IDS[2])
    ]
    light_comparisons = result.comparisons.loc[
        result.comparisons["scope"].eq("pooled")
        & result.comparisons["dimension"].isin(METADATA_FIELDS)
        & result.comparisons["candidate_id"].eq(CANDIDATE_IDS[2])
    ]
    light_mape = pooled.loc[
        pooled["scope"].eq("pooled") & pooled["candidate_id"].eq(CANDIDATE_IDS[2])
    ]

    def same_level(series: pd.Series, value: Any) -> pd.Series:
        return series.isna() if pd.isna(value) else series.eq(value)

    for group in support_groups.to_dict(orient="records"):
        same_group = (
            light_metrics["dimension"].eq(group["dimension"])
            & light_metrics["level_status"].eq(group["level_status"])
            & same_level(light_metrics["level_value"], group["level_value"])
        )
        metric_row = light_metrics.loc[same_group].iloc[0]
        same_coverage_group = (
            light_coverage["dimension"].eq(group["dimension"])
            & light_coverage["level_status"].eq(group["level_status"])
            & same_level(light_coverage["level_value"], group["level_value"])
        )
        coverage_row = light_coverage.loc[same_coverage_group].iloc[0]
        same_comparison_group = (
            light_comparisons["dimension"].eq(group["dimension"])
            & light_comparisons["level_status"].eq(group["level_status"])
            & same_level(light_comparisons["level_value"], group["level_value"])
        )
        comparison_rows = light_comparisons.loc[same_comparison_group]
        improvement = {
            row["reference_candidate_id"]: row["relative_mae_improvement_pct"]
            for row in comparison_rows.to_dict(orient="records")
        }
        mape_level = group["level_value"] if pd.notna(group["level_value"]) else "<missing>"
        mape_row = light_mape.loc[
            light_mape["dimension"].eq(group["dimension"])
            & light_mape["level_value"].eq(mape_level)
        ]
        mape_value = mape_row["mape_percent"].iloc[0] if not mape_row.empty else None

        def formatter(value: Any) -> str:
            return "—" if value is None or pd.isna(value) else f"{float(value):.2f}%"

        level = group["level_value"] if pd.notna(group["level_value"]) else "(missing)"
        lines.append(
            f"| {group['dimension']} | {level} | {int(metric_row['n']):,} | "
            f"{int(coverage_row['forecast_available_rows']):,} / "
            f"{int(group['observed_target_rows']):,} | {float(metric_row['mae']):.2f} | "
            f"{formatter(improvement.get(CANDIDATE_IDS[0]))} | "
            f"{formatter(improvement.get(CANDIDATE_IDS[1]))} | {formatter(mape_value)} |"
        )
    horizon_mape = pooled.loc[pooled["scope"].eq("pooled") & pooled["dimension"].eq("horizon")]
    lines.extend(
        [
            "",
            "## MAPE by forecast horizon",
            "",
            "MAPE excludes zero actual Sales. Common-row support can vary by horizon "
            "because forecast availability varies.",
            "",
            "| Horizon | Common rows | Positive Sales rows | Seasonal Naive | "
            "Holt-Winters | LightGBM |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    horizon_levels = sorted(
        horizon_mape["level_value"].dropna().unique().tolist(),
        key=lambda value: int(str(value)[1:]),
    )
    for level in horizon_levels:
        group = horizon_mape.loc[horizon_mape["level_value"].eq(level)]
        first = group.iloc[0]
        values = {
            row["candidate_id"]: row["mape_percent"] for row in group.to_dict(orient="records")
        }
        lines.append(
            f"| {level} | {int(first['common_rows']):,} | {int(first['mape_rows']):,} | "
            f"{fmt(values.get(CANDIDATE_IDS[0]))} | {fmt(values.get(CANDIDATE_IDS[1]))} | "
            f"{fmt(values.get(CANDIDATE_IDS[2]))} |"
        )
    origin_mape = pooled.loc[pooled["scope"].eq("origin") & pooled["dimension"].eq("all")]
    lines.extend(
        [
            "",
            "## MAPE by forecast origin",
            "",
            "| Validation window | Origin | Common rows | Positive Sales rows | Seasonal Naive | "
            "Holt-Winters | LightGBM |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for window in ("validation_1", "validation_2", "validation_3"):
        group = origin_mape.loc[origin_mape["validation_window"].eq(window)]
        first = group.iloc[0]
        values = {
            row["candidate_id"]: row["mape_percent"] for row in group.to_dict(orient="records")
        }
        lines.append(
            f"| {window} | {pd.Timestamp(first['forecast_origin']).date()} | "
            f"{int(first['common_rows']):,} | "
            f"{int(first['mape_rows']):,} | {fmt(values.get(CANDIDATE_IDS[0]))} | "
            f"{fmt(values.get(CANDIDATE_IDS[1]))} | {fmt(values.get(CANDIDATE_IDS[2]))} |"
        )
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            (
                "The three origins are Fridays and are not independent replications. Promo, "
                "holiday, StoreType, and Assortment differences are retrospective and may reflect "
                "Store, date, and origin mix. No subgroup changes frozen Phase 7 selection."
            ),
            "",
            "## Regeneration",
            "",
            (
                "Run `python scripts/prepare_f03_local_projections.py --run-id "
                "f03-dev-20261229` for the local projection, then `python "
                "scripts/run_f03_metadata_analysis.py --run-id f03-dev-20261229`."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def run(run_id: str, output_version: str = "final") -> Path:
    if not output_version or any(
        character not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for character in output_version
    ):
        raise ValueError(
            "output_version must contain lowercase ASCII letters, digits, hyphens, or underscores."
        )
    root = repository_root()
    projection_dir = root / "data/interim/f03_local" / run_id
    projection_manifest_path = projection_dir / "manifest.json"
    projection_manifest = json.loads(projection_manifest_path.read_text(encoding="utf-8"))
    membership_path = projection_dir / "metadata_membership.parquet"
    expected = projection_manifest["outputs"][membership_path.name]
    if _sha256(membership_path) != expected["sha256"]:
        raise ValueError(
            "F03 metadata membership hash differs from the local preparation manifest."
        )

    records, model_comparison, phase7_provenance, phase7_hashes = load_authorized_phase7_artifacts(
        root / "data"
    )
    population = build_scenario_population(records)
    membership = pd.read_parquet(membership_path)
    result = summarize_scenario_population(population, scenario_membership=membership)
    if result.enabled_scenarios != METADATA_FIELDS:
        raise ValueError(
            "The accepted scenario evaluator did not enable all five metadata dimensions."
        )
    base_report = build_development_scenario_evidence(records)
    reconciliation = reconcile_phase7_model_comparison(base_report, model_comparison)
    mape = _mape_table(population, membership, result.metrics)

    output_dir = root / "reports/generated/f03_local" / run_id / f"metadata-{output_version}"
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise FileExistsError(f"Immutable F03 metadata output directory is not empty: {output_dir}")
    csv_frames = {
        "support.csv": result.support,
        "forecast_coverage.csv": result.coverage,
        "metrics.csv": result.metrics,
        "paired_comparisons.csv": result.comparisons,
        "forecast_unavailability.csv": result.unavailability,
        "mape.csv": mape,
    }
    for filename, frame in csv_frames.items():
        frame.to_csv(
            output_dir / filename, index=False, lineterminator="\n", na_rep="", float_format="%.17g"
        )

    pooled_metrics = result.metrics.loc[
        result.metrics["scope"].eq("pooled") & result.metrics["dimension"].isin(METADATA_FIELDS)
    ]
    figure, axes = plt.subplots(3, 2, figsize=(13, 12), constrained_layout=True)
    axes_flat = axes.flat
    for axis, dimension in zip(axes_flat, [*METADATA_FIELDS, ""], strict=True):
        if not dimension:
            axis.axis("off")
            continue
        table = pooled_metrics.loc[pooled_metrics["dimension"].eq(dimension)]
        levels = list(dict.fromkeys(table["level_value"].fillna("(missing)").tolist()))
        positions = np.arange(len(levels), dtype=float)
        width = 0.24
        for index, candidate_id in enumerate(CANDIDATE_IDS):
            candidate = table.loc[table["candidate_id"].eq(candidate_id)].set_index(
                table.loc[table["candidate_id"].eq(candidate_id), "level_value"].fillna("(missing)")
            )
            values = [
                candidate.loc[level, "mae"] if level in candidate.index else np.nan
                for level in levels
            ]
            axis.barh(positions + (index - 1) * width, values, height=width, label=candidate_id)
        axis.set_yticks(positions, labels=levels)
        axis.set_title(dimension)
        axis.set_xlabel("MAE (Sales turnover value)")
        axis.grid(axis="x", alpha=0.2)
        axis.invert_yaxis()
    axes[0, 0].legend(fontsize=7, loc="lower right")
    figure.suptitle("Development forecast MAE by retrospective metadata group")
    figure.savefig(
        output_dir / "pooled_metadata_mae.png",
        dpi=180,
        metadata={"Software": "F03 metadata scenario analysis"},
    )
    plt.close(figure)

    base = result.metrics.loc[
        result.metrics["scope"].eq("pooled") & result.metrics["dimension"].eq("all")
    ]
    summary = output_dir / "scenario_report.md"
    summary.write_text(
        _markdown_report(
            result=result,
            reconciliation=reconciliation,
            pooled=mape,
            manifest_hash=_sha256(projection_manifest_path),
        ),
        encoding="utf-8",
    )
    manifest = {
        "schema_version": "f03-metadata-scenario-evidence-v1",
        "purpose": "retrospective exact-key development forecast scenario comparison",
        "run_id": run_id,
        "output_version": output_version,
        "decision_reference": "ADR-032",
        "maximum_target_date": "2015-07-03",
        "source_projection_manifest_sha256": _sha256(projection_manifest_path),
        "source_artifacts": phase7_provenance,
        "source_sha256": phase7_hashes,
        "metadata_fields": list(METADATA_FIELDS),
        "observed_membership_keys": int(len(population)),
        "three_way_common_eligible_metric_rows": int(base["n"].iloc[0]),
        "phase7_reconciliation": reconciliation,
        "outputs": {
            path.name: {"bytes": path.stat().st_size, "sha256": _sha256(path)}
            for path in output_dir.iterdir()
            if path.is_file()
        },
        "runtime": {"python": platform.python_version(), "platform": platform.platform()},
        "code": _git_identity(root),
        "limitations": [
            "Metadata groups are retrospective and not origin-availability assertions.",
            "No subgroup result changes Phase 7 selection.",
            "Three Friday origins do not establish independent replication or causal effects.",
        ],
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return output_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output-version", default="final")
    arguments = parser.parse_args()
    output = run(arguments.run_id, arguments.output_version)
    print(f"Metadata scenario evidence written: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
