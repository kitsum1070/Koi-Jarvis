"""Fill the registries again after the fixture that empties them for each test."""

from __future__ import annotations

import importlib
import sys


def register_again(package: str) -> None:
    """Run the ``register`` decorators of all loaded modules in *package*.

    That takes a reload, which also gives a module new classes. Modules that
    imported the old ones, such as an exception they catch, would no longer
    match, so each module gets its own content back afterwards.
    """
    for name in list(sys.modules):
        if not name.startswith(f"{package}.") or name.endswith(
            ("_stubs", "agent_tools")
        ):
            continue
        content = vars(sys.modules[name])
        before = dict(content)
        try:
            importlib.reload(sys.modules[name])
        except Exception:  # noqa: BLE001 - an optional package is missing
            pass
        finally:
            content.clear()
            content.update(before)
