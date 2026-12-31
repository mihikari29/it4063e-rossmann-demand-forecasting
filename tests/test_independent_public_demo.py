from __future__ import annotations

import hashlib
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
import pytest

from rossmann_forecasting.app.public_demo import (
    FEATURE_NAMES,
    MODEL_FILENAME,
    PublicDemoRuntime,
    _training_table,
    build_public_demo_profile,
    generate_synthetic_panel,
    recalculate_inventory,
)


def test_generated_panel_is_deterministic_and_contains_no_source_fields() -> None:
    first = generate_synthetic_panel()
    second = generate_synthetic_panel()

    pd.testing.assert_frame_equal(first, second)
    assert len(first) > 8_000
    assert set(first.columns) == {
        "store_id",
        "date",
        "turnover_value",
        "synthetic_open",
        "synthetic_promo",
    }


def test_profile_trains_and_streams_recursive_synthetic_inference(tmp_path: Path) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    profile_dir = tmp_path / "profile"
    built = build_public_demo_profile(profile_dir, repository_root=repository_root)
    manifest_path = profile_dir / "synthetic_profile_manifest.json"
    expected_manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    runtime = PublicDemoRuntime.open(profile_dir, expected_manifest_sha256=expected_manifest_hash)
    native_model = lgb.Booster(model_file=str(profile_dir / MODEL_FILENAME))
    features, _ = _training_table(generate_synthetic_panel())
    expected = native_model.predict(features.iloc[:256], num_threads=1)
    portable = np.asarray(
        [
            runtime.model.predict(dict(zip(FEATURE_NAMES, row, strict=True)))
            for row in features.iloc[:256].to_numpy()
        ]
    )
    np.testing.assert_allclose(portable, expected, rtol=1e-12, atol=1e-10)

    catalog = runtime.catalog()
    events = list(
        runtime.forecast_events(
            store_id=101,
            horizon=3,
            promo_plan=[0, 1, 0],
            open_schedule=[1, 0, None],
        )
    )
    result = next(event["result"] for event in events if event["event"] == "forecast_result")

    assert built["daily_rows"] == catalog["history"]["daily_rows"]
    assert catalog["source_declaration"]["rossmann_data_included"] is False
    assert catalog["model"]["num_trees"] > 0
    assert [event["horizon"] for event in events if event["event"] == "horizon_completed"] == [
        1,
        2,
        3,
    ]
    assert result["mode"] == "on_demand_recursive"
    assert result["points"][0]["raw_forecast"] > 0
    assert result["points"][1]["operational_forecast"] == 0
    assert result["points"][2]["operational_forecast"] is None
    assert result["uncertainty"]["state"] == "unavailable"


def test_inventory_recalculation_uses_only_declared_value_assumptions() -> None:
    result = recalculate_inventory(
        forecast_values=[100.0, 120.0, 140.0],
        lead_time_days=1,
        review_period_days=2,
        initial_inventory_value=200.0,
        safety_buffer_pct=10.0,
    )

    assert result["protection_days"] == 3
    assert result["protection_turnover_value"] == 360.0
    assert result["target_inventory_value"] == pytest.approx(396.0)
    assert result["replenishment_value"] == pytest.approx(196.0)
    assert "not SKU quantities" in result["interpretation"]
