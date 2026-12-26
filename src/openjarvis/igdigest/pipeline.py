"""The daily IG Digest run: collect, prepare, judge, store.

``collect`` signs in, follows a few queued creators and downloads up to
``max_new`` new reels into the pending folder. ``judge`` learns from new
ratings, judges everything pending and adds the results to the collection.
``daily`` does both. A lock file stops two runs overlapping. ``scheduled``
is what the automatic daily check runs (see :mod:`openjarvis.igdigest.schedule`).
"""

from __future__ import annotations

import json
import os
import random
import shutil
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from openjarvis.igdigest import follow
from openjarvis.igdigest.judge import (
    BaseJudge,
    PendingReel,
    load_pending,
    make_judge,
    teaches,
)
from openjarvis.igdigest.profile import ensure_profile, read_profile, replace_learned
from openjarvis.igdigest.settings import IgDigestSettings, load_settings
from openjarvis.igdigest.store import CollectionStore, now_iso

MAX_ATTEMPTS = 3
EXIT_OK, EXIT_FAILED, EXIT_NEEDS_YOU, EXIT_BUSY = 0, 1, 3, 4


class Logger:
    def __init__(self, settings: IgDigestSettings, echo: bool = True) -> None:
        settings.logs_dir.mkdir(parents=True, exist_ok=True)
        self.file = settings.logs_dir / f"{datetime.now():%Y-%m-%d}.log"
        self.echo = echo
        self.lines: List[str] = []

    def __call__(self, msg: str) -> None:
        line = f"{datetime.now():%H:%M:%S} {msg}"
        self.lines.append(line)
        if self.echo:
            print(line, flush=True)
        with open(self.file, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def read_status(settings: IgDigestSettings) -> Dict[str, Any]:
    try:
        st = json.loads(settings.status_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        st = {}
    st["pending_now"] = len(pending_ids(settings))
    lock = settings.root / "run.lock"
    st["running"] = lock.exists() and _lock_alive(lock)
    return st


def set_status(settings: IgDigestSettings, **fields: Any) -> None:
    settings.root.mkdir(parents=True, exist_ok=True)
    try:
        st = json.loads(settings.status_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        st = {}
    st.update(fields)
    st["updated"] = now_iso()
    tmp = settings.status_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, settings.status_path)


def pending_ids(settings: IgDigestSettings) -> set[str]:
    d = settings.pending_dir
    return {p.name for p in d.iterdir() if p.is_dir()} if d.is_dir() else set()


def _lock_alive(lock: Path) -> bool:
    try:
        pid = int(lock.read_text().strip() or 0)
    except (OSError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        import psutil  # type: ignore[import-untyped]

        return psutil.pid_exists(pid)
    except ImportError:
        # Without psutil, treat locks younger than 3 hours as live.
        return time.time() - lock.stat().st_mtime < 3 * 3600


class Busy(RuntimeError):
    pass


@contextmanager
def run_lock(settings: IgDigestSettings) -> Iterator[None]:
    settings.root.mkdir(parents=True, exist_ok=True)
    lock = settings.root / "run.lock"
    if lock.exists() and _lock_alive(lock):
        raise Busy("another IG Digest run is in progress")
    lock.write_text(str(os.getpid()))
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def open_store(settings: IgDigestSettings) -> CollectionStore:
    settings.ensure_dirs()
    return CollectionStore(settings.db_path, undo_days=settings.undo_days)


# ---------------------------------------------------------------- steps


# Download errors that usually clear up on a later run (Instagram throttling
# logged-out requests, network trouble). Anything else, such as a private or
# deleted post, is skipped for good straight away.
TRANSIENT_ERRORS = (
    "empty media response",
    "http error 429",
    "rate-limit",
    "rate limit",
    "timed out",
    "timeout",
    "temporarily",
    "connection",
    "unable to download webpage",
    "unable to download json",
)


def is_transient(reason: str) -> bool:
    low = reason.lower()
    return any(t in low for t in TRANSIENT_ERRORS)


def _load_retries(store: CollectionStore) -> Dict[str, int]:
    try:
        data = json.loads(store.get_meta("download_retries") or "{}")
    except ValueError:
        return {}
    return {str(k): int(v) for k, v in data.items()} if isinstance(data, dict) else {}


def collect(
    settings: IgDigestSettings,
    store: CollectionStore,
    log: Callable[[str], None],
    *,
    prepare: Callable[..., Optional[str]] | None = None,
    gather: Callable[..., Dict[str, Any]] | None = None,
    transcribe: Callable[[Path], str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    from openjarvis.igdigest import collector, media

    prepare = prepare or media.prepare
    gather = gather or collector.collect
    have = store.seen_ids() | pending_ids(settings)
    code = EXIT_OK
    picked: List[Dict[str, Any]] = []
    follows: List[str] = []

    def remember_thread(url: str) -> None:
        store.set_meta("dm_thread", url)

    if not settings.dm_thread and store.get_meta("dm_thread"):
        settings.dm_thread = store.get_meta("dm_thread")
    try:
        got = gather(settings, have, log, on_dm_thread=remember_thread)
        picked, follows = got["picked"], got["followed"]
        set_status(settings, login="ok", message="")
    except collector.Stop as exc:
        log(f"STOP {exc}")
        set_status(settings, login="needs you", message=str(exc))
        code = EXIT_NEEDS_YOU
    except Exception as exc:
        log(f"collect failed: {type(exc).__name__}: {exc}")
        set_status(settings, message=f"collect failed: {exc}")
        code = EXIT_FAILED

    transcribe = transcribe or media.Transcriber(settings)
    skipped = []
    later = 0
    retries = _load_retries(store)
    for i, item in enumerate(picked, 1):
        rid = item["id"]
        log(f"[{i}/{len(picked)}] {rid} ({item.get('source')})")
        try:
            err = prepare(item, settings, transcribe)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
        if err:
            shutil.rmtree(settings.pending_dir / rid, ignore_errors=True)
            tries = retries.get(rid, 0) + 1
            if is_transient(err) and tries < MAX_ATTEMPTS:
                retries[rid] = tries
                later += 1
                log(f"  will retry next run ({tries}/{MAX_ATTEMPTS}): {err}")
            else:
                retries.pop(rid, None)
                log(f"  skipped: {err}")
                skipped.append({"id": rid, "reason": err})
        else:
            retries.pop(rid, None)
        if i < len(picked):
            sleep(random.uniform(4, 9))
    store.set_meta("download_retries", json.dumps(retries))
    store.add_items([], skipped)
    n = len(pending_ids(settings))
    got_n = len(picked) - len(skipped) - later
    set_status(
        settings,
        last_collect=now_iso(),
        collected=got_n,
        followed=follows,
        pending=n,
    )
    retry_note = f", retry later {later}" if later else ""
    log(f"collected {got_n}, skipped {len(skipped)}{retry_note}, pending {n}")
    return code


def learn(
    settings: IgDigestSettings, store: CollectionStore, judge: BaseJudge, log
) -> int:
    """Update the profile from ratings and relabels since the last learning pass."""
    since = store.get_meta("last_learned")
    ratings = [r for r in store.feedback_since(since) if teaches(r)]
    if not ratings:
        return 0
    path = ensure_profile(settings.profile_file)
    profile = read_profile(path)
    try:
        bullets = judge.learn(profile, ratings)
    except Exception as exc:
        log(f"learning from ratings failed: {exc}")
        return 0
    if bullets:
        path.write_text(replace_learned(profile, bullets), encoding="utf-8")
    store.set_meta("last_learned", now_iso())
    log(f"learned from {len(ratings)} ratings and relabels")
    return len(ratings)


TRANSLATE_BATCH = 40


def translate(
    settings: IgDigestSettings,
    store: CollectionStore,
    judge_impl: BaseJudge,
    log: Callable[[str], None],
    *,
    limit: int = TRANSLATE_BATCH,
) -> int:
    """Add Hong Kong Chinese takeaways to reels that only have English ones."""
    reels = store.missing_translations(limit)
    if not reels:
        return 0
    try:
        got = judge_impl.translate(reels)
    except Exception as exc:
        log(f"translating takeaways failed: {exc}")
        return 0
    wanted = {r["id"] for r in reels}
    saved = store.set_translations({k: v for k, v in got.items() if k in wanted})
    log(f"translated {saved} of {len(reels)} takeaways into Chinese")
    return saved


def judge(
    settings: IgDigestSettings,
    store: CollectionStore,
    log: Callable[[str], None],
    *,
    judge_impl: BaseJudge | None = None,
    count_attempts: bool = True,
) -> int:
    """Learn from ratings, judge pending reels, then tidy up the collection.

    The tidying (translations, deleting removed reels whose undo window has
    ended, ``last_run``) happens on every run, even when nothing is pending.
    A reel that is not judged uses up one of its ``MAX_ATTEMPTS`` tries,
    unless *count_attempts* is off.
    """
    judge_impl = judge_impl or make_judge(settings)
    learn(settings, store, judge_impl, log)
    reels = judgeable(settings, store)
    cleanup(settings, store)
    code = EXIT_OK
    extra: Dict[str, Any] = {}
    if reels:
        code, extra["unfollow_candidates"] = _judge_reels(
            settings, store, judge_impl, reels, log, count_attempts=count_attempts
        )
    else:
        log("nothing pending to judge")
    cleanup(settings, store)
    translate(settings, store, judge_impl, log)
    purge_removed(settings, store, log)
    store.set_meta("last_run", now_iso())
    set_status(
        settings,
        last_judge=now_iso(),
        pending=len(pending_ids(settings)),
        judge=judge_impl.name,
        **extra,
    )
    return code


def judgeable(settings: IgDigestSettings, store: CollectionStore) -> List[PendingReel]:
    """Pending reels that are not in the collection or the seen list yet."""
    return [r for r in load_pending(settings.pending_dir) if store.unseen([r.id])]


def _judge_reels(
    settings: IgDigestSettings,
    store: CollectionStore,
    judge_impl: BaseJudge,
    reels: List[PendingReel],
    log: Callable[[str], None],
    *,
    count_attempts: bool = True,
) -> tuple[int, List[str]]:
    """Judge *reels* and store the results. Returns the exit code and the
    creators worth unfollowing."""
    profile = read_profile(ensure_profile(settings.profile_file))
    titles = [r["title"] for r in store.list(limit=80)]
    log(f"judging {len(reels)} reels with the {judge_impl.name} judge")
    code = EXIT_OK
    try:
        out = judge_impl.judge(reels, profile, titles)
    except Exception as exc:
        log(f"judge failed: {exc}")
        out = None
        code = EXIT_FAILED
    gold_creators: List[str] = []
    if out is not None:
        result = store.add_items(out.items, out.skipped)
        for e in result.errors:
            log(f"ERROR {e}")
        log(f"added {result.added}, trash {result.trashed}, skipped {result.skipped}")
        for it in out.items:
            if str(it.get("verdict")).capitalize() == "Gold" and it.get("creator"):
                gold_creators.append(it["creator"])
            if str(it.get("verdict")).capitalize() in ("Gold", "Silver"):
                log(f"  {it['verdict']}: {it.get('title')}")
        if out.log and out.items == [] and out.skipped == []:
            log(out.log[-1000:])
    # Reels the judge did not return stay pending; give up after a few tries.
    done = store.seen_ids()
    for r in reels:
        if r.id in done or not count_attempts:
            continue
        attempts = int(r.meta.get("attempts", 0)) + 1
        if attempts >= MAX_ATTEMPTS:
            store.mark_seen(r.id, "skipped", "could not be judged")
        else:
            r.meta["attempts"] = attempts
            (r.folder / "meta.json").write_text(
                json.dumps(r.meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    added = follow.enqueue(
        settings.follow_queue_path, settings.followed_path, gold_creators
    )
    if added:
        log("queued to follow: " + ", ".join(added))
    candidates = follow.unfollow_candidates(
        store.verdicts_by_creator(), follow.followed(settings.followed_path)
    )
    if candidates:
        log(
            "only Bronze or Trash so far (consider unfollowing): "
            + ", ".join(candidates)
        )
    return code, candidates


def purge_removed(
    settings: IgDigestSettings, store: CollectionStore, log: Callable[[str], None]
) -> int:
    """Delete removed reels whose undo window has ended, with their thumbnails."""
    purged = store.purge_expired()
    for p in purged:
        if p.get("thumbnail"):
            (settings.thumbs_dir / p["thumbnail"]).unlink(missing_ok=True)
    if purged:
        n = len(purged)
        log(f"deleted {n} removed reel{'' if n == 1 else 's'} (undo window over)")
    return len(purged)


def cleanup(settings: IgDigestSettings, store: CollectionStore) -> None:
    """Delete judged or skipped pending folders and Trash thumbnails."""
    seen = store.seen_ids()
    for d in (
        list(settings.pending_dir.iterdir()) if settings.pending_dir.is_dir() else []
    ):
        if d.is_dir() and d.name in seen:
            shutil.rmtree(d, ignore_errors=True)
            if store.get(d.name) is None:
                (settings.thumbs_dir / f"{d.name}.jpg").unlink(missing_ok=True)


def scheduled(
    settings: IgDigestSettings,
    store: CollectionStore,
    log: Callable[[str], None],
    *,
    collect_step: Callable[..., int] | None = None,
    judge_step: Callable[..., int] | None = None,
    now: datetime | None = None,
) -> int:
    """One scheduled check: collect when due, honouring the pause rules.

    See :mod:`openjarvis.igdigest.schedule`. While paused, a due check only
    collects reels sent by DM from the main account and follows nobody.
    A failed collection leaves the run due, so the next daily check tries
    again. Reels an earlier run collected but could not judge are judged on
    the next check, even when no collection is due. Those in-between retries
    do not use up the reels' judging attempts: only due checks (and manual
    runs) do, so a judge that is down for a few days still has as long to
    recover as without the retries.
    """
    from openjarvis.igdigest import schedule

    collect_step = collect_step or collect
    judge_step = judge_step or judge
    plan = schedule.begin(settings, store, now)
    log(plan.describe())
    if plan.mode == schedule.WAIT:
        code = EXIT_OK
        left = len(judgeable(settings, store))
        if left:
            reels = "reel" if left == 1 else "reels"
            log(f"judging {left} {reels} left from an earlier run")
            code = judge_step(settings, store, log, count_attempts=False)
        set_status(settings, schedule=plan.status())
        return code
    code = EXIT_OK
    if plan.mode == schedule.FULL:
        code = collect_step(settings, store, log)
    elif plan.mode == schedule.DM_ONLY:
        dm_only = replace(settings, sources=["dm"], max_follows=0)
        code = collect_step(dm_only, store, log)
    collected = code == EXIT_OK
    code = max(code, judge_step(settings, store, log))
    if collected:
        schedule.finish(settings, store, now)
    else:
        log("collection failed; the next daily check tries again")
    set_status(settings, schedule=schedule.plan(settings, store, now).status())
    return code


def run(
    step: str,
    settings: IgDigestSettings | None = None,
    *,
    echo: bool = True,
    scheduled_check: bool = False,
) -> int:
    """Run ``collect``, ``judge`` or ``daily``. Returns a process exit code.

    With *scheduled_check*, ``daily`` follows the automatic schedule and its
    pause rules instead of always collecting.
    """
    settings = settings or load_settings()
    log = Logger(settings, echo=echo)
    try:
        with run_lock(settings):
            store = open_store(settings)
            try:
                if scheduled_check and step == "daily":
                    return scheduled(settings, store, log)
                code = EXIT_OK
                if step in ("collect", "daily"):
                    code = collect(settings, store, log)
                if step in ("judge", "daily"):
                    code = max(code, judge(settings, store, log))
                return code
            finally:
                store.close()
    except Busy as exc:
        log(str(exc))
        return EXIT_BUSY


__all__ = [
    "Busy",
    "EXIT_BUSY",
    "EXIT_FAILED",
    "EXIT_NEEDS_YOU",
    "EXIT_OK",
    "Logger",
    "cleanup",
    "collect",
    "judge",
    "judgeable",
    "learn",
    "open_store",
    "pending_ids",
    "purge_removed",
    "read_status",
    "run",
    "run_lock",
    "scheduled",
    "set_status",
    "translate",
]
