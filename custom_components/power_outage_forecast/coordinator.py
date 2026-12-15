"""Forecast coordinator: refresh schedule, last-good state and restoration trigger."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_HISTORY_DAYS,
    CONF_POLARITY,
    CONF_SOURCE_ENTITY,
    CONF_TIMEZONE,
    DOMAIN,
    REFRESH_MINUTES,
    REFRESH_SECOND,
    RESTORE_STABLE_SECONDS,
)
from .forecast import WARNING_NO_HISTORY, build_matrix, window_start
from .history import async_fetch_transitions, map_state
from .models import ForecastState, ForecastStatus, GridState
from .providers.base import ProviderSnapshot
from .storage import ForecastStore

_LOGGER = logging.getLogger(__name__)

# A forecast older than this without a successful refresh is shown as stale.
STALE_AFTER = timedelta(minutes=75)


@dataclass(slots=True)
class RuntimeData:
    """Per-entry runtime objects (``entry.runtime_data``)."""

    coordinator: ForecastCoordinator
    store: ForecastStore
    settings: dict[str, Any]
    provider_snapshot: ProviderSnapshot | None = None
    provider_listeners: list[Callable[[], None]] = field(default_factory=list)

    @callback
    def async_set_provider_snapshot(self, snapshot: ProviderSnapshot | None) -> None:
        """Replace the provider snapshot and notify entities."""
        self.provider_snapshot = snapshot
        for listener in list(self.provider_listeners):
            listener()


type PowerOutageConfigEntry = ConfigEntry[RuntimeData]


def entry_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Merged view of entry data and options."""
    return {**entry.data, **entry.options}


class ForecastCoordinator(DataUpdateCoordinator[ForecastState]):
    """Builds the historical forecast for one entry."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        settings: dict[str, Any],
        store: ForecastStore,
    ) -> None:
        """Create the coordinator; refreshes are scheduled by ``async_start``."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=None,
            always_update=True,
        )
        self.settings = settings
        self.store = store
        self._restore_timer: CALLBACK_TYPE | None = None

    def restore_last_good(self) -> None:
        """Load a compatible last-good forecast from storage, marked stale."""
        matrix, last_success = self.store.load_forecast(self.settings)
        if matrix is not None:
            self.data = ForecastState(
                matrix=matrix,
                status=ForecastStatus.STALE,
                last_success=last_success,
                last_error="not_refreshed_since_start",
            )

    async def _async_update_data(self) -> ForecastState:
        now = dt_util.utcnow()
        days = int(self.settings[CONF_HISTORY_DAYS])
        tz_name = self.settings[CONF_TIMEZONE]
        entity_id = self.settings[CONF_SOURCE_ENTITY]
        try:
            tz = await dt_util.async_get_time_zone(tz_name)
            if tz is None:
                raise ValueError("invalid_timezone")
            start = window_start(now, tz, days)
            transitions = await async_fetch_transitions(
                self.hass, entity_id, self.settings[CONF_POLARITY], start, now
            )
            matrix = await self.hass.async_add_executor_job(
                partial(
                    build_matrix,
                    transitions,
                    now=now,
                    tz_name=tz_name,
                    window_days=days,
                    source_entity_id=entity_id,
                )
            )
        except Exception as err:
            previous = self.data
            reason = type(err).__name__
            _LOGGER.warning("Forecast refresh failed for %s: %s", self.config_entry.title, reason)
            if previous is not None and previous.matrix is not None:
                return ForecastState(
                    matrix=previous.matrix,
                    status=ForecastStatus.STALE,
                    last_success=previous.last_success,
                    last_error=reason,
                )
            raise UpdateFailed(reason) from err

        status = (
            ForecastStatus.NO_HISTORY
            if WARNING_NO_HISTORY in matrix.coverage.warnings
            else ForecastStatus.OK
        )
        last_error: str | None = None
        try:
            await self.store.async_save_forecast(self.settings, matrix, now)
        except Exception as err:
            # The new forecast is valid; only persistence failed. Keep it and say so.
            last_error = f"storage_{type(err).__name__}"
            _LOGGER.warning(
                "Could not store forecast for %s: %s", self.config_entry.title, last_error
            )
        return ForecastState(matrix=matrix, status=status, last_success=now, last_error=last_error)

    def effective_status(self, now: datetime | None = None) -> ForecastStatus | None:
        """Status including age-based staleness."""
        data = self.data
        if data is None:
            return None
        now = now or dt_util.utcnow()
        if data.status is ForecastStatus.OK and (
            data.last_success is None or now - data.last_success > STALE_AFTER
        ):
            return ForecastStatus.STALE
        return data.status

    @callback
    def async_start(self) -> list[CALLBACK_TYPE]:
        """Schedule refreshes every 30 minutes and after stable grid restoration."""
        unsubs = [
            async_track_time_change(
                self.hass,
                self._async_scheduled_refresh,
                minute=list(REFRESH_MINUTES),
                second=REFRESH_SECOND,
            ),
            async_track_state_change_event(
                self.hass, [self.settings[CONF_SOURCE_ENTITY]], self._async_source_changed
            ),
            self._cancel_restore_timer,
        ]
        return unsubs

    async def _async_scheduled_refresh(self, now: datetime) -> None:
        """Refresh at each local half-hour of the entry's time zone."""
        tz = dt_util.get_time_zone(self.settings[CONF_TIMEZONE])
        if tz is not None and now.astimezone(tz).minute % 30 == 0:
            await self.async_refresh()

    @callback
    def _async_source_changed(self, event: Event[EventStateChangedData]) -> None:
        polarity = self.settings[CONF_POLARITY]
        new = event.data["new_state"]
        old = event.data["old_state"]
        new_kind = map_state(new.state, polarity) if new else GridState.UNKNOWN
        old_kind = map_state(old.state, polarity) if old else GridState.UNKNOWN
        if new_kind is not GridState.GRID:
            self._cancel_restore_timer()
            return
        if old_kind is GridState.OUTAGE:
            self._cancel_restore_timer()
            self._restore_timer = async_call_later(
                self.hass, RESTORE_STABLE_SECONDS, self._async_restored
            )

    async def _async_restored(self, _now: datetime) -> None:
        self._restore_timer = None
        await self.async_refresh()

    @callback
    def _cancel_restore_timer(self) -> None:
        if self._restore_timer is not None:
            self._restore_timer()
            self._restore_timer = None
