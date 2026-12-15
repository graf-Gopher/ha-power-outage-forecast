"""Shared synthetic DTEK KREM data for the provider tests (no tests here, no real address)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

FIXTURE = Path(__file__).parent / "fixtures" / "dtek_get_schedule.json"
PROVIDER_ENTRY_A = "dtek_entry_a"
PROVIDER_ENTRY_B = "dtek_entry_b"
# Text of the fixture's address fields; must never appear in any output.
ADDRESS_TEXT = ("Testville", "Example street", "Synthetic repair")


def response(**changes: Any) -> dict[str, Any]:
    """A fresh copy of the fixture with top-level item fields replaced."""
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    item = data["entries"][0]
    item.update(copy.deepcopy(changes))
    return data


def item(**changes: Any) -> dict[str, Any]:
    """The fixture's single entry item, with changes."""
    entry: dict[str, Any] = response(**changes)["entries"][0]
    return entry


def slots(off: tuple[tuple[int, int], ...] = (), maybe: tuple[tuple[int, int], ...] = ()) -> str:
    """A 48-character slot string, power on except the given runs."""
    chars = ["1"] * 48
    for lo, hi in off:
        chars[lo:hi] = ["0"] * (hi - lo)
    for lo, hi in maybe:
        chars[lo:hi] = ["?"] * (hi - lo)
    return "".join(chars)
