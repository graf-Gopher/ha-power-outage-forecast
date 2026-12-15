"""Pure engine tests (F02, F03)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.power_outage_forecast.forecast import (
    WARNING_NO_HISTORY,
    WARNING_SHORT_HISTORY,
    age_weight,
    build_matrix,
    classify,
    current_category,
    merge_ranges,
    next_high_interval,
    project_week,
    slot_intervals,
)
from custom_components.power_outage_forecast.models import (
    Category,
    ForecastMatrix,
    GridState,
    SlotRange,
    Transition,
)

from .reference import load_events, reference_matrix

KYIV = ZoneInfo("Europe/Kyiv")
G, O, U = GridState.GRID, GridState.OUTAGE, GridState.UNKNOWN


def local(*args: int) -> datetime:
    return datetime(*args, tzinfo=KYIV)  # type: ignore[misc]


def tr(at: datetime, state: GridState) -> Transition:
    return Transition(at.astimezone(UTC), state)


def matrix(transitions: list[Transition], now: datetime, days: int = 42) -> ForecastMatrix:
    return build_matrix(
        transitions, now=now, tz_name="Europe/Kyiv", window_days=days, source_entity_id="x.y"
    )


def test_csv_fixture_matches_independent_reference_for_all_336_cells() -> None:
    events = load_events()
    now = datetime(2027, 12, 14, 12, 0, tzinfo=UTC)
    transitions = [Transition(at, {"on": G, "off": O}.get(state, U)) for at, state in events]
    result = matrix(transitions, now)
    expected = reference_matrix(events, now)
    cells = 0
    for weekday in range(7):
        for index in range(48):
            cell = result.cell(weekday, index)
            ref = expected[weekday][index]
            assert (weekday, index, cell.samples) == (weekday, index, ref["samples"])
            assert cell.outage_samples == ref["outage_samples"]
            assert cell.weight_sum == ref["weight_sum"]
            assert cell.category.value == ref["category"]
            if ref["frequency_pct"] is None:
                assert cell.frequency_pct is None
            else:
                assert cell.frequency_pct == pytest.approx(ref["frequency_pct"])
            cells += 1
    assert cells == 336
    # Fixture holds ~10 days: the actual depth is reported, not 42 days.
    assert WARNING_SHORT_HISTORY in result.coverage.warnings
    assert result.coverage.days_with_data <= 11
    assert any(c.category is Category.HIGH for row in result.slots for c in row) or any(
        c.category is Category.VARIABLE for row in result.slots for c in row
    )


def test_no_history_is_unknown_everywhere() -> None:
    result = matrix([], datetime(2027, 1, 10, 12, tzinfo=UTC))
    assert WARNING_NO_HISTORY in result.coverage.warnings
    assert all(
        c.category is Category.UNKNOWN and c.frequency_pct is None for r in result.slots for c in r
    )


@pytest.mark.parametrize(("known_seconds", "counted"), [(27 * 60 - 1, False), (27 * 60, True)])
def test_known_threshold_27_minutes(known_seconds: int, counted: bool) -> None:
    start = local(2027, 3, 1, 10, 0)  # Monday
    transitions = [
        tr(start, U),
        tr(start + timedelta(seconds=1800 - known_seconds), G),
        tr(start + timedelta(minutes=30), U),
    ]
    result = matrix(transitions, local(2027, 3, 1, 12, 0), days=1)
    assert result.cell(0, 20).samples == (1 if counted else 0)


@pytest.mark.parametrize(("outage_seconds", "y"), [(15 * 60 - 1, 0), (15 * 60, 1)])
def test_outage_threshold_15_minutes(outage_seconds: int, y: int) -> None:
    start = local(2027, 3, 1, 10, 0)
    transitions = [tr(start, O), tr(start + timedelta(seconds=outage_seconds), G)]
    result = matrix(transitions, local(2027, 3, 1, 12, 0), days=1)
    cell = result.cell(0, 20)
    assert cell.samples == 1
    assert cell.outage_samples == y


def test_unknown_gap_is_neither_outage_nor_grid() -> None:
    start = local(2027, 3, 1, 10, 0)
    transitions = [
        tr(start, O),
        tr(start + timedelta(minutes=10), U),
        tr(start + timedelta(hours=2), G),
    ]
    result = matrix(transitions, local(2027, 3, 1, 13, 0), days=1)
    assert result.cell(0, 20).samples == 0  # only 10 known minutes
    assert result.cell(0, 21).samples == 0
    assert result.cell(0, 24).samples == 1 and result.cell(0, 24).outage_samples == 0


def test_repeated_states_do_not_double_duration() -> None:
    start = local(2027, 3, 1, 10, 0)
    transitions = [
        tr(start, G),
        tr(start + timedelta(minutes=5), G),
        tr(start + timedelta(minutes=10), O),
    ]
    result = matrix(transitions, local(2027, 3, 1, 10, 30), days=1)
    cell = result.cell(0, 20)
    assert cell.known_seconds == 1800
    assert cell.outage_samples == 1


def test_boundary_state_before_window_and_incomplete_slot() -> None:
    now = local(2027, 3, 1, 10, 45)
    transitions = [tr(local(2027, 2, 20, 0, 0), O)]  # before the 1-day window
    result = matrix(transitions, now, days=1)
    assert result.cell(0, 0).outage_samples == 1  # boundary state carried in
    assert result.cell(0, 20).samples == 1  # 10:00-10:30 completed
    assert result.cell(0, 21).samples == 0  # 10:30-11:00 still running
    assert result.history_end == datetime(2027, 3, 1, 8, 30, tzinfo=UTC)


def test_truncated_history_without_start_state_is_unknown_before_first_event() -> None:
    now = local(2027, 3, 1, 12, 0)
    transitions = [tr(local(2027, 3, 1, 10, 0), O)]
    result = matrix(transitions, now, days=1)
    assert all(result.cell(0, i).samples == 0 for i in range(20))
    assert result.cell(0, 20).outage_samples == 1


def test_cross_midnight_outage_splits_into_both_days_and_ranges_stop_at_24() -> None:
    transitions = [tr(local(2027, 3, 1, 23, 0), O), tr(local(2027, 3, 2, 1, 0), G)]
    result = matrix(transitions, local(2027, 3, 2, 6, 0), days=2)
    assert result.cell(0, 46).outage_samples == 1 and result.cell(0, 47).outage_samples == 1
    assert result.cell(1, 0).outage_samples == 1 and result.cell(1, 1).outage_samples == 1
    ranges = merge_ranges([c.category for c in result.slots[0]])
    assert ranges[-1].end == 48 and ranges[-1].label.endswith("24:00")


def test_weights_three_bands_for_42_days() -> None:
    assert [age_weight(a, 42) for a in (0, 13, 14, 27, 28, 41)] == [3, 3, 2, 2, 1, 1]
    assert [age_weight(a, 10) for a in (0, 3, 4, 7, 8, 9)] == [3, 3, 2, 2, 1, 1]
    assert [age_weight(a, 1) for a in (0,)] == [3]


def test_weighted_frequency_uses_ages() -> None:
    now = local(2027, 3, 29, 12, 0)  # Monday
    transitions: list[Transition] = []
    # Mondays 10:00-10:30: outage 0 and 28 days ago (weights 3 and 1), grid 14 days ago (weight 2).
    for days_ago, state in ((0, O), (14, G), (28, O)):
        day = local(2027, 3, 29, 10, 0) - timedelta(days=days_ago)
        transitions += [tr(day, state), tr(day + timedelta(minutes=30), U)]
    result = matrix(transitions, now)
    cell = result.cell(0, 20)
    assert (cell.samples, cell.outage_samples, cell.weight_sum) == (3, 2, 6)
    assert cell.frequency_pct == pytest.approx(100 * 4 / 6)
    assert cell.category is Category.VARIABLE


@pytest.mark.parametrize(
    ("n", "hits", "freq", "expected"),
    [
        (3, 3, 80.0, Category.HIGH),
        (3, 2, 79.9999, Category.VARIABLE),
        (3, 1, 20.0, Category.VARIABLE),
        (3, 1, 19.9999, Category.LOW),
        (2, 1, 50.0, Category.VARIABLE),
        (2, 0, 0.0, Category.UNKNOWN),
        (0, 0, None, Category.UNKNOWN),
        (3, 0, 0.0, Category.LOW),
    ],
)
def test_classification_boundaries_unrounded(
    n: int, hits: int, freq: float | None, expected: Category
) -> None:
    assert classify(n, hits, freq, 3) is expected


def test_dst_spring_forward_skipped_slot_is_unknown() -> None:
    # 2027-03-28 (Sunday): Kyiv 03:00 -> 04:00, local 03:00-04:00 does not exist.
    transitions = [tr(local(2027, 3, 27, 0, 0), O)]
    result = matrix(transitions, local(2027, 3, 28, 12, 0), days=1)
    sunday = result.slots[6]
    assert sunday[6].samples == 0 and sunday[7].samples == 0
    assert sunday[5].samples == 1 and sunday[8].samples == 1


def test_dst_fall_back_repeated_slot_is_one_observation() -> None:
    # 2027-10-31 (Sunday): Kyiv 04:00 -> 03:00, local 03:00-04:00 happens twice.
    first = datetime(2027, 10, 31, 0, 0, tzinfo=UTC)  # 03:00 EEST
    transitions = [
        Transition(datetime(2027, 10, 30, 21, 0, tzinfo=UTC), G),
        Transition(first, O),
        # Outage during the first 03:00-03:30 only (30 of 60 real minutes): y = 1 (>= 50 %).
        Transition(first + timedelta(minutes=30), G),
    ]
    result = matrix(transitions, local(2027, 10, 31, 12, 0), days=1)
    cell = result.slots[6][6]
    assert cell.samples == 1
    assert cell.known_seconds == 3600
    assert cell.outage_samples == 1


def test_year_transition_groups_by_local_weekday() -> None:
    transitions = [tr(local(2027, 12, 31, 22, 0), O), tr(local(2028, 1, 1, 2, 0), G)]
    result = matrix(transitions, local(2028, 1, 1, 12, 0), days=2)
    assert result.cell(4, 44).outage_samples == 1  # Friday 31 Dec 22:00
    assert result.cell(5, 3).outage_samples == 1  # Saturday 1 Jan 01:30


def test_projection_next_interval_and_serialisation_roundtrip() -> None:
    now = local(2027, 3, 29, 9, 0)  # Monday
    transitions: list[Transition] = []
    for weeks in range(1, 4):
        day = local(2027, 3, 29, 10, 0) - timedelta(weeks=weeks)
        transitions += [
            tr(day - timedelta(hours=1), G),
            tr(day, O),
            tr(day + timedelta(hours=1), G),
        ]
    result = matrix(transitions, now)
    projection = project_week(result, now)
    assert len(projection) == 7 and projection[0].date.isoformat() == "2027-03-29"
    assert SlotRange(20, 22, Category.HIGH) in projection[0].ranges
    interval = next_high_interval(result, now)
    assert interval is not None
    assert (interval.start, interval.end) == (local(2027, 3, 29, 10, 0), local(2027, 3, 29, 11, 0))
    assert current_category(result, local(2027, 3, 29, 10, 15)) is Category.HIGH
    assert ForecastMatrix.from_dict(result.as_dict()) == result


def test_from_dict_rejects_other_schema() -> None:
    data = matrix([], local(2027, 3, 1, 12, 0)).as_dict()
    data["schema_version"] = 99
    with pytest.raises(ValueError, match="schema"):
        ForecastMatrix.from_dict(data)


def test_invalid_window_rejected() -> None:
    with pytest.raises(ValueError, match="window_days"):
        matrix([], local(2027, 3, 1, 12, 0), days=0)


def test_quarter_hour_offset_timezone_aligns_to_local_slots() -> None:
    result = build_matrix(
        [Transition(datetime(2027, 1, 1, tzinfo=UTC), G)],
        now=datetime(2027, 1, 2, 12, tzinfo=UTC),
        tz_name="Asia/Kathmandu",
        window_days=1,
        source_entity_id="x.y",
    )
    # Chunks start at local midnight, so a constant +05:45 offset still maps to whole slots.
    assert "timezone_offset_not_half_hour" not in result.coverage.warnings
    assert result.cell(5, 0).samples == 1  # Saturday 2027-01-02 00:00 local


def _matrix_with_high(cells: dict[int, list[int]]) -> ForecastMatrix:
    """Empty Kyiv matrix with High at the given weekday -> slot indexes."""
    data = matrix([], local(2027, 3, 1, 12, 0), days=1).as_dict()
    for weekday, indexes in cells.items():
        for index in indexes:
            data["slots"][weekday][index].update(
                category="high", samples=3, outage_samples=3, frequency_pct=100.0
            )
    return ForecastMatrix.from_dict(data)


def test_quarter_hour_zone_uses_completed_local_slot() -> None:
    # Kathmandu 10:31 local = 04:46 UTC. The 10:00-10:30 local slot is complete;
    # flooring in UTC (04:30 = 10:15 local) would drop it.
    now = datetime(2027, 1, 2, 4, 46, tzinfo=UTC)
    result = build_matrix(
        [Transition(datetime(2027, 1, 1, tzinfo=UTC), O)],
        now=now,
        tz_name="Asia/Kathmandu",
        window_days=1,
        source_entity_id="x.y",
    )
    assert result.cell(5, 20).samples == 1
    assert result.cell(5, 21).samples == 0
    assert result.history_end == datetime(2027, 1, 2, 4, 45, tzinfo=UTC)


def test_next_interval_spring_forward_starts_at_first_real_instant() -> None:
    # Sunday 2027-03-28: local 03:00-04:00 does not exist. High 03:00-04:30.
    result = _matrix_with_high({6: [6, 7, 8]})
    interval = next_high_interval(result, local(2027, 3, 28, 0, 0))
    assert interval is not None
    assert interval.start == datetime(2027, 3, 28, 1, 0, tzinfo=UTC)  # 04:00 EEST
    assert interval.end == datetime(2027, 3, 28, 1, 30, tzinfo=UTC)
    assert interval.end > interval.start


def test_next_interval_fall_back_covers_both_occurrences() -> None:
    # Sunday 2027-10-31: local 03:00-04:00 happens twice (00:00-02:00 UTC).
    result = _matrix_with_high({6: [6, 7]})
    interval = next_high_interval(result, local(2027, 10, 31, 0, 0))
    assert interval is not None
    assert interval.start == datetime(2027, 10, 31, 0, 0, tzinfo=UTC)
    assert interval.end == datetime(2027, 10, 31, 2, 0, tzinfo=UTC)


def test_slot_intervals_empty_for_only_skipped_slots() -> None:
    assert slot_intervals(date(2027, 3, 28), 6, 8, KYIV) == []


def test_fall_back_partial_repeated_hour_gives_separate_intervals() -> None:
    # High only 03:00-03:30 on 2027-10-31: two real occurrences with the
    # non-High 03:30-04:00 (first occurrence) between them.
    assert slot_intervals(date(2027, 10, 31), 6, 7, KYIV) == [
        (datetime(2027, 10, 31, 0, 0, tzinfo=UTC), datetime(2027, 10, 31, 0, 30, tzinfo=UTC)),
        (datetime(2027, 10, 31, 1, 0, tzinfo=UTC), datetime(2027, 10, 31, 1, 30, tzinfo=UTC)),
    ]
    result = _matrix_with_high({6: [6]})
    first = next_high_interval(result, local(2027, 10, 31, 0, 0))
    assert first is not None
    assert (first.start, first.end) == (
        datetime(2027, 10, 31, 0, 0, tzinfo=UTC),
        datetime(2027, 10, 31, 0, 30, tzinfo=UTC),
    )
    second = next_high_interval(result, datetime(2027, 10, 31, 0, 45, tzinfo=UTC))
    assert second is not None
    assert second.start == datetime(2027, 10, 31, 1, 0, tzinfo=UTC)
