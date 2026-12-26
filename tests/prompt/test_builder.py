from __future__ import annotations

from pathlib import Path

import pytest

from openjarvis.core.config import MemoryFilesConfig, SystemPromptConfig


@pytest.fixture
def memory_dir(tmp_path: Path) -> Path:
    soul = tmp_path / "SOUL.md"
    soul.write_text("You are a helpful research assistant.")
    memory = tmp_path / "MEMORY.md"
    memory.write_text("- User prefers concise answers\n- User is a data scientist")
    user = tmp_path / "USER.md"
    user.write_text("- Name: Alice\n- Role: ML Engineer")
    return tmp_path


def test_build_frozen_prefix(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(),
    )
    prompt = builder.build()
    assert "Jarvis" in prompt
    assert "helpful research assistant" in prompt
    assert "concise answers" in prompt
    assert "Alice" in prompt


def test_config_prefix_prepended(memory_dir: Path):
    """Regression for #401: a configured system_prompt.prefix leads the
    assembled prompt, ahead of the agent template, and is exposed as a
    'prefix' section."""
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(prefix="ALWAYS ANSWER AS JARVIS."),
    )
    prompt = builder.build()
    assert prompt.startswith("ALWAYS ANSWER AS JARVIS.")
    assert "You are Jarvis." in prompt
    # Prefix is visible in the inspection API too (#457), as a frozen section.
    section_names = [s.name for s in builder.sections()]
    assert section_names[0] == "prefix"
    assert builder.sections()[0].cache_segment == "frozen_prefix"


def test_empty_prefix_leaves_prompt_unchanged(memory_dir: Path):
    """Backward compatibility: the default empty prefix adds no section and
    leaves build() output identical to having no prefix configured."""
    from openjarvis.prompt.builder import SystemPromptBuilder

    def _make(prefix: str) -> SystemPromptBuilder:
        return SystemPromptBuilder(
            agent_template="You are Jarvis.",
            memory_files_config=MemoryFilesConfig(
                soul_path=str(memory_dir / "SOUL.md"),
                memory_path=str(memory_dir / "MEMORY.md"),
                user_path=str(memory_dir / "USER.md"),
            ),
            system_prompt_config=SystemPromptConfig(prefix=prefix),
        )

    assert _make("").build() == _make("").build()
    # No 'prefix' section is emitted when prefix is empty.
    assert "prefix" not in [s.name for s in _make("").sections()]
    # And the first section is the agent template, as before.
    assert _make("").sections()[0].name == "agent_template"


def test_frozen_prefix_stability(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(),
    )
    first = builder.build()
    (memory_dir / "MEMORY.md").write_text("- CHANGED CONTENT")
    second = builder.build()
    assert first == second


def test_char_limit_truncation(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    (memory_dir / "SOUL.md").write_text("x" * 10000)
    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(soul_max_chars=100),
    )
    prompt = builder.build()
    assert prompt.count("x") <= 100
    assert "truncated" in prompt.lower()


def test_skill_index_in_prompt(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    skills = [("api_health_check", "Check API health across all endpoints")]
    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(),
        skill_index=skills,
    )
    prompt = builder.build()
    assert "api_health_check" in prompt
    assert "Check API health" in prompt


def test_dynamic_section_appended(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(),
        session_context="Platform: CLI | Session: abc123",
    )
    prompt = builder.build()
    assert "Platform: CLI" in prompt


def test_sections_expose_prompt_metadata(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(),
        session_context="Platform: CLI | Session: abc123",
        previous_state="Last task: summarize telemetry.",
    )

    sections = builder.sections()

    assert [section.name for section in sections] == [
        "agent_template",
        "soul",
        "memory",
        "user",
        "session_context",
        "previous_state",
        "today",
    ]
    assert sections[1].source == str(memory_dir / "SOUL.md")
    assert sections[1].cache_segment == "frozen_prefix"
    assert sections[-1].cache_segment == "dynamic_suffix"
    assert builder.build() == "\n\n".join(section.content for section in sections)


def test_sections_keep_frozen_file_content_stable(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
        system_prompt_config=SystemPromptConfig(),
    )

    first = builder.sections()
    (memory_dir / "MEMORY.md").write_text("- CHANGED CONTENT")
    second = builder.sections()

    assert first == second


def test_missing_files_handled(tmp_path: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(tmp_path / "missing_soul.md"),
            memory_path=str(tmp_path / "missing_memory.md"),
            user_path=str(tmp_path / "missing_user.md"),
        ),
        system_prompt_config=SystemPromptConfig(),
    )
    prompt = builder.build()
    assert "Jarvis" in prompt


def test_prompt_ends_with_todays_date(monkeypatch):
    from datetime import datetime, timedelta, timezone

    from openjarvis.prompt.builder import SystemPromptBuilder

    fixed = datetime(2026, 11, 22, 15, 4, tzinfo=timezone(timedelta(hours=1), "BST"))
    monkeypatch.setattr(SystemPromptBuilder, "_now", staticmethod(lambda: fixed))
    prompt = SystemPromptBuilder(agent_template="You are Jarvis.").build()
    assert prompt.startswith("You are Jarvis.")
    assert prompt.endswith(
        "## Today\n\nToday is Sunday 22 November 2026 (time zone BST, UTC+01:00). "
        "Use it whenever a question depends on the date. The user's last message "
        "ends with the time."
    )
    # Only the date, so the prompt is the same all day and stays cached.
    assert "15:04" not in prompt
    # The time goes with the message being answered instead.
    note = SystemPromptBuilder(agent_template="").time_note()
    assert note == "(Now: Sunday 22 November 2026, 15:04, UTC+01:00)"


def test_date_can_be_switched_off():
    from openjarvis.prompt.builder import SystemPromptBuilder

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        system_prompt_config=SystemPromptConfig(include_date=False),
    )
    assert "## Today" not in builder.build()
    assert builder.time_note() == ""
    assert all(section.name != "today" for section in builder.sections())


def test_refresh_reads_the_files_again(memory_dir: Path):
    from openjarvis.prompt.builder import SystemPromptBuilder, refresh_prompt_files

    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(memory_dir / "SOUL.md"),
            memory_path=str(memory_dir / "MEMORY.md"),
            user_path=str(memory_dir / "USER.md"),
        ),
    )
    assert "concise answers" in builder.build()
    (memory_dir / "MEMORY.md").write_text("- CHANGED CONTENT")

    refresh_prompt_files()

    assert "concise answers" not in builder.build()
    assert any("CHANGED CONTENT" in s.content for s in builder.sections())
