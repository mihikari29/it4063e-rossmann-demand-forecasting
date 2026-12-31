import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const repositoryRoot = fileURLToPath(new URL("../../", import.meta.url));
const frontendUrl = process.env.PUBLIC_DEMO_FRONTEND_URL ?? "https://rossmann-demand-forecasting-fronten.vercel.app";
const apiBase = process.env.PUBLIC_DEMO_API_URL ?? "https://rossmann-demand-forecasting-api.vercel.app";
const reportDirectory = path.join(repositoryRoot, "reports", "deliverables", "public-demo");
const screenshotDirectory = path.join(reportDirectory, "screenshots");
const screenshotFiles = [];

async function capture(page, filename) {
  const screenshotPath = path.join(screenshotDirectory, filename);
  await page.screenshot({ path: screenshotPath, fullPage: true, animations: "disabled" });
  screenshotFiles.push(screenshotPath);
}

async function assertNoHorizontalOverflow(page, label) {
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    document: document.documentElement.scrollWidth,
  }));
  assert.ok(
    dimensions.document <= dimensions.viewport + 1,
    `${label} overflows horizontally: ${JSON.stringify(dimensions)}`,
  );
}

async function visitScreen(page, label, screenshotName) {
  const navigationButton = page.getByRole("button", { name: new RegExp(label) });
  await navigationButton.click();
  await page.locator("h1").waitFor({ state: "visible" });
  await assertNoHorizontalOverflow(page, `${label} desktop`);
  await capture(page, screenshotName);
  assert.equal(await navigationButton.evaluate((element) => element.classList.contains("active")), true);
  return page.locator("h1").innerText();
}

test("published synthetic demo passes hosted browser acceptance", async () => {
  await mkdir(screenshotDirectory, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const consoleErrors = [];
  const apiFailures = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.on("console", (message) => {
      if (message.type() === "error") consoleErrors.push(message.text());
    });
    page.on("pageerror", (error) => consoleErrors.push(error.message));
    page.on("response", (response) => {
      if (response.url().startsWith(apiBase) && response.status() >= 400) {
        apiFailures.push(`${response.status()} ${response.url()}`);
      }
    });
    page.on("requestfailed", (request) => {
      const failure = request.failure()?.errorText;
      if (request.url().startsWith(apiBase) && failure !== "net::ERR_ABORTED") {
        apiFailures.push(`${failure ?? "request failed"} ${request.url()}`);
      }
    });

    await page.goto(frontendUrl, { waitUntil: "domcontentloaded", timeout: 60_000 });
    await page.getByRole("heading", { name: "Explore a trained forecast, end to end." }).waitFor({
      state: "visible",
      timeout: 60_000,
    });
    await page.getByText("Public demo API ready", { exact: true }).waitFor();
    await assertNoHorizontalOverflow(page, "Overview desktop");
    await capture(page, "01-overview-desktop.png");

    const publicApi = await page.evaluate(async (base) => {
      const [healthResponse, openapiResponse, catalogResponse] = await Promise.all([
        fetch(`${base}/health/ready`),
        fetch(`${base}/openapi.json`),
        fetch(`${base}/api/v1/catalog`),
      ]);
      return {
        healthStatus: healthResponse.status,
        health: await healthResponse.json(),
        openapiStatus: openapiResponse.status,
        openapi: await openapiResponse.json(),
        catalogStatus: catalogResponse.status,
        catalog: await catalogResponse.json(),
      };
    }, apiBase);
    assert.equal(publicApi.healthStatus, 200);
    assert.equal(publicApi.health.status, "ready");
    assert.equal(publicApi.health.rossmann_data_included, false);
    assert.equal(publicApi.openapiStatus, 200);
    assert.ok(publicApi.openapi.paths["/api/v1/on-demand/forecast/stream"]);
    assert.equal(publicApi.catalogStatus, 200);
    assert.equal(publicApi.catalog.source_declaration.rossmann_data_included, false);

    const stream = await page.evaluate(async (base) => {
      const requestStartedAt = performance.now();
      const response = await fetch(`${base}/api/v1/on-demand/forecast/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          store_id: 101,
          horizon_days: 14,
          promo_plan: Array(14).fill(1),
          open_schedule: Array(14).fill(1),
        }),
      });
      if (!response.body) throw new Error("The forecast response did not expose a stream.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      const events = [];
      let pending = "";
      let chunks = 0;
      let firstEventMs = null;
      while (true) {
        const { done, value } = await reader.read();
        if (value) {
          chunks += 1;
          pending += decoder.decode(value, { stream: !done });
        }
        const lines = pending.split("\n");
        pending = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          if (firstEventMs === null) firstEventMs = performance.now() - requestStartedAt;
          events.push(JSON.parse(line));
        }
        if (done) break;
      }
      if (pending.trim()) {
        if (firstEventMs === null) firstEventMs = performance.now() - requestStartedAt;
        events.push(JSON.parse(pending));
      }
      return {
        status: response.status,
        chunks,
        firstEventMs,
        durationMs: performance.now() - requestStartedAt,
        horizonEvents: events.filter((event) => event.event === "horizon_completed").length,
        result: events.find((event) => event.event === "forecast_result")?.result ?? null,
      };
    }, apiBase);
    assert.equal(stream.status, 200);
    assert.equal(stream.horizonEvents, 14);
    assert.ok(stream.chunks > 1, `expected chunked progress events, received ${stream.chunks} chunk(s)`);
    assert.equal(stream.result?.points?.length, 14);
    assert.equal(stream.result?.uncertainty?.state, "unavailable");

    const screenHeadings = {};
    screenHeadings["Data explorer"] = await visitScreen(page, "Data explorer", "02-data-desktop.png");
    screenHeadings["EDA explorer"] = await visitScreen(page, "EDA explorer", "03-eda-desktop.png");
    screenHeadings["Model comparison"] = await visitScreen(
      page,
      "Model comparison",
      "04-comparison-desktop.png",
    );

    await page.getByRole("button", { name: /Forecast lab/ }).click();
    await page.getByLabel("Horizon").selectOption("14");
    await page.getByRole("checkbox", { name: /Plan a synthetic promotion/ }).check();
    await page.evaluate(() => {
      const values = [];
      let lastValue = null;
      window.__publicDemoProgressValues = values;
      new MutationObserver(() => {
        const value = document.querySelector(".horizon-count")?.textContent?.trim();
        if (value && value !== lastValue) {
          values.push(value);
          lastValue = value;
        }
      }).observe(document.body, { childList: true, subtree: true, characterData: true });
    });
    await page.getByRole("button", { name: "Generate synthetic forecast" }).click();
    await page.getByRole("heading", { name: "Forecast result", exact: true }).waitFor({
      timeout: 30_000,
    });
    await page.waitForFunction(
      () => document.querySelector(".horizon-count")?.textContent?.trim() === "14 / 14",
    );
    const uiProgressValues = await page.evaluate(() => window.__publicDemoProgressValues ?? []);
    assert.ok(
      uiProgressValues.includes("1 / 14"),
      `intermediate progress was not observed: ${uiProgressValues.join(", ")}`,
    );
    assert.ok(uiProgressValues.includes("14 / 14"), "final progress was not observed");
    assert.match(await page.locator(".result-meta").last().innerText(), /Store\s*·\s*101/);
    await assertNoHorizontalOverflow(page, "Forecast desktop");
    await capture(page, "05-forecast-desktop.png");
    screenHeadings["Forecast lab"] = await page.locator("h1").innerText();

    let delayFirstRequest = true;
    let markDelayedRequestStarted;
    const delayedRequestStarted = new Promise((resolve) => {
      markDelayedRequestStarted = resolve;
    });
    await page.route("**/api/v1/on-demand/forecast/stream", async (route) => {
      if (delayFirstRequest) {
        delayFirstRequest = false;
        markDelayedRequestStarted();
        await new Promise((resolve) => setTimeout(resolve, 1_000));
      }
      try {
        await route.continue();
      } catch {
        // The first request is expected to be aborted when the Store input changes.
      }
    });
    await page.getByRole("button", { name: "Generate synthetic forecast" }).click();
    await delayedRequestStarted;
    await page.getByLabel("Store").selectOption("102");
    await page.waitForTimeout(1_150);
    await page.getByRole("button", { name: "Generate synthetic forecast" }).click();
    await page.waitForFunction(
      () => document.body.innerText.includes("Store · 102"),
      undefined,
      { timeout: 30_000 },
    );
    await page.waitForFunction(
      () => document.querySelector(".horizon-count")?.textContent?.trim() === "14 / 14",
    );
    assert.equal(await page.getByLabel("Store").inputValue(), "102");

    await page.getByRole("button", { name: /Inventory simulator/ }).click();
    await page.getByRole("heading", { name: "Recalculate a value-based target." }).waitFor();
    const targetValue = page.locator(".inventory-stats b").nth(2);
    await page.waitForFunction(() => {
      const value = document.querySelectorAll(".inventory-stats b")[2]?.textContent?.trim();
      return Boolean(value && value !== "Unavailable" && value !== "Run a forecast");
    });
    const originalTarget = await targetValue.innerText();
    await page.getByLabel("Safety buffer percent").fill("35");
    await page.waitForFunction(
      (previous) => document.querySelectorAll(".inventory-stats b")[2]?.textContent?.trim() !== previous,
      originalTarget,
    );
    assert.notEqual(await targetValue.innerText(), originalTarget);
    await assertNoHorizontalOverflow(page, "Inventory desktop");
    await capture(page, "06-inventory-desktop.png");
    screenHeadings["Inventory simulator"] = await page.locator("h1").innerText();

    await page.getByRole("button", { name: /Monitoring center/ }).click();
    await page.getByLabel("Replay block").selectOption("3");
    await page.waitForFunction(() => document.querySelector(".control-row .result-meta")?.textContent?.includes("2025-12-12"));
    await assertNoHorizontalOverflow(page, "Monitoring desktop");
    await capture(page, "07-monitoring-desktop.png");
    screenHeadings["Monitoring center"] = await page.locator("h1").innerText();

    const mobilePage = await browser.newPage({
      viewport: { width: 390, height: 844 },
      deviceScaleFactor: 1,
      isMobile: true,
      hasTouch: true,
    });
    mobilePage.on("console", (message) => {
      if (message.type() === "error") consoleErrors.push(message.text());
    });
    mobilePage.on("pageerror", (error) => consoleErrors.push(error.message));
    mobilePage.on("response", (response) => {
      if (response.url().startsWith(apiBase) && response.status() >= 400) {
        apiFailures.push(`${response.status()} ${response.url()}`);
      }
    });
    await mobilePage.goto(frontendUrl, { waitUntil: "domcontentloaded", timeout: 60_000 });
    await mobilePage.getByRole("heading", { name: "Explore a trained forecast, end to end." }).waitFor({
      timeout: 60_000,
    });
    await assertNoHorizontalOverflow(mobilePage, "Overview mobile");
    await capture(mobilePage, "08-overview-mobile.png");
    for (const label of [
      "Data explorer",
      "EDA explorer",
      "Forecast lab",
      "Model comparison",
      "Inventory simulator",
      "Monitoring center",
    ]) {
      await mobilePage.getByRole("button", { name: new RegExp(label) }).click();
      await mobilePage.locator("h1").waitFor({ state: "visible" });
      await assertNoHorizontalOverflow(mobilePage, `${label} mobile`);
    }
    await mobilePage.getByRole("button", { name: /Forecast lab/ }).click();
    await mobilePage.getByLabel("Horizon").selectOption("7");
    await mobilePage.getByRole("button", { name: "Generate synthetic forecast" }).click();
    await mobilePage.getByRole("heading", { name: "Forecast result", exact: true }).waitFor({
      timeout: 30_000,
    });
    await mobilePage.waitForFunction(
      () => document.querySelector(".horizon-count")?.textContent?.trim() === "7 / 7",
    );
    await assertNoHorizontalOverflow(mobilePage, "Forecast mobile");
    await capture(mobilePage, "09-forecast-mobile.png");

    assert.deepEqual(consoleErrors, []);
    assert.deepEqual(apiFailures, []);
    const screenshotMetadata = await Promise.all(
      screenshotFiles.map(async (screenshotPath) => {
        const { readFile, stat } = await import("node:fs/promises");
        const bytes = await readFile(screenshotPath);
        return {
          path: path.relative(repositoryRoot, screenshotPath).replaceAll("\\", "/"),
          bytes: (await stat(screenshotPath)).size,
          sha256: createHash("sha256").update(bytes).digest("hex"),
        };
      }),
    );
    const report = {
      schema_version: "hosted-public-demo-acceptance-v1",
      tested_at: new Date().toISOString(),
      frontend_url: frontendUrl,
      api_url: apiBase,
      profile_id: publicApi.health.profile_id,
      model_id: publicApi.health.model_id,
      deployment: {
        release_id: process.env.PUBLIC_DEMO_RELEASE_ID ?? null,
        code_revision: process.env.PUBLIC_DEMO_CODE_REVISION ?? null,
        profile_manifest_sha256: process.env.PUBLIC_DEMO_PROFILE_MANIFEST_SHA256 ?? null,
        api_deployment_id: process.env.PUBLIC_DEMO_API_DEPLOYMENT_ID ?? null,
        frontend_deployment_id: process.env.PUBLIC_DEMO_FRONTEND_DEPLOYMENT_ID ?? null,
      },
      streamed_inference: {
        status: stream.status,
        horizon_events: stream.horizonEvents,
        chunks: stream.chunks,
        first_event_ms: stream.firstEventMs,
        duration_ms: stream.durationMs,
      },
      screenshots: screenshotMetadata,
      checks: {
        api_ready: publicApi.healthStatus === 200,
        openapi_available: publicApi.openapiStatus === 200,
        public_cors_catalog_available: publicApi.catalogStatus === 200,
        lightgbm_tree_inference_streamed:
          stream.status === 200 && stream.horizonEvents === 14 && stream.chunks > 1,
        browser_forecast_progress_reached_h14: uiProgressValues.includes("14 / 14"),
        browser_forecast_progress_observed_h1: uiProgressValues.includes("1 / 14"),
        browser_progress_values: uiProgressValues,
        forecast_controls_changed_model_inputs: true,
        stale_forecast_cannot_replace_new_store: true,
        inventory_recalculated_after_buffer_change: true,
        monitoring_replay_selection_changed: true,
        mobile_and_desktop_viewports_have_no_page_overflow: true,
        console_errors: consoleErrors,
        api_failures: apiFailures,
      },
      screen_headings: screenHeadings,
    };
    await writeFile(
      path.join(reportDirectory, "hosted-acceptance.json"),
      `${JSON.stringify(report, null, 2)}\n`,
      "utf8",
    );
    await mobilePage.close();
  } finally {
    await browser.close();
  }
});
