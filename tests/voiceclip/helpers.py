"""Fakes and an HTTP helper for Voice Clip tests (no real clipboard, keys or sound)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

TOKEN = "test-token"


class FakePC:
    """Stands in for openjarvis.voiceclip.win32."""

    def __init__(self):
        self.clipboard: list[str] = []
        self.keys: list[tuple] = []

    def set_clipboard(self, text: str) -> None:
        self.clipboard.append(text)

    def press_ctrl_v(self) -> None:
        self.keys.append(("v", ("ctrl",)))

    def send_keys(self, key: str, modifiers=()) -> None:
        self.keys.append((key, tuple(modifiers)))

    def press_backspaces(self, n: int) -> None:
        self.keys.append(("backspace", n))

    @property
    def untouched(self) -> bool:
        return not self.clipboard and not self.keys


class FakeTranscriber:
    name = "fake"

    def __init__(self, text: str = "誒我諗住聽日去圖書館。", lang: str = "yue"):
        self.calls: list[str] = []
        self.fail = False
        self.text, self.lang = text, lang

    def transcribe(self, audio: bytes, language: str = "auto"):
        self.calls.append(language)
        if self.fail:
            raise RuntimeError("model broke")
        return self.text, self.lang


class FakeJarvis:
    """Stands in for JarvisClient."""

    def __init__(self, reply: str = "Tomorrow will be sunny."):
        self.questions: list[tuple[str, bool]] = []
        self.reply = reply
        self.error = None

    def ask(self, question: str, *, reset: bool = False, model: str | None = None):
        from openjarvis.voiceclip.jarvis_proxy import JarvisReply

        self.questions.append((question, reset))
        self.models_used = getattr(self, "models_used", []) + [model]
        if self.error is not None:
            raise self.error
        return JarvisReply(text=self.reply, model=model or "fake-model")

    def models(self):
        if self.error is not None:
            raise self.error
        return "fake-model", ["fake-model", "other-model"]


def call(url, body=None, token=TOKEN, ctype="application/json", headers=None):
    data = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body
    req = urllib.request.Request(
        url, data=data, method="POST" if data is not None else "GET"
    )
    if token:
        req.add_header("X-Token", token)
    if data is not None:
        req.add_header("Content-Type", ctype)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
