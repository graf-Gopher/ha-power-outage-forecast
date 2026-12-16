"""The browser harness payload is what ``build_payload`` produces for synthetic data (U1, N2).

Regenerate after a payload change: ``UPDATE_FRONTEND_PAYLOAD=1 uv run pytest tests/test_frontend_contract.py``.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.power_outage_forecast.coordinator import STALE_AFTER
from custom_components.power_outage_forecast.forecast import build_matrix
from custom_components.power_outage_forecast.models import (
    ForecastState,
    ForecastStatus,
    GridState,
    Transition,
)
from custom_components.power_outage_forecast.providers.base import (
    AddressOutage,
    ProviderDay,
    ProviderOrigin,
    ProviderSnapshot,
    ScheduleSource,
    SlotStatus,
)
from custom_components.power_outage_forecast.websocket import build_payload

from .conftest import KYIV

PAYLOAD = Path(__file__).parent / "frontend" / "payload.json"
# Monday 2027-03-29 09:10 Kyiv.
NOW = datetime(2027, 3, 29, 6, 10, tzinfo=UTC)
SOURCE = "binary_sensor.synthetic_grid"


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=KYIV).astimezone(UTC)


def synthetic_transitions() -> list[Transition]:
    """Six weeks with every category: an evening High, a Variable morning, unknown Saturday afternoons."""
    events: list[tuple[datetime, GridState]] = [(NOW - timedelta(days=60), GridState.GRID)]
    today = NOW.astimezone(KYIV).date()
    for offset in range(43, 0, -1):
        day = today - timedelta(days=offset)
        if day.weekday() < 5 and day.isocalendar().week % 2 == 0:
            events += [(_at(day, 8), GridState.OUTAGE), (_at(day, 10), GridState.GRID)]
        if day.weekday() == 5:
            events += [(_at(day, 12), GridState.UNKNOWN), (_at(day, 18), GridState.GRID)]
        if day.weekday() == 6 and offset < 8:
            events += [(_at(day, 14), GridState.OUTAGE), (_at(day, 15), GridState.GRID)]
        # Every evening until midnight: the last half-hour ends at 24:00.
        events += [
            (_at(day, 22), GridState.OUTAGE),
            (_at(day + timedelta(days=1), 0), GridState.GRID),
        ]
    return [Transition(at, state) for at, state in sorted(events)]


def synthetic_snapshot() -> ProviderSnapshot:
    today = NOW.astimezone(KYIV).date()

    def day(offset: int, source: ScheduleSource, off: set[int], possible: set[int]) -> ProviderDay:
        statuses = []
        for slot in range(48):
            if source is ScheduleSource.NONE:
                statuses.append(SlotStatus.UNKNOWN)
            elif slot in off:
                statuses.append(SlotStatus.SCHEDULED_OFF)
            elif slot in possible:
                statuses.append(SlotStatus.POSSIBLE_OFF)
            else:
                statuses.append(SlotStatus.SCHEDULED_ON)
        return ProviderDay(today + timedelta(days=offset), source, tuple(statuses))

    evening = set(range(36, 40)) | set(range(44, 48))
    days = [
        day(0, ScheduleSource.DAILY, evening, set()),
        day(1, ScheduleSource.DAILY, set(range(16, 20)) | set(range(44, 48)), {20}),
        *(day(offset, ScheduleSource.WEEKLY, set(), set(range(44, 48))) for offset in range(2, 6)),
        day(6, ScheduleSource.NONE, set(), set()),
    ]
    return ProviderSnapshot(
        provider="dtek_krem",
        entry_id="synthetic_entry",
        group="GPV9.9",
        origin=ProviderOrigin.DTEK,
        days=tuple(days),
        publication={"schedule": True, "daily": True, "weekly": True, "current_outage": False},
        last_success=NOW - timedelta(minutes=4),
        stale=False,
        address_outage=AddressOutage("planned", _at(today, 18), _at(today, 20)),
        error=None,
    )


def synthetic_payload(hass: HomeAssistant) -> dict[str, Any]:
    matrix = build_matrix(
        synthetic_transitions(),
        now=NOW,
        tz_name="Europe/Kyiv",
        window_days=42,
        source_entity_id=SOURCE,
    )
    state = ForecastState(matrix=matrix, status=ForecastStatus.OK, last_success=NOW)
    coordinator = SimpleNamespace(
        data=state,
        effective_status=lambda now: (
            ForecastStatus.STALE if now - NOW > STALE_AFTER else ForecastStatus.OK
        ),
    )
    entry = SimpleNamespace(
        entry_id="synthetic_entry",
        title="Synthetic home",
        runtime_data=SimpleNamespace(
            coordinator=coordinator,
            provider_snapshot=synthetic_snapshot(),
            settings={"source_entity_id": SOURCE, "polarity": "on_is_grid"},
        ),
    )
    return build_payload(hass, entry, NOW)  # type: ignore[arg-type]


async def test_harness_payload_matches_build_payload(hass: HomeAssistant) -> None:
    hass.states.async_set(SOURCE, "on", force_update=True)
    payload = synthetic_payload(hass)
    payload["grid"]["last_changed"] = "2027-03-29T05:40:00+00:00"  # fixed for a stable file

    categories = {
        cell["category"] for day in payload["forecast"]["matrix"]["slots"] for cell in day
    }
    assert categories == {"high", "variable", "low", "unknown"}
    assert payload["forecast"]["matrix"]["slots"][0][47]["category"] == "high"
    assert len(payload["projection"]) == 7
    assert payload["provider"]["comparison"]

    text = json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    if os.environ.get("UPDATE_FRONTEND_PAYLOAD"):
        PAYLOAD.write_text(text, encoding="utf-8")
    assert PAYLOAD.read_text(encoding="utf-8") == text
    assert SOURCE not in text
