"""Generate descriptive evidence for the approved synthetic Store-context sidecar."""

from __future__ import annotations

import argparse
from pathlib import Path

from rossmann_forecasting.analysis.synthetic_store_context_eda import (
    EXPECTED_RUN_ID,
    OUTPUT_VERSION,
    generate_synthetic_context_eda_artifact,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--input-run-id", default=EXPECTED_RUN_ID)
    parser.add_argument("--run-id", default=OUTPUT_VERSION)
    args = parser.parse_args()
    input_directory = (
        args.root / "data" / "processed" / "synthetic_store_context" / args.input_run_id
    )
    result = generate_synthetic_context_eda_artifact(
        args.root,
        input_directory,
        run_id=args.run_id,
        command=[
            "scripts/analyze_synthetic_store_context.py",
            "--input-run-id",
            args.input_run_id,
            "--run-id",
            args.run_id,
        ],
    )
    summary = result["manifest"]["summary"]
    print(f"Synthetic context EDA: {summary['store_count']:,} Stores")
    print(f"Artifacts: {result['run_directory']}")
    print(f"Weather-sensitive: {summary['weather_sensitive_true']:,}")
    print(f"Perishable-assortment flag: {summary['perishable_assortment_true']:,}")
    print(f"Applicable shelf-life values: {summary['shelf_life_non_null']:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
