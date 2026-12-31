"""Run the accepted robust weekly STL method from a verified F03 local projection."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from rossmann_forecasting.analysis.seasonal_decomposition import (
    InputProvenance,
    decompose_development_sales,
    export_decomposition_outputs,
)
from rossmann_forecasting.data.paths import repository_root


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(run_id: str) -> Path:
    root = repository_root()
    projection_dir = root / "data/interim/f03_local" / run_id
    manifest_path = projection_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    projection_path = projection_dir / "sales_projection.parquet"
    expected = manifest["outputs"][projection_path.name]
    if _sha256(projection_path) != expected["sha256"]:
        raise ValueError("F03 Sales projection hash does not match its local preparation manifest.")
    frame = pd.read_parquet(projection_path)
    if (
        list(frame.columns) != ["Store", "Date", "Sales"]
        or len(frame) != manifest["sales_projection"]["rows"]
    ):
        raise ValueError("F03 Sales projection schema or row count differs from its manifest.")
    if pd.to_datetime(frame["Date"]).gt(pd.Timestamp("2015-07-03")).any():
        raise ValueError("F03 Sales projection contains a protected date.")

    run_result = decompose_development_sales(
        frame,
        provenance=InputProvenance(
            source_kind="approved_development_only",
            source_id="rossmann-official-kaggle-train-f6e4597c",
            preflight_reference="ADR-032 F03-A local development projection",
        ),
    )
    destination = root / "reports/generated/f03_local" / run_id / "stl"
    manifest_output = export_decomposition_outputs(
        run_result,
        destination,
        command=["python", "scripts/run_f03_development_stl.py", "--run-id", run_id],
    )
    stl_manifest = json.loads(manifest_output.read_text(encoding="utf-8"))
    stl_manifest["preparation_manifest_sha256"] = _sha256(manifest_path)
    stl_manifest["source_snapshot_sha256"] = manifest["source_snapshots"]["train.csv"]["sha256"]
    stl_manifest["decision_reference"] = "ADR-032"
    manifest_output.write_text(
        json.dumps(stl_manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest_output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    arguments = parser.parse_args()
    path = run(arguments.run_id)
    print(f"Development-only STL evidence written: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
