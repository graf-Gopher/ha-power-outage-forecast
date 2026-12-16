# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.2.0] - 2026-12-16

### Changed

- Card redesign: larger type (body 16 px, figures 24 px), solid heatmap colours
  without stripes or dots, Today / history / provider blocks separated with
  headings and icons, restrained animations (pulse on the current half-hour,
  smooth transitions) that stop under reduced motion.
- New **Today** block: outage risk of the current half-hour and expected outage
  hours today, from history.
- The provider heatmap uses the history's row order: Monday–Sunday in the
  typical-week view, by date in the next-7-days view.
- The selected cell's details are one line under the heatmap.

### Removed

- The period tables of the history and the provider, and the today/tomorrow
  comparison lists from the card (the sensors' attributes are unchanged). Each
  heatmap cell keeps a full screen-reader label.

## [0.1.1] - 2026-12-16

### Changed

- Minimum Home Assistant version lowered to 2026.12.0 (`hacs.json`),
  **temporarily**, while the maintainer's installation still runs it; 2026.12.2
  stays recommended. No code change: the whole test suite passes on both.
- CI: Jenkins also runs the test suite on Home Assistant 2026.12.0 in a
  disposable environment (`ci/compat.sh`). That lane needs the real orjson
  3.13.0 (four unpatched CVEs) because 2026.12.0 has no meteorjson-orjson shim;
  it is test-only and not in a committed lockfile.

## [0.1.0] - 2026-12-16

### Added

- Local forecast core: weighted 7 x 48 historical outage matrix from the Recorder
  history of one binary sensor, with DST, partial history and stale last-good
  handling.
- UI config, options and reconfigure flows; multiple independent entries.
- Sensors for freshness, current risk, next interval, expected duration, provider
  status and accuracy placeholder; expected-outage binary sensor.
- `refresh` and `send_report` actions scoped to a config entry.
- Discord reports: one localized daily report per entry (default 07:05), restart
  catch-up, retries every 15 minutes until 12:00 with 429 `retry_after`, at most
  20 attempts per day, no retry on 3xx/4xx, `test` and `production` modes, and
  payloads kept within every Discord limit. See `docs/discord.md`.
- Diagnostics without secrets, English and Ukrainian translations, brand icons.
- CI: Jenkins as the required check (gitleaks, pre-commit with ruff and mypy, pytest
  with coverage, semgrep, trivy, osv-scanner, SonarQube quality gate); GitHub Actions
  runs HACS validation and hassfest. Renovate replaces Dependabot.
- DTEK KREM provider adapter: dated daily and weekly schedules for a confirmed
  group from `dtek_krem_outages.get_schedule`, 5-minute and event-driven
  refresh, last-good stale fallback, address notices without address fields,
  comparison with historical High/Low, and next interval from the current daily
  schedule before history. See `docs/provider.md`.
- Lovelace card `custom:power-outage-forecast-card`, served locally and loaded
  on every frontend page while an entry is loaded (storage and YAML dashboards,
  no dashboard change): weekly 7 x 48 heatmap and the next 7 dates, legend,
  details with interval, weighted frequency, `n`, outage count and category,
  24:00 end of day, complete period table, provider dated heatmap and table,
  today/tomorrow comparison, address notice status, independent grid state,
  editor with an entry picker, keyboard and touch access, light/dark themes,
  English and Ukrainian.
- WebSocket commands `power_outage_forecast/get` and `power_outage_forecast/subscribe`
  for any signed-in user and a loaded entry of this integration; versioned payload
  without webhook, address or raw history; subscriptions close on unsubscribe,
  disconnect, reload and unload.
- Card checks in Jenkins: ESLint and Playwright (desktop and phone, Chromium) in a
  pinned Playwright image against a synthetic harness, with card coverage for
  SonarQube; semgrep also runs its JavaScript rules, osv-scanner reads
  `package-lock.json`.
- README with installation, update, uninstall, card setup, Recorder, algorithm,
  troubleshooting and privacy; release checklist and the owner's smoke test in
  `docs/acceptance.md`.

### Security

- The test environment no longer installs orjson 3.13.0 (CVE-2026-111182,
  CVE-2026-111186, CVE-2026-111189, CVE-2026-120506, no fixed release): Home
  Assistant 2026.12.2 pins it but imports `orjson` through meteorjson-orjson, so
  `uv` excludes the unused package. The integration itself has no requirements.
