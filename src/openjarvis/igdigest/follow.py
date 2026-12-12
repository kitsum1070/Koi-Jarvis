"""Follow queue: creators the collecting account should follow next.

``follow_queue.txt`` holds one handle per line (lines starting with ``#`` are
comments). ``followed.txt`` records ``<date> <handle> <note>`` for every
creator already followed.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Sequence

HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")

QUEUE_HEADER = (
    "# Creators still to follow. The daily run follows a few from the top, "
    "then moves them to followed.txt.\n"
    "# Add or remove handles freely (one per line, without @).\n"
)
FOLLOWED_HEADER = (
    "# Creators the collecting account follows (date followed, handle, why).\n"
)


def _lines(path: Path) -> List[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def queued(path: Path) -> List[str]:
    """Handles waiting in the queue, in order."""
    out = []
    for line in _lines(path):
        h = line.strip().lstrip("@")
        if h and not line.lstrip().startswith("#") and HANDLE_RE.match(h):
            out.append(h)
    return out


def followed(path: Path) -> List[str]:
    """Handles already followed."""
    out = []
    for line in _lines(path):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        handle = (
            parts[1]
            if len(parts) > 1 and re.match(r"\d{4}-\d\d-\d\d$", parts[0])
            else parts[0]
        )
        out.append(handle.lstrip("@"))
    return out


def next_handles(queue_path: Path, limit: int) -> List[str]:
    return queued(queue_path)[: max(0, limit)]


def record_follows(
    queue_path: Path,
    followed_path: Path,
    done: Sequence[str],
    gone: Sequence[str] = (),
    note: str = "from follow queue",
) -> None:
    """Move followed handles out of the queue; drop handles that no longer exist."""
    if not done and not gone:
        return
    drop = {h.lower() for h in [*done, *gone]}
    keep = [
        line
        for line in _lines(queue_path)
        if line.strip().lstrip("@").lower() not in drop
    ]
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    queue_path.write_text("\n".join(keep) + "\n", encoding="utf-8")
    if done:
        exists = followed_path.exists()
        today = datetime.now().strftime("%Y-%m-%d")
        with open(followed_path, "a", encoding="utf-8") as fh:
            if not exists:
                fh.write(FOLLOWED_HEADER)
            for h in done:
                fh.write(f"{today} {h} {note}\n")


def enqueue(queue_path: Path, followed_path: Path, handles: Iterable[str]) -> List[str]:
    """Append new handles to the end of the queue. Returns the ones added."""
    known = {h.lower() for h in queued(queue_path) + followed(followed_path)}
    added = []
    for h in handles:
        h = (h or "").strip().lstrip("@")
        if h and HANDLE_RE.match(h) and h.lower() not in known:
            added.append(h)
            known.add(h.lower())
    if added:
        exists = queue_path.exists()
        queue_path.parent.mkdir(parents=True, exist_ok=True)
        with open(queue_path, "a", encoding="utf-8") as fh:
            if not exists:
                fh.write(QUEUE_HEADER)
            for h in added:
                fh.write(h + "\n")
    return added


def unfollow_candidates(
    verdicts_by_creator: Dict[str, List[str]],
    followed_handles: Iterable[str],
    minimum: int = 8,
) -> List[str]:
    """Followed creators with only Bronze or Trash across *minimum* reels."""
    out = []
    for h in followed_handles:
        v = verdicts_by_creator.get(h, [])
        if len(v) >= minimum and all(x in ("Bronze", "Trash") for x in v):
            out.append(h)
    return out


__all__ = [
    "enqueue",
    "followed",
    "next_handles",
    "queued",
    "record_follows",
    "unfollow_candidates",
]
