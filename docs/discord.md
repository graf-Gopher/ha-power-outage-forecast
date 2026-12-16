# Discord reports

Each Power Outage Forecast entry can send one daily report to a Discord channel
through a webhook. Reporting is optional. When Discord is unreachable, the
local forecast, sensors and card keep working.

## Configure

1. In Discord, open the channel settings, choose **Integrations → Webhooks**,
   create a webhook and copy its URL.
2. In Home Assistant, open the entry's options. In the **Reporting** step, paste
   the URL and set the report time (default 07:05) and the language
   (Ukrainian or English).
3. Run the `power_outage_forecast.send_report` action with the entry and
   `mode: test` to check the channel.

Each entry has its own webhook, time, language and state. Two entries never
share a schedule or a lock.

Only `https://discord.com/api/webhooks/<numeric id>/<token>` is accepted. The
integration rejects other hosts (including `discordapp.com`, `canary` and
`ptb`), `http`, ports other than 443, credentials, query strings, fragments and
any other path. A URL is checked when it is saved and again before every request.

## Schedule, retries and dedupe

Times use the entry's timezone setting.

- **Daily report:** the integration sends one report per local date at the
  report time.
- **Send window:** the window runs from the report time until 12:00, and no
  retry ever happens after 12:00. A report time of 12:00 or later gets one
  attempt and no retries.
- **Restart catch-up:** after Home Assistant starts or the entry reloads, a report
  that is still due today goes out about 2 minutes later, so the provider has a
  first schedule. A missed report from a previous day is never sent.
- **Retries:** after a timeout, a network error or a 5xx answer, the next attempt
  comes 15 minutes later.
- **Rate limit (429):** the integration waits Discord's `retry_after` (body) or
  `Retry-After` (header), and at least 15 minutes. A wait longer than one day
  counts as one day. The wait also holds for the next day's report and for
  manual sends.
- **Attempt limit:** at most 20 scheduled attempts per local date, and none after
  the window ends. Each attempt is recorded before its request goes out, so a
  restart during a request keeps both the spacing and the limit.
- **Permanent failures:** a redirect (3xx) or any other 4xx answer, such as a
  deleted webhook (404) or an invalid payload (400), stops attempts until the
  next day or until a different webhook is saved. A restart does not lift the
  stop. A report that cannot be composed stops attempts the same way. Discord temporarily
  bans clients that keep sending invalid requests, so these failures are never
  retried in a loop.
- **Delivered:** only an HTTP 2xx answer counts as delivered. The local date of
  the last delivered production report is stored in the entry's storage file.

### The `send_report` action

| `mode` | Effect |
| --- | --- |
| `test` | Sends now with a `TEST` title. It never changes the daily dedupe. |
| `production` | Sends now. On 2xx it records today as sent, so the scheduled report is skipped. |

Manual sends are not retried. A failure raises an error that names only the
status (for example `http_404`).

A scheduled send and a manual send of the same entry wait for each other. A
request can still reach Discord when its answer is lost, for example on a
timeout, and the retry then posts again. A report can therefore arrive twice,
or not at all when every attempt fails; it is never exactly once.

## Content

The report is one webhook message with up to two embeds. Its text follows the
entry's language.

- Report time and the grid state now, from the source binary sensor.
- The DTEK group, the time of the last update, a stale mark and a safe error code.
- Today and tomorrow from DTEK:
  - the schedule source: daily, or weekly with possible outages only;
  - confirmed and possible intervals;
  - the planned outage time.
- Historical High and Variable ranges for today, and the time with too little data.
- Where today's daily schedule and the history disagree: outages where history is
  Low, power where history is High.
- An address-level notice, if any: its kind, start and end only.
- Warnings: no history, history shorter than the window, a stale forecast, a
  stale or hidden DTEK schedule, missing DTEK data, and tomorrow from the weekly
  schedule only.

Every message stays within Discord's limits:

- 10 embeds, 25 fields per embed;
- 256 characters for a title or field name, 1024 for a field value, 4096 for a
  description, 6000 in total;
- 2000 characters of content.

A list of intervals that would make the report too long turns into a summary:
count, total duration, first start and last end. Warnings are never shortened or
dropped. `allowed_mentions` is always `{"parse": []}`, so a name such as
`@everyone` never pings anyone.

## Privacy and security

- The webhook URL contains a secret token. It is stored in the config entry,
  which Home Assistant keeps in `.storage` unencrypted. It never appears in logs,
  error messages, diagnostics or entity attributes. Errors are reported as fixed
  codes (`http_404`, `timeout`, `network`, `invalid_webhook`), never as
  exception text that could contain the URL.
- The entry's storage file holds only dates, counters and, after a permanent
  failure, a 16-character SHA-256 fingerprint of the webhook, so that saving a
  new webhook lifts the stop. The fingerprint cannot be turned back into the token.
- Requests use Home Assistant's shared HTTP session, a 15-second timeout and no
  redirects.
- The report never contains the home address. The DTEK adapter discards the
  address when it reads the provider. The *include address* option is reserved
  and currently changes nothing.
- No bot and no public callback: the integration only sends outbound HTTPS to
  the configured webhook.

## Troubleshooting

| Log message | Meaning |
| --- | --- |
| `Discord report for <entry> failed (http_404); no more attempts today` | The webhook was deleted. Paste a new one in the options. |
| `... failed (http_429), attempt N; retrying no earlier than ...` | Discord rate-limited the request; the integration waits. |
| `... failed (timeout\|network\|http_5xx) ...` | Discord or the network is down; the integration retries every 15 minutes until the window ends. |
| `Discord reporting for <entry> is off: the webhook is invalid` | The stored URL does not pass the allow-list. Paste the webhook again. |
