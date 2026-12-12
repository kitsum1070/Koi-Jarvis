"""Shared fixtures for IG Digest tests. All data here is synthetic."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openjarvis.igdigest.settings import IgDigestSettings
from openjarvis.igdigest.store import CollectionStore

FIXTURES = Path(__file__).parent / "fixtures"
# Smallest valid JPEG header bytes; enough for file serving tests.
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


@pytest.fixture()
def settings(tmp_path: Path) -> IgDigestSettings:
    s = IgDigestSettings(
        data_dir=str(tmp_path / "igdigest"),
        browser_profile=str(tmp_path / "browser"),
        legacy_settings=str(tmp_path / "no-legacy.json"),
    )
    s.ensure_dirs()
    return s


@pytest.fixture()
def store(settings: IgDigestSettings):
    s = CollectionStore(settings.db_path, undo_days=settings.undo_days)
    yield s
    s.close()


def make_item(rid: str, verdict: str = "Silver", **extra) -> dict:
    item = {
        "id": rid,
        "url": f"https://www.instagram.com/reel/{rid}/",
        "creator": extra.pop("creator", "sample_creator"),
        "category": extra.pop("category", "Study"),
        "verdict": verdict,
        "title": extra.pop("title", f"Title for {rid}"),
        "takeaway": extra.pop("takeaway", "A short takeaway."),
        "insights": extra.pop("insights", ["First point", "Second point"]),
    }
    item.update(extra)
    return item


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def make_pending(settings: IgDigestSettings, rid: str, **meta) -> Path:
    d = settings.pending_dir / rid
    d.mkdir(parents=True, exist_ok=True)
    base = {
        "id": rid,
        "url": f"https://www.instagram.com/reel/{rid}/",
        "creator": "sample_creator",
        "caption": "How to cook rice properly",
        "posted": "2026-10-10",
        "duration": 42,
        "source": "following",
        "has_video": True,
        "collected": "2026-11-01T09:00:00",
    }
    base.update(meta)
    (d / "meta.json").write_text(json.dumps(base), encoding="utf-8")
    (d / "transcript.txt").write_text(
        "[00:01] Rinse the rice three times.", encoding="utf-8"
    )
    (d / "frames_01.jpg").write_bytes(JPEG)
    (settings.thumbs_dir / f"{rid}.jpg").write_bytes(JPEG)
    return d
