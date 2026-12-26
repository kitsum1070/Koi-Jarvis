"""Hear the model's text while it is still being written.

``InferenceEngine.generate`` returns a finished reply. An engine that can also
pass on the text as it is written looks up ``text_listener`` during ``generate``
and calls it with each new piece; the returned reply stays the same. The
listener travels in a context variable, so wrappers around an engine need no
extra argument, and an engine without this simply reports nothing early.
"""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Callable, Iterator

TextListener = Callable[[str], None]

_listener: contextvars.ContextVar[TextListener | None] = contextvars.ContextVar(
    "openjarvis_text_listener", default=None
)


def text_listener() -> TextListener | None:
    """Who wants the text of the reply being written, if anyone."""
    return _listener.get()


@contextlib.contextmanager
def listen_to_text(listener: TextListener | None) -> Iterator[None]:
    """Send text written inside the block to *listener*, or to nobody."""
    token = _listener.set(listener)
    try:
        yield
    finally:
        _listener.reset(token)


__all__ = ["TextListener", "listen_to_text", "text_listener"]
