"""Reporting under failure: bounded waits, restarts mid-request, blocks, DST and locks."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.power_outage_forecast.const import CONF_WEBHOOK_URL
from custom_components.power_outage_forecast.reporting import (
    DATA_REPORTING,
    ReportScheduler,
)

from .conftest import KYIV, make_entry
from .test_reporting import (
    SESSION,
    WEBHOOK_A,
    WEBHOOK_B,
    FakeResponse,
    FakeSession,
    advance,
    at,
    reporting_entry,
    send,
    setup,
    state,
)

pytestmark = pytest.mark.usefixtures("recorder_mock")


@pytest.fixture
def session() -> Iterator[FakeSession]:
    fake = FakeSession()
    with patch(SESSION, return_value=fake):
        yield fake


async def test_reporting_failure_huge_retry_after_is_bounded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    session.script = [FakeResponse(429, {"retry_after": 1e308})]
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(hours=5))
    assert len(session.calls) == 1
    limited = datetime.fromisoformat(state(entry)["rate_limited_until"])
    assert limited.astimezone(KYIV) == at(7, 5, d=30)  # clamped to one day

    with pytest.raises(HomeAssistantError, match="rate limit"):
        await send(hass, entry, "test")
    assert len(session.calls) == 1


async def test_reporting_failure_rate_limit_holds_across_days(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    session.script = [FakeResponse(429, None, {"Retry-After": str(24 * 3600)})]
    freezer.move_to(at(10))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(minutes=5))
    assert len(session.calls) == 1  # catch-up at 10:02

    freezer.move_to(at(7, 0, d=30))
    await advance(hass, freezer, timedelta(minutes=180))
    assert len(session.calls) == 1  # 07:05 is inside Discord's wait
    await advance(hass, freezer, timedelta(minutes=5))
    assert len(session.calls) == 2
    assert session.calls[1][2].astimezone(KYIV) == at(10, 2, d=30)


async def test_reporting_failure_compose_error_does_not_spin(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(7))
    entry = reporting_entry()
    broken = patch.object(ReportScheduler, "payload", side_effect=ValueError("too long"))
    with broken as payload:
        await setup(hass, entry)
        await advance(hass, freezer, timedelta(hours=2))
        assert payload.call_count == 1
        with pytest.raises(HomeAssistantError, match=r"could not be built \(ValueError\)"):
            await send(hass, entry, "production")
    assert session.calls == []
    assert state(entry)["blocked_date"] == "2027-03-29"


async def test_reporting_failure_store_error_does_not_spin(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    with patch.object(
        entry.runtime_data.store, "async_set", AsyncMock(side_effect=OSError("disk"))
    ) as save:
        await advance(hass, freezer, timedelta(minutes=19))
        assert save.call_count == 1  # first try at 07:05, the next not before 07:20
        await advance(hass, freezer, timedelta(minutes=2))
        assert save.call_count == 2
    assert session.calls == []


async def test_reporting_failure_restart_during_request_keeps_spacing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    session.gate = asyncio.Event()
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(minutes=6))
    assert len(session.calls) == 1  # still waiting for Discord
    assert state(entry)["attempts"] == 1

    assert await hass.config_entries.async_reload(entry.entry_id)
    session.gate.set()
    await advance(hass, freezer, timedelta(minutes=10))
    assert len(session.calls) == 1  # 07:20 at the earliest
    await advance(hass, freezer, timedelta(minutes=5))
    assert len(session.calls) == 2
    assert state(entry)["attempts"] == 2


async def test_reporting_failure_permanent_block_survives_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    session.script = [FakeResponse(404)]
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(minutes=10))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await advance(hass, freezer, timedelta(hours=1))
    assert len(session.calls) == 1

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_WEBHOOK_URL: WEBHOOK_B}
    )
    await hass.async_block_till_done()
    await advance(hass, freezer, timedelta(minutes=5))
    assert session.urls() == [WEBHOOK_A, WEBHOOK_B]


async def test_reporting_isolation_restart_of_two_unsent_entries(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(9))
    a = reporting_entry(WEBHOOK_A)
    b = make_entry("binary_sensor.grid_b", title="Home B", options={CONF_WEBHOOK_URL: WEBHOOK_B})
    await setup(hass, a, b)
    await advance(hass, freezer, timedelta(minutes=1))
    for entry in (a, b):
        assert await hass.config_entries.async_reload(entry.entry_id)
    await advance(hass, freezer, timedelta(minutes=1))
    assert session.calls == []  # the start delay begins again
    await advance(hass, freezer, timedelta(hours=1))
    assert sorted(session.urls()) == [WEBHOOK_A, WEBHOOK_B]


@pytest.mark.parametrize(
    "start",
    [
        datetime(2027, 3, 28, 8, 0, tzinfo=KYIV),  # spring forward at 03:00
        datetime(2027, 10, 31, 8, 0, tzinfo=KYIV),  # fall back at 04:00
    ],
)
async def test_reporting_dst_day_catch_up_once(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    session: FakeSession,
    mock_fetch: AsyncMock,
    start: datetime,
) -> None:
    freezer.move_to(start)
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(hours=4))
    assert len(session.calls) == 1
    assert state(entry)["sent_date"] == start.date().isoformat()
    freezer.move_to(start + timedelta(days=1) - timedelta(hours=1, minutes=5))
    await advance(hass, freezer, timedelta(minutes=10))
    sent = [call_at.astimezone(KYIV) for _u, _k, call_at in session.calls]
    assert [s.date() for s in sent] == [start.date(), start.date() + timedelta(days=1)]
    assert sent[1].strftime("%H:%M") == "07:05"


async def test_reporting_isolation_locks_are_per_entry(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(13))
    a = reporting_entry(WEBHOOK_A)
    b = make_entry("binary_sensor.grid_b", title="Home B", options={CONF_WEBHOOK_URL: WEBHOOK_B})
    await setup(hass, a, b)
    session.gate = asyncio.Event()
    first = hass.async_create_task(hass.data[DATA_REPORTING][a.entry_id].async_send("test"))
    second = hass.async_create_task(hass.data[DATA_REPORTING][b.entry_id].async_send("test"))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert sorted(session.urls()) == [WEBHOOK_A, WEBHOOK_B]  # B does not wait for A
    session.gate.set()
    await asyncio.gather(first, second)


async def test_reporting_failure_manual_429_is_remembered(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(13))
    entry = reporting_entry()
    await setup(hass, entry)
    # Discord asks for 10 minutes, or gives no hint: both wait at least 15 minutes.
    session.script = [FakeResponse(429, {"retry_after": 600}), FakeResponse(429)]
    for expected_calls in (1, 2):
        with pytest.raises(HomeAssistantError, match="http_429"):
            await send(hass, entry, "test")
        await advance(hass, freezer, timedelta(minutes=11))
        with pytest.raises(HomeAssistantError, match="rate limit"):
            await send(hass, entry, "test")
        assert len(session.calls) == expected_calls
        await advance(hass, freezer, timedelta(minutes=5))
    await send(hass, entry, "test")
    assert len(session.calls) == 3
