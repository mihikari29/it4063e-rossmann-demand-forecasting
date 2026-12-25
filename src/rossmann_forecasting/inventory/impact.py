"""Aggregate the accepted Phase 10 summaries for course business-impact reporting."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import platform
import subprocess
import tempfile
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from rossmann_forecasting.app.artifacts import CANONICAL_RUNS, MAX_MANIFEST_BYTES
from rossmann_forecasting.app.contracts import Phase
from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.inventory.scenarios import ALLOWED_ORIGINS, DEVELOPMENT_CUTOFF
from rossmann_forecasting.inventory.simulation import (
    COMPARISON_SCHEMA,
    HORIZON_DAYS,
    POLICY_IDS,
    POLICY_SUMMARY_SCHEMA,
    POLICY_TARGET_SCHEMA,
    POLICY_VERSION,
    REFERENCE_VARIANT,
    SCHEMA_VERSION,
)

ANALYSIS_VERSION = "wp3-a-inventory-impact-v1"
ANALYSIS_FILENAME = "inventory_simulation_analysis.json"
CASE_FILENAME = "inventory_simulation_analysis_by_case.csv"
FAMILY_FILENAME = "inventory_simulation_analysis_by_family.csv"
MANIFEST_FILENAME = "inventory_simulation_analysis_manifest.json"
CASE_FIELDS = (
    "case_id",
    "scenario_id",
    "forecast_origin",
    "mode",
    "family",
    "replicate",
    "sensitivity_variant",
)
FAMILY_FIELDS = ("mode", "family", "sensitivity_variant")
PAIR_FIELDS = (*CASE_FIELDS, "Store")
TRACK_KEY = ("case_id", "Store", "policy_id")
SHARED_TARGET_FIELDS = (
    "SupplierLeadTime",
    "ReviewPeriod",
    "ProtectionPeriod",
    "buffer_probability",
    "mean_open_sales_value",
    "open_days_in_protection_period",
    "initial_stock_value",
    "ProcurementCostRatio",
    "AnnualHoldingRate",
    "GoodwillPenaltyRate",
    "model_id",
    "fit_id",
    "upstream_identity",
    "synthetic",
    "schedule_assumption",
    "calibration_transport_valid",
)
SOURCE_TOTALS = (
    "calendar_days",
    "demand_total",
    "fulfilled_total",
    "unmet_total",
    "positive_demand_days",
    "positive_demand_stockout_days",
    "ending_inventory_sum",
    "holding_cost_total",
    "unmet_penalty_total",
    "SimulatedHoldingPlusShortfallCost",
    "completed_positive_demand_cycles",
    "zero_unmet_positive_demand_cycles",
    "initial_left_censored_intervals",
    "terminal_right_censored_intervals",
    "terminal_on_hand_value",
    "terminal_on_order_value",
    "TerminalStockCostValue",
    "OutstandingProcurementCommitment",
    "late_order_count",
    "late_order_value",
)
SUMMARY_COLUMNS = (
    *PAIR_FIELDS,
    "policy_id",
    "episode_status",
    "episode_complete",
    "target_available",
    "availability_reason",
    "valid_matched_comparison",
    "historical_open_assumption_violation",
    "common_input_identity",
    *SOURCE_TOTALS,
)
TARGET_COLUMNS = (
    *PAIR_FIELDS,
    "policy_id",
    "target_available",
    "availability_reason",
    *SHARED_TARGET_FIELDS,
    "target_value",
    "forecast_protection_demand_value",
    "safety_stock_value",
)
PARQUET_INPUTS = {
    "policy_summary.parquet": (POLICY_SUMMARY_SCHEMA, SUMMARY_COLUMNS),
    "policy_targets.parquet": (POLICY_TARGET_SCHEMA, TARGET_COLUMNS),
}
TOTALS = (
    *SOURCE_TOTALS,
    "target_value",
    "initial_stock_value",
    "point_protection_value",
    "safety_stock_value",
    "track_count",
    "forecast_target_below_baseline_pairs",
)

# (metric label, additive numerator, additive denominator, unit)
PHASE10_METRIC_SPECS = (
    ("SimulatedHoldingPlusShortfallCost", "SimulatedHoldingPlusShortfallCost", None, "K"),
    ("ValueFillRate", "fulfilled_total", "demand_total", "ratio"),
    (
        "PositiveDemandStockoutRate",
        "positive_demand_stockout_days",
        "positive_demand_days",
        "ratio",
    ),
    ("AverageInventoryValue", "ending_inventory_sum", "calendar_days", "V"),
    ("UnmetTurnoverValue", "unmet_total", None, "V"),
    (
        "CompletedPositiveDemandReceiptCycleServiceRate",
        "zero_unmet_positive_demand_cycles",
        "completed_positive_demand_cycles",
        "ratio",
    ),
    ("terminal_on_hand_value", "terminal_on_hand_value", None, "V"),
    ("terminal_on_order_value", "terminal_on_order_value", None, "V"),
    ("TerminalStockCostValue", "TerminalStockCostValue", None, "K"),
    ("OutstandingProcurementCommitment", "OutstandingProcurementCommitment", None, "K"),
)
METRICS = (
    *PHASE10_METRIC_SPECS,
    ("SimulatedHoldingCost", "holding_cost_total", None, "K"),
    ("SimulatedUnmetPenalty", "unmet_penalty_total", None, "K"),
    ("DemandTurnoverValue", "demand_total", None, "V"),
    ("FulfilledTurnoverValue", "fulfilled_total", None, "V"),
    ("MeanStandingTargetValue", "target_value", "track_count", "V"),
    ("MeanInitialStockValue", "initial_stock_value", "track_count", "V"),
    ("MeanProtectionPointValue", "point_protection_value", "track_count", "V"),
    ("MeanSafetyStockValue", "safety_stock_value", "track_count", "V"),
    ("TotalOrderValue", "ordered_value", None, "V"),
    ("MeanOrderValuePerPermittedReview", "ordered_value", "calendar_days", "V"),
    ("LateOrderCount", "late_order_count", None, "count"),
    ("LateOrderValue", "late_order_value", None, "V"),
    ("InitialLeftCensoredIntervals", "initial_left_censored_intervals", None, "count"),
    ("TerminalRightCensoredIntervals", "terminal_right_censored_intervals", None, "count"),
)
PHASE10_METRICS = tuple(metric[0] for metric in PHASE10_METRIC_SPECS)
COST_METRIC = "SimulatedHoldingPlusShortfallCost"


class InventoryImpactError(ValueError):
    """The fixed complete development evidence is missing or inconsistent."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise InventoryImpactError(message)


def _same_values(actual: Any, expected: Any, name: str, *, difference_scale: Any = None) -> None:
    """Use the Phase 10 arithmetic tolerance, including matching unavailable cells."""
    left = np.asarray(actual, dtype=np.float64)
    right = np.asarray(expected, dtype=np.float64)
    both_null = np.isnan(left) & np.isnan(right)
    finite = np.isfinite(left) & np.isfinite(right)
    tolerance = 1e-9 * np.maximum(1.0, np.abs(right))
    if difference_scale is not None:
        # Subtracting two large, nearly equal totals can expose a few binary64 ULPs
        # from different valid summation orders. Both component totals are checked separately.
        scale = np.asarray(difference_scale, dtype=np.float64)
        scale = np.where(np.isfinite(scale), np.maximum(1.0, np.abs(scale)), 1.0)
        tolerance = np.maximum(tolerance, 4 * np.spacing(scale))
    close = np.abs(left - right) <= tolerance
    _require(bool(np.all(both_null | (finite & close))), f"{name} does not reconcile.")


def _trusted_path(root: Path, relative: Path) -> Path:
    path = root / relative
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise InventoryImpactError(f"Required Phase 10 evidence is missing: {relative}") from exc
    _require(
        resolved == path and resolved.is_relative_to(root) and resolved.is_file(),
        f"Unsafe Phase 10 evidence path: {relative}",
    )
    return resolved


def _verified_bytes(path: Path, sha256: str, byte_length: int) -> bytes:
    _require(path.stat().st_size == byte_length, f"Unexpected size: {path.name}")
    payload = path.read_bytes()
    _require(
        len(payload) == byte_length and hashlib.sha256(payload).hexdigest() == sha256,
        f"SHA-256 mismatch: {path.name}",
    )
    return payload


def _preflight_parquet(path: Path, schema: pa.Schema, rows: int) -> None:
    with pq.ParquetFile(path) as parquet:
        _require(parquet.schema_arrow.equals(schema), f"Unexpected schema: {path.name}")
        _require(parquet.metadata.num_rows == rows, f"Unexpected row count: {path.name}")
        column = parquet.schema.names.index("forecast_origin")
        for index in range(parquet.metadata.num_row_groups):
            stats = parquet.metadata.row_group(index).column(column).statistics
            _require(
                stats is not None
                and stats.has_min_max
                and stats.null_count == 0
                and stats.min in ALLOWED_ORIGINS
                and stats.max in ALLOWED_ORIGINS,
                f"Invalid or unavailable development-origin footer: {path.name}",
            )


def _load_evidence(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Access only the fixed Phase 10 manifest and the five required summary outputs."""
    identity = CANONICAL_RUNS[Phase.PHASE10]
    manifest_path = _trusted_path(root, identity.manifest_relative_path)
    _require(manifest_path.stat().st_size <= MAX_MANIFEST_BYTES, "Phase 10 manifest is too large.")
    manifest_bytes = _verified_bytes(
        manifest_path, identity.manifest_sha256, manifest_path.stat().st_size
    )
    manifest = json.loads(manifest_bytes)
    boundaries = manifest["boundaries"]
    _require(
        manifest["run_id"] == identity.run_id
        and manifest["status"] == "complete"
        and manifest["decision"] == "ADR-023"
        and manifest["schema_version"] == SCHEMA_VERSION
        and manifest["policy_version"] == POLICY_VERSION
        and boundaries["allowed_outcome_through"] == DEVELOPMENT_CUTOFF.isoformat()
        and all(
            boundaries[field] is False
            for field in (
                "protected_holdout_values_read_or_hashed",
                "raw_train_file_hashed",
                "model_refit",
                "phase9_regenerated",
                "uncertainty_recalibrated",
            )
        ),
        "Phase 10 manifest does not describe the approved complete development run.",
    )
    for phase, field in (
        (Phase.PHASE7, "phase7_selection_manifest_sha256"),
        (Phase.PHASE8, "phase8_manifest_sha256"),
        (Phase.PHASE9, "phase9_manifest_sha256"),
    ):
        _require(
            manifest["inputs"][field] == CANONICAL_RUNS[phase].manifest_sha256,
            f"Unexpected recorded upstream identity: {field}",
        )

    files: dict[str, Any] = {}
    inputs: dict[str, Any] = {
        identity.manifest_relative_path.as_posix(): {
            "sha256": identity.manifest_sha256,
            "byte_length": len(manifest_bytes),
        }
    }
    for name in (
        "simulation_config.json",
        "validation_summary.json",
        "comparison_summary.csv",
        "policy_summary.parquet",
        "policy_targets.parquet",
    ):
        relative = identity.manifest_relative_path.parent / name
        path = _trusted_path(root, relative)
        metadata = manifest["outputs"][name]
        _require(metadata["path"] == name, f"Unexpected manifest path: {name}")
        _require(path.stat().st_size == metadata["byte_length"], f"Unexpected size: {name}")
        if name in PARQUET_INPUTS:
            schema, columns = PARQUET_INPUTS[name]
            _preflight_parquet(path, schema, metadata["rows"])
        payload = _verified_bytes(path, metadata["sha256"], metadata["byte_length"])
        if name in PARQUET_INPUTS:
            files[name] = pq.read_table(pa.BufferReader(payload), columns=list(columns)).to_pandas()
        elif name.endswith(".csv"):
            files[name] = pd.read_csv(io.BytesIO(payload))
        else:
            files[name] = json.loads(payload)
        inputs[relative.as_posix()] = {
            key: metadata[key] for key in ("sha256", "byte_length", "rows") if key in metadata
        }
        if "rows" in metadata:
            _require(len(files[name]) == metadata["rows"], f"Unexpected decoded row count: {name}")
    return manifest, inputs, files


def _paired_tracks(
    summary: pd.DataFrame, targets: pd.DataFrame, config: Mapping[str, Any]
) -> pd.DataFrame:
    """Validate matched complete tracks and attach only target-derived reporting fields."""
    _require(set(config["policy_ids"]) == set(POLICY_IDS), "Unexpected policy identities.")
    _require(config["horizon_days"] == HORIZON_DAYS, "Unexpected episode duration.")
    for frame in (summary, targets):
        _require(not frame.duplicated(list(TRACK_KEY)).any(), "Duplicate policy track key.")
        _require(not frame[list(PAIR_FIELDS) + ["policy_id"]].isna().any().any(), "Null track key.")
        _require(set(frame["policy_id"]) == set(POLICY_IDS), "Unexpected policy in evidence.")
        _require(set(frame["forecast_origin"]).issubset(ALLOWED_ORIGINS), "Non-development origin.")
    summary = summary.sort_values(list(TRACK_KEY)).reset_index(drop=True)
    targets = targets.sort_values(list(TRACK_KEY)).reset_index(drop=True)
    identity = [*PAIR_FIELDS, "policy_id"]
    _require(
        summary[identity].equals(targets[identity]), "Targets and summaries have different keys."
    )
    _require(
        summary["episode_status"].eq("complete").all()
        and summary[["episode_complete", "target_available", "valid_matched_comparison"]]
        .eq(True)
        .fillna(False)
        .all()
        .all()
        and targets["target_available"].eq(True).fillna(False).all()
        and summary["historical_open_assumption_violation"].eq(False).fillna(False).all()
        and summary["availability_reason"].isna().all()
        and targets["availability_reason"].isna().all(),
        "The pinned complete comparison has an unavailable or invalid policy track.",
    )
    _require(
        targets["model_id"].eq("global_lightgbm_gbdt_regression_l1").all(),
        "Unexpected model lineage in Phase 10 targets.",
    )
    baseline = summary["policy_id"].eq(POLICY_IDS[0])
    forecast = ~baseline
    for frame, columns in (
        (
            summary,
            [
                *PAIR_FIELDS,
                "common_input_identity",
                "demand_total",
                "positive_demand_days",
                "calendar_days",
            ],
        ),
        (targets, [*PAIR_FIELDS, *SHARED_TARGET_FIELDS]),
    ):
        left = frame.loc[baseline, columns].reset_index(drop=True)
        right = frame.loc[forecast, columns].reset_index(drop=True)
        _require(left.equals(right), "Policies do not share the same case-store inputs.")
    case_counts = summary.loc[baseline].groupby("case_id", sort=True)["Store"].size()
    store_count = config["inputs"]["store_count"]
    _require(
        case_counts.eq(store_count).all() and summary["Store"].between(1, store_count).all(),
        "Incomplete or unexpected Store roster in a case.",
    )
    _require(
        summary["case_id"].eq(summary["scenario_id"] + "--" + summary["sensitivity_variant"]).all()
        and summary["calendar_days"].eq(HORIZON_DAYS).all(),
        "Invalid case identity or calendar-day denominator.",
    )
    values = summary.loc[:, list(SOURCE_TOTALS)].to_numpy(dtype=np.float64)
    _require(np.isfinite(values).all() and (values >= 0).all(), "Invalid complete-track totals.")
    _same_values(
        summary["demand_total"],
        summary["fulfilled_total"] + summary["unmet_total"],
        "Demand balance",
    )
    _same_values(
        summary["SimulatedHoldingPlusShortfallCost"],
        summary["holding_cost_total"] + summary["unmet_penalty_total"],
        "Holding-plus-shortfall cost",
    )
    c = targets["ProcurementCostRatio"]
    _same_values(
        summary["holding_cost_total"],
        c * targets["AnnualHoldingRate"] / 365 * summary["ending_inventory_sum"],
        "Holding cost",
    )
    _same_values(
        summary["unmet_penalty_total"],
        ((1 - c) + targets["GoodwillPenaltyRate"]) * summary["unmet_total"],
        "Shortfall penalty",
    )
    _same_values(
        summary["TerminalStockCostValue"],
        c * summary["terminal_on_hand_value"],
        "Terminal stock exposure",
    )
    _same_values(
        summary["OutstandingProcurementCommitment"],
        c * summary["terminal_on_order_value"],
        "Terminal procurement commitment",
    )
    _same_values(
        summary["late_order_value"], summary["terminal_on_order_value"], "Late-order pipeline"
    )
    _require(
        summary["positive_demand_stockout_days"].le(summary["positive_demand_days"]).all()
        and summary["zero_unmet_positive_demand_cycles"]
        .le(summary["completed_positive_demand_cycles"])
        .all(),
        "Invalid service numerator or denominator.",
    )

    _require(
        targets.loc[baseline, ["forecast_protection_demand_value", "safety_stock_value"]]
        .isna()
        .all()
        .all(),
        "Historical mean must use its own unbuffered target.",
    )
    point = targets["forecast_protection_demand_value"].where(
        forecast, targets["mean_open_sales_value"] * targets["open_days_in_protection_period"]
    )
    buffer = targets["safety_stock_value"].where(forecast, 0.0)
    for series in (point, buffer, targets["initial_stock_value"], targets["target_value"]):
        _require(
            np.isfinite(series).all() and series.ge(0).all(), "Invalid standing target values."
        )
    _same_values(targets["target_value"], point + buffer, "Standing target")
    lower = (
        targets.loc[forecast, "target_value"].to_numpy()
        < targets.loc[baseline, "target_value"].to_numpy()
    )
    summary["forecast_target_below_baseline_pairs"] = 0
    summary.loc[baseline, "forecast_target_below_baseline_pairs"] = lower.astype(int)
    summary.loc[forecast, "forecast_target_below_baseline_pairs"] = lower.astype(int)
    return summary.assign(
        target_value=targets["target_value"],
        initial_stock_value=targets["initial_stock_value"],
        point_protection_value=point,
        safety_stock_value=buffer,
        track_count=1,
    )


def _scalar(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    return value.item() if isinstance(value, np.generic) else value


def _comparison_rows(rollups: pd.DataFrame, fields: tuple[str, ...]) -> list[dict[str, Any]]:
    """Derive ratios only after pooling the additive statistics in each group."""
    result = []
    for keys, group in rollups.groupby(list(fields), sort=True, observed=True):
        by_policy = group.set_index("policy_id")
        b, f = (by_policy.loc[policy].to_dict() for policy in POLICY_IDS)
        context = {field: _scalar(value) for field, value in zip(fields, keys, strict=True)}
        for row in (b, f):
            # Initial pipeline is zero. Inventory and queue mass balance recover total order value.
            row["ordered_value"] = math.fsum(
                (
                    row["terminal_on_hand_value"],
                    -row["initial_stock_value"],
                    row["fulfilled_total"],
                    row["terminal_on_order_value"],
                )
            )
            _require(row["ordered_value"] >= 0, "Negative aggregate order value.")
        count = int(b["track_count"])
        _require(count == f["track_count"], "Policy support differs in a pooled group.")
        support = {
            "case_count": int(b["case_count"]),
            "requested_case_store_pairs": count,
            "baseline_standalone_pairs": count,
            "forecast_standalone_pairs": count,
            "matched_case_store_pairs": count,
            "forecast_target_below_baseline_pairs": int(f["forecast_target_below_baseline_pairs"]),
        }
        for metric, numerator, denominator, unit in METRICS:
            bn, fn = float(b[numerator]), float(f[numerator])
            bd = float(b[denominator]) if denominator is not None else None
            fd = float(f[denominator]) if denominator is not None else None
            null_reason = None
            if bd is None:
                bv, fv = bn, fn
            elif bd == 0 or fd == 0:
                bv = fv = None
                null_reason = "zero_denominator"
            else:
                bv, fv = bn / bd, fn / fd
            delta = fv - bv if bv is not None and fv is not None else None
            relative = None
            relative_reason = "not_applicable"
            if metric == COST_METRIC:
                relative_reason = "zero_baseline_cost" if bv == 0 else None
                relative = delta / bv if bv else None
            result.append(
                {
                    **context,
                    **support,
                    "metric": metric,
                    "unit": unit,
                    "baseline_numerator": bn,
                    "baseline_denominator": bd,
                    "forecast_numerator": fn,
                    "forecast_denominator": fd,
                    "baseline_value": bv,
                    "forecast_value": fv,
                    "forecast_minus_baseline": delta,
                    "forecast_minus_baseline_relative": relative,
                    "relative_difference_null_reason": relative_reason,
                    "null_reason": null_reason,
                }
            )
    return result


def summarize_impact(
    summary: pd.DataFrame, targets: pd.DataFrame, config: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return case and family/variant comparisons, with pooled sufficient statistics."""
    tracks = _paired_tracks(summary, targets, config)
    cases = (
        tracks.groupby([*CASE_FIELDS, "policy_id"], sort=True, observed=True)[list(TOTALS)]
        .sum()
        .reset_index()
    )
    cases["case_count"] = 1
    families = (
        cases.groupby([*FAMILY_FIELDS, "policy_id"], sort=True, observed=True)[
            [*TOTALS, "case_count"]
        ]
        .sum()
        .reset_index()
    )
    return _comparison_rows(cases, CASE_FIELDS), _comparison_rows(families, FAMILY_FIELDS)


def reconcile_case_comparisons(rows: list[dict[str, Any]], published: pd.DataFrame) -> None:
    """Independently reconcile all ten published metrics, coverage and null semantics."""
    _require(
        list(published.columns) == COMPARISON_SCHEMA.names, "Unexpected comparison CSV schema."
    )
    computed = pd.DataFrame(rows)
    computed = (
        computed.loc[computed["metric"].isin(PHASE10_METRICS)]
        .set_index(["case_id", "metric"])
        .sort_index()
    )
    published = published.set_index(["case_id", "metric"]).sort_index()
    _require(
        computed.index.is_unique
        and published.index.is_unique
        and computed.index.equals(published.index),
        "Published case/metric keys differ from recomputed keys.",
    )
    for original, recomputed in (
        ("requested_store_count", "requested_case_store_pairs"),
        ("baseline_standalone_store_count", "baseline_standalone_pairs"),
        ("forecast_standalone_store_count", "forecast_standalone_pairs"),
        ("matched_store_count", "matched_case_store_pairs"),
    ):
        _require(published[original].eq(computed[recomputed]).all(), f"{original} differs.")
    for field in (
        "baseline_numerator",
        "baseline_denominator",
        "forecast_numerator",
        "forecast_denominator",
        "baseline_value",
        "forecast_value",
        "forecast_minus_baseline_relative",
    ):
        _same_values(computed[field], published[field], field)
    _same_values(
        computed["forecast_minus_baseline"],
        published["forecast_minus_baseline"],
        "forecast_minus_baseline",
        difference_scale=published[["baseline_value", "forecast_value"]].abs().max(axis=1),
    )
    for field in ("null_reason", "relative_difference_null_reason"):
        _require(
            computed[field].fillna("").eq(published[field].fillna("")).all(), f"{field} differs."
        )


def reconcile_family_comparisons(rows: list[dict[str, Any]], validation: Mapping[str, Any]) -> None:
    computed = {(tuple(row[field] for field in FAMILY_FIELDS), row["metric"]): row for row in rows}
    _require(len(computed) == len(rows), "Duplicate family/metric key.")
    headlines = validation["headline_comparisons"]
    groups = {tuple(row[field] for field in FAMILY_FIELDS) for row in rows}
    _require(
        len(headlines) == len(groups)
        and {tuple(row[field] for field in FAMILY_FIELDS) for row in headlines} == groups,
        "Published family groups differ.",
    )
    for headline in headlines:
        group = tuple(headline[field] for field in FAMILY_FIELDS)
        cost = computed[(group, COST_METRIC)]
        _same_values(
            cost["matched_case_store_pairs"],
            headline["matched_store_tracks"],
            "Family matched pairs",
        )
        _same_values(
            cost["forecast_minus_baseline"],
            headline["forecast_minus_baseline_cost"],
            "Family cost difference",
        )
        for field, metric in (
            ("cost", COST_METRIC),
            ("demand", "DemandTurnoverValue"),
            ("fulfilled", "FulfilledTurnoverValue"),
            ("unmet", "UnmetTurnoverValue"),
            ("value_fill_rate", "ValueFillRate"),
            ("terminal_stock", "terminal_on_hand_value"),
            ("terminal_pipeline", "terminal_on_order_value"),
            ("terminal_stock_cost", "TerminalStockCostValue"),
            ("commitment", "OutstandingProcurementCommitment"),
        ):
            row = computed[(group, metric)]
            for policy in ("baseline", "forecast"):
                _same_values(
                    row[f"{policy}_value"],
                    headline[f"{policy}_{field}"],
                    f"Family {policy} {field}",
                )


def _cost_outcomes(
    case_rows: list[dict[str, Any]], family_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    costs = [row for row in case_rows if row["metric"] == COST_METRIC]
    result = []
    for family in (row for row in family_rows if row["metric"] == COST_METRIC):
        matched = [
            row for row in costs if all(row[field] == family[field] for field in FAMILY_FIELDS)
        ]
        lower = higher = ties = 0
        for row in matched:
            delta = row["forecast_minus_baseline"]
            if abs(delta) <= 1e-9 * max(1.0, abs(row["baseline_value"])):
                ties += 1
            elif delta < 0:
                lower += 1
            else:
                higher += 1
        result.append(
            {
                **{field: family[field] for field in FAMILY_FIELDS},
                "case_count": len(matched),
                "matched_case_store_pairs": family["matched_case_store_pairs"],
                "baseline_cost": family["baseline_value"],
                "forecast_cost": family["forecast_value"],
                "forecast_minus_baseline_cost": family["forecast_minus_baseline"],
                "forecast_minus_baseline_relative": family["forecast_minus_baseline_relative"],
                "forecast_lower_cost_cases": lower,
                "baseline_lower_cost_cases": higher,
                "equal_cost_cases_within_tolerance": ties,
            }
        )
    return result


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _recheck_inputs(root: Path, inputs: Mapping[str, Any]) -> None:
    for relative, metadata in inputs.items():
        path = _trusted_path(root, Path(relative))
        message = f"Input changed before report publication: {relative}"
        _require(path.stat().st_size == metadata["byte_length"], message)
        if path.name in PARQUET_INPUTS:
            schema, _ = PARQUET_INPUTS[path.name]
            _preflight_parquet(path, schema, metadata["rows"])
        _require(_sha256(path) == metadata["sha256"], message)


def _code_provenance(root: Path) -> dict[str, Any]:
    sources = (
        "scripts/run_inventory_analysis.py",
        "src/rossmann_forecasting/inventory/impact.py",
        "src/rossmann_forecasting/inventory/simulation.py",
        "src/rossmann_forecasting/inventory/scenarios.py",
        "src/rossmann_forecasting/app/artifacts.py",
    )
    revision = modified = None
    if (root / ".git").exists():
        try:
            revision = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=root, text=True
            ).strip()
            modified = bool(
                subprocess.check_output(["git", "status", "--porcelain"], cwd=root).strip()
            )
        except (OSError, subprocess.CalledProcessError):
            pass
    return {
        "git_revision": revision,
        "worktree_modified": modified,
        "source_sha256": {name: _sha256(root / name) for name in sources},
        "uv_lock_sha256": _sha256(root / "uv.lock"),
    }


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, indent=2, allow_nan=False, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def analyze_inventory_simulation(output_dir: Path | None = None) -> dict[str, Any]:
    """Verify and aggregate accepted evidence, then publish regeneratable report tables."""
    root = repository_root().resolve(strict=True)
    manifest, inputs, files = _load_evidence(root)
    config = files["simulation_config.json"]
    validation = files["validation_summary.json"]
    summary = files["policy_summary.parquet"]
    targets = files["policy_targets.parquet"]
    _require(
        config["run_id"] == validation["run_id"] == manifest["run_id"]
        and validation["status"] == "complete"
        and config["policy_version"] == POLICY_VERSION
        and config["boundaries"] == manifest["boundaries"]
        and config["allowed_origins"] == [origin.isoformat() for origin in ALLOWED_ORIGINS],
        "Inconsistent Phase 10 run identities.",
    )
    _require(
        validation["availability"]["unavailable_or_incomplete_tracks"] == 0
        and validation["availability"]["historical_open_assumption_violation_tracks"] == 0,
        "Expected a complete accepted matched run.",
    )
    cases, families = summarize_impact(summary, targets, config)
    reconcile_case_comparisons(cases, files["comparison_summary.csv"])
    reconcile_family_comparisons(families, validation)
    case_costs = [row for row in cases if row["metric"] == COST_METRIC]
    _require(
        {row["case_id"]: row["matched_case_store_pairs"] for row in case_costs}
        == validation["target_grid"]["case_store_counts"],
        "Phase 10 case grid differs.",
    )
    cost_outcomes = _cost_outcomes(cases, families)
    sensitivity = [row for row in cost_outcomes if row["sensitivity_variant"] != REFERENCE_VARIANT]
    _require(
        len(sensitivity) == len(config["sensitivity_variants"])
        and {row["sensitivity_variant"] for row in sensitivity}
        == set(config["sensitivity_variants"])
        and all(row["family"] == "synthetic_base" for row in sensitivity),
        "Unexpected one-factor sensitivity panel.",
    )
    result = {
        "schema_version": ANALYSIS_VERSION,
        "source_run_id": manifest["run_id"],
        "source_manifest_sha256": CANONICAL_RUNS[Phase.PHASE10].manifest_sha256,
        "development_cutoff_inclusive": DEVELOPMENT_CUTOFF.isoformat(),
        "policy_ids": {"baseline": POLICY_IDS[0], "forecast": POLICY_IDS[1]},
        "forecast_candidate_id": str(targets["model_id"].iloc[0]),
        "units": {
            "V": "retail-equivalent monetary turnover value",
            "K": "synthetic cost-proxy unit",
            "ratio": "fraction (0 to 1 unless a signed difference)",
        },
        "method": {
            "paired_population": "complete matched case-store tracks",
            "aggregation": "sum sufficient statistics before computing ratios",
            "cost_difference": "forecast minus baseline",
            "order_value": (
                "terminal on-hand minus initial on-hand plus fulfilled turnover "
                "plus terminal pipeline"
            ),
            "order_review_denominator": (
                "14 permitted reviews per complete track, including origin and zero orders"
            ),
            "baseline_buffer": "zero by the accepted historical-mean target rule",
            "terminal_exposure": "reported separately from holding-plus-shortfall cost",
            "reconciliation_tolerance": (
                "Phase 10 relative/absolute tolerance, with up to four component-scale "
                "binary64 ULPs for subtraction of nearly equal case metric values"
            ),
        },
        "population": {
            "cases": len(case_costs),
            "policy_tracks": len(summary),
            "matched_case_store_pairs": sum(row["matched_case_store_pairs"] for row in case_costs),
            "family_variant_groups": len(cost_outcomes),
            "origins": config["allowed_origins"],
            "horizon_days": config["horizon_days"],
            "stores_per_case": config["inputs"]["store_count"],
        },
        "source_assumptions": manifest["assumptions"],
        "reference_probability": config["reference_probability"],
        "sensitivity_variants": config["sensitivity_variants"],
        "case_comparisons": cases,
        "family_comparisons": families,
        "family_cost_outcomes": cost_outcomes,
        "validation": {
            "published_case_metrics_reconciled": len(case_costs) * len(PHASE10_METRICS),
            "published_family_groups_reconciled": len(cost_outcomes),
            "all_tracks_complete_and_matched": True,
        },
        "limitations": validation["limitations"],
    }
    _require(
        result["population"]["matched_case_store_pairs"]
        == validation["availability"]["matched_case_store_pairs"],
        "Unexpected matched population size.",
    )
    _require(
        len(summary) == len(targets) == 2 * result["population"]["matched_case_store_pairs"],
        "Unexpected policy track count.",
    )
    counts = validation["actual_counts"]
    _require(
        counts["cases"] == len(case_costs)
        and counts["policy_summary_rows"] == len(summary)
        and counts["policy_target_rows"] == len(targets)
        and counts["comparison_rows"] == len(files["comparison_summary.csv"]),
        "Phase 10 validation counts differ.",
    )

    out_dir = (root / (output_dir or Path("reports"))).resolve()
    _require(
        not out_dir.is_relative_to((root / "data").resolve()),
        "Choose a report output directory outside data/.",
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".inventory-impact-", dir=out_dir) as temporary:
        stage = Path(temporary)
        _write_json(stage / ANALYSIS_FILENAME, result)
        _require(
            json.loads((stage / ANALYSIS_FILENAME).read_text(encoding="utf-8")) == result,
            "Staged analysis JSON differs.",
        )
        for filename, rows in ((CASE_FILENAME, cases), (FAMILY_FILENAME, families)):
            pd.DataFrame(rows).to_csv(
                stage / filename,
                index=False,
                float_format="%.17g",
                lineterminator="\n",
                encoding="utf-8",
            )
            _require(
                len(pd.read_csv(stage / filename)) == len(rows),
                f"Unexpected staged rows: {filename}",
            )
        outputs = {
            name: {"sha256": _sha256(stage / name), "byte_length": (stage / name).stat().st_size}
            for name in (ANALYSIS_FILENAME, CASE_FILENAME, FAMILY_FILENAME)
        }
        outputs[CASE_FILENAME]["rows"] = len(cases)
        outputs[FAMILY_FILENAME]["rows"] = len(families)
        command = ["uv", "run", "--locked", "python", "scripts/run_inventory_analysis.py"]
        if output_dir is not None:
            command.extend(["--output-dir", str(output_dir)])
        provenance = {
            "schema_version": ANALYSIS_VERSION,
            "command": command,
            "configuration": {
                "phase10_run_id": manifest["run_id"],
                "development_cutoff_inclusive": DEVELOPMENT_CUTOFF.isoformat(),
                "policy_ids": list(POLICY_IDS),
                "reference_probability": config["reference_probability"],
                "sensitivity_variants": config["sensitivity_variants"],
            },
            "source_run": {
                "created_at_utc": manifest["created_at_utc"],
                "code_provenance": manifest["code_provenance"],
                "environment": manifest["environment"],
                "recorded_upstream_identities": manifest["inputs"],
                "boundaries": manifest["boundaries"],
                "seed": manifest["seed"],
            },
            "inputs": inputs,
            "outputs": outputs,
            "code_provenance": _code_provenance(root),
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "pandas": pd.__version__,
                "numpy": np.__version__,
                "pyarrow": pa.__version__,
            },
            "validation": result["validation"],
            "analysis_operations": {
                "simulation_rerun": False,
                "model_refit": False,
                "protected_outcome_access": False,
                "canonical_uncertainty_artifact_access": False,
            },
        }
        _write_json(stage / MANIFEST_FILENAME, provenance)
        _recheck_inputs(root, inputs)
        for name in (*outputs, MANIFEST_FILENAME):
            os.replace(stage / name, out_dir / name)
    return result
