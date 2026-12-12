"""Shared fixtures for Voice Clip tests.

Nothing here touches the real PC: the clipboard and keyboard are a fake that
records what would have happened, servers bind 127.0.0.1 on a free port, and
no audio is ever played.
"""

from __future__ import annotations

import threading

import pytest

from openjarvis.voiceclip.server import VoiceClipApp, make_server
from tests.voiceclip.helpers import TOKEN, FakeJarvis, FakePC, FakeTranscriber


@pytest.fixture
def pc() -> FakePC:
    return FakePC()


@pytest.fixture
def app(pc, tmp_path) -> VoiceClipApp:
    ca = tmp_path / "ca.crt"
    ca.write_text("-----BEGIN CERTIFICATE-----\nfake\n", encoding="utf-8")
    return VoiceClipApp(
        token=TOKEN,
        transcriber=FakeTranscriber(),
        pc=pc,
        jarvis=FakeJarvis(),
        ca_crt=ca,
    )


@pytest.fixture
def base_url(app):
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()
