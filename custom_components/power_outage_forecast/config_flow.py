"""Config, options and reconfigure flows."""

from __future__ import annotations

from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CLEAR_WEBHOOK,
    CONF_HISTORY_DAYS,
    CONF_INCLUDE_ADDRESS,
    CONF_LANGUAGE,
    CONF_NAME,
    CONF_POLARITY,
    CONF_PROVIDER,
    CONF_PROVIDER_ENTRY_ID,
    CONF_PROVIDER_GROUP,
    CONF_REPORT_TIME,
    CONF_SOURCE_ENTITY,
    CONF_STALE_MINUTES,
    CONF_TIMEZONE,
    CONF_WEBHOOK_URL,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_LANGUAGE,
    DEFAULT_REPORT_TIME,
    DEFAULT_STALE_MINUTES,
    DOMAIN,
    LANGUAGES,
    MAX_HISTORY_DAYS,
    MAX_STALE_MINUTES,
    MIN_HISTORY_DAYS,
    MIN_STALE_MINUTES,
    POLARITIES,
    POLARITY_ON_IS_GRID,
    PROVIDER_DOMAIN_DTEK,
    PROVIDER_NONE,
    PROVIDERS,
)
from .hooks import async_provider_groups
from .validation import is_valid_webhook

CORE_KEYS = (CONF_SOURCE_ENTITY, CONF_POLARITY, CONF_HISTORY_DAYS, CONF_TIMEZONE)


def _core_schema(defaults: dict[str, Any], with_name: bool) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if with_name:
        fields[
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, "Power outage forecast"))
        ] = selector.TextSelector()
    fields.update(
        {
            vol.Required(
                CONF_SOURCE_ENTITY, default=defaults.get(CONF_SOURCE_ENTITY, vol.UNDEFINED)
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain="binary_sensor")),
            vol.Required(
                CONF_POLARITY, default=defaults.get(CONF_POLARITY, POLARITY_ON_IS_GRID)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=POLARITIES, translation_key="polarity")
            ),
            vol.Required(
                CONF_HISTORY_DAYS, default=defaults.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_HISTORY_DAYS,
                    max=MAX_HISTORY_DAYS,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement="d",
                )
            ),
            vol.Required(CONF_TIMEZONE, default=defaults[CONF_TIMEZONE]): selector.TextSelector(),
        }
    )
    return vol.Schema(fields)


def _provider_schema(defaults: dict[str, Any]) -> vol.Schema:
    entry_default = defaults.get(CONF_PROVIDER_ENTRY_ID)
    return vol.Schema(
        {
            vol.Required(
                CONF_PROVIDER, default=defaults.get(CONF_PROVIDER, PROVIDER_NONE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=PROVIDERS, translation_key="provider")
            ),
            vol.Optional(
                CONF_PROVIDER_ENTRY_ID,
                description={"suggested_value": entry_default} if entry_default else None,
            ): selector.ConfigEntrySelector(
                selector.ConfigEntrySelectorConfig(integration=PROVIDER_DOMAIN_DTEK)
            ),
            vol.Required(
                CONF_STALE_MINUTES, default=defaults.get(CONF_STALE_MINUTES, DEFAULT_STALE_MINUTES)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_STALE_MINUTES,
                    max=MAX_STALE_MINUTES,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement="min",
                )
            ),
        }
    )


def _group_schema(groups: list[str], default: str | None) -> vol.Schema:
    key = (
        vol.Optional(CONF_PROVIDER_GROUP, default=default)
        if default in groups
        else vol.Optional(CONF_PROVIDER_GROUP)
    )
    return vol.Schema({key: selector.SelectSelector(selector.SelectSelectorConfig(options=groups))})


def _reporting_schema(defaults: dict[str, Any], has_webhook: bool) -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Optional(CONF_WEBHOOK_URL): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
    if has_webhook:
        fields[vol.Required(CONF_CLEAR_WEBHOOK, default=False)] = selector.BooleanSelector()
    fields.update(
        {
            vol.Required(
                CONF_REPORT_TIME, default=defaults.get(CONF_REPORT_TIME, DEFAULT_REPORT_TIME)
            ): selector.TimeSelector(),
            vol.Required(
                CONF_LANGUAGE, default=defaults.get(CONF_LANGUAGE, DEFAULT_LANGUAGE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=LANGUAGES, translation_key="language")
            ),
            vol.Required(
                CONF_INCLUDE_ADDRESS, default=defaults.get(CONF_INCLUDE_ADDRESS, False)
            ): selector.BooleanSelector(),
        }
    )
    return vol.Schema(fields)


async def _validate_core(user_input: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not str(user_input.get(CONF_SOURCE_ENTITY, "")).startswith("binary_sensor."):
        errors[CONF_SOURCE_ENTITY] = "invalid_entity"
    if user_input.get(CONF_POLARITY) not in POLARITIES:
        errors[CONF_POLARITY] = "invalid_polarity"
    try:
        days = int(user_input.get(CONF_HISTORY_DAYS, 0))
    except TypeError, ValueError:
        days = 0
    if not MIN_HISTORY_DAYS <= days <= MAX_HISTORY_DAYS:
        errors[CONF_HISTORY_DAYS] = "invalid_history_days"
    tz_name = str(user_input.get(CONF_TIMEZONE, "")).strip()
    if not tz_name or await dt_util.async_get_time_zone(tz_name) is None:
        errors[CONF_TIMEZONE] = "invalid_timezone"
    return errors


def _clean_core(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_SOURCE_ENTITY: user_input[CONF_SOURCE_ENTITY],
        CONF_POLARITY: user_input[CONF_POLARITY],
        CONF_HISTORY_DAYS: int(user_input[CONF_HISTORY_DAYS]),
        CONF_TIMEZONE: str(user_input[CONF_TIMEZONE]).strip(),
    }


class _SettingsSteps:
    """Provider and reporting steps shared by the config and options flows."""

    hass: HomeAssistant
    _settings: dict[str, Any]
    _groups: list[str]

    def _defaults(self) -> dict[str, Any]:
        raise NotImplementedError

    async def _validate_provider(self, user_input: dict[str, Any]) -> dict[str, str]:
        errors: dict[str, str] = {}
        provider = user_input.get(CONF_PROVIDER, PROVIDER_NONE)
        if provider not in PROVIDERS:
            return {CONF_PROVIDER: "invalid_provider"}
        stale = user_input.get(CONF_STALE_MINUTES, DEFAULT_STALE_MINUTES)
        try:
            stale_ok = MIN_STALE_MINUTES <= int(stale) <= MAX_STALE_MINUTES
        except TypeError, ValueError:
            stale_ok = False
        if not stale_ok:
            errors[CONF_STALE_MINUTES] = "invalid_stale_minutes"
        if provider == PROVIDER_NONE:
            return errors
        entry_id = user_input.get(CONF_PROVIDER_ENTRY_ID)
        if not entry_id:
            errors[CONF_PROVIDER_ENTRY_ID] = "provider_entry_required"
            return errors
        if errors:
            return errors
        groups, error = await async_provider_groups(self.hass, entry_id)
        if error:
            errors["base"] = error
        elif not groups:
            errors["base"] = "provider_no_groups"
        else:
            self._groups = groups
        return errors

    def _store_provider(self, user_input: dict[str, Any]) -> None:
        provider = user_input.get(CONF_PROVIDER, PROVIDER_NONE)
        self._settings[CONF_PROVIDER] = provider
        self._settings[CONF_STALE_MINUTES] = int(
            user_input.get(CONF_STALE_MINUTES, DEFAULT_STALE_MINUTES)
        )
        if provider == PROVIDER_NONE:
            self._settings.pop(CONF_PROVIDER_ENTRY_ID, None)
            self._settings.pop(CONF_PROVIDER_GROUP, None)
        else:
            self._settings[CONF_PROVIDER_ENTRY_ID] = user_input[CONF_PROVIDER_ENTRY_ID]

    def _validate_group(self, user_input: dict[str, Any]) -> dict[str, str]:
        group = user_input.get(CONF_PROVIDER_GROUP)
        if not group:
            return {"base": "provider_group_required"}
        if group not in self._groups:
            return {"base": "provider_group_invalid"}
        self._settings[CONF_PROVIDER_GROUP] = group
        return {}

    def _apply_reporting(self, user_input: dict[str, Any]) -> dict[str, str]:
        url = str(user_input.get(CONF_WEBHOOK_URL) or "").strip()
        if url and not is_valid_webhook(url):
            return {CONF_WEBHOOK_URL: "invalid_webhook"}
        if user_input.get(CONF_CLEAR_WEBHOOK):
            self._settings.pop(CONF_WEBHOOK_URL, None)
        if url:
            self._settings[CONF_WEBHOOK_URL] = url
        self._settings[CONF_REPORT_TIME] = user_input.get(CONF_REPORT_TIME, DEFAULT_REPORT_TIME)
        language = user_input.get(CONF_LANGUAGE, DEFAULT_LANGUAGE)
        self._settings[CONF_LANGUAGE] = language if language in LANGUAGES else DEFAULT_LANGUAGE
        self._settings[CONF_INCLUDE_ADDRESS] = bool(user_input.get(CONF_INCLUDE_ADDRESS, False))
        return {}


class PowerOutageForecastConfigFlow(_SettingsSteps, ConfigFlow, domain=DOMAIN):
    """Initial setup."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        self._settings: dict[str, Any] = {}
        self._groups: list[str] = []
        self._name = ""

    def _defaults(self) -> dict[str, Any]:
        return self._settings

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Create the options flow."""
        return PowerOutageForecastOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name, source sensor, polarity, window and timezone."""
        errors: dict[str, str] = {}
        defaults = {CONF_TIMEZONE: self.hass.config.time_zone}
        if user_input is not None:
            defaults.update(user_input)
            errors = await _validate_core(user_input)
            if not str(user_input.get(CONF_NAME, "")).strip():
                errors[CONF_NAME] = "invalid_name"
            if not errors:
                self._async_abort_entries_match(
                    {CONF_SOURCE_ENTITY: user_input[CONF_SOURCE_ENTITY]}
                )
                self._name = str(user_input[CONF_NAME]).strip()
                self._settings.update(_clean_core(user_input))
                return await self.async_step_provider()
        return self.async_show_form(
            step_id="user", data_schema=_core_schema(defaults, with_name=True), errors=errors
        )

    async def async_step_provider(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optional schedule provider."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._validate_provider(user_input)
            if not errors:
                self._store_provider(user_input)
                if self._settings[CONF_PROVIDER] != PROVIDER_NONE:
                    return await self.async_step_provider_group()
                return await self.async_step_reporting()
        return self.async_show_form(
            step_id="provider", data_schema=_provider_schema(self._settings), errors=errors
        )

    async def async_step_provider_group(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The user confirms the provider group; it is never guessed."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate_group(user_input)
            if not errors:
                return await self.async_step_reporting()
        return self.async_show_form(
            step_id="provider_group",
            data_schema=_group_schema(self._groups, self._settings.get(CONF_PROVIDER_GROUP)),
            errors=errors,
        )

    async def async_step_reporting(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optional Discord report."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._apply_reporting(user_input)
            if not errors:
                data = {key: self._settings[key] for key in CORE_KEYS}
                options = {k: v for k, v in self._settings.items() if k not in CORE_KEYS}
                return self.async_create_entry(title=self._name, data=data, options=options)
        return self.async_show_form(
            step_id="reporting",
            data_schema=_reporting_schema(self._settings, has_webhook=False),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change source, polarity, window or timezone; incompatible forecast is dropped."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        defaults = dict(entry.data)
        if user_input is not None:
            defaults.update(user_input)
            errors = await _validate_core(user_input)
            if not errors:
                for other in self._async_current_entries(include_ignore=False):
                    if (
                        other.entry_id != entry.entry_id
                        and other.data.get(CONF_SOURCE_ENTITY) == user_input[CONF_SOURCE_ENTITY]
                    ):
                        return self.async_abort(reason="already_configured")
                return self.async_update_reload_and_abort(
                    entry, data_updates=_clean_core(user_input)
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_core_schema(defaults, with_name=False),
            errors=errors,
        )


class PowerOutageForecastOptionsFlow(_SettingsSteps, OptionsFlow):
    """Provider and reporting options; stored data is kept."""

    def __init__(self) -> None:
        """Initialise flow state (config_entry is provided by Home Assistant)."""
        self._settings: dict[str, Any] = {}
        self._groups: list[str] = []

    def _defaults(self) -> dict[str, Any]:
        return self._settings

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Start with the provider step."""
        self._settings = dict(self.config_entry.options)
        return await self.async_step_provider()

    async def async_step_provider(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optional schedule provider."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._validate_provider(user_input)
            if not errors:
                self._store_provider(user_input)
                if self._settings[CONF_PROVIDER] != PROVIDER_NONE:
                    return await self.async_step_provider_group()
                return await self.async_step_reporting()
        return self.async_show_form(
            step_id="provider", data_schema=_provider_schema(self._settings), errors=errors
        )

    async def async_step_provider_group(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the provider group."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate_group(user_input)
            if not errors:
                return await self.async_step_reporting()
        return self.async_show_form(
            step_id="provider_group",
            data_schema=_group_schema(self._groups, self._settings.get(CONF_PROVIDER_GROUP)),
            errors=errors,
        )

    async def async_step_reporting(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Discord report; an empty webhook field keeps the stored one."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._apply_reporting(user_input)
            if not errors:
                return self.async_create_entry(data=self._settings)
        return self.async_show_form(
            step_id="reporting",
            data_schema=_reporting_schema(
                self._settings, has_webhook=bool(self._settings.get(CONF_WEBHOOK_URL))
            ),
            errors=errors,
        )
