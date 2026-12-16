// JavaScript coverage of the card for SonarQube: Chromium V8 coverage, merged across workers into coverage/lcov.info.
import MCR from "monocart-coverage-reports";

const CARD_PATH = "custom_components/power_outage_forecast/frontend/";

export const coverageOptions = {
  name: "Power Outage Forecast card",
  outputDir: "coverage/frontend",
  reports: [["lcovonly", { file: "../lcov.info" }], "console-summary"],
  entryFilter: (entry) => entry.url.includes(`/${CARD_PATH}`),
  sourceFilter: (sourcePath) => sourcePath.startsWith(CARD_PATH),
  // Served URL path -> repository-relative path, as SonarQube resolves it.
  sourcePath: (filePath) => filePath.slice(filePath.indexOf(CARD_PATH)),
};

export function coverageReport() {
  return MCR(coverageOptions);
}
