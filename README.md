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
trade-offs through a read-only API and dashboard.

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
Forecast progress follows backend events. The current inventory screen retrieves saved synthetic
comparisons; it does not recalculate user-edited policies. Missing EDA evidence stays visibly
unavailable. Monitoring labels its historical development replay and evidence population.

The target uses separate Vercel projects for FastAPI and the interactive frontend. This is an
architecture objective, not an implementation or deployment claim. The existing Streamlit app and
explicit controlled-synthetic profile remain local foundations. The profile uses authored example
values and makes no canonical forecast or empirical uncertainty claim. See [ADR-031](docs/DECISIONS.md#adr-031--vercel-observatory-and-bounded-on-demand-forecasting)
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
38,553 common eligible metric rows, with MAPE by forecast horizon and origin (H2/H9 have only 97/96
common rows under accepted forecast availability). The local EDA view also exposes descriptive
28-lag observed-Sales autocorrelation and an STL-residual review screen. The matched F03-C inventory
diagnostic uses the same 80 Phase 9
synthetic scenario draws for all three frozen forecast methods and both policies, with zero
uncertainty buffer across eight operating families, with 11,150 matched complete episodes per
model and family. In `synthetic_base`, forecast-policy cost versus the historical-mean target was
73.27% higher for LightGBM, 13.44% higher for Holt-Winters and 26.52% lower for Seasonal Naive.
These results remain local; inventory values are simulated retail-turnover equivalents, not
realized savings. See the [F03 reproduction guide](data/README.md#owner-authorized-local-development-analysis-f03).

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
Canonical artifacts are ignored and unavailable in a fresh checkout; dependent routes return
sanitized `503` responses while health remains available. Local F03/F04 evidence and model files
are not approved for public redistribution. See the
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

The development analytics and local application core (Phases 0–12) are complete. The accepted
synthetic API/dashboard are integrated; formal Milestone B closeout remains pending. The offline
WP5-B release candidate has outstanding independent-review findings and remains outside the integrated
implementation. Phase 13 fixture slices are integrated; real final evaluation remains **PLANNED /
NOT APPROVED**.

ADR-031 records the Vercel Observatory target and on-demand inference contract. Neither is
implemented or deployed. The June 19 model/history release, synthetic extension parameters, verified
metadata scenarios, real development-only STL evidence, cross-model inventory impact, origin-safe
feature-drift evidence, independent reviews and public release approvals remain outstanding. The
owner-reported F02 course-development authorization is recorded in PROGRESS.
The
project plan is the single work-package roadmap.

### Verified course reporting materials

- [Detailed report (PDF)](reports/deliverables/Rossmann_Demand_Forecasting_Final_Report.pdf)
- [Presentation (PDF)](reports/deliverables/Rossmann_Demand_Forecasting_Presentation.pdf)
- [Presentation (PPTX compatibility copy)](reports/deliverables/Rossmann_Demand_Forecasting_Presentation.pptx)

The corrected 23-page report and 19-slide deck describe the verified analytical snapshot at
`46a4420f26040d296ad3ccf6d8f9510b2fc8f56f`. The private course archive and its editable LaTeX
masters, original evidence and integrity manifest were prepared and verified locally. The archive
remains pinned to that source revision. The revised report records the contribution shares
confirmed by all five members (30%, 25%, 15%, 15%, 15%) and distinguishes earlier
confirmed workstreams from proposed responsibilities. The report and deck disclose limitations,
AI assistance, and the incomplete public deployment. The group has elected to submit the frozen package with
disclosed limitations. The project owner reports that the instructor permits AI-assisted development and does not
require
a separate AI-assistance declaration; this has not been independently verified. F02 now has a
generated local Store context sidecar and provenance manifest. Live service, independent review,
external acceptance and public release gates remain open.
Current services stay on localhost. Metadata scenario membership, independent WP1/WP4 acceptance,
unavailable original STL outputs, protected final evaluation and Vercel release gates remain open.
The [roadmap](docs/PROJECT_PLAN.md) records the remaining boundaries.
