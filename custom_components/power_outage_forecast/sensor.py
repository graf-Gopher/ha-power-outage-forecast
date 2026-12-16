"""Sensors: freshness, current risk, next interval, expected duration, provider, accuracy."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import PowerOutageConfigEntry
from .entity import PowerOutageEntity
from .forecast import (
    current_category,
    day_categories,
    day_minutes,
    next_high_interval,
    project_week,
    slot_intervals,
)
from .models import Category, ForecastMatrix, NextInterval, slot_time
from .providers.base import AddressOutage, ProviderSnapshot, ScheduleSource, SlotStatus, safe_error

# Provider day strings use Kyiv dates and 30-minute slots.
PROVIDER_TZ = "Europe/Kyiv"
SOURCE_PROVIDER_DAILY = "provider_daily"

RISK_OPTIONS = [Category.HIGH.value, Category.VARIABLE.value, Category.LOW.value]


def _publication_flags(snapshot: ProviderSnapshot) -> tuple[bool, bool]:
    """(hidden, confirmed) for the daily schedule; ``None`` flags are unknown."""
    publication = snapshot.publication
    hidden = publication.get("schedule") is False or publication.get("daily") is False
    confirmed = publication.get("schedule") is not False and publication.get("daily") is True
    return hidden, confirmed


def _runs(values: Sequence[bool]) -> list[tuple[int, int]]:
    """[start, end) slot index runs where ``values`` is true."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, value in enumerate([*values, False]):
        if value and start is None:
            start = index
        elif not value and start is not None:
            runs.append((start, index))
            start = None
    return runs


def _labels(runs: list[tuple[int, int]]) -> list[str]:
    return [f"{slot_time(lo)}–{slot_time(hi)}" for lo, hi in runs]


def _daily_off_intervals(snapshot: ProviderSnapshot) -> Iterator[tuple[datetime, datetime]]:
    """Real intervals of ``scheduled_off`` runs of daily days, in order, per day."""
    tz = ZoneInfo(PROVIDER_TZ)
    for day in snapshot.days:
        if day.source is not ScheduleSource.DAILY:
            continue
        for lo, hi in _runs([s is SlotStatus.SCHEDULED_OFF for s in day.slots]):
            yield from slot_intervals(day.date, lo, hi, tz)


def next_provider_interval(snapshot: ProviderSnapshot | None, now: datetime) -> NextInterval | None:
    """The next ``scheduled_off`` run of a current daily schedule, not yet ended.

    Weekly plans, stale or hidden data never count: the caller then falls back to
    the historical High interval. Runs are never merged across days or sources.
    """
    if snapshot is None or snapshot.stale:
        return None
    hidden, confirmed = _publication_flags(snapshot)
    if hidden:
        return None
    for start, end in _daily_off_intervals(snapshot):
        if end > now:
            return NextInterval(
                start=start,
                end=end,
                source=SOURCE_PROVIDER_DAILY,
                confidence="confirmed" if confirmed else "unconfirmed",
            )
    return None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _outage_dict(outage: AddressOutage | None) -> dict[str, Any] | None:
    """Kind and times of an address notice; there are no address fields."""
    if outage is None:
        return None
    return {"kind": outage.kind, "start": _iso(outage.start), "end": _iso(outage.end)}


def provider_comparison(
    snapshot: ProviderSnapshot | None, matrix: ForecastMatrix | None
) -> list[dict[str, Any]] | None:
    """Where a current daily schedule disagrees with historical High/Low.

    Only current daily days are compared, and only when the forecast uses the
    provider's time zone so slot indexes mean the same local time.
    """
    if snapshot is None or matrix is None or snapshot.stale or matrix.timezone != PROVIDER_TZ:
        return None
    result: list[dict[str, Any]] = []
    for day in snapshot.days:
        if day.source is not ScheduleSource.DAILY:
            continue
        history = day_categories(matrix, day.date.weekday())
        pairs = list(zip(day.slots, history, strict=True))
        result.append(
            {
                "date": day.date.isoformat(),
                "scheduled_off_vs_low": _labels(
                    _runs([s is SlotStatus.SCHEDULED_OFF and c is Category.LOW for s, c in pairs])
                ),
                "scheduled_on_vs_high": _labels(
                    _runs([s is SlotStatus.SCHEDULED_ON and c is Category.HIGH for s, c in pairs])
                ),
            }
        )
    return result


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: PowerOutageConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors for one entry."""
    async_add_entities(
        [
            ForecastSensor(entry),
            RiskSensor(entry),
            NextStartSensor(entry),
            NextEndSensor(entry),
            ExpectedDurationSensor(entry),
            ProviderSensor(entry),
            AccuracySensor(entry),
        ]
    )


class _MatrixSensor(PowerOutageEntity, SensorEntity):
    @property
    def matrix(self) -> ForecastMatrix | None:
        data = self.coordinator.data
        return data.matrix if data else None


class ForecastSensor(_MatrixSensor):
    """Time of the forecast in use, with compact freshness metadata (no matrix)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "forecast")

    @property
    def native_value(self) -> datetime | None:
        """Generation time of the forecast in use."""
        return self.matrix.generated_at if self.matrix else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Freshness and coverage; the matrix is served separately."""
        data = self.coordinator.data
        status = self.coordinator.effective_status()
        attrs: dict[str, Any] = {
            "status": status.value if status else "error",
            "last_success": data.last_success.isoformat() if data and data.last_success else None,
            "last_error": data.last_error if data else "no_data",
        }
        if self.matrix:
            attrs.update(
                {
                    "schema_version": self.matrix.schema_version,
                    "timezone": self.matrix.timezone,
                    "source_entity_id": self.matrix.source_entity_id,
                    "history_start": self.matrix.history_start.isoformat(),
                    "history_end": self.matrix.history_end.isoformat(),
                    "min_samples": self.matrix.min_samples,
                    "coverage": self.matrix.coverage.as_dict(),
                }
            )
        return attrs


class RiskSensor(_MatrixSensor):
    """Historical category of the current slot; unknown when not enough data."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = RISK_OPTIONS

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "risk")

    @property
    def native_value(self) -> str | None:
        """High/variable/low, or None (unknown) when the cell has too few samples."""
        if not self.matrix:
            return None
        category = current_category(self.matrix, dt_util.utcnow())
        return None if category is Category.UNKNOWN else category.value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Sample size behind the current cell."""
        if not self.matrix:
            return None
        local = dt_util.utcnow().astimezone(dt_util.get_time_zone(self.matrix.timezone))
        index = local.hour * 2 + local.minute // 30
        cell = self.matrix.cell(local.weekday(), index)
        return {
            "category": cell.category.value,
            "slot": f"{slot_time(index)}–{slot_time(index + 1)}",
            "frequency_pct": None if cell.frequency_pct is None else round(cell.frequency_pct, 1),
            "samples": cell.samples,
            "outage_samples": cell.outage_samples,
            "weight_sum": cell.weight_sum,
            "basis": "weighted_historical_frequency",
        }


class _ProviderListenerMixin(PowerOutageEntity):
    """Write state when the provider snapshot changes."""

    async def async_added_to_hass(self) -> None:
        """Listen for provider snapshot updates."""
        await super().async_added_to_hass()
        listeners = self._entry.runtime_data.provider_listeners
        listeners.append(self._provider_updated)
        self.async_on_remove(lambda: listeners.remove(self._provider_updated))

    @callback
    def _provider_updated(self) -> None:
        self.async_write_ha_state()


class _IntervalSensor(_ProviderListenerMixin, _MatrixSensor):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def interval(self) -> NextInterval | None:
        """Current daily provider outage first, else the historical High interval."""
        now = dt_util.utcnow()
        provider = next_provider_interval(self._entry.runtime_data.provider_snapshot, now)
        if provider is not None:
            return provider
        if not self.matrix:
            return None
        return next_high_interval(self.matrix, now)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Both ends of the same interval, with its source and confidence."""
        interval = self.interval()
        if interval is None:
            return None
        return {
            "start": interval.start.isoformat(),
            "end": interval.end.isoformat(),
            "source": interval.source,
            "confidence": interval.confidence,
        }


class NextStartSensor(_IntervalSensor):
    """Start of the next (or ongoing) historical High interval."""

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "next_start")

    @property
    def native_value(self) -> datetime | None:
        """Interval start, None when there is no High interval in the next week."""
        interval = self.interval()
        return interval.start if interval else None


class NextEndSensor(_IntervalSensor):
    """End of the same interval as ``next_start``."""

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "next_end")

    @property
    def native_value(self) -> datetime | None:
        """Interval end."""
        interval = self.interval()
        return interval.end if interval else None


class ExpectedDurationSensor(_MatrixSensor):
    """Minutes of historical High slots today; risk band in attributes."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "expected_duration")

    def _today(self) -> dict[str, Any] | None:
        if not self.matrix:
            return None
        day = project_week(self.matrix, dt_util.utcnow(), days=1)[0]
        minutes = day_minutes(day)
        return {"date": day.date.isoformat(), **minutes}

    @property
    def native_value(self) -> int | None:
        """High minutes today; None when the whole day is unknown."""
        today = self._today()
        if today is None or today[Category.UNKNOWN.value] == 24 * 60:
            return None
        return int(today[Category.HIGH.value])

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """High, risk band (High + Variable) and unknown minutes, separately."""
        today = self._today()
        if today is None:
            return None
        return {
            "date": today["date"],
            "high_minutes": today[Category.HIGH.value],
            "risk_band_minutes": today[Category.HIGH.value] + today[Category.VARIABLE.value],
            "unknown_minutes": today[Category.UNKNOWN.value],
        }


class ProviderSensor(_ProviderListenerMixin, SensorEntity):
    """Provider group and freshness; unavailable until a provider supplies data."""

    # Dated schedules change often and are large: keep them out of the Recorder.
    _unrecorded_attributes = frozenset({"days", "comparison"})

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "provider")

    @property
    def available(self) -> bool:
        """Available only with a provider snapshot."""
        return self._entry.runtime_data.provider_snapshot is not None

    @property
    def native_value(self) -> str | None:
        """Provider group."""
        snapshot = self._entry.runtime_data.provider_snapshot
        return snapshot.group if snapshot else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Freshness and origin, without any address data."""
        snapshot = self._entry.runtime_data.provider_snapshot
        if snapshot is None:
            return None
        hidden, _confirmed = _publication_flags(snapshot)
        return {
            "provider": snapshot.provider,
            "origin": snapshot.origin.value if snapshot.origin else None,
            "stale": snapshot.stale,
            "last_success": snapshot.last_success.isoformat() if snapshot.last_success else None,
            "publication": snapshot.publication,
            "schedule_hidden": hidden,
            "external_operator": snapshot.external_operator,
            "address_outage": _outage_dict(snapshot.address_outage),
            "error": safe_error(snapshot.error),
            "timezone": PROVIDER_TZ,
            "days": [day.as_dict() for day in snapshot.days],
            "comparison": provider_comparison(snapshot, self._matrix()),
        }

    def _matrix(self) -> ForecastMatrix | None:
        data = self.coordinator.data
        return data.matrix if data else None


class AccuracySensor(PowerOutageEntity, SensorEntity):
    """Placeholder until backtesting exists: always unknown, with the reason."""

    _attr_entity_registry_enabled_default = False

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "forecast_accuracy")

    @property
    def native_value(self) -> None:
        """No accuracy without backtesting."""
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Why there is no value."""
        return {"reason": "backtesting_not_implemented"}
