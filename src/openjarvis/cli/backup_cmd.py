"""``jarvis backup``: make, list, check, restore and delete backups."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

import click

from openjarvis.backup import restore as restoring
from openjarvis.backup import service, store
from openjarvis.backup.contents import PARTS
from openjarvis.backup.errors import BackupError

_KINDS = {
    store.DAILY: "daily",
    store.MANUAL: "made by hand",
    store.BEFORE_RESTORE: "before a restore",
}


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except (click.ClickException, click.Abort):
        raise
    except BackupError as exc:
        raise click.ClickException(str(exc)) from None
    except (OSError, sqlite3.Error) as exc:
        raise click.ClickException(store.explain(exc)) from exc


def _when(backup: store.Backup) -> str:
    made = datetime.fromtimestamp(backup.created_at)
    return f"{made.day} {made:%B %Y, %H:%M}"


def _names(parts: list[str]) -> str:
    return ", ".join(PARTS[part] for part in parts)


def _size(size: int) -> str:
    return f"{size / 2**20:.1f} MB"


@click.group()
def backup() -> None:
    """Back up Jarvis's data on this computer, and put it back.

    Backups cover reminders, lists, the dashboard's chats, memories, agents and
    schedules, IG Digest, settings and skills. Koi's own settings, saved sign-ins
    and keys are not in them.
    """


@backup.command()
def now() -> None:
    """Make a backup now. Jarvis can stay open."""
    with _plain_errors():
        made = store.create(store.MANUAL)
    click.echo(f"Backup {made.id} made ({_size(made.size)}).")
    click.echo(f"It is in {made.folder}.")


@backup.command(name="list")
def list_backups() -> None:
    """List the backups, newest first."""
    found = store.list_backups()
    if not found:
        click.echo("There are no backups yet. Make one with: jarvis backup now")
    for item in found:
        click.echo(
            f"{item.id}  {_size(item.size):>9}  {_KINDS.get(item.kind, item.kind)}"
        )
        if item.damaged:
            click.echo(f"    Without {', '.join(item.damaged)}, which was damaged.")
    if not service.automatic():
        click.echo("Daily backups are off ([backup] automatic in config.toml).")
    problem = service.last_problem()
    if problem:
        click.echo(f"The last daily backup failed: {problem['message']}")


@backup.command()
@click.argument("backup_id")
def check(backup_id: str) -> None:
    """Check that every file of a backup can be read."""
    with _plain_errors():
        store.check(store.get(backup_id))
    click.echo("This backup is whole.")


@backup.command()
@click.argument("backup_id")
@click.option(
    "--only",
    help=f"Parts to restore, separated by commas: {', '.join(PARTS)}.",
)
@click.option("--yes", "-y", is_flag=True, help="Do not ask first.")
def restore(backup_id: str, only: str | None, yes: bool) -> None:
    """Put the data back as it was. Stop Jarvis first.

    What is there now is backed up first, so a restore can be undone.
    """
    with _plain_errors():
        chosen = store.get(backup_id)
        parts = [p.strip() for p in only.split(",") if p.strip()] if only else None
        parts = chosen.parts if parts is None else parts
        restoring.check(chosen, parts)
        restoring.check_servers_stopped()
        click.echo(f"Backup of {_when(chosen)}: {_names(parts)}.")
        click.echo(
            "These go back to how they were then. Anything added or changed since"
            " is taken out, and is kept in a backup made first. Sign-ins and keys"
            " stay as they are."
        )
        if "chats" in parts:
            click.echo(
                "Chats are different: those you deleted since come back, and newer"
                " ones stay."
            )
        if not yes:
            click.confirm("Restore this backup?", abort=True)
        done = restoring.restore_now(chosen.id, parts)
    click.echo(f"Restored. To undo it: jarvis backup restore {done.safety_id}")
    if done.keys_missing:
        click.echo(f"Enter these keys again: {', '.join(done.keys_missing)}")
    if done.kept_files:
        click.echo(
            "Damaged files were kept under new names, next to the restored ones: "
            + ", ".join(done.kept_files)
        )


@backup.command()
@click.argument("backup_id")
@click.option("--yes", "-y", is_flag=True, help="Do not ask first.")
def delete(backup_id: str, yes: bool) -> None:
    """Delete a backup for good."""
    with _plain_errors():
        chosen = store.get(backup_id)
        if not yes:
            click.confirm(f"Delete the backup of {_when(chosen)} for good?", abort=True)
        service.delete(chosen.id)
    click.echo("Backup deleted.")


__all__ = ["backup"]
