"""Ask Jarvis: the phone's sentence reaches the Jarvis API through Voice Clip.

The Jarvis server is replaced by an httpx MockTransport, so nothing leaves the
test process and nothing is pasted into the PC.
"""

from __future__ import annotations

import json

import httpx
import pytest

from openjarvis.voiceclip.jarvis_proxy import JarvisClient, JarvisError
from tests.voiceclip.helpers import call


class FakeJarvisServer:
    """Records requests and answers like ``jarvis serve``."""

    def __init__(self, *, api_key: str = "", model: str = "qwen3:8b"):
        self.api_key = api_key
        self.model = model
        self.requests: list[httpx.Request] = []
        self.chat_bodies: list[dict] = []
        self.reply = "Sunny, 24 degrees."
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.api_key and request.headers.get("Authorization") != (
            f"Bearer {self.api_key}"
        ):
            return httpx.Response(401, json={"detail": "Invalid API key"})
        if request.url.path == "/v1/info":
            return httpx.Response(200, json={"model": self.model, "agent": None})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "fallback-model"}]})
        if request.url.path == "/v1/chat/completions":
            body = json.loads(request.content)
            self.chat_bodies.append(body)
            if self.status != 200:
                return httpx.Response(self.status, json={"detail": "engine down"})
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"role": "assistant", "content": self.reply}}
                    ]
                },
            )
        return httpx.Response(404)


def client_for(server: FakeJarvisServer, **kwargs) -> JarvisClient:
    return JarvisClient(
        "http://127.0.0.1:8000", transport=httpx.MockTransport(server), **kwargs
    )


def test_ask_uses_the_jarvis_model_and_returns_the_reply():
    server = FakeJarvisServer()
    reply = client_for(server).ask("What is the weather tomorrow?")
    assert reply.text == "Sunny, 24 degrees." and reply.model == "qwen3:8b"
    body = server.chat_bodies[0]
    assert body["model"] == "qwen3:8b" and body["stream"] is False
    assert body["messages"] == [
        {"role": "user", "content": "What is the weather tomorrow?"}
    ]


def test_api_key_is_sent_as_bearer_header():
    server = FakeJarvisServer(api_key="oj_sk_secret")
    assert client_for(server, api_key="oj_sk_secret").ask("hi").text
    assert all(
        r.headers["Authorization"] == "Bearer oj_sk_secret" for r in server.requests
    )


def test_no_api_key_sends_no_authorization_header():
    server = FakeJarvisServer()
    client_for(server).ask("hi")
    assert all("Authorization" not in r.headers for r in server.requests)


def test_wrong_api_key_is_reported():
    server = FakeJarvisServer(api_key="right")
    with pytest.raises(JarvisError) as e:
        client_for(server, api_key="wrong").ask("hi")
    assert e.value.code == "jarvis_auth"


def test_follow_up_questions_carry_the_conversation():
    server = FakeJarvisServer()
    client = client_for(server)
    client.ask("first")
    client.ask("second")
    assert [m["content"] for m in server.chat_bodies[1]["messages"]] == [
        "first",
        "Sunny, 24 degrees.",
        "second",
    ]
    client.ask("third", reset=True)
    assert [m["content"] for m in server.chat_bodies[2]["messages"]] == ["third"]


def test_history_is_capped():
    server = FakeJarvisServer()
    client = client_for(server, max_turns=2)
    for i in range(5):
        client.ask(f"q{i}")
    assert len(server.chat_bodies[-1]["messages"]) == 2 * 2 + 1


def test_falls_back_to_the_model_list_when_info_has_no_model():
    server = FakeJarvisServer(model="")
    assert client_for(server).ask("hi").model == "fallback-model"


def test_jarvis_error_status_is_reported():
    server = FakeJarvisServer()
    server.status = 500
    with pytest.raises(JarvisError) as e:
        client_for(server).ask("hi")
    assert e.value.code == "jarvis_error" and "engine down" in e.value.message


def test_jarvis_not_running():
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    client = JarvisClient(
        "http://127.0.0.1:8000", transport=httpx.MockTransport(refuse)
    )
    with pytest.raises(JarvisError) as e:
        client.ask("hi")
    assert e.value.code == "jarvis_down" and e.value.status == 503
    assert "jarvis serve" in e.value.message


def test_jarvis_timeout():
    def slow(request):
        raise httpx.ReadTimeout("too slow", request=request)

    client = JarvisClient("http://127.0.0.1:8000", transport=httpx.MockTransport(slow))
    with pytest.raises(JarvisError) as e:
        client.ask("hi")
    assert e.value.code == "jarvis_timeout"


def test_failed_question_is_not_kept_in_history():
    server = FakeJarvisServer()
    client = client_for(server)
    server.status = 500
    with pytest.raises(JarvisError):
        client.ask("lost")
    server.status = 200
    client.ask("kept")
    assert [m["content"] for m in server.chat_bodies[-1]["messages"]] == ["kept"]


def test_empty_question_is_refused():
    with pytest.raises(JarvisError) as e:
        client_for(FakeJarvisServer()).ask("   ")
    assert e.value.status == 400


def test_long_question_is_truncated():
    server = FakeJarvisServer()
    client_for(server).ask("x" * 10_000)
    assert len(server.chat_bodies[0]["messages"][0]["content"]) == 4000


# ---- through the Voice Clip HTTP endpoint ----


def test_ask_endpoint_returns_reply_and_never_touches_pc(base_url, app, pc):
    code, body = call(base_url + "/ask", {"text": "聽日天氣點？"})
    j = json.loads(body)
    assert code == 200
    assert j == {
        "question": "聽日天氣點？",
        "reply": "Tomorrow will be sunny.",
        "model": "fake-model",
        "seconds": j["seconds"],
    }
    assert app.jarvis.questions == [("聽日天氣點？", False)]
    assert pc.untouched


def test_ask_endpoint_cleans_google_text(base_url, app):
    call(
        base_url + "/ask?clean=1&punct=0",
        {"text": "誒我諗住啊聽日去圖書館，好唔好？", "language": "yue-Hant-HK"},
    )
    assert app.jarvis.questions == [("我諗住聽日去圖書館好唔好", False)]


def test_ask_endpoint_passes_typed_text_verbatim(base_url, app):
    call(base_url + "/ask", {"text": "Um, what is 2+2?"})
    assert app.jarvis.questions == [("Um, what is 2+2?", False)]


def test_ask_endpoint_reset(base_url, app):
    call(base_url + "/ask", {"text": "hi", "reset": True})
    assert app.jarvis.questions == [("hi", True)]


def test_ask_endpoint_empty_text_asks_nothing(base_url, app):
    code, body = call(base_url + "/ask?clean=1", {"text": "嗯", "language": "yue"})
    assert code == 200 and json.loads(body) == {"question": "", "reply": ""}
    assert app.jarvis.questions == []


def test_ask_endpoint_reports_jarvis_down(base_url, app, pc):
    app.jarvis.error = JarvisError("jarvis_down", "Jarvis is not running", 503)
    code, body = call(base_url + "/ask", {"text": "hi"})
    assert code == 503 and json.loads(body)["code"] == "jarvis_down"
    assert pc.untouched


def test_ask_endpoint_switched_off(base_url, app):
    app.jarvis = None
    code, body = call(base_url + "/ask", {"text": "hi"})
    assert code == 503 and json.loads(body)["code"] == "ask_off"


def test_ask_endpoint_logs_question_and_reply(base_url, app, tmp_path):
    app.log_path = tmp_path / "log.txt"
    call(base_url + "/ask", {"text": "hi"})
    log = app.log_path.read_text(encoding="utf-8")
    assert "ask" in log and "question='hi'" in log and "Tomorrow will be sunny." in log


def test_ask_end_to_end_with_real_client(base_url, app, pc):
    server = FakeJarvisServer(api_key="oj_sk_key")
    app.jarvis = client_for(server, api_key="oj_sk_key")
    code, body = call(base_url + "/ask", {"text": "hello"})
    assert code == 200 and json.loads(body)["reply"] == "Sunny, 24 degrees."
    # the phone's token is never forwarded to Jarvis
    assert all("X-Token" not in r.headers for r in server.requests)
    assert pc.untouched


def test_ask_end_to_end_jarvis_down(base_url, app):
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    app.jarvis = JarvisClient(
        "http://127.0.0.1:1", transport=httpx.MockTransport(refuse)
    )
    code, body = call(base_url + "/ask", {"text": "hello"})
    j = json.loads(body)
    assert code == 503 and j["code"] == "jarvis_down" and "jarvis serve" in j["error"]
