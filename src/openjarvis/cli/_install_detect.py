"""Detect how OpenJarvis was installed so we can show the right upgrade
command (and run the right upgrade command for ``jarvis self-update``).

Only an editable Git checkout (``uv sync`` / ``pip install -e .`` from a cloned
repo) can update itself: the package's ``__file__`` is inside a working tree
with ``.git`` at the repo root. ``jarvis self-update`` repairs shallow Git
history, fast-forwards the checkout, and rebuilds package metadata in the
running environment without removing extras.

Other copies (``pip install``, ``uv tool install``) have no upgrade command. The
PyPI package named ``openjarvis`` is the framework this project is built on, so
upgrading from there would replace this project with it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class InstallInfo:
    """How OpenJarvis was installed."""

    kind: str  # "pypi" | "uv-tool" | "editable-git" | "unknown"
    upgrade_command: str = ""  # empty when this copy cannot update itself
    repo_root: Optional[Path] = None  # only set for editable-git


def detect_install() -> InstallInfo:
    """Return an :class:`InstallInfo` for the running interpreter.

    Cheap: just walks the parent directories of ``openjarvis.__file__``
    once and checks for marker directories. No subprocess calls.
    """
    try:
        import openjarvis

        pkg_file = Path(openjarvis.__file__).resolve()
    except Exception:
        return InstallInfo(kind="unknown")

    parts = [p.lower() for p in pkg_file.parts]

    if "uv" in parts and "tools" in parts:
        return InstallInfo(kind="uv-tool")

    # Editable install: a ``.git`` dir within a few parents of the
    # package source. Walk up at most ~8 levels — enough for typical
    # ``<repo>/src/openjarvis/__init__.py`` layouts plus headroom, but
    # not so deep we wander into home or root.
    candidate = pkg_file.parent
    for _ in range(8):
        if (candidate / ".git").exists() and (candidate / "pyproject.toml").exists():
            return InstallInfo(
                kind="editable-git",
                upgrade_command="jarvis self-update",
                repo_root=candidate,
            )
        if candidate.parent == candidate:
            break
        candidate = candidate.parent

    if "site-packages" in parts:
        return InstallInfo(kind="pypi")

    return InstallInfo(kind="unknown")
