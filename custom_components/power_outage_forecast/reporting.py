"""Discord reporting: deliver, schedule, retry and dedupe.

Loaded only through ``hooks``: the core keeps working without this module.
The webhook URL contains a secret token: it is never logged, stored outside the
config entry or put into an exception message.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_LANGUAGE,
    CONF_POLARITY,
    CONF_PROVIDER,
    CONF_REPORT_TIME,
    CONF_SOURCE_ENTITY,
    CONF_TIMEZONE,
    CONF_WEBHOOK_URL,
    DEFAULT_LANGUAGE,
    DEFAULT_REPORT_TIME,
    DOMAIN,
    PROVIDER_NONE,
    REPORT_MODES,
)
from .coordinator import PowerOutageConfigEntry, RuntimeData
from .history import map_state
from .models import ForecastStatus, GridState
from .report_compose import ReportInput, build_payload
from .validation import is_valid_webhook

_LOGGER = logging.getLogger(__name__)

STORE_KEY = "reporting"
RETRY_INTERVAL = timedelta(minutes=15)
RETRY_CUTOFF = time(12, 0)
MAX_ATTEMPTS = 20
START_DELAY = timedelta(minutes=2)
HTTP_TIMEOUT_SECONDS = 15

DATA_REPORTING: HassKey[dict[str, ReportScheduler]] = HassKey(f"{DOMAIN}_reporting")

type Mode = Literal["test", "production"]


class DeliveryError(Exception):
    """A webhook POST that did not succeed. ``code`` never contains the URL."""

    def __init__(self, code: str, *, retryable: bool, retry_after: float | None = None) -> None:
        """Store a safe code and whether a later retry may succeed."""
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.retry_after = retry_after


# ------------------------------------------------------------------- delivery


async def _retry_after(response: aiohttp.ClientResponse) -> float | None:
    """Seconds to wait from a 429 body (``retry_after``) or ``Retry-After`` header."""
    try:
        body = await response.json(content_type=None)
        value = body.get("retry_after") if isinstance(body, dict) else None
        if isinstance(value, int | float) and value >= 0:
            return float(value)
    except ValueError, aiohttp.ClientError:
        pass
    header = response.headers.get("Retry-After")
    try:
        return max(float(header), 0.0) if header is not None else None
    except ValueError:
        return None


async def async_post(hass: HomeAssistant, url: str, payload: dict[str, Any]) -> None:
    """POST one webhook message; raise ``DeliveryError`` unless Discord answers 2xx."""
    if not is_valid_webhook(url):
        raise DeliveryError("invalid_webhook", retryable=False)
    session = async_get_clientsession(hass)
    try:
        async with session.post(
            url.strip(),
            json=payload,
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT_SECONDS),
        ) as response:
            status = response.status
            if 200 <= status < 300:
                return
            if status == 429:
                retry_after = await _retry_after(response)
                raise DeliveryError("http_429", retryable=True, retry_after=retry_after)
            raise DeliveryError(f"http_{status}", retryable=status >= 500)
    except TimeoutError:
        raise DeliveryError("timeout", retryable=True) from None
    except aiohttp.ClientError:
        # The exception text can contain the URL: keep only a fixed code.
        raise DeliveryError("network", retryable=True) from None


# ----------------------------------------------------------------- scheduling


@dataclass(slots=True)
class ReportState:
    """Persistent per-entry reporting state (Store key ``reporting``)."""

    sent_date: date | None = None
    attempt_date: date | None = None
    attempts: int = 0
    not_before: datetime | None = None

    @classmethod
    def from_store(cls, raw: Any) -> ReportState:
        """Parse stored data; anything malformed starts fresh."""
        if not isinstance(raw, dict):
            return cls()
        try:
            return cls(
                sent_date=date.fromisoformat(raw["sent_date"]) if raw.get("sent_date") else None,
                attempt_date=(
                    date.fromisoformat(raw["attempt_date"]) if raw.get("attempt_date") else None
                ),
                attempts=int(raw.get("attempts", 0)),
                not_before=(
                    datetime.fromisoformat(raw["not_before"]) if raw.get("not_before") else None
                ),
            )
        except TypeError, ValueError:
            return cls()

    def as_store(self) -> dict[str, Any]:
        """Plain JSON for the Store."""
        return {
            "sent_date": self.sent_date.isoformat() if self.sent_date else None,
            "attempt_date": self.attempt_date.isoformat() if self.attempt_date else None,
            "attempts": self.attempts,
            "not_before": self.not_before.isoformat() if self.not_before else None,
        }

    def attempts_on(self, day: date) -> int:
        """Scheduled attempts already made on local date ``day``."""
        return self.attempts if self.attempt_date == day else 0


def local_instant(day: date, at: time, tz: ZoneInfo) -> datetime:
    """UTC instant of local ``day`` + ``at``; a time skipped by DST moves forward."""
    return datetime.combine(day, at, tzinfo=tz).astimezone(UTC)


def window(day: date, report_time: time, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Send window of local ``day``: report time until 12:00 (or midnight if later)."""
    start = local_instant(day, report_time, tz)
    if report_time < RETRY_CUTOFF:
        end = local_instant(day, RETRY_CUTOFF, tz)
    else:
        end = local_instant(day + timedelta(days=1), time(0), tz)
    return start, end


def next_attempt(
    now: datetime, tz: ZoneInfo, report_time: time, state: ReportState, blocked_on: date | None
) -> datetime:
    """When the scheduler should next try to send.

    Today if the report is still due inside the window, otherwise tomorrow's
    report time. Never a previous day.
    """
    today = now.astimezone(tz).date()
    start, end = window(today, report_time, tz)
    due_today = (
        today not in (state.sent_date, blocked_on)
        and state.attempts_on(today) < MAX_ATTEMPTS
        and now < end
    )
    if due_today:
        candidate = max(now, start)
        if state.not_before is not None and state.attempt_date == today:
            candidate = max(candidate, state.not_before)
        if candidate < end:
            return candidate
    return window(today + timedelta(days=1), report_time, tz)[0]


def parse_report_time(value: Any) -> time:
    """``HH:MM[:SS]`` from the options, or the default."""
    parsed = dt_util.parse_time(str(value)) if value else None
    return parsed or dt_util.parse_time(DEFAULT_REPORT_TIME) or time(7, 5)


class ReportScheduler:
    """Daily report, retries and manual sends for one config entry."""

    def __init__(
        self, hass: HomeAssistant, entry: PowerOutageConfigEntry, runtime: RuntimeData
    ) -> None:
        """Create a scheduler; ``async_start`` arms it."""
        self.hass = hass
        self.entry = entry
        self.runtime = runtime
        self.lock = asyncio.Lock()
        self._timer: CALLBACK_TYPE | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._blocked_on: date | None = None
        self._earliest: datetime | None = None

    @property
    def settings(self) -> dict[str, Any]:
        """Current entry settings."""
        return self.runtime.settings

    @property
    def tz(self) -> ZoneInfo:
        """The entry's timezone."""
        tz = dt_util.get_time_zone(self.settings.get(CONF_TIMEZONE) or self.hass.config.time_zone)
        return tz or ZoneInfo("UTC")

    @property
    def report_time(self) -> time:
        """Configured daily send time."""
        return parse_report_time(self.settings.get(CONF_REPORT_TIME))

    def state(self) -> ReportState:
        """Persistent state from the entry Store."""
        return ReportState.from_store(self.runtime.store.get(STORE_KEY))

    async def _async_save(self, state: ReportState) -> None:
        await self.runtime.store.async_set(STORE_KEY, state.as_store())

    @callback
    def async_start(self) -> None:
        """Arm the timer; a missed report today is sent shortly after HA has started."""

        @callback
        def _started(_hass: HomeAssistant) -> None:
            self._earliest = dt_util.utcnow() + START_DELAY
            self._schedule()

        self._unsubs.append(async_at_started(self.hass, _started))

    @callback
    def async_stop(self) -> None:
        """Cancel timers (entry unload)."""
        self._cancel_timer()
        while self._unsubs:
            self._unsubs.pop()()

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer()
            self._timer = None

    @callback
    def _schedule(self) -> None:
        self._cancel_timer()
        now = dt_util.utcnow()
        when = next_attempt(now, self.tz, self.report_time, self.state(), self._blocked_on)
        if self._earliest is not None and when < self._earliest:
            when = self._earliest
        self._timer = async_track_point_in_utc_time(self.hass, self._on_timer, when)

    @callback
    def _on_timer(self, _now: datetime) -> None:
        self._timer = None
        self.entry.async_create_background_task(
            self.hass, self._async_scheduled(), f"{DOMAIN} report {self.entry.entry_id}"
        )

    async def _async_scheduled(self) -> None:
        try:
            await self.async_attempt()
        finally:
            self._schedule()

    async def async_attempt(self) -> None:
        """One scheduled production attempt, if the report is still due."""
        async with self.lock:
            now = dt_util.utcnow()
            tz = self.tz
            today = now.astimezone(tz).date()
            state = self.state()
            if next_attempt(now, tz, self.report_time, state, self._blocked_on) > now:
                return
            state.attempts = state.attempts_on(today) + 1
            state.attempt_date = today
            try:
                await async_post(self.hass, self._webhook, self.payload(now, test=False))
            except DeliveryError as err:
                self._handle_failure(err, state, now, today)
            else:
                state.sent_date = today
                state.not_before = None
                _LOGGER.debug("Daily report for %s sent", self.entry.entry_id)
            await self._async_save(state)

    def _handle_failure(
        self, err: DeliveryError, state: ReportState, now: datetime, today: date
    ) -> None:
        if err.retryable and state.attempts < MAX_ATTEMPTS:
            wait = max(RETRY_INTERVAL, timedelta(seconds=err.retry_after or 0))
            state.not_before = now + wait
            _LOGGER.warning(
                "Discord report for %s failed (%s), attempt %d; retrying no earlier than %s",
                self.entry.entry_id,
                err.code,
                state.attempts,
                state.not_before.isoformat(),
            )
            return
        self._blocked_on = today
        _LOGGER.warning(
            "Discord report for %s failed (%s); no more attempts today",
            self.entry.entry_id,
            err.code,
        )

    async def async_send(self, mode: Mode) -> None:
        """Manual send. ``test`` never changes the daily dedupe; ``production`` does on 2xx."""
        async with self.lock:
            now = dt_util.utcnow()
            try:
                await async_post(self.hass, self._webhook, self.payload(now, test=mode == "test"))
            except DeliveryError as err:
                raise HomeAssistantError(f"Discord report was not delivered ({err.code})") from None
            if mode == "production":
                state = self.state()
                state.sent_date = now.astimezone(self.tz).date()
                state.not_before = None
                await self._async_save(state)
        if mode == "production" and self._timer is not None:
            self._schedule()

    @property
    def _webhook(self) -> str:
        return str(self.settings.get(CONF_WEBHOOK_URL) or "")

    def payload(self, now: datetime, *, test: bool) -> dict[str, Any]:
        """Compose the report from the current runtime state."""
        settings = self.settings
        source = self.hass.states.get(settings.get(CONF_SOURCE_ENTITY, ""))
        grid = map_state(source.state, settings[CONF_POLARITY]) if source else GridState.UNKNOWN
        data = self.runtime.coordinator.data
        return build_payload(
            ReportInput(
                name=self.entry.title,
                now=now,
                tz=self.tz,
                language=settings.get(CONF_LANGUAGE, DEFAULT_LANGUAGE),
                grid=grid,
                matrix=data.matrix if data else None,
                forecast_stale=self.runtime.coordinator.effective_status(now)
                is ForecastStatus.STALE,
                provider_configured=settings.get(CONF_PROVIDER, PROVIDER_NONE) != PROVIDER_NONE,
                snapshot=self.runtime.provider_snapshot,
                test=test,
            )
        )


# ---------------------------------------------------------------- module hooks


async def async_setup_reporting(
    hass: HomeAssistant, entry: PowerOutageConfigEntry, runtime: RuntimeData
) -> Callable[[], None] | None:
    """Start daily reporting for one entry (T-01 hook)."""
    if not is_valid_webhook(str(runtime.settings.get(CONF_WEBHOOK_URL) or "")):
        _LOGGER.warning("Discord reporting for %s is off: the webhook is invalid", entry.entry_id)
        return None
    scheduler = ReportScheduler(hass, entry, runtime)
    schedulers = hass.data.setdefault(DATA_REPORTING, {})
    schedulers[entry.entry_id] = scheduler
    scheduler.async_start()

    @callback
    def _unload() -> None:
        scheduler.async_stop()
        if schedulers.get(entry.entry_id) is scheduler:
            schedulers.pop(entry.entry_id)

    return _unload


async def async_send_report(hass: HomeAssistant, entry: PowerOutageConfigEntry, mode: str) -> None:
    """Send a report now (``send_report`` action)."""
    if mode not in REPORT_MODES:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_mode")
    scheduler = hass.data.get(DATA_REPORTING, {}).get(entry.entry_id)
    if scheduler is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="reporting_unavailable"
        )
    await scheduler.async_send("test" if mode == "test" else "production")
