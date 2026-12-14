"""The desktop feature packages sit below the tools, server and CLI layers."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import openjarvis

ROOT = Path(openjarvis.__file__).parent
FEATURES = ("platform", "media", "lyrics", "reminders", "igdigest", "voiceclip")
UPPER = ("tools", "server", "cli")


def _imports(package: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted((ROOT / package).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                parts = name.split(".")
                if parts[0] == "openjarvis" and len(parts) > 1:
                    found.setdefault(parts[1], set()).add(path.name)
    return found


@pytest.mark.parametrize("package", FEATURES)
def test_feature_packages_do_not_import_upper_layers(package):
    imports = _imports(package)
    assert {layer: imports[layer] for layer in UPPER if layer in imports} == {}


def test_platform_helpers_stand_alone():
    assert set(_imports("platform")) <= {"platform"}
