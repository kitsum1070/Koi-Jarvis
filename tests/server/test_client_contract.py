"""The server, the dashboard and the buddy read the same client contract."""

from __future__ import annotations

from pathlib import Path

import pytest

from openjarvis.server import buddy_routes, client_contract, translate_routes
from openjarvis.server.auth_middleware import _WS_AUTH_PROTOCOL

REPO = Path(__file__).resolve().parents[2]
COPIES = [
    REPO / "frontend" / "src" / "lib" / "client-contract.json",
    REPO / "apps" / "desktop-buddy" / "src" / "shared" / "client-contract.json",
]


@pytest.mark.parametrize("copy", COPIES, ids=lambda p: p.parts[-4])
def test_copies_match_the_server_contract(copy: Path) -> None:
    if not copy.exists():
        pytest.skip("app sources are not in this checkout")
    assert copy.read_bytes() == client_contract.CONTRACT_PATH.read_bytes()


def test_websocket_auth_protocol_matches() -> None:
    assert _WS_AUTH_PROTOCOL == client_contract.WS_AUTH_PROTOCOL


def test_buddy_routes_accept_the_contract_tools() -> None:
    assert buddy_routes.BUDDY_TOOLS == frozenset(client_contract.BUDDY_TOOLS)


def test_enable_tools_adds_the_contract_tools() -> None:
    from openjarvis.cli import buddy_cmd

    assert buddy_cmd.BUDDY_TOOLS == client_contract.BUDDY_TOOLS


def test_translate_limits_come_from_the_contract() -> None:
    translate = client_contract.CONTRACT["translate"]
    assert translate_routes.MAX_LOOKUP_CHARS == translate["maxLookupChars"]
    assert translate_routes.MAX_TEXT_CHARS == translate["maxTextChars"]
    default = translate_routes.LookupRequest(text="x").target
    assert default == translate["defaultTarget"]
    codes = [lang["code"] for lang in translate["languages"]]
    assert translate["defaultTarget"] in codes
    assert len(codes) == len(set(codes))
