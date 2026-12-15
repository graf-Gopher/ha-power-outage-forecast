"""Binary sensor: is an outage historically expected in the current slot."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import PowerOutageConfigEntry
from .entity import PowerOutageEntity
from .forecast import current_category
from .models import Category


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: PowerOutageConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the binary sensor."""
    async_add_entities([ExpectedOutageBinarySensor(entry)])


class ExpectedOutageBinarySensor(PowerOutageEntity, BinarySensorEntity):
    """High = on, Low = off, Variable/Unknown = unavailable (never a false 'off')."""

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the entity."""
        super().__init__(entry, "expected")

    def _category(self) -> Category:
        data = self.coordinator.data
        if not data or not data.matrix:
            return Category.UNKNOWN
        return current_category(data.matrix, dt_util.utcnow())

    @property
    def available(self) -> bool:
        """Only High and Low give a definite answer."""
        return super().available and self._category() in (Category.HIGH, Category.LOW)

    @property
    def is_on(self) -> bool | None:
        """True for High, False for Low."""
        category = self._category()
        if category is Category.HIGH:
            return True
        if category is Category.LOW:
            return False
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The category behind the state."""
        return {"category": self._category().value}
