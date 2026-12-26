"""Pictures in chat reach the local model, and nothing else."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.agents.native_react import NativeReActAgent  # noqa: E402
from openjarvis.agents.orchestrator import (  # noqa: E402
    _PICTURE_NOTE,
    OrchestratorAgent,
)
from openjarvis.core.config import JarvisConfig  # noqa: E402
from openjarvis.core.events import EventBus  # noqa: E402
from openjarvis.core.types import ToolResult  # noqa: E402
from openjarvis.engine.multi import MultiEngine  # noqa: E402
from openjarvis.engine.ollama import OllamaEngine  # noqa: E402
from openjarvis.memory.store import Fact  # noqa: E402
from openjarvis.security.guardrails import GuardrailsEngine  # noqa: E402
from openjarvis.server.app import create_app  # noqa: E402
from openjarvis.server.models import ChatMessage  # noqa: E402
from openjarvis.server.pictures import (  # noqa: E402
    MAX_PICTURE_BYTES,
    PictureError,
    check_pictures,
)
from openjarvis.telemetry.instrumented_engine import InstrumentedEngine  # noqa: E402
from openjarvis.tools._stubs import BaseTool, ToolSpec  # noqa: E402

MODEL = "qwen3.5:9b"
SEES = {"capabilities": ["completion", "vision", "tools"]}


def _picture(name: bytes = b"one") -> str:
    return base64.b64encode(b"\xff\xd8\xff" + name).decode()


class _Ollama(OllamaEngine):
    """The real engine, talking to a pretend Ollama that keeps what it was sent."""

    def __init__(self, show: dict | int = 404, host: str = "http://localhost:11434"):
        self.shown = show
        self.chats: list[dict] = []
        # The tool the model calls before it answers.
        self.wants: str | None = None
        self.says = "A slide about tides."
        super().__init__(host)
        self._async_transport = httpx.MockTransport(self._answer)

    def _make_client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self._host, transport=httpx.MockTransport(self._answer)
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL}]})
        if request.url.path == "/api/show":
            if isinstance(self.shown, int):
                return httpx.Response(self.shown, json={})
            return httpx.Response(200, json=self.shown)
        assert request.url.path == "/api/chat"
        self.chats.append(json.loads(request.content))
        message = {"content": self.says}
        if self.wants and self.chats[-1]["messages"][-1]["role"] == "user":
            message = {
                "content": "",
                "tool_calls": [{"function": {"name": self.wants, "arguments": {}}}],
            }
        reply = {"message": message, "done": True}
        return httpx.Response(200, json=reply)


class _CloudEngine:
    engine_id = "cloud"
    is_cloud = True

    def list_models(self) -> list[str]:
        return [MODEL]

    def generate(self, *args, **kwargs):
        raise AssertionError("a picture left this PC")

    stream = generate


class _Tool(BaseTool):
    def __init__(self, name: str, capability: str = "memory:read") -> None:
        self.tool_id = name
        self.capability = capability
        self.calls = 0

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description="A test tool",
            parameters={"type": "object", "properties": {}},
            required_capabilities=[self.capability],
        )

    def execute(self, **params) -> ToolResult:
        self.calls += 1
        return ToolResult(tool_name=self.tool_id, content="Paused.", success=True)


class _Memory:
    def __init__(self) -> None:
        self.saved: list[tuple[str, str]] = []

    def submit(self, user: str, assistant: str) -> None:
        self.saved.append((user, assistant))

    def list_facts(self) -> list[Fact]:
        return [Fact(text="Lives in Bristol", created_at=0.0)]


def _app(engine, agent=None, memory=None, trace_store=None):
    config = JarvisConfig()
    config.analytics.enabled = False
    config.traces.enabled = False
    config.security.enabled = False
    app = create_app(
        engine,
        MODEL,
        agent=agent,
        bus=EventBus() if trace_store else None,
        config=config,
        memory_service=memory,
    )
    app.state.trace_store = trace_store
    return TestClient(app)


def _agent(engine, *tools, kind=OrchestratorAgent):
    tools = list(tools) or [_Tool("media_control")]
    options = {"system_prompt": "Test."} if kind is OrchestratorAgent else {}
    return kind(engine, MODEL, tools=tools, **options)


def _ask(client, *messages, model: str = MODEL, stream: bool = True):
    body = {"model": model, "messages": list(messages), "stream": stream}
    return client.post("/v1/chat/completions", json=body)


def _user(text: str, *pictures: str) -> dict:
    return {"role": "user", "content": text, "images": list(pictures)}


def _sent(engine: _Ollama) -> list[tuple[str, str, list[str]]]:
    """The last chat Ollama got, without the system prompt."""
    return [
        (m["role"], m["content"], m.get("images", []))
        for m in engine.chats[-1]["messages"]
        if m["role"] != "system"
    ]


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("with_agent", [True, False])
def test_pictures_reach_the_model_with_their_own_messages(stream, with_agent):
    # The agent has tools, so it asks the model not to act on the picture.
    note = f"\n\n{_PICTURE_NOTE}" if with_agent else ""
    engine = _Ollama(SEES)
    wrapped = GuardrailsEngine(InstrumentedEngine(engine, EventBus()))
    client = _app(
        wrapped, agent=_agent(wrapped) if with_agent else None, memory=_Memory()
    )
    response = _ask(
        client,
        _user("what is this", _picture(b"old")),
        {"role": "assistant", "content": "A slide."},
        _user("and this", _picture(b"new"), _picture(b"newer")),
        stream=stream,
    )

    assert response.status_code == 200
    assert "A slide about tides." in response.text
    assert _sent(engine) == [
        ("user", f"what is this{note}", [_picture(b"old")]),
        ("assistant", "A slide.", []),
        ("user", f"and this{note}", [_picture(b"new"), _picture(b"newer")]),
    ]
    # Adding memories rebuilds every message; this checks that it happened.
    assert "Lives in Bristol" in engine.chats[-1]["messages"][0]["content"]


def test_a_picture_goes_to_the_model_even_with_the_words_of_a_command():
    engine, tool = _Ollama(SEES), _Tool("media_control")
    client = _app(engine, agent=_agent(engine, tool))

    _ask(client, _user("pause", _picture()))
    assert tool.calls == 0
    assert _sent(engine) == [("user", f"pause\n\n{_PICTURE_NOTE}", [_picture()])]
    _ask(client, _user("thanks", _picture()))
    assert len(engine.chats) == 2

    _ask(client, _user("what is this", _picture()), _user("pause"))
    assert tool.calls == 1


@pytest.mark.parametrize(
    ("text", "capability", "runs"),
    [
        ("when do I have to hand this in?", "memory:write", False),
        ("ok, and what's on this list", "memory:write", False),
        ("", "memory:write", False),
        ("when do I have to hand this in?", "memory:read", True),
        ("add this to my tasks", "memory:write", True),
        ("could you put this in my tasks?", "memory:write", True),
        ("when is this due? put it on my list", "memory:write", True),
    ],
)
def test_a_question_about_a_picture_changes_nothing(text, capability, runs):
    engine, tool = _Ollama(SEES), _Tool("quick_list_add", capability)
    engine.wants = "quick_list_add"
    client = _app(engine, agent=_agent(engine, tool))

    response = _ask(client, _user(text, _picture()))
    assert "A slide about tides." in response.text
    assert tool.calls == int(runs)
    assert ("Not done" in engine.chats[-1]["messages"][-1]["content"]) is not runs

    # A follow-up takes the picture along; without one, nothing is refused.
    _ask(client, _user("what is this", _picture()), _user(text or "what"))
    assert tool.calls == 2 * int(runs)
    tool.calls = 0
    _ask(client, _user("when is the next one?"))
    assert tool.calls == 1


@pytest.mark.parametrize(
    ("name", "capability", "text", "runs"),
    [
        ("web_search", "", "why does this not work?", False),
        ("web_search", "", "", False),
        ("web_search", "", "can you look this up?", True),
        ("web_search", "", "how much is this online?", True),
        ("web_search", "", "find me a cheaper one", True),
        ("open_on_pc", "code:execute", "why does this not work?", False),
        ("open_on_pc", "code:execute", "open the folder in this error", True),
        ("open_on_pc", "code:execute", "what is this? open it", True),
        ("google_calendar_events", "network:fetch", "am I free for this?", True),
    ],
)
def test_a_question_about_a_picture_stays_on_this_pc(name, capability, text, runs):
    engine, tool = _Ollama(SEES), _Tool(name, capability)
    engine.wants = name
    client = _app(engine, agent=_agent(engine, tool))
    assert "A slide about tides." in _ask(client, _user(text, _picture())).text
    assert tool.calls == int(runs)

    # A later question can be about something else.
    tool.calls = 0
    _ask(client, _user("what is this", _picture()), _user("who won the match?"))
    assert tool.calls == 1


def test_a_refused_change_is_not_claimed_as_done():
    engine, tool = _Ollama(SEES), _Tool("quick_list_add", "memory:write")
    engine.wants = "quick_list_add"
    engine.says = "It is due on Thursday. I've added it to your list."
    client = _app(engine, agent=_agent(engine, tool))
    reply = _ask(client, _user("when is this due", _picture())).text
    assert tool.calls == 0
    assert "It is due on Thursday." in reply
    assert "added it" not in reply


@pytest.mark.parametrize("with_agent", [True, False])
def test_a_reply_about_a_picture_is_not_learned_from(with_agent):
    engine, memory = _Ollama(SEES), _Memory()
    client = _app(engine, agent=_agent(engine) if with_agent else None, memory=memory)
    _ask(client, _user("this is my new car", _picture()))
    _ask(client, _user("this is my new car", _picture()), _user("what colour is it"))
    _ask(client, _user("hello there you"), _user("", _picture()))
    _ask(client, _user("I live in Bath now"))
    assert memory.saved == [
        ("this is my new car", ""),
        ("what colour is it", ""),
        ("I live in Bath now", "A slide about tides."),
    ]


@pytest.mark.parametrize("with_agent", [True, False])
def test_traces_do_not_keep_the_picture(with_agent):
    saved = []

    class Store:
        def save(self, trace):
            saved.append(repr(trace))

    engine = _Ollama(SEES)
    client = _app(
        engine, agent=_agent(engine) if with_agent else None, trace_store=Store()
    )
    _ask(client, _user("what is this", _picture(b"private")))
    assert len(saved) == 1
    assert "what is this" in saved[0]
    assert _picture(b"private") not in saved[0]


CLOUD = "runs in the cloud"


@pytest.mark.parametrize(
    ("model", "show", "reason"),
    [
        ("gpt-4o", SEES, CLOUD),
        ("qwen/qwen3-vl", SEES, CLOUD),
        ("qwen3-vl:235b-cloud", SEES, CLOUD),
        ("qwen3.5:cloud", SEES, CLOUD),
        (MODEL, {**SEES, "remote_host": "https://ollama.com:443"}, CLOUD),
        (MODEL, {"capabilities": ["completion", "tools"]}, "cannot look at pictures"),
        (MODEL, {"capabilities": []}, "cannot look at pictures"),
        (MODEL, 404, "is not installed"),
        (MODEL, 500, "did not describe"),
    ],
)
@pytest.mark.parametrize("with_agent", [True, False])
def test_other_models_are_never_sent_a_picture(model, show, reason, with_agent):
    engine = _Ollama(show)
    client = _app(engine, agent=_agent(engine) if with_agent else None)
    check = client.get("/v1/chat/pictures", params={"model": model})

    for stream in (True, False):
        # An earlier picture counts as much as a new one.
        for messages in (
            [_user("what is this", _picture())],
            [_user("what is this", _picture()), _user("and now")],
        ):
            response = _ask(client, *messages, model=model, stream=stream)
            assert response.status_code == (503 if show == 500 else 400)
            assert reason in response.json()["detail"]
    assert engine.chats == []
    if show == 500:
        assert check.status_code == 503
    else:
        assert check.json()["accepted"] is False
        assert reason in check.json()["reason"]


def test_a_cloud_engine_that_offers_the_same_name_gets_no_picture():
    cloud_first = MultiEngine([("cloud", _CloudEngine()), ("ollama", _Ollama(SEES))])
    response = _ask(_app(cloud_first), _user("what is this", _picture()))
    assert response.status_code == 400
    assert CLOUD in response.json()["detail"]

    local, cloud = _Ollama(SEES), _CloudEngine()
    local_first = MultiEngine([("ollama", local), ("cloud", cloud)])
    response = _ask(_app(local_first), _user("what is this", _picture()))
    assert response.status_code == 200
    assert local_first._engine_for(MODEL) is local


@pytest.mark.parametrize(
    ("host", "accepted"),
    [
        ("http://127.0.0.1:11434", True),
        ("http://[::1]:11434", True),
        ("http://0.0.0.0:11434", True),
        ("http://192.168.1.20:11434", False),
        ("https://localhost.example.com", False),
    ],
)
def test_ollama_must_run_on_this_pc(host, accepted):
    client = _app(_Ollama(SEES, host=host))
    answer = client.get("/v1/chat/pictures", params={"model": MODEL}).json()
    assert answer["accepted"] is accepted
    if not accepted:
        assert "another computer" in answer["reason"]


def test_an_agent_that_would_drop_the_picture_refuses_it():
    engine = _Ollama(SEES)
    client = _app(engine, agent=_agent(engine, kind=NativeReActAgent))
    response = _ask(client, _user("what is this", _picture()))
    assert response.status_code == 400
    assert "agent" in response.json()["detail"]
    assert _ask(client, _user("hello there")).status_code == 200


@pytest.mark.parametrize(
    ("messages", "reason"),
    [
        ([("user", [_picture()] * 5)], "at most 4"),
        ([("user", [_picture()] * 3), ("user", [_picture()] * 2)], "at most 4"),
        ([("assistant", [_picture()])], "Only user messages"),
        ([("user", ["not base64!"])], "PNG, JPEG or WebP"),
        ([("user", [base64.b64encode(b"<svg/>").decode()])], "PNG, JPEG or WebP"),
        ([("user", [_picture(b"x" * MAX_PICTURE_BYTES)])], "larger than 5 MB"),
    ],
)
def test_unusable_pictures_are_refused(messages, reason):
    with pytest.raises(PictureError, match=reason):
        check_pictures([ChatMessage(role=r, images=i) for r, i in messages])


def test_every_accepted_kind_of_picture():
    for head in (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF1234WEBP"):
        encoded = base64.b64encode(head + b"rest").decode()
        assert check_pictures([ChatMessage(role="user", images=[encoded])])
    assert not check_pictures([ChatMessage(role="user", content="hi", images=[])])
