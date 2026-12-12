"""Host and Origin rules that keep web pages from driving the local server.

Covers DNS rebinding (Host header), cross-site "simple" requests and forms
(Origin / Sec-Fetch-Site on state-changing methods) and cross-site WebSocket
hijacking, for both refused and still-working clients.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

fastapi = pytest.importorskip("fastapi")
from starlette.testclient import TestClient, WebSocketDenialResponse  # noqa: E402

from openjarvis.core.config import JarvisConfig  # noqa: E402
from openjarvis.server.app import create_app  # noqa: E402
from openjarvis.server.origin_guard import LocalRequestGuard  # noqa: E402

LOCAL = "http://127.0.0.1:8000"
WS_LOCAL = "ws://127.0.0.1:8000"
PROBE = "/v1/_guard_probe"
UNSAFE = ("POST", "PUT", "PATCH", "DELETE")


def _engine():
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["test-model"]
    return engine


def _config(**server):
    cfg = JarvisConfig()
    cfg.analytics.enabled = False
    cfg.traces.enabled = False
    for key, value in server.items():
        setattr(cfg.server, key, value)
    return cfg


def _app(config=None, **kwargs):
    """Build the real app plus a probe route that records every call."""
    app = create_app(_engine(), "test-model", config=config or _config(), **kwargs)
    calls: list[str] = []

    async def probe(request: fastapi.Request):
        calls.append(request.method)
        return {"ran": True}

    app.add_api_route(PROBE, probe, methods=["GET", *UNSAFE])
    app.state.probe_calls = calls
    return app


@pytest.fixture
def app():
    return _app()


@pytest.fixture
def client(app):
    return TestClient(app, base_url=LOCAL)


def _refused(resp, needle: str) -> None:
    assert resp.status_code == 403
    assert needle in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Host header (DNS rebinding)
# ---------------------------------------------------------------------------


class TestHostHeader:
    @pytest.mark.parametrize(
        "host",
        [
            "127.0.0.1:8000",
            "localhost:8000",
            "localhost",
            "[::1]:8000",
            "192.168.1.20:8000",  # IP literals cannot be rebound
            "localhost.:8000",
        ],
    )
    def test_local_hosts_are_served(self, client, host):
        resp = client.get("/v1/models", headers={"Host": host})
        assert resp.status_code == 200

    @pytest.mark.parametrize(
        "host",
        [
            "evil.example:8000",
            "evil.example",
            "localhost.evil.example:8000",
            "127.0.0.1.nip.io:8000",
            "evil@127.0.0.1:8000",
        ],
    )
    def test_rebound_names_are_refused(self, client, app, host):
        resp = client.get("/v1/models", headers={"Host": host})
        _refused(resp, "allowed_hosts")
        resp = client.post(PROBE, headers={"Host": host})
        _refused(resp, "allowed_hosts")
        assert app.state.probe_calls == []

    def test_health_is_also_protected(self, client):
        resp = client.get("/health", headers={"Host": "evil.example:8000"})
        assert resp.status_code == 403

    def test_test_client_name_needs_the_test_setting(self, monkeypatch):
        monkeypatch.delenv("OPENJARVIS_ALLOWED_HOSTS", raising=False)
        resp = TestClient(_app()).get("/v1/models")
        assert resp.status_code == 403

    def test_configured_names_are_served(self, monkeypatch):
        monkeypatch.setenv("OPENJARVIS_ALLOWED_HOSTS", "env-name.lan")
        app = _app(
            _config(host="config-bind.lan", allowed_hosts=["Jarvis.LAN", "x.lan:9"]),
            bind_host="cli-bind.lan",
        )
        client = TestClient(app, base_url=LOCAL)
        for host in (
            "jarvis.lan:8000",
            "x.lan:8000",
            "config-bind.lan:8000",
            "cli-bind.lan:8000",
            "env-name.lan",
        ):
            assert client.get("/v1/models", headers={"Host": host}).status_code == 200
        resp = client.get("/v1/models", headers={"Host": "other.lan"})
        assert resp.status_code == 403

    def test_allowed_hosts_accepts_a_comma_separated_string(self):
        app = _app(_config(allowed_hosts="a.lan, b.lan"))
        client = TestClient(app, base_url=LOCAL)
        assert client.get("/v1/models", headers={"Host": "b.lan"}).status_code == 200

    def test_webhooks_skip_the_host_check_but_keep_their_own(self):
        app = _app(webhook_config={"twilio_auth_token": ""})
        client = TestClient(app, base_url="http://abc.tunnel.example")
        resp = client.post("/webhooks/twilio", data={"Body": "hi"})
        # The route's own fail-closed check answers, not the guard.
        assert resp.status_code == 403
        assert "allowed_hosts" not in resp.text
        assert "not configured" in resp.text


# ---------------------------------------------------------------------------
# Origin on state-changing requests (CSRF through "simple" requests)
# ---------------------------------------------------------------------------


class TestOriginOnWrites:
    @pytest.mark.parametrize("method", UNSAFE)
    @pytest.mark.parametrize(
        "origin",
        [
            "https://evil.example",
            "http://localhost:9999",  # another local page, not the dashboard
            "http://localhost:8000",  # same host, different origin
            "null",  # sandboxed iframe or file:// page
            "http://127.0.0.1:5173.evil.example",
            "http://tauri.localhost",  # any Tauri app on the machine
            "tauri://localhost",
        ],
    )
    def test_foreign_origin_is_refused_before_the_handler(
        self, client, app, method, origin
    ):
        resp = client.request(
            method,
            PROBE,
            content=b"{}",
            headers={"Origin": origin, "Content-Type": "text/plain"},
        )
        _refused(resp, "extra_origins")
        assert app.state.probe_calls == []

    @pytest.mark.parametrize(
        "path",
        [
            "/v1/telemetry/reset",
            "/v1/connectors/gmail/disconnect",
            "/api/digest/generate",
            "/v1/igdigest/reels/r1/remove",
            "/v1/managed-agents/a1/run",
            "/v1/buddy/startpage/sign-out",
            "/v1/approvals/x1/approve",
            "/v1/models/pull",
            "/v1/channels/send",
            "/v1/cloud/reload",
            "/v1/tools/web_search/credentials",
            "/v1/connectors/upload/ingest/files",
        ],
    )
    def test_audited_routes_refuse_cross_site_simple_posts(self, client, path):
        resp = client.post(
            path,
            content=b'{"model": "x", "channel": "c", "content": "hi"}',
            headers={"Origin": "https://evil.example", "Content-Type": "text/plain"},
        )
        _refused(resp, "evil.example")

    def test_cross_site_multipart_upload_is_refused(self, client):
        resp = client.post(
            "/v1/connectors/upload/ingest/files",
            files={"files": ("a.txt", b"hello", "text/plain")},
            headers={"Origin": "https://evil.example"},
        )
        assert resp.status_code == 403

    @pytest.mark.parametrize(
        "origin",
        [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://localhost:5174/",
            LOCAL,  # same origin: a page the API served itself
        ],
    )
    def test_allowed_origins_still_write(self, client, app, origin):
        resp = client.post(PROBE, headers={"Origin": origin})
        assert resp.status_code == 200
        assert app.state.probe_calls == ["POST"]

    def test_clients_without_origin_still_write(self, client, app):
        # CLI, Voice Clip proxy (httpx) and the buddy's main process (Node
        # fetch sends Sec-Fetch-Mode but no Origin or Sec-Fetch-Site).
        assert client.post(PROBE, json={}).status_code == 200
        resp = client.post(PROBE, json={}, headers={"Sec-Fetch-Mode": "cors"})
        assert resp.status_code == 200
        assert app.state.probe_calls == ["POST", "POST"]

    @pytest.mark.parametrize("site", ["cross-site", "same-site", "Cross-Site"])
    def test_cross_site_fetch_metadata_without_origin_is_refused(self, client, site):
        resp = client.post(PROBE, headers={"Sec-Fetch-Site": site})
        _refused(resp, "other sites")

    @pytest.mark.parametrize("site", ["same-origin", "none"])
    def test_same_origin_fetch_metadata_is_allowed(self, client, site):
        assert client.post(PROBE, headers={"Sec-Fetch-Site": site}).status_code == 200

    def test_reads_are_left_to_cors(self, client, app):
        resp = client.get(PROBE, headers={"Origin": "https://evil.example"})
        assert resp.status_code == 200
        assert "access-control-allow-origin" not in resp.headers

    def test_foreign_preflight_gets_no_cors_grant(self, client):
        resp = client.options(
            PROBE,
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "DELETE",
            },
        )
        assert resp.status_code == 400
        assert "access-control-allow-origin" not in resp.headers

    def test_extra_origins_extend_the_defaults(self):
        app = _app(_config(extra_origins=["http://127.0.0.1:5180"]))
        client = TestClient(app, base_url=LOCAL)
        resp = client.post(PROBE, headers={"Origin": "http://127.0.0.1:5180"})
        assert resp.status_code == 200
        assert resp.headers["access-control-allow-origin"] == "http://127.0.0.1:5180"
        resp = client.post(PROBE, headers={"Origin": "http://127.0.0.1:5173"})
        assert resp.status_code == 200

    def test_wildcard_and_null_origins_are_never_trusted(self, monkeypatch):
        monkeypatch.setenv("OPENJARVIS_CORS_ORIGINS", "*,null")
        client = TestClient(_app(), base_url=LOCAL)
        for origin in ("https://evil.example", "null"):
            resp = client.post(PROBE, headers={"Origin": origin})
            assert resp.status_code == 403

    def test_env_origins_replace_the_defaults(self, monkeypatch):
        monkeypatch.setenv("OPENJARVIS_CORS_ORIGINS", "https://mine.example")
        client = TestClient(_app(), base_url=LOCAL)
        ok = client.post(PROBE, headers={"Origin": "https://mine.example"})
        assert ok.status_code == 200
        gone = client.post(PROBE, headers={"Origin": "http://127.0.0.1:5173"})
        assert gone.status_code == 403

    def test_port_3000_is_no_longer_a_default(self):
        cfg = JarvisConfig()
        assert not any(":3000" in origin for origin in cfg.server.cors_origins)

    def test_api_key_routes_still_answer_401_to_allowed_origins(self):
        app = _app(api_key="oj_sk_test123")
        client = TestClient(app, base_url=LOCAL)
        resp = client.post(PROBE, headers={"Origin": "http://127.0.0.1:5173"})
        assert resp.status_code == 401
        resp = client.post(PROBE, headers={"Origin": "https://evil.example"})
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# WebSocket handshakes (cross-site WebSocket hijacking)
# ---------------------------------------------------------------------------


WS_PATHS = ("/v1/chat/stream", "/v1/agents/events")


class TestWebSocketHandshake:
    @pytest.mark.parametrize("path", WS_PATHS)
    @pytest.mark.parametrize(
        "origin", ["https://evil.example", "http://localhost:9999", "null"]
    )
    def test_foreign_origin_is_refused_with_json(self, client, path, origin):
        with pytest.raises(WebSocketDenialResponse) as denied:
            with client.websocket_connect(WS_LOCAL + path, headers={"Origin": origin}):
                pass
        assert denied.value.status_code == 403
        assert "extra_origins" in denied.value.json()["detail"]

    @pytest.mark.parametrize("path", WS_PATHS)
    def test_rebound_host_is_refused(self, client, path):
        with pytest.raises(WebSocketDenialResponse) as denied:
            with client.websocket_connect("ws://evil.example:8000" + path):
                pass
        assert denied.value.status_code == 403

    @pytest.mark.parametrize("path", WS_PATHS)
    def test_cross_site_fetch_metadata_is_refused(self, client, path):
        with pytest.raises(WebSocketDenialResponse):
            with client.websocket_connect(
                WS_LOCAL + path, headers={"Sec-Fetch-Site": "cross-site"}
            ):
                pass

    @pytest.mark.parametrize("path", WS_PATHS)
    @pytest.mark.parametrize(
        "headers",
        [
            {},  # buddy main process and other programs: no Origin
            {"Sec-Fetch-Mode": "websocket"},
            {"Origin": "http://127.0.0.1:5173"},
            {"Origin": LOCAL},
        ],
    )
    def test_local_clients_still_connect(self, client, path, headers):
        with client.websocket_connect(WS_LOCAL + path, headers=dict(headers)):
            pass

    def test_chat_stream_works_for_an_allowed_page(self, client, app):
        async def stream(*_args, **_kwargs):
            yield "hello"

        app.state.engine.stream = stream
        with client.websocket_connect(
            WS_LOCAL + "/v1/chat/stream",
            headers={"Origin": "http://127.0.0.1:5173"},
        ) as ws:
            ws.send_text('{"message": "hi"}')
            seen = [ws.receive_json() for _ in range(2)]
        assert seen[-1]["type"] == "done"

    @pytest.mark.asyncio
    async def test_servers_without_denial_responses_close_with_1008(self):
        guard = LocalRequestGuard(MagicMock())
        sent: list[dict] = []
        incoming = [{"type": "websocket.connect"}]

        async def receive():
            return incoming.pop(0)

        async def send(message):
            sent.append(message)

        scope = {
            "type": "websocket",
            "path": "/v1/chat/stream",
            "headers": [(b"host", b"127.0.0.1:8000"), (b"origin", b"https://x.y")],
            "extensions": {},
        }
        await guard(scope, receive, send)
        assert sent == [{"type": "websocket.close", "code": 1008}]
        guard.app.assert_not_called()


class TestGuardUnit:
    @pytest.mark.asyncio
    async def test_lifespan_passes_through(self):
        seen: list[dict] = []

        async def inner(scope, receive, send):
            seen.append(scope)

        await LocalRequestGuard(inner)({"type": "lifespan"}, None, None)
        assert seen == [{"type": "lifespan"}]

    def test_request_without_host_is_allowed(self):
        guard = LocalRequestGuard(MagicMock())
        scope = {"type": "http", "method": "POST", "path": "/", "headers": []}
        assert guard.refusal(scope) is None

    @pytest.mark.parametrize(
        "host,expected",
        [
            ("127.0.0.1:8000", True),
            ("[::1]:8000", True),
            ("LOCALHOST:8000", True),
            ("10.0.0.5", True),
            ("evil.example", False),
            ("", False),
            ("[::1", False),
            ("localhost:notaport", False),
            ("a/b", False),
        ],
    )
    def test_host_allowed(self, host, expected):
        assert LocalRequestGuard(MagicMock()).host_allowed(host) is expected

    @pytest.mark.parametrize(
        "origin,host,expected",
        [
            ("http://127.0.0.1:8000", "127.0.0.1:8000", True),
            ("http://localhost", "localhost:80", True),
            ("https://jarvis.lan", "jarvis.lan", True),
            ("http://127.0.0.1:8001", "127.0.0.1:8000", False),
            ("https://127.0.0.1:8000", "127.0.0.1:8000", True),
            ("tauri://localhost", "localhost", False),
            ("null", "127.0.0.1:8000", False),
            ("http://127.0.0.1:8000", None, False),
        ],
    )
    def test_same_origin(self, origin, host, expected):
        guard = LocalRequestGuard(MagicMock())
        assert guard.origin_allowed(origin, host) is expected
