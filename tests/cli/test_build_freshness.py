"""Tests for the stale build checks behind ``jarvis buddy`` and ``jarvis serve``."""

from __future__ import annotations

import importlib
import os

import openjarvis
from openjarvis.cli._build_freshness import build_is_stale

serve_mod = importlib.import_module("openjarvis.cli.serve")


def _touch(path, when):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    os.utime(path, (when, when))
    return path


def test_missing_build_or_source_is_not_stale(tmp_path):
    source = tmp_path / "src"
    _touch(source / "a.ts", 2_000)
    assert not build_is_stale([tmp_path / "out" / "index.js"], source)
    built = _touch(tmp_path / "out" / "index.js", 1_000)
    assert not build_is_stale([built], tmp_path / "missing")
    assert build_is_stale([built], source)


def test_oldest_output_decides(tmp_path):
    source = tmp_path / "src"
    _touch(source / "deep" / "b.tsx", 1_500)
    newer = _touch(tmp_path / "out" / "main.js", 2_000)
    older = _touch(tmp_path / "out" / "index.html", 1_000)
    assert not build_is_stale([newer], source)
    assert build_is_stale([newer, older], source)


class _Console:
    def __init__(self):
        self.lines = []

    def print(self, text):
        self.lines.append(text)


def _checkout(tmp_path, monkeypatch, *, build_time, source_time):
    package = tmp_path / "src" / "openjarvis"
    _touch(package / "server" / "static" / "index.html", build_time)
    _touch(tmp_path / "frontend" / "src" / "App.tsx", source_time)
    monkeypatch.setattr(openjarvis, "__file__", str(package / "__init__.py"))


def test_serve_warns_about_an_outdated_web_build(tmp_path, monkeypatch):
    _checkout(tmp_path, monkeypatch, build_time=1_000, source_time=2_000)
    console = _Console()
    serve_mod._warn_if_web_build_outdated(console, 8000)
    assert len(console.lines) == 1
    assert "port 8000" in console.lines[0]
    assert "npm run build" in console.lines[0]


def test_serve_is_quiet_when_the_build_is_current(tmp_path, monkeypatch):
    _checkout(tmp_path, monkeypatch, build_time=2_000, source_time=1_000)
    console = _Console()
    serve_mod._warn_if_web_build_outdated(console, 8000)
    assert console.lines == []
