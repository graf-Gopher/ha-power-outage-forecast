"""Provider contract shared by optional schedule adapters.

A provider never mutates the historical forecast matrix: it only supplies a
``ProviderSnapshot`` that is shown next to it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

# The only provider error codes that may be shown in entities and diagnostics.
PROVIDER_ERROR_CODES: frozenset[str] = frozenset(
    {
        "provider_error",
        "provider_unavailable",
        "provider_not_installed",
        "provider_entry_not_loaded",
        "provider_entry_not_found",
        "provider_invalid_response",
        "provider_schema_changed",
        "provider_no_groups",
        "provider_group_missing",
        "provider_multiple_groups",
        "provider_schedule_hidden",
        "provider_rate_limited",
        "provider_timeout",
        "provider_offline",
    }
)


def safe_error(code: str | None) -> str | None:
    """Return ``code`` only when it is a known provider error code.

    Free text could contain an address or a URL, so any other value is shown as
    ``provider_error``.
    """
    if code is None:
        return None
    return code if code in PROVIDER_ERROR_CODES else "provider_error"


class SlotStatus(StrEnum):
    """Provider status of one 30-minute slot."""

    SCHEDULED_OFF = "scheduled_off"
    POSSIBLE_OFF = "possible_off"
    SCHEDULED_ON = "scheduled_on"
    UNKNOWN = "unknown"


class ScheduleSource(StrEnum):
    """Which provider schedule a day comes from."""

    DAILY = "daily"
    WEEKLY = "weekly"
    NONE = "none"


class ProviderOrigin(StrEnum):
    """Where the provider got its data."""

    DTEK = "dtek"
    MIRROR = "mirror"
    STORAGE = "storage"


@dataclass(frozen=True, slots=True)
class ProviderDay:
    """One provider date with 48 slot statuses."""

    date: date
    source: ScheduleSource
    slots: tuple[SlotStatus, ...]

    def as_dict(self) -> dict[str, Any]:
        """Serialise to plain JSON types."""
        return {
            "date": self.date.isoformat(),
            "source": self.source.value,
            "slots": [s.value for s in self.slots],
        }


@dataclass(frozen=True, slots=True)
class AddressOutage:
    """An address-level emergency or planned notice (no address fields)."""

    kind: str
    start: datetime | None
    end: datetime | None


@dataclass(frozen=True, slots=True)
class ProviderSnapshot:
    """Normalised provider state for one config entry."""

    provider: str
    entry_id: str
    group: str | None
    origin: ProviderOrigin | None
    days: tuple[ProviderDay, ...]
    publication: dict[str, bool | None] = field(default_factory=dict)
    last_success: datetime | None = None
    stale: bool = True
    external_operator: bool = False
    address_outage: AddressOutage | None = None
    error: str | None = None

    def mark_stale(self, error: str | None = None) -> ProviderSnapshot:
        """Return a copy marked stale, keeping last-good data."""
        return ProviderSnapshot(
            provider=self.provider,
            entry_id=self.entry_id,
            group=self.group,
            origin=self.origin,
            days=self.days,
            publication=dict(self.publication),
            last_success=self.last_success,
            stale=True,
            external_operator=self.external_operator,
            address_outage=self.address_outage,
            error=error or self.error,
        )
