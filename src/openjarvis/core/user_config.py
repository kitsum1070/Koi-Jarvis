"""Tables of ``config.toml`` that ``JarvisConfig`` does not model.

Voice Clip, lyrics, reminders, IG Digest and some tools keep their settings in
their own tables (``[voiceclip]``, ``[lyrics]``, ``[tools.open_on_pc]`` ...).
The core loader ignores tables it does not know, so these features read the
file through this module.
"""

from __future__ import annotations

import logging
import os
import sys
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


__all__ = ["config_file", "config_section", "read_config"]
