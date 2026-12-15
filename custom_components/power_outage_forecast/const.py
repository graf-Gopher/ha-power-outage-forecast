"""Constants for Power Outage Forecast."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "power_outage_forecast"

CONF_NAME: Final = "name"
CONF_SOURCE_ENTITY: Final = "source_entity_id"
CONF_POLARITY: Final = "polarity"
CONF_HISTORY_DAYS: Final = "history_days"
CONF_TIMEZONE: Final = "timezone"
CONF_PROVIDER: Final = "provider"
CONF_PROVIDER_ENTRY_ID: Final = "provider_entry_id"
CONF_PROVIDER_GROUP: Final = "provider_group"
CONF_STALE_MINUTES: Final = "stale_after_minutes"
CONF_WEBHOOK_URL: Final = "discord_webhook_url"
CONF_CLEAR_WEBHOOK: Final = "clear_webhook"
CONF_REPORT_TIME: Final = "report_time"
CONF_LANGUAGE: Final = "language"
CONF_INCLUDE_ADDRESS: Final = "include_address"

POLARITY_ON_IS_GRID: Final = "on_is_grid"
POLARITY_ON_IS_OUTAGE: Final = "on_is_outage"
POLARITIES: Final = [POLARITY_ON_IS_GRID, POLARITY_ON_IS_OUTAGE]

PROVIDER_NONE: Final = "none"
PROVIDER_DTEK: Final = "dtek_krem"
PROVIDERS: Final = [PROVIDER_NONE, PROVIDER_DTEK]
PROVIDER_DOMAIN_DTEK: Final = "dtek_krem_outages"

LANGUAGE_UK: Final = "uk"
LANGUAGE_EN: Final = "en"
LANGUAGES: Final = [LANGUAGE_UK, LANGUAGE_EN]

DEFAULT_HISTORY_DAYS: Final = 42
MIN_HISTORY_DAYS: Final = 1
MAX_HISTORY_DAYS: Final = 365
DEFAULT_STALE_MINUTES: Final = 30
MIN_STALE_MINUTES: Final = 1
MAX_STALE_MINUTES: Final = 1440
DEFAULT_REPORT_TIME: Final = "07:05:00"
DEFAULT_LANGUAGE: Final = LANGUAGE_UK

RESTORE_STABLE_SECONDS: Final = 30
# Checked every quarter hour so zones with +HH:15/+HH:45 offsets refresh on their local half-hour.
REFRESH_MINUTES: Final = (0, 15, 30, 45)
REFRESH_SECOND: Final = 5

STORAGE_VERSION: Final = 1
STORAGE_MINOR_VERSION: Final = 1

SERVICE_REFRESH: Final = "refresh"
SERVICE_SEND_REPORT: Final = "send_report"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_MODE: Final = "mode"
REPORT_MODES: Final = ["test", "production"]

# Settings that change the meaning of stored history: changing any invalidates the forecast.
SIGNATURE_KEYS: Final = (CONF_SOURCE_ENTITY, CONF_POLARITY, CONF_TIMEZONE, CONF_HISTORY_DAYS)

# Never exported to diagnostics, logs or frontend payloads.
REDACT_KEYS: Final = {CONF_WEBHOOK_URL, "address", "street", "house", "settlement"}

SIGNAL_UPDATED: Final = f"{DOMAIN}_updated_{{entry_id}}"
