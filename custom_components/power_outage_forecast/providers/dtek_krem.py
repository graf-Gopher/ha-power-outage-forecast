"""DTEK KREM adapter: reads the community ``dtek_krem_outages`` integration.

Only the documented ``dtek_krem_outages.get_schedule`` action is used, with a
stable ``config_entry_id``. The provider is optional: when it is missing, not
loaded or broken, the local forecast keeps working and the last good provider
data is shown as stale. Address fields of the response are never kept.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_SERVICE_REGISTERED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceNotFound, ServiceValidationError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_PROVIDER_ENTRY_ID,
    CONF_PROVIDER_GROUP,
    CONF_STALE_MINUTES,
    DEFAULT_STALE_MINUTES,
    PROVIDER_DOMAIN_DTEK,
)
from ..coordinator import PowerOutageConfigEntry, RuntimeData
from .base import (
    AddressOutage,
    ProviderDay,
    ProviderOrigin,
    ProviderSnapshot,
    ScheduleSource,
    SlotStatus,
)

_LOGGER = logging.getLogger(__name__)

PROVIDER_NAME: Final = "dtek_krem"
SERVICE_GET_SCHEDULE: Final = "get_schedule"
PROVIDER_EVENT: Final = f"{PROVIDER_DOMAIN_DTEK}_event"
REFRESH_INTERVAL: Final = timedelta(minutes=5)
CALL_TIMEOUT_SECONDS: Final = 30
# Provider day strings start at 00:00 Kyiv time.
PROVIDER_TZ: Final = ZoneInfo("Europe/Kyiv")
SCHEDULE_DAYS: Final = 7
SLOTS_PER_DAY: Final = 48
# The daily schedule covers today and tomorrow.
DAILY_HORIZON_DAYS: Final = 2
DATA_CURRENT: Final = "current"
GROUPS_MODE_MAIN: Final = "main"
CONNECTION_OFFLINE: Final = "offline"
ADDRESS_OUTAGE_KINDS: Final = frozenset({"emergency", "stabilization", "planned", "other"})
PUBLICATION_KEYS: Final = ("schedule", "daily", "weekly", "current_outage")

_GROUP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
_SLOTS_RE = re.compile(r"[01?]{48}")

_DAILY: Final = {
    "0": SlotStatus.SCHEDULED_OFF,
    "1": SlotStatus.SCHEDULED_ON,
    "?": SlotStatus.POSSIBLE_OFF,
}
# A weekly schedule is only a plan: an outage there is never confirmed.
_WEEKLY: Final = {
    "0": SlotStatus.POSSIBLE_OFF,
    "1": SlotStatus.SCHEDULED_ON,
    "?": SlotStatus.POSSIBLE_OFF,
}

# Translation keys of the provider's ServiceValidationError.
_SERVICE_ERRORS: Final = {
    "entry_not_found": "provider_entry_not_found",
    "entry_not_loaded": "provider_entry_not_loaded",
    "no_loaded_entries": "provider_entry_not_loaded",
}


class ProviderError(Exception):
    """A provider failure with one of ``PROVIDER_ERROR_CODES``."""

    def __init__(self, code: str) -> None:
        """Keep only the error code: provider messages may hold an address."""
        super().__init__(code)
        self.code = code


def _check_provider(hass: HomeAssistant, provider_entry_id: str) -> None:
    """Fail fast, without a call, when the provider or its entry is not usable."""
    if not hass.services.has_service(PROVIDER_DOMAIN_DTEK, SERVICE_GET_SCHEDULE):
        raise ProviderError("provider_not_installed")
    provider_entry = hass.config_entries.async_get_entry(provider_entry_id)
    if provider_entry is None or provider_entry.domain != PROVIDER_DOMAIN_DTEK:
        raise ProviderError("provider_entry_not_found")
    if provider_entry.state is not ConfigEntryState.LOADED:
        raise ProviderError("provider_entry_not_loaded")


def _call_error(err: Exception) -> str:
    """Error code for an exception of the provider action; never its text."""
    if isinstance(err, TimeoutError):
        return "provider_timeout"
    if isinstance(err, ServiceNotFound):
        return "provider_not_installed"
    if isinstance(err, ServiceValidationError):
        return _SERVICE_ERRORS.get(err.translation_key or "", "provider_error")
    if isinstance(err, HomeAssistantError):
        key = err.translation_key or ""
        return "provider_rate_limited" if "rate" in key or "cooldown" in key else "provider_error"
    return "provider_offline"


def _pick_item(response: Any, provider_entry_id: str) -> Mapping[str, Any]:
    entries = response.get("entries") if isinstance(response, Mapping) else None
    if not isinstance(entries, list):
        raise ProviderError("provider_schema_changed")
    for item in entries:
        if isinstance(item, Mapping) and item.get("config_entry_id") == provider_entry_id:
            return item
    raise ProviderError("provider_invalid_response")


async def async_fetch_entry(hass: HomeAssistant, provider_entry_id: str) -> Mapping[str, Any]:
    """Return the ``get_schedule`` item of one provider entry."""
    _check_provider(hass, provider_entry_id)
    try:
        async with asyncio.timeout(CALL_TIMEOUT_SECONDS):
            response = await hass.services.async_call(
                PROVIDER_DOMAIN_DTEK,
                SERVICE_GET_SCHEDULE,
                {"config_entry_id": provider_entry_id},
                blocking=True,
                return_response=True,
            )
    except (HomeAssistantError, OSError) as err:  # OSError includes TimeoutError
        raise ProviderError(_call_error(err)) from err
    except Exception as err:  # any provider failure; its text may hold the address
        raise ProviderError("provider_error") from err
    return _pick_item(response, provider_entry_id)


def _group_schedules(item: Mapping[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Raw (days, weekly) per group whose own schedule the response carries.

    The top-level ``days``/``weekly`` are what the provider entities show; they
    belong to the main group alone only in ``main`` groups mode.
    """
    result: dict[str, tuple[Any, Any]] = {}
    groups = item.get("groups")
    if isinstance(groups, Mapping):
        for group, value in groups.items():
            if isinstance(group, str) and _GROUP_RE.fullmatch(group) and isinstance(value, Mapping):
                result[group] = (value.get("days"), value.get("weekly"))
    main = item.get("group")
    if (
        isinstance(main, str)
        and _GROUP_RE.fullmatch(main)
        and main not in result
        and item.get("groups_mode", GROUPS_MODE_MAIN) == GROUPS_MODE_MAIN
    ):
        result[main] = (item.get("days"), item.get("weekly"))
    return result


async def async_provider_groups(
    hass: HomeAssistant, provider_entry_id: str
) -> tuple[list[str], str | None]:
    """Group IDs with a readable schedule, or an error key for the config flow."""
    try:
        item = await async_fetch_entry(hass, provider_entry_id)
    except ProviderError as err:
        if err.code in ("provider_invalid_response", "provider_schema_changed"):
            return [], "provider_invalid_response"
        return [], "provider_unavailable"
    try:
        groups = sorted(_group_schedules(item))
    except Exception as err:  # malformed answer; never log its text
        _LOGGER.debug("Provider groups unreadable: %s", type(err).__name__)
        return [], "provider_invalid_response"
    if not groups:
        return [], "provider_no_groups"
    return groups, None


def _slots(value: Any, mapping: Mapping[str, SlotStatus]) -> tuple[SlotStatus, ...]:
    if not isinstance(value, str) or not _SLOTS_RE.fullmatch(value):
        raise ProviderError("provider_invalid_response")
    return tuple(mapping[char] for char in value)


def _parse_daily(raw: Any) -> dict[date, tuple[SlotStatus, ...]]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ProviderError("provider_invalid_response")
    result: dict[date, tuple[SlotStatus, ...]] = {}
    for key, value in raw.items():
        try:
            day = date.fromisoformat(key)
        except TypeError, ValueError:
            raise ProviderError("provider_invalid_response") from None
        if not isinstance(value, Mapping):
            raise ProviderError("provider_invalid_response")
        result[day] = _slots(value.get("schedule"), _DAILY)
    return result


def _parse_weekly(raw: Any) -> dict[int, tuple[SlotStatus, ...]]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ProviderError("provider_invalid_response")
    result: dict[int, tuple[SlotStatus, ...]] = {}
    for key, value in raw.items():
        if key not in {"1", "2", "3", "4", "5", "6", "7"}:
            raise ProviderError("provider_invalid_response")
        result[int(key)] = _slots(value, _WEEKLY)
    return result


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = dt_util.parse_datetime(value)
        if parsed is None or parsed.tzinfo is None:
            return None
        return dt_util.as_utc(parsed)
    except ValueError, OverflowError:
        return None


def _publication(raw: Any) -> dict[str, bool | None]:
    flags = raw if isinstance(raw, Mapping) else {}
    return {
        key: flags.get(key) if isinstance(flags.get(key), bool) else None
        for key in PUBLICATION_KEYS
    }


def _address_outage(raw: Any) -> AddressOutage | None:
    """Kind and times only: reason and type may name the street."""
    if not isinstance(raw, Mapping):
        return None
    kind = raw.get("kind")
    return AddressOutage(
        kind=kind if isinstance(kind, str) and kind in ADDRESS_OUTAGE_KINDS else "other",
        start=_parse_time(raw.get("start")),
        end=_parse_time(raw.get("end")),
    )


def _origin(value: Any) -> ProviderOrigin | None:
    try:
        return ProviderOrigin(value)
    except ValueError:
        return None


def daily_hidden(publication: Mapping[str, bool | None]) -> bool:
    """DTEK hides the daily schedule (``None`` means not known, not hidden)."""
    return publication.get("schedule") is False or publication.get("daily") is False


def weekly_hidden(publication: Mapping[str, bool | None]) -> bool:
    """DTEK hides the weekly plan."""
    return publication.get("schedule") is False or publication.get("weekly") is False


def build_snapshot(
    item: Mapping[str, Any],
    *,
    entry_id: str,
    group: str | None,
    stale_after: timedelta,
    now: datetime,
) -> ProviderSnapshot:
    """Normalise one ``get_schedule`` item for the selected group.

    Raises ``ProviderError`` for a missing group or malformed data: then the
    caller keeps the last good snapshot instead.
    """
    if not group:
        raise ProviderError("provider_group_missing")
    schedules = _group_schedules(item)
    if group not in schedules:
        raise ProviderError("provider_group_missing")
    raw_days, raw_weekly = schedules[group]
    daily = _parse_daily(raw_days)
    weekly = _parse_weekly(raw_weekly)
    publication = _publication(item.get("publication"))
    hide_daily = daily_hidden(publication)
    hide_weekly = weekly_hidden(publication)

    today = now.astimezone(PROVIDER_TZ).date()
    days: list[ProviderDay] = []
    for offset in range(SCHEDULE_DAYS):
        day = today + timedelta(days=offset)
        # DTEK hides today and tomorrow: unknown, never replaced by the weekly plan.
        weekly_allowed = not hide_weekly and not (hide_daily and offset < DAILY_HORIZON_DAYS)
        if not hide_daily and day in daily:
            days.append(ProviderDay(day, ScheduleSource.DAILY, daily[day]))
        elif weekly_allowed and day.isoweekday() in weekly:
            days.append(ProviderDay(day, ScheduleSource.WEEKLY, weekly[day.isoweekday()]))
        else:
            days.append(
                ProviderDay(day, ScheduleSource.NONE, (SlotStatus.UNKNOWN,) * SLOTS_PER_DAY)
            )

    last_success = _parse_time(item.get("last_success"))
    stale = (
        item.get("data_status") != DATA_CURRENT
        or last_success is None
        or now - last_success > stale_after
    )
    error = "provider_offline" if stale and item.get("connection") == CONNECTION_OFFLINE else None
    return ProviderSnapshot(
        provider=PROVIDER_NAME,
        entry_id=entry_id,
        group=group,
        origin=_origin(item.get("source")),
        days=tuple(days),
        publication=publication,
        last_success=last_success,
        stale=stale,
        external_operator=item.get("external_operator") is True,
        address_outage=_address_outage(item.get("address_outage")),
        error=error,
    )


class DtekKremProvider:
    """Keeps the provider snapshot of one forecast entry up to date."""

    def __init__(
        self, hass: HomeAssistant, entry: PowerOutageConfigEntry, runtime: RuntimeData
    ) -> None:
        """Bind to the forecast entry and its runtime data."""
        settings = runtime.settings
        self._hass = hass
        self._entry = entry
        self._runtime = runtime
        self._provider_entry_id: str = settings.get(CONF_PROVIDER_ENTRY_ID) or ""
        self._group: str | None = settings.get(CONF_PROVIDER_GROUP)
        self._stale_after = timedelta(
            minutes=int(settings.get(CONF_STALE_MINUTES, DEFAULT_STALE_MINUTES))
        )
        self._last_good: ProviderSnapshot | None = None
        self._lock = asyncio.Lock()
        self._pending = False
        self._unsubs: list[Callable[[], None]] = []

    @property
    def last_good(self) -> ProviderSnapshot | None:
        """Last successfully normalised snapshot."""
        return self._last_good

    async def async_refresh(self, *_args: Any) -> None:
        """Fetch and publish a snapshot; a request during a fetch is coalesced."""
        if self._lock.locked():
            self._pending = True
            return
        async with self._lock:
            while True:
                self._pending = False
                await self._async_refresh_once()
                if not self._pending:
                    return

    async def _async_refresh_once(self) -> None:
        now = dt_util.utcnow()
        try:
            if not self._provider_entry_id:
                raise ProviderError("provider_entry_not_found")
            item = await async_fetch_entry(self._hass, self._provider_entry_id)
            snapshot = build_snapshot(
                item,
                entry_id=self._provider_entry_id,
                group=self._group,
                stale_after=self._stale_after,
                now=now,
            )
        except ProviderError as err:
            _LOGGER.debug("Provider refresh failed for %s: %s", self._entry.entry_id, err.code)
            snapshot = self._failed(err.code)
        except Exception as err:  # malformed answer; never log its text
            _LOGGER.debug(
                "Provider data unreadable for %s: %s", self._entry.entry_id, type(err).__name__
            )
            snapshot = self._failed("provider_invalid_response")
        else:
            self._last_good = snapshot
        self._runtime.async_set_provider_snapshot(snapshot)

    def _failed(self, code: str) -> ProviderSnapshot:
        if self._last_good is not None:
            return self._last_good.mark_stale(code)
        return ProviderSnapshot(
            provider=PROVIDER_NAME,
            entry_id=self._provider_entry_id,
            group=self._group,
            origin=None,
            days=(),
            stale=True,
            error=code,
        )

    @callback
    def _schedule_refresh(self, *_args: Any) -> None:
        self._entry.async_create_background_task(
            self._hass, self.async_refresh(), f"{PROVIDER_NAME} refresh {self._entry.entry_id}"
        )

    @callback
    def _event_filter(self, event_data: Mapping[str, Any]) -> bool:
        return (
            bool(self._provider_entry_id)
            and event_data.get("config_entry_id") == self._provider_entry_id
        )

    @callback
    def _service_filter(self, event_data: Mapping[str, Any]) -> bool:
        return event_data.get("domain") == PROVIDER_DOMAIN_DTEK

    @callback
    def _on_event(self, _event: Event) -> None:
        self._schedule_refresh()

    @callback
    def async_start(self) -> Callable[[], None]:
        """Start the timer and listeners; the first fetch runs in the background."""
        bus = self._hass.bus
        self._unsubs = [
            async_track_time_interval(self._hass, self._schedule_refresh, REFRESH_INTERVAL),
            bus.async_listen(PROVIDER_EVENT, self._on_event, event_filter=self._event_filter),
            bus.async_listen(
                EVENT_SERVICE_REGISTERED, self._on_event, event_filter=self._service_filter
            ),
        ]
        self._schedule_refresh()
        return self.async_stop

    @callback
    def async_stop(self) -> None:
        """Cancel the timer and listeners."""
        while self._unsubs:
            self._unsubs.pop()()


# The core awaits this hook (T-01 contract), so it stays a coroutine.
async def async_setup_provider(  # NOSONAR
    hass: HomeAssistant, entry: PowerOutageConfigEntry, runtime: RuntimeData
) -> Callable[[], None]:
    """Hook called by the core: start the adapter, return its unload callback."""
    provider = DtekKremProvider(hass, entry, runtime)
    return provider.async_start()
