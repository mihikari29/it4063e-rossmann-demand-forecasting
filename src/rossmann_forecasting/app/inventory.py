"""Bounded request-time replay of one accepted synthetic Phase 9 scenario."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.inventory import simulation

_REFERENCE_CASE_SUFFIX = "--reference"
_POLICY_IDS = set(simulation.POLICY_IDS)


class LocalInventoryUnavailable(RuntimeError):
    """Raised when pinned synthetic inputs cannot support a simulator request."""


@dataclass(frozen=True, slots=True)
class _InventoryContext:
    verified_inputs: Mapping[str, Any]
    scenarios: Mapping[str, Mapping[str, Any]]
    parameters: Mapping[tuple[str, int], Mapping[str, Any]]
    anchors: Mapping[tuple[int, date], Mapping[str, Any]]
    schedule_by_case: Mapping[str, Mapping[int, int | None]]
    point_by_key: Mapping[tuple[int, date, int], Mapping[str, Any]]
    quantiles: pd.DataFrame
    upstream_identity: str


class LocalInventoryRecalculator:
    """Rebuild safe targets, then reveal one bounded synthetic demand path to Phase 10."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or repository_root()).resolve()
        self._context: _InventoryContext | None = None
        self._failure: str | None = None
        self._lock = threading.Lock()
        self._demand_paths: dict[tuple[str, int], list[dict[str, Any]]] = {}

    def _load(self) -> _InventoryContext:
        if self._context is not None:
            return self._context
        if self._failure is not None:
            raise LocalInventoryUnavailable(self._failure)
        with self._lock:
            if self._context is not None:
                return self._context
            if self._failure is not None:
                raise LocalInventoryUnavailable(self._failure)
            try:
                verified = simulation.verify_simulation_inputs(self.root)
                schedule_by_case, points, quantiles, _ = simulation._safe_schedule_projection(
                    verified
                )
                point_by_key: dict[tuple[int, date, int], dict[str, Any]] = {}
                for row in points.itertuples(index=False):
                    raw = None if pd.isna(row.raw_forecast) else float(row.raw_forecast)
                    opening = None if pd.isna(row.source_open) else float(row.source_open)
                    point_by_key[(int(row.Store), row.forecast_origin, int(row.horizon))] = {
                        "raw_forecast": raw,
                        "forecast_available": bool(row.forecast_available),
                        "source_open": opening,
                    }
                phase9_dir = Path(verified["phase9_dir"])
                scenarios = {
                    str(item["scenario_id"]): item
                    for item in pq.read_table(phase9_dir / "scenario_catalog.parquet").to_pylist()
                }
                parameters = {
                    (str(item["scenario_id"]), int(item["Store"])): item
                    for item in pq.read_table(phase9_dir / "store_parameters.parquet").to_pylist()
                }
                anchors = {
                    (int(item["Store"]), item["forecast_origin"]): item
                    for item in pq.read_table(phase9_dir / "origin_anchors.parquet").to_pylist()
                }
                upstream_identity = hashlib.sha256(
                    simulation._canonical_json(
                        {
                            "phase7": simulation.PHASE7_MANIFEST_SHA256,
                            "phase8": simulation.PHASE8_MANIFEST_SHA256,
                            "phase9": simulation.PHASE9_MANIFEST_SHA256,
                            "model": "global_lightgbm_gbdt_regression_l1",
                        }
                    )
                ).hexdigest()
                context = _InventoryContext(
                    verified_inputs=verified,
                    scenarios=scenarios,
                    parameters=parameters,
                    anchors=anchors,
                    schedule_by_case=schedule_by_case,
                    point_by_key=point_by_key,
                    quantiles=quantiles,
                    upstream_identity=upstream_identity,
                )
            except Exception as error:
                self._failure = "Pinned synthetic inventory inputs are unavailable or invalid."
                raise LocalInventoryUnavailable(self._failure) from error
            self._context = context
            return context

    @staticmethod
    def _scenario_id(case_id: str) -> str:
        if not isinstance(case_id, str) or not case_id.endswith(_REFERENCE_CASE_SUFFIX):
            raise ValueError("Select a supported reference scenario case.")
        return case_id[: -len(_REFERENCE_CASE_SUFFIX)]

    def recalculate(
        self,
        *,
        case_id: str,
        store_id: int,
        policy_id: str,
        supplier_lead_time: int,
        initial_stock_coverage_days: float,
        annual_holding_rate: float,
        goodwill_penalty_rate: float,
        buffer_probability: float | None,
    ) -> dict[str, Any]:
        scenario_id = self._scenario_id(case_id)
        if policy_id not in _POLICY_IDS:
            raise ValueError("The selected forecast policy is unsupported.")
        if buffer_probability not in (None, *simulation.ALLOWED_P):
            raise ValueError("Only supported Phase 8 buffer probabilities may be selected.")
        if policy_id == simulation.POLICY_IDS[0] and buffer_probability is not None:
            raise ValueError("The historical-mean policy does not use a forecast buffer.")
        if not 2 <= supplier_lead_time <= 7:
            raise ValueError("Supplier lead time must be between 2 and 7 calendar days.")
        if not 1.0 <= initial_stock_coverage_days <= 11.0:
            raise ValueError(
                "Initial stock coverage must be between 1 and 11 open-day equivalents."
            )
        if not 0.10 <= annual_holding_rate < 0.30:
            raise ValueError("Annual holding rate must be in the approved [0.10, 0.30) range.")
        if not 0.10 <= goodwill_penalty_rate < 0.75:
            raise ValueError("Shortfall penalty rate must be in the approved [0.10, 0.75) range.")

        context = self._load()
        scenario = context.scenarios.get(scenario_id)
        if scenario is None or scenario.get("mode") != "synthetic_stress":
            raise ValueError("The selected case is not a supported synthetic scenario.")

        origin = scenario["forecast_origin"]
        parameter = context.parameters.get((scenario_id, store_id))
        anchor = context.anchors.get((store_id, origin))
        if parameter is None or anchor is None:
            raise ValueError("The selected Store has no supported scenario inputs.")
        if not bool(anchor["anchor_available"]) or pd.isna(anchor["mean_open_sales_value"]):
            raise ValueError("The selected Store has no supported origin-safe Sales anchor.")
        initial_stock_value = float(anchor["mean_open_sales_value"]) * float(
            initial_stock_coverage_days
        )
        variant: dict[str, Any] = {
            "id": "interactive_recalculation",
            "SupplierLeadTime": supplier_lead_time,
            "AnnualHoldingRate": annual_holding_rate,
            "GoodwillPenaltyRate": goodwill_penalty_rate,
        }
        if buffer_probability is not None:
            variant["buffer_probability"] = buffer_probability
        target_inputs = simulation._build_case_target_inputs(
            scenario,
            variant,
            parameter,
            anchor,
            schedule_by_case=context.schedule_by_case,
            point_by_key=context.point_by_key,
            quantiles=context.quantiles,
            upstream_identity=context.upstream_identity,
        )
        for row in target_inputs:
            row["initial_stock_value"] = initial_stock_value
            row["case_id"] = f"{scenario_id}--interactive-store-{store_id}"
            if buffer_probability is None:
                row["cumulative_signed_quantile"] = 0.0
                row["quantile_available"] = True
                row["quantile_unavailable_reason"] = None

        # Freeze the safe Phase 7/8/9-derived target before reading synthetic demand.
        targets = simulation.build_policy_targets(pd.DataFrame.from_records(target_inputs))
        selected = next((row for row in targets.to_pylist() if row["policy_id"] == policy_id), None)
        if selected is None:
            raise LocalInventoryUnavailable("The selected simulator policy target is unavailable.")
        path_key = (scenario_id, store_id)
        with self._lock:
            demand_path = self._demand_paths.get(path_key)
            if demand_path is None:
                paths = simulation._read_synthetic_path(context.verified_inputs, scenario_id)
                demand_path = paths.get(store_id)
                if demand_path is not None:
                    self._demand_paths[path_key] = demand_path
        if demand_path is None:
            raise LocalInventoryUnavailable("The synthetic H14 demand path is unavailable.")
        identity = simulation._common_input_identity(selected, demand_path)
        ledger, summary = simulation.simulate_case(
            selected, demand_path, common_input_identity=identity
        )
        if not summary["episode_complete"]:
            return {
                "state": "unavailable",
                "unavailable_reason": summary.get("availability_reason") or "episode_incomplete",
                "case_id": case_id,
                "scenario_id": scenario_id,
                "family": scenario["family"],
                "store_id": store_id,
                "policy_id": policy_id,
                "protection_period_days": selected["ProtectionPeriod"],
                "target_available": selected["target_available"],
                "buffer_probability": buffer_probability,
                "buffer_mode": (
                    "zero_buffer_point_diagnostic"
                    if buffer_probability is None and policy_id == simulation.POLICY_IDS[1]
                    else "historical_residual_quantile_transported_to_synthetic_scenario"
                    if buffer_probability is not None
                    else "historical_mean_open_day_target"
                ),
                "interpretation": (
                    "The requested simulation input is unavailable under the accepted "
                    "synthetic scenario and frozen forecast profile."
                ),
            }
        protection_demand = (
            selected["forecast_protection_demand_value"]
            if policy_id == simulation.POLICY_IDS[1]
            else selected["mean_open_sales_value"] * selected["open_days_in_protection_period"]
        )
        safety_stock = (
            selected["safety_stock_value"] if policy_id == simulation.POLICY_IDS[1] else 0.0
        )
        return {
            "state": "available",
            "case_id": case_id,
            "scenario_id": scenario_id,
            "family": scenario["family"],
            "forecast_origin": origin.isoformat(),
            "store_id": store_id,
            "policy_id": policy_id,
            "supplier_lead_time_days": supplier_lead_time,
            "review_period_days": simulation.REVIEW_PERIOD,
            "protection_period_days": selected["ProtectionPeriod"],
            "initial_stock_coverage_days": float(initial_stock_coverage_days),
            "initial_stock_value": initial_stock_value,
            "annual_holding_rate": annual_holding_rate,
            "goodwill_penalty_rate": goodwill_penalty_rate,
            "procurement_cost_ratio": selected["ProcurementCostRatio"],
            "buffer_probability": buffer_probability,
            "buffer_mode": (
                "zero_buffer_point_diagnostic"
                if buffer_probability is None and policy_id == simulation.POLICY_IDS[1]
                else "historical_residual_quantile_transported_to_synthetic_scenario"
                if buffer_probability is not None
                else "historical_mean_open_day_target"
            ),
            "calibration_transport_valid": bool(selected["calibration_transport_valid"]),
            "protection_demand_value": protection_demand,
            "safety_stock_value": safety_stock,
            "standing_order_up_to_target_value": selected["target_value"],
            "initial_replenishment_value": ledger[0]["order_value"],
            "holding_cost_total": summary["holding_cost_total"],
            "shortfall_penalty_total": summary["unmet_penalty_total"],
            "total_simulated_cost_proxy": summary["SimulatedHoldingPlusShortfallCost"],
            "value_fill_rate": summary["ValueFillRate"],
            "positive_demand_stockout_rate": summary["PositiveDemandStockoutRate"],
            "completed_positive_demand_receipt_cycle_service_rate": summary[
                "CompletedPositiveDemandReceiptCycleServiceRate"
            ],
            "completed_positive_demand_receipt_cycles": summary["completed_positive_demand_cycles"],
            "zero_unmet_positive_demand_receipt_cycles": summary[
                "zero_unmet_positive_demand_cycles"
            ],
            "trajectory": [
                {
                    "date": row["Date"].isoformat(),
                    "horizon": row["horizon"],
                    "demand_value": row["demand_value"],
                    "starting_inventory_value": row["starting_inventory_value"],
                    "receipts_today_value": row["receipts_today_value"],
                    "available_stock_value": row["available_stock_value"],
                    "fulfilled_value": row["fulfilled_value"],
                    "unmet_value": row["unmet_value"],
                    "ending_inventory_value": row["ending_inventory_value"],
                    "pipeline_after_review_value": row["pipeline_after_review_value"],
                    "order_value": row["order_value"],
                    "holding_cost": row["holding_cost"],
                    "unmet_penalty": row["unmet_penalty"],
                }
                for row in ledger[1:]
            ],
            "interpretation": (
                "Synthetic retail-turnover value simulation; stock and demand are value proxies, "
                "not observed physical inventory or realized monetary savings."
            ),
            "buffer_limitation": (
                "Phase 8 residual quantiles are not calibrated to this synthetic demand process."
                if buffer_probability is not None and policy_id == simulation.POLICY_IDS[1]
                else None
            ),
        }
