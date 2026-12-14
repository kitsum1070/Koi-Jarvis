"""Whether a built web app or buddy is older than the source it was built from."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


def newest_source_mtime(source_dir: Path, extra: Iterable[Path] = ()) -> float:
    """Latest modification time of the files under ``source_dir`` and ``extra``.

    Test files are left out: editing one does not change the build.
    """
    newest = 0.0
    for path in [*source_dir.rglob("*"), *extra]:
        if ".test." in path.name or not path.is_file():
            continue
        newest = max(newest, path.stat().st_mtime)
    return newest


def build_is_stale(
    outputs: Iterable[Path], source_dir: Path, extra: Iterable[Path] = ()
) -> bool:
    """True when any source file changed after the oldest build output.

    A missing output or source folder counts as not stale; callers check for a
    build first and handle "never built" themselves.
    """
    try:
        oldest_output = min(path.stat().st_mtime for path in outputs)
    except (OSError, ValueError):
        return False
    if not source_dir.is_dir():
        return False
    return newest_source_mtime(source_dir, extra) > oldest_output


__all__ = ["build_is_stale", "newest_source_mtime"]
