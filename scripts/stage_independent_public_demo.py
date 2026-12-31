"""Build sanitized Vercel stages for the independent synthetic demo profile."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from rossmann_forecasting.app.public_demo import (
    MANIFEST_FILENAME,
    PublicDemoRuntime,
    build_public_demo_profile,
)

API_PROJECT = "rossmann-demand-forecasting-api"
FRONTEND_PROJECT = "rossmann-demand-forecasting-frontend"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_write(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _revision(root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def _inventory(root: Path) -> list[dict[str, Any]]:
    return [
        {
            "path": path.relative_to(root).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
        }
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name not in {"deployment_manifest.json"}
    ]


def _safe_output(root: Path, path: Path) -> Path:
    resolved = path.resolve(strict=False)
    allowed = (root / "outputs" / "vercel").resolve(strict=False)
    if not resolved.is_relative_to(allowed) or resolved == allowed:
        raise ValueError("Deployment stages must be children of outputs/vercel/.")
    if resolved.exists():
        raise FileExistsError(f"Deployment stage already exists: {resolved}")
    return resolved


def stage_deployment(
    root: Path, profile_dir: Path, api_output: Path, frontend_output: Path
) -> dict[str, Any]:
    root = root.resolve(strict=True)
    profile_dir = profile_dir.resolve(strict=True)
    api_output = _safe_output(root, api_output)
    frontend_output = _safe_output(root, frontend_output)
    profile_manifest = profile_dir / MANIFEST_FILENAME
    profile_manifest_sha256 = _sha256(profile_manifest)
    runtime = PublicDemoRuntime.open(profile_dir, expected_manifest_sha256=profile_manifest_sha256)
    if runtime.catalog()["source_declaration"]["rossmann_data_included"] is not False:
        raise RuntimeError("The profile does not explicitly exclude Rossmann data.")

    api_output.mkdir(parents=True)
    for name in (
        "pyproject.toml",
        "uv.lock",
        "vercel.json",
    ):
        shutil.copy2(root / "deployment" / "public-demo-api" / name, api_output / name)
    app_source = (root / "deployment" / "public-demo-api" / "app.py").read_text(encoding="utf-8")
    (api_output / "app.py").write_text(
        app_source.replace("__PROFILE_MANIFEST_SHA256__", profile_manifest_sha256),
        encoding="utf-8",
        newline="\n",
    )
    shutil.copytree(profile_dir, api_output / "bundle")
    package_source = root / "src" / "rossmann_forecasting"
    package_target = api_output / "src" / "rossmann_forecasting"
    (package_target / "app").mkdir(parents=True)
    for relative in (
        "__init__.py",
        "app/__init__.py",
        "app/public_demo.py",
    ):
        shutil.copy2(package_source / relative, package_target / relative)

    frontend_output.mkdir(parents=True)
    frontend_root = root / "frontend"
    for name in (
        "index.html",
        "package.json",
        "package-lock.json",
        "vite.config.ts",
        "vercel.json",
    ):
        shutil.copy2(frontend_root / name, frontend_output / name)
    source_target = frontend_output / "src"
    source_target.mkdir()
    for name in ("IndependentDemoApp.tsx", "styles.css"):
        shutil.copy2(frontend_root / "src" / name, source_target / name)
    (source_target / "main.tsx").write_text(
        'import React from "react";\n'
        'import ReactDOM from "react-dom/client";\n'
        'import IndependentDemoApp from "./IndependentDemoApp";\n'
        'import "./styles.css";\n\n'
        'ReactDOM.createRoot(document.getElementById("root")!).render(\n'
        "  <React.StrictMode>\n"
        "    <IndependentDemoApp />\n"
        "  </React.StrictMode>,\n"
        ");\n",
        encoding="utf-8",
        newline="\n",
    )
    tsconfig = {
        "compilerOptions": {
            "target": "ES2022",
            "useDefineForClassFields": True,
            "lib": ["ES2022", "DOM", "DOM.Iterable"],
            "module": "ESNext",
            "skipLibCheck": True,
            "moduleResolution": "Bundler",
            "allowImportingTsExtensions": True,
            "verbatimModuleSyntax": True,
            "moduleDetection": "force",
            "noEmit": True,
            "jsx": "react-jsx",
            "types": ["vite/client"],
            "strict": True,
            "noUnusedLocals": True,
            "noUnusedParameters": True,
            "noFallthroughCasesInSwitch": True,
        },
        "include": ["src/IndependentDemoApp.tsx", "src/main.tsx", "vite.config.ts"],
    }
    _json_write(frontend_output / "tsconfig.json", tsconfig)

    deployment_manifest = {
        "schema_version": "independent-public-demo-deployment-v1",
        "release_profile": runtime.catalog()["profile_id"],
        "public_distribution_authorized": True,
        "authorization_record": "ADR-036",
        "authorized_projects": [API_PROJECT, FRONTEND_PROJECT],
        "projects": {
            "api": {"name": API_PROJECT, "stage": api_output.relative_to(root).as_posix()},
            "frontend": {
                "name": FRONTEND_PROJECT,
                "stage": frontend_output.relative_to(root).as_posix(),
            },
        },
        "profile_manifest_sha256": profile_manifest_sha256,
        "rossmann_source_files_included": False,
        "canonical_model_or_history_included": False,
        "protected_outcomes_included": False,
        "code_revision": _revision(root),
        "python_lock_sha256": _sha256(api_output / "uv.lock"),
        "frontend_lock_sha256": _sha256(frontend_output / "package-lock.json"),
        "build_commands": {
            "profile": ["python", "scripts/build_independent_demo_profile.py"],
            "api": ["uv", "sync", "--locked", "--project", "deployment/public-demo-api"],
            "frontend_install": ["npm", "ci"],
            "frontend_build": ["npm", "run", "build"],
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "uv_lock_sha256": _sha256(api_output / "uv.lock"),
        },
        "api_stage_inventory": _inventory(api_output),
        "frontend_stage_inventory": _inventory(frontend_output),
    }
    release_digest = hashlib.sha256(
        json.dumps(
            deployment_manifest,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    deployment_manifest["release_id"] = f"public-independent-demo-{release_digest[:12]}"
    _json_write(api_output / "deployment_manifest.json", deployment_manifest)
    _json_write(frontend_output / "deployment_manifest.json", deployment_manifest)
    return {
        "release_id": deployment_manifest["release_id"],
        "profile_id": runtime.catalog()["profile_id"],
        "profile_manifest_sha256": profile_manifest_sha256,
        "api_output": str(api_output),
        "frontend_output": str(frontend_output),
        "api_files": len(deployment_manifest["api_stage_inventory"]),
        "frontend_files": len(deployment_manifest["frontend_stage_inventory"]),
        "api_bytes": sum(item["bytes"] for item in deployment_manifest["api_stage_inventory"]),
        "frontend_bytes": sum(
            item["bytes"] for item in deployment_manifest["frontend_stage_inventory"]
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile-output",
        type=Path,
        default=Path("outputs/public-demo/independent-synthetic-v1"),
    )
    parser.add_argument(
        "--api-output",
        type=Path,
        default=Path("outputs/vercel/rossmann-independent-synthetic-api-v1"),
    )
    parser.add_argument(
        "--frontend-output",
        type=Path,
        default=Path("outputs/vercel/rossmann-independent-synthetic-frontend-v1"),
    )
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    profile_output = (
        arguments.profile_output
        if arguments.profile_output.is_absolute()
        else root / arguments.profile_output
    )
    if not profile_output.exists():
        build_public_demo_profile(
            profile_output,
            repository_root=root,
            command=("python", "scripts/stage_independent_public_demo.py", *sys.argv[1:]),
        )
    api_output = (
        arguments.api_output if arguments.api_output.is_absolute() else root / arguments.api_output
    )
    frontend_output = (
        arguments.frontend_output
        if arguments.frontend_output.is_absolute()
        else root / arguments.frontend_output
    )
    result = stage_deployment(root, profile_output, api_output, frontend_output)
    for key, value in result.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
