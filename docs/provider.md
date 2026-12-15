# Power Outage Forecast — DTEK KREM provider

The provider is optional. Without it the integration still builds the historical
forecast from your grid sensor. With it, the published DTEK schedule for your
group is shown next to that forecast. The provider never changes the historical
matrix.

## What it uses

The adapter reads the community integration
[`dtek_krem_outages`](https://github.com/NetZhizni/ha-dtek-krem-outages)
(v0.2.1 or a later compatible release). It is not an official DTEK API.
Only its documented `dtek_krem_outages.get_schedule` action is called, with
the provider entry's `config_entry_id`. The adapter does not scrape DTEK or read
the provider's internal state. Nothing is sent over the network by this
integration: the provider has its own cache and refresh limits.

## Install and configure

1. Install and set up **DTEK KREM outages** on its own, through HACS or the
   Home Assistant Marketplace. Choose your address in its UI.
2. In **Power Outage Forecast**, open the entry's options, or add a new entry.
   On the *Provider* step choose `dtek_krem` and select the DTEK KREM entry.
   The entry is stored by its stable ID; renaming it later does not matter.
3. On the next step, confirm your group (for example `GPV3.1`). The list
   only contains groups whose own schedule the provider reports. The group is
   never guessed: when the address has several groups, you choose one.
4. Optionally set **Stale after** (1–1440 minutes, default 30).

Order of setup does not matter. When the provider is missing, not loaded yet
or disabled, the forecast entry still loads; the adapter retries every
5 minutes and as soon as the provider's action appears.

## What you see

`sensor.<name>_provider` has the selected group as its state and these
attributes:

| Attribute | Meaning |
| --- | --- |
| `origin` | `dtek`, `mirror` (community mirror) or `storage` (provider's saved data); `null` if unknown |
| `stale` | `true` when the data is not confirmed current (see below) |
| `last_success` | Last time the provider confirmed the data |
| `publication` | DTEK flags `schedule`, `daily`, `weekly`, `current_outage`: `true`, `false` or `null` (unknown) |
| `schedule_hidden` | DTEK hides the schedule for today and tomorrow |
| `external_operator` | The address is served by another operator; DTEK schedules may not apply |
| `address_outage` | Emergency, stabilization, planned or other notice for the address: `kind`, `start`, `end` only |
| `days` | 7 dated days from today (Kyiv dates), each with `source` and 48 slot statuses |
| `comparison` | For current daily days only: times scheduled off where history is Low, and scheduled on where history is High |
| `error` | One of the error codes below, or `null` |

`days` and `comparison` are excluded from the Recorder.

Slot statuses for each 30-minute slot, starting at 00:00 Kyiv time:

| Provider character | Daily schedule | Weekly plan |
| --- | --- | --- |
| `0` | `scheduled_off` | `possible_off` |
| `?` | `possible_off` | `possible_off` |
| `1` | `scheduled_on` | `scheduled_on` |

The daily schedule comes first. A day without one falls back to the weekly
plan, whose outages are only *possible*. When DTEK hides the schedule
(`publication.schedule` or `publication.daily` is `false`), today and tomorrow
are `unknown` with source `none`: they are never filled from the weekly plan.
The mirror has no publication flags, so they stay `null`.
`scheduled_on` does not guarantee that power is actually on; the grid sensor
shows the real state.

### Next outage start and end

`sensor.<name>_next_start` and `_next_end` always describe one interval:

- the next `scheduled_off` run of a current daily schedule that has not ended,
  `source: provider_daily`, `confidence: confirmed` (DTEK published it) or
  `unconfirmed` (publication unknown, for example from the mirror);
- otherwise the next historical High interval, `source: history`.

Weekly plans, stale or hidden data are never used. Intervals from different
days or sources are never merged.

## Stale data

The data is stale when the provider says `data_status` is not `current`, when
`last_success` is missing, or when it is older than **Stale after**. When a
refresh fails, the last good schedule stays, marked stale, with the error code.
Stale data is never used for the next interval or the comparison.

## Troubleshooting

| `error` | What to do |
| --- | --- |
| `provider_not_installed` | Install the DTEK KREM integration, or check that it loaded |
| `provider_entry_not_found` | The selected DTEK entry was deleted: choose another in the options |
| `provider_entry_not_loaded` | Enable or reload the DTEK entry |
| `provider_group_missing` | The provider no longer reports your group: confirm the group again |
| `provider_invalid_response`, `provider_schema_changed` | The provider's answer is not in the expected form: update both integrations |
| `provider_offline` | The provider has no connection to DTEK or the mirror |
| `provider_rate_limited`, `provider_timeout`, `provider_error` | Temporary: the adapter retries every 5 minutes |

Diagnostics show the provider, group, origin, stale flag, number of days and
error code.

## Privacy

The provider's answer contains your address. The adapter drops every address
field (settlement, street, house, outage reason and type) right after reading:
they are not stored, logged, shown in attributes or diagnostics. Errors are
shown only as the codes above, never as provider text.
