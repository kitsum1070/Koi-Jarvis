"""Tests for the Ollama engine backend."""

from __future__ import annotations

import json

import httpx
import pytest

try:
    import respx

    _HAS_RESPX = True
except ImportError:  # respx is an optional test-only dep; the async MockTransport
    respx = None  # type: ignore[assignment]  # pins below run without it.
    _HAS_RESPX = False

from openjarvis.core.events import EventBus
from openjarvis.core.registry import EngineRegistry
from openjarvis.core.types import Message, Role
from openjarvis.engine._base import EngineConnectionError, EngineContextLengthError
from openjarvis.engine.ollama import OllamaEngine, _is_control_token_only_args
from openjarvis.security.guardrails import GuardrailsEngine
from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

# respx-backed tests exercise the SYNC client paths (generate/list_models/health)
# and the respx-driven stream tests; they skip cleanly when respx is absent. The
# async pins in TestOllamaStreamIsAsyncAndBounded use httpx.MockTransport directly.
requires_respx = pytest.mark.skipif(
    not _HAS_RESPX, reason="respx not installed (optional test-only dependency)"
)


@pytest.fixture()
def engine() -> OllamaEngine:
    EngineRegistry.register_value("ollama", OllamaEngine)
    return OllamaEngine(host="http://testhost:11434")


@requires_respx
class TestOllamaGenerate:
    def test_generate_returns_content(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "message": {"role": "assistant", "content": "Hello!"},
                        "model": "qwen3:8b",
                        "prompt_eval_count": 10,
                        "eval_count": 5,
                    },
                )
            )
            result = engine.generate(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            )
        assert result["content"] == "Hello!"
        assert result["usage"]["prompt_tokens"] == 10
        assert result["usage"]["completion_tokens"] == 5
        assert result["usage"]["total_tokens"] == 15

    def test_generate_connection_error(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.post("http://testhost:11434/api/chat").mock(
                side_effect=httpx.ConnectError("refused")
            )
            with pytest.raises(EngineConnectionError):
                engine.generate(
                    [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
                )


@requires_respx
class TestOllamaListModels:
    def test_list_models(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.get("http://testhost:11434/api/tags").mock(
                return_value=httpx.Response(
                    200,
                    json={"models": [{"name": "qwen3:8b"}, {"name": "llama3.2:3b"}]},
                )
            )
            models = engine.list_models()
        assert models == ["qwen3:8b", "llama3.2:3b"]


@requires_respx
class TestOllamaHealth:
    def test_health_true(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.get("http://testhost:11434/api/tags").mock(
                return_value=httpx.Response(200, json={"models": []})
            )
            assert engine.health() is True

    def test_health_false(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.get("http://testhost:11434/api/tags").mock(
                side_effect=httpx.ConnectError("refused")
            )
            assert engine.health() is False


class TestControlTokenFilter:
    """Qwen3 ``/think`` / ``/no_think`` soft-switch tokens sometimes leak into
    tool-call arguments on small models (e.g. ``{"command": "/no_think"}``).
    Such a call is never valid and must be dropped before execution.
    """

    @pytest.mark.parametrize(
        "raw_args",
        [
            {"command": "/no_think"},
            {"command": "/think"},
            {"command": "  /no_think  "},
            {"command": "/NO_THINK"},
            "/no_think",
            json.dumps({"command": "/no_think"}),
            {"command": "/no_think", "note": ""},
        ],
    )
    def test_detects_control_token_only(self, raw_args) -> None:
        assert _is_control_token_only_args(raw_args) is True

    @pytest.mark.parametrize(
        "raw_args",
        [
            {"command": "date"},
            {"command": "echo /no_think"},
            {"query": "what is /no_think"},
            {"command": "date", "note": "/no_think"},
            {"timeout": 30},
            {},
            "date",
            "not json at all",
        ],
    )
    def test_keeps_legitimate_args(self, raw_args) -> None:
        assert _is_control_token_only_args(raw_args) is False


@requires_respx
class TestOllamaGenerateControlToken:
    def test_generate_drops_control_token_tool_call(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "shell_exec",
                                        "arguments": {"command": "/no_think"},
                                    }
                                }
                            ],
                        },
                        "model": "qwen3:14b",
                    },
                )
            )
            result = engine.generate(
                [Message(role=Role.USER, content="run date")],
                model="qwen3:14b",
                tools=[{"type": "function", "function": {"name": "shell_exec"}}],
            )
        assert not result.get("tool_calls")

    def test_generate_keeps_valid_tool_call(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "shell_exec",
                                        "arguments": {"command": "date"},
                                    }
                                }
                            ],
                        },
                        "model": "qwen3:14b",
                    },
                )
            )
            result = engine.generate(
                [Message(role=Role.USER, content="run date")],
                model="qwen3:14b",
                tools=[{"type": "function", "function": {"name": "shell_exec"}}],
            )
        assert len(result["tool_calls"]) == 1
        assert json.loads(result["tool_calls"][0]["arguments"]) == {"command": "date"}

    def test_generate_drops_only_control_token_among_many(
        self, engine: OllamaEngine
    ) -> None:
        with respx.mock:
            respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "shell_exec",
                                        "arguments": {"command": "/no_think"},
                                    }
                                },
                                {
                                    "function": {
                                        "name": "shell_exec",
                                        "arguments": {"command": "date"},
                                    }
                                },
                            ],
                        },
                        "model": "qwen3:14b",
                    },
                )
            )
            result = engine.generate(
                [Message(role=Role.USER, content="run date")],
                model="qwen3:14b",
                tools=[{"type": "function", "function": {"name": "shell_exec"}}],
            )
        assert len(result["tool_calls"]) == 1
        assert json.loads(result["tool_calls"][0]["arguments"]) == {"command": "date"}


@requires_respx
class TestOllamaStreamFullControlToken:
    @pytest.mark.asyncio
    async def test_stream_full_drops_control_token_tool_call(
        self, engine: OllamaEngine
    ) -> None:
        lines = [
            json.dumps(
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "shell_exec",
                                    "arguments": {"command": "/no_think"},
                                }
                            }
                        ],
                    },
                    "done": True,
                }
            ),
        ]
        body = "\n".join(lines)
        with respx.mock:
            respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(200, text=body)
            )
            chunks = []
            async for chunk in engine.stream_full(
                [Message(role=Role.USER, content="run date")],
                model="qwen3:14b",
                tools=[{"type": "function", "function": {"name": "shell_exec"}}],
            ):
                chunks.append(chunk)
        assert all(not c.tool_calls for c in chunks)


@requires_respx
class TestOllamaStream:
    @pytest.mark.asyncio
    async def test_stream_yields_content(self, engine: OllamaEngine) -> None:
        lines = [
            json.dumps({"message": {"content": "Hello"}, "done": False}),
            json.dumps({"message": {"content": " world"}, "done": True}),
        ]
        body = "\n".join(lines)
        with respx.mock:
            respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(200, text=body)
            )
            tokens = []
            async for tok in engine.stream(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            ):
                tokens.append(tok)
        assert "Hello" in tokens


def _ndjson_transport(lines: list[str]) -> httpx.MockTransport:
    body = "\n".join(lines) + "\n"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    return httpx.MockTransport(handler)


class TestOllamaStreamIsAsyncAndBounded:
    """Regression pins: the Ollama stream paths are async (never iterate the SYNC
    httpx client between tokens, which blocked the single uvicorn worker on every
    inter-token wait) and a mid-stream disconnect is bounded and mapped to a clean
    error. Uses httpx.MockTransport directly, so it runs without respx."""

    @pytest.mark.asyncio
    async def test_stream_does_not_use_blocking_sync_client(self) -> None:
        # PIN: the old code iterated ``self._client`` (a SYNC httpx.Client) via
        # ``iter_lines`` inside this ``async def``. The async path must not touch the
        # sync client at all — swap in a bomb that explodes if ``.stream`` is used.
        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = _ndjson_transport(
            [
                json.dumps({"message": {"content": "Hi"}, "done": False}),
                json.dumps({"message": {"content": " there"}, "done": True}),
            ]
        )

        class _Boom:
            def stream(self, *a, **k):  # pragma: no cover - must never run
                raise AssertionError("streaming used the blocking sync client")

        engine._client = _Boom()  # type: ignore[assignment]
        tokens = [
            tok
            async for tok in engine.stream(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            )
        ]
        assert tokens == ["Hi", " there"]

    @pytest.mark.asyncio
    async def test_stream_full_does_not_use_blocking_sync_client(self) -> None:
        # stream_full delegates to _run_stream; prove that path is async too.
        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = _ndjson_transport(
            [
                json.dumps({"message": {"content": "Hi"}, "done": False}),
                json.dumps(
                    {"message": {"content": "", "tool_calls": []}, "done": True}
                ),
            ]
        )

        class _Boom:
            def stream(self, *a, **k):  # pragma: no cover - must never run
                raise AssertionError("stream_full used the blocking sync client")

        engine._client = _Boom()  # type: ignore[assignment]
        chunks = [
            c
            async for c in engine.stream_full(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            )
        ]
        assert any(c.content == "Hi" for c in chunks)

    @pytest.mark.asyncio
    async def test_timeout_is_applied_to_async_stream_client(self) -> None:
        # The configured timeout must be APPLIED to the async stream client, so a
        # wedged read is actually bounded (not just stored on the engine).
        engine = OllamaEngine(host="http://localhost:11434", timeout=0.05)
        assert engine._timeout == 0.05
        client = engine._make_async_client()
        try:
            assert client.timeout == httpx.Timeout(0.05)
        finally:
            await client.aclose()

    @pytest.mark.asyncio
    async def test_mid_stream_disconnect_maps_to_connection_error(self) -> None:
        # PIN: a server dying MID-STREAM raises httpx.RemoteProtocolError from
        # aiter_lines; it must surface as a clean EngineConnectionError, not raw.
        class _MidStreamCrashStream(httpx.AsyncByteStream):
            def __init__(self, request: httpx.Request) -> None:
                self._request = request

            async def __aiter__(self):
                yield b'{"message": {"content": "Hi"}, "done": false}\n'
                raise httpx.RemoteProtocolError(
                    "peer closed connection mid-stream", request=self._request
                )

            async def aclose(self) -> None:  # pragma: no cover - trivial
                pass

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, stream=_MidStreamCrashStream(request))

        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = httpx.MockTransport(handler)
        tokens: list[str] = []
        with pytest.raises(EngineConnectionError):
            async for tok in engine.stream(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            ):
                tokens.append(tok)
        # The disconnect happened AFTER the first token was delivered (mid-stream).
        assert tokens == ["Hi"]


class TestOllamaStreamHttpErrorMapping:
    """Regression pins: Ollama streaming non-2xx responses map to the same
    ``EngineConnectionError`` as the OpenAI-compat engine (via
    ``_raise_stream_http_error``), instead of leaking a raw
    ``httpx.HTTPStatusError`` from ``raise_for_status()``. A 3xx must NOT fall
    through to a silent empty stream. Uses ``httpx.MockTransport`` directly, so
    it runs without respx."""

    @staticmethod
    def _status_transport(
        status: int, *, text: str = "", headers: dict | None = None
    ) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(status, text=text, headers=headers or {})

        return httpx.MockTransport(handler)

    @pytest.mark.asyncio
    async def test_stream_500_maps_to_connection_error(self) -> None:
        # PIN: the old code called ``resp.raise_for_status()`` and leaked a raw
        # httpx.HTTPStatusError on a streaming 500. It must now be a clean
        # EngineConnectionError carrying the status + body, like the compat path.
        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = self._status_transport(500, text="internal boom")
        tokens: list[str] = []
        with pytest.raises(EngineConnectionError) as excinfo:
            async for tok in engine.stream(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            ):
                tokens.append(tok)
        assert not isinstance(excinfo.value, httpx.HTTPStatusError)
        assert "500" in str(excinfo.value)
        assert "internal boom" in str(excinfo.value)
        assert tokens == []

    @pytest.mark.asyncio
    async def test_stream_full_500_maps_to_connection_error(self) -> None:
        # Same pin for the rich (_run_stream-backed) path.
        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = self._status_transport(500, text="internal boom")
        with pytest.raises(EngineConnectionError) as excinfo:
            async for _ in engine.stream_full(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            ):
                pass
        assert not isinstance(excinfo.value, httpx.HTTPStatusError)
        assert "500" in str(excinfo.value)
        assert "internal boom" in str(excinfo.value)

    @pytest.mark.asyncio
    async def test_stream_3xx_maps_to_connection_error_not_silent(self) -> None:
        # PIN: with redirects off, a 3xx must map to EngineConnectionError, NOT
        # fall through to ``aiter_lines`` as a silent empty stream.
        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = self._status_transport(
            302, headers={"location": "http://elsewhere/api/chat"}
        )
        tokens: list[str] = []
        with pytest.raises(EngineConnectionError) as excinfo:
            async for tok in engine.stream(
                [Message(role=Role.USER, content="Hi")], model="qwen3:8b"
            ):
                tokens.append(tok)
        assert "302" in str(excinfo.value)
        assert tokens == []

    @pytest.mark.asyncio
    async def test_too_long_is_said_and_not_tried_without_tools(self) -> None:
        """Without its tools the request may fit, but Jarvis could do nothing."""
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(
                400,
                json={
                    "error": "the prompt is longer than the context length currently "
                    "available to the model; shorten the prompt"
                },
            )

        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = httpx.MockTransport(handler)
        engine._client = httpx.Client(
            base_url="http://localhost:11434", transport=httpx.MockTransport(handler)
        )
        asked = {
            "model": "qwen3:8b",
            "tools": [{"type": "function", "function": {"name": "shell_exec"}}],
        }
        messages = [Message(role=Role.USER, content="Hi")]
        with pytest.raises(EngineContextLengthError):
            engine.generate(messages, **asked)
        with pytest.raises(EngineContextLengthError):
            async for _ in engine.stream_full(messages, **asked):
                pass
        assert len(requests) == 2

    def test_context_window_follows_the_setting(self, monkeypatch) -> None:
        engine = OllamaEngine(host="http://localhost:11434")
        assert InstrumentedEngine(engine, EventBus()).context_window("m") == 16384
        monkeypatch.setenv("JARVIS_NUM_CTX", "8192")
        assert GuardrailsEngine(engine).context_window("m") == 8192

    @pytest.mark.asyncio
    async def test_400_tools_retry_still_fires(self) -> None:
        # REGRESSION GUARD: the tools-retry (400 WITH tools -> retry WITHOUT
        # tools) must keep working; only OTHER non-2xx map to
        # EngineConnectionError. A 400 carrying tools must NOT be treated as a
        # generic connection error.
        calls: list[bool] = []  # whether each request carried "tools"

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            had_tools = "tools" in payload
            calls.append(had_tools)
            if had_tools:
                return httpx.Response(400, text="model does not support tools")
            body = (
                json.dumps({"message": {"content": "recovered"}, "done": True}) + "\n"
            )
            return httpx.Response(200, text=body)

        engine = OllamaEngine(host="http://localhost:11434")
        engine._async_transport = httpx.MockTransport(handler)
        chunks = [
            c
            async for c in engine.stream_full(
                [Message(role=Role.USER, content="Hi")],
                model="qwen3:8b",
                tools=[{"type": "function", "function": {"name": "shell_exec"}}],
            )
        ]
        # First request had tools (400), second retried without them (200).
        assert calls == [True, False]
        assert any(c.content == "recovered" for c in chunks)


@requires_respx
class TestOllamaKeepAlive:
    def test_chat_sends_keep_alive_when_set(self) -> None:
        engine = OllamaEngine(host="http://testhost:11434", keep_alive="2h")
        with respx.mock:
            route = respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(
                    200, json={"message": {"content": "ok"}, "model": "m"}
                )
            )
            engine.generate([Message(role=Role.USER, content="Hi")], model="m")
        assert json.loads(route.calls[0].request.content)["keep_alive"] == "2h"

    def test_chat_leaves_keep_alive_to_ollama_by_default(
        self, engine: OllamaEngine
    ) -> None:
        with respx.mock:
            route = respx.post("http://testhost:11434/api/chat").mock(
                return_value=httpx.Response(
                    200, json={"message": {"content": "ok"}, "model": "m"}
                )
            )
            engine.generate([Message(role=Role.USER, content="Hi")], model="m")
        assert "keep_alive" not in json.loads(route.calls[0].request.content)

    def test_prepare_loads_the_model_with_the_chat_context_size(
        self, monkeypatch
    ) -> None:
        monkeypatch.setenv("JARVIS_NUM_CTX", "8192")
        engine = OllamaEngine(host="http://testhost:11434", keep_alive=-1)
        with respx.mock:
            route = respx.post("http://testhost:11434/api/generate").mock(
                return_value=httpx.Response(200, json={"done": True})
            )
            engine.prepare("qwen3:8b")
        body = json.loads(route.calls[0].request.content)
        assert body == {
            "model": "qwen3:8b",
            "options": {"num_ctx": 8192},
            "keep_alive": -1,
        }
        assert "prompt" not in body

    def test_prepare_reports_an_unreachable_ollama(self, engine: OllamaEngine) -> None:
        with respx.mock:
            respx.post("http://testhost:11434/api/generate").mock(
                side_effect=httpx.ConnectError("refused")
            )
            with pytest.raises(EngineConnectionError):
                engine.prepare("qwen3:8b")


BROKEN = httpx.Response(
    500, json={"error": "XML syntax error on line 4: unexpected EOF"}
)
ANSWER = {"message": {"role": "assistant", "content": "It is at noon."}, "done": True}


def _lines(*chunks: dict) -> httpx.Response:
    """A reply as Ollama sends it while it is written."""
    return httpx.Response(200, content="\n".join(json.dumps(c) for c in chunks))


def _written(text: str) -> dict:
    return {"message": {"role": "assistant", "content": text}}


@requires_respx
class TestBrokenToolCall:
    """The model now and then writes a tool call that Ollama cannot read."""

    ASK = [Message(role=Role.USER, content="When is the essay due?")]

    def _ask(self, engine: OllamaEngine, *replies: httpx.Response):
        with respx.mock:
            route = respx.post("http://testhost:11434/api/chat").mock(
                side_effect=list(replies)
            )
            try:
                return engine.generate(self.ASK, model="qwen3:8b"), route.call_count
            except RuntimeError as exc:
                return exc, route.call_count

    def _ask_live(self, engine: OllamaEngine, *replies: httpx.Response):
        from openjarvis.core.reply_text import listen_to_text

        shown: list[str] = []
        with listen_to_text(shown.append):
            result, calls = self._ask(engine, *replies)
        return result, calls, shown

    def test_the_request_is_sent_once_more(self, engine: OllamaEngine) -> None:
        result, calls = self._ask(engine, BROKEN, httpx.Response(200, json=ANSWER))
        assert result["content"] == "It is at noon."
        assert calls == 2

    def test_a_second_failure_gives_a_plain_sentence(
        self, engine: OllamaEngine
    ) -> None:
        error, calls = self._ask(engine, BROKEN, BROKEN, BROKEN)
        assert calls == 2
        assert isinstance(error, RuntimeError)
        assert "could not read, twice in a row" in str(error)
        assert "XML" not in str(error) and "500" not in str(error)

    def test_other_errors_are_not_tried_again(self, engine: OllamaEngine) -> None:
        stopped = httpx.Response(500, json={"error": "model runner has stopped"})
        error, calls = self._ask(engine, stopped, httpx.Response(200, json=ANSWER))
        assert calls == 1
        assert "Ollama returned 500" in str(error)
        full = httpx.Response(400, json={"error": "XML syntax error on line 1"})
        error, calls = self._ask(engine, full, httpx.Response(200, json=ANSWER))
        assert calls == 1 and "Ollama returned 400" in str(error)

    def test_a_live_reply_is_asked_for_again_before_any_text(
        self, engine: OllamaEngine
    ) -> None:
        good = _lines(_written("It is "), _written("at noon."), {"done": True})
        result, calls, shown = self._ask_live(engine, BROKEN, good)
        assert (result["content"], calls) == ("It is at noon.", 2)
        assert shown == ["It is ", "at noon."]

        broke_at_once = _lines({"error": "XML syntax error on line 2: unexpected EOF"})
        good = _lines(_written("It is at noon."), {"done": True})
        result, calls, shown = self._ask_live(engine, broke_at_once, good)
        assert (result["content"], calls) == ("It is at noon.", 2)
        assert shown == ["It is at noon."]

    def test_a_live_reply_is_never_repeated_once_text_was_shown(
        self, engine: OllamaEngine
    ) -> None:
        broke_later = _lines(
            _written("Let me add that."),
            {"error": "XML syntax error on line 2: unexpected EOF"},
        )
        good = _lines(_written("Done."), {"done": True})
        error, calls, shown = self._ask_live(engine, broke_later, good)
        assert calls == 1 and shown == ["Let me add that."]
        assert isinstance(error, RuntimeError)
        assert "broke off" in str(error)
        assert "XML" not in str(error)

    def test_a_live_reply_that_fails_twice_gives_a_plain_sentence(
        self, engine: OllamaEngine
    ) -> None:
        error, calls, shown = self._ask_live(engine, BROKEN, BROKEN, BROKEN)
        assert calls == 2 and shown == []
        assert "could not read, twice in a row" in str(error)

    def test_a_live_reply_keeps_its_other_errors(self, engine: OllamaEngine) -> None:
        other = _lines({"error": "out of memory"})
        good = _lines(_written("Done."), {"done": True})
        error, calls, shown = self._ask_live(engine, other, good)
        assert calls == 1 and "Ollama stopped: out of memory" in str(error)

    def _ask_in_run(self, engine: OllamaEngine, done: tuple[str, ...], *replies):
        from openjarvis.core.run_control import RunControl, use_run

        run = RunControl()
        for line in done:
            run.note_change(line)
        with use_run(run):
            return self._ask(engine, *replies)

    def test_what_was_already_done_is_named(self, engine: OllamaEngine) -> None:
        reminder = "Reminder #1 set for 09:00 tomorrow (Thu 24 Dec): call mum."
        added = "Added milk to Shopping."
        error, calls = self._ask_in_run(engine, (reminder, added), BROKEN, BROKEN)
        assert calls == 2
        told = str(error)
        assert f"- {reminder}\n- {added}" in told
        assert "Nothing was done" not in told
        assert "leave that part out" in told
        assert "XML" not in told

    def test_a_reply_that_changed_nothing_says_so(self, engine: OllamaEngine) -> None:
        error, _ = self._ask_in_run(engine, (), BROKEN, BROKEN)
        assert "Nothing was done. Please send your message again." in str(error)

    def test_a_reply_that_broke_off_names_what_was_done(
        self, engine: OllamaEngine
    ) -> None:
        from openjarvis.core.reply_text import listen_to_text

        broke_later = _lines(
            _written("And the milk"),
            {"error": "XML syntax error on line 2: unexpected EOF"},
        )
        with listen_to_text(lambda text: None):
            error, calls = self._ask_in_run(
                engine, ("Added eggs to Shopping.",), broke_later
            )
        assert calls == 1
        assert "broke off" in str(error)
        assert "- Added eggs to Shopping." in str(error)
        assert "Nothing" not in str(error)

    def test_outside_a_run_nothing_is_claimed(self, engine: OllamaEngine) -> None:
        error, _ = self._ask(engine, BROKEN, BROKEN)
        assert "Nothing was done" not in str(error)
        assert "may already be done" in str(error)
        assert "Please send your message again" not in str(error)
