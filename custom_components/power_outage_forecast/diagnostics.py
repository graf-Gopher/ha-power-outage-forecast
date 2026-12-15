"""Diagnostics without secrets, addresses or raw history."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import REDACT_KEYS
from .coordinator import PowerOutageConfigEntry
from .providers.base import safe_error


async def async_get_config_entry_diagnostics(
    _hass: HomeAssistant, entry: PowerOutageConfigEntry
) -> dict[str, Any]:
    """Return redacted settings and forecast metadata."""
    runtime = entry.runtime_data
    data = runtime.coordinator.data
    status = runtime.coordinator.effective_status()
    forecast: dict[str, Any] = {"status": status.value if status else None}
    if data is not None:
        forecast["last_success"] = data.last_success.isoformat() if data.last_success else None
        forecast["last_error"] = data.last_error
        if data.matrix is not None:
            forecast["generated_at"] = data.matrix.generated_at.isoformat()
            forecast["coverage"] = data.matrix.coverage.as_dict()
    snapshot = runtime.provider_snapshot
    provider: dict[str, Any] | None = None
    if snapshot is not None:
        origin = snapshot.origin.value if snapshot.origin else None
        provider = {
            "provider": snapshot.provider,
            "group": snapshot.group,
            "origin": origin,
            "stale": snapshot.stale,
            "days": len(snapshot.days),
            "error": safe_error(snapshot.error),
        }
    return {
        "settings": async_redact_data(runtime.settings, REDACT_KEYS),
        "forecast": forecast,
        "provider": provider,
    }
