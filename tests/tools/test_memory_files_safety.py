"""MEMORY.md and USER.md stay whole and readable by the prompt builder."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from openjarvis.tools.memory_manage import MemoryManageTool
from openjarvis.tools.user_profile_manage import UserProfileManageTool

TOOLS = [MemoryManageTool, UserProfileManageTool]


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("entry", ["", " "])
def test_removing_nothing_keeps_every_entry(tool, entry, tmp_path):
    path = tmp_path / "file.md"
    path.write_text("- one\n- two\n", encoding="utf-8")

    result = tool(path).execute(action="remove", entry=entry)

    assert result.success is False
    assert path.read_text(encoding="utf-8") == "- one\n- two\n"


@pytest.mark.parametrize("tool", TOOLS)
def test_entries_are_utf_8_whatever_the_system_encoding(tool, tmp_path):
    path = tmp_path / "file.md"
    path.write_text("- one\n", encoding="utf-8")
    code = (
        "import sys\n"
        f"from {tool.__module__} import {tool.__name__} as Tool\n"
        "tool = Tool(sys.argv[1])\n"
        "assert tool.execute(action='add', entry='\\u8336 caf\\xe9').success\n"
        "assert '\\u8336' in tool.execute(action='read').content\n"
    )
    # The C locale without UTF-8 mode stands in for a Windows code page.
    env = {**os.environ, "LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}

    subprocess.run([sys.executable, "-c", code, str(path)], env=env, check=True)

    assert path.read_text(encoding="utf-8") == "- one\n- 茶 café\n"


@pytest.mark.parametrize("tool", TOOLS)
def test_a_file_in_the_windows_code_page_still_works(tool, tmp_path):
    from openjarvis.core.config import MemoryFilesConfig
    from openjarvis.prompt.builder import SystemPromptBuilder

    path = tmp_path / "file.md"
    path.write_bytes("- likes café\r\n".encode("cp1252"))
    files = MemoryFilesConfig(soul_path="", memory_path=str(path), user_path="")
    assert "likes café" in SystemPromptBuilder("Hi", files).build()

    assert tool(path).execute(action="add", entry="tea").success

    assert path.read_text(encoding="utf-8") == "- likes café\n- tea\n"
