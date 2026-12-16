"""Report scheduling: window, retries, dedupe and DST (pure functions)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest

from custom_components.power_outage_forecast.reporting import (
    MAX_ATTEMPTS,
    ReportState,
    local_instant,
    next_attempt,
    parse_report_time,
    webhook_key,
    window,
)

from .conftest import KYIV

SEND = time(7, 5)


def kyiv(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=KYIV).astimezone(UTC)


DAY = date(2027, 3, 29)
KEY = webhook_key("https://discord.com/api/webhooks/1/test_token_value_k")


def test_before_window_waits_for_report_time() -> None:
    assert next_attempt(kyiv(2027, 3, 29, 6), KYIV, SEND, ReportState(), KEY) == kyiv(
        2027, 3, 29, 7, 5
    )


def test_inside_window_sends_now() -> None:
    now = kyiv(2027, 3, 29, 9)
    assert next_attempt(now, KYIV, SEND, ReportState(), KEY) == now


def test_sent_today_waits_for_tomorrow() -> None:
    state = ReportState(sent_date=DAY)
    assert next_attempt(kyiv(2027, 3, 29, 9), KYIV, SEND, state, KEY) == kyiv(2027, 3, 30, 7, 5)


def test_after_cutoff_never_sends_today_or_previous_days() -> None:
    state = ReportState(sent_date=date(2027, 3, 27))
    assert next_attempt(kyiv(2027, 3, 29, 12), KYIV, SEND, state, KEY) == kyiv(2027, 3, 30, 7, 5)


def test_retry_waits_for_not_before() -> None:
    later = kyiv(2027, 3, 29, 9, 30)
    state = ReportState(attempt_date=DAY, attempts=1, not_before=later)
    assert next_attempt(kyiv(2027, 3, 29, 9, 15), KYIV, SEND, state, KEY) == later


def test_retry_after_cutoff_moves_to_tomorrow() -> None:
    state = ReportState(attempt_date=DAY, attempts=1, not_before=kyiv(2027, 3, 29, 12, 10))
    assert next_attempt(kyiv(2027, 3, 29, 11, 55), KYIV, SEND, state, KEY) == kyiv(
        2027, 3, 30, 7, 5
    )


def test_old_not_before_is_ignored_on_a_new_day() -> None:
    state = ReportState(attempt_date=date(2027, 3, 28), attempts=3, not_before=kyiv(2027, 3, 30, 1))
    now = kyiv(2027, 3, 29, 8)
    assert next_attempt(now, KYIV, SEND, state, KEY) == now


def test_attempt_limit_and_permanent_block() -> None:
    now = kyiv(2027, 3, 29, 9)
    tomorrow = kyiv(2027, 3, 30, 7, 5)
    spent = ReportState(attempt_date=DAY, attempts=MAX_ATTEMPTS)
    assert next_attempt(now, KYIV, SEND, spent, KEY) == tomorrow
    assert (
        next_attempt(now, KYIV, SEND, ReportState(blocked_date=DAY, blocked_key=KEY), KEY)
        == tomorrow
    )
    # A new webhook lifts the block.
    blocked = ReportState(blocked_date=DAY, blocked_key="old")
    assert next_attempt(now, KYIV, SEND, blocked, KEY) == now


def test_afternoon_report_time_gets_one_attempt_without_retries() -> None:
    start, end = window(DAY, time(20, 0), KYIV)
    assert (start, end) == (kyiv(2027, 3, 29, 20), kyiv(2027, 3, 29, 20, 15))
    assert next_attempt(kyiv(2027, 3, 29, 20, 5), KYIV, time(20, 0), ReportState(), KEY) == kyiv(
        2027, 3, 29, 20, 5
    )
    retry = ReportState(attempt_date=DAY, attempts=1, not_before=kyiv(2027, 3, 29, 20, 15))
    assert next_attempt(kyiv(2027, 3, 29, 20, 1), KYIV, time(20, 0), retry, KEY) == kyiv(
        2027, 3, 30, 20, 0
    )


def test_rate_limit_carries_over_to_the_next_day() -> None:
    limited = ReportState(attempt_date=DAY, attempts=1, rate_limited_until=kyiv(2027, 3, 30, 9, 30))
    assert next_attempt(kyiv(2027, 3, 29, 11), KYIV, SEND, limited, KEY) == kyiv(2027, 3, 30, 9, 30)
    # A limit past the next day's window moves the report a further day.
    longer = ReportState(rate_limited_until=kyiv(2027, 3, 30, 12, 30))
    assert next_attempt(kyiv(2027, 3, 29, 13), KYIV, SEND, longer, KEY) == kyiv(2027, 3, 31, 7, 5)


def test_nothing_due_for_days_falls_back_to_a_later_report_time() -> None:
    state = ReportState(rate_limited_until=kyiv(2027, 4, 5, 9))
    assert next_attempt(kyiv(2027, 3, 29, 13), KYIV, SEND, state, KEY) == kyiv(2027, 4, 1, 7, 5)


def _walk(first: datetime, report_time: time, days: int) -> list[datetime]:
    """Send every scheduled report for ``days`` days, as the scheduler would."""
    state = ReportState()
    now = first
    sent: list[datetime] = []
    for _ in range(days):
        when = next_attempt(now, KYIV, report_time, state, KEY)
        sent.append(when)
        state.sent_date = when.astimezone(KYIV).date()
        now = when + timedelta(minutes=1)
        # A second look right after sending must not schedule the same date again.
        assert next_attempt(now, KYIV, report_time, state, KEY).astimezone(KYIV).date() > (
            state.sent_date
        )
    return sent


@pytest.mark.parametrize(
    ("first", "report_time"),
    [
        (kyiv(2027, 3, 26, 0), SEND),  # spring forward 2027-03-28 03:00 -> 04:00
        (kyiv(2027, 3, 26, 0), time(3, 30)),  # 03:30 does not exist on 2027-03-28
        (kyiv(2027, 10, 29, 0), SEND),  # fall back 2027-10-31 04:00 -> 03:00
        (kyiv(2027, 10, 29, 0), time(3, 30)),  # 03:30 happens twice on 2027-10-31
    ],
)
def test_dst_one_report_per_local_date(first: datetime, report_time: time) -> None:
    sent = _walk(first, report_time, 5)
    dates = [s.astimezone(KYIV).date() for s in sent]
    assert dates == [dates[0] + timedelta(days=i) for i in range(5)]
    assert all(s.astimezone(KYIV).time() >= time(3, 30) for s in sent)


def test_dst_local_time_is_kept() -> None:
    assert local_instant(date(2027, 3, 27), SEND, KYIV) == datetime(2027, 3, 27, 5, 5, tzinfo=UTC)
    assert local_instant(date(2027, 3, 28), SEND, KYIV) == datetime(2027, 3, 28, 4, 5, tzinfo=UTC)
    # A skipped local time moves forward instead of to the previous day.
    skipped = local_instant(date(2027, 3, 28), time(3, 30), KYIV)
    assert skipped.astimezone(KYIV).date() == date(2027, 3, 28)


def test_state_round_trip_and_malformed_store() -> None:
    state = ReportState(DAY, DAY, 3, kyiv(2027, 3, 29, 9), kyiv(2027, 3, 29, 10), DAY, "abc")
    assert ReportState.from_store(state.as_store()) == state
    assert ReportState.from_store(None) == ReportState()
    assert ReportState.from_store({"sent_date": "not a date"}) == ReportState()
    assert ReportState.from_store({"attempts": "x"}) == ReportState()
    assert state.attempts_on(date(2027, 3, 30)) == 0


@pytest.mark.parametrize(
    ("value", "expected"),
    [("06:30:00", time(6, 30)), ("06:30", time(6, 30)), (None, SEND), ("bad", SEND)],
)
def test_parse_report_time(value: str | None, expected: time) -> None:
    assert parse_report_time(value) == expected
