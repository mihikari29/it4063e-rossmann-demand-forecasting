"""Focused tests for bounded WP1-C Phase 7 scenario reporting."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import rossmann_forecasting.forecasting.development_scenario_report as scenario_report
from rossmann_forecasting.forecasting.model_selection import (
    CANDIDATE_IDS,
    FORECAST_COLUMNS,
    EvidenceReviewRequired,
)
from rossmann_forecasting.forecasting.validation import APPROVED_DEVELOPMENT_WINDOWS


def _records() -> dict[str, pd.DataFrame]:
    targets = (
        (1, 2, 10.0, 1.0),
        (2, 2, 0.0, 1.0),
        (1, 9, 20.0, 1.0),
        (3, 10, 30.0, 1.0),
        (4, 14, 40.0, 0.0),
        (5, 3, None, 1.0),
    )
    combined = []
    for window_index, window in enumerate(APPROVED_DEVELOPMENT_WINDOWS):
        for target_index, (store, horizon, actual, source_open) in enumerate(targets):
            combined.append(
                {
                    "Store": store,
                    "forecast_origin": window.forecast_origin,
                    "Date": window.forecast_origin + pd.Timedelta(days=horizon),
                    "horizon": horizon,
                    "validation_window": window.name,
                    "actual_sales": actual,
                    "source_open": source_open,
                    "window_index": window_index,
                    "target_index": target_index,
                }
            )
    base = pd.DataFrame(combined)
    records = {}
    forecast_error = {
        CANDIDATE_IDS[0]: 2.0,
        CANDIDATE_IDS[1]: 1.0,
        CANDIDATE_IDS[2]: 0.5,
    }
    for candidate_id in CANDIDATE_IDS:
        frame = base.drop(columns=["window_index", "target_index"]).copy()
        actual = frame["actual_sales"].fillna(0.0)
        raw_column = FORECAST_COLUMNS[candidate_id]
        frame[raw_column] = actual + forecast_error[candidate_id]
        if candidate_id == CANDIDATE_IDS[2]:
            unavailable = (base["window_index"].eq(0) & base["target_index"].eq(3)).to_numpy()
            frame.loc[unavailable, raw_column] = np.nan
        frame["forecast_available"] = frame[raw_column].notna()
        frame["primary_evaluation_eligible"] = (
            frame["source_open"].eq(1) & frame["actual_sales"].notna() & frame["forecast_available"]
        )
        records[candidate_id] = frame
    return records


def test_common_population_metrics_and_store_support() -> None:
    report = scenario_report.build_development_scenario_evidence(_records())

    pooled = report.metrics.loc[report.metrics["scope"].eq("pooled")].set_index("candidate_id")
    assert report.summary["observed_target_rows"] == 18
    assert report.summary["three_way_common_available_rows"] == 17
    assert report.summary["three_way_common_eligible_rows"] == 11
    assert report.summary["common_store_count"] == 3
    assert pooled.loc[CANDIDATE_IDS[0], "n"] == 11
    assert pooled.loc[CANDIDATE_IDS[0], "mae"] == pytest.approx(2.0)
    assert pooled.loc[CANDIDATE_IDS[0], "rmse"] == pytest.approx(2.0)
    assert pooled.loc[CANDIDATE_IDS[0], "mape_rows"] == 8
    assert pooled.loc[CANDIDATE_IDS[0], "mape"] == pytest.approx(12.9166666667)
    assert pooled.loc[CANDIDATE_IDS[0], "wape_actual_denominator"] == pytest.approx(150.0)
    assert pooled.loc[CANDIDATE_IDS[0], "wape"] == pytest.approx(22.0 / 150.0)

    horizon_two = report.support.loc[
        report.support["scope"].eq("horizon") & report.support["horizon"].eq(2)
    ].iloc[0]
    assert horizon_two["three_way_common_eligible_rows"] == 6
    assert horizon_two["common_store_count"] == 2
    assert horizon_two["common_origin_count"] == 3
    assert report.summary["per_store_evaluable_count"] == 3
    assert report.summary["per_store_sole_minimum_mae_counts"][CANDIDATE_IDS[2]] == 3

    lightgbm_coverage = report.coverage.loc[
        report.coverage["scope"].eq("pooled") & report.coverage["candidate_id"].eq(CANDIDATE_IDS[2])
    ].iloc[0]
    assert lightgbm_coverage["standalone_eligible_rows"] == 11
    assert lightgbm_coverage["three_way_common_eligible_rows"] == 11
    assert all(item["status"] == "unsupported" for item in report.metadata_scenarios.values())


def test_rejects_candidate_key_mismatch_and_unapproved_dates() -> None:
    missing_key = _records()
    missing_key[CANDIDATE_IDS[2]] = missing_key[CANDIDATE_IDS[2]].iloc[1:].copy()
    with pytest.raises(EvidenceReviewRequired, match="target key populations differ"):
        scenario_report.build_development_scenario_evidence(missing_key)

    after_cutoff = _records()
    for records in after_cutoff.values():
        row = records["validation_window"].eq("validation_3") & records["horizon"].eq(14)
        records.loc[row, "Date"] = pd.Timestamp("2015-07-04")
    with pytest.raises(EvidenceReviewRequired):
        scenario_report.build_development_scenario_evidence(after_cutoff)

    wrong_origin = _records()
    for records in wrong_origin.values():
        row = records["validation_window"].eq("validation_3")
        records.loc[row, "forecast_origin"] = pd.Timestamp("2015-06-20")
        records.loc[row, "Date"] += pd.Timedelta(days=1)
    with pytest.raises(EvidenceReviewRequired, match="unexpected origin"):
        scenario_report.build_development_scenario_evidence(wrong_origin)


def test_loader_reads_only_pinned_forecast_and_comparison_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads: list[Path] = []
    monkeypatch.setattr(scenario_report, "_source_hashes", lambda _: {"verified": "pin"})
    monkeypatch.setattr(scenario_report, "_validate_artifact_manifests", lambda *_: {})

    def read_parquet(path: Path) -> pd.DataFrame:
        reads.append(Path(path))
        return pd.DataFrame({"candidate_id": ["fixture"]})

    def read_csv(path: Path, **_: object) -> pd.DataFrame:
        reads.append(Path(path))
        return pd.DataFrame({"population": ["fixture"]})

    monkeypatch.setattr(pd, "read_parquet", read_parquet)
    monkeypatch.setattr(pd, "read_csv", read_csv)
    scenario_report.load_authorized_phase7_artifacts(tmp_path)

    expected_forecasts, expected_comparison = scenario_report._allowed_paths(tmp_path)
    assert set(reads) == {*expected_forecasts.values(), expected_comparison}
    assert all(path.name != "train.parquet" for path in reads)


def test_hash_mismatch_fails_before_any_forecast_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for relative_path, _ in scenario_report._PHASE7_INPUT_IDENTITIES:
        path = tmp_path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic artifact fixture")
    monkeypatch.setattr(
        pd,
        "read_parquet",
        lambda *_args, **_kwargs: pytest.fail("forecast read occurred before identity check"),
    )
    with pytest.raises(EvidenceReviewRequired, match="SHA-256 mismatch"):
        scenario_report.load_authorized_phase7_artifacts(tmp_path)


def test_loader_rejects_pin_and_selection_identity_overrides_before_io(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra_path = tmp_path / "interim/train.parquet"
    extra_path.parent.mkdir(parents=True)
    extra_path.write_bytes(b"harmless synthetic sentinel")
    hashed: list[Path] = []
    original_hash = scenario_report._sha256_file

    def record_hash(path: Path) -> str:
        hashed.append(path)
        return original_hash(path)

    monkeypatch.setattr(scenario_report, "_sha256_file", record_hash)
    with pytest.raises(TypeError, match="expected_hashes"):
        scenario_report.load_authorized_phase7_artifacts(
            tmp_path,
            expected_hashes={"interim/train.parquet": "0" * 64},
        )
    with pytest.raises(TypeError, match="selection_run_id"):
        scenario_report.load_authorized_phase7_artifacts(tmp_path, selection_run_id="synthetic")
    assert hashed == []

    with pytest.raises(FileNotFoundError, match="Required accepted Phase 7 artifact is missing"):
        scenario_report.load_authorized_phase7_artifacts(tmp_path)
    assert extra_path not in hashed


def test_loader_hashes_only_fixed_nine_artifacts_before_rejecting_synthetic_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected_hashes = dict(scenario_report._PHASE7_INPUT_IDENTITIES)
    hashed: list[str] = []
    for relative_path in scenario_report._AUTHORIZED_PHASE7_INPUT_PATHS:
        artifact = tmp_path / relative_path
        artifact.parent.mkdir(parents=True, exist_ok=True)
        if relative_path == "processed/model_selection/manifest.json":
            artifact.write_text(
                json.dumps(
                    {
                        "selection_run_id": "self_declared_synthetic_fixture",
                        "selected_candidate_id": CANDIDATE_IDS[2],
                    }
                ),
                encoding="utf-8",
            )
        else:
            artifact.write_bytes(b"harmless synthetic artifact")

    extra_path = tmp_path / "interim/train.parquet"
    extra_path.parent.mkdir(parents=True)
    extra_path.write_bytes(b"harmless synthetic sentinel")

    def synthetic_hash(path: Path) -> str:
        relative_path = Path(path).relative_to(tmp_path).as_posix()
        hashed.append(relative_path)
        return expected_hashes[relative_path]

    monkeypatch.setattr(scenario_report, "_sha256_file", synthetic_hash)
    monkeypatch.setattr(
        pd,
        "read_parquet",
        lambda *_args, **_kwargs: pytest.fail("forecast read followed synthetic identity"),
    )
    monkeypatch.setattr(
        pd,
        "read_csv",
        lambda *_args, **_kwargs: pytest.fail("comparison read followed synthetic identity"),
    )

    with pytest.raises(EvidenceReviewRequired, match="selection run identity"):
        scenario_report.load_authorized_phase7_artifacts(tmp_path)

    assert tuple(hashed) == scenario_report._AUTHORIZED_PHASE7_INPUT_PATHS
    assert "interim/train.parquet" not in hashed


def test_loader_rejects_missing_authorized_artifacts_before_hashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hashed: list[Path] = []
    monkeypatch.setattr(
        scenario_report,
        "_sha256_file",
        lambda path: hashed.append(path) or hashlib.sha256(path.read_bytes()).hexdigest(),
    )

    with pytest.raises(FileNotFoundError, match="Required accepted Phase 7 artifact is missing"):
        scenario_report.load_authorized_phase7_artifacts(tmp_path)
    assert hashed == []


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("selection_run_id", "self_declared_synthetic_fixture", "selection run identity"),
        ("selected_candidate_id", CANDIDATE_IDS[0], "selected candidate identity"),
    ],
)
def test_selection_manifest_identity_is_anchored(field: str, value: str, message: str) -> None:
    accepted = {
        "selection_run_id": "365f22d4c3f94722a594ab934a22c4f6",
        "selected_candidate_id": CANDIDATE_IDS[2],
    }
    accepted[field] = value

    with pytest.raises(EvidenceReviewRequired, match=message):
        scenario_report._validate_selection_identity(accepted)


def _render_review_outputs(
    report: scenario_report.DevelopmentScenarioEvidence,
) -> tuple[dict[str, object], str]:
    reviewed = replace(report, phase7_reconciliation={"matched_metric_rows": 0})
    payload = json.loads(scenario_report.serialize_scenario_results(reviewed, {"fixture": True}))
    markdown = scenario_report._markdown_summary(reviewed)
    return payload["summary"], markdown


def test_all_lightgbm_forecasts_unavailable_keep_summary_renderable() -> None:
    records = _records()
    lightgbm = records[CANDIDATE_IDS[2]]
    raw_column = FORECAST_COLUMNS[CANDIDATE_IDS[2]]
    lightgbm[raw_column] = np.nan
    lightgbm["forecast_available"] = False
    lightgbm["primary_evaluation_eligible"] = False
    report = scenario_report.build_development_scenario_evidence(records)
    summary, markdown = _render_review_outputs(report)

    pooled = summary["pooled_metrics"][CANDIDATE_IDS[2]]
    assert summary["three_way_common_eligible_rows"] == 0
    assert pooled["common_eligible_rows"] == 0
    assert pooled["mae"] is None and pooled["rmse"] is None
    assert pooled["metrics_unavailable_reason"] == "No primary evaluation-eligible rows."
    assert pooled["mape_pct"] is None and pooled["wape"] is None
    assert summary["lightgbm_vs_seasonal_naive_relative_mae_improvement_pct"] is None
    assert (
        summary["lightgbm_vs_seasonal_naive_relative_mae_improvement_unavailable_reason"]
        == "no_common_rows"
    )
    assert "unavailable (No primary evaluation-eligible rows.)" in markdown
    assert "unavailable (no_common_rows) versus Seasonal Naive" in markdown


def test_zero_pooled_actuals_keep_mae_and_rmse_but_mark_ratios_unavailable() -> None:
    records = _records()
    for candidate in records.values():
        candidate.loc[candidate["actual_sales"].notna(), "actual_sales"] = 0.0
    report = scenario_report.build_development_scenario_evidence(records)
    summary, markdown = _render_review_outputs(report)

    pooled = summary["pooled_metrics"][CANDIDATE_IDS[0]]
    assert pooled["common_eligible_rows"] == 11
    common = records[CANDIDATE_IDS[0]]["primary_evaluation_eligible"].copy()
    for candidate in records.values():
        common &= candidate["forecast_available"]
    errors = (
        records[CANDIDATE_IDS[0]]
        .loc[common, FORECAST_COLUMNS[CANDIDATE_IDS[0]]]
        .to_numpy(dtype="float64")
    )
    assert pooled["mae"] == pytest.approx(np.abs(errors).mean())
    assert pooled["rmse"] == pytest.approx(np.sqrt(np.square(errors).mean()))
    assert pooled["mape_pct"] is None
    assert pooled["mape_unavailable_reason"] == ("No primary eligible rows have actual_sales > 0.")
    assert pooled["wape"] is None
    assert (
        pooled["wape_unavailable_reason"]
        == "Sum of actual_sales is zero for primary eligible rows."
    )
    assert pooled["zero_actual_rows_excluded_from_mape"] == 11
    assert "unavailable (No primary eligible rows have actual_sales > 0.)" in markdown
    assert "unavailable (Sum of actual_sales is zero for primary eligible rows.)" in markdown


def test_zero_reference_mae_has_no_relative_improvement() -> None:
    records = _records()
    seasonal_naive = records[CANDIDATE_IDS[0]]
    seasonal_naive[FORECAST_COLUMNS[CANDIDATE_IDS[0]]] = seasonal_naive["actual_sales"]
    seasonal_naive["forecast_available"] = seasonal_naive[
        FORECAST_COLUMNS[CANDIDATE_IDS[0]]
    ].notna()
    seasonal_naive["primary_evaluation_eligible"] = (
        seasonal_naive["source_open"].eq(1)
        & seasonal_naive["actual_sales"].notna()
        & seasonal_naive["forecast_available"]
    )
    report = scenario_report.build_development_scenario_evidence(records)
    summary, markdown = _render_review_outputs(report)

    pooled = summary["pooled_metrics"][CANDIDATE_IDS[0]]
    assert pooled["mae"] == 0.0
    assert summary["lightgbm_vs_seasonal_naive_relative_mae_improvement_pct"] is None
    assert (
        summary["lightgbm_vs_seasonal_naive_relative_mae_improvement_unavailable_reason"]
        == "zero_reference_mae"
    )
    assert "unavailable (zero_reference_mae) versus Seasonal Naive" in markdown


def test_unavailable_horizon_remains_visible_alongside_valid_horizons() -> None:
    records = _records()
    lightgbm = records[CANDIDATE_IDS[2]]
    lightgbm.loc[lightgbm["horizon"].eq(2), FORECAST_COLUMNS[CANDIDATE_IDS[2]]] = np.nan
    lightgbm["forecast_available"] = lightgbm[FORECAST_COLUMNS[CANDIDATE_IDS[2]]].notna()
    lightgbm["primary_evaluation_eligible"] = (
        lightgbm["source_open"].eq(1)
        & lightgbm["actual_sales"].notna()
        & lightgbm["forecast_available"]
    )
    report = scenario_report.build_development_scenario_evidence(records)
    summary, markdown = _render_review_outputs(report)

    h2 = summary["key_horizons"]["H2"]
    assert h2["common_eligible_rows"] == 0
    assert h2["candidate_mae"][CANDIDATE_IDS[0]] is None
    assert h2["candidate_mae_unavailable_reasons"][CANDIDATE_IDS[0]] == "no_common_rows"
    assert summary["key_horizons"]["H9"]["common_eligible_rows"] > 0
    assert "- Forecast availability:" in markdown
    assert "| H2 | 0 | 0 | unavailable (no_common_rows) |" in markdown
    assert "| H8 |" in markdown and "| H9 |" in markdown and "| H10 |" in markdown


def test_structured_json_is_deterministic_and_metadata_mode_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = scenario_report.build_development_scenario_evidence(_records())
    first = scenario_report.serialize_scenario_results(report, {"fixture": "pinned"})
    second = scenario_report.serialize_scenario_results(report, {"fixture": "pinned"})
    assert first == second
    assert b"scenario_analysis_support.csv" in first
    assert b'"metrics": [' not in first
    for table_name in ("support", "coverage", "metrics", "comparisons"):
        table = getattr(report, table_name)
        first_csv = table.to_csv(index=False, lineterminator="\n", float_format="%.17g")
        second_csv = table.to_csv(index=False, lineterminator="\n", float_format="%.17g")
        assert first_csv == second_csv

    monkeypatch.setattr(
        scenario_report,
        "run_development_scenario_report",
        lambda **_: pytest.fail("metadata mode started report execution"),
    )
    with pytest.raises(SystemExit) as exc_info:
        scenario_report.main(["--metadata"])
    assert exc_info.value.code == 2
