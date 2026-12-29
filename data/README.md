# Local Data and Generated Outputs

Keep sources, derived tables, models, credentials, authorization packets and temporary outputs
local and Git-ignored. Commit reusable code, definitions, reviewed findings and generation
instructions. Raw files are immutable; never use `data/raw/` for transformed output.

## Layout

| Location | Producer and contents |
|---|---|
| `data/raw/rossmann/` | Official immutable `train.csv`, `test.csv`, `store.csv`, `sample_submission.csv` |
| `data/interim/` | `prepare_data.py`: joined `train.parquet`, `test.parquet`, separate `test_open_resolution.parquet` and preparation manifest |
| `data/interim/f03_local/<run_id>/` | Owner-authorized Store/Date/Sales development projection and exact-key metadata membership through 2015-07-03 |
| `data/interim/f04_local/<run_id>/` | Pinned local LightGBM inference bundle and Store history censored at 2015-06-19 |
| `data/processed/` | `build_features.py`: historical/inference features and feature manifest |
| `data/processed/seasonal_naive/` | Weekly development forecasts, coverage and metrics |
| `data/processed/holt_winters/` | Statistical forecasts/internal paths, fit/clipping diagnostics and paired metrics |
| `data/processed/lightgbm/` | Bounded tuning, development forecasts, diagnostics and comparisons |
| `artifacts/lightgbm/` | Serialized model state |
| `data/processed/model_selection/` | Frozen recipe/refit instructions, comparisons, selected forecasts/residual paths |
| `data/processed/uncertainty/<run_id>/` | Daily/cumulative quantile tables, assessment outputs and diagnostics |
| `data/processed/synthetic_inventory/<run_id>/` | Scenario config/catalog, anchors, parameters, daily context and upstream bindings |
| data/processed/synthetic_store_context/<run_id>/ | F02 one-row-per-Store context sidecar and provenance manifest |
| `reports/generated/synthetic_context_eda/<run_id>/` | F03-A descriptive outputs for the synthetic sidecar only |
| `data/processed/inventory_simulation/<run_id>/` | Simulation config, targets, ledger, policy/comparison/validation summaries and manifest |
| `reports/validation/`, `reports/eda/` | Source-quality and historical descriptive exports |
| `reports/generated/seasonal_decomposition/` | Authorized component/status tables, figures and analysis manifest |
| `reports/generated/f03_local/<run_id>/` | Robust weekly STL components and retrospective metadata scenario tables |
| `reports/generated/f03c_local/<run_id>/` | Matched cross-model, point-only synthetic inventory comparison and report |
| `artifacts/public_demo/` | Offline controlled synthetic two-file release candidate, never automatically published |

## Reproducibility commands

Use the [locked environment](../README.md#installation-and-quick-start). These commands document
supported operations; they do not grant data-access or regeneration permission. Source-wide
validation/preparation/EDA and default feature generation contact protected-period bytes and need
their applicable authorization. Follow [acquisition](../docs/DATA_ACQUISITION.md) first.

```powershell
python scripts/validate_data.py --report reports/validation/rossmann.json
python scripts/prepare_data.py
python scripts/build_features.py
python scripts/run_eda.py
python scripts/run_seasonal_naive.py
python scripts/run_holt_winters.py
python scripts/run_lightgbm.py
python scripts/run_model_selection.py --operational-review configs/phase-7-operational-review-v1.json
python scripts/run_forecast_uncertainty.py
python scripts/generate_inventory_scenarios.py --run-id <unused-id>
python scripts/generate_store_context.py --run-id <unused-id>
python scripts/analyze_synthetic_store_context.py --run-id <unused-id>
python scripts/run_inventory_simulation.py --run-id <unused-id>
```

### F02 synthetic Store context

Run the generator in the locked environment:

    uv run --locked --extra dev --python 3.14 python scripts/generate_store_context.py --run-id <unused-id>

The command uses only the approved Store range 1 to 1,115 and does not read source datasets. It
creates an immutable local run under data/processed/synthetic_store_context/<run_id>/ with
store_context.parquet and manifest.json. The manifest records schema, configuration, roster and
output identities, source code hashes, Git revision and working-tree state, environment and lock
identity, and validation summaries. Reuse the same sidecar for paired scenario comparisons. The
F03-A EDA command verifies the accepted v5 logical identity and full Store roster before writing
immutable distribution, validity, missingness and cross-tab tables, a figure, report and manifest
under reports/generated/synthetic_context_eda/<run_id>/. It reads no Rossmann source or forecast
data.
Development model readers filter Date ≤ July 3, 2015 before labels reach evaluation, and history
stops at each origin. Prepared train contains the protected final period. Default feature inference
uses Kaggle covariates at July 31, not a development-origin input; changing the origin alone does
not supply development target covariates. See [model integration](../docs/FEATURE_CONTRACT.md#model-integration).
The notebooks reproduce historical full-source descriptive analysis, not an approved development gate.

Model selection validates cached candidate evidence without fitting. Its versioned operational
review input approves the scoped offline CPU demonstration, not production runtime. Missing review
produces `operational_review_required` rather than selected-model artifacts. Uncertainty consumes
verified development outputs without source reads or model fits; accepted Fit B values remain frozen.
Scenario generation reads only censored 56-day history through June 5/June 19 and verified safe
upstream lineage. Inventory freezes targets before outcomes and does not regenerate scenarios.
Numerical findings and limitations are in [results](../docs/PROGRESS.md).

### Business-impact analysis (WP3-A)

Run the analysis from the extracted repository root using the locked environment.

```powershell
uv sync --locked --python 3.14
uv run --locked python scripts/run_inventory_analysis.py
```

The command consumes exactly the accepted Phase 10 run under
`data/processed/inventory_simulation/phase10-dev-20261008-validator-fix/`. Preserve these six
original files at that relative path for course reproduction.

| Required file | Purpose |
|---|---|
| `manifest.json` | Pinned run identity, file hashes, recorded upstream identities and environment |
| `simulation_config.json` | Policy IDs, cost conventions, development origins and sensitivity variants |
| `validation_summary.json` | Accepted counts, matched populations and family/variant headlines |
| `policy_summary.parquet` | Ledger-derived cost components, service counts and terminal exposure |
| `policy_targets.parquet` | Paired initial state, target values and effective cost parameters |
| `comparison_summary.csv` | Published case-level comparison used for independent reconciliation |

The canonical manifest pin is in [the artifact catalog](../src/rossmann_forecasting/app/artifacts.py).
Its recorded Phase 7–9 upstream identities and inherited seed 4209 are retained in the analysis
manifest. The two independent H14 episodes end no later than 2015-07-03. The command requires only
the listed development outputs and does not open the ledger, raw/interim sources, forecasting
artifacts or canonical uncertainty tables. It performs aggregation, without a simulation or fit.

The command generates these files in `reports/`.

| Output | Contents |
|---|---|
| `inventory_simulation_analysis.json` | Versioned case/family metrics, population, cost outcomes and interpretation limits |
| `inventory_simulation_analysis_by_case.csv` | Long-form comparisons by case and metric |
| `inventory_simulation_analysis_by_family.csv` | Pooled comparisons by mode, family, sensitivity variant and metric |
| `inventory_simulation_analysis_manifest.json` | Exact input/output SHA-256 identities, command, code, environment and lock identity |

The analysis checks all ten published case metrics and all published family/variant headlines.
Ratios pool sufficient statistics and preserve zero-denominator nulls (blank cells in CSV).
Differences are forecast minus historical mean. `forecast_minus_baseline_relative` is a cost
fraction, and the cost-proxy unit K and turnover-equivalent value V remain distinct. Mean order
value per permitted review includes zero orders and the origin review, recovered from aggregate
inventory and pipeline balances. Completed receipt-cycle service uses the policy-specific cycle
denominator. Terminal exposure is outside the primary cost objective. The nine one-factor
overlays are retained individually. Four component-scale binary64 ULPs additionally accommodate
near-zero differences from valid floating-point summation orders during reconciliation.

These files are regeneratable report outputs. The command stages and validates them, rechecks
the inputs and publishes the analysis manifest last. Use `--output-dir <directory>` to write a
separate copy. Review the file hashes in the generated manifest before including the results in
the course submission. The original Phase 10 run stays immutable.

Python 3.12–3.14 and the committed `uv.lock` are supported. The aggregation uses pandas, NumPy
and PyArrow from the base project dependencies and requires no optional API/dashboard extras.
The inputs total approximately 62 MB and the projected tables are processed in memory. Expect
a few seconds on the local development machine (approximately 3–5 seconds on Windows x64 with
the locked Python 3.12/3.14 environments), with runtime depending on disk and CPU. An
extracted source bundle requires the original six files, since Git ignores generated data.
Git revision fields may be null in an archive without `.git`, while source and lock hashes remain
available for verification.

### Bounded scenario evidence (WP1-C)

This bounded report reconciles the accepted Phase 7 candidate forecasts and comparison output.
It does not prepare real inputs or complete WP1 L4. From the repository root, regenerate it with:

```powershell
uv sync --locked --python 3.14
uv run --locked python scripts/run_scenario_analysis.py
```

The command requires these existing ignored artifacts at their exact relative paths:

| Required artifact | Role |
|---|---|
| `data/processed/seasonal_naive/development_forecasts.parquet` and `manifest.json` | Seasonal Naive development output and accepted artifact identity |
| `data/processed/holt_winters/development_forecasts.parquet` and `manifest.json` | Holt-Winters development output and accepted artifact identity |
| `data/processed/lightgbm/development_forecasts.parquet`, `manifest.json`, and `configuration.json` | LightGBM development output and accepted recipe identity |
| `data/processed/model_selection/model_comparison.csv` and `manifest.json` | Accepted Phase 7 metric comparison and selection provenance |

The runner pins the SHA-256 identity of each listed file, checks the candidate and selection
manifests, and rechecks the inputs after aggregation. Its only Parquet reads are the three named
development forecast files; the only CSV read is `model_comparison.csv`. It does not read
`train.parquet`, raw data, or protected July outcomes. The recorded maximum target date is
2015-07-03. The three origins are Fridays, so weekday and horizon differences are descriptive and
confounded. This historical WP1-C run remains unchanged. The later F03-B local projection and
metadata tables below provide separate exact-key evidence for Promo, StoreType, Assortment,
StateHoliday, and SchoolHoliday groups.

Outputs are written under `reports/generated/scenario_analysis/`: `scenario_analysis_results.json`,
`scenario_analysis_support.csv`, `scenario_analysis_coverage.csv`, `scenario_analysis_metrics.csv`,
`scenario_analysis_comparisons.csv`, and `scenario_analysis_manifest.json`. The concise tracked
summary is `reports/scenario_analysis_summary.md`. The JSON contains headlines and references to
the accompanying CSV tables. The generated manifest records exact source/output hashes, command,
configuration, code revision, Python/dependency versions, and lockfile identity. Git ignores the
source artifacts and generated tables, so a rerunnable submission archive must include the listed
inputs as well as the command's outputs; no protected-period file is needed.

The command uses the locked base dependencies (NumPy, pandas, and PyArrow); no API or dashboard
extra is required. Python 3.12-3.14 is supported. Runs took about 35-38 seconds on Windows 11 with
Python 3.14.5; plan for roughly 30-60 seconds depending on disk and CPU. An extracted archive
without `.git` may record a null code revision, while source and lock hashes remain available.

### Owner-authorized local development analysis (F03)

The F03 task and ADR-032 authorize a small trusted-local projection from the documented local
Kaggle snapshot for Store/Date/Sales STL and exact-key Promo/holiday/Store metadata grouping.
Only values through **2015-07-03** enter projections and analysis. The source CSVs remain immutable;
the projections, reports and manifests are ignored local artifacts. This does not authorize July
holdout analysis or public redistribution.

```powershell
uv run --locked --extra dev --python 3.14 python scripts/prepare_f03_local_projections.py --run-id <unused-run-id>
uv run --locked --extra dev --python 3.14 python scripts/run_f03_development_stl.py --run-id <projection-run-id>
uv run --locked --extra dev --python 3.14 python scripts/run_f03_metadata_analysis.py --run-id <projection-run-id> --output-version <unused-version>
uv run --locked --extra dev --python 3.14 python scripts/run_f03_cross_model_inventory.py --run-id <unused-run-id>
```

The projection command validates source identity, keys, cutoff and exact reconciliation against
the Phase 7 observed population. The STL command applies robust period-seven decomposition to the
deterministically selected eligible Stores 1–3 with 112 contiguous observations per Store and
reconstruction checks. Metadata tables preserve the distinction between 46,830 observed membership
keys and 38,553 common eligible metric rows. MAPE is shown in percentage points for metadata groups,
each horizon and each forecast origin; zero actual Sales are excluded. MAE, RMSE and WAPE retain the
exact common population. Sparse groups and retrospective covariates are disclosed in each report.

F03-C reuses all 80 accepted Phase 9 synthetic scenario draws, the three frozen Phase 7 point
forecast candidates, and Phase 10 `build_policy_targets` / `simulate_case` arithmetic. Every model
arm shares each synthetic path, opening schedule, starting inventory, lead time and cost input. A
zero uncertainty buffer keeps the comparison independent of LightGBM-only Phase 8 calibration.
Outputs include forecast metrics, paired inventory policy comparisons, support counts, a figure,
report and provenance manifest under `reports/generated/f03c_local/<run_id>/`. This point-only
diagnostic is distinct from immutable Phase 10 runs and does not imply physical inventory, nominal
service guarantees, causal effects or realized savings. Its full Phase 10 verifier currently
cannot run because the pinned legacy `paired_forecasts.parquet` input is absent; the runner pins
and verifies the Phase 7 candidate artifacts and Phase 9 manifest/output files it actually uses.

### Local recursive inference bundle (F04/F05)

`scripts/prepare_f04_local_inference.py` packages the already verified Phase 7 `validation_3`
Booster, its embedded categorical vocabulary, static Store context, and only the history ending at
the June 19, 2015 origin. It does not train or change the model. The FastAPI service loads and
verifies this ignored local bundle, then recursively forecasts H1–H14 from request-provided Promo,
StateHoliday and SchoolHoliday plans. Open is routed after raw Sales prediction; unknown Open
remains unknown. Custom on-demand plans do not inherit the saved Phase 8 uncertainty or Phase 10
inventory buffers, so both outputs are explicitly unavailable. Local artifact presence does not
establish public redistribution rights.

## Development Replay Monitoring (WP4)

From a clean Group 13 submission directory, use the same nine accepted Phase 7 artifacts already
required by WP1-C:

| Required artifact | Monitoring use |
|---|---|
| `data/processed/seasonal_naive/development_forecasts.parquet` | Frozen Seasonal Naive predictions |
| `data/processed/seasonal_naive/manifest.json` | Accepted Seasonal Naive identity |
| `data/processed/holt_winters/development_forecasts.parquet` | Frozen Holt-Winters predictions |
| `data/processed/holt_winters/manifest.json` | Accepted Holt-Winters identity |
| `data/processed/lightgbm/development_forecasts.parquet` | Frozen LightGBM predictions |
| `data/processed/lightgbm/manifest.json` | Accepted LightGBM identity |
| `data/processed/lightgbm/configuration.json` | Accepted LightGBM recipe identity |
| `data/processed/model_selection/model_comparison.csv` | Independent Phase 7 metric reconciliation |
| `data/processed/model_selection/manifest.json` | Accepted selection identity and cutoff |

The command delegates input verification and reads to WP1-C's
`load_authorized_phase7_artifacts`. It checks all nine pinned hashes and manifest/date boundaries,
uses only the three listed forecast Parquets and the comparison CSV, then reloads and rechecks those
same inputs before publication. It does not read raw or mixed-source data, protected July outcomes,
canonical Fit B, or model files.

```powershell
uv sync --locked --extra dev --python 3.14
uv run --locked python scripts/generate_monitoring_artifacts.py
```

Each successful run is immutable under
`reports/generated/development_monitoring/<execution-id>/`. The folder contains the summary JSON,
daily/rolling performance CSV, Store CSV, data-quality CSV, distribution CSV, alert CSV, self-
contained HTML report and provenance manifest. The ignored
`reports/generated/development_monitoring/current.json` pointer identifies the latest successful
run. The notebook uses the same runner.

The report summarizes all 1,115 Stores and 46,830 requested development Store-date rows. The
accepted common eligible population is 38,553 rows: 25,116 reference and 13,437 current. Metrics
use exact common rows, zero Sales remain eligible for MAE/RMSE, MAPE excludes zero actuals and WAPE
uses the pooled ratio. Bias is actual minus forecast (positive means underforecast).

The 15% LightGBM trailing seven-calendar-day degradation threshold and three consecutive valid
dates are illustrative human-review rules inherited from the course proposal. Windows require at
least 1,000 common eligible rows and 100 Stores. No automatic retraining is performed. Available
outcome, forecast and error distributions are descriptive; the nine-file contract has no
origin-safe predictor artifact, so actual input-feature drift is unavailable. The HTML report
embeds its SVG charts and has no live-service or external visualization dependency. The implementation
uses locked NumPy, pandas and PyArrow; Evidently is not used.

## Immutable publication and provenance

Run directories refuse overwrite. Producers stage and reread/validate outputs, recheck authorized
inputs, write `manifest.json` last and publish atomically. An ignored `current.json` pointer advances
only after complete success; earlier artifacts remain immutable after failure or later review.
New manifests record command/configuration, source/output identities, code revision, seed where
applicable, environment and lock identity, schemas/counts and availability. Exact accepted runtime
pins remain in code and structured bindings; do not rewrite historical flags or use a mutable latest
pointer in place of required pins. Do not hash a mixed protected source merely to refresh provenance.

## Development-only STL inputs

The [custodian runbook](../docs/CC-02D_CUSTODIAN_RUNBOOK.md) owns the one-use source-access packet,
independent verification, reference activation and separate provider/STL/publication approvals.
No real bundle, approval binding or Rossmann decomposition is established.

The fixed bundle is `data/interim/cc02_development/<artifact_id>/`, containing only `sales.parquet`
and `partition_manifest.json`. Provider representations are Store int64, timezone-naive midnight
Date timestamp[ns/us] and Sales int64/float64; preserve float null/nonfinite segment breaks and zeros.
Admission limits are 128 MiB data, 64 KiB manifest and 1.2 million rows. The provider verifies the
pinned manifest and exact data snapshot, then returns copy-safe Store/Date/Sales with provenance.
These checks do not authenticate an approver or establish administrator-proof physical isolation.

```powershell
python scripts/prepare_cc02_development.py --describe-input-contract
python scripts/run_seasonal_decomposition.py --describe-input-contract
```

The commands describe requirements without source reads. Preparation requires separately approved
`--execute-once` with the fixed packet `data/authorizations/cc02_custodian_execution.json` and
evidence under `data/authorizations/cc02_custodian/<execution_id>/`. The separate receipt is
`reports/generated/cc02_custodian/<artifact_id>/preparation_record.json`. Source access consumes
a no-replace marker even on later failure. A failed receipt leaves a published bundle unbound;
reconcile explicitly. Interrupted preparation may leave inert `.stage-<artifact_id>-*` output;
there is no startup cleanup sweep. Never substitute combined prepared train or feature artifacts.

Independent verification must precede external exact-hash provider binding. Reserved reference IDs
are pending, without permission. Provider loading, STL and findings release are separate gates.
The operator/custodian and machine owner/admin are trusted; optional Windows identities/ACLs do not
follow from Python checks. Source preparation is distinct from Phase 13 staging/analytical release.
