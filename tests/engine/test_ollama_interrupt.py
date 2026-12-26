"""A stopped run closes its Ollama request, so the model is free at once."""

from __future__ import annotations

import json
import select
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openjarvis.core.run_control import RunControl, RunStopped, use_run
from openjarvis.core.types import Message, Role
from openjarvis.engine._base import EngineConnectionError
from openjarvis.engine.ollama import OllamaEngine


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.slow = threading.Event()
        self.received = threading.Event()
        self.client_left = threading.Event()
        self.connections = set()

    def handle_error(self, request, client_address):
        pass


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _Server

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.connections.add(self.client_address)
        self.server.received.set()
        if self.server.slow.is_set():
            # Readable without a new request means the client hung up.
            if select.select([self.connection], [], [], 10)[0]:
                self.server.client_left.set()
            self.close_connection = True
            return
        body = json.dumps({"message": {"content": "hello"}, "done": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    server = _Server()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def engine(server):
    engine = OllamaEngine(host=f"http://127.0.0.1:{server.server_port}")
    yield engine
    engine.close()


def _generate(engine):
    return engine.generate([Message(role=Role.USER, content="hi")], model="m")


@pytest.mark.parametrize("connection", ["new", "kept"])
def test_stopping_closes_the_waiting_request(server, engine, connection):
    if connection == "kept":
        with use_run(RunControl()):
            _generate(engine)
        server.received.clear()
    server.slow.set()
    run = RunControl()
    outcome = []

    def reply():
        with use_run(run):
            try:
                outcome.append(_generate(engine))
            except Exception as exc:  # noqa: BLE001
                outcome.append(exc)

    thread = threading.Thread(target=reply)
    thread.start()
    assert server.received.wait(5)
    started = time.perf_counter()
    run.stop()
    thread.join(5)

    assert time.perf_counter() - started < 3
    assert [type(result) for result in outcome] == [RunStopped]
    assert server.client_left.wait(5)

    server.slow.clear()
    with use_run(RunControl()):
        assert _generate(engine)["content"] == "hello"


def test_stopping_one_run_leaves_another_request_alone(server, engine):
    stopped, other = RunControl(), RunControl()
    with use_run(other):
        assert _generate(engine)["content"] == "hello"
    stopped.stop()
    with use_run(stopped), pytest.raises(RunStopped):
        _generate(engine)
    with use_run(other):
        assert _generate(engine)["content"] == "hello"


def test_runs_reuse_their_connection(server, engine):
    for _ in range(3):
        with use_run(RunControl()):
            _generate(engine)
    assert len(server.connections) == 1


def test_an_unreachable_server_is_still_reported_as_such():
    engine = OllamaEngine(host="http://127.0.0.1:9", timeout=5)
    try:
        with use_run(RunControl()), pytest.raises(EngineConnectionError):
            _generate(engine)
    finally:
        engine.close()


class TestTextAsItIsWritten:
    """With a listener the reply is streamed, and comes back as before."""

    LINES = [
        {"message": {"content": "Hel"}},
        {"message": {"content": "lo"}},
        {
            "message": {
                "content": "",
                "tool_calls": [{"function": {"name": "t", "arguments": {"a": 1}}}],
            }
        },
        {"message": {"content": ""}, "done": True, "eval_count": 7},
    ]

    @staticmethod
    def _engine(respond):
        import httpx

        engine = OllamaEngine(host="http://test")
        transport = httpx.MockTransport(respond)
        engine._make_client = lambda: httpx.Client(
            base_url="http://test", transport=transport
        )
        engine._client = engine._make_client()
        engine._run_client._make_client = engine._make_client
        return engine

    @pytest.mark.parametrize("run", [None, RunControl()])
    def test_each_piece_is_heard_and_the_reply_is_whole(self, run):
        import httpx

        from openjarvis.core.reply_text import listen_to_text

        asked = []

        def respond(request):
            asked.append(json.loads(request.content)["stream"])
            return httpx.Response(200, text="\n".join(map(json.dumps, self.LINES)))

        heard = []
        with use_run(run), listen_to_text(heard.append):
            reply = _generate(self._engine(respond))

        assert asked == [True]
        assert heard == ["Hel", "lo"]
        assert reply["content"] == "Hello"
        assert reply["usage"]["completion_tokens"] == 7
        assert [call["name"] for call in reply["tool_calls"]] == ["t"]

    def test_a_model_without_tools_is_asked_again_without_them(self):
        import httpx

        from openjarvis.core.reply_text import listen_to_text

        def respond(request):
            if "tools" in json.loads(request.content):
                return httpx.Response(400, json={"error": "no tools"})
            return httpx.Response(200, text="\n".join(map(json.dumps, self.LINES)))

        with listen_to_text(lambda text: None):
            reply = self._engine(respond).generate(
                [Message(role=Role.USER, content="hi")], model="m", tools=[{}]
            )
        assert reply["content"] == "Hello"

    @pytest.mark.parametrize("last", [{"error": "out of memory"}, None])
    def test_a_reply_that_breaks_off_is_an_error(self, last):
        import httpx

        from openjarvis.core.reply_text import listen_to_text

        lines = [self.LINES[0], *([last] if last else [])]

        def respond(request):
            return httpx.Response(200, text="\n".join(map(json.dumps, lines)))

        with listen_to_text(lambda text: None), pytest.raises(RuntimeError):
            _generate(self._engine(respond))


class TestReadingAhead:
    """A model that has to be loaded also reads the start of every request."""

    MESSAGES = [Message(role=Role.USER, content="Hello")]
    TOOLS = [{"function": {"name": "t"}}]

    def _asked(self, loaded):
        import httpx

        asked = []

        def respond(request):
            if request.url.path == "/api/ps":
                return httpx.Response(200, json={"models": loaded})
            asked.append((request.url.path, json.loads(request.content)))
            return httpx.Response(200, json={"message": {"content": ""}, "done": True})

        engine = TestTextAsItIsWritten._engine(respond)
        engine.prepare_prompt("m:9b", self.MESSAGES, self.TOOLS)
        return asked

    def test_a_model_that_is_not_loaded_reads_the_start(self):
        [(path, body)] = self._asked([{"name": "other:4b", "model": "other:4b"}])
        assert path == "/api/chat"
        assert body["tools"] == self.TOOLS
        assert body["messages"][0]["content"] == "Hello"
        assert body["options"]["num_predict"] == 1

    def test_a_loaded_model_keeps_what_it_remembers(self):
        [(path, body)] = self._asked([{"name": "m:9b", "model": "m:9b"}])
        assert path == "/api/generate"
        assert "prompt" not in body
