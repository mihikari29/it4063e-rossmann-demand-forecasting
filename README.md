# Rossmann Sales Forecasting and Inventory Decision Support

**IT4063E — Introduction to Business Analytics — Semester 20261**

Forecast daily monetary `Sales` for each Rossmann store over **14 calendar days**, then
compare inventory-value policies under explicit synthetic operating assumptions. This university
project combines descriptive, predictive and prescriptive analytics in a reproducible Python workflow.

[Proposal](docs/PROPOSAL.md) · [Results and status](docs/PROGRESS.md) ·
[Remaining deliverables](docs/PROJECT_PLAN.md) — [Data Dictionary](docs/DATA_DICTIONARY.md) ·
[Static Demo Portal](https://huggingface.co/spaces/hieu-nguyen2208/rossmann-sales-forecasting)

## Business problem and objectives

How much store turnover should be expected over the next two weeks, and how do forecast-based
inventory policies affect simulated service and cost? The project explores sales patterns,
compares three forecasting methods, quantifies uncertainty, and presents conditional business
trade-offs through a local API and interactive dashboard.

## Dataset and scope

Rossmann Store Sales supplies daily store observations and static metadata for 1,115 stores.
The target is **Store × Date monetary turnover**, without SKU identifiers, physical quantities,
observed inventory or stockouts. Lead times, starting stock, costs and equivalent units are
synthetic assumptions. Simulation results cannot establish actual Rossmann savings.

Development labels stop at **2015-07-03**. The final period **2015-07-04–2015-07-31** remains
protected and unevaluated. Earlier full-source descriptive exposure is disclosed in
[EDA findings](docs/EDA_FINDINGS.md). Access to mixed sources containing protected outcomes
requires its own authorization, including for preparation or hashing.

## Methodology and models

| Component | Accepted approach |
|---|---|
| Preparation and EDA | Source-faithful joins, sparse dates/nulls retained, descriptive associations |
| Features | [29 ordered predictors](docs/FEATURE_CONTRACT.md), exact-calendar lags and complete rolling windows |
| Seasonal Naive | Exact seven-day lookup, then recursive raw predictions |
| Holt-Winters | Per-store additive trend and weekly seasonality on contiguous origin-censored history |
| Global LightGBM | Recursive regression L1; selected trial A at 180 rounds; fit-only categories |
| Evaluation | Three chronological H14 windows; primary MAE on observed open labels, paired rows and explicit coverage |
| Uncertainty | Chronological empirical daily intervals and separate cumulative prefix bounds |
| Inventory | Two origin-frozen monetary standing-target policies with paired scenario/sensitivity comparisons |

The [methodology decisions](docs/DECISIONS.md) explain the rationale and constraints. Raw paths
are generated before opening-schedule routing. Future actual Sales, Customers and Open cannot
enter raw predictions. Missing dates and unknown opening status remain explicit.

## System architecture

```text
Authorized Rossmann inputs → preparation → features → development forecasts
                                                   → comparison → uncertainty
Synthetic operating scenarios + frozen forecasts   → inventory simulation
Verified evidence + approved model/history → shared Python services → FastAPI
                                              → React / TypeScript / Vite Observatory
Precomputed evidence + bounded on-demand recursive inference
```

The local Observatory now implements seven screens: Overview, Data Explorer, EDA Explorer,
Forecast Lab, Model Comparison, Inventory Simulator and Monitoring Center. It combines saved
evidence with actual request-time inference from the verified June 19, 2015 LightGBM model.
Forecast progress follows backend events. The Inventory Simulator recalculates bounded synthetic
policy assumptions through the existing Phase 10 event-order engine and returns a 14-day ledger.
Its turnover equivalents and cost proxies are not physical stock or observed savings. Missing EDA
evidence stays visibly unavailable. Monitoring labels its historical development replay and evidence
population.

ADR-035 records owner authorization for the two dedicated Vercel projects and the explicit
development artifact allowlist. The corrected API candidate and frontend are prepared locally, but
the Rossmann API and frontend are not hosted. Applicable written third-party terms for redistributing
the fitted model, origin-censored Sales history, Store metadata and saved forecasts have not yet been
provided or verified. The owner has authorized direct first-deployment Production; Vercel's platform
requirement does not call for a placeholder project deployment. The existing Streamlit app and
explicit controlled-synthetic profile remain local foundations. It uses authored example values and
makes no canonical forecast or empirical uncertainty claim. See
[ADR-035](docs/DECISIONS.md#adr-035--owner-authorized-canonical-development-release)
and the [remaining work and release gates](docs/PROJECT_PLAN.md).

## Results and limitations

On 38,553 common eligible development rows, pooled MAE was **1,681.27** for Seasonal Naive,
**1,281.74** for Holt-Winters and **871.06** for LightGBM. LightGBM was selected under the
accepted coverage and stability rules; its h2, h9 and h10 results were weaker than Seasonal Naive.

Frozen Fit B daily interval coverage was **91.26%**, below nominal 95%. The forecast inventory
policy produced **higher simulated holding-plus-shortfall costs** than the baseline in the
synthetic-base and historical reference cases. These findings and their denominators are retained
in [results](docs/PROGRESS.md). Three late-season Friday origins, sparse Sundays, correlated
errors and synthetic operating assumptions limit generalization. No final-period results or
production/service guarantees are available.

Bounded WP1-C evidence reuses the pinned Phase 7 development forecasts through 2015-07-03 for
horizon, weekday and descriptive Store comparisons. Separately, owner-authorized F03 work prepared
exact-key Promo, StoreType, Assortment, StateHoliday and SchoolHoliday groupings and completed
weekly STL for Stores 1–3. Its metadata population reconciles 46,830 observed membership keys to
38,553 common eligible metric rows, with MAPE by forecast horizon and origin. H2 and H9 each have
3,345 available raw forecasts; their 97 and 96 common metric rows cover 33 and 32 Stores because
most Stores were closed on those Sundays. The local EDA view also exposes descriptive
28-lag observed-Sales autocorrelation and an STL-residual review screen. The matched F03-C inventory
diagnostic uses the same 80 Phase 9
synthetic scenario draws for all three frozen forecast methods and both policies, with zero
uncertainty buffer across eight operating families, with 11,150 matched complete episodes per
model and family. In `synthetic_base`, forecast-policy cost versus the historical-mean target was
73.27% higher for LightGBM, 13.44% higher for Holt-Winters and 26.52% lower for Seasonal Naive.
These results remain local; inventory values are simulated retail-turnover equivalents, not
realized savings. SchoolHoliday=1 is an unfavorable LightGBM subgroup: its MAE is 1.31% higher
than Seasonal Naive on 3,857 common rows. StateHoliday=b/c have no observed membership and remain
unavailable. All metadata groupings are retrospective, descriptive and do not change model
selection. See the [F03 reproduction guide](data/README.md#owner-authorized-local-development-analysis-f03).

The F02 synthetic Store-context sidecar has a separate reproducible EDA command:

```powershell
uv run --locked --extra dev --python 3.14 python scripts/analyze_synthetic_store_context.py --run-id <unused-run-id>
```

It validates and summarizes the accepted v5 sidecar without reading Rossmann data. The generated
tables and figure describe illustrative synthetic assumptions only; they do not alter Phase 9 or
the frozen 29-predictor contract.

## Installation and quick start

Python **3.12–3.14** is supported, with **3.14** as reference. From the repository root, use
[uv](https://docs.astral.sh/uv/getting-started/installation/) **0.12.23**:

```powershell
uv sync --locked --extra dev --extra api --extra dashboard --python 3.14
uv run --locked --extra dev --extra api --extra dashboard python -m pytest
```

Fixtures run without Rossmann files or credentials. An optional integration test uses existing
canonical artifacts when present; use a clean checkout without ignored artifacts for a strictly
fixture-only full-suite run. `pyproject.toml` defines dependencies and `uv.lock` pins resolution.
Add the `acquisition` extra only for authorized Kaggle API use.

[Acquisition](docs/DATA_ACQUISITION.md), [pipeline commands](data/README.md), and
[contribution checks](docs/WORKFLOW.md) provide the detailed instructions. Source-wide preparation,
EDA and default feature generation contact protected-period data and require their applicable
access approval. They are separate from the fixture quick start.

Regenerate the development inventory business-impact tables from the accepted Phase 10 summaries.

```powershell
uv run --locked python scripts/run_inventory_analysis.py
```

See [business-impact reproduction and required files](data/README.md#business-impact-analysis-wp3-a)
for the input provenance, output tables and portability requirements.

## API and dashboard usage

For the saved-evidence API and existing Streamlit application:

```powershell
uv run --locked --extra api python -m uvicorn rossmann_forecasting.app.api:app --host 127.0.0.1 --port 8000
uv run --locked --extra dashboard streamlit run streamlit_app.py
```

Run each in its own terminal; stop with **Ctrl+C**. The Streamlit dashboard binds to
`http://127.0.0.1:8501`. The API exposes saved-evidence routes and a separate local inference profile:

| Route | Purpose |
|---|---|
| `/health` | Process liveness |
| `/api/v1/catalog` | Supported resources and availability |
| `/api/v1/history` | Bounded historical Sales through July 3 |
| `/api/v1/forecasts` | Saved raw and operational forecasts |
| `/api/v1/uncertainty` | Daily intervals and cumulative bounds |
| `/api/v1/model-comparison` | Development model metrics |
| `/api/v1/inventory` | Saved simulated policy comparisons |
| `/health/ready` | Local inference readiness |
| `/api/v1/inference/status` | Pinned June 19 model status |
| `/api/v1/inference/store-catalog` | Static local Store metadata |
| `/api/v1/inference/history` | Store history censored at June 19 |
| `/api/v1/eda/stl` | Robust weekly STL components for Stores 1–3 |
| `/api/v1/eda/metadata-scenarios` | Exact-key retrospective comparison groups |
| `/api/v1/eda/cross-model-inventory` | Hash-pinned matched synthetic model and inventory comparisons |
| `/api/v1/eda/synthetic-context` | Accepted synthetic Store-context cross-tab |
| `/api/v1/monitoring/replay` | Frozen development monitoring replay |
| `POST /api/v1/on-demand/forecast` | Actual recursive local inference |
| `POST /api/v1/on-demand/forecast/stream` | Newline-JSON inference events and result |

Run the React Observatory separately against the local API:

```powershell
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. Use `VITE_API_BASE` only for a separately approved local API
address. Both services stay on loopback. The POST inference route supports Store 1–1,115,
June 19, 2015 origin and H1–H14; each request supplies Promo, StateHoliday, SchoolHoliday and
Open routing arrays. Raw Sales is returned before Open routing. Custom plans have no Phase 8
uncertainty calibration or Phase 10 inventory buffer and receive explicit unavailable states.
OpenAPI is available at `http://127.0.0.1:8000/docs`.

For example, request
`http://127.0.0.1:8000/api/v1/forecasts?store_id=1&forecast_origin=2015-06-19`.
The regular source checkout keeps generated runtime artifacts ignored; the final Group 13 archive
includes the exact ADR-035 allowlisted API candidate for local reproduction. Dependent routes in a
checkout without those artifacts return sanitized `503` responses while health remains available.
ADR-035 records owner authorization for the listed canonical development bundle, separate from the
third-party rights terms still needed to establish public redistribution. No public URL or hosted
inference is claimed. See the
[local application guide](docs/LOCAL_APPLICATION.md) for requirements and recovery.

The separate `demo_streamlit_app.py` requires both `ROSSMANN_DEMO_PROFILE=controlled_synthetic_demo`
and an independently supplied `ROSSMANN_DEMO_MANIFEST_SHA256` pin. Its controlled synthetic
examples demonstrate interface behavior only. See the [demo plan](plans/active/public-course-demo.md)
and [release contract](docs/PUBLIC_DEMO_RELEASE_CONTRACT.md).

### Existing static demonstration portal (Hugging Face Spaces)

The recorded portal is a static interface demonstration. It does not establish a working public
FastAPI service or evidence of actual model inference. Its planned retirement follows successful
replacement and separate owner authorization. The historical reachability check and recorded links
are:

- **Public Space:** [https://huggingface.co/spaces/hieu-nguyen2208/rossmann-sales-forecasting](https://huggingface.co/spaces/hieu-nguyen2208/rossmann-sales-forecasting)
- **Static endpoint:** [https://hieu-nguyen2208-rossmann-sales-forecasting.static.hf.space](https://hieu-nguyen2208-rossmann-sales-forecasting.static.hf.space)
- **Development Replay Monitoring Notebook:** [notebooks/03_model_monitoring_evidently.ipynb](notebooks/03_model_monitoring_evidently.ipynb)

The corrective WP4 monitoring report is generated locally; its notebook and instructions are
available in the repository. No public API or interactive Observatory release is established by the
static portal.

## Repository structure

| Path | Contents |
|---|---|
| `src/rossmann_forecasting/` | Reusable data, analysis, features, forecasting, inventory and application code |
| `scripts/` | Thin supported command entrypoints and documentation checker |
| `tests/` | Contract fixtures, API tests and Streamlit AppTests |
| `notebooks/` | Preparation diagnostics and descriptive EDA presentation |
| `docs/` | Proposal, decisions, definitions, results and operating guides |
| `plans/active/` | Remaining scoped work and approval gates |
| `plans/completed/` | Retained methodological specifications |
| `configs/` | Versioned operational review input |
| `data/`, `artifacts/`, `reports/` | Local ignored sources and generated outputs; see [layout](data/README.md) |

## Development Replay Monitoring (WP4)

From a clean Group 13 submission directory with the nine accepted Phase 7 artifacts listed in
[data/README.md](data/README.md#development-replay-monitoring-wp4), install the locked environment
and generate the report:

```powershell
uv sync --locked --extra dev --python 3.14
uv run --locked python scripts/generate_monitoring_artifacts.py
```

The command writes an immutable run under
`reports/generated/development_monitoring/<execution-id>/`; `current.json` points to the latest
successful run. Open `model_monitoring_report.html` locally. It uses embedded SVG charts and needs
no live Python service or external visualization package.

The run uses precomputed development forecasts through 2015-07-03. It does not read raw/mixed-source
data, protected outcomes, predictor artifacts, or Fit B, and it does not fit, recalibrate, or
automatically retrain. Actual input-feature drift is unavailable because the authorized artifacts
contain no origin-safe predictor values. The 15% degradation and three-valid-date human-review
rules are illustrative course thresholds, not statistically validated operational rules.

## Current status and remaining deliverables

The local React Observatory supports saved forecasts and empirical intervals, bounded June 19
recursive inference, synthetic inventory recalculation through the accepted Phase 10 engine, and
historical monitoring replay. The final source snapshot preserves accepted forecasting and inventory
methods. Protected July evaluation remains **PLANNED / NOT APPROVED**.

The two dedicated Rossmann projects exist, and the corrected candidate and frontend configuration
are prepared. The official [Kaggle data page](https://www.kaggle.com/competitions/rossmann-store-sales/data)
labels the dataset **Subject to Competition Rules**; no applicable third-party redistribution grant
has been established for the fitted Booster, origin-censored history, Store metadata, or saved
source-derived outputs. ADR-035 authorizes the owner-selected project and candidate but does not
establish those third-party rights. No Rossmann payload has been hosted, and no public URL or hosted
acceptance is claimed. The [roadmap](docs/PROJECT_PLAN.md) records the affected artifacts and
remaining release condition.

### Final course reporting materials

- [Detailed report (29-page PDF)](reports/deliverables/Rossmann_Demand_Forecasting_Final_Report.pdf)
- [Presentation (20-slide PDF)](reports/deliverables/Rossmann_Demand_Forecasting_Presentation.pdf)
- [Editable Beamer source and HUST theme](reports/deliverables/source/latex/slides/Slide_HUST.tex)
- [Reproduction instructions](reports/deliverables/REPRODUCIBILITY.md)
- [Local demo instructions](reports/deliverables/LIVE_DEMO.md)

The final course archive is built at `submission/final/13.zip` and is provided separately from the
source tree. Its payload hashes, ZIP checksum and clean-extraction rebuild are recorded in the
package manifest; verification status is summarized in [PROGRESS](docs/PROGRESS.md).

The report and Beamer deck use the recovered official templates and the current verified results.
The report retains the confirmed five-member roster and contribution shares. The older PPTX file is
a historical compatibility copy and is excluded from the final archive; the editable Beamer source,
theme and required image assets are included. The report uses analytical figures and an application
architecture diagram. Playwright captured local desktop and mobile evidence for all seven screens;
these are not hosted screenshots. The archive includes the exact ADR-035 API candidate and excludes
raw Rossmann source files and protected July outcomes.
