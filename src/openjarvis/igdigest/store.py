"""SQLite collection of judged reels.

Gold, Silver and Bronze reels are kept in ``reels``. Every reel ever looked
at (including Trash and skipped ones) is recorded in ``seen`` so it is never
downloaded twice. Removing a reel is a soft delete: ``removed_at`` is set and
the reel can be restored until the undo window ends, after which
:meth:`CollectionStore.purge_expired` deletes it for good.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from openjarvis.igdigest.settings import CATEGORIES, KEPT_VERDICTS, VERDICTS

ID_RE = re.compile(r"^[A-Za-z0-9_-]{5,64}$")
RATINGS = ("up", "down")
REQUIRED = ("id", "url", "verdict", "title", "takeaway")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reels (
    id           TEXT PRIMARY KEY,
    url          TEXT NOT NULL,
    creator      TEXT,
    category     TEXT NOT NULL DEFAULT 'Other',
    verdict      TEXT NOT NULL,
    title        TEXT NOT NULL,
    takeaway     TEXT NOT NULL,
    insights     TEXT NOT NULL DEFAULT '[]',
    action       TEXT,
    caution      TEXT,
    recipe       TEXT,
    watch_full   INTEGER NOT NULL DEFAULT 0,
    judged_from  TEXT,
    thumbnail    TEXT,
    source       TEXT,
    posted       TEXT,
    duration     INTEGER,
    collected_at TEXT NOT NULL,
    watched_at   TEXT,
    removed_at   TEXT,
    rating       TEXT,
    rated_at     TEXT,
    takeaway_zh  TEXT,
    ai_verdict   TEXT,
    ai_category  TEXT,
    relabelled_at TEXT
);
CREATE INDEX IF NOT EXISTS reels_verdict ON reels(verdict);
CREATE TABLE IF NOT EXISTS seen (
    id     TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    reason TEXT,
    at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

# Columns added after the first release; older databases get them on open.
_ADDED_COLUMNS = (
    ("takeaway_zh", "TEXT"),
    # The judge's own labels, kept once the user changes them.
    ("ai_verdict", "TEXT"),
    ("ai_category", "TEXT"),
    ("relabelled_at", "TEXT"),
)

_VERDICT_ORDER = "CASE verdict WHEN 'Gold' THEN 0 WHEN 'Silver' THEN 1 ELSE 2 END"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalise_verdict(value: Any) -> Optional[str]:
    """Map a verdict string to the current scale (``OK`` became ``Bronze``)."""
    if not isinstance(value, str):
        return None
    v = value.strip().strip("*").capitalize()
    if v == "Ok":
        v = "Bronze"
    return v if v in VERDICTS else None


@dataclass
class AddResult:
    added: int
    trashed: int
    skipped: int
    errors: List[str]


class CollectionStore:
    """Thread-safe access to the IG Digest SQLite database."""

    def __init__(self, db_path: str | Path, *, undo_days: int = 7) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._undo_days = max(0, int(undo_days))
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            columns = {
                r["name"] for r in self._conn.execute("PRAGMA table_info(reels)")
            }
            for name, decl in _ADDED_COLUMNS:
                if name not in columns:
                    self._conn.execute(f"ALTER TABLE reels ADD COLUMN {name} {decl}")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "CollectionStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def undo_days(self) -> int:
        return self._undo_days

    # -- meta ----------------------------------------------------------------

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row and row["value"] is not None else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    # -- seen ----------------------------------------------------------------

    def unseen(self, ids: Iterable[str]) -> List[str]:
        ids = list(dict.fromkeys(i for i in ids if i))
        if not ids:
            return []
        with self._lock:
            known = {
                r["id"]
                for r in self._conn.execute(
                    f"SELECT id FROM seen WHERE id IN ({','.join('?' * len(ids))})",
                    ids,
                )
            }
        return [i for i in ids if i not in known]

    def seen_ids(self) -> set[str]:
        with self._lock:
            return {r["id"] for r in self._conn.execute("SELECT id FROM seen")}

    def mark_seen(self, rid: str, status: str, reason: str = "", at: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO seen(id, status, reason, at) VALUES(?,?,?,?)",
                (rid, status, reason, at or now_iso()),
            )
            self._conn.commit()

    # -- adding --------------------------------------------------------------

    def add_items(
        self,
        items: Sequence[Dict[str, Any]],
        skipped: Sequence[Dict[str, Any]] = (),
    ) -> AddResult:
        """Validate judged items and store them.

        Trash is only recorded as seen. Kept items go into the collection.
        """
        added = trashed = 0
        errors: List[str] = []
        for raw in items:
            item = dict(raw)
            rid = str(item.get("id") or "")
            missing = [k for k in REQUIRED if not item.get(k)]
            verdict = normalise_verdict(item.get("verdict"))
            if verdict is None and "verdict" not in missing:
                errors.append(f"{rid or '?'}: unknown verdict {item.get('verdict')!r}")
                continue
            if verdict == "Trash":
                if rid:
                    if self.unseen([rid]):
                        self.count_trash_creator(str(item.get("creator") or ""))
                    self.mark_seen(rid, "Trash", str(item.get("takeaway") or ""))
                    trashed += 1
                else:
                    errors.append("?: missing id")
                continue
            if missing:
                errors.append(f"{rid or '?'}: missing {', '.join(missing)}")
                continue
            if not ID_RE.match(rid):
                errors.append(f"{rid}: invalid id")
                continue
            item["verdict"] = verdict
            row = self._row_from_item(item, errors)
            with self._lock:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO reels("
                    + ",".join(row)
                    + ") VALUES("
                    + ",".join("?" * len(row))
                    + ")",
                    list(row.values()),
                )
                self._conn.execute(
                    "INSERT OR IGNORE INTO seen(id, status, reason, at) "
                    "VALUES(?,?,?,?)",
                    (rid, verdict, "", row["collected_at"]),
                )
                self._conn.commit()
            if cur.rowcount:
                added += 1
            else:
                errors.append(f"{rid}: already in the collection")
        for s in skipped:
            if s.get("id"):
                self.mark_seen(str(s["id"]), "skipped", str(s.get("reason") or ""))
        return AddResult(added, trashed, len(skipped), errors)

    @staticmethod
    def _row_from_item(item: Dict[str, Any], errors: List[str]) -> Dict[str, Any]:
        rid = str(item["id"])
        category = item.get("category")
        if category not in CATEGORIES:
            category = "Other"
        insights = item.get("insights") or []
        if not isinstance(insights, list):
            insights = [str(insights)]
        recipe = item.get("recipe")
        if recipe is not None:
            ok = (
                isinstance(recipe, dict)
                and isinstance(recipe.get("ingredients"), list)
                and isinstance(recipe.get("steps"), list)
                and recipe["ingredients"]
                and recipe["steps"]
            )
            if not ok:
                errors.append(f"{rid}: recipe needs ingredients and steps; dropped")
                recipe = None
        duration = item.get("duration")
        try:
            duration = int(round(float(duration))) if duration else None
        except (TypeError, ValueError):
            duration = None
        return {
            "id": rid,
            "url": str(item["url"]),
            "creator": item.get("creator"),
            "category": category,
            "verdict": item["verdict"],
            "title": str(item["title"]),
            "takeaway": str(item["takeaway"]),
            "takeaway_zh": str(item["takeaway_zh"]).strip()
            if item.get("takeaway_zh")
            else None,
            "insights": json.dumps([str(x) for x in insights], ensure_ascii=False),
            "action": item.get("action") or None,
            "caution": item.get("caution") or None,
            "recipe": json.dumps(recipe, ensure_ascii=False) if recipe else None,
            "watch_full": 1 if item.get("watch_full") else 0,
            "judged_from": item.get("judged_from") or item.get("used") or None,
            "thumbnail": item.get("thumbnail") or None,
            "source": item.get("source") or None,
            "posted": item.get("posted") or None,
            "duration": duration,
            "collected_at": item.get("collected_at") or now_iso(),
            "watched_at": item.get("watched_at") or None,
            "removed_at": None,
            "rating": item.get("rating") if item.get("rating") in RATINGS else None,
            "rated_at": item.get("rated_at") or None,
        }

    # -- reading -------------------------------------------------------------

    @staticmethod
    def _to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["insights"] = json.loads(d.get("insights") or "[]")
        d["recipe"] = json.loads(d["recipe"]) if d.get("recipe") else None
        d["watch_full"] = bool(d.get("watch_full"))
        d["watched"] = bool(d.get("watched_at"))
        return d

    def get(self, rid: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reels WHERE id = ?", (rid,)
            ).fetchone()
        return self._to_dict(row) if row else None

    def list(
        self,
        *,
        verdicts: Optional[Sequence[str]] = None,
        unwatched: bool = False,
        query: str = "",
        category: str = "",
        removed: bool = False,
        limit: int = 200,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """List reels, best verdict first then newest.

        ``removed=True`` lists only removed reels that can still be restored.
        """
        where: List[str] = []
        args: List[Any] = []
        if removed:
            where.append("removed_at IS NOT NULL")
        else:
            where.append("removed_at IS NULL")
        if verdicts:
            norm = [v for v in (normalise_verdict(x) for x in verdicts) if v]
            if norm:
                where.append(f"verdict IN ({','.join('?' * len(norm))})")
                args.extend(norm)
        if unwatched:
            where.append("watched_at IS NULL")
        if category:
            where.append("category = ?")
            args.append(category)
        for word in query.split():
            like = f"%{word}%"
            where.append(
                "(title LIKE ? OR takeaway LIKE ? OR takeaway_zh LIKE ?"
                " OR creator LIKE ? OR insights LIKE ? OR category LIKE ?"
                " OR recipe LIKE ? OR id = ?)"
            )
            args.extend([like, like, like, like, like, like, like, word])
        sql = (
            "SELECT * FROM reels WHERE "
            + " AND ".join(where)
            + f" ORDER BY {_VERDICT_ORDER}, collected_at DESC, id LIMIT ? OFFSET ?"
        )
        args.extend([max(1, min(int(limit), 1000)), max(0, int(offset))])
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [self._to_dict(r) for r in rows]

    def find(self, id_or_query: str, *, removed: bool = False) -> List[Dict[str, Any]]:
        """Resolve an id or a free-text description to matching reels."""
        text = id_or_query.strip()
        if not text:
            return []
        exact = self.get(text)
        if exact and bool(exact["removed_at"]) == removed:
            return [exact]
        m = re.search(r"/(?:reel|reels|p)/([A-Za-z0-9_-]{5,})", text)
        if m:
            hit = self.get(m.group(1))
            return [hit] if hit and bool(hit["removed_at"]) == removed else []
        words = [w for w in re.findall(r"[\w']+", text.lower()) if w not in _STOP]
        if not words:
            return []
        hits = self.list(query=" ".join(words), removed=removed, limit=20)
        if not hits and len(words) > 1:
            # Fall back to reels that match most of the words.
            scored: Dict[str, tuple[int, Dict[str, Any]]] = {}
            for w in words:
                for r in self.list(query=w, removed=removed, limit=50):
                    n, _ = scored.get(r["id"], (0, r))
                    scored[r["id"]] = (n + 1, r)
            best = max((n for n, _ in scored.values()), default=0)
            if best >= max(2, (len(words) + 1) // 2):
                hits = [r for n, r in scored.values() if n == best]
        return hits

    def last_watched(self) -> str:
        """When a reel was last marked watched ("" when never)."""
        with self._lock:
            row = self._conn.execute("SELECT MAX(watched_at) FROM reels").fetchone()
        return row[0] or ""

    def first_collected(self) -> str:
        """When the oldest reel in the collection was added ("" when empty)."""
        with self._lock:
            row = self._conn.execute("SELECT MIN(collected_at) FROM reels").fetchone()
        return row[0] or ""

    def counts(self) -> Dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT verdict, COUNT(*) AS n, "
                "SUM(CASE WHEN watched_at IS NULL THEN 1 ELSE 0 END) AS unwatched "
                "FROM reels WHERE removed_at IS NULL GROUP BY verdict"
            ).fetchall()
            cat_rows = self._conn.execute(
                "SELECT category, COUNT(*) AS n, "
                "SUM(CASE WHEN watched_at IS NULL THEN 1 ELSE 0 END) AS unwatched "
                "FROM reels WHERE removed_at IS NULL GROUP BY category"
            ).fetchall()
            removed = self._conn.execute(
                "SELECT COUNT(*) FROM reels WHERE removed_at IS NOT NULL"
            ).fetchone()[0]
            seen = self._conn.execute("SELECT COUNT(*) FROM seen").fetchone()[0]
        by = {v: {"total": 0, "unwatched": 0} for v in KEPT_VERDICTS}
        for r in rows:
            by[r["verdict"]] = {"total": r["n"], "unwatched": r["unwatched"] or 0}
        cats = {c: {"total": 0, "unwatched": 0} for c in CATEGORIES}
        for r in cat_rows:
            cats[r["category"]] = {"total": r["n"], "unwatched": r["unwatched"] or 0}
        return {
            "verdicts": by,
            "categories": cats,
            "total": sum(v["total"] for v in by.values()),
            "removed": removed,
            "seen": seen,
        }

    # -- changes -------------------------------------------------------------

    def _update(
        self, rid: str, sql: str, args: Sequence[Any]
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(sql, [*args, rid])
            self._conn.commit()
        return self.get(rid) if cur.rowcount else None

    def mark_watched(self, rid: str, watched: bool = True) -> Optional[Dict[str, Any]]:
        return self._update(
            rid,
            "UPDATE reels SET watched_at = ? WHERE id = ?",
            [now_iso() if watched else None],
        )

    def rate(self, rid: str, rating: Optional[str]) -> Optional[Dict[str, Any]]:
        """Rate a reel. Thumbs down also removes it (restorable like any removal)."""
        if rating not in (*RATINGS, None):
            raise ValueError("rating must be 'up', 'down' or None")
        now = now_iso()
        return self._update(
            rid,
            "UPDATE reels SET rating = ?, rated_at = ?, removed_at = "
            "CASE WHEN ? = 'down' THEN COALESCE(removed_at, ?) ELSE removed_at END "
            "WHERE id = ?",
            [rating, now, rating, now],
        )

    def relabel(
        self,
        rid: str,
        *,
        verdict: Optional[str] = None,
        category: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Change a reel's verdict or category, keeping the judge's original labels.

        The originals feed the next learning pass. Setting both back to what
        the judge gave clears the correction.
        """
        reel = self.get(rid)
        if reel is None:
            return None
        new_verdict = reel["verdict"]
        if verdict is not None:
            new_verdict = normalise_verdict(verdict)
            if new_verdict not in KEPT_VERDICTS:
                raise ValueError(f"verdict must be one of {', '.join(KEPT_VERDICTS)}")
        new_category = reel["category"]
        if category is not None:
            match = [c for c in CATEGORIES if c.lower() == category.strip().lower()]
            if not match:
                raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
            new_category = match[0]
        if (new_verdict, new_category) == (reel["verdict"], reel["category"]):
            return reel
        ai_verdict = reel.get("ai_verdict") or reel["verdict"]
        ai_category = reel.get("ai_category") or reel["category"]
        if (new_verdict, new_category) == (ai_verdict, ai_category):
            ai_verdict = ai_category = None
        return self._update(
            rid,
            "UPDATE reels SET verdict = ?, category = ?, ai_verdict = ?, "
            "ai_category = ?, relabelled_at = ? WHERE id = ?",
            [
                new_verdict,
                new_category,
                ai_verdict,
                ai_category,
                now_iso() if ai_verdict else None,
            ],
        )

    def remove(self, rid: str) -> Optional[Dict[str, Any]]:
        return self._update(
            rid,
            "UPDATE reels SET removed_at = ? WHERE id = ? AND removed_at IS NULL",
            [now_iso()],
        )

    def undo_remove(self, rid: str) -> Optional[Dict[str, Any]]:
        """Restore a removed reel if it is still inside the undo window.

        A thumbs down is cleared too, since it is what removed the reel.
        """
        reel = self.get(rid)
        if not reel or not reel["removed_at"]:
            return None
        if self._expired(reel["removed_at"]):
            return None
        return self._update(
            rid,
            "UPDATE reels SET removed_at = NULL, "
            "rated_at = CASE WHEN rating = 'down' THEN ? ELSE rated_at END, "
            "rating = CASE WHEN rating = 'down' THEN NULL ELSE rating END "
            "WHERE id = ?",
            [now_iso()],
        )

    def last_removed(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reels WHERE removed_at IS NOT NULL "
                "ORDER BY removed_at DESC LIMIT 1"
            ).fetchone()
        if not row or self._expired(row["removed_at"]):
            return None
        return self._to_dict(row)

    def _expired(self, removed_at: str) -> bool:
        try:
            when = datetime.fromisoformat(removed_at)
        except ValueError:
            return True
        return datetime.now() - when > timedelta(days=self._undo_days)

    def purge_expired(self) -> List[Dict[str, Any]]:
        """Delete removed reels whose undo window has ended. Returns them."""
        cutoff = (datetime.now() - timedelta(days=self._undo_days)).isoformat(
            timespec="seconds"
        )
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reels WHERE removed_at IS NOT NULL AND removed_at < ?",
                (cutoff,),
            ).fetchall()
            self._conn.executemany(
                "DELETE FROM reels WHERE id = ?", [(r["id"],) for r in rows]
            )
            self._conn.commit()
        return [self._to_dict(r) for r in rows]

    def missing_translations(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Kept reels without a Chinese takeaway, unwatched and best first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reels WHERE removed_at IS NULL "
                "AND (takeaway_zh IS NULL OR takeaway_zh = '') "
                f"ORDER BY watched_at IS NOT NULL, {_VERDICT_ORDER}, collected_at DESC "
                "LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [self._to_dict(r) for r in rows]

    def set_translations(self, translations: Dict[str, str]) -> int:
        """Store Chinese takeaways by reel id. Returns how many were saved."""
        rows = [(zh.strip(), rid) for rid, zh in translations.items() if zh.strip()]
        if not rows:
            return 0
        with self._lock:
            before = self._conn.total_changes
            self._conn.executemany(
                "UPDATE reels SET takeaway_zh = ? WHERE id = ?", rows
            )
            self._conn.commit()
            return self._conn.total_changes - before

    def feedback_since(self, since: str) -> List[Dict[str, Any]]:
        """Reels rated or relabelled after *since*, for the learning pass."""
        since = since or ""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reels WHERE (rating IS NOT NULL AND rated_at > ?) "
                "OR relabelled_at > ? ORDER BY COALESCE(relabelled_at, rated_at)",
                (since, since),
            ).fetchall()
        return [self._to_dict(r) for r in rows]

    def verdicts_by_creator(self) -> Dict[str, List[str]]:
        """Verdicts per creator, including Trash recorded only in ``seen``."""
        out: Dict[str, List[str]] = {}
        with self._lock:
            for r in self._conn.execute("SELECT creator, verdict FROM reels"):
                if r["creator"]:
                    out.setdefault(r["creator"], []).append(r["verdict"])
            trash = self.get_meta_unlocked("trash_creators")
        for creator, n in json.loads(trash or "{}").items():
            out.setdefault(creator, []).extend(["Trash"] * int(n))
        return out

    def get_meta_unlocked(self, key: str) -> str:
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row and row["value"] else ""

    def count_trash_creator(self, creator: str) -> None:
        if not creator:
            return
        data = json.loads(self.get_meta("trash_creators") or "{}")
        data[creator] = int(data.get(creator, 0)) + 1
        self.set_meta("trash_creators", json.dumps(data, ensure_ascii=False))


_STOP = {
    "the",
    "a",
    "an",
    "reel",
    "reels",
    "remove",
    "delete",
    "from",
    "my",
    "collection",
    "one",
    "about",
    "that",
    "this",
    "with",
    "of",
    "on",
    "in",
    "and",
    "to",
    "please",
    "video",
    "post",
}

__all__ = ["AddResult", "CollectionStore", "normalise_verdict", "now_iso"]
