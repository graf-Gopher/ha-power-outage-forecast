"""Input validation that does not need Home Assistant."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

WEBHOOK_HOST = "discord.com"
_WEBHOOK_PATH = re.compile(r"^/api/webhooks/\d{1,25}/[A-Za-z0-9_\-]{1,200}$")


def is_valid_webhook(url: str) -> bool:
    """Return True for ``https://discord.com/api/webhooks/<id>/<token>`` only.

    Rejects other hosts, non-standard ports, credentials, query strings and fragments.
    """
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.hostname == WEBHOOK_HOST
        and parts.netloc.lower() in (WEBHOOK_HOST, f"{WEBHOOK_HOST}:443")
        and port in (None, 443)
        and parts.username is None
        and parts.password is None
        and not parts.query
        and not parts.fragment
        and bool(_WEBHOOK_PATH.match(parts.path))
    )
