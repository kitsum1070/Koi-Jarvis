"""Names and limits that the server, the dashboard and the buddy must agree on.

``client-contract.json`` beside this module is the source. The dashboard and
the buddy keep identical copies (``frontend/src/lib`` and
``apps/desktop-buddy/src/shared``); ``tests/server/test_client_contract.py``
fails when a copy differs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CONTRACT_PATH = Path(__file__).with_name("client-contract.json")
CONTRACT: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))

WS_AUTH_PROTOCOL: str = CONTRACT["wsAuthProtocol"]
# Tools the buddy runs through ``/v1/buddy`` and that ``jarvis buddy
# enable-tools`` switches on, in the order they are added to config.toml.
BUDDY_TOOLS: tuple[str, ...] = tuple(CONTRACT["buddyTools"])
TRANSLATE_DEFAULT_TARGET: str = CONTRACT["translate"]["defaultTarget"]
TRANSLATE_MAX_LOOKUP_CHARS: int = CONTRACT["translate"]["maxLookupChars"]
TRANSLATE_MAX_TEXT_CHARS: int = CONTRACT["translate"]["maxTextChars"]

__all__ = [
    "BUDDY_TOOLS",
    "CONTRACT",
    "CONTRACT_PATH",
    "TRANSLATE_DEFAULT_TARGET",
    "TRANSLATE_MAX_LOOKUP_CHARS",
    "TRANSLATE_MAX_TEXT_CHARS",
    "WS_AUTH_PROTOCOL",
]
