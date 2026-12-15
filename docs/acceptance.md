# Acceptance checklist (v0.1.0)

Status per acceptance ID. PASS needs the evidence named; NOT RUN is never a pass.
Updated by each pull request for the parts it delivers.

| ID | Scope | Status | Evidence |
| --- | --- | --- | --- |
| F01 | Config flow without YAML, reload/unload without duplicate callbacks | PASS (core, mock HA) | `tests/test_config_flow.py`, `tests/test_init.py::test_two_entries_are_isolated_and_reload_has_one_listener`. Install from GitHub into a clean HA: NOT RUN (see F10). |
| F02 | on/off, inversion, cross-midnight, slot borders, overlap, 27/15 thresholds, unknown, partial and truncated history | PASS | `tests/test_forecast.py`, `tests/test_history.py` (real Recorder) |
| F03 | 336 cells, weekday/timezone, weights 1/2/3, 20/80, n ≥ 3, null, DST both ways, year change | PASS | `tests/test_forecast.py::test_csv_fixture_matches_independent_reference_for_all_336_cells` (anonymised fixture vs `tests/reference.py`), DST and year tests |
| F04 | Heatmap, table, 7 dates in the card | NOT RUN | Card is delivered by a later pull request |
| F05 | DTEK adapter | NOT RUN | Delivered by a later pull request; core keeps the provider sensor unavailable |
| F06 | Discord reporting | NOT RUN | Delivered by a later pull request; `send_report` raises `reporting_unavailable` (`tests/test_init.py::test_actions_validate_entry_and_reporting`) |
| F07 | Two entries, different sensors, reconfigure, reload, removal, no data leaks | PASS (core) | `tests/test_init.py` isolation, last-good/polarity, remove tests; `tests/test_config_flow.py::test_reconfigure_updates_core_and_rejects_conflict` |
| F08 | Recorder/provider failure does not block the rest; stale last-good | PASS (core) | `tests/test_init.py::test_recorder_failure_keeps_last_good_marked_stale`, `test_setup_succeeds_when_recorder_fails_without_history`, `test_failing_optional_module_does_not_block_setup` |
| F09 | No secrets/addresses in git, logs, diagnostics; no matrix write amplification; 42-day profile | PASS (core) | `tests/test_init.py::test_diagnostics_redact_webhook`, matrix absent from attributes (`test_entities_semantics_in_high_slot`), gitleaks rule check, `tests/test_profile.py` (42 days, 3997 transitions: 0.03 s, ~690 KiB), `tests/test_resilience.py::test_recorder_write_amplification` (24 h with the real Recorder: 48 refreshes, 105 rows in the `states` table for 8 entities, attribute-only updates included, read back from the database; largest attributes 485 bytes), `test_provider_error_text_is_never_exposed` |
| F10 | Live smoke test in the owner's HA | NOT RUN | Needs the owner's Home Assistant; steps below |

## F10 — manual smoke test (owner)

1. In Home Assistant 2026.12.2, add this repository as a custom repository
   (Integration), install Power Outage Forecast, restart.
2. Add the integration: choose the grid sensor and polarity, keep 42 days.
3. Check `sensor.<name>_forecast`: `status` and `coverage.first_known` match the
   Recorder history you have.
4. Later releases: configure DTEK KREM and confirm the group in its UI, add the
   card to a storage-mode and a YAML-mode dashboard, set your own webhook and call
   `power_outage_forecast.send_report` with `mode: test`.
5. Record PASS/FAIL per step without the address or webhook.
