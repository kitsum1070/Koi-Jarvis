"""Tables of ``config.toml`` that ``JarvisConfig`` does not model.

Voice Clip, lyrics, reminders, IG Digest and some tools keep their settings in
their own tables (``[voiceclip]``, ``[lyrics]``, ``[tools.open_on_pc]`` ...).
The core loader ignores tables it does not know, so these features read the
file through this module.
"""

from __future__ import annotations

import copy
import logging
import os
import shutil
import sys
import tempfile
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from openjarvis.core.paths import get_config_path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - Python 3.10
    import tomli as tomllib

logger = logging.getLogger(__name__)


def config_file() -> Path:
    """The Jarvis config.toml, honouring ``OPENJARVIS_CONFIG``."""
    env = os.environ.get("OPENJARVIS_CONFIG")
    return Path(env).expanduser() if env else get_config_path()


def read_config(path: Path | None = None) -> dict[str, Any]:
    """The whole file as a dict; empty when it is missing or cannot be parsed."""
    target = path or config_file()
    try:
        with open(target, "rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("Could not read %s: %s", target, exc)
        return {}


def config_section(*keys: str, path: Path | None = None) -> dict[str, Any]:
    """The table at ``keys``, such as ``("tools", "open_on_pc")``.

    Empty when the table is missing or is not a table.
    """
    node: Any = read_config(path)
    for key in keys:
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else {}


# Held while config.toml is read, changed and written back.
config_lock = threading.Lock()


def replace_config(target: Path, text: str) -> None:
    """Swap in *text* in one step, so a crash cannot leave half a file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=target.parent, prefix=".config-")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "wb") as fh:
            fh.write(text.encode("utf-8"))
        if target.exists():
            shutil.copymode(target, temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def save_settings(
    changes: Mapping[tuple[str, ...], Any], path: Path | None = None
) -> None:
    """Set values such as ``{("digest", "summary"): True}`` in the file.

    Comments and every other setting are kept. Raises ``ValueError`` when the
    file cannot be parsed and ``OSError`` when it cannot be written.
    """
    import tomlkit

    with config_lock:
        target = (path or config_file()).resolve()
        # Bytes, so that the file keeps its line endings.
        text = target.read_bytes().decode("utf-8") if target.exists() else ""
        expected = copy.deepcopy(tomllib.loads(text))
        document = tomlkit.parse(text)
        for keys, value in changes.items():
            table: Any = document
            plain: Any = expected
            for key in keys[:-1]:
                if key not in table:
                    table[key] = tomlkit.table()
                table = table[key]
                plain = plain.setdefault(key, {})
            table[keys[-1]] = value
            plain[keys[-1]] = value
        updated = tomlkit.dumps(document)
        if tomllib.loads(updated) != expected:
            raise OSError("The new config.toml would not match the old one")
        if updated != text:
            replace_config(target, updated)


__all__ = [
    "config_file",
    "config_lock",
    "config_section",
    "read_config",
    "replace_config",
    "save_settings",
]
