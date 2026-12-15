"""Config, options and reconfigure flows (F01, F07)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.power_outage_forecast.config_flow import _validate_core
from custom_components.power_outage_forecast.const import (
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
    DOMAIN,
    POLARITY_ON_IS_OUTAGE,
)
from custom_components.power_outage_forecast.validation import is_valid_webhook

from .conftest import make_entry

pytestmark = pytest.mark.usefixtures("recorder_mock", "mock_fetch")

WEBHOOK = "https://discord.com/api/webhooks/123456789/abc_DEF-123"
CORE = {
    CONF_NAME: "Home",
    CONF_SOURCE_ENTITY: "binary_sensor.grid_a",
    CONF_POLARITY: "on_is_grid",
    CONF_HISTORY_DAYS: 42,
    CONF_TIMEZONE: "Europe/Kyiv",
}
# Insecure scheme on purpose: the validator must reject it.
PLAIN_SCHEME_URL = "://".join(("http", "discord.com/api/webhooks/1/tok"))
USERINFO = "name" + ":" + "word"  # credentials in URL must be rejected
GROUPS = "custom_components.power_outage_forecast.config_flow.async_provider_groups"


async def _start(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    return str(result["flow_id"])


async def test_full_flow_without_provider_or_discord(hass: HomeAssistant) -> None:
    flow_id = await _start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, CORE)
    assert result["step_id"] == "provider"
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PROVIDER: "none", CONF_STALE_MINUTES: 30}
    )
    assert result["step_id"] == "reporting"
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_REPORT_TIME: "07:05:00", CONF_LANGUAGE: "uk", CONF_INCLUDE_ADDRESS: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Home"
    assert result["data"] == {
        CONF_SOURCE_ENTITY: "binary_sensor.grid_a",
        CONF_POLARITY: "on_is_grid",
        CONF_HISTORY_DAYS: 42,
        CONF_TIMEZONE: "Europe/Kyiv",
    }
    assert CONF_WEBHOOK_URL not in result["options"]
    assert result["options"][CONF_PROVIDER] == "none"


@pytest.mark.parametrize(
    ("change", "field", "error"),
    [
        ({CONF_TIMEZONE: "Mars/Olympus"}, CONF_TIMEZONE, "invalid_timezone"),
        ({CONF_TIMEZONE: "  "}, CONF_TIMEZONE, "invalid_timezone"),
        ({CONF_NAME: "   "}, CONF_NAME, "invalid_name"),
    ],
)
async def test_user_step_rejects_invalid_input(
    hass: HomeAssistant, change: dict[str, object], field: str, error: str
) -> None:
    flow_id = await _start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {**CORE, **change})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}


@pytest.mark.parametrize(
    "change",
    [
        {CONF_HISTORY_DAYS: 0},
        {CONF_HISTORY_DAYS: 366},
        {CONF_SOURCE_ENTITY: "sensor.not_binary"},
        {CONF_POLARITY: "sideways"},
    ],
)
async def test_selectors_reject_out_of_range_input(
    hass: HomeAssistant, change: dict[str, object]
) -> None:
    flow_id = await _start(hass)
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(flow_id, {**CORE, **change})


async def test_core_validation_guards_bypassed_selectors() -> None:
    errors = await _validate_core(
        {
            CONF_SOURCE_ENTITY: "sensor.x",
            CONF_POLARITY: "x",
            CONF_HISTORY_DAYS: "abc",
            CONF_TIMEZONE: "Europe/Kyiv",
        }
    )
    assert errors == {
        CONF_SOURCE_ENTITY: "invalid_entity",
        CONF_POLARITY: "invalid_polarity",
        CONF_HISTORY_DAYS: "invalid_history_days",
    }


async def test_duplicate_sensor_aborts(hass: HomeAssistant) -> None:
    make_entry().add_to_hass(hass)
    flow_id = await _start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, CORE)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_provider_missing_module_and_missing_entry(hass: HomeAssistant) -> None:
    flow_id = await _start(hass)
    await hass.config_entries.flow.async_configure(flow_id, CORE)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PROVIDER: "dtek_krem", CONF_STALE_MINUTES: 30}
    )
    assert result["errors"] == {CONF_PROVIDER_ENTRY_ID: "provider_entry_required"}
    # The provider module is not part of this release: recoverable "unavailable" error.
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {CONF_PROVIDER: "dtek_krem", CONF_PROVIDER_ENTRY_ID: "abc", CONF_STALE_MINUTES: 30},
    )
    assert result["errors"] == {"base": "provider_unavailable"}
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PROVIDER: "none", CONF_STALE_MINUTES: 30}
    )
    assert result["step_id"] == "reporting"


@pytest.mark.parametrize(
    ("hook", "error"),
    [
        (([], "provider_invalid_response"), "provider_invalid_response"),
        (([], None), "provider_no_groups"),
    ],
)
async def test_provider_hook_errors(
    hass: HomeAssistant, hook: tuple[list[str], str | None], error: str
) -> None:
    flow_id = await _start(hass)
    await hass.config_entries.flow.async_configure(flow_id, CORE)
    with patch(GROUPS, AsyncMock(return_value=hook)):
        result = await hass.config_entries.flow.async_configure(
            flow_id,
            {CONF_PROVIDER: "dtek_krem", CONF_PROVIDER_ENTRY_ID: "abc", CONF_STALE_MINUTES: 30},
        )
    assert result["errors"] == {"base": error}


async def test_provider_group_must_be_confirmed(hass: HomeAssistant) -> None:
    flow_id = await _start(hass)
    await hass.config_entries.flow.async_configure(flow_id, CORE)
    with patch(GROUPS, AsyncMock(return_value=(["GPV1.1", "GPV2.2"], None))):
        result = await hass.config_entries.flow.async_configure(
            flow_id,
            {CONF_PROVIDER: "dtek_krem", CONF_PROVIDER_ENTRY_ID: "abc", CONF_STALE_MINUTES: 45},
        )
    assert result["step_id"] == "provider_group"
    result = await hass.config_entries.flow.async_configure(flow_id, {})
    assert result["errors"] == {"base": "provider_group_required"}
    flow = hass.config_entries.flow._progress[flow_id]
    assert flow._validate_group({CONF_PROVIDER_GROUP: "GPV9.9"}) == {  # type: ignore[attr-defined]
        "base": "provider_group_invalid"
    }
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PROVIDER_GROUP: "GPV2.2"}
    )
    assert result["step_id"] == "reporting"
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {
            CONF_WEBHOOK_URL: WEBHOOK,
            CONF_REPORT_TIME: "07:05:00",
            CONF_LANGUAGE: "en",
            CONF_INCLUDE_ADDRESS: False,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    options = result["options"]
    assert options[CONF_PROVIDER_GROUP] == "GPV2.2"
    assert options[CONF_PROVIDER_ENTRY_ID] == "abc"
    assert options[CONF_STALE_MINUTES] == 45
    assert options[CONF_WEBHOOK_URL] == WEBHOOK


async def test_invalid_webhook_is_never_stored(hass: HomeAssistant) -> None:
    flow_id = await _start(hass)
    await hass.config_entries.flow.async_configure(flow_id, CORE)
    await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PROVIDER: "none", CONF_STALE_MINUTES: 30}
    )
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {
            CONF_WEBHOOK_URL: "https://evil.example/api/webhooks/1/x",
            CONF_REPORT_TIME: "07:05:00",
            CONF_LANGUAGE: "uk",
            CONF_INCLUDE_ADDRESS: False,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_WEBHOOK_URL: "invalid_webhook"}


@pytest.mark.parametrize(
    ("url", "valid"),
    [
        (WEBHOOK, True),
        ("https://discord.com:443/api/webhooks/1/tok", True),
        (PLAIN_SCHEME_URL, False),
        ("https://discordapp.com/api/webhooks/1/tok", False),
        ("https://discord.com.evil.io/api/webhooks/1/tok", False),
        (f"https://{USERINFO}@discord.com/api/webhooks/1/tok", False),
        ("https://discord.com:8443/api/webhooks/1/tok", False),
        ("https://discord.com/api/webhooks/1/tok?wait=true", False),
        ("https://discord.com/api/webhooks/1/tok#x", False),
        ("https://discord.com/api/webhooks/abc/tok", False),
        ("https://discord.com/api/webhooks/1/tok/../../x", False),
        ("https://discord.com:99999/api/webhooks/1/tok", False),
        ("not a url", False),
    ],
)
def test_webhook_validation(url: str, valid: bool) -> None:
    assert is_valid_webhook(url) is valid


async def test_options_keep_clear_and_replace_webhook(hass: HomeAssistant) -> None:
    entry = make_entry(options={CONF_WEBHOOK_URL: WEBHOOK, CONF_REPORT_TIME: "07:05:00"})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    async def run(reporting: dict[str, object]) -> dict[str, object]:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "provider"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_PROVIDER: "none", CONF_STALE_MINUTES: 30}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_REPORT_TIME: "08:00:00",
                CONF_LANGUAGE: "en",
                CONF_INCLUDE_ADDRESS: False,
                **reporting,
            },
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        return dict(entry.options)

    kept = await run({CONF_CLEAR_WEBHOOK: False})
    assert kept[CONF_WEBHOOK_URL] == WEBHOOK and kept[CONF_REPORT_TIME] == "08:00:00"
    other = "https://discord.com/api/webhooks/987/zzz"
    replaced = await run({CONF_CLEAR_WEBHOOK: False, CONF_WEBHOOK_URL: other})
    assert replaced[CONF_WEBHOOK_URL] == other
    cleared = await run({CONF_CLEAR_WEBHOOK: True})
    assert CONF_WEBHOOK_URL not in cleared


async def test_reconfigure_updates_core_and_rejects_conflict(hass: HomeAssistant) -> None:
    entry = make_entry()
    other = make_entry("binary_sensor.grid_b", title="Home B")
    entry.add_to_hass(hass)
    other.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_SOURCE_ENTITY: "binary_sensor.grid_b",
            CONF_POLARITY: "on_is_grid",
            CONF_HISTORY_DAYS: 42,
            CONF_TIMEZONE: "Europe/Kyiv",
        },
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_SOURCE_ENTITY: "binary_sensor.grid_a",
            CONF_POLARITY: POLARITY_ON_IS_OUTAGE,
            CONF_HISTORY_DAYS: 28,
            CONF_TIMEZONE: "Europe/Kyiv",
        },
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_POLARITY] == POLARITY_ON_IS_OUTAGE
    assert entry.data[CONF_HISTORY_DAYS] == 28
