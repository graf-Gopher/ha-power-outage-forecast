"""Discord report composition: wording, layout and Discord limits (no I/O)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .forecast import day_categories
from .models import Category, ForecastMatrix, GridState, slot_time
from .providers.base import ProviderDay, ProviderSnapshot, ScheduleSource, SlotStatus, safe_error
from .report_strings import strings

# Discord webhook limits (https://discord.com/developers/docs/resources/message).
LIMIT_CONTENT = 2000
LIMIT_EMBEDS = 10
LIMIT_FIELDS = 25
LIMIT_TITLE = 256
LIMIT_FIELD_NAME = 256
LIMIT_FIELD_VALUE = 1024
LIMIT_DESCRIPTION = 4096
LIMIT_TOTAL = 6000
# A list longer than this is replaced by a count and duration summary.
LIST_BUDGET = 300

COLOR_REPORT = 0x2B6CB0
COLOR_WARNING = 0xD69E2E


@dataclass(frozen=True, slots=True)
class ReportInput:
    """Everything a report shows; built from runtime state, composed without I/O."""

    name: str
    now: datetime
    tz: ZoneInfo
    language: str
    grid: GridState
    matrix: ForecastMatrix | None
    forecast_stale: bool
    provider_configured: bool
    snapshot: ProviderSnapshot | None
    test: bool = False


def _runs(flags: Sequence[bool]) -> list[tuple[int, int]]:
    """Contiguous [start, end) slot ranges where ``flags`` is true."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, flag in enumerate([*flags, False]):
        if flag and start is None:
            start = index
        elif not flag and start is not None:
            runs.append((start, index))
            start = None
    return runs


def _duration(slots: int, s: dict[str, str]) -> str:
    minutes = slots * 30
    return s["hours"].format(h=minutes // 60, m=minutes % 60)


def _items(runs: list[tuple[int, int]], s: dict[str, str], detail: bool) -> str:
    """Interval list, or a summary that keeps the count, total and span."""
    if not runs:
        return s["none"]
    text = ", ".join(f"{slot_time(a)}–{slot_time(b)}" for a, b in runs)
    if len(runs) == 1 or (detail and len(text) <= LIST_BUDGET):
        return text
    return s["summary"].format(
        count=len(runs),
        duration=_duration(sum(b - a for a, b in runs), s),
        first=slot_time(runs[0][0]),
        last=slot_time(runs[-1][1]),
    )


def _day(snapshot: ProviderSnapshot | None, day: date) -> ProviderDay | None:
    if snapshot is None:
        return None
    return next((d for d in snapshot.days if d.date == day), None)


def _provider_day_value(day: ProviderDay | None, s: dict[str, str], detail: bool) -> str:
    if day is None or day.source is ScheduleSource.NONE:
        return s["source_none"]
    off = [slot is SlotStatus.SCHEDULED_OFF for slot in day.slots]
    possible = [slot is SlotStatus.POSSIBLE_OFF for slot in day.slots]
    return "\n".join(
        (
            s[f"source_{day.source.value}"],
            s["confirmed"].format(items=_items(_runs(off), s, detail)),
            s["possible"].format(items=_items(_runs(possible), s, detail)),
            s["planned"].format(duration=_duration(sum(off), s)),
        )
    )


def _local(moment: datetime | None, tz: ZoneInfo, s: dict[str, str]) -> str:
    if moment is None:
        return s["unknown_time"]
    return moment.astimezone(tz).strftime("%d.%m %H:%M")


def _provider_value(data: ReportInput, s: dict[str, str]) -> str:
    if not data.provider_configured:
        return s["provider_none"]
    snap = data.snapshot
    if snap is None:
        return s["provider_missing"]
    updated = _local(snap.last_success, data.tz, s) if snap.last_success else s["provider_never"]
    lines = [s["provider_line"].format(group=snap.group or "?", updated=updated)]
    if snap.stale:
        lines.append(s["provider_stale"])
    error = safe_error(snap.error)
    if error:
        lines.append(s["provider_error"].format(code=error))
    return "\n".join(lines)


def _history_value(categories: tuple[Category, ...] | None, s: dict[str, str], detail: bool) -> str:
    if categories is None:
        return s["history_none"]
    high = _runs([c is Category.HIGH for c in categories])
    variable = _runs([c is Category.VARIABLE for c in categories])
    lines = [
        s["history_high"].format(items=_items(high, s, detail)),
        s["history_variable"].format(items=_items(variable, s, detail)),
    ]
    unknown = sum(c is Category.UNKNOWN for c in categories)
    if unknown:
        lines.append(s["history_unknown_slots"].format(duration=_duration(unknown, s)))
    return "\n".join(lines)


def _discrepancy_value(
    day: ProviderDay | None,
    categories: tuple[Category, ...] | None,
    s: dict[str, str],
    detail: bool,
) -> str | None:
    """Current daily schedule against history; ``None`` when either is missing."""
    if day is None or day.source is not ScheduleSource.DAILY or categories is None:
        return None
    pairs = list(zip(day.slots, categories, strict=False))
    off_low = _runs([p is SlotStatus.SCHEDULED_OFF and c is Category.LOW for p, c in pairs])
    on_high = _runs([p is SlotStatus.SCHEDULED_ON and c is Category.HIGH for p, c in pairs])
    if not off_low and not on_high:
        return s["discrepancy_none"]
    return "\n".join(
        (
            s["discrepancy_off_low"].format(items=_items(off_low, s, detail)),
            s["discrepancy_on_high"].format(items=_items(on_high, s, detail)),
        )
    )


def _warnings(data: ReportInput, categories: tuple[Category, ...] | None) -> list[str]:
    """Warning keys, in order, without duplicates."""
    keys: list[str] = []
    if data.matrix is None:
        keys.append("warn_no_history")
    else:
        keys.extend(f"warn_{code}" for code in data.matrix.coverage.warnings)
        if categories and any(c is Category.UNKNOWN for c in categories):
            keys.append("warn_low_samples")
    if data.forecast_stale:
        keys.append("warn_forecast_stale")
    if data.provider_configured:
        keys.extend(_provider_warnings(data))
    return list(dict.fromkeys(keys))


def _provider_warnings(data: ReportInput) -> list[str]:
    snap = data.snapshot
    if snap is None or not snap.days:
        return ["warn_no_provider_data"]
    keys: list[str] = []
    if snap.stale:
        keys.append("warn_provider_stale")
    if snap.error == "provider_schedule_hidden":
        keys.append("warn_provider_hidden")
    tomorrow = _day(snap, data.now.astimezone(data.tz).date() + timedelta(days=1))
    if tomorrow is not None and tomorrow.source is ScheduleSource.WEEKLY:
        keys.append("warn_possible_only")
    return keys


def _field(name: str, value: str) -> dict[str, Any]:
    return {"name": name[:LIMIT_FIELD_NAME], "value": value, "inline": False}


def _compose(data: ReportInput, detail: bool) -> dict[str, Any]:
    s = strings(data.language)
    local = data.now.astimezone(data.tz)
    today, tomorrow = local.date(), local.date() + timedelta(days=1)
    categories = day_categories(data.matrix, today.weekday()) if data.matrix else None
    today_day, tomorrow_day = _day(data.snapshot, today), _day(data.snapshot, tomorrow)

    fields = [
        _field(s["grid"], s[f"grid_{data.grid.value}"]),
        _field(s["provider"], _provider_value(data, s)),
    ]
    if data.provider_configured:
        fields.append(
            _field(
                s["today"].format(date=today.strftime("%d.%m")),
                _provider_day_value(today_day, s, detail),
            )
        )
        fields.append(
            _field(
                s["tomorrow"].format(date=tomorrow.strftime("%d.%m")),
                _provider_day_value(tomorrow_day, s, detail),
            )
        )
    fields.append(_field(s["history"], _history_value(categories, s, detail)))
    discrepancy = _discrepancy_value(today_day, categories, s, detail)
    if discrepancy is not None:
        fields.append(_field(s["discrepancy"], discrepancy))
    notice = data.snapshot.address_outage if data.snapshot else None
    if notice is not None:
        line = s["address_line"].format(
            kind=notice.kind,
            start=_local(notice.start, data.tz, s),
            end=_local(notice.end, data.tz, s),
        )
        fields.append(_field(s["address"], line))

    title = s["title_test" if data.test else "title"].format(name=data.name)
    embeds: list[dict[str, Any]] = [
        {
            "title": title[:LIMIT_TITLE],
            "description": s["generated"].format(time=local.strftime("%Y-%m-%d %H:%M %Z")),
            "color": COLOR_REPORT,
            "fields": fields,
        }
    ]
    warnings = _warnings(data, categories)
    if warnings:
        embeds.append(
            {
                "title": s["warnings"],
                "description": "\n".join(f"⚠️ {s[key]}" for key in warnings if key in s),
                "color": COLOR_WARNING,
            }
        )
    return {"embeds": embeds, "allowed_mentions": {"parse": []}}


def _embed_problems(embed: dict[str, Any]) -> tuple[list[str], int]:
    """Limits one embed breaks, and its character count."""
    problems: list[str] = []
    title, description = embed.get("title", ""), embed.get("description", "")
    fields = embed.get("fields", [])
    if len(title) > LIMIT_TITLE or len(description) > LIMIT_DESCRIPTION:
        problems.append("embed_text")
    if len(fields) > LIMIT_FIELDS:
        problems.append("fields")
    size = len(title) + len(description)
    for item in fields:
        name, value = item["name"], item["value"]
        if len(name) > LIMIT_FIELD_NAME or len(value) > LIMIT_FIELD_VALUE:
            problems.append("field_text")
        if not name or not value:
            problems.append("field_empty")
        size += len(name) + len(value)
    return problems, size


def payload_problems(payload: dict[str, Any]) -> list[str]:
    """Every Discord webhook limit the payload breaks (empty when valid)."""
    problems: list[str] = []
    if len(payload.get("content") or "") > LIMIT_CONTENT:
        problems.append("content")
    embeds = payload.get("embeds", [])
    if len(embeds) > LIMIT_EMBEDS:
        problems.append("embeds")
    total = 0
    for embed in embeds:
        found, size = _embed_problems(embed)
        problems.extend(found)
        total += size
    if total > LIMIT_TOTAL:
        problems.append("total")
    return problems


def build_payload(data: ReportInput) -> dict[str, Any]:
    """Compose a report within every Discord limit.

    Interval lists are summarised when the detailed report does not fit;
    warnings are never shortened or dropped.
    """
    payload = _compose(data, detail=True)
    if payload_problems(payload):
        payload = _compose(data, detail=False)
    problems = payload_problems(payload)
    if problems:
        raise ValueError(f"report exceeds Discord limits: {', '.join(problems)}")
    return payload
