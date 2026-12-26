"""The lyrics chat tool over a fake service."""

from __future__ import annotations

from openjarvis.tools.lyrics import LyricsTool


class FakeService:
    def __init__(self, status="synced", track=True):
        self.calls = []
        self.status = status
        self.track = {"title": "Song", "artist": "Artist"} if track else None

    def read_now(self, timeout=6.0):
        self.calls.append("read_now")

    def set_display(self, show):
        self.calls.append(("display", show))

    def nudge_offset(self, ms):
        self.calls.append(("offset", ms))

    def reset_offset(self):
        self.calls.append("reset")

    def hide_song(self, hidden):
        self.calls.append(("hide_song", hidden))

    def wrong(self):
        self.calls.append("wrong")
        return {"lyrics": {"status": "none"}}

    def current(self, context=2):
        return {
            "track": self.track,
            "status": self.status,
            "line": "two",
            "before": ["one"],
            "after": ["three"],
        }

    def lookup(self, title, artist=""):
        self.calls.append(("lookup", title, artist))
        return self.found

    def full_text(self):
        return {"track": self.track, "status": self.status, "text": "one\ntwo\nthree"}


def run(svc, **params):
    return LyricsTool(service=svc).execute(**params)


def test_current_line_with_neighbours():
    out = run(FakeService(), action="current").content
    assert 'Line being sung now: "two"' in out and '"one"' in out and '"three"' in out


def test_default_action_is_current_and_status_explains_silence():
    assert "no timed lyrics" in run(FakeService(status="plain")).content
    assert "Nothing is playing" in run(FakeService(track=False)).content


def test_controls_reply_in_plan_wording():
    svc = FakeService()
    assert run(svc, action="hide").content == "Lyrics hidden."
    assert run(svc, action="show").content == "Lyrics on."
    assert run(svc, action="earlier").content == "Lyrics 0.5 s earlier for this song."
    assert ("offset", 500) in svc.calls
    assert (
        run(svc, action="later", seconds=2).content == "Lyrics 2 s later for this song."
    )
    assert ("offset", -2000) in svc.calls
    assert (
        run(svc, action="wrong").content
        == "No other lyrics found, so they are hidden for this song."
    )
    assert "Lyrics of Song by Artist" in run(svc, action="full").content


def find(found, **params):
    svc = FakeService()
    svc.found = found
    return run(svc, action="find", **params), svc.calls


def test_find_a_song_by_name():
    song = {"title": "Paper Moon", "artist": "The Lanterns", "note": ""}
    words = {"status": "found", "text": "green apples", **song}
    out, calls = find(words, title="paper moon", artist="the lanterns")
    assert "Lyrics of Paper Moon by The Lanterns" in out.content
    assert "green apples" in out.content
    assert calls == [("lookup", "paper moon", "the lanterns")]
    out, _ = find({**words, "note": "romanised"}, title="paper moon")
    assert "romanised version" in out.content


def test_find_never_guesses():
    out, _ = find({"status": "none"}, title="paper moon")
    assert "No reliable lyrics found for paper moon" in out.content
    singers = {"status": "ambiguous", "performers": ["The Lanterns", "The Candles"]}
    out, _ = find(singers, title="paper moon")
    assert "The Lanterns, The Candles. Whose do you mean?" in out.content
    out, _ = find({"status": "lookup_off"}, title="paper moon")
    assert "lookup is off" in out.content
    out, calls = find({})
    assert not out.success and calls == []


def test_unknown_action_fails():
    assert not run(FakeService(), action="sing").success
