"""`jarvis self-update`: bring a Git checkout up to date.

Recovers release-tag history, fast-forwards, and rebuilds the package in the
running environment. The inexact sync preserves packages previously installed
through extras and dependency groups. Copies installed any other way are not
updated (see ``_install_detect.py``).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import click

import openjarvis
from openjarvis.cli._install_detect import detect_install

_REPOSITORY = "https://github.com/kitsum1070/Koi-Jarvis"
_SETUP = Path("scripts", "setup.ps1")


def _update_git_checkout(repo_root: Path) -> int:
    """Repair version history and update without discarding local work."""
    shallow = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if shallow.returncode:
        click.echo(shallow.stderr, err=True)
        return shallow.returncode
    if shallow.stdout.strip() not in {"true", "false"}:
        click.echo("Could not determine whether the checkout is shallow.", err=True)
        return 1

    # Fetching tags alone cannot make tags beyond a shallow boundary reachable.
    fetch = ["git", "fetch", "--tags"]
    if shallow.stdout.strip() == "true":
        fetch.append("--unshallow")
        click.echo("Restoring Git history for release version detection...")
    for command in (fetch, ["git", "pull", "--ff-only"]):
        result = subprocess.run(command, cwd=repo_root)
        if result.returncode:
            return result.returncode

    # Version metadata is baked at install time, so an up-to-date checkout also
    # needs a rebuild after history repair. The Unix installer keeps its venv
    # beside src/, not inside it: target the running venv, never a new src/.venv.
    click.echo("Rebuilding Koi-Jarvis in the running Python environment...")
    if sys.prefix != sys.base_prefix:
        result = subprocess.run(
            [
                "uv",
                "sync",
                "--python",
                sys.executable,
                "--inexact",
                "--reinstall-package",
                "openjarvis",
            ],
            cwd=repo_root,
            env={**os.environ, "UV_PROJECT_ENVIRONMENT": sys.prefix},
        )
    else:
        # Editable installs in a non-venv interpreter have no uv project
        # environment to sync. Reinstall into that same interpreter instead.
        result = subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                sys.executable,
                "--reinstall-package",
                "openjarvis",
                "-e",
                ".",
            ],
            cwd=repo_root,
        )
    return result.returncode


def _setup_hint(repo_root: Path) -> str:
    """How to rebuild what is not Python: the dashboard's packages and Koi."""
    if sys.platform != "win32" or not (repo_root / _SETUP).is_file():
        return ""
    return (
        "To update the dashboard's packages and Koi as well, quit Jarvis, open "
        f"PowerShell in {repo_root} and run:\n"
        f"  powershell -ExecutionPolicy Bypass -File .\\{_SETUP}"
    )


@click.command(
    "self-update",
    help=(
        "Update Koi-Jarvis from the Git repository it was cloned from. "
        "Use --check to see what would be done without doing it."
    ),
)
@click.option(
    "--check",
    is_flag=True,
    help="Show what would be done, without doing it.",
)
@click.option(
    "--yes",
    "-y",
    is_flag=True,
    help="Skip the interactive confirmation prompt.",
)
def self_update(check: bool, yes: bool) -> None:
    info = detect_install()

    click.echo(f"Current Koi-Jarvis version: v{openjarvis.__version__}")
    if info.repo_root is None:
        raise click.ClickException(
            "This copy was not installed from a Git checkout, so it cannot "
            f"update itself. Clone {_REPOSITORY} and follow its README."
        )
    click.echo(f"Repository: {info.repo_root}")
    click.echo(
        "Upgrade plan: restore release-tag history, git pull --ff-only, "
        "then rebuild Koi-Jarvis while preserving installed extras."
    )

    if check:
        return

    if not yes:
        if not click.confirm("\nUpdate now?", default=True):
            click.echo("Aborted.")
            sys.exit(1)

    click.echo("\nUpdating the source checkout...\n")
    try:
        returncode = _update_git_checkout(info.repo_root)
    except OSError as exc:
        raise click.ClickException(f"Could not run the upgrade: {exc}") from exc

    if returncode != 0:
        click.echo(
            f"\nThe update stopped with exit code {returncode}. "
            "The output above says why.",
            err=True,
        )
        sys.exit(returncode)

    click.echo("\nUpgrade complete. Re-run `jarvis --version` to confirm.")
    if hint := _setup_hint(info.repo_root):
        click.echo(hint)
