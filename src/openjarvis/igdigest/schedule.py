"""Rules for automatic IG Digest runs.

The scheduled task checks once a day with ``jarvis igdigest daily --scheduled``.
A collection is due every ``interval_days`` days. Collecting from Saved,
Following and Reels pauses while either of these holds:

* no reel has been marked watched for ``idle_days`` days (the idle pause);
* ``max_unwatched`` or more Gold and Silver reels are waiting unwatched.

While paused, a due check still collects the reels the main account sent by
DM. Marking a reel watched after an idle pause restarts the cycle: the next
check collects straight away, then every ``interval_days`` days after that.
Manual runs (``jarvis igdigest daily`` without ``--scheduled``) ignore all of
this.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from openjarvis.igdigest.settings import IgDigestSettings
from openjarvis.igdigest.store import CollectionStore, now_iso

NEXT_DUE = "auto_next_due"
PAUSED_SINCE = "auto_paused_since"
DASHBOARD_VERDICTS = ("Gold", "Silver")

# What a check does: collect everything, collect DMs only, judge only, or
# nothing yet because the next collection is not due.
FULL, DM_ONLY, JUDGE_ONLY, WAIT = "full", "dm", "judge", "wait"


def parse_time(value: Any) -> Optional[datetime]:
    """Parse a stored timestamp as naive local time (None when unreadable)."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    if when.tzinfo is not None:
        when = when.astimezone().replace(tzinfo=None)
    return when


def _parse_date(value: str) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _days(value: float) -> str:
    n = f"{value:g}"
    return f"{n} day" if n == "1" else f"{n} days"


@dataclass
class Plan:
    """What the next scheduled check does, and why."""

    mode: str
    next_due: date
    paused: List[str] = field(default_factory=list)
    restarting: bool = False
    last_watched: Optional[str] = None
    unwatched: int = 0
    idle_days: float = 0
    max_unwatched: int = 0
    interval_days: int = 1

    def status(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "next_run": self.next_due.isoformat(),
            "paused": list(self.paused),
            "restarting": self.restarting,
            "last_watched": self.last_watched,
            "unwatched": self.unwatched,
            "max_unwatched": self.max_unwatched,
            "idle_days": self.idle_days,
            "interval_days": self.interval_days,
        }

    def reasons(self) -> List[str]:
        out = []
        if "idle" in self.paused:
            out.append(f"no reel marked watched for {_days(self.idle_days)}")
        if "limit" in self.paused:
            out.append(
                f"{self.unwatched} unwatched Gold and Silver reels "
                f"(limit {self.max_unwatched})"
            )
        return out

    def describe(self) -> str:
        why = "; ".join(self.reasons())
        if self.mode == WAIT:
            text = f"scheduled check: next collection on {self.next_due.isoformat()}"
            return text + (f" (paused: {why})" if why else "")
        if self.mode == FULL:
            head = "scheduled check: restarting collection after a watch"
            return head if self.restarting else "scheduled check: collecting"
        what = "DMs only" if self.mode == DM_ONLY else "judging only"
        return f"scheduled check: automatic collection paused ({why}); {what}"


def _interval(settings: IgDigestSettings) -> int:
    try:
        return max(1, int(settings.interval_days))
    except (TypeError, ValueError):
        return 3


def _next_due(settings: IgDigestSettings, store: CollectionStore, today: date) -> date:
    stored = _parse_date(store.get_meta(NEXT_DUE))
    if stored:
        return stored
    # First scheduled check: carry on from the last run instead of starting now.
    last = parse_time(store.get_meta("last_run"))
    if last:
        return last.date() + timedelta(days=_interval(settings))
    return today


def plan(
    settings: IgDigestSettings,
    store: CollectionStore,
    now: Optional[datetime] = None,
) -> Plan:
    """Work out what a scheduled check would do now, without changing anything."""
    now = now or datetime.now()
    today = now.date()
    idle_days = max(0.0, float(settings.idle_days or 0))
    limit = max(0, int(settings.max_unwatched or 0))

    last_watched = store.last_watched()
    since = parse_time(last_watched) or parse_time(store.first_collected())
    idle = bool(idle_days and since and now - since > timedelta(days=idle_days))

    # A watch after an idle pause restarts the cycle from today.
    restarting = bool(store.get_meta(PAUSED_SINCE)) and not idle
    next_due = today if restarting else _next_due(settings, store, today)

    counts = store.counts()["verdicts"]
    unwatched = sum(int(counts[v]["unwatched"]) for v in DASHBOARD_VERDICTS)
    paused = []
    if idle:
        paused.append("idle")
    if limit and unwatched >= limit:
        paused.append("limit")

    if today < next_due:
        mode = WAIT
    elif not paused:
        mode = FULL
    else:
        mode = DM_ONLY if "dm" in settings.sources else JUDGE_ONLY
    return Plan(
        mode=mode,
        next_due=next_due,
        paused=paused,
        restarting=restarting,
        last_watched=last_watched or None,
        unwatched=unwatched,
        idle_days=idle_days,
        max_unwatched=limit,
        interval_days=_interval(settings),
    )


def begin(
    settings: IgDigestSettings,
    store: CollectionStore,
    now: Optional[datetime] = None,
) -> Plan:
    """Plan a scheduled check and record the start or end of an idle pause."""
    now = now or datetime.now()
    p = plan(settings, store, now)
    if p.restarting:
        store.set_meta(PAUSED_SINCE, "")
        store.set_meta(NEXT_DUE, now.date().isoformat())
    elif "idle" in p.paused and not store.get_meta(PAUSED_SINCE):
        store.set_meta(PAUSED_SINCE, now_iso())
    return p


def finish(
    settings: IgDigestSettings,
    store: CollectionStore,
    now: Optional[datetime] = None,
) -> date:
    """Record that a due check ran; the next one is ``interval_days`` later."""
    now = now or datetime.now()
    nxt = now.date() + timedelta(days=_interval(settings))
    store.set_meta(NEXT_DUE, nxt.isoformat())
    return nxt


__all__ = [
    "DM_ONLY",
    "FULL",
    "JUDGE_ONLY",
    "Plan",
    "WAIT",
    "begin",
    "finish",
    "parse_time",
    "plan",
]
