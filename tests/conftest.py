"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.power_outage_forecast.const import (
    CONF_HISTORY_DAYS,
    CONF_POLARITY,
    CONF_PROVIDER,
    CONF_SOURCE_ENTITY,
    CONF_TIMEZONE,
    DOMAIN,
    POLARITY_ON_IS_GRID,
    PROVIDER_NONE,
)
from custom_components.power_outage_forecast.models import GridState, Transition

KYIV = ZoneInfo("Europe/Kyiv")
# Monday 2027-03-29 09:00 Kyiv (EEST, UTC+3).
NOW = datetime(2027, 3, 29, 6, 0, tzinfo=UTC)
FETCH = "custom_components.power_outage_forecast.coordinator.async_fetch_transitions"


def make_entry(
    entity_id: str = "binary_sensor.grid_a",
    *,
    title: str = "Home A",
    polarity: str = POLARITY_ON_IS_GRID,
    options: dict[str, object] | None = None,
    version: int = 1,
    minor_version: int = 1,
) -> MockConfigEntry:
    """A config entry like the one the flow creates."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=title,
        data={
            CONF_SOURCE_ENTITY: entity_id,
            CONF_POLARITY: polarity,
            CONF_HISTORY_DAYS: 42,
            CONF_TIMEZONE: "Europe/Kyiv",
        },
        options={CONF_PROVIDER: PROVIDER_NONE, **(options or {})},
        version=version,
        minor_version=minor_version,
    )


def weekly_high_transitions(now: datetime = NOW, weeks: int = 4) -> list[Transition]:
    """Mondays 10:00-11:00 outage for the last ``weeks`` weeks, grid otherwise."""
    result = [Transition(now - timedelta(days=50), GridState.GRID)]
    base = datetime(2027, 3, 29, 10, 0, tzinfo=KYIV)
    for week in range(weeks, 0, -1):
        start = (base - timedelta(weeks=week)).astimezone(UTC)
        result.append(Transition(start, GridState.OUTAGE))
        result.append(Transition(start + timedelta(hours=1), GridState.GRID))
    return result


@pytest.fixture
def mock_fetch() -> Iterator[AsyncMock]:
    """Patch the recorder read with a weekly High pattern."""
    with patch(FETCH, AsyncMock(return_value=weekly_high_transitions())) as mock:
        yield mock
