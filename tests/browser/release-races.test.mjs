import assert from "node:assert/strict";
import test from "node:test";
import { chromium } from "playwright";

const frontendUrl = process.env.F07_FRONTEND_URL ?? "http://127.0.0.1:5173";

test("late forecast streams and inventory responses cannot replace current assumptions", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.addInitScript(() => {
      const nativeFetch = window.fetch.bind(window);
      const wait = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));
      const response = (body, contentType = "application/json") => new Response(body, {
        status: 200,
        headers: { "Content-Type": contentType },
      });
      const historyRows = [{ date: "2015-06-19", sales: 900 }];
      const inventoryResult = (leadTime, coverageDays) => ({
        state: "available",
        case_id: "calendar_closure-20150605-r00--reference",
        scenario_id: "calendar_closure-20150605-r00",
        family: "calendar_closure",
        forecast_origin: "2015-06-05",
        store_id: 1,
        policy_id: "lightgbm_buffer_standing_target",
        supplier_lead_time_days: leadTime,
        protection_period_days: leadTime + 1,
        initial_stock_coverage_days: coverageDays,
        standing_order_up_to_target_value: leadTime === 7 && coverageDays === 6 ? 28222 : 7922,
        trajectory: [],
        interpretation: "Synthetic regression fixture.",
      });
      window.__f07Requests = [];
      window.fetch = async (input, init = {}) => {
        const url = typeof input === "string" ? input : input.url;
        const pathname = new URL(url, window.location.href).pathname;
        if (pathname.endsWith("/health/ready")) return response(JSON.stringify({ status: "ready" }));
        if (pathname.endsWith("/api/v1/catalog")) {
          window.__f07Requests.push({ kind: "catalog" });
          return response(JSON.stringify({ inventory_case_ids: ["calendar_closure-20150605-r00--reference"] }));
        }
        if (pathname.endsWith("/api/v1/on-demand/forecast/stream")) {
          const request = JSON.parse(init.body);
          window.__f07Requests.push({ kind: "forecast", horizon: request.horizon_days });
          const stale = request.horizon_days === 14;
          if (stale) await wait(550);
          else await wait(40);
          const points = Array.from({ length: request.horizon_days }, (_, index) => ({
            date: `2015-06-${String(20 + index).padStart(2, "0")}`,
            horizon: index + 1,
            raw_forecast: 1000 + index,
            operational_forecast: 1000 + index,
            forecast_available: true,
            open_schedule: 1,
          }));
          const result = {
            state: "available",
            mode: "on_demand_recursive",
            model: { model_id: "fixture-lightgbm", model_version: "fixture", num_trees: 180, predictor_contract: "fixture" },
            points,
            uncertainty: { state: "unavailable", reason: "fixture" },
            inventory_recommendation: { state: "not_requested" },
          };
          const events = [
            { event: "request_validated" },
            { event: "model_loaded" },
            { event: "history_context_ready" },
            ...points.map((point) => ({ event: "horizon_completed", horizon: point.horizon })),
            { event: "forecast_result", result },
            ...(stale ? [{ event: "failed", error: { message: "Stale H14 fixture failure" } }] : []),
            { event: "stream_completed" },
          ];
          return response(events.map((event) => JSON.stringify(event)).join("\n") + "\n", "application/x-ndjson");
        }
        if (pathname.endsWith("/api/v1/inference/history")) {
          window.__f07Requests.push({ kind: "history" });
          return response(JSON.stringify({ rows: historyRows }));
        }
        if (pathname.endsWith("/api/v1/inventory/recalculate")) {
          const request = JSON.parse(init.body);
          window.__f07Requests.push({ kind: "inventory", leadTime: request.supplier_lead_time, coverageDays: request.initial_stock_coverage_days });
          if (request.supplier_lead_time === 2) await wait(550);
          else await wait(40);
          return response(JSON.stringify(inventoryResult(request.supplier_lead_time, request.initial_stock_coverage_days)));
        }
        return nativeFetch(input, init);
      };
    });

    await page.goto(frontendUrl);
    await page.getByRole("button", { name: /Forecast lab/i }).click();
    await page.getByLabel("Horizon").selectOption("14");
    await page.getByRole("button", { name: "Generate forecast" }).click();
    await page.waitForFunction(() => window.__f07Requests?.some((item) => item.kind === "forecast" && item.horizon === 14));
    await page.getByLabel("Horizon").selectOption("1");
    const forecastButton = page.locator("button.wide-button");
    await page.waitForFunction(() => {
      const button = document.querySelector("button.wide-button");
      return button && !button.disabled;
    });
    await forecastButton.click();
    await page.getByText("1 / 1", { exact: true }).waitFor();
    await page.waitForTimeout(700);
    assert.equal(await page.getByLabel("Horizon").inputValue(), "1");
    assert.equal(await page.locator(".table-wrap table tbody tr").count(), 1);
    assert.match(await page.locator(".table-wrap table tbody tr").first().innerText(), /H1/);
    assert.equal(await page.locator(".inline-error").count(), 0);
    assert.equal(await page.getByText("1 / 1", { exact: true }).count(), 1);

    await page.getByRole("button", { name: /Inventory simulator/i }).click();
    await page.getByLabel("Supplier lead time").selectOption("2");
    await page.getByLabel("Initial stock coverage").fill("5");
    await page.getByRole("button", { name: "Recalculate inventory policy" }).click();
    await page.waitForFunction(() => window.__f07Requests?.some((item) => item.kind === "inventory" && item.leadTime === 2));
    await page.getByLabel("Supplier lead time").selectOption("7");
    await page.getByLabel("Initial stock coverage").fill("6");
    const inventoryButton = page.locator("button.wide-button");
    await page.waitForFunction(() => {
      const button = document.querySelector("button.wide-button");
      return button && !button.disabled;
    });
    await inventoryButton.click();
    await page.getByText("Protection · 8 days", { exact: true }).waitFor();
    await page.getByText("28,222", { exact: true }).waitFor();
    await page.waitForTimeout(700);
    assert.equal(await page.getByLabel("Supplier lead time").inputValue(), "7");
    assert.equal(await page.getByLabel("Initial stock coverage").inputValue(), "6");
    assert.equal(await page.getByText("Protection · 8 days", { exact: true }).count(), 1);
    assert.equal(await page.getByText("28,222", { exact: true }).count(), 1);
    assert.equal(await page.locator(".inline-error").count(), 0);
  } finally {
    await browser.close();
  }
});
