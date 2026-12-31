"""Vercel entrypoint for the independent synthetic demonstration API."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator, Iterator
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "src"
if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))

from rossmann_forecasting.app.public_demo import (  # noqa: E402
    PublicDemoProfileError,
    PublicDemoRuntime,
    recalculate_inventory,
)

EXPECTED_MANIFEST_SHA256 = "__PROFILE_MANIFEST_SHA256__"
runtime = PublicDemoRuntime.open(ROOT / "bundle", expected_manifest_sha256=EXPECTED_MANIFEST_SHA256)
app = FastAPI(
    title="Independent Synthetic Forecasting Demonstration API",
    version="1.0.0",
    description=(
        "A trained LightGBM model and generated retail-like panel for interface demonstration. "
        "This service contains no Rossmann data or Rossmann-derived outputs."
    ),
)
configured_origins = [
    item.strip() for item in os.getenv("ROSSMANN_API_CORS_ORIGINS", "").split(",") if item.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=configured_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


class ForecastRequest(BaseModel):
    store_id: int
    horizon_days: int = Field(ge=1, le=14)
    promo_plan: list[int] = Field(min_length=1, max_length=14)
    open_schedule: list[int | None] = Field(min_length=1, max_length=14)


class InventoryRequest(BaseModel):
    forecast_values: list[float] = Field(min_length=1, max_length=14)
    lead_time_days: int = Field(ge=0, le=14)
    review_period_days: int = Field(ge=1, le=14)
    initial_inventory_value: float = Field(ge=0)
    safety_buffer_pct: float = Field(ge=0, le=100)


async def _ndjson(events: Iterator[dict[str, Any]]) -> AsyncIterator[bytes]:
    for event in events:
        yield json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        if event.get("event") == "horizon_completed":
            # Give the client a render interval between real, completed inference horizons.
            await asyncio.sleep(0.075)


def _prepend(
    first: dict[str, Any], remaining: Iterator[dict[str, Any]]
) -> Iterator[dict[str, Any]]:
    yield first
    yield from remaining


def _profile_error(error: PublicDemoProfileError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(error))


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": "independent-synthetic-demo-api",
        "profile_id": runtime.catalog()["profile_id"],
        "openapi": "/openapi.json",
    }


@app.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "live"}


@app.get("/health/ready")
def health_ready() -> dict[str, Any]:
    catalog = runtime.catalog()
    return {
        "status": "ready",
        "profile_id": catalog["profile_id"],
        "model_id": catalog["model"]["model_id"],
        "model_trees": catalog["model"]["num_trees"],
        "rossmann_data_included": False,
    }


@app.get("/api/v1/catalog")
def catalog() -> dict[str, Any]:
    return runtime.catalog()


@app.get("/api/v1/history")
def history(
    store_id: int,
    start_date: Annotated[date, Query()],
    end_date: Annotated[date, Query()],
) -> dict[str, Any]:
    try:
        rows = runtime.history(store_id, start_date, end_date)
    except PublicDemoProfileError as error:
        raise _profile_error(error) from error
    return {"store_id": store_id, "rows": rows, "evidence_kind": "generated_synthetic_history"}


@app.get("/api/v1/eda")
def eda(store_id: int) -> dict[str, Any]:
    try:
        return runtime.eda(store_id)
    except PublicDemoProfileError as error:
        raise _profile_error(error) from error


@app.get("/api/v1/model-comparison")
def model_comparison() -> dict[str, Any]:
    return runtime.comparison()


@app.get("/api/v1/monitoring/replay")
def monitoring_replay() -> dict[str, Any]:
    return runtime.monitoring()


@app.post("/api/v1/on-demand/forecast/stream")
def forecast_stream(request: ForecastRequest) -> StreamingResponse:
    try:
        events = runtime.forecast_events(
            store_id=request.store_id,
            horizon=request.horizon_days,
            promo_plan=request.promo_plan,
            open_schedule=request.open_schedule,
        )
        # Validate the request before returning a streaming response so invalid requests keep
        # normal HTTP error semantics instead of becoming partial streams.
        first = next(events)
        remainder = _prepend(first, events)
    except PublicDemoProfileError as error:
        raise _profile_error(error) from error
    return StreamingResponse(_ndjson(remainder), media_type="application/x-ndjson")


@app.post("/api/v1/inventory/recalculate")
def inventory_recalculate(request: InventoryRequest) -> dict[str, Any]:
    try:
        return recalculate_inventory(
            forecast_values=request.forecast_values,
            lead_time_days=request.lead_time_days,
            review_period_days=request.review_period_days,
            initial_inventory_value=request.initial_inventory_value,
            safety_buffer_pct=request.safety_buffer_pct,
        )
    except PublicDemoProfileError as error:
        raise _profile_error(error) from error
