"""Fixture-safe Seasonal Naive helper and disabled legacy final-evaluation entry point.

Real July evaluation requires the separately authorized Phase 13 provider, custody,
issuance, and chronological release workflow. This script intentionally loads no files.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import pandas as pd

from rossmann_forecasting.phase13.contracts import RecursiveHistoryInputs, RequestedForecastGrid
from rossmann_forecasting.phase13.evaluation import (
    Phase13SeasonalNaiveIssuance,
    issue_seasonal_naive_forecasts,
)

HORIZON = 14


def _run_seasonal_naive_block(
    origin: pd.Timestamp | date | str,
    target_dates: Sequence[pd.Timestamp | date | str],
    history_inputs: RecursiveHistoryInputs,
    stores: Sequence[int],
) -> Phase13SeasonalNaiveIssuance:
    """Issue a typed, complete recursive H14 Seasonal Naive forecast snapshot."""

    forecast_origin = pd.Timestamp(origin)
    if pd.isna(forecast_origin) or forecast_origin != forecast_origin.normalize():
        raise ValueError("forecast origin must be one date-only value.")
    forecast_origin = forecast_origin.normalize()
    dates = pd.to_datetime(pd.Series(list(target_dates)), errors="coerce")
    if dates.isna().any() or dates.ne(dates.dt.normalize()).any():
        raise ValueError("target dates must be date-only values.")
    normalized_dates = [pd.Timestamp(value) for value in dates.dt.normalize()]
    try:
        grid = RequestedForecastGrid(forecast_origin, tuple(stores))
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"Seasonal Naive requires an accepted origin and Store roster: {error}"
        ) from error
    expected_dates = [pd.Timestamp(value) for value in grid.dates]
    if normalized_dates != expected_dates:
        raise ValueError(
            "Seasonal Naive final-evaluation blocks require the exact ordered H14 grid."
        )
    if not isinstance(history_inputs, RecursiveHistoryInputs):
        raise ValueError(
            "history_inputs must be validated RecursiveHistoryInputs through the forecast origin."
        )

    return issue_seasonal_naive_forecasts(grid, history_inputs)


def run_final_evaluation(*_args: object, **_kwargs: object) -> None:
    """Reject legacy whole-source July evaluation before any file or data access."""

    raise RuntimeError(
        "Legacy final evaluation is disabled. Use the separately authorized Phase 13 "
        "provider and issue-before-reveal workflow; no real July run is available here."
    )


if __name__ == "__main__":
    run_final_evaluation()
