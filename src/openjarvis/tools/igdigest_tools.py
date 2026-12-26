"""Agent tools for the IG Digest reel collection.

Lets an agent (in chat or on a channel such as Telegram) list and search the
collection, remove reels and undo a removal, mark reels as watched, rate them,
and start the daily collection run.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any, Dict, List

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


def _store():
    from openjarvis.igdigest.service import get_store

    return get_store()


def _brief(reel: Dict[str, Any]) -> Dict[str, Any]:
    out = {
        "id": reel["id"],
        "verdict": reel["verdict"],
        "title": reel["title"],
        "takeaway": reel["takeaway"],
        "creator": reel.get("creator"),
        "category": reel.get("category"),
        "url": reel["url"],
        "watched": bool(reel.get("watched_at")),
        "rating": reel.get("rating"),
    }
    if reel.get("recipe"):
        out["has_recipe"] = True
    return out


class _IgDigestTool(BaseTool):
    def _result(self, success: bool, content: Any) -> ToolResult:
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        return ToolResult(tool_name=self.spec.name, content=content, success=success)

    def _resolve(self, params: Dict[str, Any]) -> tuple[Dict[str, Any] | None, str]:
        store = _store()
        target = str(params.get("id") or params.get("query") or "").strip()
        if not target:
            return None, "Give the reel id or a short description."
        hits = store.find(target)
        if len(hits) == 1:
            return hits[0], ""
        if not hits:
            return None, f"No reel in the collection matches {target!r}."
        lines = "\n".join(f"- {h['id']}: {h['title']}" for h in hits[:10])
        return None, f"Several reels match {target!r}; ask which one:\n{lines}"

    def known_as(self, **params: Any) -> str:
        """The title of the one reel that a call is about, or ""."""
        reel, _ = self._resolve(params)
        return str(reel["title"]) if reel else ""


@ToolRegistry.register("igdigest_list")
class IgDigestListTool(_IgDigestTool):
    """List or search reels in the collection."""

    tool_id = "igdigest_list"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="igdigest_list",
            description=(
                "List or search the Instagram reel collection (IG Digest). "
                "Reels are judged Gold, Silver or Bronze. Use query to search "
                "titles, takeaways, creators and recipes."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words to search for."},
                    "verdicts": {
                        "type": "string",
                        "description": "Comma-separated verdicts, e.g. 'gold,silver'.",
                    },
                    "unwatched": {
                        "type": "boolean",
                        "description": "Only reels not yet marked as watched.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum results (default 10).",
                    },
                },
            },
            category="igdigest",
        )

    def execute(self, **params: Any) -> ToolResult:
        from openjarvis.igdigest.service import parse_verdicts

        reels = _store().list(
            verdicts=parse_verdicts(params.get("verdicts")),
            unwatched=bool(params.get("unwatched")),
            query=str(params.get("query") or ""),
            limit=int(params.get("limit") or 10),
        )
        return self._result(
            True, {"count": len(reels), "reels": [_brief(r) for r in reels]}
        )


@ToolRegistry.register("igdigest_remove")
class IgDigestRemoveTool(_IgDigestTool):
    """Remove a reel from the collection (can be undone)."""

    tool_id = "igdigest_remove"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="igdigest_remove",
            description=(
                "Remove a reel from the IG Digest collection, by id, Instagram "
                "link or a short description such as 'salmon recipe'. If several "
                "reels match, nothing is removed and the matches are returned. "
                "A removal can be undone with igdigest_undo_remove."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "Reel id or Instagram link.",
                    },
                    "query": {
                        "type": "string",
                        "description": "Short description of the reel.",
                    },
                },
            },
            category="igdigest",
        )

    def execute(self, **params: Any) -> ToolResult:
        reel, why = self._resolve(params)
        if reel is None:
            return self._result(False, why)
        _store().remove(reel["id"])
        days = _store().undo_days
        return self._result(
            True,
            f"Removed {reel['id']} ({reel['title']}). "
            f"It can be restored for {days} days.",
        )


@ToolRegistry.register("igdigest_undo_remove")
class IgDigestUndoRemoveTool(_IgDigestTool):
    """Restore a removed reel."""

    tool_id = "igdigest_undo_remove"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="igdigest_undo_remove",
            description=(
                "Restore a reel removed from the IG Digest collection. Without an "
                "id, restores the most recently removed reel."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "Reel id or description (optional).",
                    },
                },
            },
            category="igdigest",
        )

    def execute(self, **params: Any) -> ToolResult:
        from openjarvis.igdigest.service import undo

        res = undo(_store(), str(params.get("id") or params.get("query") or ""))
        if res["restored"]:
            r = res["restored"]
            return self._result(True, f"Restored {r['id']} ({r['title']}).")
        if len(res["matches"]) > 1:
            lines = "\n".join(f"- {h['id']}: {h['title']}" for h in res["matches"][:10])
            return self._result(
                False, f"Several removed reels match; ask which one:\n{lines}"
            )
        return self._result(
            False, "Nothing to restore (the undo window may have ended)."
        )


@ToolRegistry.register("igdigest_mark_watched")
class IgDigestMarkWatchedTool(_IgDigestTool):
    """Mark a reel as watched or unwatched."""

    tool_id = "igdigest_mark_watched"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="igdigest_mark_watched",
            description=(
                "Mark an IG Digest reel as watched (or unwatched with watched=false)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Reel id or description."},
                    "watched": {"type": "boolean", "description": "Default true."},
                },
                "required": ["id"],
            },
            category="igdigest",
        )

    def execute(self, **params: Any) -> ToolResult:
        reel, why = self._resolve(params)
        if reel is None:
            return self._result(False, why)
        watched = params.get("watched", True) not in (False, "false", "False", 0)
        _store().mark_watched(reel["id"], watched)
        state = "watched" if watched else "unwatched"
        return self._result(True, f"Marked {reel['id']} ({reel['title']}) as {state}.")


@ToolRegistry.register("igdigest_rate")
class IgDigestRateTool(_IgDigestTool):
    """Rate a reel thumbs up or down; ratings tune future judging."""

    tool_id = "igdigest_rate"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="igdigest_rate",
            description=(
                "Rate an IG Digest reel 'up' or 'down' (or 'none' to clear). "
                "Ratings teach the daily judge what to keep."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Reel id or description."},
                    "rating": {"type": "string", "enum": ["up", "down", "none"]},
                },
                "required": ["id", "rating"],
            },
            category="igdigest",
        )

    def execute(self, **params: Any) -> ToolResult:
        rating = str(params.get("rating") or "").lower()
        if rating not in ("up", "down", "none"):
            return self._result(False, "rating must be up, down or none")
        reel, why = self._resolve(params)
        if reel is None:
            return self._result(False, why)
        store = _store()
        store.rate(reel["id"], None if rating == "none" else rating)
        text = f"Rated {reel['id']} ({reel['title']}): {rating}."
        if rating == "down":
            text += (
                " A thumbs down removes it; it can be restored for "
                f"{store.undo_days} days."
            )
        return self._result(True, text)


@ToolRegistry.register("igdigest_run_daily")
class IgDigestRunDailyTool(_IgDigestTool):
    """Run the daily collect-and-judge pipeline in its own process."""

    tool_id = "igdigest_run_daily"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="igdigest_run_daily",
            description=(
                "Run the scheduled IG Digest check: when due, collect new "
                "Instagram reels with the collecting account, transcribe and "
                "judge them, and add the keepers to the collection. It does "
                "nothing until the next collection is due, and only collects "
                "reels sent by DM while automatic collection is paused; the "
                "result's schedule says which. Takes up to an hour. Call it "
                "once per day."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "force": {
                        "type": "boolean",
                        "description": (
                            "Collect from every source now, ignoring the "
                            "schedule and pauses. Only when the person asks "
                            "for a collection right now."
                        ),
                    },
                },
            },
            category="igdigest",
            timeout_seconds=7200.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        from openjarvis.igdigest.pipeline import read_status
        from openjarvis.igdigest.service import get_store
        from openjarvis.igdigest.settings import load_settings

        cmd: List[str] = [sys.executable, "-m", "openjarvis.cli", "igdigest", "daily"]
        if params.get("force") not in (True, "true", "True", 1):
            cmd.append("--scheduled")
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=7000,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return self._result(False, "The daily run did not finish within two hours.")
        tail = "\n".join((proc.stdout or proc.stderr or "").strip().splitlines()[-15:])
        counts = get_store(load_settings()).counts()
        status = read_status(load_settings())
        summary = {
            "exit_code": proc.returncode,
            "needs_you": proc.returncode == 3,
            "message": status.get("message", ""),
            "schedule": status.get("schedule"),
            "unwatched_gold": counts["verdicts"]["Gold"]["unwatched"],
            "unwatched_silver": counts["verdicts"]["Silver"]["unwatched"],
            "log_tail": tail,
        }
        return self._result(proc.returncode in (0, 4), summary)


__all__ = [
    "IgDigestListTool",
    "IgDigestMarkWatchedTool",
    "IgDigestRateTool",
    "IgDigestRemoveTool",
    "IgDigestRunDailyTool",
    "IgDigestUndoRemoveTool",
]
