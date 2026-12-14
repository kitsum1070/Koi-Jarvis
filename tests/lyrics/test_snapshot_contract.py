"""The buddy's example snapshot has the shape the service sends."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from openjarvis.lyrics.providers import LRCLIB_URL

from .test_service import LRC, _no_youtube_music, play, session, svc  # noqa: F401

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
    respx.get(f"{LRCLIB_URL}/api/get").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 7,
                "trackName": "Song",
                "artistName": "Artist",
                "albumName": "",
                "duration": 201,
                "instrumental": False,
                "syncedLyrics": LRC,
                "plainLyrics": "one\ntwo\nthree",
            },
        )
    )
    play(svc, session())

    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert shape(svc.snapshot()) == shape(example)
