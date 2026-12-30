# Local API and Dashboard

Use the canonical local applications for development, analysis and live demonstration. The
Streamlit dashboard presents read-only evidence; the separate React Observatory also supports
bounded June 19 recursive inference and synthetic inventory recalculation. A public candidate is
prepared for two dedicated Vercel projects, but no Rossmann deployment is hosted yet. See
[ADR-035](DECISIONS.md#adr-035--owner-authorized-canonical-development-release) for the exact
distribution allowlist and [the release plan](../plans/active/public-course-demo.md) for remaining
independent review and hosted-acceptance gates.

## Install and start

From the repository root, use the locked environment and separate terminals:

```powershell
uv sync --locked --extra dev --extra api --extra dashboard --python 3.14
uv run --locked --extra api python -m uvicorn rossmann_forecasting.app.api:app --host 127.0.0.1 --port 8000
uv run --locked --extra dashboard streamlit run streamlit_app.py
```

Open `http://127.0.0.1:8501`; stop each process with **Ctrl+C**. Keep the API on
`127.0.0.1:8000`. Do not change network profiles, firewall rules, forwarding or listeners to
expose the applications. If a port is occupied, inspect it and stop only a process you own.

The committed [Streamlit configuration](../.streamlit/config.toml) requires loopback binding,
static serving off, CORS and XSRF protection on. Detailed error pages, file watching and usage-stat
collection stay disabled. Restart after configuration changes; do not bypass integrity failures.

## Views and routes

The five dashboard screens show Overview & Evidence, Historical Sales, Forecast Explorer,
Model Comparison and Inventory Comparison. Streamlit calls `ApplicationServices` directly,
without HTTP loopback. It does not train/infer, simulate, regenerate data, cache service results
or access the inventory ledger. No uploads, filesystem browsing, raw/manifest/model downloads,
credentials or protected outcomes are exposed.

The separate React Observatory is also available locally. It has seven screens and calls the
FastAPI service. Its Forecast Lab uses actual request-time inference. The Inventory Simulator
recalculates bounded assumptions against supported Phase 9 synthetic paths with the existing
Phase 10 engine. Its outputs are turnover-equivalent values and cost proxies.

| GET route | Required query fields | Optional bounded filters |
|---|---|---|
| `/health` | None | None |
| `/api/v1/catalog` | None | None |
| `/api/v1/history` | `store_id`, `start_date`, `end_date` | None |
| `/api/v1/forecasts` | `store_id`, `forecast_origin` | None |
| `/api/v1/uncertainty` | `store_id`, `forecast_origin`, `fit_id` | None |
| `/api/v1/model-comparison` | None | `candidate_id`, `population`, `scope`, `validation_window`, `horizon`, `store_id`, `metric`, `limit` |
| `/api/v1/inventory` | `case_id` | `store_id` |
| `/api/v1/inventory/recalculate` | JSON body with supported `case_id`, `store_id`, `policy_id`, lead time, stock coverage, cost rates and optional buffer probability | None |

The Observatory uses these additional routes:

| Route | Method | Purpose |
|---|---|---|
| `/health/ready` | GET | Check local model-bundle readiness |
| `/api/v1/inference/status` | GET | Read pinned model status |
| `/api/v1/inference/store-catalog` | GET | Read local Store metadata |
| `/api/v1/inference/history` | GET | Read history through 2015-06-19 |
| `/api/v1/eda/stl` | GET | Read Stores 1–3 weekly STL components, 28-lag descriptive ACF and residual review candidates |
| `/api/v1/eda/metadata-scenarios` | GET | Read exact-key development comparisons with support, forecast availability and MAPE |
| `/api/v1/eda/cross-model-inventory` | GET | Read hash-pinned F03-C matched synthetic model and inventory comparisons |
| `/api/v1/eda/synthetic-context` | GET | Read the synthetic F02 cross-tab |
| `/api/v1/monitoring/replay` | GET | Read the frozen development replay |
| `/api/v1/on-demand/forecast` | POST | Run bounded recursive inference |
| `/api/v1/on-demand/forecast/stream` | POST | Stream real backend events and result as NDJSON |

The inventory recalculation route limits supplier lead time to 2–7 calendar days, initial stock
coverage to 1–11 open-day equivalents, annual holding rate to `[0.10, 0.30)`, and shortfall penalty
rate to `[0.10, 0.75)`. A saved Phase 8 residual quantile is explicitly an uncalibrated diagnostic
when transported to a synthetic demand path; zero-buffer point mode is available. Each parameter
change clears the previous result until a new recalculation completes.

Use `dimension=horizon&scope=pooled` for horizon groups H1–H14, with the optional `horizon`
filter for one horizon. Use `dimension=all&scope=origin` for the three forecast-origin summaries.
MAPE is returned in percentage points and excludes zero actual Sales; its positive-actual
denominator is included separately. Horizon support varies where accepted candidate forecasts are
unavailable. The STL ACF is descriptive and retains trend and weekly structure; residual-screen
rows are review candidates and are not labeled as source-data errors.

To start the React frontend, keep the API running in its own terminal and then run:

```powershell
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. The default browser API address is `http://127.0.0.1:8000`;
`VITE_API_BASE` may point to a different explicitly approved local address. The Vite process and
API stay bound to loopback. OpenAPI is available at `http://127.0.0.1:8000/docs`.

The on-demand request supports Store IDs 1–1,115, origin 2015-06-19, and H1–H14. Promo,
StateHoliday, SchoolHoliday and Open routing are supplied as arrays aligned to the requested
horizon. Raw monetary Sales is forecast before Open routing. Requests never train a model or read
future actuals. Custom planning assumptions have no frozen Phase 8 uncertainty calibration or
Phase 10 inventory buffer; both are returned as unavailable. ADR-035 authorizes public release of
the explicitly enumerated canonical development bundle and analytical outputs. The authorization
does not imply that this local application is already hosted or that the public candidate passed
independent review.

Dates use ISO YYYY-MM-DD; use catalog-supported saved origins/Fits/cases. History ends July 3,
2015. The adapters return stable sanitized JSON errors: invalid requests 422, unavailable or
invalid required artifacts 503, unexpected failures 500. Health 200 means liveness, without
establishing artifact integrity, bundle readiness or every analytical view's availability.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/catalog
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/forecasts?store_id=1&forecast_origin=2015-06-19"
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/inventory?case_id=synthetic_base-20150605-r00--reference"
```

## Local evidence requirements and recovery

Canonical artifacts are ignored and absent in a fresh checkout. The reader requires exact pinned
manifests and selected outputs: model-selection forecasts/comparison, uncertainty daily/cumulative
tables, scenario catalog/bindings, inventory targets/policy/comparison summaries, and prepared
history queried only through July 3. [Artifact definitions](../data/README.md) and
[`app/artifacts.py`](../src/rossmann_forecasting/app/artifacts.py) own layout/pins. Do not regenerate
or substitute files merely to make the UI load, or infer access permission from this list.

After an operator restores an approved missing resource, use **Refresh resource status** on
Overview. Missing views remain visibly unavailable and errors stay sanitized. Integrity/schema
failures require reconciliation, without fallback or repair. Fixture tests work without canonical
artifacts and do not establish that this local evidence closure is installed.

Earlier Streamlit acceptance included desktop/mobile automated interaction, same-host two-session
state-isolation and security/performance checks, independent review and user-attested human visual
review of all five screens. The same-host contexts were not independent remote viewers. The new
React Observatory has separate API and fixture checks; this task did not obtain fresh human visual
acceptance or external hosted acceptance for its seven screens.
No LAN/cloud exposure was tested or required; automated UI evidence does not replace human review.

## Controlled synthetic application

`demo_streamlit_app.py` is a separate entrypoint requiring explicit profile and trusted manifest
pin. `app/demo_api.py:create_demo_app` is an explicit factory. Their saved fixture values and
synthetic provenance are distinct from canonical Rossmann evidence. See the
[demo plan](../plans/active/public-course-demo.md) for exact local configuration and pending
independent review/release gates; missing synthetic inputs never fall back to canonical artifacts.
