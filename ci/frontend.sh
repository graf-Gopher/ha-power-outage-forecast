#!/bin/sh
# Frontend stage of the Jenkinsfile, run as root in the pinned Playwright container with the workspace at /src:
# npm ci, ESLint over the card and its tests, then Playwright against the synthetic harness (JUnit report,
# screenshots in test-results/screenshots, card coverage in coverage/lcov.info for SonarQube).
set -eu
trap 'chown -R "$OWNER" /src' EXIT
npm ci --no-audit --no-fund
npx eslint custom_components/power_outage_forecast/frontend tests/frontend
npx playwright test
