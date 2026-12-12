"""A silent test player for checking synced lyrics on the real desktop.

It plays a generated silent WAV, muted, through Windows' own media player
API, so it shows up as a media session ("python.exe") with a made up title,
artist and length, exactly like a real player. Its lyrics are a generated
``.lrc`` in the local lyrics folder, so nothing is audible and nothing is
looked up online. While it runs, the Jarvis lyrics service is pinned to it
(setting ``pin``), so the user's own player is never followed or touched.

    python scripts/lyrics_fixture.py                  # the default script, then exit
    python scripts/lyrics_fixture.py --hold 120       # just play for two minutes
    python scripts/lyrics_fixture.py --timeline out.json

The timeline file records, for each step, the wall clock time and where the
player was, so a checker can work out which line should be showing when.

Needs ``pip install winrt-Windows.Media.Playback winrt-Windows.Media.Core
winrt-Windows.Storage`` besides the ``lyrics`` extra.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

TITLE = "Quiet Lantern Fixture"
ARTIST = "The Test Fixtures"
SECOND_TITLE = "Paper Moon Fixture"
LENGTH_S = 96
LINE_GAP_S = 3.0
FIRST_LINE_S = 2.0


def fixture_lines(title: str, n: int = 28) -> list[tuple[float, str]]:
    words = title.split()[0].lower()
    return [
        (FIRST_LINE_S + i * LINE_GAP_S, f"{words} line {i + 1:02d}") for i in range(n)
    ]


def lrc_text(title: str, artist: str) -> str:
    out = [
        f"[ti:{title}]",
        f"[ar:{artist}]",
        f"[length:{LENGTH_S // 60:02d}:{LENGTH_S % 60:02d}]",
    ]
    for start, text in fixture_lines(title):
        m, s = divmod(start, 60)
        out.append(f"[{int(m):02d}:{s:05.2f}]{text}")
    return "\n".join(out) + "\n"


def write_silence(path: Path, seconds: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 8000 * seconds)


def jarvis(url: str, method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        f"{url}{path}",
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"content-type": "application/json"},
    )
    key = os.environ.get("OPENJARVIS_API_KEY", "")
    if key:
        req.add_header("authorization", f"Bearer {key}")
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.loads(res.read() or b"{}")


class Fixture:
    def __init__(self, folder: Path, timeline: list[dict]) -> None:
        from winrt.windows.media.playback import MediaPlayer  # noqa: PLC0415

        self.folder = folder
        self.timeline = timeline
        self.player = MediaPlayer()
        self.player.is_muted = True
        self.player.volume = 0.0
        self.wav = folder / "silence.wav"
        write_silence(self.wav, LENGTH_S)
        self.title = ""

    def load(self, title: str) -> None:
        from winrt.windows.foundation import Uri  # noqa: PLC0415
        from winrt.windows.media import MediaPlaybackType  # noqa: PLC0415
        from winrt.windows.media.core import MediaSource  # noqa: PLC0415
        from winrt.windows.media.playback import MediaPlaybackItem  # noqa: PLC0415

        item = MediaPlaybackItem(MediaSource.create_from_uri(Uri(self.wav.as_uri())))
        props = item.get_display_properties()
        props.type = MediaPlaybackType.MUSIC
        props.music_properties.title = title
        props.music_properties.artist = ARTIST
        item.apply_display_properties(props)
        self.player.source = item
        self.title = title

    def mark(self, event: str) -> None:
        pos = self.player.playback_session.position.total_seconds()
        state = int(self.player.playback_session.playback_state)  # 3 playing, 4 paused
        self.timeline.append(
            {
                "t": time.time(),
                "event": event,
                "title": self.title,
                "pos": pos,
                "state": state,
            }
        )
        print(
            f"{dt.datetime.now():%H:%M:%S.%f}"[:-3],
            event,
            self.title,
            f"{pos:.2f}",
            flush=True,
        )

    def play(self) -> None:
        self.player.play()
        self.mark("play")

    def pause(self) -> None:
        self.player.pause()
        self.mark("pause")

    def seek(self, seconds: float) -> None:
        from winrt.windows.media import (  # noqa: PLC0415
            SystemMediaTransportControlsTimelineProperties as Timeline,
        )

        self.player.position = dt.timedelta(seconds=seconds)
        # MediaPlayer tells Windows about a seek only seconds later; browsers report
        # it at once, so the fixture does too.
        tl = Timeline()
        tl.start_time = dt.timedelta(0)
        tl.end_time = dt.timedelta(seconds=LENGTH_S)
        tl.min_seek_time = dt.timedelta(0)
        tl.max_seek_time = dt.timedelta(seconds=LENGTH_S)
        tl.position = dt.timedelta(seconds=seconds)
        self.player.system_media_transport_controls.update_timeline_properties(tl)
        self.mark("seek")

    def close(self) -> None:
        self.player.close()


async def run(args: argparse.Namespace) -> None:
    from openjarvis.core.paths import get_config_dir

    lyrics_dir = Path(args.lyrics_folder or get_config_dir() / "lyrics") / "_fixture"
    lyrics_dir.mkdir(parents=True, exist_ok=True)
    for title in (TITLE, SECOND_TITLE):
        (lyrics_dir / f"{ARTIST} - {title}.lrc").write_text(
            lrc_text(title, ARTIST), "utf-8"
        )
    work = Path(tempfile.mkdtemp(prefix="lyrics-fixture-"))
    timeline: list[dict] = []
    pinned = False
    if not args.no_pin:
        try:
            before = jarvis(args.url, "GET", "/v1/lyrics/settings").get("pin", "")
            jarvis(args.url, "PUT", "/v1/lyrics/settings", {"pin": "python"})
            pinned = True
        except Exception as exc:  # noqa: BLE001
            print(
                f"Could not pin Jarvis to the fixture ({exc}); is the server running?"
            )
            before = ""
    fx = Fixture(work, timeline)
    try:
        fx.load(TITLE)
        fx.play()
        if args.hold:
            await asyncio.sleep(args.hold)
        else:
            steps = [
                (14.0, lambda: fx.pause()),
                (4.0, lambda: fx.play()),
                (6.0, lambda: fx.seek(40.0)),
                (10.0, lambda: fx.seek(1.0)),  # back to the start: a seek, lyrics kept
                (10.0, lambda: (fx.load(SECOND_TITLE), fx.play())),
                (12.0, lambda: fx.pause()),
            ]
            for wait, step in steps:
                await asyncio.sleep(wait)
                step()
            await asyncio.sleep(3.0)
        fx.mark("end")
    finally:
        fx.close()
        if pinned:
            try:
                jarvis(args.url, "PUT", "/v1/lyrics/settings", {"pin": before})
            except Exception:  # noqa: BLE001
                pass
        if args.timeline:
            Path(args.timeline).write_text(json.dumps(timeline, indent=1), "utf-8")
        if not args.keep_lrc:
            shutil.rmtree(lyrics_dir, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


def expected_line(timeline: list[dict], t: float, lead: float = 0.15) -> str:
    """The line that should show at wall time ``t`` given the fixture's timeline."""
    last = None
    for ev in timeline:
        if ev["t"] <= t:
            last = ev
    if last is None or last["event"] == "end":
        return ""
    playing = last["state"] == 3 or last["event"] in ("play", "seek")
    pos = last["pos"] + (
        (t - last["t"]) if playing and last["event"] != "pause" else 0.0
    )
    pos += lead
    current = ""
    for start, text in fixture_lines(last["title"]):
        end = start + LINE_GAP_S
        if start <= pos < end:
            current = text
    return current


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--url", default=os.environ.get("OPENJARVIS_URL", "http://127.0.0.1:8000")
    )
    parser.add_argument(
        "--hold", type=float, default=0.0, help="Just play for this many seconds."
    )
    parser.add_argument("--timeline", help="Write the play, pause and seek times here.")
    parser.add_argument(
        "--lyrics-folder",
        help="The local lyrics folder (default ~/.openjarvis/lyrics).",
    )
    parser.add_argument("--keep-lrc", action="store_true")
    parser.add_argument("--no-pin", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32":
        sys.exit("Windows only.")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
