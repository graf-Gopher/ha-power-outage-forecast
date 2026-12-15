"""Resilience and write-amplification checks (F08, F09)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import get_instance, history
from homeassistant.const import (
    EVENT_STATE_CHANGED,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.power_outage_forecast.const import (
    CONF_TIMEZONE,
    DOMAIN,
)
from custom_components.power_outage_forecast.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.power_outage_forecast.providers.base import ProviderSnapshot

from .conftest import KYIV, make_entry

pytestmark = pytest.mark.usefixtures("recorder_mock")

WEBHOOK = "https://discord.com/api/webhooks/123456789/secret_token_value"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _entity(hass: HomeAssistant, entry_id: str, key: str, domain: str = "sensor") -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry_id}_{key}")
    assert entity_id is not None
    return entity_id


async def test_storage_failure_keeps_new_forecast_available(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 3, 29, 10, 15, tzinfo=KYIV))
    with patch(
        "custom_components.power_outage_forecast.storage.Store.async_save",
        AsyncMock(side_effect=OSError("disk full")),
    ):
        entry = make_entry()
        await _setup(hass, entry)
        forecast = hass.states.get(_entity(hass, entry.entry_id, "forecast"))
        assert forecast is not None
        assert forecast.attributes["status"] == "ok"
        assert forecast.attributes["last_error"] == "storage_OSError"
        assert hass.states.get(_entity(hass, entry.entry_id, "risk")).state == "high"  # type: ignore[union-attr]


async def test_provider_error_text_is_never_exposed(
    hass: HomeAssistant, mock_fetch: AsyncMock
) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    leaky = "failed for Street 1 at https://discord.com/api/webhooks/1/tok"
    entry.runtime_data.async_set_provider_snapshot(
        ProviderSnapshot(
            provider="dtek_krem",
            entry_id="abc",
            group="GPV1.1",
            origin=None,
            days=(),
            error=leaky,
        )
    )
    await hass.async_block_till_done()
    state = hass.states.get(_entity(hass, entry.entry_id, "provider"))
    assert state is not None and state.state == "GPV1.1"
    assert state.attributes["error"] == "provider_error"
    entry.runtime_data.async_set_provider_snapshot(
        ProviderSnapshot(
            provider="dtek_krem",
            entry_id="abc",
            group="GPV1.1",
            origin=None,
            days=(),
            error="street_123_house_4",
        )
    )
    await hass.async_block_till_done()
    state = hass.states.get(_entity(hass, entry.entry_id, "provider"))
    assert state.attributes["error"] == "provider_error"  # type: ignore[union-attr]
    entry.runtime_data.async_set_provider_snapshot(
        ProviderSnapshot(
            provider="dtek_krem",
            entry_id="abc",
            group="GPV1.1",
            origin=None,
            days=(),
            error=leaky,
        )
    )
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert "Street" not in repr(diag) and "webhooks" not in repr(diag)
    assert diag["provider"]["error"] == "provider_error"

    entry.runtime_data.async_set_provider_snapshot(
        ProviderSnapshot(
            provider="dtek_krem",
            entry_id="abc",
            group="GPV1.1",
            origin=None,
            days=(),
            error="provider_unavailable",
        ).mark_stale()
    )
    await hass.async_block_till_done()
    state = hass.states.get(_entity(hass, entry.entry_id, "provider"))
    assert state.attributes["error"] == "provider_unavailable"  # type: ignore[union-attr]
    assert state.attributes["stale"] is True  # type: ignore[union-attr]


async def test_quarter_hour_zone_refreshes_on_its_local_half_hour(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(datetime(2027, 1, 4, 4, 5, tzinfo=UTC))
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kathmandu",
        data={**make_entry().data, CONF_TIMEZONE: "Asia/Kathmandu"},
        options={"provider": "none"},
    )
    await _setup(hass, entry)
    mock_fetch.reset_mock()
    freezer.move_to(datetime(2027, 1, 4, 4, 15, 5, tzinfo=UTC))  # 10:00 Kathmandu
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_fetch.await_count == 1
    freezer.move_to(datetime(2027, 1, 4, 4, 30, 5, tzinfo=UTC))  # 10:15 Kathmandu
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_fetch.await_count == 1


def _count_state_rows(hass: HomeAssistant, entity_ids: set[str], start: datetime) -> int:
    """All rows the Recorder wrote to ``states`` since ``start``, attribute-only updates included."""
    rows = history.get_significant_states(
        hass,
        start,
        entity_ids=list(entity_ids),
        include_start_time_state=False,
        significant_changes_only=False,
    )
    return sum(len(states) for states in rows.values())


async def test_recorder_write_amplification(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_fetch: AsyncMock
) -> None:
    """Count state writes over 24 hours of scheduled refreshes; attributes stay small."""
    freezer.move_to(datetime(2027, 3, 29, 0, 1, tzinfo=KYIV))
    entry = make_entry()
    await _setup(hass, entry)
    ours = {
        e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }
    writes: list[str] = []
    sizes: list[int] = []

    def _count(event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] in ours and event.data["new_state"] is not None:
            writes.append(event.data["entity_id"])
            sizes.append(len(json.dumps(dict(event.data["new_state"].attributes), default=str)))

    start = dt_util.utcnow()
    unsub = hass.bus.async_listen(EVENT_STATE_CHANGED, _count)
    moment = datetime(2027, 3, 29, 0, 15, 5, tzinfo=KYIV)
    for _ in range(96):  # every quarter hour for 24 h
        freezer.move_to(moment)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        moment += timedelta(minutes=15)
    unsub()
    await async_wait_recording_done(hass)
    rows = await get_instance(hass).async_add_executor_job(_count_state_rows, hass, ours, start)
    refreshes = mock_fetch.await_count - 1
    print(
        f"recorder: refreshes={refreshes} state_events={len(writes)} db_state_rows={rows} "
        f"max_attr_bytes={max(sizes)} entities={len(ours)}"
    )
    assert refreshes == 48
    assert rows == len(writes)  # every state event became one row, nothing more
    assert rows <= refreshes * len(ours)
    assert max(sizes) < 2048  # no matrix in recorded attributes
