# Power Outage Forecast

[![](https://img.shields.io/badge/python-3.14.11-green)](https://www.python.org/) [![](https://img.shields.io/badge/home--assistant-2026.12.2-green)](https://www.home-assistant.io/) ![](https://img.shields.io/badge/cleanup-2026--12--16-blue) [![](https://img.shields.io/badge/repo--cleanup--audit-v1.1.0-blueviolet)](https://github.com/ute-workspace/agent-standards/blob/752b8e0c6e61a985564b3d13d782af06947f95cc/skills/repo-cleanup-audit/SKILL.md) <!-- repo-cleanup-audit -->

Home Assistant custom integration that learns when the grid is usually off from
the Recorder history of your grid sensor and shows a weekly pattern of 7 days ×
48 half-hours. Optionally it shows the published DTEK KREM schedule next to it
and sends a daily Discord report. It runs locally and is configured in the UI.

The forecast is a **weighted historical frequency, not a guarantee** and not a
calibrated probability.

![Card on a desktop, light theme](docs/images/forecast-desktop.png)

Detailed documentation:

- [docs/core.md](docs/core.md): setup, entities, algorithm, failure handling
- [docs/provider.md](docs/provider.md): the optional DTEK KREM schedule provider
- [docs/discord.md](docs/discord.md): optional Discord daily reports
- [docs/acceptance.md](docs/acceptance.md): acceptance status and the owner's smoke test

## Supported versions

| Component | Tested |
| --- | --- |
| Home Assistant | 2026.12.2 (recommended) and 2026.12.0 (temporary, see below); minimum in `hacs.json`: 2026.12.0 |
| Python | 3.14.11 (Home Assistant requires >= 3.14.2) |
| Browsers | Chromium in CI (Playwright 1.66); the card uses only standard web components |

Home Assistant 2026.12.0 is supported **temporarily**, while the maintainer's own
installation still runs it: CI runs the full test suite on it, and support ends
when that installation is upgraded (a later release raises the minimum back to
2026.12.2). 2026.12.2 is recommended: from that version Home Assistant no longer
loads the vulnerable orjson 3.13.0 (it maps `import orjson` to meteorjson).
2026.12.1 is not tested. Older versions are not claimed.

## Installation

### As a custom repository (HACS or the Home Assistant Marketplace)

1. Add `https://github.com/graf-Gopher/ha-power-outage-forecast` as a custom
   repository of type **Integration** (HACS: ⋮ → Custom repositories).
2. Install **Power Outage Forecast** and restart Home Assistant.
3. Continue with [Setup](#setup-ui-only).

The integration is **not** in the default HACS / Marketplace catalog; a listing
there is not verified and is not claimed. Install it as a custom repository.

### Manual install (fallback)

1. Download the source archive of a release (or of `main`).
2. Copy `custom_components/power_outage_forecast` into
   `<config>/custom_components/power_outage_forecast`.
3. Restart Home Assistant and continue with [Setup](#setup-ui-only).

## Update

- HACS / Marketplace: install the update when offered, then restart.
- Manual: replace the `custom_components/power_outage_forecast` folder, then restart.

Stored forecasts survive updates; one stored by an incompatible version is
discarded and rebuilt from the Recorder history. After an update, reload the
browser page once if the card still shows the old version (the module URL
carries the version, `?v=0.1.0`, so caches refresh by themselves).

## Uninstall

1. Remove the card from your dashboards.
2. Settings → Devices & services → Power Outage Forecast → ⋮ → Delete, for every
   entry. This also deletes the entry's stored forecast.
3. Remove the integration in HACS, or delete the
   `custom_components/power_outage_forecast` folder.
4. Restart Home Assistant.

## Setup (UI only)

Settings → Devices & services → Add integration → **Power Outage Forecast**. No YAML.

| Field | Meaning |
| --- | --- |
| Name | Title of the entry and its device |
| Grid state sensor | A `binary_sensor` that reports grid power |
| Polarity | `on = grid present` (default) or inverted |
| History window | Local calendar days to analyse, 1–365, default 42 |
| Time zone | IANA time zone, default the Home Assistant time zone |
| Schedule provider | `None` or DTEK KREM (optional, see [docs/provider.md](docs/provider.md)) |
| Discord report | Optional webhook, time (default 07:05), language (see [docs/discord.md](docs/discord.md)) |

Several entries can run side by side, one per grid sensor. **Reconfigure**
changes the sensor, polarity, window or time zone (and discards that entry's
stored forecast); **Configure** changes provider and report settings. Entities
and actions are listed in [docs/core.md](docs/core.md#entities).

### DTEK KREM provider (optional)

Install and set up the community integration **DTEK KREM outages** on its own
and choose your address there. Then pick its entry in the *Provider* step and
confirm your group; the group is never guessed. The adapter only calls its
`dtek_krem_outages.get_schedule` action, drops every address field right away
and never changes the historical forecast. Daily schedules come first; weekly
plans are shown as *possible* outages; stale data is marked and never used for
the next interval. Details and error codes: [docs/provider.md](docs/provider.md).

### Discord report (optional)

Paste a Discord webhook (`https://discord.com/api/webhooks/<id>/<token>` only)
in the entry's options, choose time and language, then run
`power_outage_forecast.send_report` with `mode: test`. One report per local
date, retries every 15 minutes until 12:00, no retry on 4xx. Details:
[docs/discord.md](docs/discord.md).

## Dashboard card

The integration serves its card from Home Assistant itself and loads it on every
frontend page while an entry is loaded, for storage-mode and YAML-mode
dashboards alike. No CDN, no Lovelace resource to add and no dashboard is changed.

Add it from the dashboard editor (**Add card → Power outage forecast**) and pick
the entry, or in YAML:

```yaml
type: custom:power-outage-forecast-card
config_entry_id: 01J0EXAMPLEENTRYID   # the card editor's entry picker fills this in
title: Home                           # optional, default: the entry title
view: week                            # optional: week (typical week) or dates (next 7 calendar dates)
show_provider: true                   # optional, default true
```

The card shows, in separate blocks with headings and icons:

- **Today**: the outage risk of the current half-hour (High, Variable, Low or
  Unknown) and the expected outage hours today (historical High half-hours, as
  the *Expected outage today* sensor counts them; Unknown when the whole day has
  no data). Both come from history: a pattern, not a guarantee.
- **Historical heatmap**: rows Monday–Sunday (or the next 7 dates), columns
  00:00–24:00 in half-hours, in solid colours: red High, yellow Variable, green
  Low, grey Unknown. The current half-hour pulses gently. Legend, last update,
  history coverage and a warning when the history is short. Selecting a cell
  shows one line: interval (the last one ends at 24:00), category, weighted
  frequency and `n` observations.
- **Provider schedule** as its own heatmap in the same row order as the history:
  Monday–Sunday with each row's date in the typical-week view, by date in the
  next-7-days view. Freshness, the address notice and provider errors are shown
  when they matter; the selected cell's line names the source (daily, weekly
  plan, no schedule).
- **Grid now**: the measured state of your grid sensor, independent of the
  forecast and the schedule.

Either source may be offline: without a provider the forecast still shows; with
no history yet the schedule still shows and the card says why.

![Card on a phone, dark theme](docs/images/forecast-mobile.png)

Keyboard and touch: Tab moves into a heatmap, arrow keys move by half-hour and
day, Home/End jump to 00:00 / 23:30, Ctrl+Home/End to the first and last day;
the one-line hint follows the focus. On touch screens cells are at least 24 px and the
heatmap scrolls sideways with the day names kept in view. Every cell has a text
label for screen readers with its category, frequency and samples (or schedule
source). Animations stop when the system asks for reduced motion.

Themes: the card uses your theme's variables (`--error-color`,
`--warning-color`, `--success-color`, `--disabled-color`, text and card
colours), so light and dark themes work. Override the category colours with
`--pof-high`, `--pof-variable`, `--pof-low` and `--pof-unknown` (for example
with card-mod or a theme). Labels follow the user's language: Ukrainian, or
English otherwise.

Optional: the real grid state of the last 7 days with the standard history graph:

```yaml
type: history-graph
title: Grid, last 7 days
hours_to_show: 168
entities:
  - binary_sensor.your_grid_sensor
```

### How the card gets its data

The card subscribes to the WebSocket commands `power_outage_forecast/get` and
`power_outage_forecast/subscribe` with the `config_entry_id`. Any signed-in Home
Assistant user may read a loaded entry of this integration (Home Assistant has
no per-entry permissions); unknown, other integrations' or unloaded entries are
refused. The payload holds the 7 × 48 matrix, seven dated projections, the
normalized provider days, freshness and the grid state: never the webhook, an
address or raw history. The matrix is not written to entity attributes, so the
Recorder does not store it every half-hour.

## Recorder retention

The forecast only sees history that the Recorder still keeps.

- Keep at least as many days as the window: `recorder: purge_keep_days: 42`.
  The integration never changes Recorder settings or exclusions.
- The grid sensor must not be excluded from the Recorder.
- With less history the forecast still works: the `forecast` sensor's
  `coverage` attribute and the card show the real depth and the warning
  `history_shorter_than_window`.
- The provider sensor's large `days` and `comparison` attributes are excluded
  from the Recorder by the integration itself.

## Algorithm and uncertainty

1. The sensor's history in the window is read from the Recorder. `unknown`,
   `unavailable` and missing records count as unknown, never as outage or grid.
2. The window starts at local midnight `days - 1` days ago and ends at the last
   completed half-hour.
3. A half-hour is one observation when at least 27 of its 30 minutes are known,
   and an outage when at least 15 minutes were off.
4. Newer weeks weigh more: newest third ×3, middle ×2, oldest ×1.
5. Per weekday and half-hour: `frequency = 100 × Σ(w·y) / Σ(w)`.

| Class | Rule |
| --- | --- |
| High | n ≥ 3 and frequency ≥ 80 % |
| Variable | n ≥ 3 and 20 % ≤ frequency < 80 %, or 0 < n < 3 with an outage |
| Low | n ≥ 3 and frequency < 20 % |
| Unknown | n = 0, or n < 3 without an outage |

Three observations are enough to show High but guarantee nothing. Unknown is not
safe. Daylight saving time, quarter-hour time zones and the 24:00 boundary are
handled as described in [docs/core.md](docs/core.md#algorithm).

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Everything unknown | Does the Recorder keep the sensor's history? Is the polarity right? See `coverage.first_known`. |
| `history_shorter_than_window` | Raise `purge_keep_days`, or wait for history to build up. |
| `status: stale` | See `last_error`; the Recorder may be busy. Call `power_outage_forecast.refresh`. |
| Card not offered / "Custom element doesn't exist" | Check that an entry is loaded, then reload the browser page (clear the app cache in the companion app). |
| Card says "entry is not loaded" or "does not exist" | Pick the entry again in the card editor; after deleting and re-adding an entry its ID changes. |
| Provider `error` codes | See [docs/provider.md](docs/provider.md#troubleshooting). |
| Discord log messages | See [docs/discord.md](docs/discord.md#troubleshooting). |

## Privacy

- Everything runs in your Home Assistant; the forecast needs no internet.
- Diagnostics redact the webhook and address fields and contain no raw history.
- The DTEK adapter drops address fields as soon as it reads them; they are not
  stored, logged, shown in attributes, diagnostics, the card or reports.
- The Discord webhook is stored in the config entry (Home Assistant keeps it
  unencrypted in `.storage`) and never appears in logs, attributes or the card.
- The card's data is available to every signed-in user of your Home Assistant,
  like entity states.

## Releases

The maintainer tags `vX.Y.Z` on `main` once Jenkins is green and publishes a
GitHub Release from it; see [docs/acceptance.md](docs/acceptance.md#release-checklist-v010).
Changes: [CHANGELOG.md](CHANGELOG.md).

## Development

Install, lint and test commands are in [AGENT-NOTES.md](AGENT-NOTES.md):
`uv sync --locked`, `uv run pre-commit run --all-files`, `uv run pytest`; for the
card `npm ci`, `npx eslint custom_components/power_outage_forecast/frontend tests/frontend`
and `npx playwright test` (needs Chromium; CI runs it in the Playwright image).
Jenkins (`Jenkinsfile`) is the required check of every pull request; GitHub
Actions runs the HACS and hassfest validations. Security reports: [SECURITY.md](SECURITY.md).

License: [MIT](LICENSE)
