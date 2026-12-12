"""Forward "Ask Jarvis" questions from the phone to the local Jarvis API server.

The phone only ever talks to the Voice Clip server with its own token; this
module calls the Jarvis OpenAI-compatible endpoint on the PC
(``POST /v1/chat/completions``) with the Jarvis API key when one is
configured. The key never reaches the phone.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import httpx

MAX_QUESTION_CHARS = 4000
DEFAULT_MAX_TURNS = 6


class JarvisError(Exception):
    """A problem talking to Jarvis, with a code the phone page understands."""

    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass
class JarvisReply:
    text: str
    model: str


class JarvisClient:
    """A tiny conversation with Jarvis: keeps the last few turns for follow-ups."""

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str = "",
        timeout: float = 120.0,
        max_turns: int = DEFAULT_MAX_TURNS,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout
        self._max_turns = max_turns
        self._transport = transport
        self._history: list[dict[str, str]] = []
        self._lock = threading.Lock()

    def _client(self) -> httpx.Client:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        return httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(self._timeout, connect=3.0),
            transport=self._transport,
            trust_env=False,  # never route the local call through a proxy
        )

    def reset(self) -> None:
        with self._lock:
            self._history.clear()

    @staticmethod
    def _check(response: httpx.Response) -> None:
        if response.status_code == 401:
            raise JarvisError(
                "jarvis_auth",
                "Jarvis rejected the API key. Set OPENJARVIS_API_KEY or "
                "[server.auth] api_key in config.toml to the key Jarvis uses.",
                502,
            )
        if response.status_code >= 400:
            detail = ""
            try:
                detail = str(response.json().get("detail", ""))
            except ValueError:
                detail = response.text[:200]
            raise JarvisError(
                "jarvis_error",
                f"Jarvis answered {response.status_code}"
                + (f": {detail}" if detail else ""),
                502,
            )

    def _model(self, client: httpx.Client) -> str:
        r = client.get("/v1/info")
        self._check(r)
        model = str(r.json().get("model", "") or "")
        if model:
            return model
        r = client.get("/v1/models")
        self._check(r)
        data = r.json().get("data", []) or []
        if not data:
            raise JarvisError("jarvis_error", "Jarvis has no model loaded", 502)
        return str(data[0].get("id", ""))

    def models(self) -> tuple[str, list[str]]:
        """Jarvis's default model and the models it can chat with."""
        try:
            with self._client() as client:
                r = client.get("/v1/info", timeout=3.0)
                self._check(r)
                default = str(r.json().get("model", "") or "")
                r = client.get("/v1/models", timeout=5.0)
                self._check(r)
                data = r.json().get("data", []) or []
        except httpx.ConnectError as exc:
            raise JarvisError(
                "jarvis_down", f"Jarvis is not running at {self.base_url}", 503
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise JarvisError("jarvis_error", f"Jarvis call failed: {exc}") from exc
        ids = [str(m.get("id", "")) for m in data if isinstance(m, dict)]
        return default, [i for i in ids if i]

    def ask(
        self, question: str, *, reset: bool = False, model: str | None = None
    ) -> JarvisReply:
        question = question.strip()
        if not question:
            raise JarvisError("empty", "nothing to ask", 400)
        question = question[:MAX_QUESTION_CHARS]
        with self._lock:
            if reset:
                self._history.clear()
            messages = self._history + [{"role": "user", "content": question}]
            try:
                with self._client() as client:
                    model = model or self._model(client)
                    r = client.post(
                        "/v1/chat/completions",
                        json={"model": model, "messages": messages, "stream": False},
                    )
                    self._check(r)
                    body = r.json()
            except httpx.ConnectError as exc:
                raise JarvisError(
                    "jarvis_down",
                    f"Jarvis is not running at {self.base_url}. "
                    "Start it on the PC with: jarvis serve",
                    503,
                ) from exc
            except httpx.TimeoutException as exc:
                raise JarvisError(
                    "jarvis_timeout", "Jarvis took too long to answer", 504
                ) from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise JarvisError("jarvis_error", f"Jarvis call failed: {exc}") from exc
            try:
                text = str(body["choices"][0]["message"].get("content") or "").strip()
            except (KeyError, IndexError, TypeError, AttributeError) as exc:
                raise JarvisError(
                    "jarvis_error", "Jarvis sent an answer in an unknown format"
                ) from exc
            self._history = (messages + [{"role": "assistant", "content": text}])[
                -2 * self._max_turns :
            ]
            return JarvisReply(text=text, model=model)
