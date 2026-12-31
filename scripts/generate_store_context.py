"""Generate a versioned synthetic Store context sidecar for F02."""

from __future__ import annotations

import argparse
from pathlib import Path

from rossmann_forecasting.inventory.synthetic_store_context import (
    generate_store_context_artifact,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="repository root (default: current directory)",
    )
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()

    result = generate_store_context_artifact(
        args.root,
        run_id=args.run_id,
    )
    manifest = result["manifest"]
    summary = manifest["summary"]
    print(f"F02 Store context run {result['run_id']}: {summary['store_count']:,} Stores")
    print(f"Artifacts: {result['run_directory']}")
    print(f"Manifest SHA-256: {result['manifest_sha256']}")
    print(f"Output SHA-256: {manifest['output']['sha256']}")
    print(f"Output bytes: {manifest['output']['bytes']:,}")
    for field, counts in summary["field_distributions"].items():
        print(f"{field}: {counts}")
    print(f"Missing counts: {summary['missing_counts']}")
    print(f"Invalid-value counts: {summary['invalid_value_counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
