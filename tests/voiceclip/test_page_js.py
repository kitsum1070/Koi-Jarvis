"""Runs the JavaScript tests for the phone page (tests/voiceclip/*.test.js)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def test_page_javascript():
    node = shutil.which("node")
    if not node:
        if os.environ.get("CI"):
            pytest.fail("Node.js is missing on the CI runner")
        pytest.skip("Node.js not installed")
    files = sorted(str(p) for p in HERE.glob("*.test.js"))
    r = subprocess.run(
        [node, "--test", *files], capture_output=True, text=True, encoding="utf-8"
    )
    assert r.returncode == 0, r.stdout + r.stderr
