"""Readable names for the players Windows reports by app id."""

from __future__ import annotations

# Windows identifies players by app id; these are the ones worth naming.
_APP_NAMES = (
    ("cinhimbnkkaeohfgghhklpknlkffjgod", "YouTube Music"),
    ("spotify", "Spotify"),
    ("308046b0af4a39cb", "Firefox"),
    ("firefox", "Firefox"),
    ("msedge", "Edge"),
    ("chrome", "Chrome"),
    ("zunemusic", "Media Player"),
    ("vlc", "VLC"),
)


def app_name(app_id: str) -> str:
    """A readable player name for a Windows app id (empty when unknown)."""
    low = (app_id or "").lower()
    for needle, name in _APP_NAMES:
        if needle in low:
            return name
    base = low.split("!")[0].rsplit("\\", 1)[-1]
    if base.endswith(".exe"):
        return base[:-4].capitalize()
    return ""


__all__ = ["app_name"]
