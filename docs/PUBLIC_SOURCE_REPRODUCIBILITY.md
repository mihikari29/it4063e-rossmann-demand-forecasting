# Public Source Reproduction

## Scope

This repository publishes reusable code, tests, dependency locks, deployment configuration and an
independent synthetic demonstration. It does not publish raw Rossmann files, the canonical Booster,
origin history, Store metadata, saved forecasts or other source-derived runtime outputs. The
complete course archive is separate from this source release.

The current public Observatory and API use generated data and an independently trained synthetic
model. They do not reproduce Rossmann results. Their screens, limitations and hosted acceptance
evidence are described in the [live demo guide](../reports/deliverables/LIVE_DEMO.md).

## Fixture checks

Install the locked Python environment and run the source checks from the repository root:

```powershell
uv sync --locked --extra dev --extra api --extra dashboard --python 3.14
uv run --locked --extra dev --extra api --extra dashboard python -m pytest
uv run --locked --extra dev --extra api --extra dashboard python -m ruff check .
uv run --locked --extra dev --extra api --extra dashboard python -m ruff format --check .
uv run --locked --extra dev --extra api --extra dashboard python scripts/check_docs.py
```

Build the React frontend separately:

```powershell
npm ci --prefix frontend
npm run build --prefix frontend
```

These fixture checks do not require Rossmann files or local canonical artifacts.

## Generate the independent synthetic profile

The synthetic profile can be regenerated without Rossmann input:

```powershell
uv run --locked --extra dev --python 3.14 python scripts/build_independent_demo_profile.py --output outputs/public-demo/local-independent-v1
```

The output is an ignored local artifact. It contains generated history and a model trained on those
generated values. It does not recreate any canonical model or data-derived result.

## Local canonical runtime artifacts

The canonical local API requires validated local data and accepted development artifacts that are
not included in this public source release. Obtain the official competition inputs only through an
authorized Kaggle account and follow the local acquisition instructions in
[`DATA_ACQUISITION.md`](DATA_ACQUISITION.md) and the existing [`data/README.md`](../data/README.md).
Keep raw inputs and generated outputs local and ignored.

The F03 projection and F04 inference preparation scripts validate their pinned source/model
identities and require the applicable local inputs. Their commands do not grant data-access or
analysis authorization. In particular, the local F04 bundle packages the existing June 19 model
and origin-censored history; it does not train a replacement model. A clean clone cannot run the
canonical inference profile until its separately authorized runtime artifacts are prepared.

The local course submission archive, the public GitHub source release and the deployed synthetic
demonstration are separate artifacts with different contents and purposes.
