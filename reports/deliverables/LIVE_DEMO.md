# Local Observatory Demo

The Rossmann API and React Observatory are prepared for local loopback use. No public Vercel URL is
available yet. The corrected local application passed Playwright checks at desktop and mobile sizes;
no hosted behavior is claimed. Public upload awaits applicable written third-party redistribution
terms for the canonical model and data-derived artifacts.

## Start the API

From the extracted project root in PowerShell:

```powershell
$bundle = (Resolve-Path "deployment/artifacts/rossmann-demand-forecasting-api-candidate-v7").Path
uv run --locked --extra api python -m uvicorn app:app --app-dir $bundle --host 127.0.0.1 --port 8000
```

The API provides health/readiness and OpenAPI at `http://127.0.0.1:8000/health`,
`http://127.0.0.1:8000/health/ready` and `http://127.0.0.1:8000/docs`.

## Start the dashboard

Open another PowerShell window at the project root:

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open `http://127.0.0.1:5173`. The frontend's default API base is the local API at port 8000.
`VITE_API_BASE` can point it to another explicitly approved local API address.

## Demo flow

1. Visit Overview to see the scope and selected model snapshot.
2. Open Data Explorer and load Store 1, then inspect the history and nullable metadata.
3. Use EDA Explorer to compare supported metadata groups and view the development-period ACF/STL
   summaries and synthetic context.
4. In Forecast Lab, load the saved June 19 issuance and its Fit A/B daily bands. Run a bounded
   recursive forecast for a supported Store and H1-H14; progress events come from the API request.
5. In Model Comparison, filter the supported development comparisons and leave unsupported sparse
   holiday groups in their explicit unavailable state.
6. In Inventory Simulator, select a supported synthetic case and adjust lead time, stock coverage or
   cost rates. Recalculate to view the resulting target, initial order, cost/service KPIs and the
   14-day ledger. These are synthetic turnover-equivalent and cost-proxy values, not physical stock
   or observed savings.
7. In Monitoring Center, select a replay date and use start, pause and reset to inspect historical
   development metrics and data-quality evidence. This is not live monitoring, and feature drift is
   unavailable.

Custom planning inputs do not inherit saved empirical uncertainty or inventory buffers. The UI marks
unsupported uncertainty explicitly. The protected July 4-31 outcomes are not evaluated or displayed.
