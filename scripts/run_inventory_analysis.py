"""Regenerate the business-impact analysis from the pinned Phase 10 evidence."""

from __future__ import annotations

import argparse
from pathlib import Path

from rossmann_forecasting.data.paths import repository_root
from rossmann_forecasting.inventory.impact import (
    ANALYSIS_FILENAME,
    CASE_FILENAME,
    FAMILY_FILENAME,
    MANIFEST_FILENAME,
    InventoryImpactError,
    analyze_inventory_simulation,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Report directory, relative to the repository root by default (default: reports).",
    )
    args = parser.parse_args()
    try:
        analysis = analyze_inventory_simulation(args.output_dir)
    except InventoryImpactError as exc:
        parser.error(str(exc))
    output_dir = repository_root() / (args.output_dir or Path("reports"))
    print(f"Verified {analysis['population']['cases']} Phase 10 cases.")
    for name in (ANALYSIS_FILENAME, CASE_FILENAME, FAMILY_FILENAME, MANIFEST_FILENAME):
        print(output_dir / name)


if __name__ == "__main__":
    main()
