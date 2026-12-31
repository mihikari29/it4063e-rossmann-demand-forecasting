import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import IndependentDemoApp from "./IndependentDemoApp";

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
type DailyInterval = {
  date: string;
  horizon: number;
  interval_kind: string;
  lower: number | null;
  upper: number | null;
  available: boolean;
  unavailable_reason?: string | null;
};
type StreamEvent = { event: string; horizon?: number; result?: ForecastResult; error?: { message?: string } };
type ReplayPoint = {
  metric_scope: string;
  period: string;
  window_start_date: string;
  window_end_date: string;
  candidate_id: string;
  candidate_label: string;
  mae: number | null;
  rmse: number | null;
  mape: number | null;
  wape: number | null;
  eligible_rows: number | null;
  forecast_available_rows: number | null;
  forecast_availability_denominator_rows: number | null;
  open_label_forecast_available_rows: number | null;
  open_label_forecast_availability_denominator_rows: number | null;
  mae_change_from_reference_pct?: number | null;
};
type Replay = {
  dates: string[];
  start_date: string;
  end_date: string;
  performance: ReplayPoint[];
  alerts: JsonRow[];
  data_quality: JsonRow[];
  store_count: number;
  uncertainty_coverage: JsonRow[];
  synthetic_business_kpis: JsonRow;
  summary: {
    data_quality: JsonRow;
    distribution_monitoring: JsonRow;
    human_review_policy: JsonRow;
  };
};
type RequestToken = { signal: AbortSignal; isCurrent: () => boolean };

function useRequestGuard(identity: string) {
  const identityRef = useRef(identity);
  const stateRef = useRef<{ generation: number; controller: AbortController | null }>({
    generation: 0,
    controller: null,
  });
  identityRef.current = identity;

  const invalidate = useCallback(() => {
    stateRef.current.generation += 1;
    stateRef.current.controller?.abort();
    stateRef.current.controller = null;
  }, []);
  const begin = useCallback((): RequestToken => {
    stateRef.current.controller?.abort();
    const controller = new AbortController();
    const generation = stateRef.current.generation + 1;
    const requestedIdentity = identityRef.current;
    stateRef.current = { generation, controller };
    return {
      signal: controller.signal,
      isCurrent: () => stateRef.current.generation === generation
        && identityRef.current === requestedIdentity
        && !controller.signal.aborted,
    };
  }, []);

  useEffect(() => { invalidate(); }, [identity, invalidate]);
  useEffect(() => () => invalidate(), [invalidate]);
  return { begin, invalidate };
}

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

function finiteNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function scenarioLevelKey(value: unknown): string {
  return value === null || value === undefined || value === "" ? "__missing__" : String(value);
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

function StatusMessage({ loading, error, empty, emptyMessage, children }: { loading?: boolean; error?: string | null; empty?: boolean; emptyMessage?: string; children?: ReactNode }) {
  if (loading) return <div className="state-message"><span className="spinner" /> Loading verified local evidence…</div>;
  if (error) return <div className="state-message state-error"><strong>Could not load this view</strong><span>{error}</span><small>Check that the local FastAPI service is running.</small></div>;
  if (empty) return <div className="state-message">{emptyMessage ?? "No supported records match these filters."}</div>;
  return <>{children}</>;
}

function LineChart({ labels, lines, band, axisFormat = "value", height = 260 }: { labels: string[]; lines: { label: string; color: string; values: (number | null)[] }[]; band?: { label: string; color: string; lower: (number | null)[]; upper: (number | null)[] }; axisFormat?: "value" | "decimal"; height?: number }) {
  const bandValues = band ? [...band.lower, ...band.upper] : [];
  const valid = [...lines.flatMap((line) => line.values), ...bandValues].filter((value): value is number => value !== null && Number.isFinite(value));
  if (!labels.length || !valid.length) return <div className="chart-empty">No supported chart values.</div>;
  const low = Math.min(...valid);
  const high = Math.max(...valid);
  const span = Math.max(axisFormat === "decimal" ? 0.001 : 1, high - low);
  const xFor = (index: number) => labels.length === 1 ? 368 : 46 + (index / (labels.length - 1)) * 640;
  const yFor = (value: number) => 218 - ((value - low) / span) * 180;
  const axisValue = (value: number) => axisFormat === "decimal" ? value.toFixed(2) : money(value, 0);
  const bandSegments: number[][] = [];
  if (band) band.lower.forEach((value, index) => {
    const upper = band.upper[index];
    if (value === null || upper === null || !Number.isFinite(value) || !Number.isFinite(upper)) {
      if (bandSegments.at(-1)?.length) bandSegments.push([]);
      return;
    }
    const current = bandSegments.at(-1);
    if (current) current.push(index);
    else bandSegments.push([index]);
  });
  return (
    <div className="chart-wrap">
      <svg className="line-chart" viewBox={`0 0 720 ${height}`} role="img" aria-label="Interactive view of supported time series">
        {[0, 1, 2, 3].map((grid) => {
          const y = 28 + grid * 60;
          return <line key={grid} x1="44" x2="690" y1={y} y2={y} className="chart-grid" />;
        })}
        {band && bandSegments.filter((segment) => segment.length).map((segment, index) => {
          const upper = segment.map((point) => `${xFor(point)},${yFor(band.upper[point] as number)}`);
          const lower = [...segment].reverse().map((point) => `${xFor(point)},${yFor(band.lower[point] as number)}`);
          return segment.length === 1
            ? <line key={`band-${index}`} x1={xFor(segment[0])} x2={xFor(segment[0])} y1={yFor(band.upper[segment[0]] as number)} y2={yFor(band.lower[segment[0]] as number)} stroke={band.color} strokeWidth="9" strokeLinecap="round" opacity=".32" />
            : <polygon key={`band-${index}`} points={[...upper, ...lower].join(" ")} fill={band.color} opacity=".16" />;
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
          return segments.flatMap((segment, index) => segment.length === 1
            ? [<circle key={`${line.label}-${index}`} cx={segment[0].split(",")[0]} cy={segment[0].split(",")[1]} r="4" fill={line.color} />]
            : [<polyline key={`${line.label}-${index}`} points={segment.join(" ")} fill="none" stroke={line.color} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />]);
        })}
        <text x="46" y="245" className="chart-axis">{labels[0]}</text>
        <text x="690" y="245" className="chart-axis" textAnchor="end">{labels.at(-1)}</text>
        <text x="14" y="30" className="chart-axis">{axisValue(high)}</text>
        <text x="14" y="218" className="chart-axis">{axisValue(low)}</text>
      </svg>
      <div className="chart-legend">
        {lines.map((line) => <span key={line.label}><i style={{ backgroundColor: line.color }} />{line.label}</span>)}
        {band && <span><i style={{ backgroundColor: band.color, opacity: .4 }} />{band.label}</span>}
      </div>
    </div>
  );
}

function CanonicalApp() {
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
        <Metric label="LightGBM MAE" value="871" detail="38,553 common eligible rows · Sales value" />
        <Metric label="LightGBM RMSE" value="1,351" detail="Supplementary error · Sales value" tone="violet" />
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
          <div className="result-row"><span>Seasonal Naive MAE</span><b>1,681</b></div>
          <div className="result-row"><span>Holt–Winters MAE</span><b>1,282</b></div>
          <div className="result-row"><span>LightGBM MAE</span><b className="positive">871</b></div>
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
  const requestIdentity = JSON.stringify([storeId, startDate, endDate]);
  const requestGuard = useRequestGuard(requestIdentity);

  useEffect(() => {
    setHistory([]);
    setStore(null);
    setLoading(false);
    setError(null);
  }, [requestIdentity]);

  async function loadData() {
    const request = requestGuard.begin();
    setLoading(true); setError(null);
    try {
      const query = new URLSearchParams({ store_id: String(storeId), start_date: startDate, end_date: endDate });
      const [historyResult, catalogResult] = await Promise.all([
        getJson<{ rows: HistoryPoint[] }>(`/api/v1/inference/history?${query}`, { signal: request.signal }),
        getJson<{ rows: JsonRow[] }>(`/api/v1/inference/store-catalog?store_id=${storeId}`, { signal: request.signal }),
      ]);
      if (!request.isCurrent()) return;
      setHistory(historyResult.rows); setStore(catalogResult.rows[0] ?? null);
    } catch (cause) { if (request.isCurrent()) setError((cause as Error).message); }
    finally { if (request.isCurrent()) setLoading(false); }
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
            <div className="table-wrap"><table><thead><tr><th>Date</th><th>Sales value</th></tr></thead><tbody>{history.slice(-12).map((point) => <tr key={point.date}><td>{point.date}</td><td>{money(point.sales)}</td></tr>)}</tbody></table></div>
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
  const requestIdentity = JSON.stringify([storeId, dimension]);
  const requestGuard = useRequestGuard(requestIdentity);

  useEffect(() => {
    const request = requestGuard.begin();
    setLoading(true); setError(null);
    Promise.all([
      getJson<JsonRow>(`/api/v1/eda/stl?store_id=${storeId}`, { signal: request.signal }),
      getJson<{ rows: JsonRow[] }>(`/api/v1/eda/metadata-scenarios?dimension=${dimension}&scope=pooled&limit=100`, { signal: request.signal }),
      getJson<JsonRow>("/api/v1/eda/synthetic-context", { signal: request.signal }),
    ]).then(([stlResult, scenarioResult, syntheticResult]) => {
      if (request.isCurrent()) { setStl(stlResult); setScenarios(scenarioResult.rows); setSynthetic(syntheticResult); }
    }).catch((cause: Error) => { if (request.isCurrent()) setError(cause.message); }).finally(() => { if (request.isCurrent()) setLoading(false); });
  }, [requestIdentity]);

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
            <div className="table-wrap"><table><thead><tr><th>Group</th><th>Model</th><th>Rows</th><th>MAE · Sales value</th></tr></thead><tbody>{scenarios.map((row, index) => <tr key={`${String(row.level_value)}-${String(row.candidate_id)}-${index}`}><td>{row.level_value === null || row.level_value === undefined ? "Missing" : String(row.level_value)}</td><td>{String(row.candidate_id)}</td><td>{money(row.n)}</td><td>{money(row.mae, 1)}</td></tr>)}</tbody></table></div>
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
            <LineChart labels={acfRows.map((row) => `L${String(row.lag)}`)} lines={[{ label: "ACF", color: "#6d5ee8", values: acfRows.map((row) => typeof row.autocorrelation === "number" ? row.autocorrelation : null) }]} axisFormat="decimal" height={220} />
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
  const [forecastOrigin, setForecastOrigin] = useState("2015-06-19");
  const [promo, setPromo] = useState(0);
  const [stateHoliday, setStateHoliday] = useState("0");
  const [schoolHoliday, setSchoolHoliday] = useState(0);
  const [open, setOpen] = useState("1");
  const [events, setEvents] = useState<StreamEvent[]>([]);
  const [forecast, setForecast] = useState<ForecastResult | null>(null);
  const [uncertainty, setUncertainty] = useState<JsonRow | null>(null);
  const [uncertaintyStatus, setUncertaintyStatus] = useState("Not requested");
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestIdentity = JSON.stringify([
    mode, storeId, horizon, forecastOrigin, promo, stateHoliday, schoolHoliday, open,
  ]);
  const requestGuard = useRequestGuard(requestIdentity);

  useEffect(() => {
    setForecast(null);
    setUncertainty(null);
    setHistory([]);
    setEvents([]);
    setError(null);
    setRunning(false);
    setUncertaintyStatus("Not requested");
  }, [requestIdentity]);

  const completedHorizons = events.filter((event) => event.event === "horizon_completed").length;
  const savedLoaded = events.some((event) => event.event === "precomputed_issuance_loaded");
  const progress = savedLoaded || events.some((event) => event.event === "stream_completed") ? 100 : events.some((event) => event.event === "history_context_ready") ? 30 + Math.round((completedHorizons / horizon) * 65) : events.some((event) => event.event === "model_loaded") ? 20 : events.some((event) => event.event === "request_validated") ? 8 : 0;
  const activeStage = events.at(-1)?.event?.replaceAll("_", " ") ?? "Ready to run";

  async function generate() {
    const request = requestGuard.begin();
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
        }>(`/api/v1/forecasts?store_id=${storeId}&forecast_origin=${forecastOrigin}`, { signal: request.signal });
        if (!request.isCurrent()) return;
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
          uncertainty: { state: "saved_issuance" },
          inventory_recommendation: { state: "not_requested" },
        };
        const start = new Date(`${forecastOrigin}T00:00:00Z`);
        start.setUTCDate(start.getUTCDate() - 27);
        const startDate = start.toISOString().slice(0, 10);
        const historyResult = await getJson<{ rows: HistoryPoint[] }>(`/api/v1/inference/history?store_id=${storeId}&start_date=${startDate}&end_date=${forecastOrigin}`, { signal: request.signal });
        if (!request.isCurrent()) return;
        setHistory(historyResult.rows);
        setForecast(result);
        const fitId = forecastOrigin === "2015-06-05" ? "A" : forecastOrigin === "2015-06-19" ? "B" : null;
        if (fitId) {
          try {
            const savedUncertainty = await getJson<JsonRow>(`/api/v1/uncertainty?store_id=${storeId}&forecast_origin=${forecastOrigin}&fit_id=${fitId}`, { signal: request.signal });
            if (!request.isCurrent()) return;
            setUncertainty(savedUncertainty);
            const intervals = (savedUncertainty.daily_intervals as DailyInterval[] | undefined) ?? [];
            const requestedPoints = saved.points.slice(0, horizon);
            const requestedKeys = new Set(requestedPoints.map((point) => `${point.date}:${point.horizon}`));
            const available = intervals.filter((item) =>
              item.interval_kind === "raw" && item.available && requestedKeys.has(`${item.date}:${item.horizon}`),
            );
            setUncertaintyStatus(available.length
              ? `Fit ${fitId} · saved raw daily interval · ${available.length} of ${requestedPoints.length} requested horizons available`
              : `Fit ${fitId} · no available raw daily intervals for this Store and origin`);
          } catch (cause) {
            if (request.isCurrent()) setUncertaintyStatus(`Unavailable · ${(cause as Error).message}`);
          }
        } else {
          setUncertaintyStatus("Unavailable · this saved origin has no compatible Phase 8 Fit A/B calibration");
        }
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
        signal: request.signal,
      });
      if (!response.ok || !response.body) {
        const payload = await response.json().catch(() => ({}));
        if (!request.isCurrent()) return;
        throw new Error(payload?.error?.message ?? `Forecast request failed (${response.status})`);
      }
      const stream = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await stream.read();
        if (!request.isCurrent()) return;
        buffer += decoder.decode(value, { stream: !done });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line) as StreamEvent;
          if (!request.isCurrent()) return;
          setEvents((current) => request.isCurrent() ? [...current, event] : current);
          if (event.event === "forecast_result" && event.result && request.isCurrent()) setForecast(event.result);
          if (event.event === "failed") throw new Error(event.error?.message ?? "Forecast failed.");
        }
        if (done) break;
      }
      const historyResult = await getJson<{ rows: HistoryPoint[] }>(`/api/v1/inference/history?store_id=${storeId}&start_date=2015-05-23&end_date=2015-06-19`, { signal: request.signal });
      if (!request.isCurrent()) return;
      setHistory(historyResult.rows);
      setUncertaintyStatus("Unavailable · custom on-demand planning assumptions have no compatible saved Phase 8 calibration");
    } catch (cause) { if (request.isCurrent()) setError((cause as Error).message); }
    finally { if (request.isCurrent()) setRunning(false); }
  }

  const startDate = history[0]?.date ?? forecast?.points[0]?.date;
  const endDate = forecast?.points.at(-1)?.date ?? history.at(-1)?.date;
  const chartLabels: string[] = [];
  if (startDate && endDate) {
    const current = new Date(`${startDate}T00:00:00Z`);
    const final = new Date(`${endDate}T00:00:00Z`);
    while (current <= final) {
      chartLabels.push(current.toISOString().slice(0, 10));
      current.setUTCDate(current.getUTCDate() + 1);
    }
  }
  const historyByDate = new Map(history.map((point) => [point.date, point.sales]));
  const forecastByDate = new Map((forecast?.points ?? []).map((point) => [point.date, point.raw_forecast]));
  const actualLine = chartLabels.map((label) => historyByDate.get(label) ?? null);
  const forecastLine = chartLabels.map((label) => forecastByDate.get(label) ?? null);
  const rawIntervals = ((uncertainty?.daily_intervals as DailyInterval[] | undefined) ?? [])
    .filter((item) => item.interval_kind === "raw");
  const intervalByKey = new Map(rawIntervals.map((item) => [`${item.date}:${item.horizon}`, item]));
  const pointByDate = new Map((forecast?.points ?? []).map((point) => [point.date, point]));
  const uncertaintyQuery = uncertainty?.query as JsonRow | undefined;
  const uncertaintyMatches = forecast?.mode === "precomputed"
    && uncertainty?.state === "available"
    && Number(uncertaintyQuery?.store_id) === storeId
    && uncertaintyQuery?.forecast_origin === forecastOrigin
    && uncertaintyQuery?.fit_id === (forecastOrigin === "2015-06-05" ? "A" : "B");
  const lowerBand = chartLabels.map((label) => {
    const point = pointByDate.get(label);
    const interval = point ? intervalByKey.get(`${point.date}:${point.horizon}`) : undefined;
    return uncertaintyMatches && interval?.available ? interval.lower : null;
  });
  const upperBand = chartLabels.map((label) => {
    const point = pointByDate.get(label);
    const interval = point ? intervalByKey.get(`${point.date}:${point.horizon}`) : undefined;
    return uncertaintyMatches && interval?.available ? interval.upper : null;
  });
  const band = uncertaintyMatches && rawIntervals.some((item) => item.available)
    ? { label: "Saved raw daily interval", color: "#8b65d9", lower: lowerBand, upper: upperBand }
    : undefined;
  return (
    <>
      <PageHeader kicker="FORECAST LAB" title="Load a saved issuance or run inference." text="Compare saved Store-date Sales forecasts and compatible development uncertainty with a real recursive request. On-demand results return raw Sales value first, then route values using your Open schedule." action={<span className="model-chip">LightGBM · 180 trees</span>} />
      <div className="two-column-grid forecast-grid">
        <Panel title="Forecast assumptions" eyebrow="REQUEST INPUT">
          <div className="form-grid">
            <label>Forecast mode<select value={mode} onChange={(event) => { setMode(event.target.value as "precomputed" | "on_demand_recursive"); setForecast(null); setEvents([]); setError(null); }}><option value="precomputed">Saved precomputed issuance</option><option value="on_demand_recursive">Actual on-demand inference</option></select></label>
            <label>Store ID<input type="number" min="1" max="1115" value={storeId} onChange={(event) => setStoreId(Number(event.target.value))} /></label>
            <label>Horizon<select value={horizon} onChange={(event) => setHorizon(Number(event.target.value))}>{Array.from({ length: 14 }, (_, index) => index + 1).map((value) => <option key={value} value={value}>{value} days</option>)}</select></label>
            {mode === "precomputed" && <label>Saved forecast origin<select value={forecastOrigin} onChange={(event) => setForecastOrigin(event.target.value)}><option value="2015-05-22">22 May 2015 · no compatible saved fit</option><option value="2015-06-05">05 Jun 2015 · Fit A</option><option value="2015-06-19">19 Jun 2015 · Fit B</option></select></label>}
            {mode === "on_demand_recursive" && <>
              <label>Promo assumption<select value={promo} onChange={(event) => setPromo(Number(event.target.value))}><option value="0">No promotion</option><option value="1">Promotion planned</option></select></label>
              <label>State holiday<select value={stateHoliday} onChange={(event) => setStateHoliday(event.target.value)}><option value="0">None</option><option value="a">Public holiday</option><option value="b">Easter holiday</option><option value="c">Christmas</option></select></label>
              <label>School holiday<select value={schoolHoliday} onChange={(event) => setSchoolHoliday(Number(event.target.value))}><option value="0">No</option><option value="1">Yes</option></select></label>
              <label>Open routing<select value={open} onChange={(event) => setOpen(event.target.value)}><option value="1">Open</option><option value="0">Closed</option><option value="unknown">Unknown</option></select></label>
            </>}
          </div>
          <button className="primary-button wide-button" disabled={running} onClick={() => void generate()}>{running ? (mode === "precomputed" ? "Loading saved issuance…" : "Forecast running…") : (mode === "precomputed" ? "Load saved forecast" : "Generate forecast")}</button>
          <div className="assumption-note">{mode === "precomputed" ? "Loads the exact saved Phase 7 issuance and only the Phase 8 Fit A/B pairing with the same origin. The saved Open route is not separately returned." : "Uniform daily assumptions apply to the selected horizon. Unknown Open remains unknown and does not enter model features."}</div>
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
        <StatusMessage loading={running && !forecast} error={error} empty={!running && !error && !forecast} emptyMessage="Run a forecast to display supported results.">
          {forecast && <>
            <div className="result-meta"><span>Mode · {forecast.mode.replaceAll("_", " ")}</span><span>Model version · {forecast.model.model_version}</span><span>Origin · {forecast.mode === "precomputed" ? forecastOrigin : "2015-06-19"}</span><span>State · {forecast.state}</span></div>
            <LineChart labels={chartLabels} lines={[{ label: "Observed history", color: "#9db0c6", values: actualLine }, { label: forecast.mode === "precomputed" ? "Saved raw forecast" : "Recursive raw forecast", color: "#2875e7", values: forecastLine }]} band={band} />
            <div className="note-box">Uncertainty · {uncertaintyStatus}. Fit identity is tied to the saved issuance origin. Empirical coverage is shown in Monitoring Center on the supported development population; it is not guaranteed for a custom future plan.</div>
            <div className="table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Raw Sales value</th><th>Interval lower</th><th>Interval upper</th><th>Open route</th><th>{mode === "precomputed" ? "Saved routed value" : "Routed value"}</th><th>Availability</th></tr></thead><tbody>{forecast.points.map((point) => { const interval = intervalByKey.get(`${point.date}:${point.horizon}`); const usable = uncertaintyMatches && interval?.available; return <tr key={point.date}><td>H{point.horizon}</td><td>{point.date}</td><td>{point.raw_forecast === null ? "Unavailable" : money(point.raw_forecast, 2)}</td><td>{usable ? money(interval.lower, 2) : "Unavailable"}</td><td>{usable ? money(interval.upper, 2) : "Unavailable"}</td><td>{point.open_schedule === null ? "Unknown" : point.open_schedule === 1 ? "Open" : "Closed"}</td><td>{point.operational_forecast === null ? "Unknown" : money(point.operational_forecast, 2)}</td><td>{point.forecast_available ? "Available" : "Unavailable"}</td></tr>; })}</tbody></table></div>
            <div className="notice-line"><span className="notice-icon">i</span><span>{forecast.mode === "precomputed" ? "Saved interval endpoints align by Store, forecast origin, target Date and horizon. The saved routed value reflects the historical source Open route; it is retrospective, not a known future closure plan. Raw forecasts remain available for all requested Store-date keys." : "Custom plans have no compatible saved Phase 8 interval or Phase 10 inventory buffer; only the actual point forecast is shown."}</span></div>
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
  const requestGuard = useRequestGuard(dimension);
  useEffect(() => {
    const request = requestGuard.begin();
    setLoading(true); setError(null);
    const apiDimension = dimension === "origin" || dimension === "all" ? "all" : dimension;
    const apiScope = dimension === "origin" ? "origin" : "pooled";
    Promise.all([
      getJson<{ rows: JsonRow[] }>(`/api/v1/eda/metadata-scenarios?dimension=${apiDimension}&scope=${apiScope}&limit=200`, { signal: request.signal }),
      getJson<{ rows: JsonRow[] }>("/api/v1/eda/metadata-scenarios?dimension=all&scope=pooled&limit=10", { signal: request.signal }),
    ]).then(([scenario, overall]) => {
      if (request.isCurrent()) {
        setRows(scenario.rows);
        setPooled(overall.rows);
        const first = scenario.rows[0];
        setLevel(dimension === "origin" ? String(first?.forecast_origin ?? "") : dimension === "all" ? "all" : String(first?.level_value ?? ""));
      }
    })
      .catch((cause: Error) => { if (request.isCurrent()) setError(cause.message); })
      .finally(() => { if (request.isCurrent()) setLoading(false); });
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
      : [...new Set(rows.map((row) => scenarioLevelKey(row.level_value)))];
  const [level, setLevel] = useState("1");
  const selected = dimension === "origin"
    ? rows.filter((row) => String(row.forecast_origin) === level)
    : dimension === "all"
      ? rows
      : rows.filter((row) => scenarioLevelKey(row.level_value) === level);
  const pooledSorted = [...pooled]
    .filter((row) => finiteNumber(row.mae) !== null)
    .sort((a, b) => (finiteNumber(a.mae) ?? Infinity) - (finiteNumber(b.mae) ?? Infinity));
  const selectedSorted = [...selected].sort(
    (a, b) => (finiteNumber(a.mae) ?? Infinity) - (finiteNumber(b.mae) ?? Infinity),
  );
  const supportedRows = selected.filter(
    (row) => (finiteNumber(row.n) ?? 0) > 0 && finiteNumber(row.mae) !== null,
  );
  const lightgbm = supportedRows.find((row) => String(row.candidate_id).includes("lightgbm"));
  const bestBaseline = supportedRows
    .filter((row) => !String(row.candidate_id).includes("lightgbm"))
    .sort((a, b) => (finiteNumber(a.mae) ?? Infinity) - (finiteNumber(b.mae) ?? Infinity))[0];
  const lightgbmMae = finiteNumber(lightgbm?.mae);
  const baselineMae = finiteNumber(bestBaseline?.mae);
  const change = lightgbmMae !== null && baselineMae !== null && baselineMae > 0
    ? (lightgbmMae - baselineMae) / baselineMae
    : null;
  const pooledMax = Math.max(0, ...pooledSorted.map((row) => finiteNumber(row.mae) ?? 0));
  const levelLabel = level === "__missing__" ? "Missing" : level;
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
        <div className="metric-grid three-metrics">{pooledSorted.map((row, rowIndex) => <Metric key={`${String(row.candidate_id)}-${rowIndex}`} label={String(row.candidate_id)} value={money(row.mae, 1)} detail={`RMSE ${money(row.rmse, 1)} · WAPE ${percent(row.wape)}`} tone={String(row.candidate_id).includes("lightgbm") ? "green" : "blue"} />)}</div>
        <div className="two-column-grid">
          <Panel title="Pooled MAE" eyebrow="38,553 COMMON ELIGIBLE ROWS · SALES VALUE">
            <div className="bar-list">{pooledSorted.map((row, rowIndex) => { const mae = finiteNumber(row.mae) ?? 0; const width = pooledMax > 0 ? Math.max(3, (mae / pooledMax) * 100) : 0; return <div className="bar-row" key={`${String(row.candidate_id)}-${rowIndex}`}><div><span>{String(row.candidate_id)}</span><b>{money(mae, 1)}</b></div><div className="bar-track"><i style={{ width: `${width}%`, backgroundColor: String(row.candidate_id).includes("lightgbm") ? "#28a779" : "#3985ed" }} /></div></div>; })}</div>
          </Panel>
          <Panel title="Scenario view" eyebrow="RETROSPECTIVE GROUP">
            <div className="control-row compact"><label>Dimension<select value={dimension} onChange={(event) => { setDimension(event.target.value); setLevel(""); }}><option value="SchoolHoliday">SchoolHoliday</option><option value="Promo">Promo</option><option value="StoreType">StoreType</option><option value="Assortment">Assortment</option><option value="StateHoliday">StateHoliday</option><option value="horizon">Forecast horizon</option><option value="origin">Forecast origin</option><option value="all">Pooled overall</option></select></label>{dimension !== "all" && <label>{dimension === "origin" ? "Forecast origin" : dimension === "horizon" ? "Horizon" : "Group"}<select value={level} onChange={(event) => setLevel(event.target.value)}>{levels.map((value) => <option key={value} value={value}>{value === "__missing__" ? "Missing" : value}</option>)}</select></label>}</div>
            <div className="scenario-result">{change === null ? <span>{dimension === "StateHoliday" && ["b", "c"].includes(level) ? `Unavailable · StateHoliday ${level} has no eligible common forecast rows.` : "Unavailable · this group has no supported common population or positive comparator."}</span> : change > 0 ? <><strong className="negative">LightGBM MAE is {Math.abs(change * 100).toFixed(2)}% higher</strong><span>than the best comparator in {dimension === "origin" ? `origin ${levelLabel}` : `${dimension} = ${levelLabel}`}.</span></> : <><strong className="positive">LightGBM MAE is {Math.abs(change * 100).toFixed(2)}% lower</strong><span>than the best comparator in {dimension === "origin" ? `origin ${levelLabel}` : `${dimension} = ${levelLabel}`}.</span></>}</div>
            <div className="table-wrap"><table><thead><tr><th>Model</th><th>Observed</th><th>Open labels</th><th>Forecast available</th><th>Common rows</th><th>MAPE rows</th><th>MAE</th><th>RMSE</th><th>MAPE</th><th>WAPE</th></tr></thead><tbody>{selectedSorted.map((row) => <tr key={`${String(row.candidate_id)}-${String(row.level_value)}-${String(row.forecast_origin)}`}><td>{String(row.candidate_id)}</td><td>{money(row.observed_target_rows)}</td><td>{money(row.open_label_rows)}</td><td>{money(row.forecast_available_rows)} / {money(row.observed_target_rows)}</td><td>{money(row.n)}</td><td>{money(row.mape_positive_actual_rows)}</td><td>{money(row.mae, 1)}</td><td>{money(row.rmse, 1)}</td><td>{percent(row.mape_percent, 1)}</td><td>{percent(row.wape)}</td></tr>)}</tbody></table></div>
          </Panel>
        </div>
        <div className="notice-line"><span className="notice-icon">i</span><span>MAPE excludes zero actual Sales; MAE and RMSE keep them. Sparse groups and the three Friday forecast origins limit interpretation.</span></div>
      </StatusMessage>
      <Panel title="Matched synthetic inventory impact" eyebrow="F03-C · POINT-FORECAST DIAGNOSTIC">
        <div className="control-row compact"><label>Operating family<select value={impactFamily} onChange={(event) => setImpactFamily(event.target.value)}>{impactFamilies.map((value) => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}</select></label></div>
        <StatusMessage loading={impactLoading} error={impactError} empty={!impactLoading && !impactError && !impactRows.length}>
          <div className="table-wrap"><table><thead><tr><th>Model</th><th>Episodes</th><th>Forecast-policy total</th><th>Cost change vs mean</th><th>Holding cost</th><th>Shortfall penalty</th><th>Value fill</th><th>Stockout</th><th>Receipt-cycle service</th><th>Mean replenishment</th></tr></thead><tbody>{impactRows.map((row, rowIndex) => <tr key={`${String(row.candidate_id)}-${rowIndex}`}><td>{String(row.candidate_id)}</td><td>{money(row.matched_complete_episodes)}</td><td>{money(row.simulated_holding_plus_shortfall_cost, 2)}</td><td>{money(row.forecast_minus_mean_cost, 2)} ({percent(row.forecast_minus_mean_cost_relative)})</td><td>{money(row.holding_cost_total, 2)}</td><td>{money(row.shortfall_penalty_total, 2)}</td><td>{percent(row.value_fill_rate)}</td><td>{percent(row.positive_demand_stockout_rate)}</td><td>{percent(row.completed_positive_demand_receipt_cycle_service_rate)}</td><td>{money(row.mean_origin_replenishment_value, 2)}</td></tr>)}</tbody></table></div>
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
  const [policyId, setPolicyId] = useState("lightgbm_buffer_standing_target");
  const [leadTime, setLeadTime] = useState(4);
  const [coverage, setCoverage] = useState(5);
  const [holdingRate, setHoldingRate] = useState(0.20);
  const [penaltyRate, setPenaltyRate] = useState(0.25);
  const [bufferProbability, setBufferProbability] = useState("0.95");
  const [simulation, setSimulation] = useState<JsonRow | null>(null);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestIdentity = JSON.stringify([
    caseId, storeId, policyId, leadTime, coverage, holdingRate, penaltyRate, bufferProbability,
  ]);
  const requestGuard = useRequestGuard(requestIdentity);

  useEffect(() => {
    getJson<{ inventory_case_ids: string[] }>("/api/v1/catalog").then((value) => {
      const supported = value.inventory_case_ids.filter((item) => item.endsWith("--reference"));
      setCatalog(supported);
      setCaseId(supported[0] ?? "");
    }).catch((cause: Error) => setError(cause.message)).finally(() => setCatalogLoading(false));
  }, []);
  useEffect(() => {
    setSimulation(null);
    setError(null);
    setRunning(false);
  }, [requestIdentity]);

  async function runSimulation() {
    if (!caseId) return;
    const request = requestGuard.begin();
    setRunning(true);
    setSimulation(null);
    setError(null);
    try {
      const response = await fetch(`${API_BASE}/api/v1/inventory/recalculate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: request.signal,
        body: JSON.stringify({
          case_id: caseId,
          store_id: storeId,
          policy_id: policyId,
          supplier_lead_time: leadTime,
          initial_stock_coverage_days: coverage,
          annual_holding_rate: holdingRate,
          goodwill_penalty_rate: penaltyRate,
          buffer_probability: policyId === "historical_mean_standing_target" || !bufferProbability
            ? null
            : Number(bufferProbability),
        }),
      });
      const payload = await response.json();
      if (!request.isCurrent()) return;
      if (!response.ok) throw new Error(payload?.error?.message ?? `Simulation failed (${response.status})`);
      setSimulation(payload as JsonRow);
    } catch (cause) {
      if (request.isCurrent()) setError((cause as Error).message);
    } finally {
      if (request.isCurrent()) setRunning(false);
    }
  }

  const trajectory = (simulation?.trajectory as JsonRow[] | undefined) ?? [];
  const chartValue = (row: JsonRow, field: string) => finiteNumber(row[field]);
  const bufferControl = policyId === "historical_mean_standing_target" ? "Not used by this policy" : bufferProbability ? `${Number(bufferProbability) * 100}% saved historical residual quantile` : "Zero-buffer point diagnostic";
  return (
    <>
      <PageHeader kicker="INVENTORY SIMULATOR" title="Recalculate a synthetic replenishment policy." text="Use a supported Phase 9 demand path, an origin-safe target and the accepted Phase 10 event order. Values are retail-turnover equivalents and cost proxies; they do not represent physical inventory or observed savings." />
      <Panel title="Scenario and policy assumptions" eyebrow="BOUNDED INPUTS">
        <div className="form-grid">
          <label>Scenario<select value={caseId} onChange={(event) => setCaseId(event.target.value)} disabled={catalogLoading}>{catalog.map((value) => <option key={value} value={value}>{value.slice(0, -"--reference".length)}</option>)}</select></label>
          <label>Store ID<input type="number" min="1" max="1115" value={storeId} onChange={(event) => setStoreId(Number(event.target.value))} /></label>
          <label>Forecast policy<select value={policyId} onChange={(event) => setPolicyId(event.target.value)}><option value="lightgbm_buffer_standing_target">LightGBM standing target</option><option value="historical_mean_standing_target">Historical-mean target</option></select></label>
          <label>Supplier lead time<select value={leadTime} onChange={(event) => setLeadTime(Number(event.target.value))}>{[2, 3, 4, 5, 6, 7].map((value) => <option key={value} value={value}>{value} calendar days</option>)}</select></label>
          <label>Initial stock coverage<input type="number" min="1" max="11" step="0.5" value={coverage} onChange={(event) => setCoverage(Number(event.target.value))} /><small>Open-day equivalents · 1–11</small></label>
          <label>Annual holding rate<input type="number" min="0.1" max="0.29" step="0.01" value={holdingRate} onChange={(event) => setHoldingRate(Number(event.target.value))} /><small>Approved synthetic range 0.10–&lt;0.30</small></label>
          <label>Shortfall penalty rate<input type="number" min="0.1" max="0.74" step="0.01" value={penaltyRate} onChange={(event) => setPenaltyRate(Number(event.target.value))} /><small>Approved synthetic range 0.10–&lt;0.75</small></label>
          <label>Buffer assumption<select value={bufferProbability} onChange={(event) => setBufferProbability(event.target.value)} disabled={policyId === "historical_mean_standing_target"}><option value="">Zero-buffer point diagnostic</option><option value="0.9">90% historical residual quantile</option><option value="0.95">95% historical residual quantile</option><option value="0.98">98% historical residual quantile</option></select></label>
        </div>
        <button className="primary-button wide-button" disabled={running || catalogLoading || !caseId} onClick={() => void runSimulation()}>{running ? "Recalculating with the Phase 10 engine…" : "Recalculate inventory policy"}</button>
        <div className="assumption-note">A saved Phase 8 quantile transported to a synthetic demand path is an uncalibrated scenario diagnostic. Use zero-buffer point mode when no compatible saved quantile is available. Review period remains one day.</div>
      </Panel>
      <StatusMessage loading={running || catalogLoading} error={error} empty={false}>
        {!running && !catalogLoading && !error && !simulation && <p className="small-note">{catalog.length ? "Choose assumptions and recalculate to run the synthetic Phase 10 inventory scenario." : "No supported Phase 9 inventory cases are available from the local API."}</p>}
        {simulation && simulation.state === "unavailable" && <div className="state-message">Unavailable · {String(simulation.unavailable_reason ?? "The selected policy has no supported target")}</div>}
        {simulation && simulation.state === "available" && <>
          <div className="result-meta"><span>Family · {String(simulation.family)}</span><span>Origin · {String(simulation.forecast_origin)}</span><span>Store · {String(simulation.store_id)}</span><span>Policy · {String(simulation.policy_id)}</span><span>Protection · {String(simulation.protection_period_days)} days</span><span>Buffer · {bufferControl}</span></div>
          <div className="metric-grid three-metrics">
            <Metric label="Order-up-to target" value={money(simulation.standing_order_up_to_target_value, 2)} detail="Synthetic turnover value" />
            <Metric label="Initial replenishment" value={money(simulation.initial_replenishment_value, 2)} detail="At origin review" tone="green" />
            <Metric label="Safety stock" value={money(simulation.safety_stock_value, 2)} detail={String(simulation.buffer_mode)} tone="violet" />
            <Metric label="Total simulated cost" value={money(simulation.total_simulated_cost_proxy, 2)} detail="Synthetic cost-proxy value" tone="amber" />
            <Metric label="Value fill" value={percent(simulation.value_fill_rate)} detail="Synthetic turnover proxy" />
            <Metric label="Positive-demand stockout" value={percent(simulation.positive_demand_stockout_rate)} detail="Fraction of synthetic open-demand days" tone="amber" />
            <Metric label="Receipt-cycle service" value={percent(simulation.completed_positive_demand_receipt_cycle_service_rate)} detail={`${money(simulation.zero_unmet_positive_demand_receipt_cycles)} / ${money(simulation.completed_positive_demand_receipt_cycles)} completed positive-demand cycles`} />
            <Metric label="Protection demand" value={money(simulation.protection_demand_value, 2)} detail={`${money(simulation.protection_period_days)} calendar days · synthetic turnover value`} />
            <Metric label="Holding / shortfall" value={`${money(simulation.holding_cost_total, 2)} / ${money(simulation.shortfall_penalty_total, 2)}`} detail="Separate synthetic cost proxies" />
          </div>
          {simulation.buffer_limitation && <div className="notice-line"><span className="notice-icon">i</span><span>{String(simulation.buffer_limitation)}</span></div>}
          <Panel title="Inventory trajectory" eyebrow="14-DAY SIMULATION · DAILY REVIEW">
            <LineChart labels={trajectory.map((row) => String(row.date))} lines={[{ label: "Synthetic demand", color: "#8b65d9", values: trajectory.map((row) => chartValue(row, "demand_value")) }, { label: "Ending on-hand value", color: "#2875e7", values: trajectory.map((row) => chartValue(row, "ending_inventory_value")) }, { label: "Pipeline after review", color: "#28a779", values: trajectory.map((row) => chartValue(row, "pipeline_after_review_value")) }]} />
            <div className="table-wrap"><table><thead><tr><th>Horizon</th><th>Date</th><th>Demand value</th><th>Starting stock</th><th>Receipts</th><th>Fulfilled</th><th>Unmet</th><th>Ending stock</th><th>Pipeline</th><th>Order</th><th>Holding cost</th><th>Shortfall penalty</th></tr></thead><tbody>{trajectory.map((row) => <tr key={String(row.date)}><td>H{String(row.horizon)}</td><td>{String(row.date)}</td><td>{money(row.demand_value, 2)}</td><td>{money(row.starting_inventory_value, 2)}</td><td>{money(row.receipts_today_value, 2)}</td><td>{money(row.fulfilled_value, 2)}</td><td>{money(row.unmet_value, 2)}</td><td>{money(row.ending_inventory_value, 2)}</td><td>{money(row.pipeline_after_review_value, 2)}</td><td>{money(row.order_value, 2)}</td><td>{money(row.holding_cost, 2)}</td><td>{money(row.unmet_penalty, 2)}</td></tr>)}</tbody></table></div>
          </Panel>
          <div className="notice-line"><span className="notice-icon">i</span><span>{String(simulation.interpretation)} Cycle service uses {money(simulation.completed_positive_demand_receipt_cycles)} completed positive-demand receipt cycles; it is an episode outcome, not a nominal guarantee.</span></div>
        </>}
      </StatusMessage>
    </>
  );
}

function MonitoringCenter() {
  const [replay, setReplay] = useState<Replay | null>(null);
  const [storeReplay, setStoreReplay] = useState<{ store_id: number; rows: JsonRow[] } | null>(null);
  const [index, setIndex] = useState(0);
  const [storeId, setStoreId] = useState(1);
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [storeLoading, setStoreLoading] = useState(true);
  const [storeError, setStoreError] = useState<string | null>(null);
  const replayRequest = useRequestGuard("monitoring-summary");
  const storeRequest = useRequestGuard(String(storeId));
  useEffect(() => {
    const request = replayRequest.begin();
    getJson<Replay>("/api/v1/monitoring/replay", { signal: request.signal })
      .then((value) => {
        if (request.isCurrent()) {
          setReplay(value);
          setIndex(Math.max(0, value.dates.length - 1));
        }
      })
      .catch((cause: Error) => { if (request.isCurrent()) setError(cause.message); })
      .finally(() => { if (request.isCurrent()) setLoading(false); });
  }, []);
  useEffect(() => {
    const request = storeRequest.begin();
    setStoreLoading(true);
    setStoreError(null);
    getJson<{ store_id: number; rows: JsonRow[] }>(
      `/api/v1/monitoring/replay/stores?store_id=${storeId}`,
      { signal: request.signal },
    )
      .then((value) => { if (request.isCurrent()) setStoreReplay(value); })
      .catch((cause: Error) => { if (request.isCurrent()) setStoreError(cause.message); })
      .finally(() => { if (request.isCurrent()) setStoreLoading(false); });
  }, [storeId]);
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
  const rollingRows = replay?.performance.filter((row) => row.period === "current" && row.metric_scope === "rolling_7_calendar_day" && row.candidate_id.includes("lightgbm")) ?? [];
  const currentPeriod = replay?.performance.find((row) => row.period === "current" && row.metric_scope === "period" && row.candidate_id.includes("lightgbm"));
  const referencePeriod = replay?.performance.find((row) => row.period === "reference" && row.metric_scope === "period" && row.candidate_id.includes("lightgbm"));
  const lightgbmHistory = replay?.dates.map((day) => {
    const point = dateRows.find((row) => row.window_end_date === day && row.candidate_id.includes("lightgbm"));
    return point ? finiteNumber(point.mae) : null;
  }) ?? [];
  const rollingDates = rollingRows.map((row) => row.window_end_date);
  const rollingMae = rollingRows.map((row) => finiteNumber(row.mae));
  const rollingMape = rollingRows.map((row) => finiteNumber(row.mape));
  const alert = replay?.alerts.find((row) => row.evaluation_date === selectedDate);
  const drift = replay?.summary.distribution_monitoring ?? {};
  const policy = replay?.summary.human_review_policy ?? {};
  const currentQuality = replay?.data_quality.filter((row) => row.period === "current") ?? [];
  const storeRows = storeReplay?.store_id === storeId ? storeReplay.rows : [];
  const syntheticInventory = (replay?.synthetic_business_kpis.inventory_metrics as JsonRow[] | undefined) ?? [];
  return (
    <>
      <PageHeader kicker="MONITORING CENTER" title="Replay the frozen development period." text="Review the accepted retrospective monitoring output from 20 Jun through 03 Jul 2015. This is not a live Rossmann feed." action={<span className="status-badge muted"><span />Historical replay</span>} />
      <StatusMessage loading={loading} error={error} empty={!loading && !error && !replay}>
        {replay && <>
          <Panel title="Replay controls" eyebrow={`${replay.start_date} → ${replay.end_date}`}>
            <div className="replay-controls"><button className="primary-button" onClick={() => { if (index >= replay.dates.length - 1) setIndex(0); setPlaying((value) => !value); }}>{playing ? "Pause" : "Start replay"}</button><button className="secondary-button" onClick={() => { setPlaying(false); setIndex(0); }}>Reset</button><label className="replay-range">Replay date<input type="range" min="0" max={Math.max(0, replay.dates.length - 1)} value={index} onChange={(event) => { setPlaying(false); setIndex(Number(event.target.value)); }} /></label><strong>{selectedDate}</strong><span className="replay-counter">{index + 1} / {replay.dates.length}</span></div>
          </Panel>
          <div className="two-column-grid">
            <Panel title="Daily LightGBM MAE" eyebrow="OBSERVED OPEN=1 · COMMON ROWS"><LineChart labels={replay.dates} lines={[{ label: "Daily MAE · Sales value", color: "#2875e7", values: lightgbmHistory }]} /></Panel>
            <Panel title={`Performance · ${selectedDate ?? ""}`} eyebrow="DEVELOPMENT OUTCOME METRICS"><div className="table-wrap"><table><thead><tr><th>Model</th><th>Rows</th><th>MAE · Sales value</th><th>RMSE · Sales value</th><th>MAPE</th><th>WAPE</th></tr></thead><tbody>{selected.map((row, rowIndex) => <tr key={`${String(row.candidate_id)}-${rowIndex}`}><td>{row.candidate_label}</td><td>{money(row.eligible_rows)}</td><td>{money(row.mae, 1)}</td><td>{money(row.rmse, 1)}</td><td>{percent(row.mape, 1)}</td><td>{percent(row.wape)}</td></tr>)}</tbody></table></div><div className="note-box">Alert status: {String(alert?.status ?? "Unavailable")} · {String(alert?.reason ?? "No alert row")}</div></Panel>
          </div>
          <div className="metric-grid three-metrics">
            <Metric label="Reference LightGBM MAE" value={money(referencePeriod?.mae, 1)} detail="Fixed pooled reference · Sales value" />
            <Metric label="Current LightGBM MAE" value={money(currentPeriod?.mae, 1)} detail={`${money(currentPeriod?.eligible_rows)} common observed open rows`} tone="green" />
            <Metric label="Current degradation streak" value={`${money(policy.latest_consecutive_degraded_dates)} / ${money((policy.threshold as JsonRow | undefined)?.required_consecutive_valid_degraded_calendar_dates)} dates`} detail={`Latest supported increase ${percent(finiteNumber(rollingRows.at(-1)?.mae_change_from_reference_pct) === null ? null : Number(rollingRows.at(-1)?.mae_change_from_reference_pct) / 100)} · three dates required`} tone="amber" />
          </div>
          <div className="two-column-grid">
            <Panel title="Rolling 7-calendar-day MAE" eyebrow="VALID LIGHTGBM WINDOWS · FIXED REFERENCE">
              <LineChart labels={rollingDates} lines={[{ label: "Rolling MAE · Sales value", color: "#2875e7", values: rollingMae }]} />
              <p className="small-note">{rollingRows.length} supported windows; latest changes from reference are {percent(rollingRows.at(-2)?.mae_change_from_reference_pct === null || rollingRows.at(-2)?.mae_change_from_reference_pct === undefined ? null : Number(rollingRows.at(-2)?.mae_change_from_reference_pct) / 100)} and {percent(rollingRows.at(-1)?.mae_change_from_reference_pct === null || rollingRows.at(-1)?.mae_change_from_reference_pct === undefined ? null : Number(rollingRows.at(-1)?.mae_change_from_reference_pct) / 100)}. Escalation requires three consecutive degraded valid dates, so this replay remains pending human review.</p>
            </Panel>
            <Panel title="Rolling MAPE" eyebrow="SAME VALID 7-DAY WINDOWS">
              <LineChart labels={rollingDates} lines={[{ label: "Rolling MAPE", color: "#8b65d9", values: rollingMape }]} />
              <p className="small-note">MAPE uses the accepted positive actual denominator. MAE remains the primary metric.</p>
            </Panel>
          </div>
          <div className="two-column-grid">
            <Panel title="Forecast availability" eyebrow="CURRENT PERIOD · LIGHTGBM">
              <div className="detail-list">
                <div><span>All requested Store-date forecasts</span><strong>{money(currentPeriod?.forecast_available_rows)} / {money(currentPeriod?.forecast_availability_denominator_rows)}</strong></div>
                <div><span>Observed Open=1 label forecasts</span><strong>{money(currentPeriod?.open_label_forecast_available_rows)} / {money(currentPeriod?.open_label_forecast_availability_denominator_rows)}</strong></div>
                <div><span>Selected date common metric rows</span><strong>{money(selected.find((row) => row.candidate_id.includes("lightgbm"))?.eligible_rows)}</strong></div>
              </div>
            </Panel>
            <Panel title="Raw interval coverage" eyebrow="EMPIRICAL DEVELOPMENT COVERAGE">
              <div className="table-wrap"><table><thead><tr><th>Fit</th><th>Origin</th><th>Covered / eligible</th><th>Coverage</th></tr></thead><tbody>{replay.uncertainty_coverage.map((row) => <tr key={String(row.fit_id)}><td>Fit {String(row.fit_id)}</td><td>{String(row.forecast_origin)}</td><td>{money(row.covered_rows)} / {money(row.eligible_rows)}</td><td>{percent(row.coverage)}</td></tr>)}</tbody></table></div>
              <p className="small-note">Nominal 95% raw intervals, evaluated on observed source Open=1 rows. Empirical coverage is not a service guarantee.</p>
            </Panel>
          </div>
          <div className="two-column-grid">
            <Panel title="Store-level retrospective view" eyebrow={`${replay.store_count} SUPPORTED STORES`}>
              <div className="control-row compact"><label>Store<select value={storeId} onChange={(event) => setStoreId(Number(event.target.value))}>{Array.from({ length: 1115 }, (_, position) => position + 1).map((value) => <option key={value} value={value}>Store {value}</option>)}</select></label></div>
              <StatusMessage loading={storeLoading || storeReplay?.store_id !== storeId} error={storeError} empty={!storeRows.length} emptyMessage="No supported Store metrics are available.">
                <div className="table-wrap"><table><thead><tr><th>Model</th><th>Reference rows</th><th>Current rows</th><th>Reference MAE</th><th>Current MAE</th><th>MAE change</th><th>Current open forecast availability</th></tr></thead><tbody>{storeRows.map((row, rowIndex) => <tr key={`${String(row.candidate_id)}-${rowIndex}`}><td>{String(row.candidate_label)}</td><td>{money(row.reference_eligible_rows)}</td><td>{money(row.current_eligible_rows)}</td><td>{money(row.reference_mae, 1)}</td><td>{money(row.current_mae, 1)}</td><td>{percent(row.mae_change_pct === null || row.mae_change_pct === undefined ? null : Number(row.mae_change_pct) / 100)}</td><td>{money(row.current_open_label_forecast_available_rows)} / {money(row.current_open_label_rows)}</td></tr>)}</tbody></table></div>
              </StatusMessage>
              <p className="small-note">Small Store populations are shown with their support counts; this descriptive view does not alter the pooled alert rule.</p>
            </Panel>
            <Panel title="Missing and invalid values" eyebrow="CURRENT 14-DAY REPLAY">
              <div className="table-wrap"><table><thead><tr><th>Diagnostic</th><th>Count</th><th>Denominator</th><th>Status</th></tr></thead><tbody>{currentQuality.filter((row) => /missing|invalid|unknown/i.test(String(row.diagnostic))).map((row, rowIndex) => <tr key={`${String(row.diagnostic)}-${rowIndex}`}><td>{String(row.diagnostic).replaceAll("_", " ")}</td><td>{money(row.value)}</td><td>{money(row.denominator)}</td><td>{String(row.status)}</td></tr>)}</tbody></table></div>
            </Panel>
          </div>
          <Panel title="Synthetic inventory indicators" eyebrow="F03-C · MATCHED SYNTHETIC BASE EPISODES">
            <div className="table-wrap"><table><thead><tr><th>Policy candidate</th><th>Completed episodes</th><th>Simulated cost proxy</th><th>Value fill</th><th>Positive-demand stockout</th><th>Receipt-cycle service</th></tr></thead><tbody>{syntheticInventory.map((row, rowIndex) => <tr key={`${String(row.candidate_id)}-${String(row.policy_id)}-${rowIndex}`}><td>{String(row.candidate_id)} · {String(row.policy_id)}</td><td>{money(row.matched_complete_episodes)}</td><td>{money(row.simulated_holding_plus_shortfall_cost, 0)}</td><td>{percent(row.value_fill_rate)}</td><td>{percent(row.positive_demand_stockout_rate)}</td><td>{percent(row.completed_positive_demand_receipt_cycle_service_rate)}</td></tr>)}</tbody></table></div>
            <p className="small-note">These are synthetic turnover-equivalent simulation results and cost proxies, not observed inventory, actual spending, or realized savings. Receipt-cycle service uses completed positive-demand cycles.</p>
          </Panel>
          <div className="two-column-grid"><Panel title="Human review status" eyebrow="ILLUSTRATIVE COURSE THRESHOLD"><div className="review-status"><strong>{String(policy.status ?? "Unavailable").replaceAll("_", " ")}</strong><p>{String(policy.threshold_validation_claim ?? "")}</p><small>Rule: trailing 7-calendar-day MAE &gt; {percent((finiteNumber((policy.threshold as JsonRow | undefined)?.increase_fraction) ?? 0) + 1)} of fixed reference; {money((policy.threshold as JsonRow | undefined)?.required_consecutive_valid_degraded_calendar_dates)} valid degraded dates required.</small><small>Automatic retraining: {String(policy.automatic_retraining_authorized ?? "Unavailable")}</small></div></Panel><Panel title="Data-quality and drift notes" eyebrow="ACTUAL ARTIFACT STATUS"><div className="detail-list"><div><span>Feature-level drift</span><strong>{String(drift.feature_level_drift_status ?? "Unavailable")}</strong></div><div><span>Why unavailable</span><strong>{String(drift.feature_level_drift_reason ?? "No supported origin-safe predictor values")}</strong></div><div><span>Comparison scope</span><strong>Descriptive distribution distances</strong></div><div><span>Live feed</span><strong>No</strong></div><div><span>Human review record</span><strong>Not present in replay artifact</strong></div></div></Panel></div>
        </>}
      </StatusMessage>
    </>
  );
}

function App() {
  return import.meta.env.VITE_PROFILE === "independent_synthetic_demo"
    ? <IndependentDemoApp />
    : <CanonicalApp />;
}

export default App;
