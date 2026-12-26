"""The buddy's example snapshot has the shape the service sends."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx

from .test_service import (  # noqa: F401
    _no_youtube_music,
    lrclib_has,
    play,
    record,
    session,
    svc,
)

EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "apps"
    / "desktop-buddy"
    / "src"
    / "shared"
    / "lyrics-snapshot.example.json"
)


def shape(value):
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    if isinstance(value, bool) or value is None:
        return type(value).__name__
    if isinstance(value, (int, float)):
        return "number"
    return type(value).__name__


@respx.mock
def test_snapshot_matches_the_buddy_example(svc):  # noqa: F811
    if not EXAMPLE.exists():
        pytest.skip("buddy sources are not in this checkout")
    svc.store.update_settings(online=True)
    lrclib_has(record())
    play(svc, session())

    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert shape(svc.snapshot()) == shape(example)
