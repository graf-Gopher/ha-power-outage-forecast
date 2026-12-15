"""Lifecycle, isolation, failures, actions, migration, entities, diagnostics (F01, F07-F09)."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.power_outage_forecast.const import (
    CONF_HISTORY_DAYS,
    CONF_POLARITY,
    CONF_TIMEZONE,
    CONF_WEBHOOK_URL,
    DOMAIN,
    POLARITY_ON_IS_OUTAGE,
)
from custom_components.power_outage_forecast.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.power_outage_forecast.models import ForecastStatus

from .conftest import FETCH, KYIV, NOW, make_entry, weekly_high_transitions

pytestmark = pytest.mark.usefixtures("recorder_mock")

WEBHOOK = "https://discord.com/api/webhooks/123456789/secret_token_value"


async def _setup(hass: HomeAssistant, entry: object) -> None:
    entry.add_to_hass(hass)  # type: ignore[attr-defined]
    assert await hass.config_entries.async_setup(entry.entry_id)  # type: ignore[attr-defined]
    await hass.async_block_till_done()


def _entity(hass: HomeAssistant, entry_id: str, key: str, domain: str = "sensor") -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry_id}_{key}")
    assert entity_id is not None
    return entity_id


async def test_entities_semantics_in_high_slot(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 10, 15, tzinfo=KYIV))
    entry = make_entry()
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    forecast = hass.states.get(_entity(hass, entry.entry_id, "forecast"))
    assert forecast is not None
    assert forecast.attributes["status"] == "ok"
    assert "slots" not in forecast.attributes and "matrix" not in forecast.attributes
    assert forecast.attributes["coverage"]["window_days"] == 42

    assert hass.states.get(_entity(hass, entry.entry_id, "risk")).state == "high"  # type: ignore[union-attr]
    start = hass.states.get(_entity(hass, entry.entry_id, "next_start"))
    end = hass.states.get(_entity(hass, entry.entry_id, "next_end"))
    assert start is not None and end is not None
    assert datetime.fromisoformat(start.state) == datetime(2027, 3, 29, 10, 0, tzinfo=KYIV)
    assert datetime.fromisoformat(end.state) == datetime(2027, 3, 29, 11, 0, tzinfo=KYIV)
    assert start.attributes["end"] == end.attributes["end"]
    assert start.attributes["source"] == "history"
    duration = hass.states.get(_entity(hass, entry.entry_id, "expected_duration"))
    assert duration is not None and duration.state == "60"
    assert duration.attributes["risk_band_minutes"] >= 60
    expected = hass.states.get(_entity(hass, entry.entry_id, "expected", "binary_sensor"))
    assert expected is not None and expected.state == STATE_ON
    provider = hass.states.get(_entity(hass, entry.entry_id, "provider"))
    assert provider is not None and provider.state == STATE_UNAVAILABLE


async def test_expected_binary_sensor_low_and_unknown(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 12, 15, tzinfo=KYIV))  # Low slot
    entry = make_entry()
    await _setup(hass, entry)
    binary = _entity(hass, entry.entry_id, "expected", "binary_sensor")
    assert hass.states.get(binary).state == STATE_OFF  # type: ignore[union-attr]
    assert hass.states.get(_entity(hass, entry.entry_id, "risk")).state == "low"  # type: ignore[union-attr]

    mock_fetch.return_value = []
    await hass.services.async_call(
        DOMAIN, "refresh", {"config_entry_id": entry.entry_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(binary).state == STATE_UNAVAILABLE  # type: ignore[union-attr]
    assert hass.states.get(_entity(hass, entry.entry_id, "risk")).state == STATE_UNKNOWN  # type: ignore[union-attr]
    assert (
        hass.states.get(_entity(hass, entry.entry_id, "expected_duration")).state == STATE_UNKNOWN
    )  # type: ignore[union-attr]
    forecast = hass.states.get(_entity(hass, entry.entry_id, "forecast"))
    assert forecast.attributes["status"] == ForecastStatus.NO_HISTORY.value  # type: ignore[union-attr]


async def test_two_entries_are_isolated_and_reload_has_one_listener(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 9, 1, tzinfo=KYIV))
    calls: list[str] = []

    async def fetch(_hass: HomeAssistant, entity_id: str, *_args: object) -> list[object]:
        calls.append(entity_id)
        return weekly_high_transitions() if entity_id.endswith("_a") else []

    with patch(FETCH, side_effect=fetch):
        entry_a = make_entry("binary_sensor.grid_a")
        entry_b = make_entry("binary_sensor.grid_b", title="Home B")
        await _setup(hass, entry_a)
        await _setup(hass, entry_b)
        assert hass.states.get(_entity(hass, entry_a.entry_id, "risk")) is not None
        status_b = hass.states.get(_entity(hass, entry_b.entry_id, "forecast"))
        assert status_b.attributes["status"] == "no_history"  # type: ignore[union-attr]

        await hass.config_entries.async_reload(entry_a.entry_id)
        await hass.async_block_till_done()
        calls.clear()

        hass.states.async_set("binary_sensor.grid_a", STATE_OFF)
        await hass.async_block_till_done()
        hass.states.async_set("binary_sensor.grid_a", STATE_ON)
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=31))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert calls == ["binary_sensor.grid_a"]  # one listener, other entry untouched

        assert await hass.config_entries.async_unload(entry_a.entry_id)
        calls.clear()
        hass.states.async_set("binary_sensor.grid_a", STATE_OFF)
        hass.states.async_set("binary_sensor.grid_a", STATE_ON)
        freezer.tick(timedelta(seconds=31))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert calls == []
        assert entry_b.state is ConfigEntryState.LOADED


async def test_unstable_restoration_does_not_refresh(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 9, 1, tzinfo=KYIV))
    entry = make_entry()
    await _setup(hass, entry)
    mock_fetch.reset_mock()
    hass.states.async_set("binary_sensor.grid_a", STATE_OFF)
    hass.states.async_set("binary_sensor.grid_a", STATE_ON)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=10))
    hass.states.async_set("binary_sensor.grid_a", STATE_OFF)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    mock_fetch.assert_not_called()


async def test_inverted_polarity_restoration_trigger(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 9, 1, tzinfo=KYIV))
    entry = make_entry(polarity=POLARITY_ON_IS_OUTAGE)
    await _setup(hass, entry)
    mock_fetch.reset_mock()
    hass.states.async_set("binary_sensor.grid_a", STATE_ON)  # outage
    hass.states.async_set("binary_sensor.grid_a", STATE_OFF)  # grid back
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_fetch.await_count == 1


async def test_scheduled_refresh_every_half_hour(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 9, 20, tzinfo=KYIV))
    entry = make_entry()
    await _setup(hass, entry)
    mock_fetch.reset_mock()
    freezer.move_to(datetime(2027, 3, 29, 9, 30, 5, tzinfo=KYIV))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_fetch.await_count == 1


async def test_recorder_failure_keeps_last_good_marked_stale(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 10, 15, tzinfo=KYIV))
    entry = make_entry()
    await _setup(hass, entry)
    mock_fetch.side_effect = RuntimeError("db gone")
    await hass.services.async_call(
        DOMAIN, "refresh", {"config_entry_id": entry.entry_id}, blocking=True
    )
    forecast = hass.states.get(_entity(hass, entry.entry_id, "forecast"))
    assert forecast is not None
    assert forecast.attributes["status"] == "stale"
    assert forecast.attributes["last_error"] == "RuntimeError"
    assert hass.states.get(_entity(hass, entry.entry_id, "risk")).state == "high"  # type: ignore[union-attr]


async def test_age_based_staleness(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 10, 15, tzinfo=KYIV))
    entry = make_entry()
    await _setup(hass, entry)
    coordinator = entry.runtime_data.coordinator
    later = datetime(2027, 3, 29, 12, 0, tzinfo=KYIV)
    assert coordinator.effective_status(later) is ForecastStatus.STALE


async def test_setup_succeeds_when_recorder_fails_without_history(hass: HomeAssistant) -> None:
    with patch(FETCH, AsyncMock(side_effect=RuntimeError("down"))):
        entry = make_entry()
        await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    risk = hass.states.get(_entity(hass, entry.entry_id, "risk"))
    assert risk is not None and risk.state == STATE_UNAVAILABLE


async def test_last_good_restored_after_restart_and_dropped_on_polarity_change(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 10, 15, tzinfo=KYIV))
    entry = make_entry()
    await _setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)

    mock_fetch.side_effect = RuntimeError("down")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    forecast = hass.states.get(_entity(hass, entry.entry_id, "forecast"))
    assert forecast is not None and forecast.attributes["status"] == "stale"
    assert hass.states.get(_entity(hass, entry.entry_id, "risk")).state == "high"  # type: ignore[union-attr]

    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_POLARITY: POLARITY_ON_IS_OUTAGE}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    risk = hass.states.get(_entity(hass, entry.entry_id, "risk"))
    assert risk is not None and risk.state == STATE_UNAVAILABLE  # incompatible forecast dropped


async def test_remove_entry_deletes_store(hass: HomeAssistant, mock_fetch: AsyncMock) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    with patch("custom_components.power_outage_forecast.storage.Store.async_remove") as remove:
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
    remove.assert_awaited()


async def test_actions_validate_entry_and_reporting(
    hass: HomeAssistant, mock_fetch: AsyncMock
) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "refresh", {"config_entry_id": "missing"}, blocking=True
        )
    assert err.value.translation_key == "entry_not_found"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "send_report",
            {"config_entry_id": entry.entry_id, "mode": "test"},
            blocking=True,
        )
    assert err.value.translation_key == "reporting_unavailable"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "send_report",
            {"config_entry_id": entry.entry_id, "mode": "spam"},
            blocking=True,
        )
    assert err.value.translation_key == "invalid_mode"
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "refresh", {"config_entry_id": entry.entry_id}, blocking=True
        )
    assert err.value.translation_key == "entry_not_loaded"


async def test_send_report_delegates_to_reporting_module(
    hass: HomeAssistant, mock_fetch: AsyncMock
) -> None:
    entry = make_entry(options={CONF_WEBHOOK_URL: WEBHOOK})

    class FakeReporting:
        async_send_report = AsyncMock()
        async_setup_reporting = AsyncMock(return_value=None)

    with patch(
        "custom_components.power_outage_forecast.async_load_optional",
        AsyncMock(side_effect=lambda _h, name: FakeReporting if name == "reporting" else None),
    ):
        await _setup(hass, entry)
        FakeReporting.async_setup_reporting.assert_awaited_once()
        await hass.services.async_call(
            DOMAIN,
            "send_report",
            {"config_entry_id": entry.entry_id, "mode": "production"},
            blocking=True,
        )
    FakeReporting.async_send_report.assert_awaited_once_with(hass, entry, "production")


async def test_failing_optional_module_does_not_block_setup(
    hass: HomeAssistant, mock_fetch: AsyncMock
) -> None:
    class Broken:
        async_setup_provider = AsyncMock(side_effect=RuntimeError("boom"))

    entry = make_entry(options={"provider": "dtek_krem"})
    with patch(
        "custom_components.power_outage_forecast.async_load_optional",
        AsyncMock(return_value=Broken),
    ):
        await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED


async def test_migration_from_older_minor_and_reject_newer(
    hass: HomeAssistant, mock_fetch: AsyncMock
) -> None:
    old = make_entry(minor_version=0)
    old.add_to_hass(hass)
    hass.config_entries.async_update_entry(old, data={"source_entity_id": "binary_sensor.grid_a"})
    assert await hass.config_entries.async_setup(old.entry_id)
    await hass.async_block_till_done()
    assert old.minor_version == 1
    assert old.data[CONF_POLARITY] == "on_is_grid"
    assert old.data[CONF_HISTORY_DAYS] == 42
    assert old.data[CONF_TIMEZONE] == hass.config.time_zone

    newer = make_entry("binary_sensor.grid_b", version=2)
    newer.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(newer.entry_id)
    assert newer.state is ConfigEntryState.MIGRATION_ERROR


async def test_diagnostics_redact_webhook(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 10, 15, tzinfo=KYIV))
    entry = make_entry(options={CONF_WEBHOOK_URL: WEBHOOK})
    await _setup(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = repr(diag)
    assert "secret_token_value" not in text
    assert diag["settings"][CONF_WEBHOOK_URL] == "**REDACTED**"
    assert "'slots':" not in text
    assert diag["forecast"]["status"] == "ok"
    assert diag["forecast"]["coverage"]["window_days"] == 42


def test_now_constant_is_monday() -> None:
    assert NOW.astimezone(KYIV).weekday() == 0
