"""WebSocket get/subscribe: authentication, entry checks, minimal payload, cleanup (F07-F09, N1, N2)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator, WebSocketGenerator

from custom_components.power_outage_forecast.const import CONF_WEBHOOK_URL, DOMAIN
from custom_components.power_outage_forecast.providers.base import (
    AddressOutage,
    ProviderDay,
    ProviderOrigin,
    ProviderSnapshot,
    ScheduleSource,
    SlotStatus,
)
from custom_components.power_outage_forecast.websocket import DATA_SUBSCRIPTIONS

from .conftest import KYIV, make_entry

pytestmark = pytest.mark.usefixtures("recorder_mock", "mock_fetch")

WEBHOOK = "https://discord.com/api/webhooks/123456789/secret_token_value"
ADDRESS = "Example street 12"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _snapshot(entry_id: str, *, error: str | None = None, stale: bool = False) -> ProviderSnapshot:
    off = tuple(
        SlotStatus.SCHEDULED_OFF if 20 <= i < 24 else SlotStatus.SCHEDULED_ON for i in range(48)
    )
    return ProviderSnapshot(
        provider="dtek_krem",
        entry_id=entry_id,
        group="GPV3.1",
        origin=ProviderOrigin.DTEK,
        days=(ProviderDay(date(2027, 3, 29), ScheduleSource.DAILY, off),),
        publication={"schedule": True, "daily": True},
        last_success=datetime(2027, 3, 29, 8, 0, tzinfo=KYIV),
        stale=stale,
        address_outage=AddressOutage("planned", None, None),
        error=error,
    )


async def _command(client: Any, msg_type: str, entry_id: str) -> dict[str, Any]:
    await client.send_json_auto_id({"type": msg_type, "config_entry_id": entry_id})
    result: dict[str, Any] = await client.receive_json()
    return result


async def test_get_returns_minimal_versioned_payload(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, freezer: FrozenDateTimeFactory
) -> None:
    # Connect first: the access token would expire after the clock jump.
    client = await hass_ws_client(hass)
    freezer.move_to(datetime(2027, 3, 29, 9, 1, tzinfo=KYIV))
    entry = make_entry(options={CONF_WEBHOOK_URL: WEBHOOK})
    with patch(
        "custom_components.power_outage_forecast.reporting.async_setup_reporting", AsyncMock()
    ):
        await _setup(hass, entry)
    hass.states.async_set("binary_sensor.grid_a", STATE_ON)
    entry.runtime_data.async_set_provider_snapshot(_snapshot(entry.entry_id, error=ADDRESS))

    msg = await _command(client, f"{DOMAIN}/get", entry.entry_id)

    assert msg["success"] is True
    payload = msg["result"]
    assert payload["version"] == 1
    assert payload["entry_id"] == entry.entry_id
    assert payload["forecast"]["status"] == "ok"
    slots = payload["forecast"]["matrix"]["slots"]
    assert [len(day) for day in slots] == [48] * 7
    cell = slots[0][20]  # Monday 10:00, the weekly outage of the synthetic history
    assert set(cell) == {"frequency_pct", "samples", "outage_samples", "weight_sum", "category"}
    assert (cell["category"], cell["outage_samples"]) == ("high", 4)
    assert [day["date"] for day in payload["projection"]] == [
        (date(2027, 3, 29) + timedelta(days=offset)).isoformat() for offset in range(7)
    ]
    assert payload["grid"]["state"] == "grid"
    provider = payload["provider"]
    assert provider["error"] == "provider_error"
    assert provider["address_outage"] == {"kind": "planned", "start": None, "end": None}
    assert provider["days"][0]["source"] == "daily"
    assert provider["comparison"][0]["date"] == "2027-03-29"
    text = json.dumps(payload)
    for secret in (WEBHOOK, "123456789", ADDRESS, "street", "house", "binary_sensor.grid_a"):
        assert secret not in text
    # The matrix stays out of entity attributes (and so out of the Recorder).
    for state in hass.states.async_all():
        assert "slots" not in state.attributes


async def test_non_admin_subscribe_updates_and_disconnect_cleanup(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    runtime = entry.runtime_data
    baseline = len(runtime.provider_listeners)  # the entities' own listeners
    client = await hass_ws_client(hass, hass_read_only_access_token)

    msg = await _command(client, f"{DOMAIN}/subscribe", entry.entry_id)
    assert msg["success"] is True
    first = await client.receive_json()
    assert first["event"]["kind"] == "update"
    assert first["event"]["data"]["provider"] is None
    assert first["event"]["data"]["grid"] == {"state": "unknown", "last_changed": None}

    runtime.async_set_provider_snapshot(_snapshot(entry.entry_id, stale=True))
    hass.states.async_set("binary_sensor.grid_a", STATE_OFF)  # same loop turn: one message
    update = await client.receive_json()
    assert update["event"]["data"]["provider"]["stale"] is True
    assert update["event"]["data"]["grid"]["state"] == "outage"

    await runtime.coordinator.async_refresh()
    refreshed = await client.receive_json()
    assert refreshed["event"]["kind"] == "update"

    assert len(runtime.provider_listeners) == baseline + 1
    await client.close()
    await hass.async_block_till_done()
    assert len(runtime.provider_listeners) == baseline
    assert not hass.data[DATA_SUBSCRIPTIONS][entry.entry_id]


async def test_unsubscribe_removes_listeners(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator
) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    baseline = len(entry.runtime_data.provider_listeners)
    client = await hass_ws_client(hass)
    msg = await _command(client, f"{DOMAIN}/subscribe", entry.entry_id)
    await client.receive_json()

    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": msg["id"]})
    assert (await client.receive_json())["success"] is True
    assert len(entry.runtime_data.provider_listeners) == baseline
    assert not hass.data[DATA_SUBSCRIPTIONS][entry.entry_id]


async def test_rejects_unknown_foreign_and_unloaded_entries(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator
) -> None:
    await _setup(hass, make_entry())
    foreign = MockConfigEntry(domain="other_integration")
    foreign.add_to_hass(hass)
    unloaded = make_entry("binary_sensor.grid_b", title="Home B")
    unloaded.add_to_hass(hass)
    client = await hass_ws_client(hass)

    for command in ("get", "subscribe"):
        for entry_id, code in (
            ("does-not-exist", "not_found"),
            (foreign.entry_id, "not_found"),
            (unloaded.entry_id, "not_loaded"),
        ):
            msg = await _command(client, f"{DOMAIN}/{command}", entry_id)
            assert msg["success"] is False
            assert msg["error"]["code"] == code
            assert "result" not in msg

    await client.send_json_auto_id({"type": f"{DOMAIN}/get"})
    assert (await client.receive_json())["error"]["code"] == "invalid_format"
    assert not hass.data.get(DATA_SUBSCRIPTIONS)


# aiohttp leaves the heartbeat timer of a socket closed during authentication.
@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_unauthenticated_connection_is_rejected(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, aiohttp_client: ClientSessionGenerator
) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    await (await hass_ws_client(hass)).close()  # sets up websocket_api and http
    client = await aiohttp_client(hass.http.app)
    websocket = await client.ws_connect("/api/websocket")
    assert (await websocket.receive_json())["type"] == "auth_required"

    await websocket.send_json({"id": 1, "type": f"{DOMAIN}/get", "config_entry_id": entry.entry_id})
    reply = await websocket.receive_json()
    await websocket.close()
    await client.close()
    await hass.async_block_till_done()
    assert reply["type"] == "auth_invalid"
    assert "result" not in reply
    assert "slots" not in json.dumps(reply)


async def test_unload_and_reload_close_subscriptions(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator
) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    runtime = entry.runtime_data
    client = await hass_ws_client(hass)
    msg = await _command(client, f"{DOMAIN}/subscribe", entry.entry_id)
    await client.receive_json()

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    closed = await client.receive_json()
    assert closed == {"id": msg["id"], "type": "event", "event": {"kind": "unloaded"}}
    assert runtime.provider_listeners == []
    assert entry.entry_id not in hass.data[DATA_SUBSCRIPTIONS]

    # The client subscribes again to the reloaded entry and gets its data.
    msg = await _command(client, f"{DOMAIN}/subscribe", entry.entry_id)
    assert msg["success"] is True
    assert (await client.receive_json())["event"]["kind"] == "update"
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await client.receive_json())["event"] == {"kind": "unloaded"}
    # The connection closed this subscription already; unsubscribing it is an error, not a crash.
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": msg["id"]})
    assert (await client.receive_json())["success"] is False


async def test_no_history_and_failed_recorder_payloads(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, mock_fetch: AsyncMock
) -> None:
    mock_fetch.return_value = []
    empty = make_entry()
    await _setup(hass, empty)
    mock_fetch.side_effect = RuntimeError("database locked")
    failed = make_entry("binary_sensor.grid_b", title="Home B")
    await _setup(hass, failed)
    client = await hass_ws_client(hass)

    payload = (await _command(client, f"{DOMAIN}/get", empty.entry_id))["result"]
    assert payload["forecast"]["status"] == "no_history"
    cells = [cell for day in payload["forecast"]["matrix"]["slots"] for cell in day]
    assert {cell["category"] for cell in cells} == {"unknown"}
    assert all(cell["frequency_pct"] is None for cell in cells)

    payload = (await _command(client, f"{DOMAIN}/get", failed.entry_id))["result"]
    assert payload["forecast"] == {
        "status": "error",
        "last_success": None,
        "last_error": "no_data",
        "matrix": None,
    }
    assert payload["projection"] == []
    assert "database locked" not in json.dumps(payload)
