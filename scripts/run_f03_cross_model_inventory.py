"""Compare frozen Phase 7 point forecasts in matched Phase 9 synthetic episodes."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.forecasting.development_scenario_report import (
    load_authorized_phase7_artifacts,
)
from rossmann_forecasting.forecasting.model_selection import CANDIDATE_IDS, FORECAST_COLUMNS
from rossmann_forecasting.inventory import scenarios
from rossmann_forecasting.inventory.simulation import (
    PHASE7_MANIFEST_SHA256,
    PHASE7_RUN_ID,
    PHASE8_MANIFEST_SHA256,
    PHASE8_RUN_ID,
    PHASE9_MANIFEST_SHA256,
    PHASE9_RUN_ID,
    POLICY_IDS,
    SimulationIntegrityError,
    _common_input_identity,
    _read_synthetic_path,
    build_policy_targets,
    simulate_case,
)

SUMMARY_COLUMNS = (
    "candidate_id",
    "scenario_id",
    "family",
    "forecast_origin",
    "replicate",
    "Store",
    "policy_id",
    "episode_complete",
    "target_available",
    "availability_reason",
    "demand_total",
    "fulfilled_total",
    "unmet_total",
    "positive_demand_stockout_days",
    "positive_demand_days",
    "holding_cost_total",
    "unmet_penalty_total",
    "SimulatedHoldingPlusShortfallCost",
    "completed_positive_demand_cycles",
    "zero_unmet_positive_demand_cycles",
    "initial_stock_value",
    "target_value",
    "origin_order_value",
    "common_input_identity",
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
        ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
    ).stdout
    lock_path = root / "uv.lock"
    return {
        "revision": revision,
        "working_tree_dirty": bool(status.strip()),
        "uv_lock_sha256": _sha256(lock_path) if lock_path.is_file() else None,
    }


def _verify_point_only_inputs(root: Path) -> tuple[dict[str, Any], dict[str, pd.DataFrame]]:
    """Verify exact Phase 7/9 inputs used by the zero-buffer diagnostic."""
    records, _, phase7_provenance, phase7_hashes = load_authorized_phase7_artifacts(root / "data")
    p9_dir = root / "data/processed/synthetic_inventory" / PHASE9_RUN_ID
    manifest_path = p9_dir / "manifest.json"
    if _sha256(manifest_path) != PHASE9_MANIFEST_SHA256:
        raise SimulationIntegrityError("Phase 9 manifest SHA-256 differs from its accepted pin.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_names = {
        "scenario_catalog.parquet",
        "origin_anchors.parquet",
        "store_parameters.parquet",
        "scenario_daily.parquet",
        "scenario_config.json",
        "upstream_bindings.json",
        "validation_summary.json",
    }
    if (
        manifest.get("run_id") != PHASE9_RUN_ID
        or set(manifest.get("outputs", {})) != expected_names
    ):
        raise SimulationIntegrityError("Phase 9 pinned run identity or output inventory changed.")
    input_hashes: dict[str, str] = {"phase9_manifest.json": PHASE9_MANIFEST_SHA256}
    for name, expected in manifest["outputs"].items():
        path = p9_dir / name
        if (
            not path.is_file()
            or path.stat().st_size != expected.get("byte_length")
            or _sha256(path) != expected.get("sha256")
        ):
            raise SimulationIntegrityError(f"Phase 9 artifact identity mismatch: {name}.")
        input_hashes[f"phase9/{name}"] = expected["sha256"]

    bindings = json.loads((p9_dir / "upstream_bindings.json").read_text(encoding="utf-8"))
    phase7_binding = bindings.get("phase7", {})
    phase8_binding = bindings.get("phase8", {})
    if (
        phase7_binding.get("selection_manifest_sha256") != PHASE7_MANIFEST_SHA256
        or phase7_binding.get("selection_run_id") != PHASE7_RUN_ID
        or phase8_binding.get("manifest_sha256") != PHASE8_MANIFEST_SHA256
        or phase8_binding.get("run_id") != PHASE8_RUN_ID
    ):
        raise SimulationIntegrityError("Phase 9 upstream bindings differ from Phase 7/8 pins.")
    validation = json.loads((p9_dir / "validation_summary.json").read_text(encoding="utf-8"))
    if validation.get("checks", {}).get("protected_holdout_values_read_or_hashed") is not False:
        raise SimulationIntegrityError("Phase 9 does not certify the protected-period boundary.")
    for candidate_id, frame in records.items():
        if len(frame) != 46_830 or pd.to_datetime(frame["Date"]).max() > pd.Timestamp("2015-07-03"):
            raise SimulationIntegrityError(
                f"Phase 7 development target boundary changed: {candidate_id}."
            )
    provenance = {
        "phase7": phase7_provenance,
        "phase7_hashes": phase7_hashes,
        "phase9_manifest_sha256": PHASE9_MANIFEST_SHA256,
        "phase9_run_id": PHASE9_RUN_ID,
        "phase7_selection_manifest_sha256": PHASE7_MANIFEST_SHA256,
        "phase8_manifest_sha256": PHASE8_MANIFEST_SHA256,
        "phase9_validation_summary": validation,
    }
    return {"phase9_dir": p9_dir, "input_hashes": input_hashes, "provenance": provenance}, records


def _forecast_metrics(records: dict[str, pd.DataFrame]) -> pd.DataFrame:
    keys = ["Store", "forecast_origin", "Date"]
    joined: pd.DataFrame | None = None
    for candidate_id in CANDIDATE_IDS:
        frame = records[candidate_id]
        forecast_column = FORECAST_COLUMNS[candidate_id]
        projection = frame[
            keys
            + [
                "actual_sales",
                "source_open",
                "forecast_available",
                "primary_evaluation_eligible",
                forecast_column,
            ]
        ].rename(
            columns={
                "forecast_available": f"available__{candidate_id}",
                "primary_evaluation_eligible": f"eligible__{candidate_id}",
                forecast_column: f"forecast__{candidate_id}",
            }
        )
        if joined is None:
            joined = projection
        else:
            joined = joined.merge(
                projection,
                on=keys + ["actual_sales", "source_open"],
                how="inner",
                validate="one_to_one",
            )
    assert joined is not None
    availability_columns = [f"available__{candidate}" for candidate in CANDIDATE_IDS]
    common = joined.loc[
        joined[availability_columns].all(axis=1)
        & joined["source_open"].eq(1)
        & joined["actual_sales"].notna()
        & joined[[f"eligible__{candidate}" for candidate in CANDIDATE_IDS]].all(axis=1)
    ].copy()
    if len(joined) != 46_830 or len(common) != 38_553:
        raise SimulationIntegrityError(
            f"Phase 7 exact/common populations changed: {len(joined)}/{len(common)}."
        )
    rows: list[dict[str, Any]] = []
    actual = common["actual_sales"].to_numpy(dtype=np.float64)
    for candidate_id in CANDIDATE_IDS:
        forecast = common[f"forecast__{candidate_id}"].to_numpy(dtype=np.float64)
        error = forecast - actual
        positive = actual > 0
        rows.append(
            {
                "candidate_id": candidate_id,
                "membership_rows": int(len(joined)),
                "forecast_available_rows": int(joined[f"available__{candidate_id}"].sum()),
                "forecast_availability": float(joined[f"available__{candidate_id}"].mean()),
                "common_eligible_rows": int(len(common)),
                "mape_rows": int(positive.sum()),
                "MAE": float(np.abs(error).mean()),
                "RMSE": float(np.sqrt(np.square(error).mean())),
                "MAPE_percent": float((np.abs(error[positive]) / actual[positive]).mean() * 100.0),
                "WAPE": float(np.abs(error).sum() / actual.sum()),
            }
        )
    return pd.DataFrame(rows)


def _target_inputs_for_scenario(
    scenario: dict[str, Any],
    parameters: list[dict[str, Any]],
    anchors: dict[tuple[int, date], dict[str, Any]],
    paths: dict[int, list[dict[str, Any]]],
    point_by_candidate: dict[str, dict[tuple[int, date, int], tuple[float | None, bool]]],
    upstream_identity: str,
) -> tuple[pd.DataFrame, dict[str, str]]:
    origin = scenario["forecast_origin"]
    case_to_candidate: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    for parameter in parameters:
        store = int(parameter["Store"])
        anchor = anchors[(store, origin)]
        lead = int(parameter["SupplierLeadTime"])
        review = int(parameter["ReviewPeriod"])
        protection = int(parameter["ProtectionPeriod"])
        initial_stock = parameter["InitialStockOnHandValue"]
        day_by_horizon = {int(day["horizon"]): day for day in paths[store]}
        for candidate_id in CANDIDATE_IDS:
            case_id = f"{scenario['scenario_id']}--point-only--{candidate_id}"
            case_to_candidate[case_id] = candidate_id
            for horizon in range(1, protection + 1):
                raw, available = point_by_candidate[candidate_id].get(
                    (store, origin, horizon), (None, False)
                )
                rows.append(
                    {
                        "case_id": case_id,
                        "scenario_id": str(scenario["scenario_id"]),
                        "Store": store,
                        "forecast_origin": origin,
                        "family": str(scenario["family"]),
                        "mode": "synthetic_stress",
                        "replicate": int(scenario["replicate"]),
                        "sensitivity_variant": "matched_point_only_zero_buffer",
                        "SupplierLeadTime": lead,
                        "ReviewPeriod": review,
                        "ProtectionPeriod": protection,
                        "buffer_probability": 0.95,
                        "mean_open_sales_value": anchor["mean_open_sales_value"],
                        "anchor_available": bool(anchor["anchor_available"]),
                        "initial_stock_value": initial_stock,
                        "ProcurementCostRatio": float(parameter["ProcurementCostRatio"]),
                        "AnnualHoldingRate": float(parameter["AnnualHoldingRate"]),
                        "GoodwillPenaltyRate": float(parameter["GoodwillPenaltyRate"]),
                        "horizon": horizon,
                        "schedule_open": day_by_horizon[horizon]["ScenarioOpen"],
                        "raw_point_forecast": raw,
                        "forecast_available": available,
                        "cumulative_signed_quantile": 0.0,
                        "quantile_available": True,
                        "quantile_unavailable_reason": None,
                        "fit_id": scenarios.FIT_BY_ORIGIN[origin],
                        "model_id": "global_lightgbm_gbdt_regression_l1",
                        "upstream_identity": upstream_identity,
                        "synthetic": True,
                        "schedule_assumption": "phase9_scenario_open_known_at_origin",
                    }
                )
    return pd.DataFrame.from_records(rows), case_to_candidate


def _summary_record(
    candidate_id: str, target: dict[str, Any], ledger: list[dict[str, Any]], summary: dict[str, Any]
) -> dict[str, Any]:
    origin = ledger[0] if ledger else {}
    record = {
        "candidate_id": candidate_id,
        "scenario_id": target["scenario_id"],
        "family": target["family"],
        "forecast_origin": target["forecast_origin"],
        "replicate": target["replicate"],
        "Store": target["Store"],
        "policy_id": target["policy_id"],
        "initial_stock_value": target["initial_stock_value"],
        "target_value": target["target_value"],
        "origin_order_value": origin.get("order_value"),
        "common_input_identity": summary["common_input_identity"],
    }
    record.update(
        {column: summary.get(column) for column in SUMMARY_COLUMNS if column not in record}
    )
    return record


def _write_simulation_rows(
    phase9_dir: Path,
    records: dict[str, pd.DataFrame],
    stage: Path,
    upstream_identity: str,
) -> dict[str, Any]:
    phase9_daily_path = phase9_dir / "scenario_daily.parquet"
    catalog = pq.read_table(phase9_dir / "scenario_catalog.parquet").to_pylist()
    catalog = [item for item in catalog if item["mode"] == "synthetic_stress"]
    parameters = pq.read_table(phase9_dir / "store_parameters.parquet").to_pylist()
    anchors_raw = pq.read_table(phase9_dir / "origin_anchors.parquet").to_pylist()
    parameters_by_scenario: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in parameters:
        parameters_by_scenario[item["scenario_id"]].append(item)
    anchors = {(int(item["Store"]), item["forecast_origin"]): item for item in anchors_raw}
    point_by_candidate: dict[str, dict[tuple[int, date, int], tuple[float | None, bool]]] = {}
    for candidate_id, frame in records.items():
        point_map: dict[tuple[int, date, int], tuple[float | None, bool]] = {}
        forecast_column = FORECAST_COLUMNS[candidate_id]
        for row in frame.itertuples(index=False):
            raw_value = getattr(row, forecast_column)
            raw = None if pd.isna(raw_value) else float(raw_value)
            point_map[
                (int(row.Store), pd.Timestamp(row.forecast_origin).date(), int(row.horizon))
            ] = (
                raw,
                bool(row.forecast_available) and raw is not None,
            )
        point_by_candidate[candidate_id] = point_map

    summary_path = stage / "matched_policy_summaries.csv"
    expected_pairs = len(catalog) * 1115 * len(CANDIDATE_IDS)
    expected_rows = expected_pairs * len(POLICY_IDS)
    if summary_path.is_file():
        cached = pd.read_csv(summary_path)
        if len(cached) == expected_rows and set(SUMMARY_COLUMNS).issubset(cached.columns):
            return {
                "scenario_draws": len(catalog),
                "store_candidate_pairs": expected_pairs,
                "policy_episode_rows": expected_rows,
                "summary_path": summary_path,
                "phase9_daily_sha256": _sha256(phase9_daily_path),
            }
        summary_path.unlink()
    chunk_dir = stage / "scenario_summary_chunks"
    chunk_dir.mkdir(exist_ok=True)
    total_pairs = 0
    total_rows = 0
    for index, scenario in enumerate(
        sorted(catalog, key=lambda item: item["scenario_id"]), start=1
    ):
        chunk_path = chunk_dir / f"scenario-{index:03d}.csv"
        expected_chunk_rows = 1115 * len(CANDIDATE_IDS) * len(POLICY_IDS)
        if chunk_path.is_file():
            try:
                chunk = pd.read_csv(chunk_path)
                valid_chunk = len(chunk) == expected_chunk_rows and set(SUMMARY_COLUMNS).issubset(
                    chunk.columns
                )
            except (OSError, ValueError, pd.errors.ParserError):
                valid_chunk = False
            if valid_chunk:
                total_pairs += 1115 * len(CANDIDATE_IDS)
                total_rows += len(chunk)
                if index == 1 or index % 10 == 0 or index == len(catalog):
                    print(f"Reused {index}/{len(catalog)} completed Phase 9 scenario draws.")
                continue
            chunk_path.unlink(missing_ok=True)
        scenario_parameters = sorted(
            parameters_by_scenario[scenario["scenario_id"]], key=lambda item: int(item["Store"])
        )
        if len(scenario_parameters) != 1115:
            raise SimulationIntegrityError("Phase 9 synthetic scenario Store roster changed.")
        path_map = _read_synthetic_path({"phase9_dir": phase9_dir}, scenario["scenario_id"])
        target_inputs, case_to_candidate = _target_inputs_for_scenario(
            scenario,
            scenario_parameters,
            anchors,
            path_map,
            point_by_candidate,
            upstream_identity,
        )
        target_rows = build_policy_targets(target_inputs).to_pylist()
        output_rows: list[dict[str, Any]] = []
        for target in target_rows:
            candidate_id = case_to_candidate[target["case_id"]]
            target["model_id"] = candidate_id
            demand_path = path_map[int(target["Store"])]
            identity = _common_input_identity(target, demand_path)
            ledger, summary = simulate_case(target, demand_path, common_input_identity=identity)
            output_rows.append(_summary_record(candidate_id, target, ledger, summary))
        batch = pd.DataFrame.from_records(output_rows, columns=SUMMARY_COLUMNS)
        batch.to_csv(chunk_path, index=False)
        total_pairs += len(scenario_parameters) * len(CANDIDATE_IDS)
        total_rows += len(batch)
        if index == 1 or index % 10 == 0 or index == len(catalog):
            print(f"Simulated {index}/{len(catalog)} Phase 9 synthetic scenario draws.")
    if total_pairs != expected_pairs or total_rows != expected_rows:
        raise SimulationIntegrityError(
            f"F03-C output grid changed: {total_pairs}/{total_rows}, "
            f"expected {expected_pairs}/{expected_rows}."
        )
    with summary_path.open("w", encoding="utf-8", newline="") as output:
        for index in range(1, len(catalog) + 1):
            chunk_path = chunk_dir / f"scenario-{index:03d}.csv"
            with chunk_path.open("r", encoding="utf-8", newline="") as chunk:
                header = chunk.readline()
                if index == 1:
                    output.write(header)
                for line in chunk:
                    output.write(line)
    shutil.rmtree(chunk_dir)
    return {
        "scenario_draws": len(catalog),
        "store_candidate_pairs": total_pairs,
        "policy_episode_rows": total_rows,
        "summary_path": summary_path,
        "phase9_daily_sha256": _sha256(phase9_daily_path),
    }


def _inventory_metrics(summary: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    completion = summary.assign(
        valid=summary["episode_complete"].astype(bool) & summary["target_available"].astype(bool)
    )
    pair_status = completion.pivot_table(
        index=["scenario_id", "Store", "candidate_id"],
        columns="policy_id",
        values="valid",
        aggfunc="first",
        fill_value=False,
    )
    pair_status["pair_complete"] = pair_status[list(POLICY_IDS)].all(axis=1)
    cross_model = pair_status["pair_complete"].unstack("candidate_id", fill_value=False)
    matched_index = cross_model.index[cross_model[list(CANDIDATE_IDS)].all(axis=1)]
    matched_keys = set(matched_index.tolist())
    summary["matched_complete_episode"] = [
        (scenario_id, int(store)) in matched_keys
        for scenario_id, store in zip(summary["scenario_id"], summary["Store"], strict=True)
    ]
    summary["forecast_origin"] = pd.to_datetime(summary["forecast_origin"]).dt.date.astype(str)
    matched = summary.loc[summary["matched_complete_episode"]].copy()
    if matched.empty:
        raise SimulationIntegrityError("No complete episodes are matched across all three models.")

    grouped: list[dict[str, Any]] = []
    for (family, candidate_id, policy_id), block in matched.groupby(
        ["family", "candidate_id", "policy_id"], sort=True
    ):
        demand = float(block["demand_total"].sum())
        positive_days = int(block["positive_demand_days"].sum())
        positive_cycles = int(block["completed_positive_demand_cycles"].sum())
        holding = float(block["holding_cost_total"].sum())
        shortfall = float(block["unmet_penalty_total"].sum())
        grouped.append(
            {
                "family": family,
                "candidate_id": candidate_id,
                "policy_id": policy_id,
                "matched_complete_episodes": int(len(block)),
                "demand_total": demand,
                "value_fill_rate": (
                    float(block["fulfilled_total"].sum() / demand) if demand > 0 else None
                ),
                "positive_demand_stockout_rate": (
                    float(block["positive_demand_stockout_days"].sum() / positive_days)
                    if positive_days
                    else None
                ),
                "completed_positive_demand_receipt_cycle_service_rate": (
                    float(block["zero_unmet_positive_demand_cycles"].sum() / positive_cycles)
                    if positive_cycles
                    else None
                ),
                "holding_cost_total": holding,
                "shortfall_penalty_total": shortfall,
                "simulated_holding_plus_shortfall_cost": holding + shortfall,
                "mean_target_value": float(block["target_value"].mean()),
                "mean_origin_replenishment_value": float(block["origin_order_value"].mean()),
                "positive_origin_orders": int(block["origin_order_value"].gt(0).sum()),
            }
        )
    policy_summary = pd.DataFrame(grouped)
    comparisons: list[dict[str, Any]] = []
    for (family, candidate_id), block in policy_summary.groupby(
        ["family", "candidate_id"], sort=True
    ):
        baseline = block.loc[block["policy_id"].eq(POLICY_IDS[0])]
        point = block.loc[block["policy_id"].eq(POLICY_IDS[1])]
        if len(baseline) != 1 or len(point) != 1:
            continue
        baseline_cost = float(baseline.iloc[0]["simulated_holding_plus_shortfall_cost"])
        point_cost = float(point.iloc[0]["simulated_holding_plus_shortfall_cost"])
        comparisons.append(
            {
                "family": family,
                "candidate_id": candidate_id,
                "matched_complete_episodes": int(point.iloc[0]["matched_complete_episodes"]),
                "historical_mean_cost": baseline_cost,
                "point_forecast_cost": point_cost,
                "forecast_minus_mean_cost": point_cost - baseline_cost,
                "forecast_minus_mean_cost_relative": (
                    (point_cost - baseline_cost) / baseline_cost if baseline_cost != 0 else None
                ),
                "point_value_fill_rate": point.iloc[0]["value_fill_rate"],
                "mean_value_fill_rate": baseline.iloc[0]["value_fill_rate"],
                "point_stockout_rate": point.iloc[0]["positive_demand_stockout_rate"],
                "mean_stockout_rate": baseline.iloc[0]["positive_demand_stockout_rate"],
            }
        )
    point_rows = summary.loc[summary["policy_id"].eq(POLICY_IDS[1])]
    support = point_rows.groupby(["family", "candidate_id"], as_index=False).agg(
        requested_store_episodes=("Store", "size"),
        matched_complete_episodes=("matched_complete_episode", "sum"),
    )
    support["matched_complete_episodes"] = support["matched_complete_episodes"].astype("int64")
    return policy_summary, pd.DataFrame(comparisons), support


def _plot_inventory(comparison: pd.DataFrame, output: Path) -> None:
    families = sorted(comparison["family"].unique())
    candidates = list(CANDIDATE_IDS)
    x = np.arange(len(families), dtype=np.float64)
    width = 0.22
    figure, axis = plt.subplots(figsize=(12.5, 6.2), constrained_layout=True)
    for index, candidate in enumerate(candidates):
        selected = comparison.loc[comparison["candidate_id"].eq(candidate)].set_index("family")
        values = [
            selected.loc[family, "point_forecast_cost"]
            / max(1, int(selected.loc[family, "matched_complete_episodes"]))
            for family in families
        ]
        axis.bar(x + (index - 1) * width, values, width, label=candidate.replace("_", " "))
    baseline = comparison.loc[comparison["candidate_id"].eq(CANDIDATE_IDS[0])].set_index(
        "family"
    ).reindex(families)["historical_mean_cost"] / comparison.loc[
        comparison["candidate_id"].eq(CANDIDATE_IDS[0])
    ].set_index("family").reindex(families)["matched_complete_episodes"].clip(lower=1)
    axis.plot(
        x,
        baseline.to_numpy(dtype=np.float64),
        color="#152c43",
        marker="o",
        linewidth=2.2,
        label="Historical-mean policy",
    )
    axis.set_xticks(x, [family.replace("_", " ") for family in families], rotation=25, ha="right")
    axis.set_ylabel("Simulated holding plus shortfall cost per matched Store episode")
    axis.set_title("Point-forecast inventory diagnostic under matched synthetic scenarios")
    axis.grid(axis="y", alpha=0.25)
    axis.legend(frameon=False, ncols=2)
    figure.savefig(output, dpi=180)
    plt.close(figure)


def _report(
    forecast: pd.DataFrame, comparison: pd.DataFrame, support: pd.DataFrame, figure_name: str
) -> str:
    lines = [
        "# F03-C Matched Cross-Model Inventory Diagnostic",
        "",
        (
            "All results below are synthetic Store-level monetary turnover simulations. They are "
            "not physical inventory, observed Rossmann stock, realized commercial savings, or "
            "nominal service guarantees."
        ),
        "",
        (
            "The three frozen Phase 7 point forecasts use identical Phase 9 synthetic scenario "
            "draws, planned opening schedules, initial stock, lead times, cost parameters, and "
            "Phase 10 engine rules. Each forecast target uses a zero uncertainty buffer because "
            "frozen Phase 8 uncertainty is available only for LightGBM. The historical-mean "
            "policy is paired under the same inputs."
        ),
        "",
        "## Forecast accuracy on the common development population",
        "",
        _markdown_table(forecast),
        "",
        "## Cost change by synthetic operating family",
        "",
        _markdown_table(comparison),
        "",
        f"![Matched synthetic inventory cost by forecast model]({figure_name})",
        "",
        (
            "The inventory aggregates include only episodes complete for all three model arms "
            "and both policies. This common support preserves model pairing; unavailable episodes "
            "are counted in the separate support table. Accuracy metrics use actual development "
            "labels only after the forecast records were frozen, on the exact 38,553 common "
            "eligible Open=1 rows."
        ),
        "",
        (
            "A zero-buffer target is a point-forecast diagnostic, not an independently calibrated "
            "service policy. Any apparent simulated cost improvement is conditional on the "
            "artificial demand, schedule and cost assumptions."
        ),
        "",
    ]
    return "\n".join(lines)


def _markdown_table(frame: pd.DataFrame) -> str:
    """Render small report tables without relying on optional tabulate."""
    columns = [str(column) for column in frame.columns]
    rows = [columns, ["---"] * len(columns)]
    for values in frame.itertuples(index=False, name=None):
        rendered = []
        for value in values:
            if pd.isna(value):
                text = "Unavailable"
            elif isinstance(value, (float, np.floating)):
                text = f"{float(value):.4f}"
            else:
                text = str(value)
            rendered.append(text.replace("|", "\\|"))
        rows.append(rendered)
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def run(root: Path, run_id: str) -> Path:
    if not run_id or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for char in run_id):
        raise ValueError(
            "run_id must contain lowercase ASCII letters, digits, hyphens, or underscores."
        )
    verified, records = _verify_point_only_inputs(root)
    phase9_dir = verified["phase9_dir"]
    forecast_metrics = _forecast_metrics(records)
    upstream_identity = hashlib.sha256(
        json.dumps(
            {
                "phase7_run_id": PHASE7_RUN_ID,
                "phase7_manifest_sha256": PHASE7_MANIFEST_SHA256,
                "phase8_manifest_sha256": PHASE8_MANIFEST_SHA256,
                "phase9_manifest_sha256": PHASE9_MANIFEST_SHA256,
                "candidate_ids": list(CANDIDATE_IDS),
                "inventory_engine": "Phase 10 ADR-023 build_policy_targets/simulate_case",
                "uncertainty_buffer": 0.0,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    destination = root / "reports/generated/f03c_local" / run_id
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"F03-C result already exists: {destination}")
    stage = destination.parent / f".{run_id}-staging"
    resume_path = stage / "resume.json"
    resume_identity = {
        "run_id": run_id,
        "upstream_identity": upstream_identity,
        "input_hashes": verified["input_hashes"],
        "script_sha256": _sha256(Path(__file__).resolve()),
    }
    if stage.exists():
        if (
            not resume_path.is_file()
            or json.loads(resume_path.read_text(encoding="utf-8")) != resume_identity
        ):
            raise SimulationIntegrityError(
                f"F03-C staging identity differs; inspect and remove only {stage} before retrying."
            )
    else:
        stage.mkdir()
        resume_path.write_text(
            json.dumps(resume_identity, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    simulation = _write_simulation_rows(phase9_dir, records, stage, upstream_identity)
    summary = pd.read_csv(simulation["summary_path"])
    policy_summary, comparison, support = _inventory_metrics(summary)
    forecast_path = stage / "forecast_metrics.csv"
    policy_path = stage / "inventory_metrics.csv"
    comparison_path = stage / "paired_inventory_comparisons.csv"
    support_path = stage / "episode_support.csv"
    figure_path = stage / "matched_inventory_cost.png"
    report_path = stage / "report.md"
    forecast_metrics.to_csv(forecast_path, index=False)
    policy_summary.to_csv(policy_path, index=False)
    comparison.to_csv(comparison_path, index=False)
    support.to_csv(support_path, index=False)
    _plot_inventory(comparison, figure_path)
    report_path.write_text(
        _report(forecast_metrics, comparison, support, figure_path.name), encoding="utf-8"
    )
    outputs = {}
    for path in sorted(stage.iterdir()):
        if path.is_file() and path.name not in {"manifest.json", "resume.json"}:
            outputs[path.name] = {"bytes": path.stat().st_size, "sha256": _sha256(path)}
    lock_path = root / "uv.lock"
    manifest = {
        "schema_version": "f03-c-matched-point-only-inventory-v1",
        "run_id": run_id,
        "decision_reference": "ADR-033",
        "execution_scope": "local_development_synthetic_only",
        "command": f"python scripts/run_f03_cross_model_inventory.py --run-id {run_id}",
        "phase7_candidates": list(CANDIDATE_IDS),
        "phase7_population": {"membership_rows": 46_830, "common_eligible_rows": 38_553},
        "phase9": {"run_id": PHASE9_RUN_ID, "manifest_sha256": PHASE9_MANIFEST_SHA256},
        "paired_assumptions": {
            "synthetic_scenario_draws": simulation["scenario_draws"],
            "store_candidate_pairs": simulation["store_candidate_pairs"],
            "policy_episode_rows": simulation["policy_episode_rows"],
            "same_scenario_draws_and_open_schedule": True,
            "same_initial_inventory_lead_time_and_cost_inputs": True,
            "uncertainty_buffer_value": 0.0,
            "review_period_days": 1,
            "origin_frozen_protection_period": "P = L + R",
        },
        "limitations": [
            (
                "All inventory values are synthetic retail-turnover equivalents, not physical "
                "stock or observed Rossmann inventory."
            ),
            (
                "The point-only diagnostic does not inherit Phase 8 LightGBM uncertainty or "
                "imply a nominal service guarantee."
            ),
            (
                "Only episodes complete for all three model arms and both policies contribute "
                "to paired aggregates."
            ),
            (
                "The full Phase 10 input verifier cannot run: the legacy Phase 7 "
                "paired_forecasts.parquet is missing. Phase 7 model artifacts and exact "
                "Phase 9 outputs were independently hash-verified for this zero-buffer "
                "diagnostic."
            ),
        ],
        "input_hashes": verified["input_hashes"],
        "source_hashes": {
            "script": _sha256(Path(__file__).resolve()),
            "inventory_engine": _sha256(root / "src/rossmann_forecasting/inventory/simulation.py"),
            "scenario_generator": _sha256(root / "src/rossmann_forecasting/inventory/scenarios.py"),
        },
        "code": _git_identity(root),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "uv_lock_sha256": _sha256(lock_path) if lock_path.is_file() else None,
        },
        "upstream_identity": upstream_identity,
        "outputs": outputs,
    }
    (stage / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    publish_stage = destination.parent / f".{run_id}-publish"
    if publish_stage.exists():
        shutil.rmtree(publish_stage)
    publish_stage.mkdir()
    for path in stage.iterdir():
        if path.is_file() and path.name != "resume.json":
            shutil.copy2(path, publish_stage / path.name)
    publish_stage.replace(destination)
    shutil.rmtree(stage)
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=repository_root())
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    output = run(args.root.resolve(), args.run_id)
    print(f"F03-C matched synthetic inventory diagnostic: {output}")
    print(f"Manifest SHA-256: {_sha256(output / 'manifest.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
