"""Sensors: freshness, current risk, next interval, expected duration, provider, accuracy."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import PowerOutageConfigEntry
from .entity import PowerOutageEntity
from .forecast import current_category, day_minutes, next_high_interval, project_week
from .models import Category, ForecastMatrix, NextInterval, slot_time
from .providers.base import safe_error

RISK_OPTIONS = [Category.HIGH.value, Category.VARIABLE.value, Category.LOW.value]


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


class _IntervalSensor(_MatrixSensor):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def interval(self) -> NextInterval | None:
        if not self.matrix:
            return None
        return next_high_interval(self.matrix, dt_util.utcnow())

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


class ProviderSensor(PowerOutageEntity, SensorEntity):
    """Provider group and freshness; unavailable until a provider supplies data."""

    def __init__(self, entry: PowerOutageConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "provider")

    async def async_added_to_hass(self) -> None:
        """Listen for provider snapshot updates."""
        await super().async_added_to_hass()
        listeners = self._entry.runtime_data.provider_listeners
        listeners.append(self._provider_updated)
        self.async_on_remove(lambda: listeners.remove(self._provider_updated))

    @callback
    def _provider_updated(self) -> None:
        self.async_write_ha_state()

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
        return {
            "provider": snapshot.provider,
            "origin": snapshot.origin.value if snapshot.origin else None,
            "stale": snapshot.stale,
            "last_success": snapshot.last_success.isoformat() if snapshot.last_success else None,
            "publication": snapshot.publication,
            "external_operator": snapshot.external_operator,
            "error": safe_error(snapshot.error),
        }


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
