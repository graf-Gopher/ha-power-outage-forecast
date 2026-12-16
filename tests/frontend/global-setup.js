// Starts each run with an empty coverage cache.
import { coverageReport } from "./coverage.js";

export default async function globalSetup() {
  coverageReport().cleanCache();
}
