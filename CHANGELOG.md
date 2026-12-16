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
- Diagnostics without secrets, English and Ukrainian translations, brand icons.
- CI: Jenkins as the required check (gitleaks, pre-commit with ruff and mypy, pytest
  with coverage, semgrep, trivy, osv-scanner, SonarQube quality gate); GitHub Actions
  runs HACS validation and hassfest. Renovate replaces Dependabot.
