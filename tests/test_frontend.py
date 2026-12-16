"""Frontend module registration: served locally, added once, removed after the last unload (U1, F01)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock

import pytest
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.power_outage_forecast.websocket import DATA_FRONTEND

from .conftest import make_entry

pytestmark = pytest.mark.usefixtures("recorder_mock", "mock_fetch")

_MANIFEST = Path(__file__).parents[1] / "custom_components/power_outage_forecast/manifest.json"
MODULE = (
    "/power_outage_forecast_frontend/forecast-card.js?v="
    + json.loads(_MANIFEST.read_text(encoding="utf-8"))["version"]
)


@pytest.fixture
def on_change() -> Mock:
    """Records every module URL change the frontend would push to open pages."""
    return Mock()


@pytest.fixture
def module_urls(hass: HomeAssistant, on_change: Mock) -> Iterator[UrlManager]:
    """Stand in for the frontend component (its hass_frontend package is not installed)."""
    manager = UrlManager(on_change, [])
    hass.data[DATA_EXTRA_MODULE_URL] = manager
    hass.config.components.add("frontend")
    yield manager


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_module_registered_once_across_entries_and_reload(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    module_urls: UrlManager,
    on_change: Mock,
) -> None:
    assert await async_setup_component(hass, "http", {})
    client = await hass_client()
    entry_a = make_entry()
    entry_b = make_entry("binary_sensor.grid_b", title="Home B")
    await _setup(hass, entry_a)
    await _setup(hass, entry_b)
    assert module_urls.urls == {MODULE}

    assert await hass.config_entries.async_reload(entry_a.entry_id)
    await hass.async_block_till_done()
    assert module_urls.urls == {MODULE}
    assert on_change.call_args_list == [(("added", MODULE),)]
    assert hass.data[DATA_FRONTEND].entries == {entry_a.entry_id, entry_b.entry_id}

    response = await client.get(MODULE)
    assert response.status == 200
    assert "power-outage-forecast-card" in await response.text()
    for module in (
        "forecast-dom.js",
        "forecast-editor.js",
        "forecast-grid.js",
        "forecast-i18n.js",
        "forecast-model.js",
        "forecast-provider.js",
    ):
        sub = await client.get(f"/power_outage_forecast_frontend/{module}")
        assert sub.status == 200
        assert "max-age" not in sub.headers.get("Cache-Control", "")
    assert (await client.get("/power_outage_forecast_frontend/../manifest.json")).status == 404

    assert await hass.config_entries.async_unload(entry_a.entry_id)
    assert module_urls.urls == {MODULE}
    assert await hass.config_entries.async_unload(entry_b.entry_id)
    assert not module_urls.urls

    # Loading again adds the URL back without registering the static path twice.
    assert await hass.config_entries.async_setup(entry_a.entry_id)
    await hass.async_block_till_done()
    assert module_urls.urls == {MODULE}


async def test_without_http_or_frontend_setup_still_succeeds(hass: HomeAssistant) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    state = hass.data[DATA_FRONTEND]
    assert (state.static_registered, state.module_url) == (False, None)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert state.entries == set()


async def test_static_path_without_frontend_component(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    assert await async_setup_component(hass, "http", {})
    client = await hass_client()
    entry = make_entry()
    await _setup(hass, entry)
    state = hass.data[DATA_FRONTEND]
    assert (state.static_registered, state.module_url) == (True, None)
    assert (await client.get("/power_outage_forecast_frontend/forecast-card.js")).status == 200
