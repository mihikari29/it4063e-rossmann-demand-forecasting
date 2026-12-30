# Reproduction and Package Integrity

The Group 13 archive contains the source, locked environments, fixture tests, refreshed reporting
materials and the exact ADR-035 allowlisted API candidate. It does not contain raw Rossmann source
files, secrets, protected July outcomes or the large F03-C episode-detail export.

## Local setup

Use Python 3.14 with uv 0.12.23 and Node.js/npm compatible with the committed frontend lockfile.
From the extracted project root:

```powershell
uv sync --locked --extra dev --extra api --extra dashboard --python 3.14
uv run --locked --extra dev --extra api --extra dashboard python -m pytest
uv run --locked --extra dev --extra api --extra dashboard python -m ruff check .
uv run --locked --extra dev --extra api --extra dashboard python -m ruff format --check .
uv run --locked --extra dev --extra api --extra dashboard python scripts/check_docs.py
uv pip check
npm --prefix frontend ci
npm --prefix frontend run build
```

The archive's `deployment/artifacts/rossmann-demand-forecasting-api-candidate-v5/` directory is a
self-contained deployment bundle with a pinned runtime manifest. Start the API from the project root
with the root locked API environment:

```powershell
$bundle = (Resolve-Path "deployment/artifacts/rossmann-demand-forecasting-api-candidate-v5").Path
uv run --locked --extra api python -m uvicorn app:app --app-dir $bundle --host 127.0.0.1 --port 8000
```

The source checkout's local inference routes need that candidate bundle because generated model and
history artifacts are intentionally not stored in the regular repository tree. The bundle manifest
records every included artifact, its size and SHA-256, the June 19 origin, the July 3 development
cutoff, code revision, lock hashes and the ADR-035 release profile. The package does not provide raw
inputs needed to regenerate the original Rossmann training pipeline from scratch.

## Integrity checks

`SUBMISSION_MANIFEST.json` in the archive lists every payload file with its byte count and SHA-256.
The sibling `13.zip.sha256` file records the final ZIP digest. Verify it after extraction or copy:

```powershell
Get-FileHash submission/final/13.zip -Algorithm SHA256
```

The archive is ZIP-compatible and includes its source revision in the manifest. Re-running the
packager from an extracted copy is supported with:

```powershell
uv run --locked python scripts/build_submission_archive.py --candidate deployment/artifacts/rossmann-demand-forecasting-api-candidate-v5
```

Public deployment is not claimed. The two Vercel projects exist, but the initial Production
bootstrap decision and the independent F07-R release review remain open. The report and deck contain
analytical figures and an architecture diagram; fresh screenshots of the React Observatory are not
included.
