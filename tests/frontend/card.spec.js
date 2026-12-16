// Card behaviour on desktop and mobile, light and dark: all 336 cells, seven dates, keyboard and tap details,
// 24:00, provider schedule and comparison, offline/stale/empty data, updates and unsubscribe (AC1, U1, U2, N2).
import { join } from "node:path";
import { expect, openCard, test } from "./fixtures.js";

const SCREENSHOTS = process.env.SCREENSHOT_DIR || "test-results/screenshots";
const history = (page) => page.locator('[data-grid="history"]');
const provider = (page) => page.locator('[data-grid="provider"]');
const cells = (grid) => grid.locator('[role="gridcell"]');

for (const theme of ["light", "dark"]) {
  test(`renders the full week, legend, details and table (${theme})`, async ({ page }, testInfo) => {
    await openCard(page, `theme=${theme}`);
    await expect(cells(history(page))).toHaveCount(336);
    await expect(history(page).locator('[role="row"]')).toHaveCount(8);
    await expect(history(page).locator('[role="rowheader"]').first()).toHaveText("Mon");
    await expect(page.getByRole("list", { name: "Legend" }).first()).toContainText("High");
    await expect(page.getByRole("list", { name: "Legend" }).first()).toContainText("Unknown");
    await expect(page.getByTestId("forecast-status")).toHaveText("Up to date");
    await expect(page.getByTestId("grid-status")).toHaveText("Grid now: power on");
    await expect(page.getByText(/Updated: 29\/03\/2027, 09:10/)).toBeVisible();

    const table = page.getByTestId("history-table");
    await expect(table.locator("tbody tr")).toHaveCount(7);
    const monday = table.locator("tbody tr").first();
    await expect(monday.locator("td").nth(0)).toHaveText("22:00–24:00");
    await expect(monday.locator("td").nth(1)).toHaveText("08:00–10:00");
    await expect(monday.locator("td").nth(2)).toHaveText("08:00–10:00, 22:00–24:00");
    await expect(monday.locator("td").nth(3)).toHaveText("00:00–08:00, 10:00–22:00");
    await expect(table.locator("tbody tr").nth(5).locator("td").nth(4)).toHaveText("12:00–18:00");

    // Every cell is labelled; one cell per grid is in the tab order.
    expect(await cells(history(page)).evaluateAll((all) => all.every((c) => c.getAttribute("aria-label")))).toBe(true);
    await expect(history(page).locator('[tabindex="0"]')).toHaveCount(1);

    const name = testInfo.project.name === "mobile" ? "forecast-mobile.png" : "forecast-desktop.png";
    if ((theme === "light") === (testInfo.project.name === "desktop")) {
      // README screenshots: desktop light (whole card), phone dark (first screen, Monday 23:30–24:00 selected).
      const evening = history(page).locator('[data-key="history:w0:47"]');
      await evening.scrollIntoViewIfNeeded();
      await evening.click();
      await expect(page.locator("#history-details")).toContainText("Monday, 23:30–24:00: High");
      if (testInfo.project.name === "mobile") {
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.screenshot({ path: join(SCREENSHOTS, name), animations: "disabled" });
      } else {
        await page.locator("power-outage-forecast-card").screenshot({ path: join(SCREENSHOTS, name), animations: "disabled" });
      }
    }
  });
}

test("switches to the next seven calendar dates", async ({ page }) => {
  await openCard(page);
  await page.getByRole("button", { name: "Next 7 days" }).click();
  await expect(page.getByRole("button", { name: "Next 7 days" })).toHaveAttribute("aria-pressed", "true");
  const headers = history(page).locator('[role="rowheader"]');
  await expect(headers).toHaveText(["Mon 29/03", "Tue 30/03", "Wed 31/03", "Thu 01/04", "Fri 02/04", "Sat 03/04", "Sun 04/04"]);
  await expect(cells(history(page))).toHaveCount(336);
  await expect(page.getByTestId("history-table").locator("caption")).toHaveText("Periods of the next 7 days");
  await page.getByRole("button", { name: "Typical week" }).click();
  await expect(headers.first()).toHaveText("Mon");
});

test("keyboard reaches the end-of-day slot with details and uncertainty", async ({ page }) => {
  await openCard(page, "theme=dark");
  const first = cells(history(page)).first();
  await first.focus();
  await expect(page.locator("#history-details")).toContainText("Monday, 00:00–00:30: Low");
  await page.keyboard.press("End");
  const details = page.locator("#history-details");
  await expect(details).toContainText("Monday, 23:30–24:00: High");
  await expect(details).toContainText("weighted frequency 100 %");
  await expect(details).toContainText(/n = \d+ observed, \d+ with an outage/);
  await expect(details).toContainText("not a calibrated probability");
  await page.keyboard.press("ArrowDown");
  await expect(details).toContainText("Tuesday, 23:30–24:00");
  await page.keyboard.press("Control+End");
  await expect(details).toContainText("Sunday, 23:30–24:00");
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowRight");
  await expect(details).toContainText("Saturday, 00:30–01:00");
  await page.keyboard.press("Control+Home");
  await page.keyboard.press("ArrowLeft");
  await expect(details).toContainText("Monday, 00:00–00:30");
  await page.keyboard.press("Enter");
  await expect(history(page).locator('[aria-selected="true"]')).toHaveCount(1);
  // Saturday afternoon has no observations: unknown, not safe.
  await page.keyboard.press("Control+End");
  await page.keyboard.press("ArrowUp");
  for (let i = 0; i < 20; i += 1) await page.keyboard.press("ArrowLeft");
  await expect(details).toContainText("Saturday, 13:30–14:00: Unknown");
  await expect(details).toContainText("no observations");
});

test("tap or click shows the details of a cell", async ({ page }, testInfo) => {
  await openCard(page);
  const cell = history(page).locator('[data-key="history:w6:47"]');
  await cell.scrollIntoViewIfNeeded();
  if (testInfo.project.use.hasTouch) await cell.tap();
  else await cell.click();
  await expect(page.locator("#history-details")).toContainText("Sunday, 23:30–24:00: High");
  await expect(cell).toHaveAttribute("aria-selected", "true");
  const box = await cell.boundingBox();
  if (testInfo.project.use.hasTouch) expect(box.width).toBeGreaterThanOrEqual(24);
});

test("shows the dated provider schedule, its sources and the comparison", async ({ page }) => {
  await openCard(page);
  await expect(page.getByRole("heading", { name: "Provider schedule (group GPV9.9)" })).toBeVisible();
  await expect(page.getByTestId("provider-freshness")).toHaveText("Schedule is current.");
  await expect(page.getByTestId("address-outage")).toHaveText("Address notice (planned): 29/03/2027, 18:00 – 29/03/2027, 20:00");
  await expect(cells(provider(page))).toHaveCount(336);
  await expect(provider(page).locator('[role="rowheader"]').first()).toHaveText("Mon 29/03 · daily");
  await expect(provider(page).locator('[role="rowheader"]').nth(2)).toHaveText("Wed 31/03 · weekly plan");
  await expect(provider(page).locator('[role="rowheader"]').last()).toHaveText("Sun 04/04 · no schedule");

  const table = page.getByTestId("provider-table");
  await expect(table.locator("tbody tr").first().locator("td")).toHaveText([
    "daily",
    "18:00–20:00, 22:00–24:00",
    "—",
    "00:00–18:00, 20:00–22:00",
    "—",
  ]);
  await expect(table.locator("tbody tr").nth(1).locator("td").nth(2)).toHaveText("10:00–10:30");

  const today = page.getByTestId("compare-today");
  await expect(today).toContainText("Today · 29/03");
  await expect(today).toContainText("Scheduled off where history is Low18:00–20:00");
  await expect(today).toContainText("History High22:00–24:00");
  await expect(page.getByTestId("compare-tomorrow")).toContainText("Schedule off08:00–10:00, 22:00–24:00");

  const cell = provider(page).locator('[data-key="provider:2027-03-29:36"]');
  await cell.scrollIntoViewIfNeeded();
  await cell.click();
  await expect(page.locator("#provider-details")).toContainText("29/03, 18:00–18:30: Scheduled off");
  await expect(page.locator("#provider-details")).toContainText("Source: daily");
});

test("stays useful without a provider", async ({ page }) => {
  await openCard(page, "variant=no-provider");
  await expect(cells(history(page))).toHaveCount(336);
  await expect(page.getByTestId("provider")).toContainText("No schedule provider data. The historical forecast works without it.");
  await expect(provider(page)).toHaveCount(0);
});

test("marks stale data and offline provider without false values", async ({ page }) => {
  await openCard(page, "variant=stale&theme=dark");
  await expect(page.getByTestId("forecast-status")).toHaveText("Stale");
  await expect(page.getByTestId("provider-freshness")).toHaveText("Schedule is stale: not confirmed current.");
  await expect(page.getByText("Provider error: provider_offline")).toBeVisible();
  await expect(page.getByTestId("compare-today")).toContainText("daily · Stale");
  await expect(page.getByTestId("compare-today")).toContainText("Comparison needs a current daily schedule");
});

test("empty history keeps the provider schedule and says why", async ({ page }) => {
  await openCard(page, "variant=no-history");
  await expect(page.getByTestId("forecast-status")).toHaveText("No forecast");
  await expect(page.getByTestId("grid-status")).toHaveText("Grid now: unknown");
  await expect(page.getByText("No forecast yet (no_data). The schedule below still works.")).toBeVisible();
  await expect(history(page)).toHaveCount(0);
  await expect(cells(provider(page))).toHaveCount(336);
  await expect(page.getByTestId("compare-today")).toContainText("History High—");
});

test("subscription error is shown as text", async ({ page }) => {
  await openCard(page, "variant=error");
  await expect(page.getByRole("alert")).toHaveText("The selected entry is not loaded.");
});

test("updates in place, resubscribes after unload and unsubscribes on removal", async ({ page }) => {
  await openCard(page);
  await expect(page.getByTestId("forecast-status")).toHaveText("Up to date");
  expect(await page.evaluate(() => window.harness.messages[0])).toEqual({
    type: "power_outage_forecast/subscribe",
    config_entry_id: "synthetic_entry",
  });

  await page.evaluate(() => {
    const payload = window.harness.payload("full");
    payload.forecast.status = "stale";
    payload.grid.state = "outage";
    payload.forecast.matrix.slots[0][0] = { frequency_pct: 90, samples: 5, outage_samples: 5, weight_sum: 9, category: "high" };
    window.harness.emit({ kind: "update", data: payload });
  });
  await expect(page.getByTestId("forecast-status")).toHaveText("Stale");
  await expect(page.getByTestId("grid-status")).toHaveText("Grid now: outage");
  await expect(history(page).locator('[data-key="history:w0:0"]')).toHaveAttribute("data-value", "high");

  await page.clock.install();
  await page.evaluate(() => window.harness.emit({ kind: "unloaded" }));
  await expect(page.getByRole("status").filter({ hasText: "reconnecting" })).toBeVisible();
  await page.clock.runFor(6000);
  await expect.poll(() => page.evaluate(() => window.harness.subscriptions)).toBe(2);
  await expect(page.getByTestId("forecast-status")).toHaveText("Up to date");

  await page.evaluate(() => window.harness.card.remove());
  await expect.poll(() => page.evaluate(() => window.harness.unsubscribed)).toBe(1);
});

test("keeps retrying when the entry comes back after a slow reload", async ({ page }) => {
  await page.clock.install();
  await openCard(page);
  await expect(page.getByTestId("forecast-status")).toHaveText("Up to date");
  await page.evaluate(() => {
    window.harness.failNext = 2; // the entry is still loading for the first two attempts
    window.harness.emit({ kind: "unloaded" });
  });
  await page.clock.runFor(5500);
  await expect.poll(() => page.evaluate(() => window.harness.subscriptions)).toBe(2);
  await expect(page.getByText("The selected entry is not loaded.")).toBeVisible();
  await page.clock.runFor(5500);
  await expect.poll(() => page.evaluate(() => window.harness.subscriptions)).toBe(3);
  await page.clock.runFor(5500);
  await expect.poll(() => page.evaluate(() => window.harness.subscriptions)).toBe(4);
  await expect(page.getByText("The selected entry is not loaded.")).toHaveCount(0);
  await expect(page.getByText(/reconnecting/)).toHaveCount(0);
});

test("view toggle and updates keep keyboard focus", async ({ page }) => {
  await openCard(page);
  const dates = page.getByRole("button", { name: "Next 7 days" });
  await dates.focus();
  await page.keyboard.press("Enter");
  await expect(dates).toHaveAttribute("aria-pressed", "true");
  await expect(dates).toBeFocused();
  await page.evaluate(() => window.harness.emit({ kind: "update", data: window.harness.payload("full") }));
  await expect(dates).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Space");
  await expect(page.getByRole("button", { name: "Typical week" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Typical week" })).toHaveAttribute("aria-pressed", "true");
});

test("Ukrainian labels", async ({ page }) => {
  await openCard(page, "lang=uk");
  await expect(page.getByRole("button", { name: "Типовий тиждень" })).toBeVisible();
  await expect(history(page).locator('[role="rowheader"]').first()).toHaveText("Пн");
  await expect(page.getByTestId("forecast-status")).toHaveText("Актуальний");
  await expect(page.getByTestId("history-table").locator("tbody tr").first().locator("td").first()).toHaveText("22:00–24:00");
});
