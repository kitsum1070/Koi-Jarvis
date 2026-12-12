"""Preparing reels and photo posts, with yt-dlp and ffmpeg faked.

The fake yt-dlp copies what the real one does for Instagram posts (checked
offline against yt-dlp 2026.08 with a stand-in extractor): a photo post has
no video formats, so plain yt-dlp writes nothing and fails with "There is no
video in this post"; with ``--ignore-no-formats-error`` it writes the info
JSON and the photo (as the thumbnail), then fails with "No video formats
found!" for each photo.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from openjarvis.igdigest import media

from .conftest import JPEG

PHOTO, VIDEO, CAROUSEL, BROKEN = "photo", "video", "carousel", "broken"


class FakeTools:
    """Stands in for ``media.run``: yt-dlp by post kind, ffmpeg writes its output."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.ytdlp_args: list = []

    def __call__(self, cmd, timeout=600):
        cmd = [str(c) for c in cmd]
        if "--write-info-json" in cmd:
            return self._ytdlp(cmd)
        out = cmd[-1].replace("%02d", "01")
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(JPEG)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def _ytdlp(self, cmd):
        self.ytdlp_args = cmd
        folder = Path(cmd[cmd.index("-o") + 1]).parent
        rid = cmd[-1].rstrip("/").rsplit("/", 1)[-1]
        ignore = "--ignore-no-formats-error" in cmd
        info = {
            "id": rid,
            "description": "Caption from the post",
            "channel": "sample_creator",
            "upload_date": "20261201",
        }

        def write(name, video=False):
            (folder / f"{name}.info.json").write_text(
                json.dumps({**info, "id": name, "duration": 12.4 if video else None}),
                encoding="utf-8",
            )
            (folder / f"{name}.jpg").write_bytes(JPEG)
            if video:
                (folder / f"{name}.mp4").write_bytes(b"video")

        def fail(text):
            return subprocess.CompletedProcess(cmd, 1, "", text + "\n")

        if self.kind == VIDEO:
            write(rid, video=True)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if self.kind == BROKEN:
            write(rid)
            return fail(
                "ERROR: unable to download video data: HTTP Error 403: Forbidden"
            )
        if self.kind == PHOTO:
            if not ignore:
                return fail(f"ERROR: [Instagram] {rid}: There is no video in this post")
            write(rid)
            return fail(f"ERROR: [Instagram] {rid}: No video formats found!")
        # A carousel of a photo then a video.
        (folder / f"{rid}.info.json").write_text(json.dumps(info), encoding="utf-8")
        if ignore:
            write(f"{rid}a")
        write(f"{rid}b", video=True)
        return fail(f"ERROR: [Instagram] {rid}a: No video formats found!")


@pytest.fixture()
def tools(monkeypatch):
    def use(kind: str) -> FakeTools:
        fake = FakeTools(kind)
        monkeypatch.setattr(media, "run", fake)
        monkeypatch.setattr(media, "ytdlp_command", lambda s: ["yt-dlp"])
        return fake

    return use


def _meta(settings, rid):
    return json.loads((settings.pending_dir / rid / "meta.json").read_text("utf-8"))


@pytest.mark.parametrize("linked_as_video", [False, True])
def test_photo_post_is_kept_and_judged_from_its_picture(
    settings, tools, linked_as_video
):
    fake = tools(PHOTO)
    item = {"id": "PhotoPost1", "video": linked_as_video, "source": "dm"}
    err = media.prepare(item, settings, transcribe=lambda p: "unused")
    assert err is None
    assert "--ignore-no-formats-error" in fake.ytdlp_args
    meta = _meta(settings, "PhotoPost1")
    assert meta["has_video"] is False
    assert meta["url"] == "https://www.instagram.com/p/PhotoPost1/"
    assert meta["caption"] == "Caption from the post"
    assert meta["posted"] == "2026-12-01"
    folder = settings.pending_dir / "PhotoPost1"
    assert (folder / "frames_01.jpg").is_file()
    assert not (folder / "transcript.txt").exists()
    assert not (folder / "media").exists()
    assert (settings.thumbs_dir / "PhotoPost1.jpg").is_file()


def test_video_reel_is_transcribed(settings, tools):
    tools(VIDEO)
    err = media.prepare(
        {"id": "VideoReel1", "source": "dm"},
        settings,
        transcribe=lambda p: "[00:01] hi",
    )
    assert err is None
    meta = _meta(settings, "VideoReel1")
    assert meta["has_video"] is True and meta["duration"] == 12
    assert meta["url"] == "https://www.instagram.com/reel/VideoReel1/"
    folder = settings.pending_dir / "VideoReel1"
    assert (folder / "transcript.txt").read_text("utf-8") == "[00:01] hi"
    assert (folder / "frames_01.jpg").is_file()


def test_carousel_with_a_video_keeps_the_video(settings, tools):
    tools(CAROUSEL)
    err = media.prepare(
        {"id": "Carousel01", "video": False, "source": "dm"},
        settings,
        transcribe=lambda p: "[00:02] spoken",
    )
    assert err is None
    meta = _meta(settings, "Carousel01")
    assert meta["has_video"] is True
    folder = settings.pending_dir / "Carousel01"
    assert (folder / "transcript.txt").read_text("utf-8") == "[00:02] spoken"


def test_failed_video_download_is_still_an_error(settings, tools):
    tools(BROKEN)
    err = media.prepare(
        {"id": "Broken0001", "source": "dm"}, settings, transcribe=lambda p: ""
    )
    assert err == (
        "download failed: ERROR: unable to download video data: "
        "HTTP Error 403: Forbidden"
    )
    assert not (settings.pending_dir / "Broken0001").exists()
