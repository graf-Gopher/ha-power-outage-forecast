"""Recorder adapter: reads the state history of one entity."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.recorder import get_instance, history
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, State

from .const import POLARITY_ON_IS_GRID
from .models import GridState, Transition


def map_state(raw: str, polarity: str) -> GridState:
    """Map a raw binary state to grid/outage; anything else is unknown."""
    if raw not in (STATE_ON, STATE_OFF):
        return GridState.UNKNOWN
    is_on = raw == STATE_ON
    grid = is_on if polarity == POLARITY_ON_IS_GRID else not is_on
    return GridState.GRID if grid else GridState.OUTAGE


def to_transitions(states: list[State], polarity: str) -> list[Transition]:
    """Convert recorder states to transitions in UTC."""
    return [Transition(state.last_changed, map_state(state.state, polarity)) for state in states]


async def async_fetch_transitions(
    hass: HomeAssistant,
    entity_id: str,
    polarity: str,
    start: datetime,
    end: datetime,
) -> list[Transition]:
    """Read state changes in [start, end) including the state at ``start``.

    Runs in the recorder database executor so the event loop is never blocked.
    """
    result = await get_instance(hass).async_add_executor_job(_read, hass, entity_id, start, end)
    return to_transitions(result, polarity)


def _read(hass: HomeAssistant, entity_id: str, start: datetime, end: datetime) -> list[State]:
    states = history.state_changes_during_period(
        hass,
        start,
        end,
        entity_id=entity_id,
        no_attributes=True,
        include_start_time_state=True,
    )
    return list(states.get(entity_id.lower(), []))
