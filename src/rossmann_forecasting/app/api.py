"""Thin, local-only HTTP adapter over the approved read-only application services."""

from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from rossmann_forecasting.app._http import error_response as _error_response
from rossmann_forecasting.app._http import http_error_handler
from rossmann_forecasting.app.contracts import (
    ArtifactErrorCode,
    ArtifactReadError,
    ArtifactSelector,
    ForecastQuery,
    HistoryQuery,
    InvalidArtifactRequestError,
    InventoryComparisonQuery,
    ModelComparisonQuery,
    UncertaintyQuery,
)
from rossmann_forecasting.app.evidence import LocalEvidenceRuntime, LocalEvidenceUnavailable
from rossmann_forecasting.app.inference import (
    SUPPORTED_ORIGIN,
    LocalInferenceRuntime,
    LocalInferenceUnavailable,
)
from rossmann_forecasting.app.inventory import LocalInventoryRecalculator, LocalInventoryUnavailable
from rossmann_forecasting.app.services import ApplicationServices, json_safe

_MAX_STORE_ID = 1115
_MAX_MODEL_COMPARISON_LIMIT = 500
_CASE_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}")
_ISO_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
_INVALID_REQUEST_MESSAGE = "The artifact request is invalid or outside the supported range."
_INFERENCE_ERROR_MESSAGE = "The on-demand inference request is outside the supported range."


class OnDemandForecastRequest(BaseModel):
    """Validated future assumptions for one June 19 recursive LightGBM path."""

    model_config = ConfigDict(extra="forbid")

    store_id: Annotated[StrictInt, Field(ge=1, le=_MAX_STORE_ID)]
    forecast_origin: date
    horizon_days: Annotated[StrictInt, Field(ge=1, le=14)]
    promo: list[Annotated[StrictInt, Field(ge=0, le=1)]] = Field(min_length=1, max_length=14)
    state_holiday: list[Literal["0", "a", "b", "c"]] = Field(min_length=1, max_length=14)
    school_holiday: list[Annotated[StrictInt, Field(ge=0, le=1)]] = Field(
        min_length=1, max_length=14
    )
    open_schedule: list[Annotated[StrictInt, Field(ge=0, le=1)] | None] = Field(
        min_length=1, max_length=14
    )

    @model_validator(mode="after")
    def validate_supported_origin_and_lengths(self) -> OnDemandForecastRequest:
        if self.forecast_origin != SUPPORTED_ORIGIN:
            raise ValueError("unsupported forecast origin")
        if any(
            len(values) != self.horizon_days
            for values in (
                self.promo,
                self.state_holiday,
                self.school_holiday,
                self.open_schedule,
            )
        ):
            raise ValueError("planning arrays must match horizon_days")
        return self

    def runtime_arguments(self) -> dict[str, Any]:
        return {
            "store_id": self.store_id,
            "forecast_origin": self.forecast_origin,
            "horizon": self.horizon_days,
            "promo": self.promo,
            "state_holiday": self.state_holiday,
            "school_holiday": self.school_holiday,
            "open_schedule": self.open_schedule,
        }


class InventoryRecalculationRequest(BaseModel):
    """Validated controls for one synthetic Phase 9 operating case."""

    model_config = ConfigDict(extra="forbid")

    case_id: Annotated[str, Field(min_length=1, max_length=128)]
    store_id: Annotated[StrictInt, Field(ge=1, le=_MAX_STORE_ID)]
    policy_id: Literal["historical_mean_standing_target", "lightgbm_buffer_standing_target"] = (
        "lightgbm_buffer_standing_target"
    )
    supplier_lead_time: Annotated[StrictInt, Field(ge=2, le=7)] = 4
    initial_stock_coverage_days: float = Field(ge=1, le=11, allow_inf_nan=False, default=5)
    annual_holding_rate: float = Field(ge=0.10, lt=0.30, allow_inf_nan=False, default=0.20)
    goodwill_penalty_rate: float = Field(ge=0.10, lt=0.75, allow_inf_nan=False, default=0.25)
    buffer_probability: Literal[0.90, 0.95, 0.98] | None = 0.95


StoreId = Annotated[int, Query(ge=1, le=_MAX_STORE_ID)]


def create_app(
    services: ApplicationServices | None = None,
    *,
    inference_runtime: LocalInferenceRuntime | None = None,
    evidence_runtime: LocalEvidenceRuntime | None = None,
    inventory_recalculator: LocalInventoryRecalculator | None = None,
) -> FastAPI:
    """Create the local analytical API, optionally using fixture-backed providers."""
    application = FastAPI(
        title="Rossmann Analytics API",
        description=(
            "Read-only development evidence and request-time recursive inference. "
            "All forecasts are monetary Sales values."
        ),
        version="1.1.0",
    )
    application_services = ApplicationServices() if services is None else services
    inference = LocalInferenceRuntime() if inference_runtime is None else inference_runtime
    evidence = LocalEvidenceRuntime() if evidence_runtime is None else evidence_runtime
    inventory_runtime = (
        LocalInventoryRecalculator() if inventory_recalculator is None else inventory_recalculator
    )

    allowed_origins = tuple(
        origin.strip()
        for origin in os.environ.get(
            "ROSSMANN_API_CORS_ORIGINS",
            "http://127.0.0.1:5173,http://localhost:5173",
        ).split(",")
        if origin.strip()
    )
    if allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=list(dict.fromkeys(allowed_origins)),
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
        )

    @application.exception_handler(ArtifactReadError)
    async def artifact_error_handler(_: Request, exc: ArtifactReadError) -> JSONResponse:
        status_code = (
            422
            if exc.code
            in {ArtifactErrorCode.INVALID_REQUEST, ArtifactErrorCode.UNSUPPORTED_SELECTOR}
            else 503
        )
        return _error_response(status_code, exc.code.value, str(exc))

    @application.exception_handler(RequestValidationError)
    async def request_validation_error_handler(
        _: Request, __: RequestValidationError
    ) -> JSONResponse:
        return _error_response(
            422, ArtifactErrorCode.INVALID_REQUEST.value, _INVALID_REQUEST_MESSAGE
        )

    @application.exception_handler(LocalInferenceUnavailable)
    async def inference_unavailable_handler(
        _: Request, __: LocalInferenceUnavailable
    ) -> JSONResponse:
        return _error_response(
            503,
            "inference_unavailable",
            "The pinned local inference bundle is unavailable or invalid.",
        )

    @application.exception_handler(LocalEvidenceUnavailable)
    async def evidence_unavailable_handler(
        _: Request, __: LocalEvidenceUnavailable
    ) -> JSONResponse:
        return _error_response(
            503,
            "local_evidence_unavailable",
            "The verified local EDA or monitoring artifact is unavailable.",
        )

    application.add_exception_handler(StarletteHTTPException, http_error_handler)

    @application.exception_handler(Exception)
    async def unexpected_error_handler(_: Request, __: Exception) -> JSONResponse:
        return _error_response(500, "internal_error", "An internal error occurred.")

    @application.get("/health")
    def health(request: Request) -> JSONResponse:
        _reject_unexpected_query(request, set(), ArtifactSelector.PHASE7_FORECASTS)
        return JSONResponse({"status": "ok", "mode": "local_read_only"})

    @application.get("/health/ready")
    def readiness(request: Request) -> JSONResponse:
        _reject_unexpected_query(request, set(), ArtifactSelector.PHASE7_FORECASTS)
        runtime_status = inference.status()
        ready = runtime_status["state"] == "available"
        return JSONResponse(
            {"status": "ready" if ready else "degraded", "inference": runtime_status},
            status_code=200 if ready else 503,
        )

    @application.get("/api/v1/inference/status")
    def inference_status(request: Request) -> JSONResponse:
        _reject_unexpected_query(request, set(), ArtifactSelector.PHASE7_FORECASTS)
        return _dto_response(inference.status())

    @application.get("/api/v1/inference/store-catalog")
    def inference_store_catalog(request: Request, store_id: StoreId | None = None) -> JSONResponse:
        allowed = set() if store_id is None else {"store_id"}
        _reject_unexpected_query(request, allowed, ArtifactSelector.HISTORICAL_SALES)
        try:
            result = inference.store_catalog(store_id)
        except ValueError:
            raise InvalidArtifactRequestError(ArtifactSelector.HISTORICAL_SALES) from None
        return _dto_response(result)

    @application.get("/api/v1/inference/history")
    def inference_history(
        request: Request,
        store_id: StoreId,
        start_date: str = Query(..., min_length=1, max_length=10),
        end_date: str = Query(..., min_length=1, max_length=10),
    ) -> JSONResponse:
        selector = ArtifactSelector.HISTORICAL_SALES
        _reject_unexpected_query(request, {"store_id", "start_date", "end_date"}, selector)
        start = _iso_date(start_date, selector)
        end = _iso_date(end_date, selector)
        if start > end:
            raise InvalidArtifactRequestError(selector)
        try:
            result = inference.sales_history(store_id, start, end)
        except ValueError:
            raise InvalidArtifactRequestError(selector) from None
        return _dto_response(result)

    @application.get("/api/v1/eda/stl")
    def eda_stl(request: Request, store_id: Annotated[int, Query(ge=1, le=3)]) -> JSONResponse:
        _reject_unexpected_query(request, {"store_id"}, ArtifactSelector.HISTORICAL_SALES)
        try:
            result = evidence.stl_components(store_id)
        except ValueError:
            raise InvalidArtifactRequestError(ArtifactSelector.HISTORICAL_SALES) from None
        return _dto_response(result)

    @application.get("/api/v1/eda/metadata-scenarios")
    def eda_metadata_scenarios(
        request: Request,
        dimension: str = Query(..., min_length=1, max_length=32),
        scope: str = Query(default="pooled", min_length=1, max_length=32),
        candidate_id: str | None = Query(default=None, max_length=128),
        validation_window: str | None = Query(default=None, max_length=32),
        horizon: Annotated[int | None, Query(ge=1, le=14)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
    ) -> JSONResponse:
        allowed = {
            "dimension",
            "scope",
            "candidate_id",
            "validation_window",
            "horizon",
            "limit",
        }
        _reject_unexpected_query(request, allowed, ArtifactSelector.PHASE7_MODEL_COMPARISON)
        try:
            result = evidence.metadata_scenarios(
                dimension=dimension,
                scope=scope,
                candidate_id=candidate_id,
                validation_window=validation_window,
                horizon=horizon,
                limit=limit,
            )
        except ValueError:
            raise InvalidArtifactRequestError(ArtifactSelector.PHASE7_MODEL_COMPARISON) from None
        return _dto_response(result)

    @application.get("/api/v1/eda/synthetic-context")
    def eda_synthetic_context(request: Request) -> JSONResponse:
        _reject_unexpected_query(request, set(), ArtifactSelector.PHASE9_SCENARIO_CATALOG)
        return _dto_response(evidence.synthetic_context())

    @application.get("/api/v1/eda/cross-model-inventory")
    def eda_cross_model_inventory(
        request: Request,
        family: str | None = Query(default=None, min_length=1, max_length=64),
    ) -> JSONResponse:
        _reject_unexpected_query(request, {"family"}, ArtifactSelector.PHASE7_MODEL_COMPARISON)
        try:
            result = evidence.cross_model_inventory(family=family)
        except ValueError:
            raise InvalidArtifactRequestError(ArtifactSelector.PHASE7_MODEL_COMPARISON) from None
        return _dto_response(result)

    @application.get("/api/v1/monitoring/replay")
    def monitoring_replay(request: Request) -> JSONResponse:
        _reject_unexpected_query(request, set(), ArtifactSelector.PHASE7_MODEL_COMPARISON)
        result = evidence.monitoring_replay()
        try:
            result["uncertainty_coverage"] = application_services.daily_interval_coverage()
        except ArtifactReadError:
            result["uncertainty_coverage"] = (
                {
                    "state": "unavailable",
                    "reason": "the pinned development interval artifact is unavailable",
                },
            )
        try:
            result["synthetic_business_kpis"] = evidence.cross_model_inventory(
                family="synthetic_base"
            )
        except LocalEvidenceUnavailable:
            result["synthetic_business_kpis"] = {
                "state": "unavailable",
                "reason": "the pinned synthetic business diagnostic is unavailable",
            }
        return _dto_response(result)

    @application.get("/api/v1/monitoring/replay/stores")
    def monitoring_store_replay(request: Request, store_id: StoreId) -> JSONResponse:
        _reject_unexpected_query(request, {"store_id"}, ArtifactSelector.PHASE7_MODEL_COMPARISON)
        return _dto_response(evidence.monitoring_store_performance(store_id))

    @application.post("/api/v1/on-demand/forecast")
    def on_demand_forecast(payload: OnDemandForecastRequest) -> JSONResponse:
        try:
            result = inference.forecast(**payload.runtime_arguments())
        except ValueError:
            return _error_response(
                422, ArtifactErrorCode.INVALID_REQUEST.value, _INFERENCE_ERROR_MESSAGE
            )
        return _dto_response(result)

    @application.post("/api/v1/on-demand/forecast/stream")
    async def on_demand_forecast_stream(
        payload: OnDemandForecastRequest,
    ) -> StreamingResponse:
        """Stream actual backend events and the completed response as newline JSON."""
        event_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def publish(event: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(event_queue.put_nowait, event)

        async def generate():
            yield json.dumps({"event": "request_validated"}, separators=(",", ":")) + "\n"

            def run_forecast() -> None:
                try:
                    result = inference.forecast(
                        **payload.runtime_arguments(), progress_callback=publish
                    )
                    publish({"event": "forecast_result", "result": result})
                    publish({"event": "stream_completed"})
                except Exception:
                    publish(
                        {
                            "event": "failed",
                            "error": {
                                "code": "inference_unavailable",
                                "message": "The on-demand forecast could not be completed.",
                            },
                        }
                    )

            worker = asyncio.create_task(asyncio.to_thread(run_forecast))
            try:
                while True:
                    event = await event_queue.get()
                    yield (
                        json.dumps(json_safe(event), allow_nan=False, separators=(",", ":")) + "\n"
                    )
                    if event.get("event") in {"stream_completed", "failed"}:
                        break
            finally:
                await worker

        return StreamingResponse(
            generate(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @application.get("/api/v1/catalog")
    def catalog(request: Request) -> JSONResponse:
        _reject_unexpected_query(request, set(), ArtifactSelector.PHASE7_FORECASTS)
        return _dto_response(application_services.catalog())

    @application.get("/api/v1/forecasts")
    def forecasts(
        request: Request,
        store_id: StoreId,
        forecast_origin: str = Query(..., min_length=1, max_length=10),
    ) -> JSONResponse:
        _reject_unexpected_query(
            request, {"store_id", "forecast_origin"}, ArtifactSelector.PHASE7_FORECASTS
        )
        query = ForecastQuery(
            store_id, _iso_date(forecast_origin, ArtifactSelector.PHASE7_FORECASTS)
        )
        return _dto_response(application_services.forecast_issuance(query))

    @application.get("/api/v1/uncertainty")
    def uncertainty(
        request: Request,
        store_id: StoreId,
        forecast_origin: str = Query(..., min_length=1, max_length=10),
        fit_id: str = Query(..., min_length=1, max_length=1),
    ) -> JSONResponse:
        _reject_unexpected_query(
            request,
            {"store_id", "forecast_origin", "fit_id"},
            ArtifactSelector.PHASE8_DAILY_INTERVALS,
        )
        query = UncertaintyQuery(
            store_id,
            _iso_date(forecast_origin, ArtifactSelector.PHASE8_DAILY_INTERVALS),
            fit_id,
        )
        return _dto_response(application_services.forecast_uncertainty(query))

    @application.get("/api/v1/model-comparison")
    def model_comparison(
        request: Request,
        candidate_id: str | None = Query(default=None, max_length=128),
        population: str | None = Query(default=None, max_length=128),
        scope: str | None = Query(default=None, max_length=128),
        validation_window: str | None = Query(default=None, max_length=128),
        horizon: Annotated[int | None, Query(ge=1, le=14)] = None,
        store_id: StoreId | None = None,
        metric: str | None = Query(default=None, max_length=128),
        limit: Annotated[int, Query(ge=1, le=_MAX_MODEL_COMPARISON_LIMIT)] = 200,
    ) -> JSONResponse:
        _reject_unexpected_query(
            request,
            {
                "candidate_id",
                "population",
                "scope",
                "validation_window",
                "horizon",
                "store_id",
                "metric",
                "limit",
            },
            ArtifactSelector.PHASE7_MODEL_COMPARISON,
        )
        query = ModelComparisonQuery(
            candidate_id=candidate_id,
            population=population,
            scope=scope,
            validation_window=validation_window,
            horizon=horizon,
            store_id=store_id,
            metric=metric,
            limit=limit,
        )
        return _dto_response(application_services.model_comparison(query))

    @application.get("/api/v1/inventory")
    def inventory(
        request: Request,
        case_id: str = Query(..., min_length=1, max_length=128),
        store_id: StoreId | None = None,
    ) -> JSONResponse:
        _reject_unexpected_query(
            request,
            {"case_id", "store_id"},
            ArtifactSelector.PHASE10_COMPARISON,
        )
        if _CASE_ID_PATTERN.fullmatch(case_id) is None:
            raise InvalidArtifactRequestError(ArtifactSelector.PHASE10_COMPARISON)
        query = InventoryComparisonQuery(case_id, store_id)
        return _dto_response(application_services.inventory_comparison(query))

    @application.post("/api/v1/inventory/recalculate")
    def recalculate_inventory(payload: InventoryRecalculationRequest) -> JSONResponse:
        try:
            result = inventory_runtime.recalculate(
                case_id=payload.case_id,
                store_id=payload.store_id,
                policy_id=payload.policy_id,
                supplier_lead_time=payload.supplier_lead_time,
                initial_stock_coverage_days=payload.initial_stock_coverage_days,
                annual_holding_rate=payload.annual_holding_rate,
                goodwill_penalty_rate=payload.goodwill_penalty_rate,
                buffer_probability=payload.buffer_probability,
            )
        except LocalInventoryUnavailable:
            return _error_response(
                503,
                "inventory_unavailable",
                "Pinned synthetic inventory inputs are unavailable or invalid.",
            )
        except ValueError:
            return _error_response(
                422,
                ArtifactErrorCode.INVALID_REQUEST.value,
                "The requested synthetic inventory assumptions are unsupported.",
            )
        return _dto_response(result)

    @application.get("/api/v1/history")
    def history(
        request: Request,
        store_id: StoreId,
        start_date: str = Query(..., min_length=1, max_length=10),
        end_date: str = Query(..., min_length=1, max_length=10),
    ) -> JSONResponse:
        selector = ArtifactSelector.HISTORICAL_SALES
        _reject_unexpected_query(request, {"store_id", "start_date", "end_date"}, selector)
        query = HistoryQuery(
            store_id,
            _iso_date(start_date, selector),
            _iso_date(end_date, selector),
        )
        return _dto_response(application_services.sales_history(query))

    return application


def _reject_unexpected_query(
    request: Request, allowed: set[str], selector: ArtifactSelector
) -> None:
    """Fail closed on unknown or repeated query keys before calling application services."""
    if any(
        name not in allowed or len(request.query_params.getlist(name)) != 1
        for name in request.query_params
    ):
        raise InvalidArtifactRequestError(selector)


def _iso_date(value: str, selector: ArtifactSelector) -> date:
    if _ISO_DATE_PATTERN.fullmatch(value) is None:
        raise InvalidArtifactRequestError(selector)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise InvalidArtifactRequestError(selector) from None


def _dto_response(value: Any) -> JSONResponse:
    return JSONResponse(content=json_safe(value))


app = create_app()
