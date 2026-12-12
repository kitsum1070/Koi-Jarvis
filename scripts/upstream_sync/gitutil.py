"""Git command line helpers used by the upstream sync job.

Only read operations, a fetch by URL into a dedicated ref, cherry-picks and a
guarded reset are performed. Nothing here edits the repository config, the
remotes, hooks or ignore files, and nothing is ever pushed.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TRAILER_RE = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")


def run_process(
    argv: Sequence[str],
    *,
    cwd: Path | str | None = None,
    input_text: str | None = None,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command and capture text output without opening a console window."""
    return subprocess.run(
        list(argv),
        cwd=cwd,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        creationflags=NO_WINDOW,
    )


class GitError(RuntimeError):
    def __init__(self, args: Sequence[str], result: subprocess.CompletedProcess[str]):
        self.result = result
        detail = (result.stderr or result.stdout or "").strip()
        super().__init__(f"git {' '.join(args)} failed ({result.returncode}): {detail}")


@dataclass
class CommitInfo:
    sha: str
    parents: list[str]
    subject: str
    body: str
    author: str
    date: str
    files: list[str] = field(default_factory=list)

    @property
    def short(self) -> str:
        return self.sha[:10]

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1

    @property
    def message(self) -> str:
        return (self.subject + "\n\n" + self.body).strip()


@dataclass
class PickResult:
    status: str  # applied, empty, conflict
    new_head: str | None = None
    files: list[str] = field(default_factory=list)
    detail: str = ""


class Git:
    def __init__(self, repo: Path, executable: str = "git") -> None:
        self.repo = Path(repo)
        self.executable = executable
        self.env = dict(os.environ)
        self.env.update(
            {
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_EDITOR": ":",
                "GIT_MERGE_AUTOEDIT": "no",
                "LC_ALL": "C",
                "LANG": "C",
            }
        )

    # Basic runners -----------------------------------------------------

    def run(
        self, *args: str, check: bool = True, timeout: float = 300
    ) -> subprocess.CompletedProcess[str]:
        argv = [self.executable, "-c", "core.quotepath=off", *args]
        result = run_process(argv, cwd=self.repo, timeout=timeout, env=self.env)
        if check and result.returncode != 0:
            raise GitError(args, result)
        return result

    def out(self, *args: str, timeout: float = 300) -> str:
        return self.run(*args, timeout=timeout).stdout.strip()

    def lines(self, *args: str) -> list[str]:
        return [line for line in self.out(*args).splitlines() if line.strip()]

    # Repository status -------------------------------------------------

    def git_path(self, name: str) -> Path:
        path = Path(self.out("rev-parse", "--git-path", name))
        return path if path.is_absolute() else self.repo / path

    def current_branch(self) -> str | None:
        result = self.run("symbolic-ref", "--short", "-q", "HEAD", check=False)
        name = result.stdout.strip()
        return name or None

    def head(self) -> str:
        return self.out("rev-parse", "HEAD")

    def tracked_changes(self) -> list[str]:
        """Return porcelain lines for staged or unstaged changes to tracked files."""
        return self.lines("status", "--porcelain=v1", "--untracked-files=no")

    def operation_in_progress(self) -> str | None:
        markers = {
            "MERGE_HEAD": "a merge",
            "CHERRY_PICK_HEAD": "a cherry-pick",
            "REVERT_HEAD": "a revert",
            "rebase-merge": "a rebase",
            "rebase-apply": "a rebase or am",
            "BISECT_LOG": "a bisect",
            "index.lock": "another git command (index.lock exists)",
        }
        for name, label in markers.items():
            path = self.git_path(name)
            if name == "index.lock":
                # Editors briefly hold this lock while refreshing their status.
                for _ in range(5):
                    if not path.exists():
                        break
                    time.sleep(1)
            if path.exists():
                return label
        return None

    # Upstream ------------------------------------------------------------

    def fetch(self, url: str, branch: str, ref: str, timeout: float = 900) -> None:
        refspec = f"+refs/heads/{branch}:{ref}"
        self.run(
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--no-write-fetch-head",
            url,
            refspec,
            timeout=timeout,
        )

    def resolve(self, rev: str) -> str | None:
        result = self.run(
            "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", check=False
        )
        sha = result.stdout.strip()
        return sha if result.returncode == 0 and sha else None

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        result = self.run(
            "merge-base", "--is-ancestor", ancestor, descendant, check=False
        )
        return result.returncode == 0

    def first_parent_range(self, base: str | None, tip: str) -> list[str]:
        rng = [f"{base}..{tip}"] if base else [tip]
        return self.lines("rev-list", "--first-parent", "--reverse", *rng)

    def commit_info(self, sha: str) -> CommitInfo:
        sep = "\x1f"
        raw = self.out(
            "show", "-s", f"--format=%H{sep}%P{sep}%an{sep}%cI{sep}%s{sep}%b", sha
        )
        parts = raw.split(sep, 5)
        while len(parts) < 6:
            parts.append("")
        full, parents, author, date, subject, body = parts
        info = CommitInfo(
            sha=full,
            parents=parents.split(),
            subject=subject.strip(),
            body=body.strip(),
            author=author,
            date=date,
        )
        info.files = self.changed_files(info)
        return info

    def changed_files(self, info: CommitInfo) -> list[str]:
        if not info.parents:
            return self.lines("ls-tree", "-r", "--name-only", info.sha)
        return self.lines(
            "diff", "--name-only", "--no-renames", info.parents[0], info.sha
        )

    def diff_stat(self, info: CommitInfo, max_lines: int) -> str:
        if not info.parents:
            return ""
        text = self.out("diff", "--stat=100", "--no-color", info.parents[0], info.sha)
        lines = text.splitlines()
        if len(lines) > max_lines:
            lines = (
                lines[: max_lines - 1]
                + [f"... ({len(lines) - max_lines + 1} more)"]
                + lines[-1:]
            )
        return "\n".join(lines)

    def diff_text(
        self, info: CommitInfo, max_chars: int, exclude: Sequence[str]
    ) -> str:
        if not info.parents:
            return ""
        pathspecs = [f":(exclude,glob){pattern}" for pattern in exclude]
        args = ["diff", "--no-color", "--no-ext-diff", "-U2", info.parents[0], info.sha]
        if pathspecs:
            args += ["--", *pathspecs]
        text = self.run(*args).stdout
        if len(text) > max_chars:
            text = (
                text[:max_chars]
                + f"\n... (diff truncated, {len(text) - max_chars} more characters)"
            )
        return text

    # Local history ------------------------------------------------------

    def root_commit(self) -> str:
        roots = self.lines("rev-list", "--max-parents=0", "HEAD")
        if len(roots) == 1:
            return roots[0]
        dated = [(int(self.out("log", "-1", "--format=%ct", r)), r) for r in roots]
        return min(dated)[1]

    def tree_of(self, rev: str) -> str:
        return self.out("rev-parse", f"{rev}^{{tree}}")

    def picked_upstream_shas(self) -> set[str]:
        """Upstream commits already present locally, found via cherry-pick trailers."""
        text = self.run("log", "--format=%B", "HEAD").stdout
        return set(TRAILER_RE.findall(text))

    def changed_between(self, a: str, b: str) -> set[str]:
        return set(self.lines("diff", "--name-only", "--no-renames", a, b))

    # Writes (only used outside dry runs) --------------------------------

    def cherry_pick(self, info: CommitInfo) -> PickResult:
        before = self.head()
        args = ["cherry-pick", "-x"]
        if info.is_merge:
            args += ["-m", "1"]
        args.append(info.sha)
        result = self.run(*args, check=False, timeout=600)
        if result.returncode == 0:
            return PickResult("applied", new_head=self.head())
        unmerged = self.lines("diff", "--name-only", "--diff-filter=U")
        in_progress = self.git_path("CHERRY_PICK_HEAD").exists()
        nothing_staged = (
            self.run("diff", "--cached", "--quiet", check=False).returncode == 0
        )
        if in_progress:
            self.run("cherry-pick", "--abort", check=False)
        detail = (result.stderr or result.stdout or "").strip()
        if in_progress and not unmerged and nothing_staged:
            return PickResult("empty", detail=detail)
        if self.head() != before:
            # Should not happen after --abort, but never leave a half state silent.
            detail += "\nHEAD moved during a failed cherry-pick."
        return PickResult("conflict", files=unmerged, detail=detail[-2000:])

    def reset_hard(self, sha: str) -> None:
        self.run("reset", "--hard", "--quiet", sha)
