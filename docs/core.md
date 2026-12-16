# Power Outage Forecast — core

A Home Assistant custom integration that learns when the grid is usually off from
the Recorder history of one binary sensor, and shows a weekly pattern of 7 days x
48 half-hours. It runs locally: no cloud, no YAML, no extra services.

## Supported versions

| Component | Tested |
| --- | --- |
| Home Assistant | 2026.12.2 (recommended); 2026.12.0 temporarily |
| Python | 3.14.11 (Home Assistant requires >= 3.14.2) |

The minimum in `hacs.json` is 2026.12.0 for as long as the maintainer's own
installation runs it; Jenkins runs the whole test suite on 2026.12.0 as well
(`ci/compat.sh`). That support is temporary and ends with a later release that
raises the minimum back to 2026.12.2. 2026.12.2 is recommended because its
meteorjson shim maps `import orjson` to meteorjson, so it never loads orjson
3.13.0, which has known vulnerabilities; 2026.12.0 loads the real package. 2026.12.1 is not tested; older versions are
not claimed.

## Install

### From GitHub through HACS or the Home Assistant Marketplace

1. Add `https://github.com/graf-Gopher/ha-power-outage-forecast` as a custom
   repository of type **Integration** (HACS: ⋮ → Custom repositories).
2. Install **Power Outage Forecast** and restart Home Assistant.
3. Settings → Devices & services → Add integration → **Power Outage Forecast**.

The repository is not in the default catalog; use it as a custom repository.

### Manual install (fallback)

1. Download the source archive of a release (or `main`).
2. Copy `custom_components/power_outage_forecast` into
   `<config>/custom_components/power_outage_forecast`.
3. Restart Home Assistant and add the integration as above.

## Update

- HACS / Marketplace: install the update when offered, then restart.
- Manual: replace the `custom_components/power_outage_forecast` folder, then restart.

Stored forecasts survive updates. A forecast stored by an incompatible version is
discarded and rebuilt from the Recorder history.

## Releases

The maintainer tags `vX.Y.Z` (SemVer) on `main` once Jenkins is green on that
commit, and publishes a GitHub Release from it; HACS offers that release as the
update. Before tagging, `manifest.json` and `pyproject.toml` carry the same
version, and the `[Unreleased]` notes of `CHANGELOG.md` move under it.

## Uninstall

1. Settings → Devices & services → Power Outage Forecast → ⋮ → Delete for every entry.
   This also deletes the entry's stored forecast.
2. Remove the integration in HACS, or delete the
   `custom_components/power_outage_forecast` folder.
3. Restart Home Assistant.

## Setup (UI only)

| Field | Meaning |
| --- | --- |
| Name | Title of the entry and its device. |
| Grid state sensor | A `binary_sensor` that reports grid power. |
| Polarity | `on = grid present` (default) or inverted. |
| History window | Local calendar days to analyse, 1–365, default 42. |
| Time zone | IANA time zone, default the Home Assistant time zone. |
| Schedule provider | `None` or DTEK KREM (needs the separate DTEK KREM Outages integration). |
| Discord report | Optional webhook, report time (default 07:05), language, address opt-in. |

Several entries can run side by side, one per grid sensor. **Reconfigure** changes
the sensor, polarity, window or time zone and discards that entry's stored forecast
because it no longer matches. **Configure** (options) changes provider and report
settings and keeps the forecast. An empty webhook field keeps the stored webhook;
tick *Remove stored webhook* to delete it.

## Recorder retention

The forecast can only use history that the Recorder still has.

- Keep at least as many days as the window: `recorder: purge_keep_days: 42`.
  The integration never changes Recorder settings.
- Make sure the grid sensor is not excluded from the Recorder.
- With less history the forecast still works; the `forecast` sensor's
  `coverage` attribute shows the real depth and the warning
  `history_shorter_than_window`.

## Entities

| Entity | State | Notes |
| --- | --- | --- |
| `sensor.<name>_forecast` | time the forecast was built | `status` ok/stale/no_history, `coverage`, `last_error`. No matrix in attributes. |
| `sensor.<name>_outage_risk_now` | high / variable / low, unknown | Category of the current half-hour, with `samples` and `frequency_pct`. |
| `sensor.<name>_next_outage_start` / `_end` | timestamps | Both describe the same historical High interval; `source`, `confidence`. Unknown when no High interval in the next week. |
| `sensor.<name>_expected_outage_today` | minutes of High today | `high_minutes`, `risk_band_minutes` (High+Variable), `unknown_minutes`. Unknown when the whole day is unknown. |
| `binary_sensor.<name>_outage_expected_now` | on / off / unavailable | High = on, Low = off, Variable or Unknown = unavailable. Never a false "off". |
| `sensor.<name>_provider_schedule` | provider group | Unavailable until a provider supplies data. |
| `sensor.<name>_forecast_accuracy` | unknown | Disabled by default; `reason: backtesting_not_implemented`. |

Actions: `power_outage_forecast.refresh` (rebuild one entry now) and
`power_outage_forecast.send_report` (`mode: test` does not change the daily send
record, `mode: production` does). Both take the `config_entry_id`.

## Algorithm

1. History of the one sensor is read from the Recorder (the state at the window
   start included) in the Recorder's executor. `unknown`, `unavailable` and
   missing records are **unknown**, never outage or grid.
2. The window starts at local midnight `days - 1` days ago and ends at the last
   completed half-hour. A running half-hour is never used.
3. Each local half-hour of each date is one observation when at least 27 of its
   30 minutes are known; it is an outage (y = 1) when at least 15 minutes were off.
4. Weights by age (today = 0): newest third of the window x3, middle x2, oldest
   x1, with bands of `ceil(days / 3)` days (14/14/14 for 42 days).
5. Per weekday and slot: `frequency = 100 x Σ(w·y) / Σ(w)`; null when there is no
   observation. Thresholds use the unrounded value.

| Class | Rule |
| --- | --- |
| High | n ≥ 3 and frequency ≥ 80 % |
| Variable | n ≥ 3 and 20 % ≤ frequency < 80 %, or 0 < n < 3 with an outage |
| Low | n ≥ 3 and frequency < 20 % |
| Unknown | n = 0, or n < 3 without an outage |

Daylight saving time: a half-hour skipped by the clock change stays unknown. A
half-hour that happens twice is one observation of 60 real minutes; its
thresholds scale with the real duration (54 known, 30 off). Time zones with
quarter-hour offsets work because slots are counted from local midnight.

Next start/end use real instants: a High range across a skipped hour starts at the
first real moment, and one across a repeated hour covers both occurrences.

Adjacent slots of one class are merged into ranges inside one day; a range ends
at 24:00 and never crosses midnight. The weekday pattern is also projected onto
the next 7 calendar dates.

The forecast is rebuilt at start-up, at every local half-hour of the entry's time
zone (5 seconds after :00 and :30) and 30 seconds after the grid comes back and
stays back.

## Uncertainty

The value is a **weighted historical frequency**, not a calibrated probability.
Three observations are enough to show High but do not guarantee the next outage.
Unknown slots are not safe slots. Every value carries its sample size (`samples`,
`outage_samples`, `weight_sum`).

## Failure handling

- The Recorder failing does not stop setup. The last good forecast (kept in
  `.storage/power_outage_forecast.<entry_id>`) is shown with `status: stale` and
  `last_error`.
- If storing the forecast fails, the new forecast is still shown and
  `last_error` starts with `storage_`.
- Provider error text is never shown; only short error codes, otherwise
  `provider_error`.
- A forecast older than 75 minutes without a successful refresh is shown as stale.
- No internet is needed for the forecast.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Everything unknown | Does the Recorder hold the sensor's history? Is the polarity right? See `coverage.first_known`. |
| `history_shorter_than_window` | Raise `purge_keep_days`, or wait for history to build up. |
| `status: stale` | See `last_error`; the Recorder may be busy or failing. Call `refresh`. |
| Provider "unavailable" in the setup | Install and load the DTEK KREM Outages integration, or choose None. |

## Privacy

Diagnostics redact the webhook and any address fields and contain no raw history.
The webhook is stored in the config entry (Home Assistant does not encrypt it).
