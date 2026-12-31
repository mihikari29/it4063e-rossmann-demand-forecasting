"""Fixture checks for cutoff-bounded local EDA evidence calculations."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from rossmann_forecasting.app.evidence import _records_with_json_nulls, _stl_serial_diagnostics
from rossmann_forecasting.app.services import json_safe


def test_stl_serial_diagnostics_returns_acf_and_residual_review_candidates() -> None:
    frame = pd.DataFrame(
        {
            "Date": pd.date_range("2015-03-01", periods=112).strftime("%Y-%m-%d"),
            "ObservedSales": np.arange(100.0, 212.0),
            "Residual": np.zeros(112),
        }
    )
    frame.loc[40, "Residual"] = 20.0

    autocorrelation, outliers = _stl_serial_diagnostics(frame)

    assert autocorrelation["method"].startswith("Pearson autocorrelation")
    assert len(autocorrelation["rows"]) == 28
    assert autocorrelation["rows"][0]["pairs"] == 111
    assert autocorrelation["rows"][-1]["pairs"] == 84
    assert np.isfinite(autocorrelation["rows"][0]["autocorrelation"])
    assert outliers["method"] == "Tukey 1.5-IQR screen on robust STL residuals"
    assert outliers["candidate_count"] == 1
    assert outliers["candidates"][0] == {
        "Date": "2015-04-10",
        "ObservedSales": 140.0,
        "Residual": 20.0,
        "Direction": "high",
    }


def test_acf_uses_positional_lag_pairs_for_nonlinear_sales() -> None:
    positions = np.arange(40, dtype="float64")
    values = positions**2 % 17 + 7 * positions % 13
    frame = pd.DataFrame(
        {
            "Date": pd.date_range("2015-01-01", periods=len(values)),
            "ObservedSales": values,
            "Residual": np.zeros(len(values)),
        }
    )

    autocorrelation, _ = _stl_serial_diagnostics(frame)

    expected_lag_one = float(np.corrcoef(values[:-1], values[1:])[0, 1])
    assert autocorrelation["rows"][0]["autocorrelation"] == pytest.approx(expected_lag_one)
    assert autocorrelation["rows"][0]["autocorrelation"] != pytest.approx(1.0)


def test_local_csv_missing_values_become_json_null_without_allowing_infinity() -> None:
    frame = pd.DataFrame({"reason": [np.nan, "valid"], "metric": [3.0, np.inf]})
    records = _records_with_json_nulls(frame)

    assert records[0]["reason"] is None
    with pytest.raises(ValueError, match="non-finite"):
        json_safe(records)
