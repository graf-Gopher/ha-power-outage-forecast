"""42-day profile of the engine (F09): records time, memory and event count."""

from __future__ import annotations

import time
import tracemalloc
from datetime import UTC, datetime, timedelta

from custom_components.power_outage_forecast.forecast import build_matrix
from custom_components.power_outage_forecast.models import GridState, Transition

STATES = (GridState.GRID, GridState.OUTAGE, GridState.UNKNOWN)


def test_profile_42_days_dense_history(capsys: object) -> None:
    now = datetime(2027, 3, 29, 12, 0, tzinfo=UTC)
    moment = now - timedelta(days=43)
    transitions: list[Transition] = []
    step = 0
    while moment < now:  # deterministic dense pattern, no randomness needed
        transitions.append(Transition(moment, STATES[(step * 31) % 3]))
        moment += timedelta(seconds=60 + (step * 7919) % 1741)
        step += 1

    tracemalloc.start()
    started = time.perf_counter()
    result = build_matrix(
        transitions, now=now, tz_name="Europe/Kyiv", window_days=42, source_entity_id="x.y"
    )
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    print(
        f"profile: events={len(transitions)} elapsed_s={elapsed:.3f} peak_kib={peak / 1024:.0f} "
        f"observed_slots={result.coverage.observed_slots}"
    )
    assert result.coverage.observed_slots > 300
    assert elapsed < 5
    assert peak < 50 * 1024 * 1024
