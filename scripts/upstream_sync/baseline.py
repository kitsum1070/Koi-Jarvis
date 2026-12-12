"""Find the upstream commit that the local copy was originally taken from."""

from __future__ import annotations

import re
from typing import Any

from upstream_sync.config import now_iso
from upstream_sync.gitutil import Git

_SHORTSTAT_RE = re.compile(r"(\d+) (file|insertion|deletion)")


def _shortstat(git: Git, a: str, b: str) -> tuple[int, int]:
    """Return (changed lines, changed files) between two tree-ish objects."""
    text = git.out("diff", "--shortstat", "--no-renames", a, b)
    files = lines = 0
    for number, kind in _SHORTSTAT_RE.findall(text):
        if kind == "file":
            files = int(number)
        else:
            lines += int(number)
    return lines, files


def detect_baseline(
    git: Git, upstream_ref: str, window_days: int, max_commits: int
) -> dict[str, Any]:
    """Pick the upstream commit closest to the local root commit.

    An exact tree match wins. Otherwise upstream commits dated within
    ``window_days`` before the local root commit (plus two days of clock
    skew after it) are compared, nearest in time first, up to
    ``max_commits`` of them, and the one with the smallest diff is chosen.
    """
    root = git.root_commit()
    tree = git.tree_of(root)
    root_time = int(git.out("log", "-1", "--format=%ct", root))

    history: list[tuple[str, str, int]] = []
    for line in git.lines("log", "--format=%H %T %ct", upstream_ref):
        sha, commit_tree, stamp = line.split()
        if commit_tree == tree:
            return {
                "sha": sha,
                "method": "exact tree match",
                "detail": f"Upstream {sha[:10]} has exactly the same files as "
                f"local commit {root[:10]}.",
                "local_root": root,
                "chosen_at": now_iso(),
            }
        history.append((sha, commit_tree, int(stamp)))

    if not history:
        raise RuntimeError(f"No upstream history found at {upstream_ref}")

    latest_allowed = root_time + 2 * 86400
    earliest_allowed = root_time - window_days * 86400
    before = [h for h in history if h[2] <= latest_allowed]
    in_window = [h for h in before if h[2] >= earliest_allowed]
    pool = in_window or before or history
    pool.sort(key=lambda h: abs(root_time - h[2]))
    pool = pool[:max_commits]

    best: tuple[tuple[int, int, int], str] | None = None
    for sha, commit_tree, stamp in pool:
        lines, files = _shortstat(git, commit_tree, tree)
        key = (lines, files, -stamp)
        if best is None or key < best[0]:
            best = (key, sha)
    assert best is not None
    (lines, files, _), sha = best
    scope = (
        f"{len(pool)} upstream commits within {window_days} days before the local "
        "root commit"
        if in_window
        else f"{len(pool)} upstream commits nearest in time (none within "
        f"{window_days} days)"
    )
    return {
        "sha": sha,
        "method": "closest tree",
        "detail": f"No exact match. Compared {scope}; {sha[:10]} differs from "
        f"local commit {root[:10]} by {lines} lines in {files} files.",
        "local_root": root,
        "diff_lines": lines,
        "diff_files": files,
        "chosen_at": now_iso(),
    }
