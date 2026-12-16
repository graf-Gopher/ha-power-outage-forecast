"""Report wording for Discord, in English and Ukrainian.

Kept apart from Home Assistant translations: these strings are sent to Discord,
not shown in the Home Assistant UI.
"""

from __future__ import annotations

from typing import Final

from .const import LANGUAGE_EN, LANGUAGE_UK

STRINGS: Final[dict[str, dict[str, str]]] = {
    LANGUAGE_EN: {
        "title": "Power outage forecast: {name}",
        "title_test": "TEST · Power outage forecast: {name}",
        "generated": "Report time: {time}",
        "grid": "Grid now",
        "grid_grid": "power on",
        "grid_outage": "no power",
        "grid_unknown": "unknown",
        "provider": "DTEK schedule",
        "provider_none": "no provider configured",
        "provider_missing": "no provider data yet",
        "provider_line": "group {group}, updated {updated}",
        "provider_never": "never",
        "provider_stale": "stale",
        "provider_error": "error: {code}",
        "today": "Today {date}",
        "tomorrow": "Tomorrow {date}",
        "confirmed": "Confirmed: {items}",
        "possible": "Possible: {items}",
        "planned": "Planned off: {duration}",
        "none": "none",
        "source_daily": "daily schedule",
        "source_weekly": "weekly schedule (possible only)",
        "source_none": "schedule unknown",
        "summary": "{count} intervals, {duration} in total, {first}–{last}",
        "history": "History today",
        "history_high": "High: {items}",
        "history_variable": "Variable: {items}",
        "history_unknown_slots": "No data for {duration} of the day",
        "history_none": "no forecast yet",
        "discrepancy": "Daily schedule vs history",
        "discrepancy_off_low": "Off where history is Low: {items}",
        "discrepancy_on_high": "Power where history is High: {items}",
        "discrepancy_none": "no differences",
        "address": "Address notice",
        "address_line": "{kind}: {start} – {end}",
        "warnings": "Warnings",
        "warn_no_history": "No grid history yet: the historical forecast is empty.",
        "warn_history_shorter_than_window": "History is shorter than the forecast window.",
        "warn_timezone_offset_not_half_hour": "The timezone offset is not a whole half hour.",
        "warn_low_samples": "Some slots have too few samples to classify.",
        "warn_forecast_stale": "The historical forecast is stale.",
        "warn_provider_stale": "The DTEK schedule is stale; last known data is shown.",
        "warn_provider_hidden": "DTEK hides today's or tomorrow's schedule.",
        "warn_no_provider_data": "No DTEK schedule is available.",
        "warn_possible_only": (
            "Tomorrow uses the weekly schedule: outages are possible, not confirmed."
        ),
        "hours": "{h} h {m:02d} min",
        "unknown_time": "?",
    },
    LANGUAGE_UK: {
        "title": "Прогноз відключень: {name}",
        "title_test": "ТЕСТ · Прогноз відключень: {name}",
        "generated": "Час звіту: {time}",
        "grid": "Мережа зараз",
        "grid_grid": "світло є",
        "grid_outage": "світла немає",
        "grid_unknown": "невідомо",
        "provider": "Графік ДТЕК",
        "provider_none": "провайдер не налаштовано",
        "provider_missing": "даних провайдера ще немає",
        "provider_line": "черга {group}, оновлено {updated}",
        "provider_never": "ніколи",
        "provider_stale": "застарілий",
        "provider_error": "помилка: {code}",
        "today": "Сьогодні {date}",
        "tomorrow": "Завтра {date}",
        "confirmed": "Підтверджені: {items}",
        "possible": "Можливі: {items}",
        "planned": "Заплановано без світла: {duration}",
        "none": "немає",
        "source_daily": "добовий графік",
        "source_weekly": "тижневий графік (лише можливі)",
        "source_none": "графік невідомий",
        "summary": "{count} інтервалів, разом {duration}, {first}–{last}",
        "history": "Історія на сьогодні",
        "history_high": "High: {items}",
        "history_variable": "Variable: {items}",
        "history_unknown_slots": "Немає даних для {duration} доби",
        "history_none": "прогнозу ще немає",
        "discrepancy": "Добовий графік проти історії",
        "discrepancy_off_low": "Відключення, де історія Low: {items}",
        "discrepancy_on_high": "Світло, де історія High: {items}",
        "discrepancy_none": "розбіжностей немає",
        "address": "Повідомлення за адресою",
        "address_line": "{kind}: {start} – {end}",
        "warnings": "Попередження",
        "warn_no_history": "Історії мережі ще немає: історичний прогноз порожній.",
        "warn_history_shorter_than_window": "Історія коротша за вікно прогнозу.",
        "warn_timezone_offset_not_half_hour": "Зсув часового поясу не кратний пів години.",
        "warn_low_samples": "Для частини слотів замало вибірки, щоб їх класифікувати.",
        "warn_forecast_stale": "Історичний прогноз застарів.",
        "warn_provider_stale": "Графік ДТЕК застарів; показано останні відомі дані.",
        "warn_provider_hidden": "ДТЕК приховує графік на сьогодні чи завтра.",
        "warn_no_provider_data": "Графік ДТЕК недоступний.",
        "warn_possible_only": (
            "На завтра лише тижневий графік: відключення можливі, не підтверджені."
        ),
        "hours": "{h} год {m:02d} хв",
        "unknown_time": "?",
    },
}


def strings(language: str) -> dict[str, str]:
    """Strings for ``language``; unknown languages fall back to Ukrainian."""
    return STRINGS.get(language, STRINGS[LANGUAGE_UK])
