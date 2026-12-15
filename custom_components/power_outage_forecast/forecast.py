"""Pure, deterministic forecast engine (no Home Assistant imports).

Algorithm (see docs/core.md):

* The state source is turned into UTC intervals of ``grid``/``outage``/``unknown``.
  Time before the first known state, and after ``cutoff``, is unknown.
* Time is walked in 30-minute UTC chunks. Each chunk maps to a local date and a
  local slot index. A local slot skipped by a DST change never appears and stays
  unknown; a local slot repeated by a DST change appears twice and both real
  occurrences are aggregated into one observation for that date, with the
  thresholds scaled to the real duration (60 minutes instead of 30).
* An observation counts when known time >= 27/30 of its real duration; it is an
  outage (y=1) when outage time >= 15/30 of its real duration.
* Observations are weighted by age in local days (today = age 0): the window is
  split into three bands of ``ceil(days / 3)`` days with weights 3, 2 and 1.
* frequency = 100 * sum(w * y) / sum(w), null when there is no weight.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .models import (
    DAYS_PER_WEEK,
    SLOT_SECONDS,
    SLOTS_PER_DAY,
    Category,
    Coverage,
    DayProjection,
    ForecastMatrix,
    GridState,
    NextInterval,
    SlotRange,
    SlotStats,
    Transition,
)

KNOWN_THRESHOLD_SECONDS = 27 * 60
OUTAGE_THRESHOLD_SECONDS = 15 * 60
HIGH_THRESHOLD_PCT = 80.0
LOW_THRESHOLD_PCT = 20.0
DEFAULT_MIN_SAMPLES = 3
CHUNK = timedelta(seconds=SLOT_SECONDS)

WARNING_NO_HISTORY = "no_history"
WARNING_SHORT_HISTORY = "history_shorter_than_window"
WARNING_UNALIGNED_TZ = "timezone_offset_not_half_hour"


def floor_to_slot(moment: datetime, tz: ZoneInfo) -> datetime:
    """Floor to the start of the current local half-hour, returned in UTC.

    Flooring in local time keeps quarter-hour offset zones (for example +05:45)
    aligned with their local slots.
    """
    local = moment.astimezone(tz)
    floored = local.replace(minute=(local.minute // 30) * 30, second=0, microsecond=0)
    return floored.astimezone(UTC)


def window_start(now: datetime, tz: ZoneInfo, days: int) -> datetime:
    """Local midnight ``days - 1`` days before today, as an aware UTC datetime."""
    today = now.astimezone(tz).date()
    first = today - timedelta(days=days - 1)
    return datetime.combine(first, time(0), tzinfo=tz).astimezone(UTC)


def age_weight(age_days: int, window_days: int) -> int:
    """Weight 3/2/1 for the newest/middle/oldest third of the window."""
    band = math.ceil(window_days / 3)
    if age_days < band:
        return 3
    if age_days < 2 * band:
        return 2
    return 1


def classify(samples: int, outage_samples: int, freq: float | None, min_samples: int) -> Category:
    """Return the category of a cell using unrounded frequency."""
    if samples == 0 or freq is None:
        return Category.UNKNOWN
    if samples < min_samples:
        return Category.VARIABLE if outage_samples > 0 else Category.UNKNOWN
    if freq >= HIGH_THRESHOLD_PCT:
        return Category.HIGH
    if freq >= LOW_THRESHOLD_PCT:
        return Category.VARIABLE
    return Category.LOW


@dataclass(slots=True)
class _Accumulator:
    known: float = 0.0
    outage: float = 0.0
    duration: float = 0.0


@dataclass(slots=True)
class _Cell:
    samples: int = 0
    outage_samples: int = 0
    weight_sum: float = 0.0
    weighted_outage: float = 0.0
    known_seconds: float = 0.0


def _normalise(
    transitions: Iterable[Transition], start: datetime, end: datetime
) -> tuple[list[datetime], list[GridState]]:
    """Sort, de-duplicate and clip transitions to [start, end).

    The latest transition at or before ``start`` gives the boundary state.
    Repeated identical states are merged so their duration is never doubled.
    """
    ordered = sorted(transitions, key=lambda t: t.at)
    times: list[datetime] = [start]
    states: list[GridState] = [GridState.UNKNOWN]
    for item in ordered:
        at = item.at.astimezone(UTC)
        if at >= end:
            break
        if at <= start:
            states[0] = item.state
            continue
        if item.state == states[-1]:
            continue
        times.append(at)
        states.append(item.state)
    return times, states


def _overlap(
    times: Sequence[datetime],
    states: Sequence[GridState],
    end: datetime,
    lo: datetime,
    hi: datetime,
) -> tuple[float, float]:
    """Return (known_seconds, outage_seconds) inside [lo, hi)."""
    known = 0.0
    outage = 0.0
    idx = max(bisect_right(times, lo) - 1, 0)
    while idx < len(times):
        seg_start = times[idx]
        if seg_start >= hi:
            break
        seg_end = times[idx + 1] if idx + 1 < len(times) else end
        a = max(seg_start, lo)
        b = min(seg_end, hi)
        if b > a:
            seconds = (b - a).total_seconds()
            if states[idx] is not GridState.UNKNOWN:
                known += seconds
            if states[idx] is GridState.OUTAGE:
                outage += seconds
        idx += 1
    return known, outage


def build_matrix(
    transitions: Iterable[Transition],
    *,
    now: datetime,
    tz_name: str,
    window_days: int,
    source_entity_id: str,
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> ForecastMatrix:
    """Build the 7 x 48 weighted matrix from completed half-hours only."""
    if window_days < 1:
        raise ValueError("window_days must be >= 1")
    tz = ZoneInfo(tz_name)
    start = window_start(now, tz, window_days)
    cutoff = floor_to_slot(now, tz)
    today = now.astimezone(tz).date()
    times, states = _normalise(transitions, start, cutoff)

    observations: dict[tuple[date, int], _Accumulator] = {}
    warnings: list[str] = []
    chunk = start
    while chunk + CHUNK <= cutoff:
        local = chunk.astimezone(tz)
        if local.minute not in (0, 30) or local.second:
            if WARNING_UNALIGNED_TZ not in warnings:
                warnings.append(WARNING_UNALIGNED_TZ)
            chunk += CHUNK
            continue
        key = (local.date(), local.hour * 2 + local.minute // 30)
        known, outage = _overlap(times, states, cutoff, chunk, chunk + CHUNK)
        acc = observations.setdefault(key, _Accumulator())
        acc.known += known
        acc.outage += outage
        acc.duration += SLOT_SECONDS
        chunk += CHUNK

    cells = [[_Cell() for _ in range(SLOTS_PER_DAY)] for _ in range(DAYS_PER_WEEK)]
    days_with_data: set[date] = set()
    observed = 0
    for (local_date, index), acc in observations.items():
        scale = acc.duration / SLOT_SECONDS
        if acc.known < KNOWN_THRESHOLD_SECONDS * scale:
            continue
        y = 1 if acc.outage >= OUTAGE_THRESHOLD_SECONDS * scale else 0
        weight = age_weight((today - local_date).days, window_days)
        cell = cells[local_date.weekday()][index]
        cell.samples += 1
        cell.outage_samples += y
        cell.weight_sum += weight
        cell.weighted_outage += weight * y
        cell.known_seconds += acc.known
        days_with_data.add(local_date)
        observed += 1

    slots = tuple(
        tuple(
            _to_stats(weekday, index, cells[weekday][index], min_samples)
            for index in range(SLOTS_PER_DAY)
        )
        for weekday in range(DAYS_PER_WEEK)
    )

    first_known = _first_known(times, states)
    if first_known is None:
        warnings.append(WARNING_NO_HISTORY)
    elif first_known > start + timedelta(days=1):
        warnings.append(WARNING_SHORT_HISTORY)

    return ForecastMatrix(
        generated_at=now.astimezone(UTC),
        timezone=tz_name,
        source_entity_id=source_entity_id,
        history_start=start,
        history_end=cutoff,
        coverage=Coverage(
            window_days=window_days,
            first_known=first_known,
            days_with_data=len(days_with_data),
            observed_slots=observed,
            warnings=tuple(warnings),
        ),
        min_samples=min_samples,
        slots=slots,
    )


def _first_known(times: Sequence[datetime], states: Sequence[GridState]) -> datetime | None:
    for at, state in zip(times, states, strict=True):
        if state is not GridState.UNKNOWN:
            return at
    return None


def _to_stats(weekday: int, index: int, cell: _Cell, min_samples: int) -> SlotStats:
    freq = 100.0 * cell.weighted_outage / cell.weight_sum if cell.weight_sum else None
    return SlotStats(
        weekday=weekday,
        index=index,
        frequency_pct=freq,
        samples=cell.samples,
        outage_samples=cell.outage_samples,
        weight_sum=cell.weight_sum,
        known_seconds=cell.known_seconds,
        category=classify(cell.samples, cell.outage_samples, freq, min_samples),
    )


def merge_ranges(categories: Sequence[Category]) -> tuple[SlotRange, ...]:
    """Merge adjacent slots of the same category within one day."""
    ranges: list[SlotRange] = []
    start = 0
    for index in range(1, len(categories) + 1):
        if index == len(categories) or categories[index] != categories[start]:
            ranges.append(SlotRange(start, index, categories[start]))
            start = index
    return tuple(ranges)


def day_categories(matrix: ForecastMatrix, weekday: int) -> tuple[Category, ...]:
    """Categories of one weekday row."""
    return tuple(cell.category for cell in matrix.slots[weekday])


def project_week(matrix: ForecastMatrix, now: datetime, days: int = 7) -> tuple[DayProjection, ...]:
    """Project the weekday pattern onto the next ``days`` local dates from today."""
    tz = ZoneInfo(matrix.timezone)
    today = now.astimezone(tz).date()
    result: list[DayProjection] = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        cats = day_categories(matrix, day.weekday())
        result.append(DayProjection(day, day.weekday(), cats, merge_ranges(cats)))
    return tuple(result)


def slot_intervals(
    day: date, start: int, end: int, tz: ZoneInfo
) -> list[tuple[datetime, datetime]]:
    """Real UTC intervals covering slot indexes [start, end) on ``day``, in order.

    Walks the day's real half-hours: a slot skipped by DST is left out, and a
    repeated slot appears in each occurrence. When the range covers only part of
    a repeated hour, the occurrences come back as separate intervals so time that
    is not in the range is never included. UTC is used because an ambiguous local
    time compares unequal across zones (PEP 495).
    """
    chunk = datetime.combine(day, time(0), tzinfo=tz).astimezone(UTC)
    day_end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=tz).astimezone(UTC)
    intervals: list[tuple[datetime, datetime]] = []
    while chunk < day_end:
        local = chunk.astimezone(tz)
        index = local.hour * 2 + local.minute // 30
        if local.date() == day and start <= index < end:
            if intervals and intervals[-1][1] == chunk:
                intervals[-1] = (intervals[-1][0], chunk + CHUNK)
            else:
                intervals.append((chunk, chunk + CHUNK))
        chunk += CHUNK
    return intervals


def current_category(matrix: ForecastMatrix, now: datetime) -> Category:
    """Category of the slot that contains ``now``."""
    local = now.astimezone(ZoneInfo(matrix.timezone))
    return matrix.cell(local.weekday(), local.hour * 2 + local.minute // 30).category


def next_high_interval(matrix: ForecastMatrix, now: datetime) -> NextInterval | None:
    """The first historical High range that has not ended yet (may be ongoing)."""
    tz = ZoneInfo(matrix.timezone)
    projection = project_week(matrix, now, days=8)
    for day in projection:
        for rng in day.ranges:
            if rng.category is not Category.HIGH:
                continue
            for lo, hi in slot_intervals(day.date, rng.start, rng.end, tz):
                if hi > now:
                    return NextInterval(start=lo, end=hi, source="history", confidence="high")
    return None


def day_minutes(projection: DayProjection) -> dict[str, int]:
    """Minutes per category for one projected day."""
    totals = {c.value: 0 for c in Category}
    for category in projection.categories:
        totals[category.value] += 30
    return totals
