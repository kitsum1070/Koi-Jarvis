"""Taste profile helpers.

The profile is a Markdown file the judge reads before every run. Only its
"Learned from ratings" section is rewritten automatically, from the thumbs up
and down ratings given in the collection.
"""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path
from typing import Iterable, List

from openjarvis.igdigest.settings import EM_DASH

LEARNED_HEADING = "## Learned from ratings"
MAX_LEARNED = 15


def default_profile() -> str:
    return (
        resources.files("openjarvis.igdigest")
        .joinpath("data", "profile.md")
        .read_text(encoding="utf-8")
    )


def read_profile(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default_profile()


def ensure_profile(path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(default_profile(), encoding="utf-8")
    return path


def migrate_verdicts(text: str) -> str:
    """Rename the old ``OK`` verdict to ``Bronze`` in a profile written earlier."""
    text = re.sub(r"\bcontent-filter verdict scale\b", "verdict scale", text)
    return re.sub(r"\bOK\b", "Bronze", text)


def learned_section(text: str) -> List[str]:
    m = re.search(
        rf"^{re.escape(LEARNED_HEADING)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S
    )
    if not m:
        return []
    return [ln[2:].strip() for ln in m.group(1).splitlines() if ln.startswith("- ")]


def replace_learned(text: str, bullets: Iterable[str]) -> str:
    """Return *text* with the "Learned from ratings" section set to *bullets*."""
    clean: List[str] = []
    for b in bullets:
        b = re.sub(r"\s+", " ", str(b)).strip().lstrip("-* ").replace(EM_DASH, ", ")
        if b and b.lower() not in {c.lower() for c in clean}:
            clean.append(b)
    clean = clean[:MAX_LEARNED] or ["No ratings yet."]
    body = "\n".join(f"- {b}" for b in clean) + "\n"
    pattern = re.compile(
        rf"^{re.escape(LEARNED_HEADING)}\s*$.*?(?=^## |\Z)", re.M | re.S
    )
    block = f"{LEARNED_HEADING}\n\n{body}"
    if pattern.search(text):
        rest = pattern.split(text, maxsplit=1)
        tail = rest[1] if len(rest) > 1 else ""
        return rest[0] + block + ("\n" + tail if tail else "")
    return text.rstrip() + "\n\n" + block


__all__ = [
    "default_profile",
    "ensure_profile",
    "learned_section",
    "migrate_verdicts",
    "read_profile",
    "replace_learned",
]
