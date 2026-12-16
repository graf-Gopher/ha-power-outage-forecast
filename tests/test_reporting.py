"""Discord reporting in Home Assistant: schedule, catch-up, retries, modes, isolation.

All HTTP goes to a fake session: no real Discord request is ever made.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.power_outage_forecast.const import (
    CONF_LANGUAGE,
    CONF_REPORT_TIME,
    CONF_WEBHOOK_URL,
    DOMAIN,
)
from custom_components.power_outage_forecast.reporting import (
    DATA_REPORTING,
    MAX_ATTEMPTS,
    STORE_KEY,
    async_send_report,
)

from .conftest import FETCH, KYIV, make_entry

WEBHOOK_A = "https://discord.com/api/webhooks/111111111/test_token_value_a"
WEBHOOK_B = "https://discord.com/api/webhooks/222222222/test_token_value_b"
pytestmark = pytest.mark.usefixtures("recorder_mock")
SESSION = "custom_components.power_outage_forecast.reporting.async_get_clientsession"


class FakeResponse:
    """Minimal aiohttp response."""

    def __init__(
        self, status: int, body: Any = None, headers: dict[str, str] | None = None
    ) -> None:
        self.status = status
        self._body = body
        self.headers = headers or {}

    async def json(self, content_type: str | None = None) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


class FakeSession:
    """Records every POST; answers from ``script`` (default 204)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], datetime]] = []
        self.script: list[FakeResponse | BaseException] = []
        self.gate: asyncio.Event | None = None

    def post(self, url: str, **kwargs: Any) -> Any:
        self.calls.append((url, kwargs, dt_util.utcnow()))
        item = self.script.pop(0) if self.script else FakeResponse(204)
        if isinstance(item, BaseException):
            raise item
        if self.gate is not None:
            return _Gated(item, self.gate)
        return item

    def urls(self) -> list[str]:
        return [url for url, _kw, _at in self.calls]


class _Gated:
    def __init__(self, response: FakeResponse, gate: asyncio.Event) -> None:
        self._response = response
        self._gate = gate

    async def __aenter__(self) -> FakeResponse:
        await self._gate.wait()
        return self._response

    async def __aexit__(self, *_exc: object) -> None:
        return None


@pytest.fixture
def session() -> Iterator[FakeSession]:
    fake = FakeSession()
    with patch(SESSION, return_value=fake):
        yield fake


def reporting_entry(webhook: str = WEBHOOK_A, **options: Any) -> MockConfigEntry:
    """Entry with a webhook; ``options`` override reporting settings."""
    return make_entry(
        options={
            CONF_WEBHOOK_URL: webhook,
            CONF_REPORT_TIME: "07:05:00",
            CONF_LANGUAGE: "en",
            **options,
        }
    )


async def setup(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    for entry in entries:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta) -> None:
    """Move the clock in one-minute steps so every timer fires on time."""
    end = dt_util.utcnow() + delta
    while (now := dt_util.utcnow()) < end:
        step = min(timedelta(minutes=1), end - now)
        freezer.tick(step)
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()


def state(entry: MockConfigEntry) -> dict[str, Any]:
    return entry.runtime_data.store.get(STORE_KEY) or {}


def at(h: int, mi: int = 0, d: int = 29) -> datetime:
    return datetime(2027, 3, d, h, mi, tzinfo=KYIV)


async def send(hass: HomeAssistant, entry: MockConfigEntry, mode: str) -> None:
    await hass.services.async_call(
        DOMAIN, "send_report", {"config_entry_id": entry.entry_id, "mode": mode}, blocking=True
    )


async def test_reporting_isolation_two_entries_catch_up_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(9))
    a = reporting_entry(WEBHOOK_A)
    b = make_entry(
        "binary_sensor.grid_b",
        title="Home B",
        options={CONF_WEBHOOK_URL: WEBHOOK_B, CONF_REPORT_TIME: "10:00:00"},
    )
    await setup(hass, a, b)
    assert session.calls == []  # catch-up waits for the start delay

    await advance(hass, freezer, timedelta(minutes=3))
    assert session.urls() == [WEBHOOK_A]  # B is not due before 10:00
    assert state(a)["sent_date"] == "2027-03-29"
    assert state(b) == {}

    await advance(hass, freezer, timedelta(hours=1))
    assert session.urls() == [WEBHOOK_A, WEBHOOK_B]
    assert state(b)["sent_date"] == "2027-03-29"

    await advance(hass, freezer, timedelta(hours=2))
    assert len(session.calls) == 2

    # Restart: the stored date prevents a second report today.
    for entry in (a, b):
        assert await hass.config_entries.async_reload(entry.entry_id)
    await advance(hass, freezer, timedelta(minutes=5))
    assert len(session.calls) == 2

    # Next day: each entry at its own time.
    freezer.move_to(at(7, 0, d=30))
    await advance(hass, freezer, timedelta(minutes=10))
    assert session.urls()[2:] == [WEBHOOK_A]
    payload = session.calls[2][1]["json"]
    assert payload["embeds"][0]["title"] == "Power outage forecast: Home A"
    assert payload["allowed_mentions"] == {"parse": []}


async def test_reporting_test_mode_does_not_dedupe(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(9))
    entry = reporting_entry(**{CONF_REPORT_TIME: "20:00:00"})
    await setup(hass, entry)

    await send(hass, entry, "test")
    assert session.calls[0][1]["json"]["embeds"][0]["title"].startswith("TEST")
    assert state(entry) == {}

    await send(hass, entry, "production")
    assert state(entry)["sent_date"] == "2027-03-29"

    freezer.move_to(at(19, 58))
    await advance(hass, freezer, timedelta(hours=1))
    assert len(session.calls) == 2  # production already counted for today


async def test_reporting_no_catch_up_after_window(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(13))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(hours=3))
    await hass.data[DATA_REPORTING][entry.entry_id].async_attempt()  # a late timer is a no-op
    assert session.calls == []


async def test_reporting_failure_retries_are_spaced(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    session.script = [
        FakeResponse(429, {"retry_after": 1800.0, "global": False}),
        TimeoutError(),
        FakeResponse(503),
        FakeResponse(429, None, {"Retry-After": "5"}),
        FakeResponse(204),
    ]
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(hours=3))

    times = [call_at.astimezone(KYIV).strftime("%H:%M") for _u, _k, call_at in session.calls]
    assert times == ["07:05", "07:35", "07:50", "08:05", "08:20"]
    saved = state(entry)
    assert saved["sent_date"] == "2027-03-29"
    assert saved["attempts"] == 5


async def test_reporting_failure_attempts_stop_at_cutoff(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    session.script = [FakeResponse(500)] * 40
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(hours=6))
    assert len(session.calls) == MAX_ATTEMPTS
    last = session.calls[-1][2].astimezone(KYIV)
    assert last.strftime("%H:%M") == "11:50"
    assert state(entry).get("sent_date") is None


async def test_reporting_failure_permanent_4xx_waits_for_next_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    session.script = [FakeResponse(404)]
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(hours=5))
    assert len(session.calls) == 1

    freezer.move_to(at(7, 0, d=30))
    await advance(hass, freezer, timedelta(minutes=10))
    assert len(session.calls) == 2
    assert state(entry)["sent_date"] == "2027-03-30"


async def test_reporting_failure_manual_send_is_not_marked_sent(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(13))
    entry = reporting_entry()
    await setup(hass, entry)
    session.script = [FakeResponse(500)]
    with pytest.raises(HomeAssistantError, match=r"not delivered \(http_500\)"):
        await send(hass, entry, "production")
    assert state(entry) == {}


async def test_reporting_failure_concurrent_sends_are_serialised(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(13))
    entry = reporting_entry()
    await setup(hass, entry)
    scheduler = hass.data[DATA_REPORTING][entry.entry_id]
    session.gate = asyncio.Event()
    session.script = [FakeResponse(500), FakeResponse(204)]
    first = hass.async_create_task(scheduler.async_send("production"))
    second = hass.async_create_task(scheduler.async_send("production"))
    await asyncio.sleep(0)
    assert len(session.calls) == 1  # the second waits for the lock
    session.gate.set()
    results = await asyncio.gather(first, second, return_exceptions=True)
    assert isinstance(results[0], HomeAssistantError)
    assert results[1] is None
    assert len(session.calls) == 2
    assert state(entry)["sent_date"] == "2027-03-29"


async def test_reporting_failure_of_history_and_provider_still_reports(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession
) -> None:
    freezer.move_to(at(9))
    entry = reporting_entry(provider="dtek_krem")
    with patch(FETCH, AsyncMock(side_effect=RuntimeError("recorder down"))):
        await setup(hass, entry)
        await advance(hass, freezer, timedelta(minutes=3))
    assert len(session.calls) == 1
    warnings = session.calls[0][1]["json"]["embeds"][1]["description"]
    assert "No grid history yet" in warnings
    assert "No DTEK schedule is available" in warnings


async def test_reporting_unload_cancels_timers(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(6))
    entry = reporting_entry()
    await setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.entry_id not in hass.data.get(DATA_REPORTING, {})
    await advance(hass, freezer, timedelta(hours=2))
    assert session.calls == []


async def test_reporting_action_validation(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, session: FakeSession, mock_fetch: AsyncMock
) -> None:
    freezer.move_to(at(13))
    entry = reporting_entry()
    await setup(hass, entry)
    with pytest.raises(ServiceValidationError) as err:
        await async_send_report(hass, entry, "loud")
    assert err.value.translation_key == "invalid_mode"

    other = reporting_entry("https://example.com/api/webhooks/1/test_token_value_c")
    await setup(hass, other)
    with pytest.raises(ServiceValidationError) as err:
        await send(hass, other, "test")
    assert err.value.translation_key == "reporting_unavailable"
    assert session.calls == []
