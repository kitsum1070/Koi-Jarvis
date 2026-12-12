"""Settings and file locations for IG Digest.

Settings come from the ``[igdigest]`` table of the Jarvis ``config.toml``.
Every key is optional; the defaults below keep the existing browser profile
and login, so a collector that already works does not need to sign in again.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]

VERDICTS = ("Gold", "Silver", "Bronze", "Trash")
KEPT_VERDICTS = ("Gold", "Silver", "Bronze")
CATEGORIES = ("Cooking", "Language", "Life hacks", "Study", "World", "Other")
SOURCES = ("dm", "saved", "following", "reels")
EM_DASH = chr(0x2014)


def _local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))


def _default_data_dir() -> str:
    from openjarvis.core.paths import get_data_dir

    return str(get_data_dir() / "igdigest")


def _default_browser_profile() -> str:
    return str(_local_appdata() / "ig_digest" / "browser")


def _default_legacy_settings() -> str:
    return str(_local_appdata() / "ig_digest" / "config.json")


DEFAULT_JUDGE_ARGS = [
    "-p",
    "{prompt}",
    "--model",
    "{model}",
    "--allowedTools",
    "Read",
    "--add-dir",
    "{workdir}",
    "--no-session-persistence",
]


@dataclass
class IgDigestSettings:
    """All IG Digest settings. Paths may use ``~`` and environment variables."""

    data_dir: str = field(default_factory=_default_data_dir)
    browser_profile: str = field(default_factory=_default_browser_profile)
    browser_channel: str = "chrome"
    # Older installs kept username, main account and DM thread here.
    legacy_settings: str = field(default_factory=_default_legacy_settings)
    keyring_service: str = "ig_digest"
    username: str = ""
    main_account: str = ""
    dm_thread: str = ""
    sources: List[str] = field(default_factory=lambda: list(SOURCES))
    max_new: int = 15
    max_follows: int = 3
    # Scheduled runs (daily --scheduled): collect every interval_days days;
    # pause Saved, Following and Reels after idle_days without a watched reel
    # or while max_unwatched Gold and Silver reels wait. 0 turns a rule off.
    interval_days: int = 3
    idle_days: float = 2
    max_unwatched: int = 15
    ytdlp_path: str = ""
    ffmpeg_path: str = "ffmpeg"
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    # "cli" runs a headless command-line model; "local" uses a Jarvis engine.
    judge: str = "cli"
    judge_command: str = "claude"
    judge_model: str = "sonnet"
    judge_args: List[str] = field(default_factory=lambda: list(DEFAULT_JUDGE_ARGS))
    judge_timeout: int = 3600
    local_engine: str = "ollama"
    local_model: str = "gemma3:4b"
    local_max_images: int = 3
    local_temperature: float = 0.2
    profile_path: str = ""
    undo_days: int = 7

    # -- derived paths -----------------------------------------------------

    @staticmethod
    def _path(value: str) -> Path:
        return Path(os.path.expandvars(os.path.expanduser(value)))

    @property
    def root(self) -> Path:
        return self._path(self.data_dir)

    @property
    def db_path(self) -> Path:
        return self.root / "collection.db"

    @property
    def thumbs_dir(self) -> Path:
        return self.root / "thumbs"

    @property
    def pending_dir(self) -> Path:
        return self.root / "pending"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def status_path(self) -> Path:
        return self.root / "status.json"

    @property
    def follow_queue_path(self) -> Path:
        return self.root / "follow_queue.txt"

    @property
    def followed_path(self) -> Path:
        return self.root / "followed.txt"

    @property
    def profile_file(self) -> Path:
        if self.profile_path:
            return self._path(self.profile_path)
        return self.root / "profile.md"

    @property
    def browser_dir(self) -> Path:
        return self._path(self.browser_profile)

    def ensure_dirs(self) -> None:
        for d in (self.root, self.thumbs_dir, self.pending_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)

    def account(self) -> Dict[str, str]:
        """Return username, main account and DM thread.

        Values in ``config.toml`` win; missing ones are read from the older
        settings file next to the browser profile, so nothing has to be
        entered again.
        """
        out = {
            "username": self.username,
            "main_account": self.main_account,
            "dm_thread": self.dm_thread,
        }
        legacy = self._path(self.legacy_settings)
        if legacy.is_file() and not all(out.values()):
            try:
                data = json.loads(legacy.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            for key in out:
                if not out[key] and isinstance(data.get(key), str):
                    out[key] = data[key]
        return out


def _config_path() -> Path:
    env = os.environ.get("OPENJARVIS_CONFIG")
    if env:
        return Path(env)
    from openjarvis.core.paths import get_config_path

    return get_config_path()


def load_settings(overrides: Dict[str, Any] | None = None) -> IgDigestSettings:
    """Build settings from ``[igdigest]`` in config.toml plus *overrides*."""
    raw: Dict[str, Any] = {}
    path = _config_path()
    if path.is_file():
        try:
            with open(path, "rb") as fh:
                raw = dict(tomllib.load(fh).get("igdigest", {}) or {})
        except (OSError, tomllib.TOMLDecodeError):
            raw = {}
    raw.update(overrides or {})
    known = {f.name for f in fields(IgDigestSettings)}
    return IgDigestSettings(**{k: v for k, v in raw.items() if k in known})


__all__ = [
    "CATEGORIES",
    "DEFAULT_JUDGE_ARGS",
    "IgDigestSettings",
    "KEPT_VERDICTS",
    "SOURCES",
    "VERDICTS",
    "load_settings",
]
