"""Shared operations on the collection, used by the CLI, API and agent tools."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from openjarvis.igdigest.settings import IgDigestSettings, load_settings
from openjarvis.igdigest.store import CollectionStore

_store: Optional[CollectionStore] = None
_store_key: Optional[str] = None


def get_store(settings: IgDigestSettings | None = None) -> CollectionStore:
    """Process-wide store for the configured database (reopened if it moves)."""
    global _store, _store_key
    settings = settings or load_settings()
    key = str(settings.db_path)
    if _store is None or _store_key != key:
        if _store is not None:
            try:
                _store.close()
            except Exception:
                pass
        settings.ensure_dirs()
        _store = CollectionStore(settings.db_path, undo_days=settings.undo_days)
        _store_key = key
    return _store


def reset_store() -> None:
    global _store, _store_key
    if _store is not None:
        try:
            _store.close()
        except Exception:
            pass
    _store, _store_key = None, None


def parse_verdicts(value: str | Sequence[str] | None) -> List[str]:
    if not value:
        return []
    if isinstance(value, str):
        value = value.split(",")
    return [v.strip() for v in value if v and v.strip()]


def summarise(reel: Dict[str, Any]) -> str:
    watched = "watched" if reel.get("watched_at") else "unwatched"
    who = f" by @{reel['creator']}" if reel.get("creator") else ""
    head = f"[{reel['id']}] {reel['verdict']}: {reel['title']}{who}"
    return f"{head} ({watched}) {reel['url']}"


def remove(store: CollectionStore, id_or_query: str) -> Dict[str, Any]:
    """Remove one reel by id, link or description.

    Returns ``{"removed": reel}`` on success, ``{"matches": [...]}`` when the
    description fits several reels, or ``{"matches": []}`` when none.
    """
    hits = store.find(id_or_query)
    if len(hits) != 1:
        return {"removed": None, "matches": hits}
    reel = store.remove(hits[0]["id"])
    return {"removed": reel, "matches": hits}


def undo(store: CollectionStore, id_or_query: str = "") -> Dict[str, Any]:
    """Restore a removed reel (the most recent one when no id is given)."""
    text = (id_or_query or "").strip()
    if not text or text.lower() in ("last", "latest"):
        last = store.last_removed()
        if not last:
            return {"restored": None, "matches": []}
        return {"restored": store.undo_remove(last["id"]), "matches": [last]}
    hits = store.find(text, removed=True)
    if len(hits) != 1:
        return {"restored": None, "matches": hits}
    return {"restored": store.undo_remove(hits[0]["id"]), "matches": hits}


__all__ = ["get_store", "parse_verdicts", "remove", "reset_store", "summarise", "undo"]
