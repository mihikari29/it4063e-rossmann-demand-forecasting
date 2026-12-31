# Public demonstration and local canonical Observatory

## Public synthetic demonstration

Open the [public Observatory](https://rossmann-demand-forecasting-fronten.vercel.app). Its live
FastAPI service is at [the public API](https://rossmann-demand-forecasting-api.vercel.app), with the
[OpenAPI reference](https://rossmann-demand-forecasting-api.vercel.app/openapi.json).

| Public entry | QR code |
|---|---|
| [React Observatory](https://rossmann-demand-forecasting-fronten.vercel.app) | ![QR code for the public Observatory](public-demo/qr/frontend.png) |
| [FastAPI OpenAPI](https://rossmann-demand-forecasting-api.vercel.app/openapi.json) | ![QR code for the public API reference](public-demo/qr/api-openapi.png) |

![Hosted synthetic Observatory overview at desktop size](public-demo/screenshots/01-overview-desktop.png)

### Demo flow

1. **Overview** identifies the profile as generated content and summarizes 12 synthetic stores,
   8,712 generated daily records and the separately trained LightGBM model.
2. **Data explorer** and **EDA explorer** browse the generated monetary history and artificial
   calendar patterns. Store identifiers and values are synthetic.
3. **Forecast lab** selects a Store and H1-H14 horizon, sets synthetic promotions and planned
   Sunday routing, then requests recursive inference. The progress panel updates from the API's
   streamed horizon events.
4. **Model comparison** shows the trained model and weekly reference on generated holdout blocks.
   These metrics describe only the artificial panel.
5. **Inventory simulator** recalculates a turnover-equivalent value target after changes to the
   horizon, lead time, review period, starting value or safety buffer.
6. **Monitoring center** switches among generated replay blocks. It is not a live data feed.

![Hosted H14 forecast at mobile size](public-demo/screenshots/09-forecast-mobile.png)

The [hosted acceptance report](public-demo/hosted-acceptance.json) records the Playwright Chromium
run and the nine genuine public-deployment screenshots. The public API delivered all 14 horizon
events across 15 response chunks; the browser observed progress values from 0/14 through 14/14. The
run also verified API readiness and OpenAPI, forecast controls, stale-request prevention, inventory
recalculation, monitoring selection, responsive desktop/mobile layouts, and no browser console or
API failures.

### Evidence boundary

The public profile is independent of the canonical Rossmann analysis. It contains no Rossmann source
data, fitted Rossmann model, Store metadata or Rossmann-derived results. Its generated metrics do not
estimate Rossmann model accuracy. Forecast uncertainty is unavailable because no empirical
calibration exists. Inventory amounts are user-parameterized monetary turnover equivalents, not SKU
quantities, observed stock, procurement, savings or a service guarantee. Instructor acceptance of
this demonstration as a course substitute has not been established.

## Local canonical Rossmann application

The canonical June 19 local inference profile remains separate. From the extracted project root,
start the API in PowerShell:

```powershell
$bundle = (Resolve-Path "deployment/artifacts/rossmann-demand-forecasting-api-candidate-v7").Path
uv run --locked --extra api python -m uvicorn app:app --app-dir $bundle --host 127.0.0.1 --port 8000
```

In another PowerShell window, start the local React application:

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open `http://127.0.0.1:5173`. Its default API base is `http://127.0.0.1:8000`. The local canonical
application and generated public demonstration are separate profiles. Canonical artifacts remain
local while applicable third-party redistribution terms remain unresolved.
