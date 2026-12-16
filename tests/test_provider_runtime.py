"""DTEK KREM adapter inside Home Assistant, against a fake provider action."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.power_outage_forecast.const import (
    CONF_PROVIDER,
    CONF_PROVIDER_ENTRY_ID,
    CONF_PROVIDER_GROUP,
    CONF_STALE_MINUTES,
    DOMAIN,
    PROVIDER_DOMAIN_DTEK,
)
from custom_components.power_outage_forecast.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.power_outage_forecast.hooks import async_provider_groups
from custom_components.power_outage_forecast.sensor import ProviderSensor

from .conftest import KYIV, make_entry
from .test_provider_support import (
    ADDRESS_TEXT,
    PROVIDER_ENTRY_A,
    PROVIDER_ENTRY_B,
    response,
    slots,
)

pytestmark = pytest.mark.usefixtures("recorder_mock")

START = datetime(2027, 3, 29, 9, 0, tzinfo=KYIV)


@dataclass
class FakeProvider:
    """The ``dtek_krem_outages.get_schedule`` action with scripted answers."""

    hass: HomeAssistant
    answers: dict[str, Any] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    entries: dict[str, MockConfigEntry] = field(default_factory=dict)
    gate: asyncio.Event | None = None

    def add_entry(self, entry_id: str, state: ConfigEntryState = ConfigEntryState.LOADED) -> None:
        entry = MockConfigEntry(domain=PROVIDER_DOMAIN_DTEK, entry_id=entry_id, state=state)
        entry.add_to_hass(self.hass)
        self.entries[entry_id] = entry
        self.answers[entry_id] = response(config_entry_id=entry_id)

    def register(self) -> None:
        self.hass.services.async_register(
            PROVIDER_DOMAIN_DTEK,
            "get_schedule",
            self._handle,
            supports_response=SupportsResponse.ONLY,
        )

    async def _handle(self, call: ServiceCall) -> ServiceResponse:
        entry_id = call.data["config_entry_id"]
        self.calls.append(entry_id)
        if self.gate is not None:
            await self.gate.wait()
        answer = self.answers[entry_id]
        if isinstance(answer, Exception):
            raise answer
        result: ServiceResponse = answer
        return result


@pytest.fixture
def provider(hass: HomeAssistant) -> FakeProvider:
    fake = FakeProvider(hass)
    fake.add_entry(PROVIDER_ENTRY_A)
    fake.add_entry(PROVIDER_ENTRY_B)
    fake.register()
    return fake


def provider_entry(
    provider_entry_id: str = PROVIDER_ENTRY_A,
    group: str = "GPV3.1",
    entity_id: str = "binary_sensor.grid_a",
    title: str = "Home A",
) -> MockConfigEntry:
    return make_entry(
        entity_id,
        title=title,
        options={
            CONF_PROVIDER: "dtek_krem",
            CONF_PROVIDER_ENTRY_ID: provider_entry_id,
            CONF_PROVIDER_GROUP: group,
            CONF_STALE_MINUTES: 30,
        },
    )


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def state(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> Any:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
    assert entity_id is not None
    result = hass.states.get(entity_id)
    assert result is not None
    return result


async def tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_provider_user_flow_daily_then_weekly_and_isolation(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    """U1: two entries, each its own provider entry and confirmed group."""
    freezer.move_to(START)
    entry_a = provider_entry()
    entry_b = provider_entry(PROVIDER_ENTRY_B, "GPV4.2", "binary_sensor.grid_b", "Home B")
    await setup(hass, entry_a)
    await setup(hass, entry_b)
    matrix_a = entry_a.runtime_data.coordinator.data.matrix

    a = state(hass, entry_a, "provider")
    assert a.state == "GPV3.1"
    assert a.attributes["origin"] == "dtek" and a.attributes["stale"] is False
    days = a.attributes["days"]
    assert [d["source"] for d in days] == ["daily", "daily"] + ["weekly"] * 5
    assert days[0]["slots"][24] == "scheduled_off" and days[2]["slots"][40] == "possible_off"
    assert a.attributes["address_outage"]["kind"] == "emergency"
    # Daily 12:00-15:00 differs from historical Low; history has High Monday 10:00-11:00.
    comparison = a.attributes["comparison"]
    assert comparison[0]["date"] == "2027-03-29"
    assert comparison[0]["scheduled_off_vs_low"] == ["12:00–15:00"]
    assert comparison[0]["scheduled_on_vs_high"] == ["10:00–11:00"]
    assert len(comparison) == 2  # weekly days are never compared

    start = state(hass, entry_a, "next_start")
    end = state(hass, entry_a, "next_end")
    assert start.state == datetime(2027, 3, 29, 9, 0, tzinfo=UTC).isoformat()
    assert end.state == datetime(2027, 3, 29, 12, 0, tzinfo=UTC).isoformat()
    assert start.attributes["source"] == "provider_daily"
    assert start.attributes["confidence"] == "confirmed"

    b = state(hass, entry_b, "provider")
    assert b.state == "GPV4.2" and b.attributes["days"][0]["slots"][2] == "scheduled_off"
    assert sorted(provider.calls) == [PROVIDER_ENTRY_A, PROVIDER_ENTRY_B]
    # The provider never touches the historical matrix.
    assert entry_a.runtime_data.coordinator.data.matrix is matrix_a


async def test_provider_history_fallback_when_no_daily_outage(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    freezer.move_to(START)
    days = {"2027-03-29": {"schedule": slots()}}
    provider.answers[PROVIDER_ENTRY_A] = response(
        config_entry_id=PROVIDER_ENTRY_A, groups={"GPV3.1": {"days": days, "weekly": {}}}
    )
    entry = provider_entry()
    await setup(hass, entry)
    start = state(hass, entry, "next_start")
    assert start.attributes["source"] == "history"
    assert start.state == datetime(2027, 3, 29, 7, 0, tzinfo=UTC).isoformat()


async def test_provider_event_and_timer_refresh_then_unload(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    """U2: only the selected entry's events refresh; unload stops everything."""
    freezer.move_to(START)
    entry = provider_entry()
    await setup(hass, entry)
    assert provider.calls == [PROVIDER_ENTRY_A]

    hass.bus.async_fire(
        "dtek_krem_outages_event", {"type": "schedule_changed", "config_entry_id": PROVIDER_ENTRY_B}
    )
    await hass.async_block_till_done()
    assert provider.calls == [PROVIDER_ENTRY_A]

    hass.bus.async_fire(
        "dtek_krem_outages_event", {"type": "schedule_changed", "config_entry_id": PROVIDER_ENTRY_A}
    )
    await hass.async_block_till_done()
    assert provider.calls == [PROVIDER_ENTRY_A] * 2

    await tick(hass, freezer, timedelta(minutes=5, seconds=1))
    assert provider.calls == [PROVIDER_ENTRY_A] * 3

    listeners = entry.runtime_data.provider_listeners
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass.bus.async_fire(
        "dtek_krem_outages_event", {"type": "schedule_changed", "config_entry_id": PROVIDER_ENTRY_A}
    )
    await tick(hass, freezer, timedelta(minutes=10))
    assert provider.calls == [PROVIDER_ENTRY_A] * 3
    assert listeners == []


async def test_provider_refreshes_are_coalesced(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    freezer.move_to(START)
    entry = provider_entry()
    await setup(hass, entry)
    provider.gate = asyncio.Event()
    for _ in range(5):
        hass.bus.async_fire(
            "dtek_krem_outages_event",
            {"type": "schedule_changed", "config_entry_id": PROVIDER_ENTRY_A},
        )
    await asyncio.sleep(0)
    # One fetch is in flight; the other four triggers wait as a single pending refresh.
    assert len(provider.calls) == 2
    provider.gate.set()
    await hass.async_block_till_done()
    assert len(provider.calls) == 3


def _categories(entry: MockConfigEntry) -> list[str]:
    matrix = entry.runtime_data.coordinator.data.matrix
    return [cell.category.value for row in matrix.slots for cell in row]


async def test_provider_failure_keeps_last_good_and_history(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    """N2: malformed answers and service errors keep the last good data, stale."""
    freezer.move_to(START)
    entry = provider_entry()
    await setup(hass, entry)
    categories_before = _categories(entry)
    good = state(hass, entry, "provider").attributes["days"]

    failures: list[tuple[Any, str]] = [
        (
            response(
                config_entry_id=PROVIDER_ENTRY_A,
                groups={"GPV3.1": {"days": {"2027-03-29": {"schedule": "1" * 47}}, "weekly": {}}},
            ),
            "provider_invalid_response",
        ),
        ({"entries": "nope"}, "provider_schema_changed"),
        ({"entries": []}, "provider_invalid_response"),
        (HomeAssistantError("network down at Example street"), "provider_error"),
        (
            HomeAssistantError(translation_domain="x", translation_key="rate_limited"),
            "provider_rate_limited",
        ),
        (
            ServiceValidationError(translation_domain="x", translation_key="entry_not_loaded"),
            "provider_entry_not_loaded",
        ),
        (OSError("offline"), "provider_offline"),
        (
            response(config_entry_id=PROVIDER_ENTRY_A, groups={}, groups_mode="any"),
            "provider_group_missing",
        ),
    ]
    for answer, code in failures:
        provider.answers[PROVIDER_ENTRY_A] = answer
        await tick(hass, freezer, timedelta(minutes=5, seconds=1))
        attrs = state(hass, entry, "provider").attributes
        assert (attrs["stale"], attrs["error"]) == (True, code), code
        assert attrs["days"] == good
        assert not any(part in str(attrs) for part in ADDRESS_TEXT)
        # A stale provider never drives next_start; history takes over.
        assert state(hass, entry, "next_start").attributes["source"] == "history"
    # History refreshes on its own schedule; provider failures never change it.
    assert _categories(entry) == categories_before

    provider.answers[PROVIDER_ENTRY_A] = response(config_entry_id=PROVIDER_ENTRY_A)
    await tick(hass, freezer, timedelta(minutes=5, seconds=1))
    attrs = state(hass, entry, "provider").attributes
    assert attrs["error"] is None


async def test_provider_timeout(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    """A provider that does not answer within the call timeout."""
    provider.answers[PROVIDER_ENTRY_A] = TimeoutError()
    freezer.move_to(START)
    entry = provider_entry()
    await setup(hass, entry)
    assert state(hass, entry, "provider").attributes["error"] == "provider_timeout"


@pytest.mark.parametrize(
    ("prepare", "code"),
    [
        (
            lambda p: p.hass.services.async_remove(PROVIDER_DOMAIN_DTEK, "get_schedule"),
            "provider_not_installed",
        ),
        (
            lambda p: p.hass.config_entries.async_remove(PROVIDER_ENTRY_A),
            "provider_entry_not_found",
        ),
        (
            lambda p: p.entries[PROVIDER_ENTRY_A].mock_state(p.hass, ConfigEntryState.NOT_LOADED),
            "provider_entry_not_loaded",
        ),
    ],
)
async def test_provider_failure_missing_provider_never_blocks_setup(
    hass: HomeAssistant,
    *,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
    prepare: Callable[[FakeProvider], Any],
    code: str,
) -> None:
    """N1: missing provider, removed or unloaded entry: explicit error, core works."""
    freezer.move_to(START)
    result = prepare(provider)
    if result is not None and hasattr(result, "__await__"):
        await result
    entry = provider_entry()
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    attrs = state(hass, entry, "provider").attributes
    assert (attrs["stale"], attrs["error"], attrs["days"]) == (True, code, [])
    assert state(hass, entry, "risk").state != STATE_UNAVAILABLE
    assert provider.calls == []


async def test_provider_loaded_later_is_picked_up(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    freezer.move_to(START)
    hass.services.async_remove(PROVIDER_DOMAIN_DTEK, "get_schedule")
    entry = provider_entry()
    await setup(hass, entry)
    assert state(hass, entry, "provider").attributes["error"] == "provider_not_installed"
    provider.register()
    await hass.async_block_till_done()
    attrs = state(hass, entry, "provider").attributes
    assert (attrs["error"], attrs["stale"]) == (None, False)


async def test_provider_diagnostics_and_states_redact_address(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    freezer.move_to(START)
    entry = provider_entry()
    await setup(hass, entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["provider"]["group"] == "GPV3.1"
    texts = [str(diagnostics)] + [str(s.as_dict()) for s in hass.states.async_all()]
    for text in texts:
        assert not any(part in text for part in ADDRESS_TEXT)


async def test_provider_unrecorded_attributes(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
) -> None:
    assert {"days", "comparison"} <= ProviderSensor._unrecorded_attributes


async def test_provider_groups_for_config_flow(hass: HomeAssistant, provider: FakeProvider) -> None:
    """The flow gets group IDs only, through the core hook; never an address."""
    assert await async_provider_groups(hass, PROVIDER_ENTRY_A) == (["GPV3.1", "GPV4.2"], None)
    assert await async_provider_groups(hass, "missing") == ([], "provider_unavailable")
    provider.answers[PROVIDER_ENTRY_A] = {"entries": None}
    assert await async_provider_groups(hass, PROVIDER_ENTRY_A) == ([], "provider_invalid_response")
    provider.answers[PROVIDER_ENTRY_A] = response(
        config_entry_id=PROVIDER_ENTRY_A, groups={}, groups_mode="all", group="GPV3.1"
    )
    assert await async_provider_groups(hass, PROVIDER_ENTRY_A) == ([], "provider_no_groups")
    # Main groups mode without a per-group block: the main group is still offered.
    provider.answers[PROVIDER_ENTRY_A] = response(
        config_entry_id=PROVIDER_ENTRY_A, groups={"bad group!": {}}, group="GPV1.1"
    )
    assert await async_provider_groups(hass, PROVIDER_ENTRY_A) == (["GPV1.1"], None)


async def test_provider_failure_unexpected_errors_go_stale_without_text(
    hass: HomeAssistant,
    *,
    freezer: FrozenDateTimeFactory,
    mock_fetch: AsyncMock,
    provider: FakeProvider,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A provider bug or an unreadable answer: last good, stale; no provider text logged."""
    caplog.set_level(logging.DEBUG)
    freezer.move_to(START)
    entry = provider_entry()
    await setup(hass, entry)
    assert state(hass, entry, "provider").attributes["stale"] is False

    provider.answers[PROVIDER_ENTRY_A] = ValueError("bad house at Example street 1")
    await tick(hass, freezer, timedelta(minutes=5, seconds=1))
    attrs = state(hass, entry, "provider").attributes
    assert (attrs["stale"], attrs["error"]) == (True, "provider_error")

    provider.answers[PROVIDER_ENTRY_A] = response(config_entry_id=PROVIDER_ENTRY_A)
    monkeypatch.setattr(
        "custom_components.power_outage_forecast.providers.dtek_krem.build_snapshot",
        Mock(side_effect=KeyError("Example street")),
    )
    await tick(hass, freezer, timedelta(minutes=5, seconds=1))
    attrs = state(hass, entry, "provider").attributes
    assert (attrs["stale"], attrs["error"]) == (True, "provider_invalid_response")
    assert attrs["days"][0]["source"] == "daily"
    assert state(hass, entry, "next_start").attributes["source"] == "history"
    assert not any(part in caplog.text for part in ADDRESS_TEXT)


async def test_provider_groups_unexpected_errors(
    hass: HomeAssistant, provider: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider.answers[PROVIDER_ENTRY_A] = ValueError("Example street")
    assert await async_provider_groups(hass, PROVIDER_ENTRY_A) == ([], "provider_unavailable")
    provider.answers[PROVIDER_ENTRY_A] = response(config_entry_id=PROVIDER_ENTRY_A)
    monkeypatch.setattr(
        "custom_components.power_outage_forecast.providers.dtek_krem._group_schedules",
        Mock(side_effect=TypeError("Example street")),
    )
    assert await async_provider_groups(hass, PROVIDER_ENTRY_A) == ([], "provider_invalid_response")
