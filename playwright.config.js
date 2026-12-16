// Browser tests of the card against the synthetic harness (tests/frontend), never a live Home Assistant.
import { defineConfig, devices } from "@playwright/test";

const PORT = 4173;
const CI = Boolean(process.env.CI);

export default defineConfig({
  testDir: "tests/frontend",
  testMatch: "*.spec.js",
  outputDir: "test-results/output",
  fullyParallel: true,
  forbidOnly: CI,
  retries: 0,
  workers: CI ? 2 : undefined,
  reporter: CI ? [["list"], ["junit", { outputFile: "reports/frontend-junit.xml" }]] : [["list"]],
  globalSetup: "./tests/frontend/global-setup.js",
  globalTeardown: "./tests/frontend/global-teardown.js",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "off",
    timezoneId: "Europe/Kyiv",
    locale: "en-GB",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
  webServer: {
    command: `node tests/frontend/server.js`,
    url: `http://127.0.0.1:${PORT}/tests/frontend/harness/index.html`,
    env: { HARNESS_PORT: String(PORT) },
    reuseExistingServer: false,
    timeout: 30000,
  },
});
