"""Power Outage Forecast integration."""

from __future__ import annotations

import logging
from functools import partial
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_MODE,
    CONF_HISTORY_DAYS,
    CONF_POLARITY,
    CONF_PROVIDER,
    CONF_TIMEZONE,
    CONF_WEBHOOK_URL,
    DEFAULT_HISTORY_DAYS,
    DOMAIN,
    POLARITY_ON_IS_GRID,
    PROVIDER_NONE,
    REPORT_MODES,
    SERVICE_REFRESH,
    SERVICE_SEND_REPORT,
)
from .coordinator import ForecastCoordinator, PowerOutageConfigEntry, RuntimeData, entry_settings
from .hooks import PROVIDER_MODULE, REPORTING_MODULE, async_load_optional
from .storage import ForecastStore
from .websocket import (
    async_close_entry_subscriptions,
    async_register_commands,
    async_register_frontend,
    async_unregister_frontend,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

REFRESH_SCHEMA = vol.Schema({vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string})
SEND_REPORT_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_MODE, default="test"): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register entry-scoped actions once."""

    async def _refresh(call: ServiceCall) -> None:
        entry = _loaded_entry(hass, call.data[ATTR_CONFIG_ENTRY_ID])
        await entry.runtime_data.coordinator.async_refresh()

    async def _send_report(call: ServiceCall) -> None:
        mode = call.data[ATTR_MODE]
        if mode not in REPORT_MODES:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_mode")
        entry = _loaded_entry(hass, call.data[ATTR_CONFIG_ENTRY_ID])
        module = await async_load_optional(hass, REPORTING_MODULE)
        sender = getattr(module, "async_send_report", None) if module else None
        if sender is None or not entry_settings(entry).get(CONF_WEBHOOK_URL):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="reporting_unavailable"
            )
        await sender(hass, entry, mode)

    async_register_commands(hass)
    hass.services.async_register(DOMAIN, SERVICE_REFRESH, _refresh, schema=REFRESH_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_SEND_REPORT, _send_report, schema=SEND_REPORT_SCHEMA
    )
    return True


def _loaded_entry(hass: HomeAssistant, entry_id: str) -> PowerOutageConfigEntry:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_found")
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_loaded")
    return entry


async def async_setup_entry(hass: HomeAssistant, entry: PowerOutageConfigEntry) -> bool:
    """Set up one forecast instance; never fails because a source is down."""
    settings = entry_settings(entry)
    # Load the timezone off the event loop so later look-ups hit the cache.
    await dt_util.async_get_time_zone(settings[CONF_TIMEZONE])
    store = ForecastStore(hass, entry.entry_id)
    await store.async_load()
    coordinator = ForecastCoordinator(hass, entry, settings, store)
    coordinator.restore_last_good()
    entry.runtime_data = RuntimeData(coordinator=coordinator, store=store, settings=settings)

    await coordinator.async_refresh()
    for unsub in coordinator.async_start():
        entry.async_on_unload(unsub)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await async_register_frontend(hass, entry.entry_id)
    entry.async_on_unload(partial(async_unregister_frontend, hass, entry.entry_id))
    # Close card subscriptions before the coordinator and provider listeners go away.
    entry.async_on_unload(partial(async_close_entry_subscriptions, hass, entry.entry_id))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if settings.get(CONF_PROVIDER, PROVIDER_NONE) != PROVIDER_NONE:
        await _async_setup_optional(hass, entry, PROVIDER_MODULE, "async_setup_provider")
    if settings.get(CONF_WEBHOOK_URL):
        await _async_setup_optional(hass, entry, REPORTING_MODULE, "async_setup_reporting")
    return True


async def _async_setup_optional(
    hass: HomeAssistant, entry: PowerOutageConfigEntry, module_name: str, func_name: str
) -> None:
    """Start an optional module; its absence or failure never blocks setup."""
    module = await async_load_optional(hass, module_name)
    func = getattr(module, func_name, None) if module else None
    if func is None:
        return
    try:
        unload = await func(hass, entry, entry.runtime_data)
    except Exception as err:  # optional module must not break the core
        _LOGGER.warning("Optional module %s failed to start: %s", module_name, type(err).__name__)
        return
    if unload is not None:
        entry.async_on_unload(unload)


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PowerOutageConfigEntry) -> bool:
    """Unload platforms; ``async_on_unload`` callbacks cancel timers and listeners."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the stored forecast when the entry is removed."""
    await ForecastStore(hass, entry.entry_id).async_remove()


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate older entries; reject entries from a newer version."""
    if entry.version > 1:
        return False
    if entry.version == 1 and entry.minor_version < 1:
        data: dict[str, Any] = {
            CONF_POLARITY: POLARITY_ON_IS_GRID,
            CONF_HISTORY_DAYS: DEFAULT_HISTORY_DAYS,
            CONF_TIMEZONE: hass.config.time_zone,
            **entry.data,
        }
        hass.config_entries.async_update_entry(entry, data=data, version=1, minor_version=1)
    return True
