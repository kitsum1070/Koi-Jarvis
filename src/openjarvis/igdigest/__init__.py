"""IG Digest: a daily, judged collection of Instagram reels worth keeping.

A dedicated Instagram account collects new reels every few days (DMs from
your main account, its Saved posts, the Following feed and Reels
recommendations), pausing while reels go unwatched (see ``schedule``).
Each reel is downloaded, transcribed and judged Gold, Silver, Bronze or Trash
against your taste profile. Trash is dropped; the rest is kept in a
collection you can browse, rate, mark as watched and remove from.
"""

from __future__ import annotations

from openjarvis.igdigest.settings import IgDigestSettings, load_settings

__all__ = ["IgDigestSettings", "load_settings"]
