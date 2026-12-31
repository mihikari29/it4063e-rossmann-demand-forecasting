import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

const API_BASE = (import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000").replace(/\/$/, "");
type Screen = "overview" | "data" | "eda" | "forecast" | "comparison" | "inventory" | "monitoring";
type HistoryRow = {
  store_id: number;
  date: string;
  turnover_value: number;
  synthetic_open: number;
  synthetic_promo: number;
};
type MetricSummary = { eligible_open_rows: number; mae: number; rmse: number; wape: number };
type Comparison = {
  evidence_kind: string;
  training_cutoff: string;
  forecast_horizon_days: number;
  overall_metrics: Record<string, MetricSummary>;
  blocks: {
    block_id: string;
    origin: string;
    start_date: string;
    end_date: string;
    metrics: Record<string, MetricSummary>;
    mae_change_vs_first_block_pct: number | null;
  }[];
  interpretation: string;
};
type Catalog = {
  profile_id: string;
  profile_label: string;
  evidence_kind: string;
  model: { model_id: string; num_trees: number; training_cutoff: string; training_rows: number };
  history: { start_date: string; end_date: string; daily_rows: number };
  stores: { store_id: number; name: string }[];
  forecast_origin: string;
  maximum_horizon: number;
  limitations: string[];
};
type ForecastPoint = {
  date: string;
  horizon: number;
  raw_forecast: number;
  operational_forecast: number | null;
  forecast_available: boolean;
  open_schedule: number | null;
  synthetic_promo_plan: number;
};
type ForecastResult = {
  state: string;
  mode: string;
  profile_id: string;
  store_id: number;
  forecast_origin: string;
  horizon_days: number;
  model: { model_id: string; model_version: string; num_trees: number; training_cutoff: string };
  points: ForecastPoint[];
  uncertainty: { state: string; reason: string };
};
type Monitoring = {
  evidence_kind: string;
  model_id: string;
  training_cutoff: string;
  blocks: Comparison["blocks"];
  overall_metrics: Comparison["overall_metrics"];
  interpretation: string;
};
type InventoryResult = {
  protection_days: number;
  protection_turnover_value: number;
  safety_buffer_pct: number;
  target_inventory_value: number;
  initial_inventory_value: number;
  replenishment_value: number;
  interpretation: string;
};
type StreamEvent = {
  event: string;
  horizon?: number;
  result?: ForecastResult;
  error?: { message?: string };
};

const navItems: { id: Screen; label: string; mark: string }[] = [
  { id: "overview", label: "Overview", mark: "01" },
  { id: "data", label: "Data explorer", mark: "02" },
  { id: "eda", label: "EDA explorer", mark: "03" },
  { id: "forecast", label: "Forecast lab", mark: "04" },
  { id: "comparison", label: "Model comparison", mark: "05" },
  { id: "inventory", label: "Inventory simulator", mark: "06" },
  { id: "monitoring", label: "Monitoring center", mark: "07" },
];

async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  const payload = await response.json();
  if (!response.ok) {
    const detail = typeof payload?.detail === "string" ? payload.detail : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return payload as T;
}

function number(value: number | null | undefined, digits = 0): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Unavailable";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}

function titleFor(screen: Screen): string {
  return navItems.find((item) => item.id === screen)?.label ?? "Overview";
}

function PageHeader({ kicker, title, text, action }: { kicker: string; title: string; text: string; action?: ReactNode }) {
  return <div className="page-header"><div><div className="eyebrow">{kicker}</div><h1>{title}</h1><p>{text}</p></div>{action}</div>;
}

function Panel({ title, eyebrow, children }: { title: string; eyebrow?: string; children: ReactNode }) {
  return <section className="panel">{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h2>{title}</h2>{children}</section>;
}

function Metric({ label, value, detail, tone = "blue" }: { label: string; value: string; detail: string; tone?: string }) {
  return <article className={`metric metric-${tone}`}><div className="metric-label">{label}</div><strong>{value}</strong><small>{detail}</small></article>;
}

function DemoChart({
  labels,
  lines,
}: {
  labels: string[];
  lines: { label: string; color: string; values: (number | null)[] }[];
}) {
  const values = lines.flatMap((line) => line.values).filter((value): value is number => value !== null && Number.isFinite(value));
  if (!labels.length || !values.length) return <div className="chart-empty">Run a supported query to show generated values.</div>;
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = Math.max(high - low, 1);
  const x = (index: number) => labels.length === 1 ? 368 : 46 + (index / (labels.length - 1)) * 640;
  const y = (value: number) => 214 - ((value - low) / span) * 178;
  return (
    <div className="chart-wrap">
      <svg className="line-chart" viewBox="0 0 720 250" role="img" aria-label="Generated synthetic turnover and model forecast">
        {[0, 1, 2, 3].map((grid) => <line key={grid} x1="44" x2="690" y1={28 + grid * 58} y2={28 + grid * 58} className="chart-grid" />)}
        {lines.map((line) => {
          const segments: string[][] = [];
          line.values.forEach((value, index) => {
            if (value === null || !Number.isFinite(value)) {
              if (segments.at(-1)?.length) segments.push([]);
              return;
            }
            const point = `${x(index)},${y(value)}`;
            const current = segments.at(-1);
            if (current?.length) current.push(point);
            else segments.push([point]);
          });
          return segments.flatMap((segment, index) => segment.length === 1
            ? [<circle key={`${line.label}-${index}`} cx={segment[0].split(",")[0]} cy={segment[0].split(",")[1]} r="3.5" fill={line.color} />]
            : [<polyline key={`${line.label}-${index}`} points={segment.join(" ")} fill="none" stroke={line.color} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />]);
        })}
        <text x="46" y="242" className="chart-axis">{labels[0]}</text>
        <text x="690" y="242" className="chart-axis" textAnchor="end">{labels.at(-1)}</text>
        <text x="12" y="30" className="chart-axis">{number(high)}</text>
        <text x="12" y="214" className="chart-axis">{number(low)}</text>
      </svg>
      <div className="chart-legend">{lines.map((line) => <span key={line.label}><i style={{ backgroundColor: line.color }} />{line.label}</span>)}</div>
    </div>
  );
}

function StoreSelect({ stores, value, onChange }: { stores: Catalog["stores"]; value: number; onChange: (value: number) => void }) {
  return <label>Store<select aria-label="Store" value={value} onChange={(event) => onChange(Number(event.target.value))}>{stores.map((store) => <option key={store.store_id} value={store.store_id}>{store.name}</option>)}</select></label>;
}

function Notice({ children }: { children: ReactNode }) {
  return <div className="notice-line"><span className="notice-icon">i</span><span>{children}</span></div>;
}

function IndependentDemoApp() {
  const [active, setActive] = useState<Screen>("overview");
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [monitoring, setMonitoring] = useState<Monitoring | null>(null);
  const [monitoringBlock, setMonitoringBlock] = useState(0);
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [storeId, setStoreId] = useState(101);
  const [historyDays, setHistoryDays] = useState(84);
  const [horizon, setHorizon] = useState(14);
  const [promoEnabled, setPromoEnabled] = useState(false);
  const [closeSundays, setCloseSundays] = useState(true);
  const [forecast, setForecast] = useState<ForecastResult | null>(null);
  const [completedHorizons, setCompletedHorizons] = useState(0);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [inventory, setInventory] = useState<InventoryResult | null>(null);
  const [leadTime, setLeadTime] = useState(3);
  const [reviewPeriod, setReviewPeriod] = useState(7);
  const [initialInventory, setInitialInventory] = useState(10000);
  const [bufferPct, setBufferPct] = useState(10);
  const forecastGeneration = useRef(0);
  const forecastController = useRef<AbortController | null>(null);

  function invalidateForecast(): void {
    forecastGeneration.current += 1;
    forecastController.current?.abort();
    forecastController.current = null;
    setRunning(false);
    setForecast(null);
    setInventory(null);
    setCompletedHorizons(0);
    setError(null);
  }

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      getJson<Catalog>("/api/v1/catalog", { signal: controller.signal }),
      getJson<Comparison>("/api/v1/model-comparison", { signal: controller.signal }),
      getJson<Monitoring>("/api/v1/monitoring/replay", { signal: controller.signal }),
    ]).then(([profile, modelComparison, replay]) => {
      setCatalog(profile);
      setComparison(modelComparison);
      setMonitoring(replay);
      setStoreId(profile.stores[0]?.store_id ?? 101);
    }).catch((reason: Error) => {
      if (!controller.signal.aborted) setApiError(reason.message);
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!catalog) return;
    const controller = new AbortController();
    setHistory([]);
    const params = new URLSearchParams({
      store_id: String(storeId),
      start_date: catalog.history.start_date,
      end_date: catalog.history.end_date,
    });
    void getJson<{ rows: HistoryRow[] }>(`/api/v1/history?${params}`, { signal: controller.signal })
      .then((result) => setHistory(result.rows))
      .catch((reason: Error) => { if (!controller.signal.aborted) setApiError(reason.message); });
    return () => controller.abort();
  }, [catalog, storeId]);

  useEffect(() => {
    forecastGeneration.current += 1;
    forecastController.current?.abort();
    forecastController.current = null;
    setForecast(null);
    setInventory(null);
    setCompletedHorizons(0);
    setError(null);
    setRunning(false);
  }, [storeId, horizon, promoEnabled, closeSundays]);

  useEffect(() => {
    if (!catalog || !forecast?.points.length) return;
    const controller = new AbortController();
    let live = true;
    void getJson<InventoryResult>("/api/v1/inventory/recalculate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        forecast_values: forecast.points.map((point) => point.raw_forecast),
        lead_time_days: leadTime,
        review_period_days: reviewPeriod,
        initial_inventory_value: initialInventory,
        safety_buffer_pct: bufferPct,
      }),
    }).then((result) => { if (live) setInventory(result); })
      .catch((reason: Error) => { if (live && !controller.signal.aborted) setError(reason.message); });
    return () => { live = false; controller.abort(); };
  }, [catalog, forecast, leadTime, reviewPeriod, initialInventory, bufferPct]);

  async function runForecast(): Promise<ForecastResult | null> {
    if (!catalog) return null;
    forecastController.current?.abort();
    const controller = new AbortController();
    forecastController.current = controller;
    const generation = forecastGeneration.current + 1;
    forecastGeneration.current = generation;
    setRunning(true);
    setError(null);
    setForecast(null);
    setInventory(null);
    setCompletedHorizons(0);
    const openSchedule = Array.from({ length: horizon }, (_, index) => {
      const day = new Date(`${catalog.forecast_origin}T00:00:00Z`);
      day.setUTCDate(day.getUTCDate() + index + 1);
      return closeSundays && day.getUTCDay() === 0 ? 0 : 1;
    });
    const promoPlan = Array.from({ length: horizon }, () => promoEnabled ? 1 : 0);
    try {
      const response = await fetch(`${API_BASE}/api/v1/on-demand/forecast/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({ store_id: storeId, horizon_days: horizon, promo_plan: promoPlan, open_schedule: openSchedule }),
      });
      if (!response.ok || !response.body) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(payload?.detail ?? `Forecast request failed (${response.status})`);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = "";
      let finalResult: ForecastResult | null = null;
      while (true) {
        const { done, value } = await reader.read();
        pending += decoder.decode(value, { stream: !done });
        const lines = pending.split("\n");
        pending = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line) as StreamEvent;
          if (forecastGeneration.current !== generation) return null;
          if (event.event === "horizon_completed") setCompletedHorizons(event.horizon ?? 0);
          if (event.event === "forecast_result" && event.result) {
            finalResult = event.result;
            setForecast(event.result);
          }
          if (event.event === "error") throw new Error(event.error?.message ?? "The inference stream failed.");
        }
        if (done) break;
      }
      if (forecastGeneration.current !== generation) return null;
      if (!finalResult) throw new Error("The API stream ended without a forecast result.");
      return finalResult;
    } catch (reason) {
      if (!controller.signal.aborted && forecastGeneration.current === generation) {
        setError(reason instanceof Error ? reason.message : "The forecast request failed.");
      }
      return null;
    } finally {
      if (forecastGeneration.current === generation) setRunning(false);
    }
  }

  const visibleHistory = useMemo(() => history.slice(-historyDays), [history, historyDays]);
  const weekdaySummary = useMemo(() => {
    const groups = new Map<string, { total: number; count: number }>();
    for (const row of history) {
      if (!row.synthetic_open) continue;
      const weekday = new Date(`${row.date}T00:00:00Z`).toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" });
      const group = groups.get(weekday) ?? { total: 0, count: 0 };
      group.total += row.turnover_value;
      group.count += 1;
      groups.set(weekday, group);
    }
    return ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
      .map((weekday) => ({ weekday, mean: (groups.get(weekday)?.total ?? 0) / Math.max(1, groups.get(weekday)?.count ?? 0) }));
  }, [history]);
  const title = titleFor(active);
  const metrics = comparison?.overall_metrics;
  const modelMetrics = metrics?.synthetic_lightgbm;
  const referenceMetrics = metrics?.weekly_reference;
  const selectedReplayBlock = monitoring?.blocks[monitoringBlock] ?? monitoring?.blocks[0];

  if (!catalog) {
    return <div className="app-shell"><main className="main-area"><div className="content-area"><PageHeader kicker="PUBLIC DEMONSTRATION" title="Loading the independent profile" text={apiError ?? "Connecting to the generated profile and trained model…"} /><div className="state-message">{apiError ? <><strong>API unavailable</strong><span>{apiError}</span></> : <><span className="spinner" />Verifying model and generated history…</>}</div></div></main></div>;
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark">R</div><div><strong>ROSSMANN</strong><span>Analytics Observatory</span></div></div>
        <div className="side-caption">WORKSPACE</div>
        <nav aria-label="Main navigation">{navItems.map((item) => <button key={item.id} className={`nav-button ${active === item.id ? "active" : ""}`} onClick={() => setActive(item.id)}><span className="nav-mark">{item.mark}</span><span>{item.label}</span>{active === item.id && <span className="nav-active-dot" />}</button>)}</nav>
        <div className="sidebar-bottom"><div className="connection connected"><span />Public demo API ready</div><div className="side-caption">PROFILE</div><div className="cutoff-label">Synthetic · origin {catalog.forecast_origin}</div></div>
      </aside>
      <main className="main-area">
        <header className="topbar"><div className="breadcrumbs"><span>Rossmann Observatory</span><b>/</b><strong>{title}</strong></div><div className="topbar-right"><span className="scope-pill">Independent synthetic profile</span><span className="avatar">DEMO</span></div></header>
        <div className="content-area">
          {active === "overview" && <>
            <PageHeader kicker="PUBLIC DEMONSTRATION · GENERATED CONTENT" title="Explore a trained forecast, end to end." text="A separate artificial retail-like panel demonstrates data exploration, recursive LightGBM inference, value-based inventory arithmetic and a synthetic monitoring replay." action={<span className="status-badge muted"><span />Not Rossmann evidence</span>} />
            <div className="metric-grid"><Metric label="Generated stores" value={String(catalog.stores.length)} detail="Artificial store identifiers only" /><Metric label="Generated history" value={number(catalog.history.daily_rows)} detail={`${catalog.history.start_date} to ${catalog.history.end_date}`} tone="violet" /><Metric label="Trained LightGBM trees" value={String(catalog.model.num_trees)} detail={`${number(catalog.model.training_rows)} synthetic training rows`} tone="green" /><Metric label="Forecast horizon" value="H1–H14" detail="Recursive, request-time inference" tone="amber" /></div>
            <div className="two-column-grid overview-grid"><Panel title="Seven interactive screens" eyebrow="PUBLIC DEMO CAPABILITIES"><div className="workflow-steps">{navItems.map((item) => <div className="workflow-step" key={item.id}><span>{item.mark}</span><div><strong>{item.label}</strong><small>{item.id === "forecast" ? "Trained model · actual NDJSON progress" : item.id === "inventory" ? "Recalculates from user assumptions" : item.id === "monitoring" ? "Generated walk-forward replay" : "Generated panel and explicitly scoped evidence"}</small></div><i /></div>)}</div></Panel><Panel title="Synthetic holdout comparison" eyebrow="GENERATED PANEL ONLY"><div className="result-highlight"><span>Independently trained model</span><strong>LightGBM · {number(modelMetrics?.eligible_open_rows)} open synthetic rows</strong><small>Fit cutoff {catalog.model.training_cutoff} · no Rossmann data</small></div><div className="result-row"><span>LightGBM MAE</span><b>{number(modelMetrics?.mae, 1)}</b></div><div className="result-row"><span>Weekly reference MAE</span><b>{number(referenceMetrics?.mae, 1)}</b></div><div className="result-row"><span>LightGBM WAPE</span><b>{number(modelMetrics ? modelMetrics.wape * 100 : null, 1)}%</b></div><p className="note-box">These generated holdout metrics describe only the artificial panel. They are not Rossmann accuracy or a course result.</p></Panel></div>
            <Notice>All history, trained weights and replay results are generated for this demonstration. Instructor acceptance of this profile as a course substitute has not been established.</Notice>
          </>}

          {active === "data" && <>
            <PageHeader kicker="DATA EXPLORER" title="Browse generated store history." text="Select a synthetic store and date window. The API exposes only the declared generated profile." action={<span className="model-chip">No source data</span>} />
            <Panel title="History controls" eyebrow="GENERATED PROFILE"><div className="control-row"><StoreSelect stores={catalog.stores} value={storeId} onChange={(value) => { invalidateForecast(); setStoreId(value); }} /><label>Visible days<select aria-label="Visible days" value={historyDays} onChange={(event) => setHistoryDays(Number(event.target.value))}><option value={28}>Last 28 days</option><option value={84}>Last 84 days</option><option value={365}>Last 365 days</option><option value={800}>Full profile</option></select></label><span className="result-meta"><span>{visibleHistory.length} rows · {visibleHistory[0]?.date ?? "—"} to {visibleHistory.at(-1)?.date ?? "—"}</span></span></div></Panel>
            <Panel title={`Synthetic store ${storeId} · generated turnover`} eyebrow="HISTORICAL DATA EXPLORATION"><DemoChart labels={visibleHistory.map((row) => row.date.slice(5))} lines={[{ label: "Generated turnover value", color: "#2875e7", values: visibleHistory.map((row) => row.turnover_value) }]} /><div className="table-wrap"><table><thead><tr><th>Date</th><th>Turnover value</th><th>Generated open</th><th>Generated promotion</th></tr></thead><tbody>{visibleHistory.slice(-14).map((row) => <tr key={row.date}><td>{row.date}</td><td>{number(row.turnover_value, 1)}</td><td>{row.synthetic_open ? "Open" : "Closed"}</td><td>{row.synthetic_promo ? "Promo" : "None"}</td></tr>)}</tbody></table></div></Panel>
            <Notice>Every row is generated artificial content. It is not observed Rossmann Sales, customer data, store metadata or a physical demand measure.</Notice>
          </>}

          {active === "eda" && <>
            <PageHeader kicker="EDA EXPLORER" title="Inspect generated calendar patterns." text="Descriptive summaries recalculate from the selected synthetic history. They do not support causal or Rossmann population claims." />
            <Panel title="Store and support" eyebrow="GENERATED DATA"><div className="control-row"><StoreSelect stores={catalog.stores} value={storeId} onChange={(value) => { invalidateForecast(); setStoreId(value); }} /><span className="result-meta"><span>{history.length} generated calendar rows · {history.filter((row) => row.synthetic_open === 1).length} generated open rows</span></span></div></Panel>
            <div className="metric-grid"><Metric label="Mean open-day value" value={number(history.filter((row) => row.synthetic_open).reduce((sum, row) => sum + row.turnover_value, 0) / Math.max(1, history.filter((row) => row.synthetic_open).length), 1)} detail="Generated turnover units" /><Metric label="Generated promotion days" value={String(history.filter((row) => row.synthetic_promo).length)} detail="Artificial schedule" tone="violet" /><Metric label="Generated closures" value={String(history.filter((row) => row.synthetic_open === 0).length)} detail="Artificial Sunday closure rule" tone="amber" /><Metric label="Source rows" value="0" detail="No Rossmann rows included" tone="green" /></div>
            <Panel title="Mean generated turnover by weekday" eyebrow="DESCRIPTIVE SYNTHETIC PATTERN"><DemoChart labels={weekdaySummary.map((item) => item.weekday.slice(0, 3))} lines={[{ label: "Mean generated open-day value", color: "#2d8d71", values: weekdaySummary.map((item) => item.mean) }]} /><div className="table-wrap"><table><thead><tr><th>Weekday</th><th>Mean generated value</th></tr></thead><tbody>{weekdaySummary.map((item) => <tr key={item.weekday}><td>{item.weekday}</td><td>{number(item.mean, 1)}</td></tr>)}</tbody></table></div></Panel>
            <Notice>The generator deliberately creates weekday, trend, seasonal and promotion patterns. The screen is a user-interface demonstration, not evidence about real stores.</Notice>
          </>}

          {active === "forecast" && <>
            <PageHeader kicker="FORECAST LAB" title="Run recursive LightGBM inference." text="The API loads a separately trained synthetic model, rebuilds lag features with earlier predictions, and streams each completed horizon." action={<span className="model-chip">{catalog.model.model_id}</span>} />
            <div className="two-column-grid forecast-grid"><Panel title="Inference plan" eyebrow="ON-DEMAND REQUEST"><div className="form-grid"><StoreSelect stores={catalog.stores} value={storeId} onChange={(value) => { invalidateForecast(); setStoreId(value); }} /><label>Horizon<select aria-label="Horizon" value={horizon} onChange={(event) => { invalidateForecast(); setHorizon(Number(event.target.value)); }}>{Array.from({ length: 14 }, (_, index) => index + 1).map((day) => <option key={day} value={day}>H1–H{day}</option>)}</select></label></div><label className="demo-check"><input type="checkbox" checked={promoEnabled} onChange={(event) => { invalidateForecast(); setPromoEnabled(event.target.checked); }} /> Plan a synthetic promotion on each forecast day</label><label className="demo-check"><input type="checkbox" checked={closeSundays} onChange={(event) => { invalidateForecast(); setCloseSundays(event.target.checked); }} /> Route planned Sundays to zero after raw inference</label><button className="primary-button wide-button" disabled={running} onClick={() => void runForecast()}>{running ? "Forecast running…" : "Generate synthetic forecast"}</button><p className="assumption-note">Origin: {catalog.forecast_origin}. Promotion and planned-open inputs are artificial user assumptions. Neither planned-open nor routed values enter model features.</p></Panel><Panel title="Backend progress" eyebrow="ACTUAL STREAM EVENTS"><div className="pipeline-top"><strong>{running ? "inference running" : forecast ? "inference complete" : "ready"}</strong><span>{completedHorizons} / {horizon}</span></div><div className="progress-track"><div className="progress-value" style={{ width: `${Math.min(100, completedHorizons / horizon * 100)}%` }} /></div><div className="horizon-progress"><div className="horizon-count">{completedHorizons}<span> / {horizon}</span></div><small>Horizon predictions emitted by the API</small></div>{error && <div className="inline-error" role="alert">{error}</div>}<p className="small-note">Only events received from the current request update this screen. Changing Store, horizon or assumptions cancels the prior request.</p></Panel></div>
            {forecast && <Panel title="Forecast result" eyebrow="ACTUAL MODEL INFERENCE"><div className="result-meta"><span>Store · {forecast.store_id}</span><span>Model · {forecast.model.model_id}</span><span>Fit cutoff · {forecast.model.training_cutoff}</span><span>Origin · {forecast.forecast_origin}</span><span>Mode · recursive on demand</span></div><DemoChart labels={[...history.slice(-28).map((row) => row.date.slice(5)), ...forecast.points.map((point) => point.date.slice(5))]} lines={[{ label: "Generated history", color: "#9db0c6", values: [...history.slice(-28).map((row) => row.turnover_value), ...forecast.points.map(() => null)] }, { label: "Raw recursive forecast", color: "#2875e7", values: [...history.slice(-28).map(() => null), ...forecast.points.map((point) => point.raw_forecast)] }, { label: "Operational route", color: "#2d8d71", values: [...history.slice(-28).map(() => null), ...forecast.points.map((point) => point.operational_forecast)] }]} /><div className="table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Raw model output</th><th>Planned open</th><th>Operational value</th><th>Uncertainty</th></tr></thead><tbody>{forecast.points.map((point) => <tr key={point.date}><td>H{point.horizon}</td><td>{point.date}</td><td>{number(point.raw_forecast, 1)}</td><td>{point.open_schedule === null ? "Unknown" : point.open_schedule ? "Open" : "Closed"}</td><td>{point.operational_forecast === null ? "Unknown" : number(point.operational_forecast, 1)}</td><td>Unavailable</td></tr>)}</tbody></table></div><Notice>Forecast uncertainty is unavailable because this independent model has no empirical uncertainty calibration.</Notice></Panel>}
          </>}

          {active === "comparison" && <>
            <PageHeader kicker="MODEL COMPARISON" title="Review the generated holdout replay." text="A frozen synthetic LightGBM model is compared with a weekly reference on generated open-day values. This is independent demo evidence only." />
            <div className="metric-grid"><Metric label="LightGBM MAE" value={number(modelMetrics?.mae, 1)} detail={`${number(modelMetrics?.eligible_open_rows)} generated open rows`} /><Metric label="Weekly reference MAE" value={number(referenceMetrics?.mae, 1)} detail="Recursive seven-day carry-forward" tone="violet" /><Metric label="LightGBM RMSE" value={number(modelMetrics?.rmse, 1)} detail="Synthetic holdout only" tone="green" /><Metric label="LightGBM WAPE" value={number(modelMetrics ? modelMetrics.wape * 100 : null, 1)} detail="Generated open-day values" tone="amber" /></div>
            <Panel title="Walk-forward synthetic blocks" eyebrow={`MODEL FIT CUTOFF ${catalog.model.training_cutoff}`}><div className="table-wrap"><table><thead><tr><th>Origin</th><th>Target period</th><th>LightGBM MAE</th><th>Weekly reference MAE</th><th>LightGBM WAPE</th><th>Generated rows</th></tr></thead><tbody>{comparison?.blocks.map((block) => <tr key={block.block_id}><td>{block.origin}</td><td>{block.start_date} to {block.end_date}</td><td>{number(block.metrics.synthetic_lightgbm.mae, 1)}</td><td>{number(block.metrics.weekly_reference.mae, 1)}</td><td>{number(block.metrics.synthetic_lightgbm.wape * 100, 1)}%</td><td>{number(block.metrics.synthetic_lightgbm.eligible_open_rows)}</td></tr>)}</tbody></table></div><p className="small-note">{comparison?.interpretation}</p></Panel>
            <Notice>The artificial panel's holdout results do not estimate Rossmann accuracy, select a course model, or support business savings claims.</Notice>
          </>}

          {active === "inventory" && <>
            <PageHeader kicker="INVENTORY SIMULATOR" title="Recalculate a value-based target." text="The existing forecast feeds a small transparent turnover-equivalent calculation. Change assumptions to trigger a new API calculation." />
            <div className="two-column-grid"><Panel title="Synthetic policy assumptions" eyebrow="USER INPUTS"><div className="form-grid"><StoreSelect stores={catalog.stores} value={storeId} onChange={(value) => { invalidateForecast(); setStoreId(value); }} /><label>Forecast horizon<select aria-label="Inventory horizon" value={horizon} onChange={(event) => { invalidateForecast(); setHorizon(Number(event.target.value)); }}><option value={7}>7 days</option><option value={14}>14 days</option></select></label><label>Lead time · days<input aria-label="Lead time days" type="number" min="0" max="14" value={leadTime} onChange={(event) => setLeadTime(Number(event.target.value))} /></label><label>Review period · days<input aria-label="Review period days" type="number" min="1" max="14" value={reviewPeriod} onChange={(event) => setReviewPeriod(Number(event.target.value))} /></label><label>Initial inventory value<input aria-label="Initial inventory value" type="number" min="0" step="100" value={initialInventory} onChange={(event) => setInitialInventory(Number(event.target.value))} /></label><label>Safety buffer · percent<input aria-label="Safety buffer percent" type="number" min="0" max="100" value={bufferPct} onChange={(event) => setBufferPct(Number(event.target.value))} /></label></div><button className="primary-button wide-button" disabled={running} onClick={() => void runForecast()}>{running ? "Forecast running…" : forecast?.store_id === storeId && forecast.horizon_days === horizon ? "Refresh forecast and inventory" : "Run forecast and recalculate"}</button><p className="assumption-note">Target value uses forecast turnover through min(H, lead time + review period), plus the stated buffer.</p></Panel><Panel title="Recalculated values" eyebrow="SYNTHETIC DEMONSTRATION"><div className="inventory-stats"><div><span>Protection window</span><b>{inventory ? `${inventory.protection_days} days` : "Run a forecast"}</b></div><div><span>Protection turnover</span><b>{number(inventory?.protection_turnover_value, 1)}</b></div><div><span>Target inventory value</span><b>{number(inventory?.target_inventory_value, 1)}</b></div><div><span>Initial inventory value</span><b>{number(inventory?.initial_inventory_value, 1)}</b></div><div><span>Replenishment value</span><b>{number(inventory?.replenishment_value, 1)}</b></div><div><span>Uncertainty buffer</span><b>Unavailable calibration</b></div></div>{error && <div className="inline-error" role="alert">{error}</div>}<p className="small-note">{inventory?.interpretation ?? "Run a forecast to calculate values from these assumptions."}</p></Panel></div>
            <Notice>These are simulated monetary turnover-equivalent values. They are not SKU quantities, physical stock, observed procurement, realized savings or a service guarantee.</Notice>
          </>}

          {active === "monitoring" && <>
            <PageHeader kicker="MONITORING CENTER" title="Replay synthetic validation blocks." text="Browse precomputed replay summaries from a model trained before the generated holdout windows. No live data feed or Rossmann monitoring is represented." action={<span className="model-chip">Generated replay</span>} />
            <Panel title="Replay selection" eyebrow="SYNTHETIC DATE BLOCKS"><div className="control-row"><label>Replay block<select aria-label="Replay block" value={monitoringBlock} onChange={(event) => setMonitoringBlock(Number(event.target.value))}>{monitoring?.blocks.map((block, index) => <option key={block.block_id} value={index}>{block.start_date} to {block.end_date}</option>)}</select></label><span className="result-meta"><span>Origin · {selectedReplayBlock?.origin ?? "Unavailable"}</span><span>Training cutoff · {monitoring?.training_cutoff ?? "Unavailable"}</span></span></div></Panel>
            <div className="metric-grid"><Metric label="Replay blocks" value={String(monitoring?.blocks.length ?? 0)} detail="Four chronological synthetic windows" /><Metric label="Model fit cutoff" value={monitoring?.training_cutoff ?? "Unavailable"} detail="Weights remain frozen across replay" tone="violet" /><Metric label="Selected block MAE" value={number(selectedReplayBlock?.metrics.synthetic_lightgbm.mae, 1)} detail={`${number(selectedReplayBlock?.metrics.synthetic_lightgbm.eligible_open_rows)} generated open rows`} tone="green" /><Metric label="Feature drift" value="Unavailable" detail="Generated replay has no production feed" tone="amber" /></div>
            <Panel title="Replay by date block" eyebrow="DESCRIPTIVE GENERATED EVIDENCE"><div className="table-wrap"><table><thead><tr><th>Origin</th><th>Window</th><th>LightGBM MAE</th><th>Weekly reference MAE</th><th>Change vs first block</th><th>Open rows</th></tr></thead><tbody>{monitoring?.blocks.map((block) => <tr key={block.block_id}><td>{block.origin}</td><td>{block.start_date} to {block.end_date}</td><td>{number(block.metrics.synthetic_lightgbm.mae, 1)}</td><td>{number(block.metrics.weekly_reference.mae, 1)}</td><td>{block.mae_change_vs_first_block_pct === null ? "Reference" : `${number(block.mae_change_vs_first_block_pct, 1)}%`}</td><td>{number(block.metrics.synthetic_lightgbm.eligible_open_rows)}</td></tr>)}</tbody></table></div><p className="small-note">{monitoring?.interpretation}</p></Panel>
            <Notice>This replay is generated synthetic validation. It is not an observed operational feed, Rossmann monitoring evidence, retraining trigger or production alert.</Notice>
          </>}
        </div>
        <footer className="footer-note">Independent generated demo · no Rossmann data · no empirical uncertainty or service guarantee</footer>
      </main>
    </div>
  );
}

export default IndependentDemoApp;
