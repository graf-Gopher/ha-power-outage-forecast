// Writes coverage/lcov.info from the coverage the workers collected.
import { coverageReport } from "./coverage.js";

export default async function globalTeardown() {
  await coverageReport().generate();
}
