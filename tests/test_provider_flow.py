"""End-to-end: the config flow picks a provider entry and group from the fake provider."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.power_outage_forecast.const import (
    CONF_HISTORY_DAYS,
    CONF_INCLUDE_ADDRESS,
    CONF_LANGUAGE,
    CONF_NAME,
    CONF_POLARITY,
    CONF_PROVIDER,
    CONF_PROVIDER_ENTRY_ID,
    CONF_PROVIDER_GROUP,
    CONF_REPORT_TIME,
    CONF_SOURCE_ENTITY,
    CONF_STALE_MINUTES,
    CONF_TIMEZONE,
    DOMAIN,
)

from .conftest import KYIV
from .test_provider_runtime import FakeProvider, state
from .test_provider_support import PROVIDER_ENTRY_A, PROVIDER_ENTRY_B

pytestmark = pytest.mark.usefixtures("recorder_mock")

CORE = {
    CONF_NAME: "Home",
    CONF_SOURCE_ENTITY: "binary_sensor.grid_a",
    CONF_POLARITY: "on_is_grid",
    CONF_HISTORY_DAYS: 42,
    CONF_TIMEZONE: "Europe/Kyiv",
}


@pytest.fixture
def fake_provider(hass: HomeAssistant) -> FakeProvider:
    """Two loaded provider entries behind the fake ``get_schedule`` action."""
    fake = FakeProvider(hass)
    fake.add_entry(PROVIDER_ENTRY_A)
    fake.add_entry(PROVIDER_ENTRY_B)
    fake.register()
    return fake


async def test_provider_flow_selects_entry_and_group_then_shows_schedule(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    fake_provider: FakeProvider,
) -> None:
    """U1: choose the second of two provider entries, confirm its group, see its schedule."""
    freezer.move_to(datetime(2027, 3, 29, 9, 0, tzinfo=KYIV))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    flow_id = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow_id, CORE)
    assert result["step_id"] == "provider"
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {
            CONF_PROVIDER: "dtek_krem",
            CONF_PROVIDER_ENTRY_ID: PROVIDER_ENTRY_B,
            CONF_STALE_MINUTES: 30,
        },
    )
    assert result["step_id"] == "provider_group"
    assert fake_provider.calls == [PROVIDER_ENTRY_B]
    # The flow offers only the provider's groups; nothing is preselected.
    result = await hass.config_entries.flow.async_configure(flow_id, {})
    assert result["errors"] == {"base": "provider_group_required"}
    # A group the provider did not report is rejected by the flow itself.
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(flow_id, {CONF_PROVIDER_GROUP: "GPV9.9"})
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PROVIDER_GROUP: "GPV4.2"}
    )
    assert result["step_id"] == "reporting"
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_REPORT_TIME: "07:05:00", CONF_LANGUAGE: "uk", CONF_INCLUDE_ADDRESS: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    entry = hass.config_entries.async_get_entry(result["result"].entry_id)
    assert entry is not None
    assert entry.options[CONF_PROVIDER_ENTRY_ID] == PROVIDER_ENTRY_B
    attrs = state(hass, entry, "provider").attributes
    assert state(hass, entry, "provider").state == "GPV4.2"
    assert attrs["stale"] is False
    assert attrs["days"][0]["slots"][2] == "scheduled_off"  # GPV4.2's own schedule
    assert attrs["days"][0]["slots"][24] == "scheduled_on"
    # History is independent: still the recorder-based High on Monday 10:00.
    risk_matrix = entry.runtime_data.coordinator.data.matrix
    assert risk_matrix.cell(0, 20).category.value == "high"
