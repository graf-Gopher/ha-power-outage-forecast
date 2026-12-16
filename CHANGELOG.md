# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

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
