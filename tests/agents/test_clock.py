"""Tests for answering time questions and giving the model the time."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from openjarvis.agents import clock
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.config import MemoryFilesConfig, SystemPromptConfig
from openjarvis.prompt.builder import SystemPromptBuilder

# A Tuesday evening in London, and Wednesday morning in Hong Kong.
NOW = datetime(2026, 12, 22, 20, 3, tzinfo=ZoneInfo("Europe/London"))


@pytest.mark.parametrize(
    "text, answer",
    [
        ("What time is it?", "It's 20:03."),
        ("hey jarvis what's the time", "It's 20:03."),
        ("whats the time now", "It's 20:03."),
        ("Do you know what time it is?", "It's 20:03."),
        ("have you got the time please", "It's 20:03."),
        ("time", "It's 20:03."),
        ("what's the date?", "It's Tuesday 22 December 2026."),
        ("What's today's date", "It's Tuesday 22 December 2026."),
        ("what day is it today", "It's Tuesday 22 December 2026."),
        (
            "what time is it in Hong Kong?",
            "It's 04:03 on Wednesday in Hong Kong, 8 hours ahead of you.",
        ),
        (
            "what's the time in new york right now",
            "It's 15:03 in New York, 5 hours behind you.",
        ),
        ("time in hk", "It's 04:03 on Wednesday in HK, 8 hours ahead of you."),
        (
            "what time is it in Delhi",
            "It's 01:33 on Wednesday in Delhi, 5 hours and 30 minutes ahead of you.",
        ),
        ("what time is it in Lisbon", "It's 20:03 in Lisbon, the same time as here."),
        ("而家幾點呀？", "20:03，12月22日星期二。"),
        ("現在是幾點了", "20:03，12月22日星期二。"),
        ("现在几点", "20:03，12月22日星期二。"),
        ("香港而家幾點", "04:03，12月23日星期三。"),
        ("而家東京幾點呀", "05:03，12月23日星期三。"),
        ("今日幾號", "2026年12月22日星期二。"),
        ("今天是星期几？", "2026年12月22日星期二。"),
    ],
)
def test_answers_time_questions(text, answer):
    assert clock.match_time_question(text, NOW) == answer


@pytest.mark.parametrize(
    "text",
    [
        "",
        "what time is the lecture",
        "what time is it in the film",
        "what time is it in Atlantis",
        "what time is it in Australia",  # several time zones
        "what time is sunset in Norwich",
        "how long until 11pm",
        "what day is Christmas",
        "what's the date of the exam",
        "time flies",
        "time to go",
        "套戲幾點開始",
        "聽日幾點起身好",
        "幾點開會",
        "火星幾點",
        "今日天氣點呀",
    ],
)
def test_leaves_other_questions_to_the_model(text):
    assert clock.match_time_question(text, NOW) is None


class _Engine:
    engine_id = "fake"

    def __init__(self):
        self.seen = []

    def generate(self, messages, **_kwargs):
        self.seen.append(list(messages))
        return {"content": "Hello.", "usage": {}}


def _agent(engine, tmp_path, **prompt):
    builder = SystemPromptBuilder(
        agent_template="You are Jarvis.",
        memory_files_config=MemoryFilesConfig(
            soul_path=str(tmp_path / "none"),
            memory_path=str(tmp_path / "none"),
            user_path=str(tmp_path / "none"),
        ),
        system_prompt_config=SystemPromptConfig(**prompt),
    )
    return OrchestratorAgent(engine, "m", prompt_builder=builder), builder


def test_the_model_gets_the_time_after_the_message(tmp_path, monkeypatch):
    engine = _Engine()
    agent, builder = _agent(engine, tmp_path)
    monkeypatch.setattr(builder, "_now", lambda: NOW)
    agent.run("How long until 11pm?")

    system, user = engine.seen[0]
    assert user.content == (
        "How long until 11pm?\n\n(Now: Tuesday 22 December 2026, 20:03, UTC+00:00)"
    )
    # A clock in the prompt would make the model read all of it again each time.
    assert "20:03" not in system.content


def test_no_time_when_the_date_is_switched_off(tmp_path):
    engine = _Engine()
    agent, _builder = _agent(engine, tmp_path, include_date=False)
    agent.run("How long until 11pm?")
    assert engine.seen[0][-1].content == "How long until 11pm?"


def test_a_time_question_does_not_ask_the_model(tmp_path):
    engine = _Engine()
    agent, _builder = _agent(engine, tmp_path)
    result = agent.run("what time is it?")
    assert result.content.startswith("It's ") and engine.seen == []
    assert result.metadata["quick_command"] == "clock"
