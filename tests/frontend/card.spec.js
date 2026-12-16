// Card behaviour on desktop and mobile, light and dark: Today figures, all 336 cells, seven dates, keyboard and tap
// hints, 24:00, provider schedule in the history's row order, offline/stale/empty data, updates and unsubscribe.
import { join } from "node:path";
import { expect, openCard, test } from "./fixtures.js";

const SCREENSHOTS = process.env.SCREENSHOT_DIR || "test-results/screenshots";
const history = (page) => page.locator('[data-grid="history"]');
const provider = (page) => page.locator('[data-grid="provider"]');
const cells = (grid) => grid.locator('[role="gridcell"]');

for (const theme of ["light", "dark"]) {
  test(`renders Today, the full week, legend and solid colours (${theme})`, async ({ page }, testInfo) => {
    await openCard(page, `theme=${theme}`);
    await expect(cells(history(page))).toHaveCount(336);
    await expect(history(page).locator('[role="row"]')).toHaveCount(8);
    await expect(history(page).locator('[role="rowheader"]').first()).toHaveText("Mon");
    await expect(page.getByRole("list", { name: "Legend" }).first()).toContainText("High");
    await expect(page.getByRole("list", { name: "Legend" }).first()).toContainText("Unknown");
    await expect(page.getByTestId("forecast-status")).toHaveText("Up to date");
    await expect(page.getByTestId("grid-status")).toHaveText("Grid now: power on");
    await expect(page.getByText(/Updated: 29\/03\/2027, 09:10/)).toBeVisible();

    // Today: Monday 09:10 Kyiv is in 09:00–09:30 (Variable); Monday has four High half-hours = 2 h.
    await expect(page.getByTestId("risk-now")).toContainText("Variable");
    await expect(page.getByTestId("risk-now")).toContainText("09:00–09:30");
    await expect(page.getByTestId("expected-today")).toContainText("2 h");
    await expect(history(page).locator('[aria-current="time"]')).toHaveAttribute("data-key", "history:w0:18");
    await expect(page.getByTestId("history-table")).toHaveCount(0);
    // Solid colours: no stripes or dots.
    const high = history(page).locator('[data-key="history:w0:47"]');
    expect(await high.evaluate((el) => getComputedStyle(el).backgroundImage)).toBe("none");

    // Every cell is labelled with its frequency; one cell per grid is in the tab order.
    expect(await cells(history(page)).evaluateAll((all) => all.every((c) => /n = \d+/.test(c.getAttribute("aria-label"))))).toBe(true);
    await expect(history(page).locator('[tabindex="0"]')).toHaveCount(1);

    const name = testInfo.project.name === "mobile" ? "forecast-mobile.png" : "forecast-desktop.png";
    if ((theme === "light") === (testInfo.project.name === "desktop")) {
      // README screenshots: desktop light (whole card), phone dark (first screen, Monday 23:30–24:00 selected).
      const evening = history(page).locator('[data-key="history:w0:47"]');
      await evening.scrollIntoViewIfNeeded();
      await evening.click();
      await expect(page.locator("#history-hint")).toContainText("Monday, 23:30–24:00: High");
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
  await page.getByRole("button", { name: "Typical week" }).click();
  await expect(headers.first()).toHaveText("Mon");
});

test("keyboard reaches the end-of-day slot with its hint", async ({ page }) => {
  await openCard(page, "theme=dark");
  const first = cells(history(page)).first();
  await first.focus();
  await expect(page.locator("#history-hint")).toContainText("Monday, 00:00–00:30: Low");
  await page.keyboard.press("End");
  const details = page.locator("#history-hint");
  await expect(details).toContainText("Monday, 23:30–24:00: High");
  await expect(details).toContainText("weighted frequency 100 %");
  await expect(details).toContainText(/n = \d+ observed, \d+ with an outage/);
  await expect(page.getByText(/not a calibrated probability/)).toBeVisible();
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

test("tap or click shows the hint of a cell", async ({ page }, testInfo) => {
  await openCard(page);
  const cell = history(page).locator('[data-key="history:w6:47"]');
  await cell.scrollIntoViewIfNeeded();
  if (testInfo.project.use.hasTouch) await cell.tap();
  else await cell.click();
  await expect(page.locator("#history-hint")).toContainText("Sunday, 23:30–24:00: High");
  await expect(cell).toHaveAttribute("aria-selected", "true");
  const box = await cell.boundingBox();
  if (testInfo.project.use.hasTouch) expect(box.width).toBeGreaterThanOrEqual(24);
});

test("shows the dated provider schedule and its sources", async ({ page }) => {
  await openCard(page);
  await expect(page.getByRole("heading", { name: "Provider schedule (group GPV9.9)" })).toBeVisible();
  await expect(page.getByTestId("provider-freshness")).toContainText("Schedule is current.");
  await expect(page.getByTestId("address-outage")).toHaveText("Address notice (planned): 29/03/2027, 18:00 – 29/03/2027, 20:00");
  await expect(cells(provider(page))).toHaveCount(336);
  await expect(provider(page).locator('[role="rowheader"]')).toHaveText(["Mon 29/03", "Tue 30/03", "Wed 31/03", "Thu 01/04", "Fri 02/04", "Sat 03/04", "Sun 04/04"]);
  await expect(page.getByTestId("provider-table")).toHaveCount(0);
  await expect(provider(page).locator('[aria-current="time"]')).toHaveAttribute("data-key", "provider:2027-03-29:18");

  const cell = provider(page).locator('[data-key="provider:2027-03-31:20"]');
  await expect(cell).toHaveAttribute("aria-label", /weekly plan/);
  await cell.scrollIntoViewIfNeeded();
  await cell.click();
  await expect(page.locator("#provider-hint")).toContainText("Wednesday 31/03, 10:00–10:30");
  await expect(page.locator("#provider-hint")).toContainText("weekly plan");
});

test("provider rows follow the history order in both views", async ({ page }) => {
  await openCard(page);
  // Provider days published from Wednesday: the typical week still reads Monday..Sunday.
  await page.evaluate(() => {
    const payload = window.harness.payload("full");
    for (const day of payload.provider.days) {
      const d = new Date(`${day.date}T00:00:00Z`);
      d.setUTCDate(d.getUTCDate() + 2);
      day.date = d.toISOString().slice(0, 10);
    }
    window.harness.emit({ kind: "update", data: payload });
  });
  const headers = provider(page).locator('[role="rowheader"]');
  await expect(headers).toHaveText(["Mon 05/04", "Tue 06/04", "Wed 31/03", "Thu 01/04", "Fri 02/04", "Sat 03/04", "Sun 04/04"]);
  await page.getByRole("button", { name: "Next 7 days" }).click();
  // Dates view: the history's dates; days the provider does not cover are marked, not shifted.
  await expect(headers).toHaveText(["Mon 29/03", "Tue 30/03", "Wed 31/03", "Thu 01/04", "Fri 02/04", "Sat 03/04", "Sun 04/04"]);
  await expect(history(page).locator('[role="rowheader"]').first()).toHaveText("Mon 29/03");
  await expect(provider(page).locator('[data-key="provider:2027-03-29:0"]')).toHaveAttribute("aria-label", /Unknown · no schedule/);
  await expect(provider(page).locator('[data-key="provider:2027-03-31:0"]')).toHaveAttribute("aria-label", /daily/);
});

test("Today figures follow the payload: time zones, midnight, unknown and missing days", async ({ page }) => {
  await openCard(page);
  // Sends the synthetic payload after `mutate(payload)`; Playwright serialises the function's source.
  const emit = (mutate) =>
    page.evaluate(`(() => {
      const payload = window.harness.payload("full");
      (${mutate})(payload);
      window.harness.emit({ kind: "update", data: payload });
    })()`);
  const risk = page.getByTestId("risk-now");
  const hours = page.getByTestId("expected-today");

  await emit((payload) => {
    payload.now = "2027-03-29T20:40:00+00:00";
  }); // 23:40 Kyiv: last slot of the day
  await expect(risk).toContainText("High");
  await expect(risk).toContainText("23:30–24:00");
  await expect(history(page).locator('[aria-current="time"]')).toHaveAttribute("data-key", "history:w0:47");

  // History in New York (23:10 on Monday), provider in Kyiv (06:10 on Tuesday): each map marks its own now.
  await emit((payload) => {
    payload.now = "2027-03-30T03:10:00+00:00";
    payload.forecast.matrix.timezone = "America/New_York";
  });
  await expect(risk).toContainText("23:00–23:30");
  await expect(history(page).locator('[aria-current="time"]')).toHaveAttribute("data-key", "history:w0:46");
  await expect(provider(page).locator('[aria-current="time"]')).toHaveAttribute("data-key", "provider:2027-03-30:12");

  await emit((payload) => {
    payload.projection[0].categories.fill("unknown", 0, 8);
  });
  await expect(hours).toContainText("2 h");
  await expect(hours).toContainText("4 h without data");

  await emit((payload) => {
    payload.projection[0].categories.fill("unknown");
  });
  await expect(risk).toContainText("Unknown");
  await expect(hours).toContainText("Unknown");

  await emit((payload) => {
    payload.now = "2027-04-20T08:00:00+00:00";
  });
  await expect(page.getByTestId("today")).toContainText("No forecast for today yet.");
});

test("local slot handles both DST changes in Kyiv", async ({ page }) => {
  await openCard(page);
  const slots = await page.evaluate(async () => {
    const { localSlot } = await import("/custom_components/power_outage_forecast/frontend/forecast-model.js");
    return ["2027-03-28T00:30:00Z", "2027-03-28T01:30:00Z", "2027-10-31T00:30:00Z", "2027-10-31T01:30:00Z"].map((t) => localSlot(t, "Europe/Kyiv"));
  });
  expect(slots).toEqual([
    { date: "2027-03-28", slot: 5 }, // 02:30 EET
    { date: "2027-03-28", slot: 9 }, // 04:30 EEST: 03:00–04:00 does not exist
    { date: "2027-10-31", slot: 7 }, // 03:30 EEST
    { date: "2027-10-31", slot: 7 }, // 03:30 EET again
  ]);
});

test("controls keep readable contrast in the light theme", async ({ page }) => {
  await openCard(page, "theme=light");
  const ratio = await page.getByRole("button", { name: "Typical week" }).evaluate((el) => {
    const rgb = (c) => c.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number);
    const lum = ([r, g, b]) => {
      const f = (v) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    const style = getComputedStyle(el);
    const [a, b] = [lum(rgb(style.color)), lum(rgb(style.backgroundColor))].sort((x, y) => y - x);
    return (a + 0.05) / (b + 0.05);
  });
  expect(ratio).toBeGreaterThanOrEqual(4.5);
});

test("keyboard focus on the view toggle stays visible", async ({ page }) => {
  await openCard(page, "theme=light");
  const button = page.getByRole("button", { name: "Typical week" });
  await button.focus();
  await page.keyboard.press("Tab");
  const next = page.getByRole("button", { name: "Next 7 days" });
  await expect(next).toBeFocused();
  const style = await next.evaluate((el) => {
    const own = getComputedStyle(el);
    return { outline: own.outlineStyle, width: own.outlineWidth, clip: getComputedStyle(el.parentElement).overflow };
  });
  expect(style).toEqual({ outline: "solid", width: "3px", clip: "visible" });
});

test("reduced motion stops the pulse", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openCard(page);
  const now = history(page).locator('[aria-current="time"]');
  expect(await now.evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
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
  await expect(page.getByTestId("provider-freshness")).toContainText("Schedule is stale: not confirmed current.");
  await expect(page.getByText("Provider error: provider_offline")).toBeVisible();
  await expect(provider(page).locator('[data-key="provider:2027-03-29:0"]')).toHaveAttribute("aria-label", /daily · Stale/);
});

test("empty history keeps the provider schedule and says why", async ({ page }) => {
  await openCard(page, "variant=no-history");
  await expect(page.getByTestId("forecast-status")).toHaveText("No forecast");
  await expect(page.getByTestId("grid-status")).toHaveText("Grid now: unknown");
  await expect(page.getByText("No forecast yet (no_data). The schedule below still works.")).toBeVisible();
  await expect(history(page)).toHaveCount(0);
  await expect(cells(provider(page))).toHaveCount(336);
  await expect(page.getByTestId("today")).toContainText("No forecast for today yet.");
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
  await expect(page.getByTestId("today")).toContainText("Сьогодні");
  await expect(page.getByTestId("expected-today")).toContainText("2 год");
});
