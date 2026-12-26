"""Chat replies can be stopped, show their tools and use the client's settings."""

from __future__ import annotations

import json
import threading
import time
from collections import Counter

import httpx
import pytest

pytest.importorskip("fastapi")
uvicorn = pytest.importorskip("uvicorn")

from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.agents.orchestrator import OrchestratorAgent  # noqa: E402
from openjarvis.core.config import JarvisConfig  # noqa: E402
from openjarvis.core.events import EventBus, EventType  # noqa: E402
from openjarvis.core.reply_text import text_listener  # noqa: E402
from openjarvis.core.types import ToolResult  # noqa: E402
from openjarvis.engine._base import EngineContextLengthError  # noqa: E402
from openjarvis.server.app import create_app  # noqa: E402
from openjarvis.tools._stubs import BaseTool, ToolSpec  # noqa: E402

MODEL = "test-model"


def _call(name: str, call_id: str = "call_1", **arguments) -> dict:
    return {"id": call_id, "name": name, "arguments": json.dumps(arguments)}


class _Engine:
    """Answers from a script; a step may wait until it is released."""

    engine_id = "scripted"

    def __init__(self, *steps: dict) -> None:
        self.steps = list(steps)
        self.settings: list[tuple[float, int]] = []
        self.waiting = threading.Event()
        self.release = threading.Event()

    def generate(self, messages, *, model, temperature, max_tokens, **kwargs):
        self.settings.append((temperature, max_tokens))
        step = self.steps.pop(0)
        if step.get("wait"):
            self.waiting.set()
            assert self.release.wait(10)
        if "raise" in step:
            raise step["raise"]
        listener = text_listener()
        for word in step.get("content", "").split(" ")[:-1]:
            if listener is not None:
                listener(f"{word} ")
        return {
            "content": step.get("content", ""),
            "tool_calls": step.get("tool_calls", []),
            "usage": {},
            "finish_reason": "stop",
        }

    async def stream(self, messages, **kwargs):
        raise RuntimeError("stream failed")
        yield ""

    def health(self) -> bool:
        return True

    def list_models(self) -> list[str]:
        return [MODEL]


class _Tool(BaseTool):
    def __init__(self, name: str, run=None) -> None:
        self.tool_id = name
        self._run = run
        self.calls: list[dict] = []

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description="A test tool",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, **params) -> ToolResult:
        self.calls.append(params)
        content, success = (self._run or (lambda: ("Added.", True)))()
        return ToolResult(tool_name=self.tool_id, content=content, success=success)


class _Memory:
    def __init__(self) -> None:
        self.saved: list[tuple[str, str]] = []

    def submit(self, user: str, assistant: str) -> None:
        self.saved.append((user, assistant))

    def list_facts(self) -> list:
        return []


def _app(engine, *tools, memory=None, bus=None, **agent_options):
    config = JarvisConfig()
    config.analytics.enabled = False
    config.traces.enabled = False
    config.security.enabled = False
    config.intelligence.temperature = 0.4
    config.intelligence.max_tokens = 700
    agent = None
    if tools:
        agent = OrchestratorAgent(
            engine,
            MODEL,
            tools=list(tools),
            bus=bus,
            temperature=0.4,
            max_tokens=700,
            system_prompt="Test.",
            **agent_options,
        )
    return create_app(
        engine, MODEL, agent=agent, bus=bus, config=config, memory_service=memory
    )


def _body(text: str = "add milk to my list", **extra) -> dict:
    return {
        "model": MODEL,
        "messages": [{"role": "user", "content": text}],
        "stream": True,
        **extra,
    }


def _events(text: str) -> list[tuple[str, dict]]:
    """Every server-sent event as (name, data), without the final marker."""
    found = []
    for block in text.strip().split("\n\n"):
        name, data = "message", ""
        for line in block.split("\n"):
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = line[6:]
        if data != "[DONE]":
            found.append((name, json.loads(data)))
    return found


def _tool_events(text: str) -> list[tuple[str, dict]]:
    return [event for event in _events(text) if event[0].startswith("tool_call")]


def _reply(text: str) -> str:
    return "".join(
        data["choices"][0]["delta"].get("content") or ""
        for name, data in _events(text)
        if name == "message"
    )


@pytest.fixture
def serve():
    """Serve an app over a real socket, because only that can be hung up."""
    running = []

    def start(app) -> str:
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.time() + 20
        while not server.started and time.time() < deadline:
            time.sleep(0.02)
        assert server.started
        running.append((server, thread))
        port = server.servers[0].sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{port}"

    yield start
    for server, thread in running:
        server.should_exit = True
        thread.join(10)


def _hang_up_when(url: str, ready: threading.Event, text: str) -> None:
    with httpx.Client(base_url=url, timeout=20) as client:
        with client.stream("POST", "/v1/chat/completions", json=_body(text)) as resp:
            lines = resp.iter_lines()  # Dropping this would hang up early.
            next(lines)
            assert ready.wait(10)
    # The server notices the closed connection on its own event loop.
    time.sleep(0.5)


class TestStop:
    def test_no_tool_runs_after_the_connection_closes(self, serve):
        engine = _Engine(
            {"wait": True, "tool_calls": [_call("list_add")]},
            {"content": "Second reply."},
        )
        tool, memory = _Tool("list_add"), _Memory()
        url = serve(_app(engine, tool, memory=memory))

        _hang_up_when(url, engine.waiting, "add milk to my list")
        engine.release.set()
        reply = httpx.post(
            f"{url}/v1/chat/completions", json=_body("how are you?"), timeout=5
        )

        assert _reply(reply.text) == "Second reply."
        assert tool.calls == []
        assert memory.saved == [("how are you?", "Second reply.")]

    def test_a_running_tool_finishes_and_nothing_follows_it(self, serve):
        started, release = threading.Event(), threading.Event()

        def slow():
            started.set()
            assert release.wait(10)
            return "Added.", True

        first, second = _Tool("list_add", slow), _Tool("list_show")
        engine = _Engine({"tool_calls": [_call("list_add"), _call("list_show")]})
        url = serve(_app(engine, first, second, parallel_tools=False))

        _hang_up_when(url, started, "add milk to my list")
        release.set()
        time.sleep(0.3)

        assert len(first.calls) == 1
        assert second.calls == []
        assert len(engine.settings) == 1

    def test_a_stopped_request_gives_up_its_place_in_the_queue(self, serve):
        engine = _Engine(
            {"wait": True, "content": "First reply."}, {"content": "Third reply."}
        )
        tool = _Tool("list_add")
        url = serve(_app(engine, tool))
        first: list[str] = []

        def ask_first():
            resp = httpx.post(
                f"{url}/v1/chat/completions", json=_body("first question"), timeout=20
            )
            first.append(_reply(resp.text))

        thread = threading.Thread(target=ask_first)
        thread.start()
        assert engine.waiting.wait(10)
        _hang_up_when(url, engine.waiting, "second question")
        engine.release.set()
        thread.join(10)
        third = httpx.post(
            f"{url}/v1/chat/completions", json=_body("third question"), timeout=5
        )

        assert first == ["First reply."]
        assert _reply(third.text) == "Third reply."
        assert len(engine.settings) == 2

    def test_waiting_for_the_agent_ends_when_the_request_is_stopped(self):
        from openjarvis.core.run_control import RunControl, RunStopped
        from openjarvis.server.models import ChatCompletionRequest
        from openjarvis.server.routes import _get_agent_model_lock, _handle_agent

        agent = OrchestratorAgent(_Engine(), MODEL, temperature=0.4, max_tokens=700)
        run, ended = RunControl(), threading.Event()

        def wait_for_agent():
            with pytest.raises(RunStopped):
                _handle_agent(agent, MODEL, ChatCompletionRequest(**_body()), run=run)
            ended.set()

        with _get_agent_model_lock(agent):
            thread = threading.Thread(target=wait_for_agent, daemon=True)
            thread.start()
            assert not ended.wait(0.3)
            run.stop()
            assert ended.wait(5)
        thread.join(5)

    def test_a_quick_command_does_not_wait_for_another_reply(self, tmp_path):
        from openjarvis.server.models import ChatCompletionRequest
        from openjarvis.server.routes import _get_agent_model_lock, _handle_agent
        from openjarvis.traces.store import TraceStore

        tool = _Tool("media_control")
        agent = OrchestratorAgent(
            _Engine(), MODEL, tools=[tool], temperature=0.4, max_tokens=700
        )
        traces = TraceStore(tmp_path / "traces.db")
        replies = []

        def ask(text):
            request = ChatCompletionRequest(**_body(text))
            replies.append(_handle_agent(agent, MODEL, request, trace_store=traces))

        # The lock stands for a long reply that is still being written.
        with _get_agent_model_lock(agent):
            for text in ("pause", "what time is it?"):
                thread = threading.Thread(target=ask, args=(text,), daemon=True)
                thread.start()
                thread.join(5)
        assert len(replies) == 2 and len(tool.calls) == 1
        assert replies[1].choices[0].message.content.startswith("It's ")

        saved = {
            t.query: [s.step_type.value for s in t.steps] for t in traces.list_traces()
        }
        assert saved == {
            "pause": ["tool_call", "respond"],
            "what time is it?": ["respond"],
        }

    def test_a_stopped_quick_command_never_starts(self):
        from openjarvis.core.run_control import RunControl, RunStopped, use_run

        tool = _Tool("media_control")
        agent = OrchestratorAgent(
            _Engine(), MODEL, tools=[tool], temperature=0.4, max_tokens=700
        )
        run = RunControl()
        run.stop()
        with use_run(run), pytest.raises(RunStopped):
            agent.run("pause")
        assert tool.calls == []


class TestToolEvents:
    def test_one_tool_is_reported_before_the_reply(self):
        engine = _Engine(
            {"tool_calls": [_call("list_add", title="milk")]}, {"content": "Done."}
        )
        client = TestClient(_app(engine, _Tool("list_add")))
        text = client.post("/v1/chat/completions", json=_body()).text

        names = [name for name, _ in _events(text)]
        assert names[:4] == ["message", "tool_call_start", "tool_call_end", "message"]
        (_, start), (_, end) = _tool_events(text)
        assert start["tool"] == "list_add"
        assert start["arguments"] == {"title": "milk"}
        assert end["id"] == start["id"]
        assert (end["tool"], end["success"], end["result"]) == (
            "list_add",
            True,
            "Added.",
        )
        assert 0 <= end["latency"] < 5000

    def test_tools_that_run_together_are_all_reported(self):
        engine = _Engine(
            {
                "tool_calls": [
                    _call("list_add", "a", title="milk"),
                    _call("list_add", "b", title="eggs"),
                    _call("broken", "c"),
                ]
            },
            {"content": "Done."},
        )
        broken = _Tool("broken", lambda: ("No connection.", False))
        client = TestClient(_app(engine, _Tool("list_add"), broken))
        events = _tool_events(client.post("/v1/chat/completions", json=_body()).text)

        assert Counter(name for name, _ in events) == {
            "tool_call_start": 3,
            "tool_call_end": 3,
        }
        started = {d["id"] for name, d in events if name == "tool_call_start"}
        ended = {
            d["id"]: (d["tool"], d["success"])
            for name, d in events
            if name == "tool_call_end"
        }
        assert set(ended) == started
        assert Counter(ended.values()) == {("list_add", True): 2, ("broken", False): 1}

    def test_a_quick_command_reports_its_tool(self):
        tool = _Tool("media_control", lambda: ("Paused.", True))
        client = TestClient(_app(_Engine(), tool))
        text = client.post("/v1/chat/completions", json=_body("pause")).text

        assert [name for name, _ in _tool_events(text)] == [
            "tool_call_start",
            "tool_call_end",
        ]
        assert _reply(text) == "Paused."

    def test_what_a_tool_runs_itself_is_not_a_step_of_the_reply(self):
        from openjarvis.core.types import ToolCall
        from openjarvis.tools._stubs import ToolExecutor

        inner = _Tool("inner")

        def outer():
            result = ToolExecutor([inner]).execute(
                ToolCall(id="x", name="inner", arguments="{}")
            )
            return result.content, True

        engine = _Engine({"tool_calls": [_call("outer")]}, {"content": "Done."})
        client = TestClient(_app(engine, _Tool("outer", outer)))
        events = _tool_events(client.post("/v1/chat/completions", json=_body()).text)

        assert inner.calls == [{}]
        assert {data["tool"] for _, data in events} == {"outer"}

    def test_other_agents_on_the_shared_bus_stay_out_of_the_chat(self):
        bus = EventBus()

        def other_agent_at_work():
            bus.publish(EventType.TOOL_CALL_START, {"tool": "other", "arguments": {}})
            return "Added.", True

        engine = _Engine({"tool_calls": [_call("list_add")]}, {"content": "Done."})
        app = _app(engine, _Tool("list_add", other_agent_at_work), bus=bus)
        text = TestClient(app).post("/v1/chat/completions", json=_body()).text

        assert {data["tool"] for _, data in _tool_events(text)} == {"list_add"}


class TestFailures:
    def test_an_agent_failure_is_marked_and_keeps_its_text(self):
        engine = _Engine({"raise": RuntimeError("model crashed")})
        client = TestClient(_app(engine, _Tool("list_add")))
        text = client.post("/v1/chat/completions", json=_body()).text

        assert _reply(text) == "Sorry, an error occurred: model crashed"
        last = _events(text)[-1][1]
        assert last["error"] == {"message": "model crashed"}
        assert last["choices"][0]["finish_reason"] == "stop"

    def test_a_text_that_is_too_long_is_explained_in_plain_words(self):
        too_long = {"raise": EngineContextLengthError("n_ctx exceeded")}
        engine = _Engine(*[too_long] * 3)
        client = TestClient(_app(engine, _Tool("list_add")))
        text = client.post("/v1/chat/completions", json=_body()).text

        assert _reply(text).startswith("The input is too long")

    def test_a_failure_without_an_agent_is_marked_too(self):
        text = (
            TestClient(_app(_Engine())).post("/v1/chat/completions", json=_body()).text
        )
        assert _events(text)[-1][1]["error"] == {"message": "stream failed"}

    def test_a_normal_reply_has_no_error(self):
        client = TestClient(_app(_Engine({"content": "Hi."}), _Tool("list_add")))
        text = client.post("/v1/chat/completions", json=_body("hi there")).text
        assert all("error" not in data for _, data in _events(text))


class TestReplySettings:
    @pytest.mark.parametrize("stream", [True, False])
    def test_chosen_settings_last_for_one_request(self, stream):
        engine = _Engine(*[{"content": "Hi."}] * 3)
        client = TestClient(_app(engine, _Tool("list_add")))
        for extra in ({}, {"temperature": 1.9, "max_tokens": 9000}, {}):
            body = _body("tell me something nice", **extra) | {"stream": stream}
            assert client.post("/v1/chat/completions", json=body).status_code == 200
        assert engine.settings == [(0.4, 700), (1.9, 9000), (0.4, 700)]

    def test_one_setting_can_be_chosen_alone(self):
        engine = _Engine({"content": "Hi."})
        client = TestClient(_app(engine, _Tool("list_add")))
        client.post("/v1/chat/completions", json=_body("hi there", temperature=0))
        assert engine.settings == [(0, 700)]

    def test_settings_are_restored_after_a_failure(self):
        engine = _Engine({"raise": RuntimeError("no")}, {"content": "Hi."})
        client = TestClient(_app(engine, _Tool("list_add")))
        client.post("/v1/chat/completions", json=_body("hi there", max_tokens=300))
        client.post("/v1/chat/completions", json=_body("hi there"))
        assert engine.settings == [(0.4, 300), (0.4, 700)]

    def test_without_an_agent_the_configured_values_fill_the_gaps(self):
        engine = _Engine({"content": "Hi."}, {"content": "Hi."})
        client = TestClient(_app(engine))
        for extra in ({}, {"max_tokens": 300}):
            body = _body("hi there", **extra) | {"stream": False}
            client.post("/v1/chat/completions", json=body)
        assert engine.settings[0][0] == 0.4
        assert engine.settings[0][1] >= 700
        assert engine.settings[1] == (0.4, 300)

    def test_the_server_reports_its_own_settings(self):
        info = TestClient(_app(_Engine(), _Tool("list_add"))).get("/v1/info").json()
        assert (info["temperature"], info["max_tokens"]) == (0.4, 700)


class TestPreview:
    def test_a_client_that_asks_sees_the_reply_being_written(self):
        steps = [
            {"content": "One moment please.", "tool_calls": [_call("list_add")]},
            {"content": "Milk is on it."},
        ]
        client = TestClient(_app(_Engine(*steps), _Tool("list_add")))
        text = client.post("/v1/chat/completions", json=_body(preview=True)).text

        seen = [(n, d.get("text")) for n, d in _events(text) if n.startswith("reply")]
        assert seen == [
            ("reply_text", "One "),
            ("reply_text", "moment "),
            ("reply_withdrawn", None),
            ("reply_text", "Milk "),
            ("reply_text", "is "),
            ("reply_text", "on "),
        ]
        assert _reply(text) == "Milk is on it."

    def test_other_clients_get_the_finished_reply_only(self):
        client = TestClient(_app(_Engine({"content": "Hello there."}), _Tool("t")))
        text = client.post("/v1/chat/completions", json=_body("hi there")).text

        assert {name for name, _ in _events(text)} == {"message"}
        assert _reply(text) == "Hello there."
