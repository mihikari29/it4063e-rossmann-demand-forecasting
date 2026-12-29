import { useEffect, useState, type ReactNode } from "react";

const API_BASE = (import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000").replace(/\/$/, "");

type Screen = "overview" | "data" | "eda" | "forecast" | "comparison" | "inventory" | "monitoring";
type JsonRow = Record<string, unknown>;
type HistoryPoint = { date: string; sales: number };
type ForecastPoint = {
  date: string;
  horizon: number;
  raw_forecast: number | null;
  operational_forecast: number | null;
  forecast_available: boolean;
  open_schedule: number | null;
};
type ForecastResult = {
  state: string;
  mode: "precomputed" | "on_demand_recursive";
  model: { model_id: string; model_version: string; num_trees: number; predictor_contract: string };
  points: ForecastPoint[];
  uncertainty: { state: string; reason?: string };
  inventory_recommendation: { state: string; reason?: string };
};
type StreamEvent = { event: string; horizon?: number; result?: ForecastResult; error?: { message?: string } };
type ReplayPoint = {
  metric_scope: string;
  period: string;
  window_end_date: string;
  candidate_id: string;
  candidate_label: string;
  mae: number;
  rmse: number;
  mape: number;
  wape: number;
  eligible_rows: number;
};
type Replay = {
  dates: string[];
  start_date: string;
  end_date: string;
  performance: ReplayPoint[];
  alerts: JsonRow[];
  summary: {
    data_quality: JsonRow;
    distribution_monitoring: JsonRow;
    human_review_policy: JsonRow;
  };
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

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`);
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload?.error?.message ?? `Request failed (${response.status})`);
  }
  return payload as T;
}

function money(value: unknown, digits = 0): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Unavailable";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}

function percent(value: unknown, scale = 100): string {
  return typeof value === "number" && Number.isFinite(value) ? `${(value * scale).toFixed(1)}%` : "Unavailable";
}

function titleFor(screen: Screen): string {
  return navItems.find((item) => item.id === screen)?.label ?? "Overview";
}

function Panel({ title, eyebrow, children, className = "" }: { title: string; eyebrow?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      {eyebrow && <div className="eyebrow">{eyebrow}</div>}
      <h2>{title}</h2>
      {children}
    </section>
  );
}

function Metric({ label, value, detail, tone = "blue" }: { label: string; value: string; detail: string; tone?: string }) {
  return (
    <article className={`metric metric-${tone}`}>
      <div className="metric-label">{label}</div>
      <strong>{value}</strong>
      <small>{detail}</small>
    </article>
  );
}

function StatusMessage({ loading, error, empty, children }: { loading?: boolean; error?: string | null; empty?: boolean; children?: ReactNode }) {
  if (loading) return <div className="state-message"><span className="spinner" /> Loading verified local evidence…</div>;
  if (error) return <div className="state-message state-error"><strong>Could not load this view</strong><span>{error}</span><small>Check that the local FastAPI service is running.</small></div>;
  if (empty) return <div className="state-message">No supported records match these filters.</div>;
  return <>{children}</>;
}

function LineChart({ labels, lines, height = 260 }: { labels: string[]; lines: { label: string; color: string; values: (number | null)[] }[]; height?: number }) {
  const valid = lines.flatMap((line) => line.values.filter((value): value is number => value !== null && Number.isFinite(value)));
  if (!labels.length || !valid.length) return <div className="chart-empty">No supported chart values.</div>;
  const low = Math.min(...valid);
  const high = Math.max(...valid);
  const span = Math.max(1, high - low);
  const xFor = (index: number) => 46 + (index / Math.max(1, labels.length - 1)) * 640;
  const yFor = (value: number) => 218 - ((value - low) / span) * 180;
  return (
    <div className="chart-wrap">
      <svg className="line-chart" viewBox={`0 0 720 ${height}`} role="img" aria-label="Interactive view of supported time series">
        {[0, 1, 2, 3].map((grid) => {
          const y = 28 + grid * 60;
          return <line key={grid} x1="44" x2="690" y1={y} y2={y} className="chart-grid" />;
        })}
        {lines.map((line) => {
          const segments: string[][] = [];
          line.values.forEach((value, index) => {
            if (value === null || !Number.isFinite(value)) {
              if (segments.at(-1)?.length) segments.push([]);
              return;
            }
            const current = segments.at(-1);
            const point = `${xFor(index)},${yFor(value)}`;
            if (current?.length) current.push(point);
            else segments.push([point]);
          });
          return segments.filter((segment) => segment.length > 1).map((segment, index) => (
            <polyline key={`${line.label}-${index}`} points={segment.join(" ")} fill="none" stroke={line.color} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
          ));
        })}
        <text x="46" y="245" className="chart-axis">{labels[0]}</text>
        <text x="690" y="245" className="chart-axis" textAnchor="end">{labels.at(-1)}</text>
        <text x="14" y="30" className="chart-axis">{money(high, 0)}</text>
        <text x="14" y="218" className="chart-axis">{money(low, 0)}</text>
      </svg>
      <div className="chart-legend">
        {lines.map((line) => <span key={line.label}><i style={{ backgroundColor: line.color }} />{line.label}</span>)}
      </div>
    </div>
  );
}

function App() {
  const [active, setActive] = useState<Screen>("overview");
  const [apiReady, setApiReady] = useState<boolean | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getJson<{ status: string }>("/health/ready")
      .then((value) => { if (live) setApiReady(value.status === "ready"); })
      .catch((error: Error) => { if (live) { setApiReady(false); setApiError(error.message); } });
    return () => { live = false; };
  }, []);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">R</div>
          <div><strong>ROSSMANN</strong><span>Analytics Observatory</span></div>
        </div>
        <div className="side-caption">WORKSPACE</div>
        <nav aria-label="Main navigation">
          {navItems.map((item) => (
            <button key={item.id} className={`nav-button ${active === item.id ? "active" : ""}`} onClick={() => setActive(item.id)}>
              <span className="nav-mark">{item.mark}</span><span>{item.label}</span>
              {active === item.id && <span className="nav-active-dot" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className={`connection ${apiReady ? "connected" : "disconnected"}`}><span />{apiReady ? "Local API ready" : "Local API unavailable"}</div>
          {apiError && <small className="sidebar-error">{apiError}</small>}
          <div className="side-caption">DEVELOPMENT EVIDENCE</div>
          <div className="cutoff-label">Cutoff · 03 Jul 2015</div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs"><span>Rossmann</span><b>/</b><strong>{titleFor(active)}</strong></div>
          <div className="topbar-right"><span className="scope-pill">Local analytical workspace</span><span className="avatar">G13</span></div>
        </header>
        <div className="content-area">
          {active === "overview" && <Overview />}
          {active === "data" && <DataExplorer />}
          {active === "eda" && <EdaExplorer />}
          {active === "forecast" && <ForecastLab />}
          {active === "comparison" && <ModelComparison />}
          {active === "inventory" && <InventorySimulator />}
          {active === "monitoring" && <MonitoringCenter />}
        </div>
        <footer className="footer-note">Sales is monetary turnover · analytical results are development-only · no July holdout outcomes</footer>
      </main>
    </div>
  );
}

function PageHeader({ kicker, title, text, action }: { kicker: string; title: string; text: string; action?: ReactNode }) {
  return <div className="page-header"><div><div className="eyebrow">{kicker}</div><h1>{title}</h1><p>{text}</p></div>{action}</div>;
}

function Overview() {
  return (
    <>
      <PageHeader kicker="BUSINESS ANALYTICS · GROUP 13" title="Forecast turnover with a clear view of risk." text="A Store-by-date Sales forecasting study, paired with bounded synthetic inventory decision support. Sales are monetary turnover, not SKU demand or physical units." action={<span className="status-badge"><span />Development results verified</span>} />
      <div className="metric-grid">
        <Metric label="LightGBM MAE" value="$871" detail="38,553 common eligible rows" />
        <Metric label="LightGBM RMSE" value="$1,351" detail="Supplementary error measure" tone="violet" />
        <Metric label="LightGBM WAPE" value="12.1%" detail="Observed source Open = 1" tone="green" />
        <Metric label="Forecast horizon" value="14 days" detail="Recursive, calendar-day path" tone="amber" />
      </div>
      <div className="overview-grid">
        <Panel title="From source to decision" eyebrow="ANALYTICAL WORKFLOW" className="workflow-panel">
          <div className="workflow-steps">
            {[
              ["01", "Business scope", "Store × Date monetary Sales"],
              ["02", "Explore & validate", "Development data through 03 Jul 2015"],
              ["03", "Compare forecasts", "Seasonal Naive · Holt–Winters · LightGBM"],
              ["04", "Simulate decisions", "Synthetic turnover and inventory assumptions"],
            ].map(([number, name, detail]) => <div className="workflow-step" key={number}><span>{number}</span><div><strong>{name}</strong><small>{detail}</small></div><i /></div>)}
          </div>
        </Panel>
        <Panel title="Model result" eyebrow="COMMON DEVELOPMENT POPULATION" className="result-panel">
          <div className="result-highlight"><span>Selected frozen candidate</span><strong>Global LightGBM</strong><small>29 predictors · 180 trees · fit origin 19 Jun 2015</small></div>
          <div className="result-row"><span>Seasonal Naive MAE</span><b>$1,681</b></div>
          <div className="result-row"><span>Holt–Winters MAE</span><b>$1,282</b></div>
          <div className="result-row"><span>LightGBM MAE</span><b className="positive">$871</b></div>
          <p className="note-box">Metadata strata are retrospective. The SchoolHoliday=1 subgroup retains an unfavorable LightGBM result versus Seasonal Naive.</p>
        </Panel>
      </div>
      <div className="notice-line"><span className="notice-icon">i</span><span>Inventory outputs are synthetic monetary simulations. They do not establish physical stock, actual Rossmann operations, service guarantees, or realized savings.</span></div>
    </>
  );
}

function DataExplorer() {
  const [storeId, setStoreId] = useState(1);
  const [startDate, setStartDate] = useState("2015-05-23");
  const [endDate, setEndDate] = useState("2015-06-19");
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [store, setStore] = useState<JsonRow | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadData() {
    setLoading(true); setError(null);
    try {
      const query = new URLSearchParams({ store_id: String(storeId), start_date: startDate, end_date: endDate });
      const [historyResult, catalogResult] = await Promise.all([
        getJson<{ rows: HistoryPoint[] }>(`/api/v1/inference/history?${query}`),
        getJson<{ rows: JsonRow[] }>(`/api/v1/inference/store-catalog?store_id=${storeId}`),
      ]);
      setHistory(historyResult.rows); setStore(catalogResult.rows[0] ?? null);
    } catch (cause) { setError((cause as Error).message); }
    finally { setLoading(false); }
  }

  useEffect(() => { void loadData(); }, []);
  const labels = history.map((point) => point.date);
  return (
    <>
      <PageHeader kicker="DATA EXPLORER" title="Inspect the supported Store history." text="Browse origin-censored Sales and static Store metadata. Future outcomes and Customers are not returned by this view." />
      <Panel title="Store and date window" eyebrow="FILTERS" className="filters-panel">
        <div className="control-row">
          <label>Store ID<input type="number" min="1" max="1115" value={storeId} onChange={(event) => setStoreId(Number(event.target.value))} /></label>
          <label>Start date<input type="date" min="2013-01-01" max="2015-06-19" value={startDate} onChange={(event) => setStartDate(event.target.value)} /></label>
          <label>End date<input type="date" min="2013-01-01" max="2015-06-19" value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label>
          <button className="primary-button" onClick={() => void loadData()} disabled={loading}>Load Store data</button>
        </div>
      </Panel>
      <div className="two-column-grid">
        <Panel title="Observed Sales" eyebrow="HISTORICAL MONETARY TURNOVER">
          <StatusMessage loading={loading} error={error} empty={!loading && !error && history.length === 0}>
            <LineChart labels={labels} lines={[{ label: "Observed Sales", color: "#2875e7", values: history.map((point) => point.sales) }]} />
            <div className="table-wrap"><table><thead><tr><th>Date</th><th>Sales</th></tr></thead><tbody>{history.slice(-12).map((point) => <tr key={point.date}><td>{point.date}</td><td>${money(point.sales)}</td></tr>)}</tbody></table></div>
          </StatusMessage>
        </Panel>
        <Panel title="Static Store context" eyebrow="SUPPORTED CATALOG">
          <StatusMessage loading={loading} error={error} empty={!store}>
            {store && <div className="detail-list">{[
              ["Store type", store.StoreType], ["Assortment", store.Assortment], ["Competition distance", store.CompetitionDistance], ["Promo2", store.Promo2], ["Promo2 interval", store.PromoInterval], ["Promo2 start week", store.Promo2SinceWeek], ["Promo2 start year", store.Promo2SinceYear],
            ].map(([label, value]) => <div key={String(label)}><span>{String(label)}</span><strong>{value === null || value === undefined ? "Missing in source" : String(value)}</strong></div>)}</div>}
            <p className="small-note">A source snapshot does not prove these fields were available at every historical forecast origin.</p>
          </StatusMessage>
        </Panel>
      </div>
    </>
  );
}

function EdaExplorer() {
  const [storeId, setStoreId] = useState(1);
  const [component, setComponent] = useState("ObservedSales");
  const [dimension, setDimension] = useState("SchoolHoliday");
  const [stl, setStl] = useState<JsonRow | null>(null);
  const [scenarios, setScenarios] = useState<JsonRow[]>([]);
  const [synthetic, setSynthetic] = useState<JsonRow | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setLoading(true); setError(null);
    Promise.all([
      getJson<JsonRow>(`/api/v1/eda/stl?store_id=${storeId}`),
      getJson<{ rows: JsonRow[] }>(`/api/v1/eda/metadata-scenarios?dimension=${dimension}&scope=pooled&limit=100`),
      getJson<JsonRow>("/api/v1/eda/synthetic-context"),
    ]).then(([stlResult, scenarioResult, syntheticResult]) => {
      if (live) { setStl(stlResult); setScenarios(scenarioResult.rows); setSynthetic(syntheticResult); }
    }).catch((cause: Error) => { if (live) setError(cause.message); }).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [storeId, dimension]);

  const stlRows = (stl?.rows as JsonRow[] | undefined) ?? [];
  const syntheticCrossTab = (synthetic?.cross_tab as JsonRow[] | undefined) ?? [];
  const notWeatherSensitive = syntheticCrossTab.find(
    (row) => String(row.WeatherSensitive).toLowerCase() === "false",
  );
  const weatherSensitive = syntheticCrossTab.find(
    (row) => String(row.WeatherSensitive).toLowerCase() === "true",
  );
  const valueKeys = stlRows.map((row) => String(row.Date));
  const selectedValues = stlRows.map((row) => typeof row[component] === "number" ? row[component] as number : null);
  const observedValues = stlRows.map((row) => typeof row.ObservedSales === "number" ? row.ObservedSales as number : null);
  const autocorrelation = stl?.autocorrelation as JsonRow | undefined;
  const acfRows = (autocorrelation?.rows as JsonRow[] | undefined) ?? [];
  const outlierScreen = stl?.residual_outlier_screen as JsonRow | undefined;
  const outlierCandidates = (outlierScreen?.candidates as JsonRow[] | undefined) ?? [];
  return (
    <>
      <PageHeader kicker="EDA EXPLORER" title="See weekly structure and supported scenarios." text="Robust STL, autocorrelation and a residual review screen use actual development Sales through 03 Jul 2015. Metadata groups and synthetic context keep their evidence labels." />
      <div className="two-column-grid eda-grid">
        <Panel title="Robust weekly STL" eyebrow="ACTUAL DEVELOPMENT DATA · PERIOD 7">
          <div className="control-row compact">
            <label>Store<select value={storeId} onChange={(event) => setStoreId(Number(event.target.value))}><option value="1">Store 1</option><option value="2">Store 2</option><option value="3">Store 3</option></select></label>
            <label>Component<select value={component} onChange={(event) => setComponent(event.target.value)}><option value="ObservedSales">Observed Sales</option><option value="Trend">Trend</option><option value="Seasonal">Seasonal</option><option value="Residual">Residual</option></select></label>
          </div>
          <StatusMessage loading={loading} error={error} empty={!loading && !error && !stlRows.length}>
            <LineChart labels={valueKeys} lines={[{ label: "Observed Sales", color: "#9db0c6", values: observedValues }, { label: component, color: "#2875e7", values: selectedValues }]} />
            <p className="small-note">{String(stl?.start_date)} → {String(stl?.end_date)} · {String(stl?.observations)} contiguous observations · retrospective description, not a forecast.</p>
          </StatusMessage>
        </Panel>
        <Panel title="Metadata scenario comparison" eyebrow="RETROSPECTIVE GROUPS">
          <div className="control-row compact"><label>Dimension<select value={dimension} onChange={(event) => setDimension(event.target.value)}><option>SchoolHoliday</option><option>Promo</option><option>StoreType</option><option>Assortment</option><option>StateHoliday</option></select></label></div>
          <StatusMessage loading={loading} error={error} empty={!loading && !error && !scenarios.length}>
            <div className="table-wrap"><table><thead><tr><th>Group</th><th>Model</th><th>Rows</th><th>MAE</th></tr></thead><tbody>{scenarios.map((row, index) => <tr key={`${String(row.level_value)}-${String(row.candidate_id)}-${index}`}><td>{String(row.level_value || "All")}</td><td>{String(row.candidate_id)}</td><td>{money(row.n)}</td><td>${money(row.mae, 1)}</td></tr>)}</tbody></table></div>
            <p className="small-note">Rows are exact-key development results through 03 Jul 2015. These conditional groups are not causal effects.</p>
          </StatusMessage>
        </Panel>
      </div>
      <Panel title="Synthetic Store-context exploration" eyebrow="F02 · SEED 4209">
        <StatusMessage loading={loading} error={error} empty={!synthetic}>
          <div className="synthetic-stats"><Metric label="Synthetic Stores" value={money(synthetic?.store_count)} detail="One row per Store · IDs 1–1,115" tone="violet" /><Metric label="Neither flag" value={money(notWeatherSensitive?.PerishableFalse)} detail="Weather-insensitive and non-perishable" /><Metric label="Perishable only" value={money(notWeatherSensitive?.PerishableTrue)} detail="Synthetic assumption" tone="amber" /><Metric label="Weather-sensitive only" value={money(weatherSensitive?.PerishableFalse)} detail="Synthetic assumption" tone="green" /><Metric label="Both flags" value={money(weatherSensitive?.PerishableTrue)} detail="Synthetic assumption" tone="violet" /></div>
          <p className="small-note">Synthetic fields are illustrative assumptions, not observed Rossmann attributes. The cross-tab totals 1,115 Stores.</p>
        </StatusMessage>
      </Panel>
      <div className="two-column-grid">
        <Panel title="Observed Sales autocorrelation" eyebrow="LAG PEARSON CORRELATION">
          <StatusMessage loading={loading} error={error} empty={!loading && !error && !acfRows.length}>
            <LineChart labels={acfRows.map((row) => `L${String(row.lag)}`)} lines={[{ label: "ACF", color: "#6d5ee8", values: acfRows.map((row) => typeof row.autocorrelation === "number" ? row.autocorrelation : null) }]} height={220} />
            <p className="small-note">Computed from 112 contiguous development observations. Trend and weekly structure remain in the series, so these values are descriptive and are not a residual-independence test.</p>
          </StatusMessage>
        </Panel>
        <Panel title="STL residual review candidates" eyebrow="TUKEY 1.5-IQR SCREEN">
          <StatusMessage loading={loading} error={error} empty={!loading && !error && !outlierScreen}>
            <div className="metric-grid three-metrics"><Metric label="Review candidates" value={money(outlierScreen?.candidate_count)} detail="No observations removed" tone="amber" /><Metric label="Lower fence" value={money(outlierScreen?.lower_fence, 1)} detail="Residual value" /><Metric label="Upper fence" value={money(outlierScreen?.upper_fence, 1)} detail="Residual value" tone="violet" /></div>
            {outlierCandidates.length ? <div className="table-wrap"><table><thead><tr><th>Date</th><th>Observed Sales</th><th>STL residual</th><th>Direction</th></tr></thead><tbody>{outlierCandidates.map((row, index) => <tr key={`${String(row.Date)}-${index}`}><td>{String(row.Date)}</td><td>{money(row.ObservedSales, 1)}</td><td>{money(row.Residual, 1)}</td><td>{String(row.Direction)}</td></tr>)}</tbody></table></div> : <p className="small-note">No residuals crossed the displayed fences for this Store.</p>}
            <p className="small-note">The Tukey screen flags values for review only; it does not classify source Sales as errors.</p>
          </StatusMessage>
        </Panel>
      </div>
      <div className="notice-line"><span className="notice-icon">i</span><span>Promotion, holiday, StoreType and Assortment comparisons are shown in the retrospective metadata table. They describe conditional groups and do not estimate causal effects.</span></div>
    </>
  );
}

function ForecastLab() {
  const [storeId, setStoreId] = useState(1);
  const [horizon, setHorizon] = useState(14);
  const [mode, setMode] = useState<"precomputed" | "on_demand_recursive">("on_demand_recursive");
  const [promo, setPromo] = useState(0);
  const [stateHoliday, setStateHoliday] = useState("0");
  const [schoolHoliday, setSchoolHoliday] = useState(0);
  const [open, setOpen] = useState("1");
  const [events, setEvents] = useState<StreamEvent[]>([]);
  const [forecast, setForecast] = useState<ForecastResult | null>(null);
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const completedHorizons = events.filter((event) => event.event === "horizon_completed").length;
  const savedLoaded = events.some((event) => event.event === "precomputed_issuance_loaded");
  const progress = savedLoaded || events.some((event) => event.event === "stream_completed") ? 100 : events.some((event) => event.event === "history_context_ready") ? 30 + Math.round((completedHorizons / horizon) * 65) : events.some((event) => event.event === "model_loaded") ? 20 : events.some((event) => event.event === "request_validated") ? 8 : 0;
  const activeStage = events.at(-1)?.event?.replaceAll("_", " ") ?? "Ready to run";

  async function generate() {
    setError(null); setForecast(null); setEvents([]); setRunning(true);
    try {
      if (mode === "precomputed") {
        const saved = await getJson<{
          state: string;
          points: {
            date: string;
            horizon: number;
            raw_forecast: number | null;
            operational_forecast: number | null;
            forecast_available: boolean;
            candidate_id: string;
          }[];
        }>(`/api/v1/forecasts?store_id=${storeId}&forecast_origin=2015-06-19`);
        const result: ForecastResult = {
          state: saved.state,
          mode: "precomputed",
          model: {
            model_id: saved.points[0]?.candidate_id ?? "phase7_saved_issuance",
            model_version: "phase7_saved_2015-06-19",
            num_trees: 180,
            predictor_contract: "phase-3-v1",
          },
          points: saved.points.slice(0, horizon).map((point) => ({
            date: point.date,
            horizon: point.horizon,
            raw_forecast: point.raw_forecast,
            operational_forecast: point.operational_forecast,
            forecast_available: point.forecast_available,
            open_schedule: null,
          })),
          uncertainty: { state: "not_included_in_saved_issuance" },
          inventory_recommendation: { state: "not_requested" },
        };
        const historyResult = await getJson<{ rows: HistoryPoint[] }>(`/api/v1/inference/history?store_id=${storeId}&start_date=2015-05-23&end_date=2015-06-19`);
        setHistory(historyResult.rows);
        setForecast(result);
        setEvents([{ event: "precomputed_issuance_loaded" }]);
        return;
      }
      const openValue = open === "unknown" ? null : Number(open);
      const body = {
        store_id: storeId,
        forecast_origin: "2015-06-19",
        horizon_days: horizon,
        promo: Array(horizon).fill(promo),
        state_holiday: Array(horizon).fill(stateHoliday),
        school_holiday: Array(horizon).fill(schoolHoliday),
        open_schedule: Array(horizon).fill(openValue),
      };
      const response = await fetch(`${API_BASE}/api/v1/on-demand/forecast/stream`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (!response.ok || !response.body) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(payload?.error?.message ?? `Forecast request failed (${response.status})`);
      }
      const stream = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await stream.read();
        buffer += decoder.decode(value, { stream: !done });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line) as StreamEvent;
          setEvents((current) => [...current, event]);
          if (event.event === "forecast_result" && event.result) setForecast(event.result);
          if (event.event === "failed") throw new Error(event.error?.message ?? "Forecast failed.");
        }
        if (done) break;
      }
      const historyResult = await getJson<{ rows: HistoryPoint[] }>(`/api/v1/inference/history?store_id=${storeId}&start_date=2015-05-23&end_date=2015-06-19`);
      setHistory(historyResult.rows);
    } catch (cause) { setError((cause as Error).message); }
    finally { setRunning(false); }
  }

  const chartLabels = [...history.map((point) => point.date), ...(forecast?.points ?? []).map((point) => point.date)];
  const actualLine = [...history.map((point) => point.sales), ...(forecast?.points ?? []).map(() => null)];
  const forecastLine = [...history.map(() => null), ...(forecast?.points ?? []).map((point) => point.raw_forecast)];
  return (
    <>
      <PageHeader kicker="FORECAST LAB" title="Load a saved issuance or run inference." text="Compare the saved June 19 forecast with a real recursive request. On-demand results return raw monetary Sales first, then separately route values using your Open schedule." action={<span className="model-chip">LightGBM · 180 trees</span>} />
      <div className="two-column-grid forecast-grid">
        <Panel title="Forecast assumptions" eyebrow="REQUEST INPUT">
          <div className="form-grid">
            <label>Forecast mode<select value={mode} onChange={(event) => { setMode(event.target.value as "precomputed" | "on_demand_recursive"); setForecast(null); setEvents([]); setError(null); }}><option value="precomputed">Saved precomputed issuance</option><option value="on_demand_recursive">Actual on-demand inference</option></select></label>
            <label>Store ID<input type="number" min="1" max="1115" value={storeId} onChange={(event) => setStoreId(Number(event.target.value))} /></label>
            <label>Horizon<select value={horizon} onChange={(event) => setHorizon(Number(event.target.value))}>{Array.from({ length: 14 }, (_, index) => index + 1).map((value) => <option key={value} value={value}>{value} days</option>)}</select></label>
            {mode === "on_demand_recursive" && <>
              <label>Promo assumption<select value={promo} onChange={(event) => setPromo(Number(event.target.value))}><option value="0">No promotion</option><option value="1">Promotion planned</option></select></label>
              <label>State holiday<select value={stateHoliday} onChange={(event) => setStateHoliday(event.target.value)}><option value="0">None</option><option value="a">Public holiday</option><option value="b">Easter holiday</option><option value="c">Christmas</option></select></label>
              <label>School holiday<select value={schoolHoliday} onChange={(event) => setSchoolHoliday(Number(event.target.value))}><option value="0">No</option><option value="1">Yes</option></select></label>
              <label>Open routing<select value={open} onChange={(event) => setOpen(event.target.value)}><option value="1">Open</option><option value="0">Closed</option><option value="unknown">Unknown</option></select></label>
            </>}
          </div>
          <button className="primary-button wide-button" disabled={running} onClick={() => void generate()}>{running ? (mode === "precomputed" ? "Loading saved issuance…" : "Forecast running…") : (mode === "precomputed" ? "Load saved forecast" : "Generate forecast")}</button>
          <div className="assumption-note">{mode === "precomputed" ? "Loads the saved June 19 Phase 7 issuance. The saved Open route is not separately returned." : "Uniform daily assumptions apply to the selected horizon. Unknown Open remains unknown and does not enter model features."}</div>
        </Panel>
        <Panel title="Forecast status" eyebrow={mode === "precomputed" ? "SAVED ISSUANCE RETRIEVAL" : "BACKEND EXECUTION EVENTS"} className="pipeline-panel">
          <div className="pipeline-top"><strong>{activeStage}</strong><span>{progress}%</span></div>
          <div className="progress-track"><div className="progress-value" style={{ width: `${progress}%` }} /></div>
          <div className="pipeline-steps">
            {(mode === "precomputed" ? ["saved issuance loaded"] : ["request validated", "model loaded", "history context ready", "feature construction completed", "horizon completed", "uncertainty unavailable", "completed"]).map((step) => {
              const seen = events.some((event) => event.event.replaceAll("_", " ") === step || (step === "horizon completed" && event.event === "horizon_completed"));
              return <div className={`pipeline-step ${seen ? "done" : ""} ${running && activeStage === step ? "active" : ""}`} key={step}><span>{seen ? "✓" : "·"}</span>{step}</div>;
            })}
          </div>
          <div className="horizon-progress"><div className="horizon-count">{mode === "precomputed" && forecast ? forecast.points.length : completedHorizons}<span> / {horizon}</span></div><small>{mode === "precomputed" ? "saved horizons loaded" : "horizons completed by the backend"}</small></div>
          {error && <div className="inline-error">{error}</div>}
        </Panel>
      </div>
      <Panel title="Forecast and recent history" eyebrow="OUTPUT · MONETARY SALES">
        <StatusMessage loading={running && !forecast} error={error} empty={!running && !error && !forecast}>
          {forecast && <>
            <div className="result-meta"><span>Mode · {forecast.mode.replaceAll("_", " ")}</span><span>Model version · {forecast.model.model_version}</span><span>Origin · 2015-06-19</span><span>State · {forecast.state}</span></div>
            <LineChart labels={chartLabels} lines={[{ label: "Observed history", color: "#9db0c6", values: actualLine }, { label: forecast.mode === "precomputed" ? "Saved raw forecast" : "Recursive raw forecast", color: "#2875e7", values: forecastLine }]} />
            <div className="table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Raw Sales forecast</th><th>Open route</th><th>Operational value</th><th>Availability</th></tr></thead><tbody>{forecast.points.map((point) => <tr key={point.date}><td>H{point.horizon}</td><td>{point.date}</td><td>{point.raw_forecast === null ? "Unavailable" : `$${money(point.raw_forecast, 2)}`}</td><td>{point.open_schedule === null ? "Unknown" : point.open_schedule === 1 ? "Open" : "Closed"}</td><td>{point.operational_forecast === null ? "Unknown" : `$${money(point.operational_forecast, 2)}`}</td><td>{point.forecast_available ? "Available" : "Unavailable"}</td></tr>)}</tbody></table></div>
            <div className="notice-line"><span className="notice-icon">i</span><span>{forecast.mode === "precomputed" ? "Saved forecasts show raw and operational values from the accepted Phase 7 issuance; the underlying future Open schedule is not separately exposed." : "Custom plans have no saved Phase 8 uncertainty calibration or Phase 10 inventory buffer. Both are returned as unavailable."}</span></div>
          </>}
        </StatusMessage>
      </Panel>
    </>
  );
}

function ModelComparison() {
  const [dimension, setDimension] = useState("SchoolHoliday");
  const [rows, setRows] = useState<JsonRow[]>([]);
  const [pooled, setPooled] = useState<JsonRow[]>([]);
  const [impactFamilies, setImpactFamilies] = useState<string[]>([]);
  const [impactComparisons, setImpactComparisons] = useState<JsonRow[]>([]);
  const [impactMetrics, setImpactMetrics] = useState<JsonRow[]>([]);
  const [impactFamily, setImpactFamily] = useState("synthetic_base");
  const [impactLoading, setImpactLoading] = useState(true);
  const [impactError, setImpactError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setLoading(true); setError(null);
    const apiDimension = dimension === "origin" || dimension === "all" ? "all" : dimension;
    const apiScope = dimension === "origin" ? "origin" : "pooled";
    Promise.all([
      getJson<{ rows: JsonRow[] }>(`/api/v1/eda/metadata-scenarios?dimension=${apiDimension}&scope=${apiScope}&limit=200`),
      getJson<{ rows: JsonRow[] }>("/api/v1/eda/metadata-scenarios?dimension=all&scope=pooled&limit=10"),
    ]).then(([scenario, overall]) => {
      if (live) {
        setRows(scenario.rows);
        setPooled(overall.rows);
        const first = scenario.rows[0];
        setLevel(dimension === "origin" ? String(first?.forecast_origin ?? "") : dimension === "all" ? "all" : String(first?.level_value ?? ""));
      }
    })
      .catch((cause: Error) => { if (live) setError(cause.message); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [dimension]);

  useEffect(() => {
    let live = true;
    getJson<{ families: string[]; paired_comparisons: JsonRow[]; inventory_metrics: JsonRow[] }>(
      "/api/v1/eda/cross-model-inventory",
    )
      .then((value) => {
        if (live) {
          setImpactFamilies(value.families);
          setImpactComparisons(value.paired_comparisons);
          setImpactMetrics(value.inventory_metrics);
          if (value.families.length && !value.families.includes(impactFamily)) {
            setImpactFamily(value.families[0]);
          }
        }
      })
      .catch((cause: Error) => { if (live) setImpactError(cause.message); })
      .finally(() => { if (live) setImpactLoading(false); });
    return () => { live = false; };
  }, []);

  const levels = dimension === "origin"
    ? [...new Set(rows.map((row) => String(row.forecast_origin)))]
    : dimension === "all"
      ? ["all"]
      : [...new Set(rows.map((row) => String(row.level_value)))];
  const [level, setLevel] = useState("1");
  const selected = dimension === "origin"
    ? rows.filter((row) => String(row.forecast_origin) === level)
    : dimension === "all"
      ? rows
      : rows.filter((row) => String(row.level_value) === level);
  const pooledSorted = [...pooled].sort((a, b) => Number(a.mae) - Number(b.mae));
  const selectedSorted = [...selected].sort((a, b) => Number(a.mae) - Number(b.mae));
  const lightgbm = selected.find((row) => String(row.candidate_id).includes("lightgbm"));
  const bestBaseline = selected.filter((row) => !String(row.candidate_id).includes("lightgbm")).sort((a, b) => Number(a.mae) - Number(b.mae))[0];
  const change = lightgbm && bestBaseline ? (Number(lightgbm.mae) - Number(bestBaseline.mae)) / Number(bestBaseline.mae) : null;
  const impactRows = impactMetrics
    .filter((row) => row.family === impactFamily && row.policy_id === "lightgbm_buffer_standing_target")
    .map((row) => ({
      ...row,
      ...impactComparisons.find((item) => item.family === impactFamily && item.candidate_id === row.candidate_id),
    }))
    .sort((a, b) => Number(a.forecast_minus_mean_cost) - Number(b.forecast_minus_mean_cost));
  return (
    <>
      <PageHeader kicker="MODEL COMPARISON" title="Compare accuracy by supported scenario." text="Pooled scores reconcile to Phase7 on exact common eligible development rows. The scenario table preserves groups where LightGBM performs worse." />
      <StatusMessage loading={loading} error={error} empty={!loading && !error && !pooledSorted.length}>
        <div className="metric-grid three-metrics">{pooledSorted.map((row) => <Metric key={String(row.candidate_id)} label={String(row.candidate_id)} value={`$${money(row.mae, 1)}`} detail={`RMSE $${money(row.rmse, 1)} · WAPE ${percent(row.wape)}`} tone={String(row.candidate_id).includes("lightgbm") ? "green" : "blue"} />)}</div>
        <div className="two-column-grid">
          <Panel title="Pooled MAE" eyebrow="38,553 COMMON ELIGIBLE ROWS">
            <div className="bar-list">{pooledSorted.map((row) => <div className="bar-row" key={String(row.candidate_id)}><div><span>{String(row.candidate_id)}</span><b>${money(row.mae, 1)}</b></div><div className="bar-track"><i style={{ width: `${Math.max(3, (Number(row.mae) / Number(pooledSorted[0]?.mae ?? 1)) * 100)}%`, backgroundColor: String(row.candidate_id).includes("lightgbm") ? "#28a779" : "#3985ed" }} /></div></div>)}</div>
          </Panel>
          <Panel title="Scenario view" eyebrow="RETROSPECTIVE GROUP">
            <div className="control-row compact"><label>Dimension<select value={dimension} onChange={(event) => { setDimension(event.target.value); setLevel(""); }}><option value="SchoolHoliday">SchoolHoliday</option><option value="Promo">Promo</option><option value="StoreType">StoreType</option><option value="Assortment">Assortment</option><option value="StateHoliday">StateHoliday</option><option value="horizon">Forecast horizon</option><option value="origin">Forecast origin</option><option value="all">Pooled overall</option></select></label>{dimension !== "all" && <label>{dimension === "origin" ? "Forecast origin" : dimension === "horizon" ? "Horizon" : "Group"}<select value={level} onChange={(event) => setLevel(event.target.value)}>{levels.map((value) => <option key={value} value={value}>{value || "Missing"}</option>)}</select></label>}</div>
            <div className="scenario-result">{change === null ? <span>No comparator support for this group.</span> : change > 0 ? <><strong className="negative">LightGBM MAE is {Math.abs(change * 100).toFixed(2)}% higher</strong><span>than the best comparator in {dimension === "origin" ? `origin ${level}` : `${dimension} = ${level}`}.</span></> : <><strong className="positive">LightGBM MAE is {Math.abs(change * 100).toFixed(2)}% lower</strong><span>than the best comparator in {dimension === "origin" ? `origin ${level}` : `${dimension} = ${level}`}.</span></>}</div>
            <div className="table-wrap"><table><thead><tr><th>Model</th><th>Observed</th><th>Open labels</th><th>Forecast available</th><th>Common rows</th><th>MAPE rows</th><th>MAE</th><th>RMSE</th><th>MAPE</th><th>WAPE</th></tr></thead><tbody>{selectedSorted.map((row) => <tr key={`${String(row.candidate_id)}-${String(row.level_value)}-${String(row.forecast_origin)}`}><td>{String(row.candidate_id)}</td><td>{money(row.observed_target_rows)}</td><td>{money(row.open_label_rows)}</td><td>{money(row.forecast_available_rows)} / {money(row.observed_target_rows)}</td><td>{money(row.n)}</td><td>{money(row.mape_positive_actual_rows)}</td><td>${money(row.mae, 1)}</td><td>${money(row.rmse, 1)}</td><td>{percent(row.mape_percent, 1)}</td><td>{percent(row.wape)}</td></tr>)}</tbody></table></div>
          </Panel>
        </div>
        <div className="notice-line"><span className="notice-icon">i</span><span>MAPE excludes zero actual Sales; MAE and RMSE keep them. Sparse groups and the three Friday forecast origins limit interpretation.</span></div>
      </StatusMessage>
      <Panel title="Matched synthetic inventory impact" eyebrow="F03-C · POINT-FORECAST DIAGNOSTIC">
        <div className="control-row compact"><label>Operating family<select value={impactFamily} onChange={(event) => setImpactFamily(event.target.value)}>{impactFamilies.map((value) => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}</select></label></div>
        <StatusMessage loading={impactLoading} error={impactError} empty={!impactLoading && !impactError && !impactRows.length}>
          <div className="table-wrap"><table><thead><tr><th>Model</th><th>Episodes</th><th>Forecast-policy total</th><th>Cost change vs mean</th><th>Holding cost</th><th>Shortfall penalty</th><th>Value fill</th><th>Stockout</th><th>Receipt-cycle service</th><th>Mean replenishment</th></tr></thead><tbody>{impactRows.map((row) => <tr key={String(row.candidate_id)}><td>{String(row.candidate_id)}</td><td>{money(row.matched_complete_episodes)}</td><td>${money(row.simulated_holding_plus_shortfall_cost, 2)}</td><td>${money(row.forecast_minus_mean_cost, 2)} ({percent(row.forecast_minus_mean_cost_relative)})</td><td>${money(row.holding_cost_total, 2)}</td><td>${money(row.shortfall_penalty_total, 2)}</td><td>{percent(row.value_fill_rate)}</td><td>{percent(row.positive_demand_stockout_rate)}</td><td>{percent(row.completed_positive_demand_receipt_cycle_service_rate)}</td><td>${money(row.mean_origin_replenishment_value, 2)}</td></tr>)}</tbody></table></div>
          <div className="notice-line"><span className="notice-icon">i</span><span>Forecast-policy cost change is paired against the historical-mean standing target. Each family has 11,150 matched episodes. Results use synthetic retail-turnover equivalents and a zero uncertainty buffer; receipt-cycle service is a simulator outcome, not a nominal guarantee.</span></div>
        </StatusMessage>
      </Panel>
    </>
  );
}

function InventorySimulator() {
  const [catalog, setCatalog] = useState<string[]>([]);
  const [caseId, setCaseId] = useState("");
  const [storeId, setStoreId] = useState(1);
  const [comparison, setComparison] = useState<JsonRow | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJson<{ inventory_case_ids: string[] }>("/api/v1/catalog").then((value) => {
      setCatalog(value.inventory_case_ids);
      setCaseId(value.inventory_case_ids[0] ?? "");
    }).catch((cause: Error) => setError(cause.message)).finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    if (!caseId) return;
    let live = true;
    setLoading(true); setError(null);
    getJson<JsonRow>(`/api/v1/inventory?case_id=${encodeURIComponent(caseId)}&store_id=${storeId}`)
      .then((value) => { if (live) setComparison(value); })
      .catch((cause: Error) => { if (live) setError(cause.message); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [caseId, storeId]);

  const pairs = (comparison?.policy_pairs as JsonRow[] | undefined) ?? [];
  const pair = pairs[0];
  const baseline = pair?.baseline as JsonRow | undefined;
  const forecast = pair?.forecast as JsonRow | undefined;
  return (
    <>
      <PageHeader kicker="INVENTORY SIMULATOR" title="Explore saved synthetic inventory cases." text="Select a Store and an accepted Phase10 scenario case. The API returns frozen policy arithmetic and matched KPIs; custom request-time policy re-simulation is not exposed in this build." />
      <Panel title="Supported case" eyebrow="FILTERS">
        <div className="control-row"><label className="wide-label">Scenario case<select value={caseId} onChange={(event) => setCaseId(event.target.value)}>{catalog.map((value) => <option key={value} value={value}>{value}</option>)}</select></label><label>Store ID<input type="number" min="1" max="1115" value={storeId} onChange={(event) => setStoreId(Number(event.target.value))} /></label></div>
      </Panel>
      <StatusMessage loading={loading} error={error} empty={!loading && !error && !pair}>
        <div className="two-column-grid">
          {[{ label: "Historical-mean policy", item: baseline }, { label: "Forecast policy", item: forecast }].map(({ label, item }) => <Panel key={label} title={label} eyebrow="SAVED PHASE10 OUTPUT"><div className="inventory-stats"><div><span>Target available</span><b>{String(item?.target_available ?? "Unavailable")}</b></div><div><span>Episode complete</span><b>{String(item?.episode_complete ?? "Unavailable")}</b></div><div><span>Value fill rate</span><b>{percent(item?.ValueFillRate)}</b></div><div><span>Positive-demand stockout</span><b>{percent(item?.PositiveDemandStockoutRate)}</b></div><div><span>Simulated holding cost</span><b>{money(item?.SimulatedHoldingCost, 2)}</b></div><div><span>Simulated shortfall penalty</span><b>{money(item?.SimulatedUnmetPenalty, 2)}</b></div><div><span>Total supported cost</span><b>${money(item?.SimulatedHoldingPlusShortfallCost, 2)}</b></div><div><span>Order target</span><b>${money(item?.target_value, 2)}</b></div></div></Panel>)}
        </div>
        <div className="notice-line"><span className="notice-icon">i</span><span>Policy results are synthetic retail-equivalent values. No physical quantity, nominal service guarantee, or realized savings is inferred.</span></div>
      </StatusMessage>
    </>
  );
}

function MonitoringCenter() {
  const [replay, setReplay] = useState<Replay | null>(null);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    getJson<Replay>("/api/v1/monitoring/replay").then((value) => { setReplay(value); setIndex(Math.max(0, value.dates.length - 1)); })
      .catch((cause: Error) => setError(cause.message)).finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    if (!playing || !replay) return;
    const handle = window.setInterval(() => setIndex((current) => {
      if (current >= replay.dates.length - 1) { setPlaying(false); return current; }
      return current + 1;
    }), 850);
    return () => window.clearInterval(handle);
  }, [playing, replay]);

  const selectedDate = replay?.dates[index];
  const selected = replay?.performance.filter((row) => row.period === "current" && row.window_end_date === selectedDate) ?? [];
  const dateRows = replay?.performance.filter((row) => row.period === "current" && row.metric_scope === "daily") ?? [];
  const lightgbmHistory = replay?.dates.map((day) => {
    const point = dateRows.find((row) => row.window_end_date === day && row.candidate_id.includes("lightgbm"));
    return point?.mae ?? null;
  }) ?? [];
  const alert = replay?.alerts.find((row) => row.evaluation_date === selectedDate);
  const quality = replay?.summary.data_quality ?? {};
  const drift = replay?.summary.distribution_monitoring ?? {};
  const policy = replay?.summary.human_review_policy ?? {};
  return (
    <>
      <PageHeader kicker="MONITORING CENTER" title="Replay the frozen development period." text="Review the accepted retrospective monitoring output from 20 Jun through 03 Jul 2015. This is not a live Rossmann feed." action={<span className="status-badge muted"><span />Historical replay</span>} />
      <StatusMessage loading={loading} error={error} empty={!loading && !error && !replay}>
        {replay && <>
          <Panel title="Replay controls" eyebrow={`${replay.start_date} → ${replay.end_date}`}>
            <div className="replay-controls"><button className="primary-button" onClick={() => { if (index >= replay.dates.length - 1) setIndex(0); setPlaying((value) => !value); }}>{playing ? "Pause" : "Start replay"}</button><button className="secondary-button" onClick={() => { setPlaying(false); setIndex(0); }}>Reset</button><label className="replay-range">Replay date<input type="range" min="0" max={Math.max(0, replay.dates.length - 1)} value={index} onChange={(event) => { setPlaying(false); setIndex(Number(event.target.value)); }} /></label><strong>{selectedDate}</strong><span className="replay-counter">{index + 1} / {replay.dates.length}</span></div>
          </Panel>
          <div className="two-column-grid">
            <Panel title="Daily LightGBM MAE" eyebrow="OBSERVED OPEN=1 · COMMON ROWS"><LineChart labels={replay.dates} lines={[{ label: "Daily MAE", color: "#2875e7", values: lightgbmHistory }]} /></Panel>
            <Panel title={`Performance · ${selectedDate ?? ""}`} eyebrow="DEVELOPMENT OUTCOME METRICS"><div className="table-wrap"><table><thead><tr><th>Model</th><th>Rows</th><th>MAE</th><th>RMSE</th><th>MAPE</th><th>WAPE</th></tr></thead><tbody>{selected.map((row) => <tr key={row.candidate_id}><td>{row.candidate_label}</td><td>{money(row.eligible_rows)}</td><td>${money(row.mae, 1)}</td><td>${money(row.rmse, 1)}</td><td>{percent(row.mape, 1)}</td><td>{percent(row.wape)}</td></tr>)}</tbody></table></div><div className="note-box">Alert status: {String(alert?.status ?? "Unavailable")} · {String(alert?.reason ?? "No alert row")}</div></Panel>
          </div>
          <div className="metric-grid three-metrics"><Metric label="Observed Store-date keys" value={money(quality.observed_store_date_rows)} detail="Exact development membership" /><Metric label="Invalid Sales values" value={money(quality.invalid_sales_rows)} detail="Source quality check" tone="green" /><Metric label="Feature drift" value="Unavailable" detail="No origin-safe predictor values in the monitoring input contract" tone="amber" /></div>
          <div className="two-column-grid"><Panel title="Human review status" eyebrow="ILLUSTRATIVE COURSE THRESHOLD"><div className="review-status"><strong>{String(policy.status ?? "Unavailable").replaceAll("_", " ")}</strong><p>{String(policy.threshold_validation_claim ?? "")}</p><small>Automatic retraining: {String(policy.automatic_retraining_authorized ?? "Unavailable")}</small></div></Panel><Panel title="Data-quality and drift notes" eyebrow="ACTUAL ARTIFACT STATUS"><div className="detail-list"><div><span>Feature-level drift</span><strong>{String(drift.feature_level_drift_status ?? "Unavailable")}</strong></div><div><span>Comparison scope</span><strong>Descriptive distribution distances</strong></div><div><span>Live feed</span><strong>No</strong></div><div><span>Human review record</span><strong>Not present in replay artifact</strong></div></div></Panel></div>
        </>}
      </StatusMessage>
    </>
  );
}

export default App;
