"""Independent reference computation used to cross-check the engine.

It samples the state once per second instead of intersecting intervals, and
hard-codes the 42-day weight bands from the specification, so a bug in the
engine's interval arithmetic or band formula shows up as a mismatch.
"""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_grid_history.csv"


def load_events(path: Path = FIXTURE) -> list[tuple[datetime, str]]:
    """Read ``entity_id,state,last_changed`` rows (UTC)."""
    with path.open(newline="") as handle:
        return [
            (datetime.fromisoformat(row["last_changed"].replace("Z", "+00:00")), row["state"])
            for row in csv.DictReader(handle)
        ]


def _kind(state: str) -> str:
    return {"on": "grid", "off": "outage"}.get(state, "unknown")


def _weight_42(age: int) -> int:
    if 0 <= age <= 13:
        return 3
    if 14 <= age <= 27:
        return 2
    return 1


def _classify(n: int, hits: int, freq: float | None) -> str:
    if n == 0:
        return "unknown"
    if n < 3:
        return "variable" if hits else "unknown"
    if freq is not None and freq >= 80:
        return "high"
    if freq is not None and freq >= 20:
        return "variable"
    return "low"


class _Sampler:
    """Walks events once, second by second."""

    def __init__(self, events: list[tuple[datetime, str]]) -> None:
        self.events = sorted(events)
        self.pointer = 0
        self.state = "unknown"

    def state_at(self, moment: datetime) -> str:
        while self.pointer < len(self.events) and self.events[self.pointer][0] <= moment:
            self.state = _kind(self.events[self.pointer][1])
            self.pointer += 1
        return self.state

    def count_block(self, block: datetime) -> tuple[int, int]:
        known = outage = 0
        for second in range(1800):
            state = self.state_at(block + timedelta(seconds=second))
            known += state != "unknown"
            outage += state == "outage"
        return known, outage


def _observations(
    events: list[tuple[datetime, str]], start: datetime, cutoff: datetime, tz: ZoneInfo
) -> dict[tuple[date, int], list[int]]:
    sampler = _Sampler(events)
    per_obs: dict[tuple[date, int], list[int]] = {}
    block = start
    while block + timedelta(minutes=30) <= cutoff:
        local = block.astimezone(tz)
        key = (local.date(), local.hour * 2 + local.minute // 30)
        known, outage = sampler.count_block(block)
        acc = per_obs.setdefault(key, [0, 0, 0])
        acc[0] += known
        acc[1] += outage
        acc[2] += 1800
        block += timedelta(minutes=30)
    return per_obs


def reference_matrix(
    events: list[tuple[datetime, str]], now: datetime, tz_name: str = "Europe/Kyiv"
) -> list[list[dict[str, float | int | str | None]]]:
    """Return 7 x 48 dicts with samples, outage_samples, weight_sum, frequency, category."""
    tz = ZoneInfo(tz_name)
    today = now.astimezone(tz).date()
    start = datetime.combine(today - timedelta(days=41), datetime.min.time(), tz).astimezone(UTC)
    cutoff = now.replace(minute=(now.minute // 30) * 30, second=0, microsecond=0)

    sums = [[[0, 0, 0.0, 0.0] for _ in range(48)] for _ in range(7)]
    for (day, index), (known, outage, duration) in _observations(events, start, cutoff, tz).items():
        if known < 1620 * duration / 1800:
            continue
        y = 1 if outage >= 900 * duration / 1800 else 0
        weight = _weight_42((today - day).days)
        cell = sums[day.weekday()][index]
        cell[0] += 1
        cell[1] += y
        cell[2] += weight
        cell[3] += weight * y

    return [
        [
            {
                "samples": int(n),
                "outage_samples": int(hits),
                "weight_sum": weight_sum,
                "frequency_pct": 100 * wy / weight_sum if weight_sum else None,
                "category": _classify(
                    int(n), int(hits), 100 * wy / weight_sum if weight_sum else None
                ),
            }
            for n, hits, weight_sum, wy in row
        ]
        for row in sums
    ]
