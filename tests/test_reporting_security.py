"""Reporting security: webhook allow-list, redirects, and no secret in logs or errors."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.power_outage_forecast.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.power_outage_forecast.reporting import DeliveryError, async_post

from .test_reporting import (
    SESSION,
    WEBHOOK_A,
    FakeResponse,
    FakeSession,
    advance,
    at,
    reporting_entry,
    send,
    setup,
)

pytestmark = pytest.mark.usefixtures("recorder_mock")

TOKEN = WEBHOOK_A.rsplit("/", 1)[1]
PAYLOAD = {"embeds": [], "allowed_mentions": {"parse": []}}


@pytest.fixture
def session() -> Iterator[FakeSession]:
    fake = FakeSession()
    with patch(SESSION, return_value=fake):
        yield fake


@pytest.mark.parametrize(
    "url",  # hostile test inputs: each must be rejected before any request
    [
        "http://discord.com/api/webhooks/1/test_token_value_x",  # NOSONAR
        "https://discordapp.com/api/webhooks/1/test_token_value_x",
        "https://canary.discord.com/api/webhooks/1/test_token_value_x",
        "https://discord.com.example.org/api/webhooks/1/test_token_value_x",
        "https://discord.com@example.org/api/webhooks/1/test_token_value_x",
        "https://user:pass@discord.com/api/webhooks/1/test_token_value_x",  # NOSONAR
        "https://discord.com:8443/api/webhooks/1/test_token_value_x",
        "https://discord.com/api/webhooks/1/test_token_value_x?wait=true",
        "https://discord.com/api/webhooks/1/test_token_value_x#frag",
        "https://discord.com/api/webhooks/1/../../users/@me",
        "https://discord.com/api/webhooks/abc/test_token_value_x",
        "https://discord.com/api/v10/channels/1/messages",
        "https://[::1]/api/webhooks/1/test_token_value_x",
        "discord.com/api/webhooks/1/test_token_value_x",
        "",
    ],
)
async def test_reporting_security_hostile_url_is_never_requested(
    hass: HomeAssistant, session: FakeSession, url: str
) -> None:
    with pytest.raises(DeliveryError) as err:
        await async_post(hass, url, PAYLOAD)
    assert err.value.code == "invalid_webhook"
    assert not err.value.retryable
    assert session.calls == []


async def test_reporting_security_no_redirects_and_bounded_timeout(
    hass: HomeAssistant, session: FakeSession
) -> None:
    await async_post(hass, WEBHOOK_A, PAYLOAD)
    kwargs = session.calls[0][1]
    assert kwargs["allow_redirects"] is False
    assert kwargs["timeout"].total == 15
    assert kwargs["json"]["allowed_mentions"] == {"parse": []}


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_reporting_security_redirect_is_a_permanent_failure(
    hass: HomeAssistant, session: FakeSession, status: int
) -> None:
    session.script = [FakeResponse(status, None, {"Location": "https://example.org/x"})]
    with pytest.raises(DeliveryError) as err:
        await async_post(hass, WEBHOOK_A, PAYLOAD)
    assert err.value.code == f"http_{status}"
    assert not err.value.retryable
    assert len(session.calls) == 1


async def test_reporting_security_token_never_in_logs_or_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    session: FakeSession,
    mock_fetch: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    leak = aiohttp.ClientConnectionError(f"cannot connect to {WEBHOOK_A}")
    session.script = [leak, leak]
    freezer.move_to(at(7))
    entry = reporting_entry()
    await setup(hass, entry)
    await advance(hass, freezer, timedelta(minutes=10))
    assert len(session.calls) == 1
    assert "failed (network)" in caplog.text

    with pytest.raises(HomeAssistantError) as err:
        await send(hass, entry, "production")
    assert TOKEN not in str(err.value)
    assert err.value.__cause__ is None
    assert err.value.__suppress_context__

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert TOKEN not in repr(diagnostics)
    assert TOKEN not in caplog.text


async def test_reporting_security_invalid_stored_webhook_is_not_used(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    session: FakeSession,
    mock_fetch: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hostile = "https://example.org/api/webhooks/1/test_token_value_z"
    freezer.move_to(at(9))
    await setup(hass, reporting_entry(hostile))
    await advance(hass, freezer, timedelta(minutes=10))
    assert session.calls == []
    assert "webhook is invalid" in caplog.text
    assert "test_token_value_z" not in caplog.text
    assert "example.org" not in caplog.text


@pytest.mark.parametrize(
    ("body", "headers", "expected"),
    [
        (["not", "a", "dict"], {"Retry-After": "soon"}, None),
        ({"retry_after": float("inf")}, {"Retry-After": "nan"}, None),
        ({"retry_after": True}, {}, None),
        ({"retry_after": -5}, {"Retry-After": "-1"}, None),
        ({"retry_after": 1e308}, {}, 86400.0),
        (None, {"Retry-After": "Infinity"}, None),
        (None, {"Retry-After": "7"}, 7.0),
        ({"retry_after": 10**400}, {"Retry-After": "9" * 400}, None),
    ],
)
async def test_reporting_security_429_wait_is_finite_and_bounded(
    hass: HomeAssistant,
    session: FakeSession,
    body: object,
    headers: dict[str, str],
    expected: float | None,
) -> None:
    session.script = [FakeResponse(429, body, headers)]
    with pytest.raises(DeliveryError) as err:
        await async_post(hass, WEBHOOK_A, PAYLOAD)
    assert err.value.retryable
    assert err.value.retry_after == expected
