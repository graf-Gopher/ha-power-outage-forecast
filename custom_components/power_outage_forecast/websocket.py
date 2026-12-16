"""WebSocket data endpoint and frontend module registration for the Lovelace card.

The card reads the 7 x 48 matrix, the dated projections and the provider schedule
here instead of entity attributes, so nothing large is written to the Recorder.
Commands accept any authenticated user (Home Assistant has no per-entry
permissions) but only for a loaded entry of this integration. The payload never
contains the webhook, an address or raw history.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import probatio as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import ATTR_CONFIG_ENTRY_ID, CONF_POLARITY, CONF_SOURCE_ENTITY, DOMAIN
from .coordinator import PowerOutageConfigEntry
from .forecast import project_week
from .history import map_state
from .models import ForecastMatrix, GridState, SlotStats
from .providers.base import AddressOutage, ProviderSnapshot, safe_error
from .sensor import PROVIDER_TZ, provider_comparison

_LOGGER = logging.getLogger(__name__)

PAYLOAD_VERSION = 1
WS_GET = f"{DOMAIN}/get"
WS_SUBSCRIBE = f"{DOMAIN}/subscribe"
ERR_NOT_LOADED = "not_loaded"

FRONTEND_URL_BASE = f"/{DOMAIN}_frontend"
CARD_MODULE = "forecast-card.js"
FRONTEND_DIR = Path(__file__).parent / "frontend"


@dataclass(slots=True)
class _FrontendState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    static_registered: bool = False
    module_url: str | None = None
    entries: set[str] = field(default_factory=set)


DATA_FRONTEND: HassKey[_FrontendState] = HassKey(f"{DOMAIN}_frontend")
DATA_SUBSCRIPTIONS: HassKey[dict[str, set[_Subscription]]] = HassKey(f"{DOMAIN}_ws_subscriptions")


# --- payload -------------------------------------------------------------------------------


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _cell(stats: SlotStats) -> dict[str, Any]:
    return {
        "frequency_pct": stats.frequency_pct,
        "samples": stats.samples,
        "outage_samples": stats.outage_samples,
        "weight_sum": stats.weight_sum,
        "category": stats.category.value,
    }


def _matrix(matrix: ForecastMatrix) -> dict[str, Any]:
    return {
        "schema_version": matrix.schema_version,
        "generated_at": matrix.generated_at.isoformat(),
        "timezone": matrix.timezone,
        "history_start": matrix.history_start.isoformat(),
        "history_end": matrix.history_end.isoformat(),
        "min_samples": matrix.min_samples,
        "coverage": matrix.coverage.as_dict(),
        "slots": [[_cell(cell) for cell in day] for day in matrix.slots],
    }


def _outage(outage: AddressOutage | None) -> dict[str, Any] | None:
    """Kind and times of an address notice; it has no address fields."""
    if outage is None:
        return None
    return {"kind": outage.kind, "start": _iso(outage.start), "end": _iso(outage.end)}


def _provider(
    snapshot: ProviderSnapshot | None, matrix: ForecastMatrix | None
) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    publication = snapshot.publication
    return {
        "provider": snapshot.provider,
        "group": snapshot.group,
        "origin": snapshot.origin.value if snapshot.origin else None,
        "stale": snapshot.stale,
        "last_success": _iso(snapshot.last_success),
        "publication": dict(publication),
        "schedule_hidden": publication.get("schedule") is False
        or publication.get("daily") is False,
        "external_operator": snapshot.external_operator,
        "address_outage": _outage(snapshot.address_outage),
        "error": safe_error(snapshot.error),
        "timezone": PROVIDER_TZ,
        "days": [day.as_dict() for day in snapshot.days],
        "comparison": provider_comparison(snapshot, matrix),
    }


def _grid(hass: HomeAssistant, settings: dict[str, Any]) -> dict[str, Any]:
    state = hass.states.get(settings[CONF_SOURCE_ENTITY])
    if state is None:
        return {"state": GridState.UNKNOWN.value, "last_changed": None}
    return {
        "state": map_state(state.state, settings[CONF_POLARITY]).value,
        "last_changed": state.last_changed.isoformat(),
    }


def build_payload(
    hass: HomeAssistant, entry: PowerOutageConfigEntry, now: datetime | None = None
) -> dict[str, Any]:
    """Versioned card payload for one loaded entry; no secrets, address or raw history."""
    now = now or dt_util.utcnow()
    runtime = entry.runtime_data
    coordinator = runtime.coordinator
    data = coordinator.data
    matrix = data.matrix if data else None
    status = coordinator.effective_status(now)
    return {
        "version": PAYLOAD_VERSION,
        "entry_id": entry.entry_id,
        "title": entry.title,
        "now": now.isoformat(),
        "forecast": {
            "status": status.value if status else "error",
            "last_success": _iso(data.last_success) if data else None,
            "last_error": data.last_error if data else "no_data",
            "matrix": _matrix(matrix) if matrix else None,
        },
        "projection": [day.as_dict() for day in project_week(matrix, now)] if matrix else [],
        "provider": _provider(runtime.provider_snapshot, matrix),
        "grid": _grid(hass, runtime.settings),
    }


# --- commands ------------------------------------------------------------------------------


def _loaded_entry(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> PowerOutageConfigEntry | None:
    """The requested entry, or ``None`` after sending an error that reveals nothing else."""
    entry = hass.config_entries.async_get_entry(msg[ATTR_CONFIG_ENTRY_ID])
    if entry is None or entry.domain != DOMAIN:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Config entry not found")
        return None
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], ERR_NOT_LOADED, "Config entry is not loaded")
        return None
    return entry


@websocket_api.websocket_command(
    {vol.Required("type"): WS_GET, vol.Required(ATTR_CONFIG_ENTRY_ID): str}
)
@callback
def ws_get(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the current payload of one entry."""
    if (entry := _loaded_entry(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], build_payload(hass, entry))


class _Subscription:
    """Pushes the payload of one entry to one connection until closed."""

    def __init__(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg_id: int,
        entry: PowerOutageConfigEntry,
    ) -> None:
        self._hass = hass
        self._connection = connection
        self._msg_id = msg_id
        self._entry = entry
        self._unsubs: list[CALLBACK_TYPE] = []
        self._pending = False
        self._closed = False

    @callback
    def start(self) -> None:
        runtime = self._entry.runtime_data
        self._unsubs.append(runtime.coordinator.async_add_listener(self._changed))
        runtime.provider_listeners.append(self._changed)
        self._unsubs.append(lambda: _discard(runtime.provider_listeners, self._changed))
        self._unsubs.append(
            async_track_state_change_event(
                self._hass, [runtime.settings[CONF_SOURCE_ENTITY]], self._grid_changed
            )
        )
        self._hass.data.setdefault(DATA_SUBSCRIPTIONS, {}).setdefault(
            self._entry.entry_id, set()
        ).add(self)

    @callback
    def _grid_changed(self, _event: Event[EventStateChangedData]) -> None:
        self._changed()

    @callback
    def _changed(self) -> None:
        """Coalesce bursts of updates within one loop iteration into one message."""
        if self._closed or self._pending:
            return
        self._pending = True
        self._hass.loop.call_soon(self._flush)

    @callback
    def _flush(self) -> None:
        self._pending = False
        if not self._closed:
            self.send_update()

    @callback
    def send_update(self) -> None:
        payload = build_payload(self._hass, self._entry)
        self._connection.send_message(
            websocket_api.event_message(self._msg_id, {"kind": "update", "data": payload})
        )

    @callback
    def close(self) -> None:
        """Remove every listener; safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        while self._unsubs:
            self._unsubs.pop()()
        subs = self._hass.data.get(DATA_SUBSCRIPTIONS, {}).get(self._entry.entry_id)
        if subs is not None:
            subs.discard(self)

    @callback
    def close_for_unload(self) -> None:
        """Tell the client the entry went away, then stop."""
        if self._closed:
            return
        self._connection.subscriptions.pop(self._msg_id, None)
        self._connection.send_message(
            websocket_api.event_message(self._msg_id, {"kind": "unloaded"})
        )
        self.close()


def _discard(listeners: list[Callable[[], None]], listener: Callable[[], None]) -> None:
    if listener in listeners:
        listeners.remove(listener)


@websocket_api.websocket_command(
    {vol.Required("type"): WS_SUBSCRIBE, vol.Required(ATTR_CONFIG_ENTRY_ID): str}
)
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send the payload now and after every change, until unsubscribed or unloaded."""
    if (entry := _loaded_entry(hass, connection, msg)) is None:
        return
    subscription = _Subscription(hass, connection, msg["id"], entry)
    subscription.start()
    connection.subscriptions[msg["id"]] = subscription.close
    connection.send_result(msg["id"])
    subscription.send_update()


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Register the WebSocket commands (once per Home Assistant run)."""
    websocket_api.async_register_command(hass, ws_get)
    websocket_api.async_register_command(hass, ws_subscribe)


@callback
def async_close_entry_subscriptions(hass: HomeAssistant, entry_id: str) -> None:
    """Close every subscription of an entry that is unloading."""
    for subscription in list(hass.data.get(DATA_SUBSCRIPTIONS, {}).pop(entry_id, set())):
        subscription.close_for_unload()


# --- frontend module -----------------------------------------------------------------------


async def async_register_frontend(hass: HomeAssistant, entry_id: str) -> None:
    """Serve the card and load it on every frontend page while an entry is loaded.

    The static path is registered once per run (aiohttp cannot remove routes);
    the module URL is added once and removed after the last entry unloads.
    No dashboard or Lovelace resource is changed.
    """
    state = hass.data.setdefault(DATA_FRONTEND, _FrontendState())
    async with state.lock:
        state.entries.add(entry_id)
        if getattr(hass, "http", None) is None:
            _LOGGER.debug("HTTP is not set up; the card module is not served")
            return
        if not state.static_registered:
            # Without cache headers the browser revalidates the card's sub-modules;
            # the main module URL carries the version for cache busting.
            await hass.http.async_register_static_paths(
                [StaticPathConfig(FRONTEND_URL_BASE, str(FRONTEND_DIR), cache_headers=False)]
            )
            state.static_registered = True
        if state.module_url is None and "frontend" in hass.config.components:
            version = (await async_get_integration(hass, DOMAIN)).version
            state.module_url = f"{FRONTEND_URL_BASE}/{CARD_MODULE}?v={version}"
            frontend.add_extra_js_url(hass, state.module_url)


@callback
def async_unregister_frontend(hass: HomeAssistant, entry_id: str) -> None:
    """Forget an unloaded entry; drop the module URL when none is left."""
    state = hass.data.get(DATA_FRONTEND)
    if state is None:
        return
    state.entries.discard(entry_id)
    if not state.entries and state.module_url is not None:
        frontend.remove_extra_js_url(hass, state.module_url)
        state.module_url = None
