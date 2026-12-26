"""Offer an update when this checkout's remote branch has newer commits.

The PyPI package named ``openjarvis`` is the framework this project is built
on, not this project, so its version says nothing about this copy.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)

_CACHE_PATH = get_config_dir() / "version-check.json"
_CACHE_TTL = 86400  # 24 hours
_REMOTE_TIMEOUT = 15


def _config_path() -> Path:
    """Resolve the config path, honoring ``OPENJARVIS_CONFIG`` like core.config."""
    override = os.environ.get("OPENJARVIS_CONFIG")
    if override:
        return Path(override).expanduser()
    return get_config_dir() / "config.toml"


# Commands that surface the "new version available" nudge. We deliberately
# cast a wide net for interactive commands (anything a human runs at a
# terminal and would benefit from knowing about an update), and skip
# automation-facing ones (``_bootstrap``, ``daemon``, ``host``) so we
# don't add noise to background processes or CI.
_CHECK_COMMANDS = {
    "ask",
    "chat",
    "serve",
    "doctor",
    "init",
    "quickstart",
    "model",
    "agents",
    "skill",
    "memory",
    "bench",
    "telemetry",
    "config",
    "eval",
    "optimize",
}

# Environment opt-outs (any truthy value disables the check):
# - ``OPENJARVIS_NO_UPDATE_CHECK=1`` — project-specific
# - ``CI=true`` — set by every major CI provider, suppresses by default
_OPT_OUT_ENV_VARS = ("OPENJARVIS_NO_UPDATE_CHECK",)


def _check_disabled() -> bool:
    """Return True when the user has opted out of update checks."""
    for name in _OPT_OUT_ENV_VARS:
        raw = os.environ.get(name, "")
        if raw and raw.strip().lower() not in ("", "0", "false", "no", "off"):
            return True
    # CI defaults to skipping. Users in CI can override with
    # ``OPENJARVIS_NO_UPDATE_CHECK=0`` if they want the nudge anyway.
    if os.environ.get("CI", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return _config_disabled()


def _config_disabled() -> bool:
    """Return True if config.toml has ``[updates] auto_update = false``.

    On a malformed config we conservatively return ``True`` — if the user
    tried to express an opt-out and the file has a typo, we should not
    silently flip back to auto-checking against their intent.
    """
    path = _config_path()
    if not path.exists():
        return False
    try:
        import tomllib
    except ImportError:  # Python 3.10
        try:
            import tomli as tomllib  # type: ignore[no-redef]
        except ImportError:
            logger.debug("tomli not available, skipping config opt-out check")
            return False
    try:
        with open(path, "rb") as f:
            config = tomllib.load(f)
    except OSError as exc:
        logger.debug("config read failed: %s", exc)
        return False
    except tomllib.TOMLDecodeError as exc:
        logger.debug("config malformed at %s: %s — treating as opt-out", path, exc)
        return True
    return not config.get("updates", {}).get("auto_update", True)


def check_for_updates(command_name: str) -> None:
    """Print a message if an update is available. Best-effort, never raises.

    Honors ``OPENJARVIS_NO_UPDATE_CHECK=1`` and ``CI=true`` — any
    truthy value (``1``, ``true``, ``yes``, ``on``) disables both the
    look at the remote and the banner. See ``_check_disabled`` for the full list.
    """
    if command_name not in _CHECK_COMMANDS:
        return
    if _check_disabled():
        return
    try:
        _do_check()
    except Exception:
        pass


def _do_check() -> None:
    from openjarvis.cli._install_detect import detect_install

    info = detect_install()
    if info.repo_root is None or not _update_waiting(info.repo_root):
        return
    sys.stderr.write(
        f"\033[33mAn update to Koi-Jarvis is available.\n"
        f"Update: {info.upgrade_command}\033[0m\n\n"
    )


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in *repo* without letting it ask for a password."""
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=_REMOTE_TIMEOUT,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _update_waiting(repo: Path) -> bool:
    """Whether the branch this checkout follows has commits it lacks."""
    head = _git(repo, "symbolic-ref", "-q", "HEAD").stdout.strip()
    if not head:
        return False
    follows = _git(
        repo,
        "for-each-ref",
        "--format=%(upstream:remotename) %(upstream:remoteref)",
        head,
    ).stdout.split()
    if len(follows) != 2:
        return False
    commit = _latest_commit(repo, *follows)
    if not commit:
        return False
    # Exit code 0 means HEAD contains the commit, 1 that it does not, and 128
    # that this checkout has never fetched it.
    return _git(repo, "merge-base", "--is-ancestor", commit, "HEAD").returncode != 0


def _latest_commit(repo: Path, remote: str, ref: str) -> str | None:
    """Return the newest commit of *ref* on *remote*, asking once a day."""
    source = f"{repo} {remote} {ref}"
    try:
        data = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
        fresh = time.time() - data["last_check"] < _CACHE_TTL
        if fresh and data["source"] == source and data["commit"]:
            return data["commit"]
    except Exception:
        pass

    result = _git(repo, "ls-remote", remote, ref)
    if result.returncode or not result.stdout.strip():
        logger.debug("Update check failed: %s", result.stderr.strip())
        return None
    commit = result.stdout.split()[0]

    try:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_PATH.write_text(
            json.dumps({"last_check": time.time(), "source": source, "commit": commit}),
            encoding="utf-8",
        )
    except OSError:
        pass
    return commit
