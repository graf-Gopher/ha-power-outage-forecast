"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ForecastCoordinator, PowerOutageConfigEntry


class PowerOutageEntity(CoordinatorEntity[ForecastCoordinator]):
    """Base entity: one device per config entry, unique IDs scoped to the entry."""

    _attr_has_entity_name = True

    def __init__(self, entry: PowerOutageConfigEntry, key: str) -> None:
        """Bind the entity to its entry."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
            manufacturer="Power Outage Forecast",
            model="Historical forecast",
        )
