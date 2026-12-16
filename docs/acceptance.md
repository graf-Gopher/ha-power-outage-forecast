# Acceptance checklist (v0.1.0)

Status per acceptance ID. PASS needs the evidence named; NOT RUN is never a pass.
Automated evidence runs against mocks and a synthetic browser harness, never a
live service: it does not claim live validation. Live behaviour is F10, run by the owner.

| ID | Scope | Status | Evidence |
| --- | --- | --- | --- |
| F01 | Config flow without YAML, reload/unload without duplicate callbacks; card module registered once | PASS (mock HA) | `tests/test_config_flow.py`, `tests/test_init.py::test_two_entries_are_isolated_and_reload_has_one_listener`; card: `tests/test_frontend.py::test_module_registered_once_across_entries_and_reload` (one module URL across two entries and a reload, removed after the last unload, served locally, sub-modules without long cache). Install from GitHub into a clean HA and real storage/YAML dashboards: NOT RUN (F10). |
| F02 | on/off, inversion, cross-midnight, slot borders, overlap, 27/15 thresholds, unknown, partial and truncated history | PASS | `tests/test_forecast.py`, `tests/test_history.py` (real Recorder) |
| F03 | 336 cells, weekday/timezone, weights 1/2/3, 20/80, n ≥ 3, null, DST both ways, year change | PASS | `tests/test_forecast.py::test_csv_fixture_matches_independent_reference_for_all_336_cells` (anonymised fixture vs `tests/reference.py`), DST and year tests |
| F04 | Today block, heatmap (336 cells), solid colours, same row order for both maps, 7 dates, one-line hint, 24:00, legend, reduced motion, mobile, dark/light, keyboard, tap | PASS (synthetic harness, Chromium) | `tests/frontend/card.spec.js`, `tests/frontend/editor.spec.js` on desktop and Pixel 7 projects (Jenkins stage *Frontend*), fed with `tests/frontend/payload.json` that `tests/test_frontend_contract.py` checks against `build_payload`. Screenshots: `docs/images/forecast-desktop.png`, `docs/images/forecast-mobile.png`. Real dashboards: NOT RUN (F10). |
| F05 | DTEK adapter: daily/weekly, group never guessed, stale, address dropped, failures | PASS (mock HA) | `tests/test_provider_normalize.py`, `tests/test_provider_runtime.py`, `tests/test_provider_flow.py`, `tests/test_provider_support.py`; behaviour in [provider.md](provider.md). Real DTEK KREM integration: NOT RUN (F10). |
| F06 | Discord reporting: schedule, retries, dedupe, limits, no secrets | PASS (mocked HTTP) | `tests/test_reporting*.py`; behaviour in [discord.md](discord.md). Real webhook message: NOT RUN (F10, owner-authorized only). |
| F07 | Two entries, different sensors, reconfigure, reload, removal, no data leaks; per-entry card data | PASS (mock HA) | core: `tests/test_init.py` isolation, last-good/polarity, remove tests, `tests/test_config_flow.py::test_reconfigure_updates_core_and_rejects_conflict`; card: `tests/test_websocket.py` (non-admin get/subscribe of a loaded entry; unknown, foreign-domain and unloaded entries refused; subscriptions closed on unsubscribe, disconnect, reload and unload) |
| F08 | Recorder/provider failure does not block the rest; stale last-good; card usable with a source offline | PASS (mock HA) | `tests/test_init.py::test_recorder_failure_keeps_last_good_marked_stale`, `test_setup_succeeds_when_recorder_fails_without_history`, `test_failing_optional_module_does_not_block_setup`; `tests/test_websocket.py::test_no_history_and_failed_recorder_payloads`; card: `stays useful without a provider`, `marks stale data and offline provider without false values`, `empty history keeps the provider schedule and says why` |
| F09 | No secrets/addresses in git, logs, diagnostics, card payload; no matrix write amplification; 42-day profile | PASS (mock HA) | `tests/test_init.py::test_diagnostics_redact_webhook`, `test_entities_semantics_in_high_slot`, gitleaks rule check, `tests/test_profile.py`, `tests/test_resilience.py::test_recorder_write_amplification`; `tests/test_websocket.py::test_get_returns_minimal_versioned_payload` (no webhook, address text or sensor ID in the payload, provider text shown only as `provider_error`, no matrix in any entity attribute) |
| F10 | Live smoke test in the owner's Home Assistant (OI-2) | NOT RUN by agents | Owner-only; steps below. The owner reports the result separately. |

## F10 / OI-2: owner-only smoke test

Agents do not perform this live test and do not send its report. The owner runs
it when ready and records PASS/FAIL per step without the address or the webhook.
A step whose prerequisite is unavailable is recorded NOT RUN, never inferred.

1. On a clean supported Home Assistant 2026.12.2 instance, install this public
   repository as a custom integration through a supported custom-repository
   workflow (HACS or Marketplace custom repository) or the documented manual
   fallback; restart Home Assistant.
2. Add Power Outage Forecast from Settings → Devices & Services, select your
   actual grid binary sensor and the correct polarity, and complete setup without
   YAML; verify the current grid state and forecast freshness. Let the Recorder
   history build up; a short history must show low coverage / unknown.
3. Separately configure the community DTEK KREM integration in its UI with your
   real address. Verify the returned queue there and explicitly select the
   intended group in this integration; compare today's daily and tomorrow's
   schedule and freshness. Do not paste the address into issues, logs or public
   artifacts.
4. Add `custom:power-outage-forecast-card` to a storage-mode and a YAML-mode
   dashboard, select the configured entry, and check the weekly 336 cells, the
   dated view, Today block, legend, cell hint, provider row order, phone-size layout and unknown
   states in both modes.
5. Only when you authorize an actual message: configure your private Discord
   webhook, call `power_outage_forecast.send_report` with this config entry and
   `mode: test` from Developer Tools → Actions; verify the message content and
   that test mode does not suppress the scheduled daily report. Never paste the
   webhook or the full private address into public evidence.
6. Reload, then unload the integration; verify there are no duplicate cards or
   listeners and that a second entry behaves independently. Record PASS/FAIL and
   observed issues without sensitive data.

## Release checklist (v0.1.0)

Prepared by PR 4 of 4. The owner decided on 2026-12-16 to release before F10: the agent tags `v0.1.0` and publishes the GitHub Release once Jenkins is green on `main`.

| Item | State |
| --- | --- |
| `manifest.json` and `pyproject.toml` version `0.1.0` | Done |
| `CHANGELOG.md` section `[0.1.0] - 2026-12-16` | Done |
| `hacs.json` (`name`, `homeassistant` 2026.12.2, `country` UA) | Done |
| Brand icons in `custom_components/power_outage_forecast/brand/` | Done |
| `manifest.json` `after_dependencies`: frontend, http, websocket_api | Done; hassfest in GitHub Actions |
| Jenkins green on the release commit (pytest, ESLint, Playwright, scanners, SonarQube gate) | Checked on `main` before tagging |
| HACS and hassfest Actions green | Owner checks on `main` |
| F10 smoke test | Owner (above) |
| Tag `v0.1.0` on `main`, GitHub Release with the changelog notes | Planned: agent, on the owner's instruction (2026-12-16), after Jenkins is green on `main`; F10 follows after the release |
| Default HACS / Marketplace catalog submission | Not planned; needs a release, description, topics and issues (owner's decision) |

## v0.1.1: temporary Home Assistant 2026.12.0 support

| Item | State |
| --- | --- |
| Whole test suite on Home Assistant 2026.12.0 (`ci/compat.sh`, Jenkins stage *HA 2026.12.0*) | PASS (mock HA; 243 tests, the same as on 2026.12.2) |
| `hacs.json` minimum 2026.12.0; README and `docs/core.md` mark it temporary, 2026.12.2 recommended | Done |
| `manifest.json`, `pyproject.toml` version `0.1.1`; CHANGELOG `[0.1.1]` | Done |
| Tag `v0.1.1` and GitHub Release | Planned: agent, on the owner's instruction, after Jenkins is green on `main` |
| F10 on the owner's 2026.12.0 installation | NOT RUN (owner) |

Support for 2026.12.0 ends when the owner's installation is upgraded: a later
release removes the lane and raises the minimum back to 2026.12.2.

## Checks of this release preparation

Commands (see `AGENT-NOTES.md`):

- `uv run ruff check . && uv run ruff format --check . && uv run mypy custom_components/power_outage_forecast`
- `uv run pytest --cov=custom_components.power_outage_forecast --cov-report=term-missing`
- `uv run pre-commit run --all-files`
- `npm ci && npx eslint custom_components/power_outage_forecast/frontend tests/frontend`
- `npx playwright test` (Jenkins stage *Frontend*, Playwright 1.66.0 image pinned by digest)

Verified APIs (Home Assistant 2026.12.2 wheel): `StaticPathConfig` and
`hass.http.async_register_static_paths`, `frontend.add_extra_js_url` /
`remove_extra_js_url`, `websocket_api.websocket_command`,
`ActiveConnection.subscriptions`, `event_message`.

Deviations from the plan:

- Frontend checks run in Jenkins, not GitHub Actions (owner decision 2026-12-16);
  Python 3.14.11 instead of 3.14.2 (recorder fixtures break on 3.14.2).
- The screenshots were made by the same Playwright tests in the same pinned image
  on the agent's machine, because the agent cannot download Jenkins artifacts;
  Jenkins archives its own copies (`test-results/screenshots/`).

Risks:

- The card loads on every frontend page while an entry is loaded (supported
  `add_extra_js_url` behaviour); it only defines the custom elements.
- Any signed-in user can read any loaded entry's forecast and provider schedule
  (no per-entry permissions in Home Assistant); the payload holds no secrets or address.
- Real storage-/YAML-mode dashboards, the companion app cache and real provider
  data are verified only by F10.
