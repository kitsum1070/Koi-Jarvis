"""Configuration, persistent state and the run lock for the upstream sync job."""

from __future__ import annotations

import copy
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

UPSTREAM_URL = "https://github.com/open-jarvis/OpenJarvis.git"

SYSTEM_PROMPT = (
    "You review commits from a public open source project for the owner of a "
    "private copy. You only read the text you are given. Reply with one JSON "
    "object and nothing else."
)

DEFAULT_PROFILE = (
    "OpenJarvis, a local-first personal assistant. This private copy is used "
    "by one person on Windows 11 who also uses a Samsung Android phone. "
    "Prefer: security fixes, bug fixes, Windows or cross-platform fixes, "
    "features that help a single local user, performance fixes. Usually skip: "
    "macOS, iOS or Linux-only changes, cloud hosting and deployment, CI and "
    "release chores, telemetry or analytics, large refactors that are likely "
    "to conflict with the local changes."
)

DEFAULT_CONFIG: dict[str, Any] = {
    "upstream_url": UPSTREAM_URL,
    "upstream_branch": "main",
    "local_branch": "main",
    "upstream_ref": "refs/upstream-sync/main",
    "fetch_timeout_seconds": 900,
    # Triage model. The command is run with the prompt on standard input.
    "model_command": ["claude"],
    "model": "haiku",
    "model_args": [
        "-p",
        "--model",
        "{model}",
        "--output-format",
        "json",
        "--tools",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--disable-slash-commands",
        "--permission-prompts",
        "none",
        "--system-prompt",
        "{system_prompt}",
    ],
    "max_budget_usd_per_call": None,
    "model_timeout_seconds": 300,
    "profile": DEFAULT_PROFILE,
    # Token limits (characters, roughly four per token).
    "batch_size": 6,
    "max_message_chars": 1200,
    "max_stat_lines": 30,
    "max_diff_chars_per_commit": 3000,
    "max_prompt_chars": 24000,
    "max_local_files_listed": 120,
    "max_candidates_per_run": 40,
    # Paths ignored by the pre-filter. A pattern ending in "/" is a folder
    # prefix; other patterns use shell wildcards against the full path, or
    # against the file name when the pattern has no "/".
    "irrelevant_paths": [
        ".github/",
        "deploy/launchd/",
        "deploy/systemd/",
        "docs/deployment/launchd.md",
        "docs/deployment/systemd.md",
        "docs/getting-started/macos.md",
        "docs/user-guide/mining-apple-silicon.md",
        # The Tauri desktop app and its release tooling are not part of this
        # copy, so upstream changes to them have nothing to apply to.
        "frontend/src-tauri/",
        "desktop/",
        "docs/desktop-auto-update.md",
        "docs/downloads.md",
        "scripts/bump-desktop-version.sh",
        "docs/development/release-checklist.md",
        "deploy/posthog/",
        # The savings leaderboard and its giveaway are upstream's.
        "docs/leaderboard.md",
        "docs/javascripts/leaderboard*",
        "docs/showcase/cost-savings.md",
        "docs/assets/showcase/cost-savings.png",
        "tests/deployment/test_docs_leaderboard.py",
        "frontend/src/components/OptInModal*",
        "frontend/src/lib/analytics*",
        "frontend/src/lib/supabase.ts",
        "*apple-darwin*",
        "*-mac.toml",
        "src/openjarvis/connectors/apple_*",
        "src/openjarvis/engine/apple_fm*",
        "src/openjarvis/engine/_apple_fm_support.py",
        "src/openjarvis/mining/apple_*",
        "src/openjarvis/telemetry/energy_apple.py",
        "tests/connectors/test_apple_*",
    ],
    # Files this copy writes itself (exact paths). Upstream changes to them
    # are left out when a commit is applied, as are upstream changes to
    # irrelevant paths that do not exist here.
    "keep_local": [
        "README.md",
        "CHANGELOG.md",
        "NOTICE",
        "docs/index.md",
        "mkdocs.yml",
    ],
    # Files a pure release version bump touches.
    "version_files": [
        "pyproject.toml",
        "CHANGELOG.md",
        "package.json",
        "package-lock.json",
        "Cargo.toml",
        "Cargo.lock",
        "tauri.conf.json",
        "uv.lock",
        "src/openjarvis/__init__.py",
        "src/openjarvis/_version.py",
    ],
    "version_bump_pattern": (
        r"^(release|chore\(release\)|chore: release|bump version|"
        r"chore: bump version|v?\d+\.\d+\.\d+$)"
    ),
    "security_pattern": (
        r"(security|\bcve-\d|vulnerab|advisor(y|ies)|\bghsa-|\bxss\b|\bcsrf\b|"
        r"\bssrf\b|\brce\b|injection|traversal|exploit)"
    ),
    # Kept in --stat but left out of the diff text sent for triage.
    "diff_exclude": [
        "uv.lock",
        "**/uv.lock",
        "**/package-lock.json",
        "**/Cargo.lock",
        "**/pnpm-lock.yaml",
        "**/*.min.js",
        "**/*.svg",
    ],
    "baseline_window_days": 60,
    "baseline_max_commits": 300,
    "verify": {
        "enabled": True,
        "timeout_seconds": 900,
        "max_test_files": 25,
        "retry_individually": True,
        "max_individual_retries": 25,
        "steps": [
            {
                "name": "ruff",
                "argv": [
                    "{python}",
                    "-m",
                    "ruff",
                    "check",
                    "--output-format=concise",
                    "{python_files}",
                ],
                "fallback_argv": [
                    "ruff",
                    "check",
                    "--output-format=concise",
                    "{python_files}",
                ],
                "needs": "python_files",
            },
            {
                "name": "pytest",
                "argv": [
                    "{python}",
                    "-m",
                    "pytest",
                    "-q",
                    "-rfE",
                    "--maxfail=50",
                    "-p",
                    "no:cacheprovider",
                    "{test_files}",
                ],
                "needs": "test_files",
            },
        ],
    },
    "lock_stale_hours": 6,
}

STATE_VERSION = 1


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def default_state_dir() -> Path:
    override = os.environ.get("OPENJARVIS_UPSTREAM_SYNC_HOME")
    if override:
        return Path(override)
    return Path.home() / ".openjarvis" / "upstream-sync"


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(state_dir: Path, config_path: Path | None = None) -> dict[str, Any]:
    """Return defaults merged with the user's config file, if there is one.

    The defaults are also written to ``config.defaults.json`` on every run, as
    a reference to copy keys from. Only keys present in ``config.json``
    override them, so later changes to the defaults still take effect.
    """
    if config_path is None:
        write_json(state_dir / "config.defaults.json", DEFAULT_CONFIG)
    path = config_path or state_dir / "config.json"
    if path.exists():
        with path.open(encoding="utf-8") as fh:
            user = json.load(fh)
        if not isinstance(user, dict):
            raise ValueError(f"{path} must contain a JSON object")
        return _merge(DEFAULT_CONFIG, user)
    return copy.deepcopy(DEFAULT_CONFIG)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=2, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def empty_state() -> dict[str, Any]:
    return {
        "version": STATE_VERSION,
        "repo": None,
        "upstream_url": None,
        "baseline": None,
        "last_reviewed": None,
        "decided": {},
        "pending": {},
        "last_run": None,
    }


def load_state(state_dir: Path) -> dict[str, Any]:
    path = state_dir / "state.json"
    if not path.exists():
        return empty_state()
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    state = empty_state()
    state.update(data)
    return state


def save_state(state_dir: Path, state: dict[str, Any]) -> None:
    write_json(state_dir / "state.json", state)


class LockError(RuntimeError):
    pass


class RunLock:
    """Exclusive lock file so two sync runs never overlap."""

    def __init__(self, state_dir: Path, stale_hours: float = 6) -> None:
        self.path = state_dir / "sync.lock"
        self.stale_seconds = stale_hours * 3600
        self._held = False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                age = time.time() - self.path.stat().st_mtime
                if age > self.stale_seconds:
                    self.path.unlink(missing_ok=True)
                    continue
                detail = self.path.read_text(encoding="utf-8", errors="replace")
                raise LockError(
                    f"Another sync appears to be running (lock file {self.path}, "
                    f"{detail.strip() or 'no details'}). If no sync is running, "
                    "delete the lock file and try again."
                ) from None
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(f"pid {os.getpid()} since {now_iso()}\n")
            self._held = True
            return
        raise LockError(f"Could not create lock file {self.path}")

    def release(self) -> None:
        if self._held:
            self.path.unlink(missing_ok=True)
            self._held = False

    def __enter__(self) -> "RunLock":
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()
