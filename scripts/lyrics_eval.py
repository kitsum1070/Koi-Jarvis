"""Runs labelled songs through the real lyrics lookup and says what came back.

    python scripts/lyrics_eval.py                       # asks the sites
    python scripts/lyrics_eval.py --save answers.json   # and keeps their answers
    python scripts/lyrics_eval.py --offline answers.json
    python scripts/lyrics_eval.py --only "晴天"          # songs with this in the title

Each song in scripts/lyrics_labelled.toml goes through the same steps as one
that plays (is it a song, who is asked, which result is right). Only the
labelled songs are sent to lrclib.net and YouTube Music, at a pace lrclib.net
allows. Saved answers hold whole lyrics, so keep them out of the repository.

Fails when anything wrong would be shown: another song, singer or language,
timing that belongs to another recording, or romanised words that are not
said to be so.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional

import tomllib

from openjarvis.lyrics import lrc
from openjarvis.lyrics.finder import LyricsFinder
from openjarvis.lyrics.language import language_of
from openjarvis.lyrics.match import Candidate, SongQuery, gate
from openjarvis.lyrics.normalise import fold
from openjarvis.lyrics.providers import LookupOffline, Lrclib, YoutubeMusic

HERE = Path(__file__).parent
#: lrclib.net asks for no more than 90 requests a minute.
PACE_S = 0.75
AT_ONCE = 6


class Answers:
    """What the sites said, shared by all songs."""

    def __init__(self, saved: dict[str, Any], offline: bool) -> None:
        self.saved = saved
        self.offline = offline
        self._lock = threading.Lock()
        self._next = 0.0

    def get(self, key: str, ask: Callable[[], Any]) -> Any:
        if key not in self.saved:
            if self.offline:
                raise LookupOffline("not among the saved answers")
            answer = ask()
            # Plain data, so it can be saved: timed rows come as objects.
            text = json.dumps(answer, ensure_ascii=False, default=vars)
            self.saved[key] = json.loads(text)
        return copy.deepcopy(self.saved[key])

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + PACE_S
        time.sleep(max(0.0, start - now))


def _key(*parts: Any) -> str:
    return json.dumps(parts, sort_keys=True, ensure_ascii=False)


class SavedLrclib(Lrclib):
    def __init__(self, answers: Answers) -> None:
        super().__init__()
        self.answers = answers

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        def ask() -> Any:
            self.answers.wait()
            return super(SavedLrclib, self)._get(path, params)

        return self.answers.get(_key(path, params), ask)


class SavedYoutubeMusic(YoutubeMusic):
    def __init__(self, answers: Answers) -> None:
        super().__init__()
        self.answers = answers

    def _call(self, name: str, *args: Any, **kwargs: Any) -> Any:
        return self.answers.get(
            _key(name, args, kwargs),
            lambda: super(SavedYoutubeMusic, self)._call(name, *args, **kwargs),
        )


def _named(accepted: str, got: str) -> bool:
    """One of the accepted names (``;`` between them) and this one overlap."""
    names = [fold(n) for n in accepted.split(";")]
    mine = fold(got)
    return any(n and mine and (n in mine or mine in n) for n in names)


def verdict(song: dict[str, Any], best: Optional[Candidate], silent: bool) -> str:
    """ "ok", "words only", "none", "missed", or "WRONG ..."."""
    expect = song.get("expect", "found")
    if silent or best is None:
        if expect == "instrumental":
            return "ok" if silent else "none"
        if silent:
            return "WRONG: said to be instrumental"
        if expect == "none":
            return "ok"
        return "missed" if expect == "found" else "none"
    if expect in ("none", "instrumental"):
        return "WRONG: words shown"
    words = lrc.own_words(best.plain or best.synced or "")
    language = language_of(words)
    if song.get("lang") and language.code != song["lang"]:
        return f"WRONG language: {language.code or 'unknown'}"
    if language.romanised:
        return "words only" if best.note == "romanised" else "WRONG: romanised"
    # A few records on lyrics sites have title and artist the wrong way round.
    filed = f"{best.title} {best.artist}"
    for field in ("expect_title", "expect_artist"):
        got = best.title if field == "expect_title" else best.artist
        if song.get(field) and not _named(song[field], got):
            if not any(fold(n) in fold(filed) for n in song[field].split(";")):
                return "WRONG song"
    timed = bool(best.synced or best.lyricsfile)
    if expect == "words" and timed:
        return "WRONG timing"
    return "ok" if timed or expect == "words" else "words only"


def look_up(song: dict[str, Any], answers: Answers, names: dict[str, list[str]]):
    """(verdict, what was found, requests to lrclib.net, requests to YouTube Music)."""
    duration = float(song.get("duration") or 0) or None
    title, artist = song["title"], song.get("artist", "")
    site = song.get("site", "")
    query = SongQuery.from_player(
        title, artist, duration, site=site, album=song.get("album", "")
    )
    reason = gate(
        title=title,
        artist=artist,
        duration=duration,
        playing=True,
        site=site,
        clean=query.clean,
    )
    if reason:
        return verdict(song, None, False), f"not looked up: {reason}", 0, 0
    finder = LyricsFinder(
        SavedLrclib(answers),
        youtube := SavedYoutubeMusic(answers),
        known_names=names.get,
        remember_names=names.__setitem__,
    )
    asked = Counter()
    call = youtube._call

    def counted(*args: Any, **kwargs: Any) -> Any:
        asked["youtube"] += 1
        return call(*args, **kwargs)

    youtube._call = counted  # type: ignore[method-assign]
    found = finder.find(query)
    best = found.ranked[0] if found.ranked else None
    silent = (best is not None and best.instrumental) or (
        best is None and "instrumental" in query.names.variants
    )
    shown = f"{best.title} / {best.artist}" if best else found.doubt or "nothing found"
    if found.offline:
        shown += " (a site could not be asked)"
    return verdict(song, best, silent), shown, found.requests, asked["youtube"]


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--file", default=str(HERE / "lyrics_labelled.toml"))
    parser.add_argument("--save", help="Keep the sites' answers in this file.")
    parser.add_argument("--offline", help="Use only the answers in this file.")
    parser.add_argument("--only", default="", help="Songs with this in the title.")
    args = parser.parse_args()
    songs = tomllib.loads(Path(args.file).read_text("utf-8"))["song"]
    songs = [s for s in songs if args.only.casefold() in s["title"].casefold()]
    known = args.offline or args.save
    saved: dict[str, Any] = {}
    if known and Path(known).exists():
        saved = json.loads(Path(known).read_text("utf-8"))
    answers = Answers(saved, offline=bool(args.offline))
    names: dict[str, list[str]] = {}
    try:
        with ThreadPoolExecutor(AT_ONCE) as pool:
            results = list(pool.map(lambda s: look_up(s, answers, names), songs))
    finally:
        if args.save:
            text = json.dumps(answers.saved, ensure_ascii=False)
            Path(args.save).write_text(text, "utf-8")
    for song, (mark, shown, _lrclib, _youtube) in zip(songs, results):
        print(f"{mark:22} {song['title'][:50]:50} -> {shown}")
    print()
    for mark, n in Counter(r[0].split(":")[0] for r in results).most_common():
        print(f"{n:4} {mark}")
    total = max(1, len(results))
    print(
        f"Requests per song: lrclib.net {sum(r[2] for r in results) / total:.1f} "
        f"(at most {max((r[2] for r in results), default=0)}), "
        f"YouTube Music {sum(r[3] for r in results) / total:.1f}"
    )
    sys.exit(1 if any(r[0].startswith("WRONG") for r in results) else 0)


if __name__ == "__main__":
    main()
