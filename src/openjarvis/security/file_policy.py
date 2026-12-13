"""File sensitivity policy — block access to secrets, credentials, and keys."""

from __future__ import annotations

import fnmatch
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator, List, Tuple, Union

DEFAULT_SENSITIVE_PATTERNS: frozenset[str] = frozenset(
    {
        ".env",
        ".env.*",
        "*.env",
        ".secret",
        "*.secrets",
        "credentials.*",
        "*.pem",
        "*.key",
        "*.p12",
        "*.pfx",
        "*.jks",
        "id_rsa",
        "id_ed25519",
        ".htpasswd",
        ".pgpass",
        ".netrc",
        ".git-credentials",
        "credentials",
        "shadow",
        "gshadow",
        "pass.txt",
        "password.txt",
        "passwords.txt",
    }
)


# Names that hold secrets but are not in the shared pattern list.
EXTRA_SENSITIVE_PATTERNS: frozenset[str] = frozenset({".credentials*", "*.kdbx"})

# Folders and files under the home directory that hold tokens, keys or
# signed-in sessions.
_HOME_PRIVATE = (
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".claude",
    ".claude.json",
    ".config/gh",
    ".config/gcloud",
)
_APPDATA_PRIVATE = {
    "LOCALAPPDATA": (
        "Google/Chrome/User Data",
        "Microsoft/Edge/User Data",
        "BraveSoftware/Brave-Browser/User Data",
    ),
    "APPDATA": ("Mozilla/Firefox", "GitHub CLI", "gcloud"),
}

_NETWORK_PATH = re.compile(r"^[\\/]{2}")


def is_sensitive_file(path: Union[str, Path]) -> bool:
    """Return ``True`` if *path* must not be read, written or indexed.

    Checks the original path, symlink targets, and resolved path against
    ``DEFAULT_SENSITIVE_PATTERNS`` and ``EXTRA_SENSITIVE_PATTERNS``. A
    symlink must not bypass the policy by hiding a sensitive name anywhere
    in its chain. Paths inside the OpenJarvis data directory or other
    credential stores (SSH keys, cloud CLIs, browser profiles) count as
    sensitive, and so do network paths such as ``\\\\host\\share``, which
    Windows would open by sending the user's credentials to that host.
    Uses the Rust implementation when available, falls back to Python.
    """
    try:
        from openjarvis._rust_bridge import get_rust_module

        _rust = get_rust_module()
        check = _rust.is_sensitive_file
    except ImportError:
        check = _is_sensitive_file_py

    if _is_network_path(str(path)):
        return True
    private = _private_locations()

    def sensitive(candidate: Path) -> bool:
        text = str(candidate)
        return (
            _is_network_path(text)
            or _inside(candidate, private)
            or any(fnmatch.fnmatch(candidate.name, p) for p in EXTRA_SENSITIVE_PATTERNS)
            or check(text)
        )

    return any(sensitive(candidate) for candidate in _paths_for_policy(Path(path)))


def _is_network_path(text: str) -> bool:
    return bool(_NETWORK_PATH.match(text))


def _inside(candidate: Path, places: Tuple[Path, ...]) -> bool:
    if not candidate.is_absolute():
        return False
    return any(candidate == place or place in candidate.parents for place in places)


def _private_locations() -> Tuple[Path, ...]:
    try:
        from openjarvis.core.paths import get_config_dir

        config_dir = str(get_config_dir())
    except Exception:
        config_dir = str(Path.home() / ".openjarvis")
    key = (
        str(Path.home()),
        os.environ.get("LOCALAPPDATA", ""),
        os.environ.get("APPDATA", ""),
        config_dir,
    )
    return _locations_for(key)


@lru_cache(maxsize=8)
def _locations_for(key: Tuple[str, str, str, str]) -> Tuple[Path, ...]:
    home, local_appdata, appdata, config_dir = key
    places = [Path(config_dir)] + [Path(home) / name for name in _HOME_PRIVATE]
    for base, names in (
        (local_appdata, _APPDATA_PRIVATE["LOCALAPPDATA"]),
        (appdata, _APPDATA_PRIVATE["APPDATA"]),
    ):
        if base:
            places.extend(Path(base) / name for name in names)
    found: List[Path] = []
    for place in places:
        found.append(place)
        try:
            real = place.resolve(strict=False)
        except (OSError, RuntimeError):
            continue
        if real != place:
            found.append(real)
    return tuple(found)


def _paths_for_policy(path: Path) -> Iterator[Path]:
    """Keep sensitive names that full resolution would discard."""
    yield path
    candidate = path
    for _ in range(40):
        try:
            target = candidate.readlink()
        except OSError:
            break
        candidate = target if target.is_absolute() else candidate.parent / target
        yield candidate

    try:
        # Also resolve symlinks in parent directories and normalize the target.
        yield path.resolve(strict=False)
    except (OSError, RuntimeError):
        # Missing files and loops retain the checks above. The filesystem
        # operation will report its own error when a path is not usable.
        return


def _is_sensitive_file_py(path_str: str) -> bool:
    """Pure-Python fallback for sensitive file detection."""
    p = Path(path_str)
    name = p.name
    for pattern in DEFAULT_SENSITIVE_PATTERNS:
        if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(str(p), pattern):
            return True
    return False


def filter_sensitive_paths(paths: Iterable[Union[str, Path]]) -> List[Path]:
    """Return only non-sensitive paths from *paths*."""
    return [Path(p) for p in paths if not is_sensitive_file(p)]


__all__ = [
    "DEFAULT_SENSITIVE_PATTERNS",
    "EXTRA_SENSITIVE_PATTERNS",
    "filter_sensitive_paths",
    "is_sensitive_file",
]
