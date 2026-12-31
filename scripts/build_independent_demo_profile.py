"""Build the independently generated public synthetic forecasting profile."""

from __future__ import annotations

import argparse
from pathlib import Path

from rossmann_forecasting.app.public_demo import build_public_demo_profile


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("outputs/public-demo/independent-synthetic-v1"),
    )
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = arguments.output if arguments.output.is_absolute() else root / arguments.output
    result = build_public_demo_profile(
        output,
        repository_root=root,
        command=(
            "python",
            "scripts/build_independent_demo_profile.py",
            "--output",
            str(arguments.output),
        ),
    )
    print(f"profile_id={result['profile_id']}")
    print(f"manifest_sha256={result['manifest_sha256']}")
    print(f"model_id={result['model_id']}")
    print(f"daily_rows={result['daily_rows']}")
    print(f"training_rows={result['training_rows']}")
    print(f"overall_metrics={result['evaluation']}")
    print(f"output={result['output_dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
