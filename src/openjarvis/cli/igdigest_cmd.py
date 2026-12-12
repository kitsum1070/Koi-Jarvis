"""``jarvis igdigest``: the daily Instagram reel digest and its collection."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click


def _settings():
    from openjarvis.igdigest.settings import load_settings

    return load_settings()


def _store(settings=None):
    from openjarvis.igdigest.pipeline import open_store

    return open_store(settings or _settings())


@click.group("igdigest")
def igdigest() -> None:
    """Instagram reel digest: collect, judge and browse reels worth keeping."""


@igdigest.command()
@click.option(
    "--show", is_flag=True, help="Open a visible window (for security checks)."
)
@click.option(
    "--setup",
    is_flag=True,
    help="Save the collecting account's username and password first.",
)
def login(show: bool, setup: bool) -> None:
    """Sign in to the collecting account, or check the saved session."""
    from openjarvis.igdigest import collector
    from openjarvis.igdigest.pipeline import Logger, set_status

    settings = _settings()
    if setup:
        import getpass

        account = settings.account()
        user = (
            click.prompt(
                "Collecting account username",
                default=account["username"] or "",
                show_default=bool(account["username"]),
            )
            .strip()
            .lstrip("@")
        )
        if not user:
            raise click.ClickException("No username given.")
        pwd = getpass.getpass(
            "Password (hidden; stored in Windows Credential Manager): "
        )
        if pwd:
            collector.store_password(settings, user, pwd)
        if user != account["username"]:
            click.echo(
                "Add this to the [igdigest] section of config.toml: "
                f'username = "{user}"'
            )
            settings.username = user
    log = Logger(settings)
    try:
        collector.login(settings, show, log)
    except collector.Stop as exc:
        log(f"STOP {exc}")
        set_status(settings, login="needs you", message=str(exc))
        sys.exit(3)
    set_status(settings, login="ok", message="")


@igdigest.command()
def collect() -> None:
    """Follow queued creators, collect new reels, download and transcribe them."""
    from openjarvis.igdigest.pipeline import run

    sys.exit(run("collect", _settings()))


@igdigest.command()
def judge() -> None:
    """Judge every pending reel and add the keepers to the collection."""
    from openjarvis.igdigest.pipeline import run

    sys.exit(run("judge", _settings()))


@igdigest.command()
@click.option(
    "--limit", default=200, show_default=True, help="Most reels to translate."
)
def translate(limit: int) -> None:
    """Add Hong Kong Chinese takeaways to reels that only have English ones."""
    from openjarvis.igdigest.judge import make_judge
    from openjarvis.igdigest.pipeline import (
        EXIT_BUSY,
        TRANSLATE_BATCH,
        Busy,
        Logger,
        open_store,
        run_lock,
    )
    from openjarvis.igdigest.pipeline import translate as translate_step

    settings = _settings()
    log = Logger(settings)
    try:
        with run_lock(settings):
            store = open_store(settings)
            try:
                judge_impl = make_judge(settings)
                left = max(0, limit)
                while left > 0:
                    saved = translate_step(
                        settings,
                        store,
                        judge_impl,
                        log,
                        limit=min(TRANSLATE_BATCH, left),
                    )
                    if not saved:
                        break
                    left -= saved
                remaining = len(store.missing_translations(1000))
            finally:
                store.close()
    except Busy as exc:
        log(str(exc))
        sys.exit(EXIT_BUSY)
    log(f"{remaining} reels still without a Chinese takeaway")


@igdigest.command()
@click.option(
    "--scheduled",
    is_flag=True,
    help="Follow the automatic schedule: collect only when due, and only DMs "
    "while paused (no watched reel lately, or too many unwatched).",
)
def daily(scheduled: bool) -> None:
    """Collect, then judge (the scheduled task runs this with --scheduled)."""
    from openjarvis.igdigest.pipeline import run

    sys.exit(run("daily", _settings(), scheduled_check=scheduled))


@igdigest.command()
def status() -> None:
    """Show the last run, pending reels and collection counts."""
    from openjarvis.igdigest.pipeline import read_status
    from openjarvis.igdigest.schedule import plan

    settings = _settings()
    store = _store(settings)
    try:
        out = {
            "run": read_status(settings),
            "schedule": plan(settings, store).status(),
            "collection": store.counts(),
            "last_run": store.get_meta("last_run") or None,
            "judge": settings.judge,
            "data_dir": str(settings.root),
            "profile": str(settings.profile_file),
            "browser_profile": str(settings.browser_dir),
        }
    finally:
        store.close()
    click.echo(json.dumps(out, indent=2, ensure_ascii=False))


@igdigest.command("import")
@click.option(
    "--from",
    "source",
    required=True,
    type=click.Path(exists=True, file_okay=False),
    help="Folder containing reels.json, seen.json and site/thumbs.",
)
def import_cmd(source: str) -> None:
    """Import an existing digest folder (OK becomes Bronze; Trash stays seen only)."""
    from openjarvis.igdigest.importer import import_legacy

    settings = _settings()
    store = _store(settings)
    try:
        report = import_legacy(Path(source), settings, store)
    finally:
        store.close()
    click.echo(report.summary())
    for err in report.errors:
        click.echo(f"warning: {err}", err=True)


@igdigest.command("list")
@click.option("--verdict", default="", help="Comma-separated, e.g. gold,silver.")
@click.option("--unwatched", is_flag=True, help="Only reels not yet watched.")
@click.option("--search", "query", default="", help="Words to search for.")
@click.option(
    "--removed", is_flag=True, help="Show removed reels that can still be restored."
)
@click.option("-n", "--limit", default=50, show_default=True)
@click.option("--json", "as_json", is_flag=True, help="Print JSON.")
def list_cmd(
    verdict: str, unwatched: bool, query: str, removed: bool, limit: int, as_json: bool
) -> None:
    """List reels in the collection, best first."""
    from openjarvis.igdigest.service import parse_verdicts, summarise

    store = _store()
    try:
        reels = store.list(
            verdicts=parse_verdicts(verdict),
            unwatched=unwatched,
            query=query,
            removed=removed,
            limit=limit,
        )
    finally:
        store.close()
    if as_json:
        click.echo(json.dumps(reels, indent=2, ensure_ascii=False))
        return
    if not reels:
        click.echo("No reels match.")
        return
    for r in reels:
        click.echo(summarise(r))


@igdigest.command()
@click.argument("target", nargs=-1, required=True)
def remove(target: tuple[str, ...]) -> None:
    """Remove a reel by id, link or description (restore with 'restore')."""
    from openjarvis.igdigest.service import remove as do_remove

    store = _store()
    try:
        res = do_remove(store, " ".join(target))
        days = store.undo_days
    finally:
        store.close()
    if res["removed"]:
        r = res["removed"]
        click.echo(f"Removed {r['id']}: {r['title']}")
        click.echo(
            f"Restore within {days} days with: jarvis igdigest restore {r['id']}"
        )
        return
    if not res["matches"]:
        raise click.ClickException("No reel matches that.")
    click.echo("Several reels match; run again with one of these ids:")
    for r in res["matches"]:
        click.echo(f"  {r['id']}  {r['verdict']}: {r['title']}")
    sys.exit(1)


@igdigest.command()
@click.argument("target", nargs=-1)
def restore(target: tuple[str, ...]) -> None:
    """Undo a removal (the most recent one when no id is given)."""
    from openjarvis.igdigest.service import undo

    store = _store()
    try:
        res = undo(store, " ".join(target))
    finally:
        store.close()
    if res["restored"]:
        click.echo(f"Restored {res['restored']['id']}: {res['restored']['title']}")
        return
    if len(res["matches"]) > 1:
        click.echo("Several removed reels match:")
        for r in res["matches"]:
            click.echo(f"  {r['id']}  {r['title']}")
        sys.exit(1)
    raise click.ClickException("Nothing to restore (the undo window may have ended).")


@igdigest.command()
@click.argument("url")
def probe(url: str) -> None:
    """Save a screenshot and the HTML of an Instagram page, for fixing selectors."""
    from openjarvis.igdigest import collector
    from openjarvis.igdigest.pipeline import Logger

    settings = _settings()
    res = collector.probe(settings, url, settings.logs_dir, Logger(settings))
    click.echo(json.dumps(res, indent=2, ensure_ascii=False))


__all__ = ["igdigest"]
