"""Report composition: content, languages, Discord limits (no I/O)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from custom_components.power_outage_forecast import report_compose
from custom_components.power_outage_forecast.forecast import build_matrix
from custom_components.power_outage_forecast.models import ForecastMatrix, GridState
from custom_components.power_outage_forecast.providers.base import (
    AddressOutage,
    ProviderDay,
    ProviderOrigin,
    ProviderSnapshot,
    ScheduleSource,
    SlotStatus,
)
from custom_components.power_outage_forecast.report_compose import (
    LIMIT_FIELD_VALUE,
    LIMIT_TOTAL,
    ReportInput,
    build_payload,
    payload_problems,
)
from custom_components.power_outage_forecast.report_strings import STRINGS

from .conftest import KYIV, NOW, weekly_high_transitions

FIXTURE = Path(__file__).parent / "fixtures" / "report_fragmented.json"
TODAY = NOW.astimezone(KYIV).date()
CHARS = {"0": SlotStatus.SCHEDULED_OFF, "?": SlotStatus.POSSIBLE_OFF, "1": SlotStatus.SCHEDULED_ON}


def matrix() -> ForecastMatrix:
    """Mondays 10:00-11:00 High, Low otherwise."""
    return build_matrix(
        weekly_high_transitions(),
        now=NOW,
        tz_name="Europe/Kyiv",
        window_days=42,
        source_entity_id="binary_sensor.grid_a",
    )


def day(on: date, source: ScheduleSource, chars: str) -> ProviderDay:
    return ProviderDay(on, source, tuple(CHARS[c] for c in chars))


def snapshot(*days: ProviderDay, **kwargs: Any) -> ProviderSnapshot:
    values: dict[str, Any] = {
        "provider": "dtek_krem",
        "entry_id": "provider-entry",
        "group": "GPV9.9",
        "origin": ProviderOrigin.DTEK,
        "days": days,
        "last_success": NOW - timedelta(minutes=3),
        "stale": False,
    }
    values.update(kwargs)
    return ProviderSnapshot(**values)


def report(**kwargs: Any) -> ReportInput:
    values: dict[str, Any] = {
        "name": "Home A",
        "now": NOW,
        "tz": KYIV,
        "language": "en",
        "grid": GridState.GRID,
        "matrix": matrix(),
        "forecast_stale": False,
        "provider_configured": True,
        "snapshot": None,
    }
    values.update(kwargs)
    return ReportInput(**values)


def fields(payload: dict[str, Any]) -> dict[str, str]:
    return {f["name"]: f["value"] for f in payload["embeds"][0]["fields"]}


def warnings(payload: dict[str, Any]) -> str:
    return payload["embeds"][1]["description"] if len(payload["embeds"]) > 1 else ""


def fragmented() -> ProviderSnapshot:
    raw = json.loads(FIXTURE.read_text())
    return snapshot(
        day(TODAY, ScheduleSource.DAILY, raw["days"]["today"]["slots"]),
        day(TODAY + timedelta(days=1), ScheduleSource.WEEKLY, raw["days"]["tomorrow"]["slots"]),
        stale=True,
        error="provider_schedule_hidden",
    )


def test_fragmented_schedule_fits_limits_and_keeps_warnings() -> None:
    payload = build_payload(report(snapshot=fragmented()))
    assert payload_problems(payload) == []
    values = fields(payload)
    today = values["Today 29.03"]
    assert "24 intervals, 12 h 00 min in total, 00:00–23:30" in today
    assert "Planned off: 12 h 00 min" in today
    assert values["Tomorrow 30.03"].count("–") == 16  # short enough to list in full
    assert "weekly schedule (possible only)" in values["Tomorrow 30.03"]
    text = warnings(payload)
    for key in ("warn_provider_stale", "warn_provider_hidden", "warn_possible_only"):
        assert STRINGS["en"][key] in text
    assert sum(len(v) for v in values.values()) < LIMIT_TOTAL
    assert all(len(v) <= LIMIT_FIELD_VALUE for v in values.values())


def test_short_lists_are_listed_in_full() -> None:
    snap = snapshot(day(TODAY, ScheduleSource.DAILY, "1" * 20 + "00" + "1" * 10 + "??" + "1" * 14))
    values = fields(build_payload(report(snapshot=snap)))
    assert "Confirmed: 10:00–11:00" in values["Today 29.03"]
    assert "Possible: 16:00–17:00" in values["Today 29.03"]
    assert values["DTEK schedule"] == "group GPV9.9, updated 29.03 08:57"


def test_missing_provider_and_history_still_reports() -> None:
    payload = build_payload(report(matrix=None, snapshot=None, forecast_stale=True))
    values = fields(payload)
    assert values["DTEK schedule"] == "no provider data yet"
    assert values["Today 29.03"] == "schedule unknown"
    assert values["History today"] == "no forecast yet"
    text = warnings(payload)
    for key in ("warn_no_history", "warn_forecast_stale", "warn_no_provider_data"):
        assert STRINGS["en"][key] in text


def test_no_provider_configured_has_no_schedule_fields() -> None:
    values = fields(build_payload(report(provider_configured=False)))
    assert values["DTEK schedule"] == "no provider configured"
    assert not any(name.startswith(("Today", "Tomorrow")) for name in values)
    assert "History today" in values


def test_history_ranges_and_discrepancies() -> None:
    # Off 03:00-04:00 where history is Low; power 10:00-11:00 where history is High.
    slots = "1" * 6 + "00" + "1" * 40
    values = fields(
        build_payload(report(snapshot=snapshot(day(TODAY, ScheduleSource.DAILY, slots))))
    )
    assert "High: 10:00–11:00" in values["History today"]
    diff = values["Daily schedule vs history"]
    assert "Off where history is Low: 03:00–04:00" in diff
    assert "Power where history is High: 10:00–11:00" in diff


def test_weekly_today_has_no_discrepancy_field() -> None:
    snap = snapshot(day(TODAY, ScheduleSource.WEEKLY, "?" * 48))
    assert "Daily schedule vs history" not in fields(build_payload(report(snapshot=snap)))


def test_address_notice_without_address() -> None:
    notice = AddressOutage("planned", datetime(2027, 3, 29, 7, 0, tzinfo=UTC), None)
    values = fields(build_payload(report(snapshot=snapshot(address_outage=notice))))
    assert values["Address notice"] == "planned: 29.03 10:00 – ?"


def test_unknown_error_text_is_not_shown() -> None:
    snap = snapshot(error="Kyiv, Some street 1: failed")
    values = fields(build_payload(report(snapshot=snap)))
    assert "error: provider_error" in values["DTEK schedule"]
    assert "street" not in json.dumps(build_payload(report(snapshot=snap)))


@pytest.mark.parametrize(
    ("language", "title"),
    [("en", "Power outage forecast: Home A"), ("uk", "Прогноз відключень: Home A")],
)
def test_report_language(language: str, title: str) -> None:
    payload = build_payload(report(language=language, grid=GridState.OUTAGE))
    assert payload["embeds"][0]["title"] == title
    assert STRINGS[language]["grid_outage"] in fields(payload).values()


def test_unknown_language_falls_back_to_ukrainian() -> None:
    assert build_payload(report(language="xx"))["embeds"][0]["title"].startswith("Прогноз")


def test_test_mode_title() -> None:
    assert build_payload(report(test=True))["embeds"][0]["title"].startswith("TEST")


def test_mentions_are_suppressed() -> None:
    payload = build_payload(report(name="@everyone <@&123456>"))
    assert payload["allowed_mentions"] == {"parse": []}
    assert "content" not in payload


def test_payload_problems_detects_each_limit() -> None:
    field = {"name": "n", "value": "v"}
    assert payload_problems({"content": "x" * 2001, "embeds": []}) == ["content"]
    assert "embeds" in payload_problems({"embeds": [{}] * 11})
    assert "fields" in payload_problems({"embeds": [{"fields": [field] * 26}]})
    assert "field_text" in payload_problems(
        {"embeds": [{"fields": [{"name": "n", "value": "v" * 1025}]}]}
    )
    assert "field_empty" in payload_problems({"embeds": [{"fields": [{"name": "n", "value": ""}]}]})
    assert "embed_text" in payload_problems({"embeds": [{"description": "d" * 4097}]})
    big = {"embeds": [{"description": "d" * 4000}, {"description": "d" * 2001}]}
    assert payload_problems(big) == ["total"]


def test_report_that_cannot_fit_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    huge = {"embeds": [{"description": "d" * 5000}]}
    monkeypatch.setattr(report_compose, "_compose", lambda _data, detail: huge)
    with pytest.raises(ValueError, match="Discord limits"):
        build_payload(report())


def test_long_title_is_cut_to_limit() -> None:
    assert len(build_payload(report(name="x" * 7000))["embeds"][0]["title"]) == 256


def test_too_few_samples_are_reported() -> None:
    short = build_matrix(
        weekly_high_transitions(),
        now=NOW,
        tz_name="Europe/Kyiv",
        window_days=7,
        source_entity_id="binary_sensor.grid_a",
    )
    payload = build_payload(report(matrix=short, provider_configured=False))
    assert "No data for 24 h 00 min of the day" in fields(payload)["History today"]
    assert STRINGS["en"]["warn_low_samples"] in warnings(payload)


def test_single_long_interval_is_never_summarised() -> None:
    snap = snapshot(day(TODAY, ScheduleSource.DAILY, "0" * 48))
    values = fields(build_payload(report(snapshot=snap)))
    assert "Confirmed: 00:00–24:00" in values["Today 29.03"]
