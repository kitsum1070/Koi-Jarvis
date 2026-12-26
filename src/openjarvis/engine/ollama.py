"""Ollama inference engine backend."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator, Sequence
from typing import Any, Dict, List

import httpx

from openjarvis.core.registry import EngineRegistry
from openjarvis.core.reply_text import TextListener, text_listener
from openjarvis.core.run_control import current_run
from openjarvis.core.types import Message
from openjarvis.engine._base import (
    EngineConnectionError,
    EngineContextLengthError,
    InferenceEngine,
    estimate_prompt_tokens,
    looks_like_context_length_error,
    messages_to_dicts,
)
from openjarvis.engine._http_async import (
    STREAM_TRANSPORT_ERRORS,
    AsyncHTTPEngineMixin,
)
from openjarvis.engine._interruptible import InterruptibleClient
from openjarvis.engine._stubs import StreamChunk

logger = logging.getLogger(__name__)

# What Ollama answers when the model wrote a tool call it cannot read. That
# happens about once in 900 replies, and the next try is usually fine.
_BROKEN_TOOL_CALL = "XML syntax error"
_UNREADABLE_TWICE = "The model wrote something Jarvis could not read, twice in a row."
_BROKE_OFF = (
    "The reply broke off because the model wrote something Jarvis could not read."
)
# No more than this many lines on what was already done.
_MOST_CHANGES = 6


def _unreadable(text_shown: bool) -> str:
    """What to tell the user when a reply cannot be finished.

    Tools of earlier steps may have run by now. Whatever they changed is named,
    so that the user does not ask for it a second time.
    """
    start = _BROKE_OFF if text_shown else _UNREADABLE_TWICE
    run = current_run()
    if run is None:
        return (
            f"{start} Part of what you asked for may already be done, so please "
            "check before you ask again."
        )
    changes = run.changes
    if not changes:
        return f"{start} Nothing was done. Please send your message again."
    lines = [f"- {done}" for done in changes[:_MOST_CHANGES]]
    if len(changes) > _MOST_CHANGES:
        lines.append(f"- and {len(changes) - _MOST_CHANGES} more")
    return (
        f"{start} Before that, this was already done:\n\n"
        + "\n".join(lines)
        + "\n\nPlease leave that part out when you send your message again."
    )


class _BrokenToolCall(Exception):
    """Ollama could not read the model's tool call."""

    def __init__(self, text_shown: bool) -> None:
        super().__init__(_BROKEN_TOOL_CALL)
        # Whether part of the reply had already been passed on to the user.
        self.text_shown = text_shown


def _raise_if_broken_tool_call(resp: httpx.Response) -> None:
    if resp.status_code == 500 and _BROKEN_TOOL_CALL in resp.text:
        raise _BrokenToolCall(text_shown=False)


# Qwen3 treats ``/think`` and ``/no_think`` as soft-switch control tokens that
# toggle reasoning mode. Small models (e.g. qwen3:14b) fed a multi-line prompt
# sometimes emit one of these as the sole tool argument, e.g.
# ``{"command": "/no_think"}`` instead of the real command. Ollama parses that
# into a fully-formed tool_call via the model's chat template, so we have to
# drop it on our side before the agent executes garbage.
_QWEN_CONTROL_TOKENS = frozenset({"/think", "/no_think"})


def _is_control_token_only_args(raw_args: Any) -> bool:
    """Return True if tool-call arguments contain nothing but a Qwen3 token.

    ``raw_args`` may be a dict (Ollama's native shape) or a JSON / bare string.
    A call is considered degenerate only when it carries at least one control
    token and no other usable content, so legitimate calls such as
    ``{"command": "date"}`` or ``{"command": "echo /no_think"}`` are kept.
    """
    parsed: Any = raw_args
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
        except (json.JSONDecodeError, TypeError):
            parsed = raw_args

    if isinstance(parsed, str):
        return parsed.strip().lower() in _QWEN_CONTROL_TOKENS

    if not isinstance(parsed, dict) or not parsed:
        return False

    saw_token = False
    for value in parsed.values():
        if not isinstance(value, str):
            return False  # a non-string value is real content
        stripped = value.strip()
        if not stripped:
            continue
        if stripped.lower() in _QWEN_CONTROL_TOKENS:
            saw_token = True
        else:
            return False  # real string content
    return saw_token


def _default_num_ctx() -> int:
    """Default context window (tokens). Override with ``JARVIS_NUM_CTX``.

    Raised above Ollama's 4k default so an image (which costs many tokens)
    plus a real conversation fit. 16k is comfortable for small models on a
    typical consumer GPU.
    """
    try:
        return int(os.environ.get("JARVIS_NUM_CTX", "16384"))
    except ValueError:
        return 16384


def _keep_alive_value(value: str | int | float | None) -> str | int | float | None:
    """Normalise a configured ``keep_alive`` for Ollama's JSON API.

    Ollama takes a duration string ("30m") or a number of seconds, and reads
    a negative number as "keep loaded". A bare number written as a string
    ("-1") would be rejected as a duration without a unit, so it is sent as a
    number. ``None`` and empty strings mean "use Ollama's default".
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _ollama_request_options(
    *,
    temperature: float,
    max_tokens: int,
    kwargs: Dict[str, Any],
) -> Dict[str, Any]:
    """Build Ollama ``options`` dict from generate/stream kwargs."""
    options: Dict[str, Any] = {
        "temperature": temperature,
        "num_predict": max_tokens,
    }
    if kwargs.get("num_ctx") is not None:
        options["num_ctx"] = int(kwargs["num_ctx"])
    else:
        options["num_ctx"] = _default_num_ctx()
    if kwargs.get("num_gpu") is not None:
        options["num_gpu"] = int(kwargs["num_gpu"])
    return options


# Windows refuses a closed local port only after about two seconds, for each of
# the addresses of "localhost", so the connection gets less time than the answer.
_HEALTH_TIMEOUT = httpx.Timeout(2.0, connect=0.75)


@EngineRegistry.register("ollama")
class OllamaEngine(AsyncHTTPEngineMixin, InferenceEngine):
    """Ollama backend via its native HTTP API."""

    engine_id = "ollama"

    # A message that does not fit by itself is refused with "the prompt is longer
    # than the context length". Of a long chat, Ollama drops the start instead.
    _stream_400_signals_context_length = True

    _DEFAULT_HOST = "http://localhost:11434"

    def __init__(
        self,
        host: str | None = None,
        *,
        timeout: float = 1800.0,
        keep_alive: str | int | float | None = None,
    ) -> None:
        # Priority: explicit host (from config.toml) > OLLAMA_HOST env var > default
        if host is None:
            env_host = os.environ.get("OLLAMA_HOST")
            host = env_host or self._DEFAULT_HOST
        self._host = host.rstrip("/")
        # Sent with every request so the model stays loaded between messages;
        # reloading a model takes Ollama 15+ seconds on a consumer GPU.
        self._keep_alive = _keep_alive_value(keep_alive)
        # Used by the shared async streaming plumbing (AsyncHTTPEngineMixin) so a
        # wedged token read is bounded by ``timeout`` instead of hanging the
        # single event loop for the httpx default.
        self._timeout = timeout
        # Injection seam for tests: an ``httpx.MockTransport`` swapped in here drives
        # the async stream path with no real Ollama server. ``None`` in production so
        # httpx uses its default networking.
        self._async_transport: httpx.AsyncBaseTransport | None = None
        self._client = self._make_client()
        self._run_client = InterruptibleClient(self._make_client)
        # Last stream usage — captured from Ollama's final chunk
        self._last_stream_usage: Dict[str, int] = {}

    def _make_client(self) -> httpx.Client:
        return httpx.Client(base_url=self._host, timeout=self._timeout)

    def _chat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """The answer of ``/api/chat``, cut short if the current run is stopped.

        Ollama stops generating when the connection closes. Otherwise a stopped
        reply would keep the model busy, and the next message waiting. When
        someone listens to the text, it is passed on as it is written.

        A tool call that Ollama could not read is asked for once more, but only
        while nothing of the reply has been shown: a second reply would not
        continue the words already on the screen.
        """
        try:
            return self._chat_once(payload)
        except _BrokenToolCall as broken:
            if broken.text_shown:
                raise RuntimeError(_unreadable(text_shown=True)) from broken
        logger.warning("Ollama could not read the model's tool call; asking again")
        try:
            return self._chat_once(payload)
        except _BrokenToolCall as broken:
            raise RuntimeError(_unreadable(broken.text_shown)) from broken

    def _chat_once(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        listener = text_listener()
        if listener is not None:
            return self._chat_aloud(payload, listener)
        run = current_run()
        if run is None:
            resp = self._client.post("/api/chat", json=payload)
        else:
            resp = self._run_client.post("/api/chat", payload, run)
        _raise_if_broken_tool_call(resp)
        resp.raise_for_status()
        return resp.json()

    def _chat_aloud(
        self, payload: Dict[str, Any], listener: TextListener
    ) -> Dict[str, Any]:
        """Like ``_chat``, passing the text to *listener* as it is written."""
        payload = {**payload, "stream": True}
        run = current_run()
        request = (
            self._client.stream("POST", "/api/chat", json=payload)
            if run is None
            else self._run_client.stream("/api/chat", payload, run)
        )
        text: List[str] = []
        tool_calls: List[Dict[str, Any]] = []
        with request as resp:
            if not resp.is_success:
                resp.read()
                _raise_if_broken_tool_call(resp)
                resp.raise_for_status()
            for line in resp.iter_lines():
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    if _BROKEN_TOOL_CALL in str(chunk["error"]):
                        raise _BrokenToolCall(text_shown=bool(text))
                    raise RuntimeError(f"Ollama stopped: {chunk['error']}")
                message = chunk.get("message") or {}
                tool_calls.extend(message.get("tool_calls") or [])
                if message.get("content"):
                    text.append(message["content"])
                    listener(message["content"])
                if chunk.get("done"):
                    # The last line has the counts and timings of the reply.
                    message = {"content": "".join(text), "tool_calls": tool_calls}
                    return {**chunk, "message": message}
        raise RuntimeError("Ollama stopped before the reply was finished.")

    def _apply_keep_alive(self, payload: Dict[str, Any]) -> None:
        if self._keep_alive is not None:
            payload["keep_alive"] = self._keep_alive

    def prepare(self, model: str) -> None:
        """Load *model* into memory without generating anything.

        Uses the same context size as chat requests, because Ollama reloads
        the model when a request asks for a different one.
        """
        payload: Dict[str, Any] = {
            "model": model,
            "options": {"num_ctx": _default_num_ctx()},
        }
        self._apply_keep_alive(payload)
        try:
            resp = self._client.post("/api/generate", json=payload)
            resp.raise_for_status()
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise EngineConnectionError(
                f"Ollama not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:500] if exc.response else ""
            raise RuntimeError(
                f"Ollama returned {exc.response.status_code}: {body}"
            ) from exc

    def _is_loaded(self, model: str) -> bool:
        """Whether Ollama has *model* in memory; False when it does not say."""
        try:
            resp = self._client.get("/api/ps", timeout=5.0)
            resp.raise_for_status()
            loaded = resp.json().get("models") or []
        except (httpx.HTTPError, ValueError):
            return False
        return any(model in (item.get("name"), item.get("model")) for item in loaded)

    def context_window(self, model: str) -> int:
        return _default_num_ctx()

    def prepare_prompt(
        self,
        model: str,
        messages: Sequence[Message],
        tools: Sequence[Dict[str, Any]] = (),
    ) -> None:
        """Load *model* and let it read the start that every request shares.

        Only for a model that is not loaded yet. A loaded one may still remember
        a conversation, which reading something else would push out.
        """
        if self._is_loaded(model):
            self.prepare(model)
            return
        self.generate(messages, model=model, max_tokens=1, tools=list(tools))

    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        msg_dicts = messages_to_dicts(messages)
        # Ollama expects tool_call arguments as dicts, not JSON strings
        for md in msg_dicts:
            for tc in md.get("tool_calls", []):
                fn = tc.get("function", {})
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        fn["arguments"] = json.loads(args)
                    except (json.JSONDecodeError, TypeError):
                        pass
        payload: Dict[str, Any] = {
            "model": model,
            "messages": msg_dicts,
            "stream": False,
            "options": _ollama_request_options(
                temperature=temperature,
                max_tokens=max_tokens,
                kwargs=kwargs,
            ),
        }
        # Disable extended thinking by default (Qwen3.5 etc.).
        # When enabled, thinking tokens consume the entire budget and
        # the visible content comes back empty.
        if "think" not in kwargs:
            payload["think"] = False
        elif kwargs["think"] is not None:
            payload["think"] = kwargs["think"]
        self._apply_keep_alive(payload)
        # Pass tools if provided
        tools = kwargs.get("tools")
        if tools:
            payload["tools"] = tools

        # Apply structured output / JSON mode
        response_format = kwargs.get("response_format")
        if response_format is not None:
            from openjarvis.engine._stubs import ResponseFormat

            if isinstance(response_format, ResponseFormat):
                payload["format"] = "json"
            elif isinstance(response_format, dict):
                payload["format"] = "json"
        try:
            try:
                data = self._chat(payload)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 400 or not tools:
                    raise
                if looks_like_context_length_error(exc.response.text):
                    raise  # Without tools it might fit, but could do nothing.
                # Model may not support function calling -- retry without tools
                payload.pop("tools", None)
                data = self._chat(payload)
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise EngineConnectionError(
                f"Ollama not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:500]
            if looks_like_context_length_error(body):
                raise EngineContextLengthError(
                    f"The model's context window is too small: {body}"
                ) from exc
            raise RuntimeError(
                f"Ollama returned {exc.response.status_code}: {body}"
            ) from exc
        # prompt_eval_count = tokens actually evaluated (KV-cache-aware).
        # estimate_prompt_tokens = full prompt size (for cost comparison).
        # We report both so downstream can use the right one:
        #   prompt_tokens        → full size (what cloud would charge)
        #   prompt_tokens_evaluated → actual compute (with KV cache)
        reported_prompt = data.get("prompt_eval_count", 0)
        estimated_prompt = estimate_prompt_tokens(messages)
        prompt_tokens = max(reported_prompt, estimated_prompt)
        prompt_tokens_evaluated = (
            reported_prompt if reported_prompt > 0 else prompt_tokens
        )
        completion_tokens = data.get("eval_count", 0)
        content = data.get("message", {}).get("content", "")
        result: Dict[str, Any] = {
            "content": content,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "prompt_tokens_evaluated": prompt_tokens_evaluated,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            "model": data.get("model", model),
            "finish_reason": "stop",
        }
        # Extract timing from Ollama response (nanoseconds → seconds)
        result["ttft"] = data.get("prompt_eval_duration", 0) / 1e9
        result["engine_timing"] = {
            k: data[k]
            for k in (
                "total_duration",
                "load_duration",
                "prompt_eval_duration",
                "eval_duration",
            )
            if k in data
        }
        # Extract tool calls if present
        raw_tool_calls = data.get("message", {}).get("tool_calls", [])
        if raw_tool_calls:
            tool_calls = []
            for i, tc in enumerate(raw_tool_calls):
                fn = tc.get("function", {})
                raw_args = fn.get("arguments", "{}")
                if _is_control_token_only_args(raw_args):
                    logger.warning(
                        "Dropping Qwen3 control-token tool call %s(%r)",
                        fn.get("name", ""),
                        raw_args,
                    )
                    continue
                tool_calls.append(
                    {
                        "id": tc.get("id", f"call_{i}"),
                        "name": fn.get("name", ""),
                        "arguments": (
                            json.dumps(raw_args)
                            if isinstance(raw_args, dict)
                            else raw_args
                        ),
                    }
                )
            if tool_calls:
                result["tool_calls"] = tool_calls
        return result

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages_to_dicts(messages),
            "stream": True,
            "options": _ollama_request_options(
                temperature=temperature,
                max_tokens=max_tokens,
                kwargs=kwargs,
            ),
        }
        # Mirror generate()'s default: disable extended thinking unless the
        # caller opted in. Qwen3/etc. with thinking on can stall the visible
        # stream for 60+ seconds before any tokens reach the client, which
        # frontends interpret as a "Load failed" timeout.
        if "think" not in kwargs:
            payload["think"] = False
        elif kwargs["think"] is not None:
            payload["think"] = kwargs["think"]
        self._apply_keep_alive(payload)
        try:
            # ASYNC streaming: ``httpx.AsyncClient`` + ``aiter_lines`` never
            # blocks the event loop between tokens (the previous SYNC
            # ``self._client`` + ``iter_lines`` inside this ``async def`` blocked
            # the single uvicorn worker on every inter-token wait, serializing all
            # concurrent chats and letting one wedged read freeze the whole API).
            # The shared client keeps pooled connections across turns.
            client = self._get_async_client()
            async with client.stream("POST", "/api/chat", json=payload) as resp:
                # ``not is_success`` covers 3xx as well as 4xx/5xx and maps
                # to ``EngineConnectionError`` (matching the OpenAI-compat
                # path) instead of leaking a raw ``httpx.HTTPStatusError``.
                # With redirects off (the default) an unexpected 3xx would
                # otherwise fall through to ``aiter_lines`` and surface as a
                # silent EMPTY stream rather than a clean engine error.
                if not resp.is_success:
                    # Read the (short) error body before touching ``.text``:
                    # a streaming response is otherwise unread.
                    await resp.aread()
                    self._raise_stream_http_error(resp.status_code, resp.text)
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    content = chunk.get("message", {}).get("content", "")
                    if content:
                        yield content
                    if chunk.get("done", False):
                        reported_prompt = chunk.get("prompt_eval_count", 0)
                        est_prompt = estimate_prompt_tokens(messages)
                        full_prompt = max(reported_prompt, est_prompt)
                        evaluated = (
                            reported_prompt if reported_prompt > 0 else full_prompt
                        )
                        comp = chunk.get("eval_count", 0)
                        self._last_stream_usage = {
                            "prompt_tokens": full_prompt,
                            "prompt_tokens_evaluated": evaluated,
                            "completion_tokens": comp,
                            "total_tokens": full_prompt + comp,
                        }
                        break
        except STREAM_TRANSPORT_ERRORS as exc:
            # Transport failures (incl. a mid-stream server disconnect) map to a
            # clean error; the set is kept narrow (see STREAM_TRANSPORT_ERRORS)
            # so cancellation still propagates.
            raise EngineConnectionError(
                f"Ollama not reachable at {self._host}"
            ) from exc

    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """Yield ``StreamChunk``s including tool_calls.

        Unlike the default ``stream_full`` in the base class (which wraps
        ``stream()`` and drops tools), this posts to ``/api/chat`` with
        ``tools`` from kwargs and parses tool_calls out of the streamed
        response. Falls back to a tools-less retry on 400 (mirrors
        ``generate()``'s behaviour for models that don't support tools).
        """
        msg_dicts = messages_to_dicts(messages)
        for md in msg_dicts:
            for tc in md.get("tool_calls", []):
                fn = tc.get("function", {})
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        fn["arguments"] = json.loads(args)
                    except (json.JSONDecodeError, TypeError):
                        pass

        payload: Dict[str, Any] = {
            "model": model,
            "messages": msg_dicts,
            "stream": True,
            "options": _ollama_request_options(
                temperature=temperature,
                max_tokens=max_tokens,
                kwargs=kwargs,
            ),
        }
        if "think" not in kwargs:
            payload["think"] = False
        elif kwargs["think"] is not None:
            payload["think"] = kwargs["think"]
        self._apply_keep_alive(payload)

        tools = kwargs.get("tools")
        if tools:
            payload["tools"] = tools

        async for chunk in self._run_stream(
            payload, messages, retry_without_tools=bool(tools)
        ):
            yield chunk

    async def _run_stream(
        self,
        payload: Dict[str, Any],
        messages: Sequence[Message],
        *,
        retry_without_tools: bool,
    ) -> AsyncIterator[StreamChunk]:
        """Execute the streaming request and yield parsed StreamChunks."""
        try:
            # ASYNC streaming (see ``stream``): shared ``AsyncClient`` +
            # ``aiter_lines`` so rich streaming never stalls the event loop and
            # honours ``timeout``.
            client = self._get_async_client()
            async with client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code == 400:
                    await resp.aread()
                    if looks_like_context_length_error(resp.text):
                        self._raise_stream_http_error(resp.status_code, resp.text)
                if resp.status_code == 400 and retry_without_tools:
                    # Model doesn't support tools — retry without them.
                    # PRESERVED: this specific 400 path must still trigger the
                    # tools-less retry; only OTHER non-2xx responses map to
                    # EngineConnectionError below.
                    payload.pop("tools", None)
                    async for c in self._run_stream(
                        payload, messages, retry_without_tools=False
                    ):
                        yield c
                    return
                # ``not is_success`` covers 3xx as well as 4xx/5xx and maps
                # to ``EngineConnectionError`` (matching the OpenAI-compat
                # path) instead of leaking a raw ``httpx.HTTPStatusError``.
                # With redirects off (the default) an unexpected 3xx would
                # otherwise fall through to ``aiter_lines`` and surface as a
                # silent EMPTY stream rather than a clean engine error.
                if not resp.is_success:
                    await resp.aread()
                    self._raise_stream_http_error(resp.status_code, resp.text)

                finish_reason: str | None = None
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    message = chunk.get("message", {}) or {}
                    content = message.get("content", "")
                    raw_tool_calls = message.get("tool_calls") or []

                    if content:
                        yield StreamChunk(content=content)

                    if raw_tool_calls:
                        # Ollama emits fully-formed tool_calls in a single
                        # chunk (not fragmented). Convert to the
                        # OpenAI-delta fragment shape that agent_manager_routes
                        # expects in _merge_tool_call_fragments.
                        fragments: List[Dict[str, Any]] = []
                        for tc in raw_tool_calls:
                            fn = tc.get("function", {}) or {}
                            raw_args = fn.get("arguments", "{}")
                            if _is_control_token_only_args(raw_args):
                                logger.warning(
                                    "Dropping Qwen3 control-token tool call %s(%r)",
                                    fn.get("name", ""),
                                    raw_args,
                                )
                                continue
                            args_str = (
                                json.dumps(raw_args)
                                if isinstance(raw_args, dict)
                                else str(raw_args)
                            )
                            i = len(fragments)
                            fragments.append(
                                {
                                    "index": i,
                                    "id": tc.get("id", f"call_{i}"),
                                    "type": "function",
                                    "function": {
                                        "name": fn.get("name", ""),
                                        "arguments": args_str,
                                    },
                                }
                            )
                        if fragments:
                            yield StreamChunk(tool_calls=fragments)
                            finish_reason = "tool_calls"

                    if chunk.get("done", False):
                        reported_prompt = chunk.get("prompt_eval_count", 0)
                        est_prompt = estimate_prompt_tokens(messages)
                        full_prompt = max(reported_prompt, est_prompt)
                        evaluated = (
                            reported_prompt if reported_prompt > 0 else full_prompt
                        )
                        comp = chunk.get("eval_count", 0)
                        self._last_stream_usage = {
                            "prompt_tokens": full_prompt,
                            "prompt_tokens_evaluated": evaluated,
                            "completion_tokens": comp,
                            "total_tokens": full_prompt + comp,
                        }
                        if finish_reason is None:
                            finish_reason = chunk.get("done_reason") or "stop"
                        yield StreamChunk(
                            finish_reason=finish_reason,
                            usage=dict(self._last_stream_usage),
                        )
                        break
        except STREAM_TRANSPORT_ERRORS as exc:
            # See ``stream``: transport failures (incl. a mid-stream server
            # disconnect) map to a clean error; the set is kept narrow so
            # cancellation still propagates.
            raise EngineConnectionError(
                f"Ollama not reachable at {self._host}"
            ) from exc

    def list_models(self) -> List[str]:
        try:
            resp = self._client.get("/api/tags")
            resp.raise_for_status()
        except (
            httpx.ConnectError,
            httpx.TimeoutException,
            httpx.HTTPStatusError,
        ) as exc:
            logger.warning(
                "Failed to list models from Ollama at %s: %s",
                self._host,
                exc,
            )
            return []
        data = resp.json()
        return [m["name"] for m in data.get("models", [])]

    @property
    def host(self) -> str:
        """The address requests go to."""
        return self._host

    def show(self, model: str) -> Dict[str, Any]:
        """What Ollama says about an installed *model*, such as what it can do.

        ``{}`` if the model is not installed.
        """
        try:
            resp = self._client.post("/api/show", json={"model": model}, timeout=10.0)
            if resp.status_code == 404:
                return {}
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise EngineConnectionError(
                f"Ollama at {self._host} did not describe {model}"
            ) from exc
        return data if isinstance(data, dict) else {}

    def health(self) -> bool:
        try:
            resp = self._client.get("/api/tags", timeout=_HEALTH_TIMEOUT)
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("Ollama health check failed at %s: %s", self._host, exc)
            return False

    def close(self) -> None:
        self._client.close()
        self._run_client.close()
        self._close_async_client()


__all__ = ["OllamaEngine"]
