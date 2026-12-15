"""Recorder adapter against the real recorder (F02, F09)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.power_outage_forecast.const import POLARITY_ON_IS_GRID, POLARITY_ON_IS_OUTAGE
from custom_components.power_outage_forecast.history import async_fetch_transitions, map_state
from custom_components.power_outage_forecast.models import GridState


@pytest.mark.parametrize(
    ("raw", "polarity", "expected"),
    [
        ("on", POLARITY_ON_IS_GRID, GridState.GRID),
        ("off", POLARITY_ON_IS_GRID, GridState.OUTAGE),
        ("on", POLARITY_ON_IS_OUTAGE, GridState.OUTAGE),
        ("off", POLARITY_ON_IS_OUTAGE, GridState.GRID),
        ("unavailable", POLARITY_ON_IS_GRID, GridState.UNKNOWN),
        ("unknown", POLARITY_ON_IS_OUTAGE, GridState.UNKNOWN),
        ("42", POLARITY_ON_IS_GRID, GridState.UNKNOWN),
    ],
)
def test_map_state(raw: str, polarity: str, expected: GridState) -> None:
    assert map_state(raw, polarity) is expected


async def test_reads_states_with_boundary_state(
    recorder_mock: object, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    t0 = datetime(2027, 3, 1, 8, 0, tzinfo=UTC)
    freezer.move_to(t0)
    hass.states.async_set("binary_sensor.grid", "off")
    await hass.async_block_till_done()
    freezer.move_to(t0 + timedelta(hours=1))
    hass.states.async_set("binary_sensor.grid", "unavailable")
    await hass.async_block_till_done()
    freezer.move_to(t0 + timedelta(hours=2))
    hass.states.async_set("binary_sensor.grid", "on")
    hass.states.async_set("binary_sensor.other", "off")
    await async_wait_recording_done(hass)

    start = t0 + timedelta(minutes=30)  # after the first change: boundary state included
    result = await async_fetch_transitions(
        hass, "binary_sensor.grid", POLARITY_ON_IS_GRID, start, t0 + timedelta(hours=3)
    )
    assert [t.state for t in result] == [GridState.OUTAGE, GridState.UNKNOWN, GridState.GRID]
    assert result[1].at == t0 + timedelta(hours=1)

    inverted = await async_fetch_transitions(
        hass, "binary_sensor.grid", POLARITY_ON_IS_OUTAGE, start, t0 + timedelta(hours=3)
    )
    assert [t.state for t in inverted] == [GridState.GRID, GridState.UNKNOWN, GridState.OUTAGE]

    empty = await async_fetch_transitions(
        hass, "binary_sensor.missing", POLARITY_ON_IS_GRID, start, t0 + timedelta(hours=3)
    )
    assert empty == []
