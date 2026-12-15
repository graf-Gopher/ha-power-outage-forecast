"""Normalisation of synthetic ``get_schedule`` items, without Home Assistant."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from custom_components.power_outage_forecast.providers.base import (
    ProviderOrigin,
    ProviderSnapshot,
    ScheduleSource,
    SlotStatus,
)
from custom_components.power_outage_forecast.providers.dtek_krem import (
    ProviderError,
    build_snapshot,
)
from custom_components.power_outage_forecast.sensor import next_provider_interval

from .test_provider_support import ADDRESS_TEXT, PROVIDER_ENTRY_A, item, slots

# Monday 2027-03-29 09:00 Kyiv; the fixture's last_success is 08:55 Kyiv.
NOW = datetime(2027, 3, 29, 6, 0, tzinfo=UTC)
STALE_AFTER = timedelta(minutes=30)


def _snapshot(
    group: str | None = "GPV3.1", now: datetime = NOW, **changes: Any
) -> ProviderSnapshot:
    return build_snapshot(
        item(**changes), entry_id=PROVIDER_ENTRY_A, group=group, stale_after=STALE_AFTER, now=now
    )


def _run(day_slots: tuple[SlotStatus, ...], lo: int, hi: int) -> set[SlotStatus]:
    return set(day_slots[lo:hi])


def test_provider_daily_first_then_weekly_fallback() -> None:
    snap = _snapshot()
    assert snap.group == "GPV3.1" and snap.origin is ProviderOrigin.DTEK
    assert [d.date for d in snap.days][:3] == [
        date(2027, 3, 29),
        date(2027, 3, 30),
        date(2027, 3, 31),
    ]
    assert [d.source for d in snap.days] == [ScheduleSource.DAILY] * 2 + [ScheduleSource.WEEKLY] * 5
    today = snap.days[0].slots
    assert _run(today, 24, 30) == {SlotStatus.SCHEDULED_OFF}
    assert _run(today, 36, 38) == {SlotStatus.POSSIBLE_OFF}
    assert today[0] is SlotStatus.SCHEDULED_ON
    weekly = snap.days[2].slots
    # A weekly outage is only possible, never confirmed.
    assert _run(weekly, 40, 44) == {SlotStatus.POSSIBLE_OFF}
    assert SlotStatus.SCHEDULED_OFF not in weekly
    assert not snap.stale and snap.error is None
    assert snap.publication == {
        "schedule": True,
        "daily": True,
        "weekly": True,
        "current_outage": True,
    }


def test_provider_other_group_uses_its_own_schedule() -> None:
    snap = _snapshot(group="GPV4.2")
    assert snap.group == "GPV4.2"
    assert _run(snap.days[0].slots, 2, 6) == {SlotStatus.SCHEDULED_OFF}
    assert _run(snap.days[0].slots, 24, 30) == {SlotStatus.SCHEDULED_ON}
    # GPV4.2 has no daily schedule for tomorrow: weekly plan instead.
    assert snap.days[1].source is ScheduleSource.WEEKLY


def test_provider_combined_groups_mode_never_uses_top_level_days() -> None:
    groups = item()["groups"]
    del groups["GPV3.1"]
    with pytest.raises(ProviderError) as err:
        _snapshot(groups_mode="any", groups=groups)
    assert err.value.code == "provider_group_missing"


@pytest.mark.parametrize("group", [None, "", "GPV9.9"])
def test_provider_group_is_never_guessed(group: str | None) -> None:
    with pytest.raises(ProviderError) as err:
        _snapshot(group=group)
    assert err.value.code == "provider_group_missing"


def test_provider_hidden_daily_is_unknown_not_weekly() -> None:
    snap = _snapshot(publication={"schedule": True, "daily": False, "weekly": True})
    assert [d.source for d in snap.days[:2]] == [ScheduleSource.NONE] * 2
    assert set(snap.days[0].slots) == {SlotStatus.UNKNOWN}
    assert snap.days[2].source is ScheduleSource.WEEKLY
    assert next_provider_interval(snap, NOW) is None


def test_provider_unpublished_schedule_hides_everything() -> None:
    snap = _snapshot(publication={"schedule": False, "daily": True, "weekly": True})
    assert {d.source for d in snap.days} == {ScheduleSource.NONE}
    assert {s for d in snap.days for s in d.slots} == {SlotStatus.UNKNOWN}


def test_provider_mirror_without_flags_stays_unconfirmed() -> None:
    snap = _snapshot(source="mirror", publication=None, address_outage=None)
    assert snap.origin is ProviderOrigin.MIRROR
    assert snap.publication == {
        "schedule": None,
        "daily": None,
        "weekly": None,
        "current_outage": None,
    }
    assert snap.days[0].source is ScheduleSource.DAILY
    interval = next_provider_interval(snap, NOW)
    assert interval is not None and interval.confidence == "unconfirmed"


def test_provider_unknown_origin_is_not_invented() -> None:
    assert _snapshot(source="scraper").origin is None


@pytest.mark.parametrize(
    ("changes", "now", "error"),
    [
        ({"data_status": "stale"}, NOW, None),
        ({"data_status": None}, NOW, None),
        ({"last_success": None}, NOW, None),
        ({"last_success": "2027-03-29T08:55:00"}, NOW, None),  # naive: not trusted
        ({}, NOW + timedelta(minutes=31), None),
        ({"data_status": "stale", "connection": "offline"}, NOW, "provider_offline"),
    ],
)
def test_provider_stale_from_status_or_age(
    changes: dict[str, Any], now: datetime, error: str | None
) -> None:
    snap = _snapshot(now=now, **changes)
    assert snap.stale is True
    assert snap.error == error
    assert next_provider_interval(snap, now) is None


def test_provider_external_operator_and_emergency_without_address() -> None:
    snap = _snapshot(external_operator=True)
    assert snap.external_operator is True
    outage = snap.address_outage
    assert outage is not None and outage.kind == "emergency"
    assert outage.start == datetime(2027, 3, 29, 4, 0, tzinfo=UTC)
    assert outage.end == datetime(2027, 3, 29, 10, 0, tzinfo=UTC)
    text = repr(snap)
    assert not any(part in text for part in ADDRESS_TEXT)


def test_provider_unknown_outage_kind_and_bad_times() -> None:
    snap = _snapshot(address_outage={"kind": "meteor", "start": "soon", "end": 5})
    assert snap.address_outage is not None
    assert (snap.address_outage.kind, snap.address_outage.start, snap.address_outage.end) == (
        "other",
        None,
        None,
    )


def _with_today(schedule: Any) -> dict[str, Any]:
    days = item()["groups"]["GPV3.1"]["days"]
    days["2027-03-29"]["schedule"] = schedule
    groups = item()["groups"]
    groups["GPV3.1"]["days"] = days
    return {"groups": groups}


@pytest.mark.parametrize(
    "changes",
    [
        _with_today(slots()[:47]),
        _with_today(slots() + "\n"),
        _with_today(slots() + "1"),
        _with_today("x" + slots()[1:]),
        _with_today(None),
        {"groups": {"GPV3.1": {"days": {"not-a-date": {"schedule": slots()}}, "weekly": {}}}},
        {"groups": {"GPV3.1": {"days": {"2027-03-29": "0" * 48}, "weekly": {}}}},
        {"groups": {"GPV3.1": {"days": [], "weekly": {}}}},
        {"groups": {"GPV3.1": {"days": {}, "weekly": {"8": slots()}}}},
        {"groups": {"GPV3.1": {"days": {}, "weekly": ["1" * 48]}}},
    ],
)
def test_provider_malformed_slots_are_rejected(changes: dict[str, Any]) -> None:
    with pytest.raises(ProviderError) as err:
        _snapshot(**changes)
    assert err.value.code == "provider_invalid_response"


def test_provider_missing_schedules_are_unknown() -> None:
    snap = _snapshot(groups={"GPV3.1": {"days": None, "weekly": None}})
    assert {d.source for d in snap.days} == {ScheduleSource.NONE}


def test_provider_next_interval_skips_ended_and_weekly() -> None:
    snap = _snapshot()
    first = next_provider_interval(snap, NOW)
    assert first is not None
    assert (first.start, first.end) == (
        datetime(2027, 3, 29, 9, 0, tzinfo=UTC),
        datetime(2027, 3, 29, 12, 0, tzinfo=UTC),
    )
    assert (first.source, first.confidence) == ("provider_daily", "confirmed")
    # After today's outage, tomorrow's daily outage 08:00-10:00 Kyiv.
    later = next_provider_interval(snap, datetime(2027, 3, 29, 12, 0, tzinfo=UTC))
    assert later is not None and later.start == datetime(2027, 3, 30, 5, 0, tzinfo=UTC)
    # Past every daily outage: weekly plans never count.
    assert next_provider_interval(snap, datetime(2027, 3, 30, 8, 0, tzinfo=UTC)) is None


def test_provider_rejects_odd_types_without_crashing() -> None:
    snap = _snapshot(
        address_outage={"kind": ["emergency"], "start": "2026-13-45T10:00:00+02:00", "end": None},
        last_success="0001-01-01T00:00:00+02:00",  # overflows when converted to UTC
    )
    assert snap.address_outage is not None
    assert (snap.address_outage.kind, snap.address_outage.start) == ("other", None)
    assert snap.last_success is None and snap.stale is True


def test_provider_group_keys_must_match_fully() -> None:
    groups = item()["groups"]
    groups["GPV1.1\n"] = groups["GPV4.2"]
    with pytest.raises(ProviderError):
        _snapshot(group="GPV1.1\n", groups=groups)
