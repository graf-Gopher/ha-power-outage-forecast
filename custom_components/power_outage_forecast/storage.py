"""Per-entry persistent state (HA Store), versioned."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, SIGNATURE_KEYS, STORAGE_MINOR_VERSION, STORAGE_VERSION
from .models import ForecastMatrix


def signature(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Settings that a stored forecast depends on."""
    return {key: settings.get(key) for key in SIGNATURE_KEYS}


class ForecastStore:
    """Last-good forecast for one config entry.

    The forecast is dropped when the stored signature (source entity, polarity,
    timezone, window) differs from the current settings, so an incompatible
    forecast is never shown after a reconfiguration.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Create the store for one entry."""
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{entry_id}",
            minor_version=STORAGE_MINOR_VERSION,
        )
        self._data: dict[str, Any] = {}

    async def async_load(self) -> dict[str, Any]:
        """Load stored data (empty dict when nothing is stored)."""
        self._data = await self._store.async_load() or {}
        return self._data

    def load_forecast(
        self, settings: Mapping[str, Any]
    ) -> tuple[ForecastMatrix | None, datetime | None]:
        """Return the last-good forecast if it is compatible with ``settings``."""
        raw = self._data.get("forecast")
        if not raw or self._data.get("signature") != signature(settings):
            return None, None
        try:
            matrix = ForecastMatrix.from_dict(raw)
        except KeyError, TypeError, ValueError:
            return None, None
        last = self._data.get("last_success")
        return matrix, datetime.fromisoformat(last) if last else None

    async def async_save_forecast(
        self, settings: Mapping[str, Any], matrix: ForecastMatrix, last_success: datetime
    ) -> None:
        """Persist a successful forecast."""
        self._data["signature"] = signature(settings)
        self._data["forecast"] = matrix.as_dict()
        self._data["last_success"] = last_success.isoformat()
        await self._store.async_save(self._data)

    def get(self, key: str) -> Any:
        """Read another component's value (for example reporting state)."""
        return self._data.get(key)

    async def async_set(self, key: str, value: Any) -> None:
        """Store another component's value and persist."""
        self._data[key] = value
        await self._store.async_save(self._data)

    async def async_remove(self) -> None:
        """Delete the stored file (entry removed)."""
        await self._store.async_remove()
