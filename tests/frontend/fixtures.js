// Playwright fixtures: collects card coverage on every page and fails a test on any page error.
import { test as base, expect } from "@playwright/test";
import { coverageReport } from "./coverage.js";

export const test = base.extend({
  page: async ({ page }, use) => {
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.coverage.startJSCoverage({ resetOnNavigation: false });
    await use(page);
    const coverage = await page.coverage.stopJSCoverage();
    await coverageReport().add(coverage);
    expect(errors, "page errors").toEqual([]);
  },
});

export { expect };

/** Open the harness and wait until the card has rendered its data. */
export async function openCard(page, query = "") {
  await page.goto(`/tests/frontend/harness/index.html?${query}`);
  await expect(page.locator("body[data-ready=true]")).toBeAttached();
}
