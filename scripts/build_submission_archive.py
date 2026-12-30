"""Build the Group 13 final source and permitted-artifact archive."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

SCHEMA = "it4063e-rossmann-submission-v1"
DEFAULT_CANDIDATE = Path("outputs/vercel/rossmann-demand-forecasting-api-candidate-20261230-v6")
ARCHIVE_PREFIX = "deployment/artifacts/rossmann-demand-forecasting-api-candidate-v6"
SOURCE_PREFIXES = (
    ".github/",
    ".streamlit/",
    "configs/",
    "docs/",
    "notebooks/",
    "plans/",
    "scripts/",
    "src/",
    "tests/",
    "deployment/vercel/",
    "frontend/",
)
ROOT_FILES = {
    ".gitignore",
    ".python-version",
    "AGENTS.md",
    "README.md",
    "pyproject.toml",
    "uv.lock",
}
DELIVERABLE_FILES = {
    "reports/deliverables/Rossmann_Demand_Forecasting_Final_Report.pdf",
    "reports/deliverables/Rossmann_Demand_Forecasting_Presentation.pdf",
    "reports/deliverables/REPRODUCIBILITY.md",
    "reports/deliverables/LIVE_DEMO.md",
    "reports/scenario_analysis_summary.md",
}
SOURCE_SUFFIXES = {
    ".py",
    ".ps1",
    ".md",
    ".toml",
    ".json",
    ".yml",
    ".yaml",
    ".tsx",
    ".ts",
    ".css",
    ".html",
    ".tex",
    ".sty",
    ".png",
    ".pdf",
}
LATEX_BUILD_SUFFIXES = {".aux", ".log", ".out", ".toc", ".lof", ".lot", ".nav", ".snm", ".vrb"}
STORED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".parquet", ".zip", ".gz", ".xz", ".bz2"}
GENERATED_DIRECTORIES = {
    "__pycache__",
    ".ipynb_checkpoints",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "dist",
    "node_modules",
    "outputs",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=root, check=False, capture_output=True, text=True
    )
    if result.returncode == 0:
        return result.stdout.strip()
    manifest_path = root / "SUBMISSION_MANIFEST.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if arguments == ("branch", "--show-current"):
            return str(manifest["source_branch"])
        if arguments == ("rev-parse", "HEAD"):
            return str(manifest["source_revision"])
    raise RuntimeError(f"Git metadata is unavailable for command: git {' '.join(arguments)}")


def _tracked_files(root: Path) -> list[str]:
    result = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=False, capture_output=True)
    if result.returncode == 0:
        return [part.decode("utf-8") for part in result.stdout.split(b"\0") if part]
    files = set(ROOT_FILES) | set(DELIVERABLE_FILES) | {"data/README.md"}
    for prefix in SOURCE_PREFIXES:
        directory = root / prefix.rstrip("/")
        if directory.is_dir():
            for path in directory.rglob("*"):
                if path.is_file() and _include_extracted_source(root, path):
                    files.add(path.relative_to(root).as_posix())
    return sorted(relative for relative in files if _include_tracked(relative))


def _include_tracked(relative: str) -> bool:
    if relative in ROOT_FILES or relative in DELIVERABLE_FILES:
        return True
    if relative == "data/README.md":
        return True
    return relative.startswith(SOURCE_PREFIXES)


def _include_extracted_source(root: Path, path: Path) -> bool:
    relative = path.relative_to(root)
    if any(part in GENERATED_DIRECTORIES for part in relative.parts):
        return False
    if path.name.lower().startswith(".env") or path.name.lower() == "secrets.toml":
        return False
    if path.suffix.lower() in LATEX_BUILD_SUFFIXES | {".pyc", ".tsbuildinfo"}:
        return False
    return True


def _include_latex_source(relative: str) -> bool:
    path = PurePosixPath(relative)
    if not relative.startswith("reports/deliverables/source/latex/"):
        return False
    if any(part in {"__pycache__", "node_modules"} for part in path.parts):
        return False
    if path.suffix.lower() in LATEX_BUILD_SUFFIXES:
        return False
    if path.name in {"main.pdf", "Slide_HUST.pdf"}:
        return False
    return path.suffix.lower() in SOURCE_SUFFIXES


def _validate_candidate(candidate: Path) -> dict[str, Any]:
    manifest_path = candidate / "release" / "public_release_manifest.json"
    release = json.loads(manifest_path.read_text(encoding="utf-8"))
    if release.get("release_profile") != "canonical_development_through_2015-07-03":
        raise ValueError("The API bundle is not the authorized development release profile.")
    if release.get("authorization_record") != "ADR-035":
        raise ValueError("The API bundle does not identify ADR-035 authorization.")
    if release.get("public_distribution_authorized") is not True:
        raise ValueError("The API bundle is not authorized for public distribution.")
    if release.get("protected_period_outcomes_included") is not False:
        raise ValueError("The API bundle includes or fails to exclude protected outcomes.")
    inventory = release.get("artifact_inventory")
    if not isinstance(inventory, list) or not inventory:
        raise ValueError("The API bundle has no pinned artifact inventory.")
    if _canonical_sha256(inventory) != release.get("artifact_inventory_sha256"):
        raise ValueError("The API bundle inventory hash does not match its manifest.")
    for item in inventory:
        relative = PurePosixPath(item["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe artifact path in release manifest: {relative}")
        path = candidate.joinpath(*relative.parts)
        if not path.is_file():
            raise FileNotFoundError(f"Pinned API artifact is missing: {relative}")
        if path.stat().st_size != item["bytes"] or _sha256(path) != item["sha256"]:
            raise ValueError(f"Pinned API artifact failed its size/hash check: {relative}")
    return release


def _zip_info(name: str, suffix: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    info.compress_type = (
        zipfile.ZIP_STORED if suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
    )
    return info


def build_archive(root: Path, candidate_path: Path, output_path: Path) -> tuple[Path, str]:
    root = root.resolve(strict=True)
    candidate = candidate_path.resolve(strict=True)
    if not candidate.is_relative_to(root):
        raise ValueError("The selected API bundle must be inside the project root.")
    release = _validate_candidate(candidate)

    payloads: dict[str, Path] = {}
    for relative in _tracked_files(root):
        if _include_tracked(relative):
            path = root / relative
            if path.is_file():
                payloads[relative] = path

    latex_root = root / "reports" / "deliverables" / "source" / "latex"
    if latex_root.is_dir():
        for path in latex_root.rglob("*"):
            if path.is_file():
                relative = path.relative_to(root).as_posix()
                if _include_latex_source(relative):
                    payloads[relative] = path

    for path in candidate.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        relative = path.relative_to(candidate).as_posix()
        payloads[f"{ARCHIVE_PREFIX}/{relative}"] = path

    if not DELIVERABLE_FILES.issubset(payloads):
        missing = sorted(DELIVERABLE_FILES.difference(payloads))
        raise FileNotFoundError(f"Required final deliverables are missing: {missing}")
    if "scripts/build_submission_archive.py" not in payloads:
        raise FileNotFoundError("The reproducible archive builder is not tracked in the package.")

    for name in payloads:
        path = PurePosixPath(name)
        forbidden = {".git", "node_modules", "__pycache__", ".venv", "raw", "interim"}
        if not name.startswith(f"{ARCHIVE_PREFIX}/") and any(
            part in forbidden for part in path.parts
        ):
            raise ValueError(f"Forbidden source or generated directory in package: {name}")
        if path.name.lower().startswith(".env") or path.suffix.lower() in LATEX_BUILD_SUFFIXES:
            raise ValueError(f"Credential or temporary build file in package: {name}")

    entries = []
    for name, path in sorted(payloads.items()):
        entries.append({"path": name, "bytes": path.stat().st_size, "sha256": _sha256(path)})
    branch = _git(root, "branch", "--show-current")
    revision = _git(root, "rev-parse", "HEAD")
    archive_manifest = {
        "schema_version": SCHEMA,
        "source_branch": branch,
        "source_revision": revision,
        "artifact_release_id": release["release_id"],
        "artifact_release_manifest_sha256": _sha256(
            candidate / "release" / "public_release_manifest.json"
        ),
        "protected_period_outcomes_included": False,
        "raw_rossmann_source_files_included": False,
        "payload_count": len(entries),
        "payload_bytes": sum(item["bytes"] for item in entries),
        "payload_sha256": _canonical_sha256(entries),
        "payload": entries,
    }
    manifest_bytes = (
        json.dumps(archive_manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    sha_lines = [f"{item['sha256']}  {item['path']}" for item in entries]
    sha_lines.append(f"{hashlib.sha256(manifest_bytes).hexdigest()}  SUBMISSION_MANIFEST.json")
    sums_bytes = ("\n".join(sha_lines) + "\n").encode("utf-8")

    output_path = output_path.resolve(strict=False)
    if not output_path.is_relative_to(root / "submission"):
        raise ValueError("The final archive must be created under submission/.")
    if output_path.exists():
        raise FileExistsError(f"Refusing to replace an existing submission archive: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(output_path.suffix + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", allowZip64=True, compresslevel=6) as archive:
            for name, path in sorted(payloads.items()):
                info = _zip_info(name, path.suffix)
                with path.open("rb") as source, archive.open(info, "w") as destination:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        destination.write(block)
            for name, content in (
                ("SUBMISSION_MANIFEST.json", manifest_bytes),
                ("SHA256SUMS.txt", sums_bytes),
            ):
                info = _zip_info(name, ".txt")
                archive.writestr(info, content)
        os.replace(temporary, output_path)
    finally:
        if temporary.exists():
            temporary.unlink()

    digest = _sha256(output_path)
    checksum_path = output_path.with_suffix(output_path.suffix + ".sha256")
    checksum_path.write_text(f"{digest}  {output_path.name}\n", encoding="ascii", newline="\n")
    return output_path, digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=DEFAULT_CANDIDATE)
    parser.add_argument("--output", type=Path, default=Path("submission/final/13.zip"))
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    candidate = (
        arguments.candidate if arguments.candidate.is_absolute() else root / arguments.candidate
    )
    output = arguments.output if arguments.output.is_absolute() else root / arguments.output
    archive, digest = build_archive(root, candidate, output)
    print(f"Created {archive.relative_to(root)}")
    print(f"SHA-256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
