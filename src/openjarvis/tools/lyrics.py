"""The ``lyrics`` tool: the line being sung, the full lyrics, and lyrics controls.

The lyrics come from the live lyrics service (``openjarvis.lyrics``), the
same one that shows the line under the desktop buddy. Controls such as
"hide lyrics" or "lyrics are late" are usually caught as quick commands and
never reach the model; the model uses this tool for questions about the
words ("what does this line mean", "show the full lyrics").
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

TOOL_NAME = "lyrics"
ACTIONS = (
    "current",
    "full",
    "find",
    "show",
    "hide",
    "earlier",
    "later",
    "reset_timing",
    "wrong",
    "hide_song",
    "show_song",
)
DEFAULT_STEP_S = 0.5
MAX_STEP_S = 10.0

#: Why nothing shows, per lyrics status, as said in chat (her Lyrics menu is shorter).
STATUS_TEXT = {
    "idle": "Nothing is playing.",
    "loading": "Still looking up the lyrics.",
    "plain": "This song has no timed lyrics, so the line being sung is unknown.",
    "none": "No lyrics found for this song.",
    "instrumental": "This song is an instrumental.",
    "no_timing": "This player does not report where it is in the song.",
    "not_song": "What is playing does not look like a song.",
    "lookup_off": (
        "Online lyrics lookup is off. It can be turned on in the buddy's settings."
    ),
    "hidden": "Lyrics are hidden for this song.",
    "offline": "The lyrics site cannot be reached right now.",
}


#: What to add about lyrics that are not simply the song's own (choose.py).
NOTE_TEXT = {
    "romanised": " (only a romanised version was found)",
    "other_recording": " (from another recording of the song)",
}


def _service():
    from openjarvis.lyrics.service import get_service

    return get_service()


def _track_text(track: Optional[dict[str, Any]]) -> str:
    if not track:
        return "the song playing"
    title = track.get("title") or "an untitled song"
    artist = track.get("artist")
    return f"{title} by {artist}" if artist else str(title)


def _seconds_text(seconds: float) -> str:
    return f"{seconds:g} s"


@ToolRegistry.register("lyrics")
class LyricsTool(BaseTool):
    """Lyrics of the song playing on this PC, and the lyrics shown under the buddy."""

    tool_id = TOOL_NAME
    is_local = True

    def __init__(self, service: Any = None, **_: Any) -> None:
        self._service = service

    @property
    def service(self) -> Any:
        return self._service or _service()

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Lyrics of the song playing on this PC right now (any player). "
                "action=current returns the line being sung with the lines around it: "
                "use it for 'what does this line mean', 'what did she just sing', "
                "'what's the next line', then explain or translate the returned lines. "
                "action=full returns the whole lyrics ('show the full lyrics'). "
                "action=find with title (and artist) returns the lyrics of any song "
                "the user names, playing or not: 'what do Coldplay sing in Yellow' "
                "is title Yellow, artist Coldplay. "
                "show / hide switch the line shown under the buddy on or off; "
                "earlier / later move this song's lyrics by `seconds` when they run "
                "late or early; wrong tries other lyrics. Never guess lyrics: always "
                "call this tool. Only for the words: who sings it, the artist or what "
                "is playing come from media_control action=status."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(ACTIONS),
                        "description": (
                            "current = the line being sung now, full = all the lyrics, "
                            "find = the lyrics of the song named in title, "
                            "show / hide = lyrics under the buddy on or off, earlier = "
                            "lyrics run late so show them earlier, later = lyrics run "
                            "early, reset_timing, wrong = these are the wrong lyrics, "
                            "hide_song / show_song = for this song only."
                        ),
                    },
                    "title": {
                        "type": "string",
                        "description": "For find: the song title as the user said it.",
                    },
                    "artist": {
                        "type": "string",
                        "description": "For find: who sings it, only if the user said.",
                    },
                    "seconds": {
                        "type": "number",
                        "minimum": 0.1,
                        "maximum": MAX_STEP_S,
                        "description": (
                            f"For earlier / later: how far (default {DEFAULT_STEP_S})."
                        ),
                    },
                },
                "required": [],
                "additionalProperties": False,
            },
            category="media",
            timeout_seconds=15,
            required_capabilities=["memory:read"],
        )

    def _ok(self, text: str) -> ToolResult:
        return ToolResult(tool_name=self.tool_id, content=text, success=True)

    def _fail(self, text: str) -> ToolResult:
        return ToolResult(tool_name=self.tool_id, content=text, success=False)

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action") or "current").strip().lower()
        if action not in ACTIONS:
            return self._fail(
                f"Unknown action '{action}'. Use one of: {', '.join(ACTIONS)}."
            )
        svc = self.service
        try:
            if action == "show":
                svc.set_display(True)
                return self._ok("Lyrics on.")
            if action == "hide":
                svc.set_display(False)
                return self._ok("Lyrics hidden.")
            if action == "find" or (action == "full" and params.get("title")):
                return self._find(params.get("title"), params.get("artist"))
            if action in ("current", "full"):
                svc.read_now()
                return self._current() if action == "current" else self._full()
            if action in ("earlier", "later"):
                svc.read_now()
                seconds = self._seconds(params.get("seconds"))
                delta = int(round(seconds * 1000)) * (1 if action == "earlier" else -1)
                svc.nudge_offset(delta)
                return self._ok(
                    f"Lyrics {_seconds_text(seconds)} {action} for this song."
                )
            if action == "reset_timing":
                svc.read_now()
                svc.reset_offset()
                return self._ok("Lyrics timing reset for this song.")
            if action == "wrong":
                svc.read_now()
                snap = svc.wrong()
                if snap["lyrics"]["status"] in ("synced", "plain"):
                    return self._ok("Trying other lyrics for this song.")
                return self._ok(
                    "No other lyrics found, so they are hidden for this song."
                )
            if action in ("hide_song", "show_song"):
                svc.read_now()
                svc.hide_song(action == "hide_song")
                return self._ok(
                    "Lyrics hidden for this song."
                    if action == "hide_song"
                    else "Lyrics back on for this song."
                )
        except LookupError as exc:
            return self._fail(str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Lyrics tool failed")
            return self._fail(f"Lyrics are not available: {exc}")
        return self._fail("Nothing done.")

    @staticmethod
    def _seconds(value: Any) -> float:
        try:
            seconds = float(value) if value is not None else DEFAULT_STEP_S
        except (TypeError, ValueError):
            seconds = DEFAULT_STEP_S
        return max(0.1, min(MAX_STEP_S, seconds))

    def _current(self) -> ToolResult:
        now = self.service.current(context=2)
        track = now.get("track")
        if not track:
            return self._ok("Nothing is playing on this PC.")
        status = now.get("status")
        if status != "synced":
            reason = STATUS_TEXT.get(str(status), "No lyrics are available.")
            return self._ok(f"Playing {_track_text(track)}. {reason}")
        if not now.get("line"):
            upcoming = now.get("after") or []
            first = f' The first line will be: "{upcoming[0]}"' if upcoming else ""
            return self._ok(
                f"Playing {_track_text(track)}. No line is being sung right now.{first}"
            )
        parts = [f"Playing {_track_text(track)}."]
        if now.get("before"):
            parts.append(
                "Previous lines: " + " / ".join(f'"{t}"' for t in now["before"])
            )
        parts.append(f'Line being sung now: "{now["line"]}"')
        if now.get("after"):
            parts.append("Next lines: " + " / ".join(f'"{t}"' for t in now["after"]))
        return self._ok("\n".join(parts))

    def _find(self, title: Any, artist: Any) -> ToolResult:
        title, artist = str(title or "").strip(), str(artist or "").strip()
        if not title:
            return self._fail("Which song? Give its title, and the artist if known.")
        named = f"{title} by {artist}" if artist else title
        found = self.service.lookup(title, artist)
        status = found["status"]
        if status == "ambiguous":
            singers = ", ".join(found["performers"])
            return self._ok(
                f"Several artists have a song called {title}: {singers}. "
                "Whose do you mean?"
            )
        if status in ("lookup_off", "offline"):
            return self._ok(STATUS_TEXT[status])
        if status == "none":
            return self._ok(f"No reliable lyrics found for {named}.")
        song = _track_text(found)
        if status == "instrumental":
            return self._ok(f"{song} is an instrumental.")
        note = NOTE_TEXT.get(found["note"], "")
        return self._ok(f"Lyrics of {song}{note}:\n\n{found['text']}")

    def _full(self) -> ToolResult:
        data = self.service.full_text()
        track = data.get("track")
        if not track:
            return self._ok("Nothing is playing on this PC.")
        text = (data.get("text") or "").strip()
        if not text:
            reason = STATUS_TEXT.get(
                str(data.get("status")), "No lyrics are available."
            )
            return self._ok(f"Playing {_track_text(track)}. {reason}")
        note = NOTE_TEXT.get(str(data.get("note")), "")
        return self._ok(f"Lyrics of {_track_text(track)}{note}:\n\n{text}")


__all__ = ["ACTIONS", "LyricsTool", "STATUS_TEXT"]
