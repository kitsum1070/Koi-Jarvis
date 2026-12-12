"""Ask Jarvis against the real Jarvis FastAPI app, in process (no network).

Checks that the proxy's requests match what ``jarvis serve`` expects,
including API key authentication.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.core.config import JarvisConfig  # noqa: E402
from openjarvis.server.app import create_app  # noqa: E402
from openjarvis.voiceclip.jarvis_proxy import JarvisClient, JarvisError  # noqa: E402


def jarvis_app(api_key: str = ""):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["test-model"]
    engine.generate.return_value = {"content": "Hello from Jarvis.", "usage": {}}
    cfg = JarvisConfig()
    cfg.analytics.enabled = False
    cfg.traces.enabled = False
    cfg.agent.context_from_memory = False
    return create_app(engine, "test-model", config=cfg, api_key=api_key), engine


def client_on(app, api_key: str = "") -> JarvisClient:
    client = JarvisClient("http://testserver", api_key=api_key)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    client._client = lambda: TestClient(app, headers=headers)  # in-process transport
    return client


def test_reply_from_the_real_endpoint():
    app, engine = jarvis_app()
    reply = client_on(app).ask("Say hello")
    assert reply.text == "Hello from Jarvis." and reply.model == "test-model"
    messages = engine.generate.call_args.args[0]
    assert messages[-1].content == "Say hello"


def test_api_key_accepted():
    app, _ = jarvis_app(api_key="oj_sk_test")
    assert client_on(app, api_key="oj_sk_test").ask("hi").text


def test_missing_api_key_is_reported():
    app, _ = jarvis_app(api_key="oj_sk_test")
    with pytest.raises(JarvisError) as e:
        client_on(app).ask("hi")
    assert e.value.code == "jarvis_auth"
