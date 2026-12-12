"""Runs the labelled songs through the real lookup and matcher (plan 12, M5).

    python scripts/lyrics_eval.py                       # scripts/lyrics_labelled.toml
    python scripts/lyrics_eval.py --offline cache.json  # replay saved LRCLIB answers

Each song goes through the same path the live service uses (gate, cleaning,
at most three LRCLIB requests, the candidate rules) with a throwaway cache.
Only the labelled test songs are sent to lrclib.net. Answers are saved with
``--save`` so later runs can replay them without the network.

Reports wrong matches (must be 0) and the share found (target 85%).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import tomllib

from openjarvis.lyrics.match import SongQuery, gate
from openjarvis.lyrics.normalise import clean_song, fold
from openjarvis.lyrics.providers import Lrclib
from openjarvis.lyrics.service import LyricsService, _Job
from openjarvis.lyrics.store import LyricsStore

HERE = Path(__file__).parent


class Replay(Lrclib):
    """Answers from a saved file, or the network while recording."""

    def __init__(self, saved: dict[str, Any], record: bool) -> None:
        super().__init__()
        self.saved = saved
        self.record = record

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        key = path + "?" + json.dumps(params, sort_keys=True, ensure_ascii=False)
        if key in self.saved:
            return self.saved[key]
        if not self.record:
            return None
        time.sleep(0.4)  # be gentle with a free service
        data = super()._get(path, params)
        self.saved[key] = data
        return data


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default=str(HERE / "lyrics_labelled.toml"))
    parser.add_argument("--save", help="Save LRCLIB answers here (JSON).")
    parser.add_argument("--offline", help="Replay LRCLIB answers from this file only.")
    args = parser.parse_args()
    songs = tomllib.loads(Path(args.file).read_text("utf-8"))["song"]
    saved: dict[str, Any] = {}
    if args.offline:
        saved = json.loads(Path(args.offline).read_text("utf-8"))
    lib = Replay(saved, record=not args.offline)
    tmp = Path(tempfile.mkdtemp(prefix="lyrics-eval-"))
    store = LyricsStore(tmp / "eval.db")
    store.update_settings(online=True)
    svc = LyricsService(store, local=None, lrclib=lib, site_of=lambda t: "")
    wrong, found, expected_found, requests = [], 0, 0, []
    for i, s in enumerate(songs):
        expect = s.get("expect", "found")
        duration = float(s.get("duration") or 0) or None
        site = s.get("site", "")
        query = SongQuery.from_player(
            s["title"], s.get("artist", ""), duration, site=site
        )
        reason = gate(
            title=s["title"],
            artist=s.get("artist", ""),
            duration=duration,
            playing=True,
            site=site,
            clean=query.clean,
        )
        status, got = "not_song", None
        if reason is None:
            song = store.song_for(
                query.title, query.artist, int(duration * 1000) if duration else None
            )
            result = svc._find(
                _Job(i, query, song.key, int(duration * 1000) if duration else None)
            )
            requests.append(svc.requests_last_song)
            status = result.status
            if result.lyrics_ref:
                stored = [
                    c for c in store.candidates(song.key) if c.ref == result.lyrics_ref
                ]
                got = stored[0].candidate if stored else None
        ok_song = False
        if got is not None and status in ("synced", "plain", "instrumental"):
            c = clean_song(got.title, got.artist, album=got.album)
            ok_title = (
                fold(c.title) == fold(s.get("expect_title", ""))
                if "expect_title" in s
                else False
            )
            names = {fold(a) for a in c.artists} | {fold(c.artist)}
            want = fold(s.get("expect_artist", ""))
            ok_artist = any(want and (want in n or n in want) for n in names if n)
            ok_song = ok_title and ok_artist and expect != "none"
            if not ok_song:
                wrong.append(
                    (s["title"], got.title, got.artist, got.album, got.duration)
                )
        if expect in ("found", "either"):
            expected_found += 1
            found += 1 if ok_song else 0
        mark = "ok" if ok_song else ("--" if got is None else "WRONG")
        shown = f"{got.title} / {got.artist}" if got else (reason or "")
        print(f"{mark:5} {status:12} {s['title'][:50]:50} -> {shown}")
    print()
    print(f"Wrong: {len(wrong)} of {len(songs)}")
    for w in wrong:
        print("  ", w)
    print(
        f"Found: {found} of {expected_found} "
        f"({100 * found / max(1, expected_found):.0f}%)"
    )
    print(
        "Requests per looked up song: "
        f"max {max(requests or [0])}, total {sum(requests)}"
    )
    if args.save:
        Path(args.save).write_text(json.dumps(saved, ensure_ascii=False), "utf-8")
    svc.shutdown()
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
