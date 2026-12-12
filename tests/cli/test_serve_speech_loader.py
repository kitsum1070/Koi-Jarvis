"""``jarvis serve`` loads speech recognition after the server has started."""

from __future__ import annotations

import importlib
import threading
import time
from types import SimpleNamespace

import pytest
from rich.console import Console

# ``openjarvis.cli.serve`` the attribute is the click command, not the module.
serve_mod = importlib.import_module("openjarvis.cli.serve")


class _App:
    """Just enough of a FastAPI app: ``state`` and ``on_event``."""

    def __init__(self) -> None:
        self.state = SimpleNamespace()
        self.handlers: dict = {}

    def on_event(self, name: str):  # noqa: ANN201
        def register(fn):  # noqa: ANN001, ANN202
            self.handlers[name] = fn
            return fn

        return register


@pytest.fixture(autouse=True)
def preloaded(monkeypatch):  # noqa: ANN001, ANN201
    """Record chat preloads instead of importing torch in the test process."""
    calls: list = []
    monkeypatch.setattr(serve_mod, "_preload_chat_modules", lambda: calls.append(1))
    return calls


def _wait_until_loaded(app: _App) -> None:
    deadline = time.monotonic() + 5
    while app.state.speech_loading and time.monotonic() < deadline:
        time.sleep(0.01)


def test_speech_loads_in_background_once_the_server_starts(monkeypatch) -> None:
    backend = SimpleNamespace(backend_id="fake")
    release = threading.Event()
    calls = []

    def fake_get_speech_backend(config):  # noqa: ANN001, ANN202
        calls.append(config)
        release.wait(5)
        return backend

    monkeypatch.setattr(
        "openjarvis.speech._discovery.get_speech_backend", fake_get_speech_backend
    )
    app = _App()
    config = object()
    serve_mod._load_speech_in_background(app, config, Console(quiet=True))

    # Nothing is loaded before the server starts, and the routes see "loading".
    assert calls == []
    assert app.state.speech_backend is None
    assert app.state.speech_loading is True

    app.handlers["startup"]()
    # The startup handler returns at once; loading carries on in the thread.
    assert app.state.speech_loading is True
    release.set()
    _wait_until_loaded(app)

    assert calls == [config]
    assert app.state.speech_loading is False
    assert app.state.speech_backend is backend


def test_failed_speech_load_leaves_no_backend(monkeypatch) -> None:
    def broken(config):  # noqa: ANN001, ANN202
        raise RuntimeError("no model")

    monkeypatch.setattr("openjarvis.speech._discovery.get_speech_backend", broken)
    app = _App()
    serve_mod._load_speech_in_background(app, object(), Console(quiet=True))
    app.handlers["startup"]()
    _wait_until_loaded(app)

    assert app.state.speech_loading is False
    assert app.state.speech_backend is None


def test_chat_modules_preload_after_speech(monkeypatch, preloaded) -> None:
    monkeypatch.setattr(
        "openjarvis.speech._discovery.get_speech_backend", lambda config: None
    )
    app = _App()
    serve_mod._load_speech_in_background(app, object(), Console(quiet=True))
    assert preloaded == []
    app.handlers["startup"]()
    deadline = time.monotonic() + 5
    while not preloaded and time.monotonic() < deadline:
        time.sleep(0.01)
    assert preloaded == [1]
    assert app.state.speech_loading is False
