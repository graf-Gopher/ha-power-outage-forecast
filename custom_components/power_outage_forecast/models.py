"""Typed result models for the forecast engine.

This module has no Home Assistant dependency so the engine stays pure and testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

SCHEMA_VERSION = 1
SLOTS_PER_DAY = 48
SLOT_SECONDS = 1800
DAYS_PER_WEEK = 7


class GridState(StrEnum):
    """Normalised state of the grid source at a point in time."""

    GRID = "grid"
    OUTAGE = "outage"
    UNKNOWN = "unknown"


class Category(StrEnum):
    """Historical class of a weekday/slot cell."""

    HIGH = "high"
    VARIABLE = "variable"
    LOW = "low"
    UNKNOWN = "unknown"


class ForecastStatus(StrEnum):
    """Freshness of the stored forecast."""

    OK = "ok"
    STALE = "stale"
    NO_HISTORY = "no_history"


@dataclass(frozen=True, slots=True)
class Transition:
    """A state change at a UTC instant."""

    at: datetime
    state: GridState


@dataclass(frozen=True, slots=True)
class SlotStats:
    """Aggregated observations for one weekday/slot cell."""

    weekday: int
    index: int
    frequency_pct: float | None
    samples: int
    outage_samples: int
    weight_sum: float
    known_seconds: float
    category: Category

    def as_dict(self) -> dict[str, Any]:
        """Serialise to plain JSON types."""
        return {
            "weekday": self.weekday,
            "index": self.index,
            "frequency_pct": self.frequency_pct,
            "samples": self.samples,
            "outage_samples": self.outage_samples,
            "weight_sum": self.weight_sum,
            "known_seconds": self.known_seconds,
            "category": self.category.value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SlotStats:
        """Deserialise from plain JSON types."""
        freq = data["frequency_pct"]
        return cls(
            weekday=int(data["weekday"]),
            index=int(data["index"]),
            frequency_pct=None if freq is None else float(freq),
            samples=int(data["samples"]),
            outage_samples=int(data["outage_samples"]),
            weight_sum=float(data["weight_sum"]),
            known_seconds=float(data["known_seconds"]),
            category=Category(data["category"]),
        )


@dataclass(frozen=True, slots=True)
class SlotRange:
    """Contiguous slots of one category within one day: [start, end) slot indexes."""

    start: int
    end: int
    category: Category

    @property
    def label(self) -> str:
        """Human readable ``HH:MM–HH:MM``; the last slot ends at 24:00."""
        return f"{slot_time(self.start)}–{slot_time(self.end)}"

    def as_dict(self) -> dict[str, Any]:
        """Serialise to plain JSON types."""
        return {
            "start": self.start,
            "end": self.end,
            "category": self.category.value,
            "label": self.label,
        }


@dataclass(frozen=True, slots=True)
class Coverage:
    """How much usable history the forecast was built from."""

    window_days: int
    first_known: datetime | None
    days_with_data: int
    observed_slots: int
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        """Serialise to plain JSON types."""
        return {
            "window_days": self.window_days,
            "first_known": self.first_known.isoformat() if self.first_known else None,
            "days_with_data": self.days_with_data,
            "observed_slots": self.observed_slots,
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Coverage:
        """Deserialise from plain JSON types."""
        first = data.get("first_known")
        return cls(
            window_days=int(data["window_days"]),
            first_known=datetime.fromisoformat(first) if first else None,
            days_with_data=int(data["days_with_data"]),
            observed_slots=int(data["observed_slots"]),
            warnings=tuple(data.get("warnings", ())),
        )


@dataclass(frozen=True, slots=True)
class ForecastMatrix:
    """Weighted historical outage frequency for 7 weekdays x 48 slots."""

    generated_at: datetime
    timezone: str
    source_entity_id: str
    history_start: datetime
    history_end: datetime
    coverage: Coverage
    min_samples: int
    slots: tuple[tuple[SlotStats, ...], ...]
    schema_version: int = SCHEMA_VERSION

    def cell(self, weekday: int, index: int) -> SlotStats:
        """Return one cell."""
        return self.slots[weekday][index]

    def as_dict(self) -> dict[str, Any]:
        """Serialise to plain JSON types."""
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at.isoformat(),
            "timezone": self.timezone,
            "source_entity_id": self.source_entity_id,
            "history_start": self.history_start.isoformat(),
            "history_end": self.history_end.isoformat(),
            "coverage": self.coverage.as_dict(),
            "min_samples": self.min_samples,
            "slots": [[cell.as_dict() for cell in day] for day in self.slots],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ForecastMatrix:
        """Deserialise; raises ``ValueError`` for an unsupported schema."""
        if data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("unsupported forecast schema version")
        slots = tuple(tuple(SlotStats.from_dict(cell) for cell in day) for day in data["slots"])
        if len(slots) != DAYS_PER_WEEK or any(len(day) != SLOTS_PER_DAY for day in slots):
            raise ValueError("forecast matrix must be 7 x 48")
        return cls(
            generated_at=datetime.fromisoformat(data["generated_at"]),
            timezone=data["timezone"],
            source_entity_id=data["source_entity_id"],
            history_start=datetime.fromisoformat(data["history_start"]),
            history_end=datetime.fromisoformat(data["history_end"]),
            coverage=Coverage.from_dict(data["coverage"]),
            min_samples=int(data["min_samples"]),
            slots=slots,
        )


@dataclass(frozen=True, slots=True)
class DayProjection:
    """The weekday pattern projected onto one calendar date."""

    date: date
    weekday: int
    categories: tuple[Category, ...]
    ranges: tuple[SlotRange, ...]

    def as_dict(self) -> dict[str, Any]:
        """Serialise to plain JSON types."""
        return {
            "date": self.date.isoformat(),
            "weekday": self.weekday,
            "categories": [c.value for c in self.categories],
            "ranges": [r.as_dict() for r in self.ranges],
        }


@dataclass(frozen=True, slots=True)
class NextInterval:
    """One selected interval; start and end always describe the same interval."""

    start: datetime
    end: datetime
    source: str
    confidence: str


@dataclass(slots=True)
class ForecastState:
    """The matrix plus freshness bookkeeping kept by the coordinator."""

    matrix: ForecastMatrix | None
    status: ForecastStatus
    last_success: datetime | None
    last_error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def slot_time(index: int) -> str:
    """Return ``HH:MM`` for a slot boundary; index 48 is ``24:00``."""
    minutes = index * 30
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
