"""Discord reporting: deliver, schedule, retry and dedupe.

Loaded only through ``hooks``: the core keeps working without this module.
The webhook URL contains a secret token: it is never logged, stored outside the
config entry or put into an exception message.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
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
# A 429 wait longer than this is treated as this (and never overflows a datetime).
MAX_RETRY_AFTER_SECONDS = 86400
LOOKAHEAD_DAYS = 3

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


def _seconds(value: Any) -> float | None:
    """A finite, non-negative wait clamped to one day, or ``None``."""
    if isinstance(value, bool):
        return None
    try:
        seconds = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


async def _retry_after(response: aiohttp.ClientResponse) -> float | None:
    """Seconds to wait from a 429 body (``retry_after``) or ``Retry-After`` header."""
    try:
        body = await response.json(content_type=None)
    except ValueError, aiohttp.ClientError:
        body = None
    seconds = _seconds(body.get("retry_after")) if isinstance(body, dict) else None
    if seconds is None:
        seconds = _seconds(response.headers.get("Retry-After"))
    return seconds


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
    rate_limited_until: datetime | None = None
    blocked_date: date | None = None
    blocked_key: str | None = None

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
                not_before=_datetime(raw.get("not_before")),
                rate_limited_until=_datetime(raw.get("rate_limited_until")),
                blocked_date=(
                    date.fromisoformat(raw["blocked_date"]) if raw.get("blocked_date") else None
                ),
                blocked_key=str(raw["blocked_key"]) if raw.get("blocked_key") else None,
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
            "rate_limited_until": (
                self.rate_limited_until.isoformat() if self.rate_limited_until else None
            ),
            "blocked_date": self.blocked_date.isoformat() if self.blocked_date else None,
            "blocked_key": self.blocked_key,
        }

    def attempts_on(self, day: date) -> int:
        """Scheduled attempts already made on local date ``day``."""
        return self.attempts if self.attempt_date == day else 0

    def due_on(self, day: date, webhook_key: str) -> bool:
        """Whether a scheduled report may still be sent on local date ``day``."""
        blocked = self.blocked_date == day and self.blocked_key == webhook_key
        return self.sent_date != day and not blocked and self.attempts_on(day) < MAX_ATTEMPTS


def _datetime(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def webhook_key(url: str) -> str:
    """Short one-way fingerprint of the webhook, so a new webhook lifts a block."""
    return hashlib.sha256(url.strip().encode()).hexdigest()[:16]


def local_instant(day: date, at: time, tz: ZoneInfo) -> datetime:
    """UTC instant of local ``day`` + ``at``; a time skipped by DST moves forward."""
    return datetime.combine(day, at, tzinfo=tz).astimezone(UTC)


def window(day: date, report_time: time, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Send window of local ``day``.

    From the report time until 12:00. A report time of 12:00 or later gets one
    attempt and no retries, so no retry ever happens after 12:00.
    """
    start = local_instant(day, report_time, tz)
    if report_time < RETRY_CUTOFF:
        return start, local_instant(day, RETRY_CUTOFF, tz)
    return start, start + RETRY_INTERVAL


def next_attempt(
    now: datetime, tz: ZoneInfo, report_time: time, state: ReportState, key: str
) -> datetime:
    """When the scheduler should next try to send.

    The first instant, from today on, inside a day's window that respects the
    retry spacing and any Discord rate limit. Never a previous day.
    """
    today = now.astimezone(tz).date()
    floor = max(now, state.rate_limited_until or now)
    for offset in range(LOOKAHEAD_DAYS):
        day = today + timedelta(days=offset)
        if not state.due_on(day, key):
            continue
        start, end = window(day, report_time, tz)
        candidate = max(floor, start)
        if state.not_before is not None and state.attempt_date == day:
            candidate = max(candidate, state.not_before)
        if candidate < end:
            return candidate
    return window(today + timedelta(days=LOOKAHEAD_DAYS), report_time, tz)[0]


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
        self._earliest: datetime | None = None
        self._stopped = False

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
        """Cancel timers (entry unload); a request still in flight never re-arms them."""
        self._stopped = True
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
        if self._stopped:
            return
        now = dt_util.utcnow()
        when = next_attempt(now, self.tz, self.report_time, self.state(), self._key)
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
        except Exception as err:  # never re-arm a failing attempt at once
            _LOGGER.warning("Discord report for %s hit %s", self.entry.entry_id, type(err).__name__)
            self._earliest = dt_util.utcnow() + RETRY_INTERVAL
        finally:
            self._schedule()

    async def async_attempt(self) -> None:
        """One scheduled production attempt, if the report is still due."""
        async with self.lock:
            now = dt_util.utcnow()
            tz = self.tz
            today = now.astimezone(tz).date()
            state = self.state()
            if next_attempt(now, tz, self.report_time, state, self._key) > now:
                return
            # Saved before the request: a restart mid-request keeps the spacing and the limit.
            state.attempts = state.attempts_on(today) + 1
            state.attempt_date = today
            state.not_before = now + RETRY_INTERVAL
            await self._async_save(state)
            try:
                await async_post(self.hass, self._webhook, self.payload(now, test=False))
            except DeliveryError as err:
                self._handle_failure(err, state, now, today)
            except Exception as err:  # e.g. a report that cannot be composed
                self._block(state, today, type(err).__name__)
            else:
                state.sent_date = today
                state.not_before = None
                _LOGGER.debug("Daily report for %s sent", self.entry.entry_id)
            await self._async_save(state)

    def _handle_failure(
        self, err: DeliveryError, state: ReportState, now: datetime, today: date
    ) -> None:
        self._note_rate_limit(err, state, now)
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
        self._block(state, today, err.code)

    def _block(self, state: ReportState, today: date, code: str) -> None:
        state.blocked_date = today
        state.blocked_key = self._key
        _LOGGER.warning(
            "Discord report for %s failed (%s); no more attempts today", self.entry.entry_id, code
        )

    @staticmethod
    def _note_rate_limit(err: DeliveryError, state: ReportState, now: datetime) -> bool:
        """Remember a 429 for every later send: Discord's wait, at least 15 minutes."""
        if err.code != "http_429":
            return False
        wait = max(RETRY_INTERVAL, timedelta(seconds=err.retry_after or 0))
        state.rate_limited_until = now + wait
        return True

    async def async_send(self, mode: Mode) -> None:
        """Manual send. ``test`` never changes the daily dedupe; ``production`` does on 2xx."""
        async with self.lock:
            now = dt_util.utcnow()
            state = self.state()
            if state.rate_limited_until is not None and now < state.rate_limited_until:
                raise HomeAssistantError(
                    "Discord rate limit: try again after "
                    f"{state.rate_limited_until.astimezone(self.tz).isoformat()}"
                )
            try:
                payload = self.payload(now, test=mode == "test")
            except Exception as err:  # never leak composition details
                raise HomeAssistantError(
                    f"Discord report could not be built ({type(err).__name__})"
                ) from None
            try:
                await async_post(self.hass, self._webhook, payload)
            except DeliveryError as err:
                if self._note_rate_limit(err, state, now):
                    await self._async_save(state)
                raise HomeAssistantError(f"Discord report was not delivered ({err.code})") from None
            if mode == "production":
                state.sent_date = now.astimezone(self.tz).date()
                state.not_before = None
                await self._async_save(state)
        if mode == "production" and self._timer is not None:
            self._schedule()

    @property
    def _key(self) -> str:
        return webhook_key(self._webhook)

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


# The core awaits this hook (T-01 contract), so it stays a coroutine.
async def async_setup_reporting(  # NOSONAR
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
