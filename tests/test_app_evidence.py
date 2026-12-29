"""Fixture checks for cutoff-bounded local EDA evidence calculations."""

from __future__ import annotations

import numpy as np
import pandas as pd

from rossmann_forecasting.app.evidence import _stl_serial_diagnostics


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
