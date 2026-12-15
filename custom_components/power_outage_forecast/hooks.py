"""Optional module hooks: provider and reporting modules may be absent."""

from __future__ import annotations

import importlib
import importlib.util
import logging
from types import ModuleType

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_PACKAGE = __name__.rsplit(".", 1)[0]

PROVIDER_MODULE = "providers.dtek_krem"
REPORTING_MODULE = "reporting"


async def async_load_optional(hass: HomeAssistant, name: str) -> ModuleType | None:
    """Import ``<package>.<name>`` if it exists; never import a missing module."""
    full = f"{_PACKAGE}.{name}"
    try:
        if importlib.util.find_spec(full) is None:
            return None
    except ModuleNotFoundError:
        return None
    return await hass.async_add_import_executor_job(importlib.import_module, full)


async def async_provider_groups(
    hass: HomeAssistant, provider_entry_id: str
) -> tuple[list[str], str | None]:
    """Group IDs offered by the provider entry, or an error key."""
    module = await async_load_optional(hass, PROVIDER_MODULE)
    func = getattr(module, "async_provider_groups", None) if module else None
    if func is None:
        return [], "provider_unavailable"
    groups, error = await func(hass, provider_entry_id)
    return list(groups), error
