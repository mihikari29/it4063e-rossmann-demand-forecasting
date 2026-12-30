"""Stage the owner-authorized F07 public development bundle from pinned local artifacts."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

RELEASE_SCHEMA = "rossmann-canonical-development-release-v1"
RELEASE_PROFILE = "canonical_development_through_2015-07-03"
API_PROJECT = "rossmann-demand-forecasting-api"
FRONTEND_PROJECT = "rossmann-demand-forecasting-frontend"
F04_RUN = "f04-local-20261229"
PHASE8_RUN = "phase8-impl-20261006-provenance-review"
PHASE9_RUN = "phase9-dev-20261007-config-validation-fix"
PHASE10_RUN = "phase10-dev-20261008-validator-fix"
F03_RUN = "f03-dev-20261229"
F03C_RUN = "f03c-dev-20261230-rerun"
F02_RUN = "f03-f08-synthetic-eda-20261229"
MONITORING_RUN = "20261229T161009.671880Z"

DATA_DIRECTORIES = (
    "data/processed/model_selection",
    "artifacts/lightgbm",
    f"data/processed/uncertainty/{PHASE8_RUN}",
    "data/processed/seasonal_naive",
    "data/processed/holt_winters",
    "data/processed/lightgbm",
    f"data/processed/synthetic_inventory/{PHASE9_RUN}",
    f"data/processed/inventory_simulation/{PHASE10_RUN}",
    f"data/interim/f04_local/{F04_RUN}",
)
EVIDENCE_FILES = (
    f"reports/generated/f03_local/{F03_RUN}/stl/manifest.json",
    f"reports/generated/f03_local/{F03_RUN}/stl/components.csv",
    f"reports/generated/f03_local/{F03_RUN}/metadata-horizon-mape-20261230-v3/manifest.json",
    f"reports/generated/f03_local/{F03_RUN}/metadata-horizon-mape-20261230-v3/metrics.csv",
    f"reports/generated/f03_local/{F03_RUN}/metadata-horizon-mape-20261230-v3/support.csv",
    f"reports/generated/f03_local/{F03_RUN}/metadata-horizon-mape-20261230-v3/forecast_coverage.csv",
    f"reports/generated/f03_local/{F03_RUN}/metadata-horizon-mape-20261230-v3/mape.csv",
    f"reports/generated/synthetic_context_eda/{F02_RUN}/manifest.json",
    f"reports/generated/synthetic_context_eda/{F02_RUN}/weather_perishability_crosstab.csv",
)
F03C_FILES = (
    "manifest.json",
    "episode_support.csv",
    "forecast_metrics.csv",
    "inventory_metrics.csv",
    "paired_inventory_comparisons.csv",
)
MONITORING_FILES = (
    "manifest.json",
    "monitoring_alerts.csv",
    "monitoring_data_quality.csv",
    "monitoring_distributions.csv",
    "monitoring_performance.csv",
    "monitoring_stores.csv",
    "monitoring_summary.json",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _git_revision(root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _git_state(root: Path) -> tuple[str, str]:
    result = subprocess.run(
        ["git", "status", "--porcelain=v1", "--untracked-files=normal"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    state = result.stdout.encode("utf-8")
    return ("clean" if not state else "dirty", hashlib.sha256(state).hexdigest())


def _git_branch(root: Path) -> str:
    result = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _copy(root: Path, stage: Path, relative: str) -> None:
    source = root / relative
    destination = stage / relative
    if not source.is_file():
        raise FileNotFoundError(f"Required public-release input is missing: {relative}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _copy_tree(
    root: Path, stage: Path, relative: str, *, excluded_names: tuple[str, ...] = ()
) -> None:
    source = root / relative
    destination = stage / relative
    if not source.is_dir():
        raise FileNotFoundError(f"Required public-release directory is missing: {relative}")
    shutil.copytree(
        source,
        destination,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", *excluded_names),
    )


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def stage_release(root: Path, output: Path) -> tuple[Path, str]:
    root = root.resolve(strict=True)
    output = output.resolve(strict=False)
    allowed_output_root = (root / "outputs" / "vercel").resolve(strict=False)
    if not output.is_relative_to(allowed_output_root) or output == allowed_output_root:
        raise ValueError("The F07 stage output must be a child of outputs/vercel/.")
    if output.exists():
        raise FileExistsError(f"F07 stage already exists; inspect or move it first: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True)
    for relative in DATA_DIRECTORIES:
        _copy_tree(root, output, relative)
    for relative in EVIDENCE_FILES:
        _copy(root, output, relative)
    _copy_tree(root, output, "src/rossmann_forecasting", excluded_names=("phase13",))
    _copy(root, output, "data/interim/preparation_manifest.json")

    source_f03c = root / "reports" / "generated" / "f03c_local" / F03C_RUN
    for name in F03C_FILES:
        _copy(root, output, (source_f03c / name).relative_to(root).as_posix())

    _copy(root, output, "reports/generated/development_monitoring/current.json")
    source_monitoring = root / "reports" / "generated" / "development_monitoring" / MONITORING_RUN
    for name in MONITORING_FILES:
        _copy(root, output, (source_monitoring / name).relative_to(root).as_posix())

    included: list[dict[str, Any]] = []
    for path in sorted(output.rglob("*")):
        if path.is_file():
            relative = path.relative_to(output).as_posix()
            included.append(
                {"path": relative, "bytes": path.stat().st_size, "sha256": _sha256(path)}
            )
    inventory_hash = _canonical_sha256(included)
    release_id = f"f07-canonical-dev-{inventory_hash[:12]}"
    f04_manifest = next(
        item["sha256"]
        for item in included
        if item["path"] == f"data/interim/f04_local/{F04_RUN}/manifest.json"
    )
    model_hash = next(
        item["sha256"]
        for item in included
        if item["path"] == f"data/interim/f04_local/{F04_RUN}/model_validation_3.txt"
    )
    worktree_state, worktree_state_sha256 = _git_state(root)
    release = {
        "schema_version": RELEASE_SCHEMA,
        "release_profile": RELEASE_PROFILE,
        "release_id": release_id,
        "public_distribution_authorized": True,
        "authorization_record": "ADR-035",
        "authorization_date": "2026-12-30",
        "authorized_vercel_projects": [FRONTEND_PROJECT, API_PROJECT],
        "inference_manifest_sha256": f04_manifest,
        "model_sha256": model_hash,
        "forecast_origin": "2015-06-19",
        "development_cutoff": "2015-07-03",
        "protected_period_outcomes_included": False,
        "artifact_inventory_sha256": inventory_hash,
        "artifact_count": len(included),
        "artifact_bytes": sum(item["bytes"] for item in included),
        "artifact_inventory": included,
        "synthetic_seed": 4209,
        "synthetic_seed_scope": "Phase 9 synthetic operating-context generator",
        "build_configuration": {
            "output": output.relative_to(root).as_posix(),
            "authorized_projects": [API_PROJECT, FRONTEND_PROJECT],
            "included_data_directories": list(DATA_DIRECTORIES),
            "included_evidence_files": list(EVIDENCE_FILES),
            "f03c_run": F03C_RUN,
            "development_monitoring_run": MONITORING_RUN,
        },
        "scope": [
            "F04 June 19 LightGBM model, origin-censored Sales history, and Store metadata",
            "Phase 7 development forecasts and development comparison evidence",
            "Phase 8 daily and cumulative development uncertainty artifacts",
            "Phase 9 synthetic scenario inputs and Phase 10 simulated inventory outputs",
            "F02 synthetic context, F03 development EDA, F03-C aggregate results, and "
            "development replay monitoring",
        ],
        "excluded_scope": [
            "raw Rossmann source files",
            "2015-07-04 through 2015-07-31 protected outcomes",
            "Phase 13 final evaluation artifacts",
            "reports/generated/f03c_local/*/matched_policy_summaries.csv",
        ],
        "code_revision": _git_revision(root),
        "code_branch": _git_branch(root),
        "code_worktree_state": worktree_state,
        "code_worktree_state_sha256": worktree_state_sha256,
        "uv_lock_sha256": _sha256(root / "uv.lock"),
        "deployment_uv_lock_sha256": _sha256(root / "deployment" / "vercel" / "api" / "uv.lock"),
        "build_command": ["python", "scripts/stage_f07_release.py", *sys.argv[1:]],
        "environment": {
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "implementation": sys.implementation.name,
            "uv_lock_sha256": _sha256(root / "uv.lock"),
            "deployment_uv_lock_sha256": _sha256(
                root / "deployment" / "vercel" / "api" / "uv.lock"
            ),
        },
    }
    release_path = output / "release" / "public_release_manifest.json"
    _write_json(release_path, release)
    release_sha256 = _sha256(release_path)

    deployment = root / "deployment" / "vercel"
    shutil.copy2(deployment / "api" / "vercel.json", output / "vercel.json")
    shutil.copy2(deployment / "api" / "pyproject.toml", output / "pyproject.toml")
    shutil.copy2(deployment / "api" / "uv.lock", output / "uv.lock")
    app_template = (deployment / "api" / "app.py.in").read_text(encoding="utf-8")
    (output / "app.py").write_text(
        app_template.replace("__RELEASE_MANIFEST_SHA256__", release_sha256),
        encoding="utf-8",
        newline="\n",
    )

    sys.path.insert(0, str(root / "src"))
    from rossmann_forecasting.app.inference import LocalInferenceRuntime
    from rossmann_forecasting.inventory.simulation import verify_simulation_inputs

    verified = verify_simulation_inputs(output)
    if verified.get("protected_holdout_values_read_or_hashed") is not False:
        raise RuntimeError("Staged Phase 9 verification crossed the protected July boundary.")
    inference = LocalInferenceRuntime(
        root=output,
        release_manifest_path=release_path,
        expected_release_manifest_sha256=release_sha256,
    ).status()
    if (
        inference.get("state") != "available"
        or inference.get("scope") != "public_canonical_development"
    ):
        raise RuntimeError("The staged public June 19 inference bundle failed verification.")
    return output, release_sha256


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("outputs/vercel/rossmann-demand-forecasting-api-candidate-20261230-v7"),
    )
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = arguments.output if arguments.output.is_absolute() else root / arguments.output
    staged, release_sha256 = stage_release(root, output)
    size = sum(path.stat().st_size for path in staged.rglob("*") if path.is_file())
    print(f"staged={staged}")
    print(f"release_manifest_sha256={release_sha256}")
    print(f"files={sum(path.is_file() for path in staged.rglob('*'))}")
    print(f"bytes={size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
