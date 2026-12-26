"""Show a reply while it is being written, and take it back if it is not used.

The agent decides what a turn was only once the model has finished it: a reply,
a tool call with a few words before it, or a claim that has to be corrected. So
the text shown meanwhile is a preview. ``reply_text`` events add to it and a
``reply_withdrawn`` event empties it. The finished reply is sent as usual and
replaces the preview.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable, Iterator

from openjarvis.core.reply_text import listen_to_text
from openjarvis.core.run_control import RunControl

# An unfinished word waits for its end. Scripts written without spaces do not.
_UNFINISHED_WORD_RE = re.compile(r"[\x21-\x7e\u2019]+$")
# Far more than one claim such as "I have now started the music" needs.
_LOOK_BACK = 200


def _spoken(text: str) -> str:
    """*text* without the model's reasoning, finished or not."""
    lowered = text.lower()
    end = lowered.rfind("</think>")
    if end >= 0:
        text, lowered = text[end + 8 :], lowered[end + 8 :]
    start = lowered.find("<think>")
    return (text if start < 0 else text[:start]).lstrip()


class ReplyPreview:
    """The preview of one run's reply."""

    def __init__(self, run: RunControl | None) -> None:
        self._run = run if run is not None and run.preview else None
        self._written = ""
        self._shown = ""
        self._withhold: Callable[[str], bool] | None = None
        self._held = False

    @contextlib.contextmanager
    def turn(self, withhold: Callable[[str], bool] | None = None) -> Iterator[None]:
        """Show what the model writes inside the block.

        Showing stops for the rest of the turn just before the words that make
        *withhold* true.
        """
        self.withdraw()
        self._withhold = withhold
        with self.more():
            yield

    @contextlib.contextmanager
    def more(self) -> Iterator[None]:
        """Add what the model writes inside the block to the same turn."""
        with listen_to_text(self._add if self._run is not None else None):
            yield

    def withdraw(self) -> None:
        """Take back what is shown, because it is not the reply."""
        if self._run is not None and self._shown:
            self._run.emit("reply_withdrawn", {})
        self._written = self._shown = ""
        self._held = False

    def _add(self, piece: str) -> None:
        self._written += piece
        if self._held or self._run is None:
            return
        text = _UNFINISHED_WORD_RE.sub("", _spoken(self._written))
        if not text.startswith(self._shown):
            # What looked like the reply was reasoning.
            self._run.emit("reply_withdrawn", {})
            self._shown = ""
        new = text[len(self._shown) :]
        if not new:
            return
        if self._withhold is not None:
            recent = text[max(0, len(self._shown) - _LOOK_BACK) :]
            if self._withhold(recent):
                self._held = True
                return
        self._shown = text
        self._run.emit("reply_text", {"text": new})


__all__ = ["ReplyPreview"]
