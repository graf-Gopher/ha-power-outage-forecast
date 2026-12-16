// Card editor: lists this integration's entries, writes the choices to the card config.
import { expect, openCard, test } from "./fixtures.js";

test("editor picks an entry and changes options", async ({ page }) => {
  await openCard(page, "editor=1");
  const select = page.getByTestId("entry-select");
  await expect(select.locator("option")).toHaveText(["—", "Synthetic home", "Cottage (not_loaded)"]);
  await expect(select).toHaveValue("synthetic_entry");
  expect(await page.evaluate(() => window.harness.messages[0])).toEqual({
    type: "config_entries/get",
    domain: "power_outage_forecast",
  });

  await select.selectOption("other_entry");
  await page.getByLabel("Title (optional)").fill("Cottage forecast");
  await page.getByLabel("Title (optional)").blur();
  await page.getByLabel("Default view").selectOption("dates");
  await page.getByLabel("Show provider schedule").uncheck();
  const configs = await page.evaluate(() => window.harness.configs);
  expect(configs.at(-1)).toEqual({
    type: "custom:power-outage-forecast-card",
    config_entry_id: "other_entry",
    title: "Cottage forecast",
    view: "dates",
    show_provider: false,
  });
});

test("card registers itself for the card picker", async ({ page }) => {
  await openCard(page);
  const cards = await page.evaluate(() => window.customCards);
  expect(cards).toEqual([expect.objectContaining({ type: "power-outage-forecast-card", name: "Power outage forecast" })]);
  const stub = await page.evaluate(() =>
    customElements.get("power-outage-forecast-card").getStubConfig({ callWS: async () => [{ entry_id: "a", state: "loaded" }] }),
  );
  expect(stub).toEqual({ config_entry_id: "a" });
  const empty = await page.evaluate(() =>
    customElements.get("power-outage-forecast-card").getStubConfig({ callWS: async () => Promise.reject(new Error("x")) }),
  );
  expect(empty).toEqual({ config_entry_id: "" });
});

test("English and Ukrainian have the same strings", async ({ page }) => {
  await openCard(page);
  const keys = await page.evaluate(async () => {
    const i18n = await import("/custom_components/power_outage_forecast/frontend/forecast-i18n.js");
    return i18n.LANGUAGES.map((language) => i18n.stringKeys(language).sort());
  });
  expect(keys[1]).toEqual(keys[0]);
  expect(keys[0].length).toBeGreaterThan(50);
});
