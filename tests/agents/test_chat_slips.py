"""A bare "ok" or "thanks" and a mistyped "vc" sent on their own."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.agents.quick_commands import match_acknowledgement, match_quick_command
from openjarvis.core.types import Message, Role, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

KOI = (
    "In this chat you appear as Koi, the small pixel-art character on the "
    "user's Windows desktop."
)


@pytest.mark.parametrize("text", ["SV", "VS", "vs", "Sv.", "cv", "jarvis vs please"])
def test_vc_typo_alone_starts_voice_clip(text):
    command = match_quick_command(text)
    assert command is not None
    assert (command.tool, command.arguments) == ("start_voice_clip", {})


@pytest.mark.parametrize(
    "text",
    [
        "python vs java",
        "vs code",
        "is it vs or versus",
        "sv and vs",
        "what does vs mean",
        "update my cv",
        "stop vs",
    ],
)
def test_vs_inside_a_longer_message_is_not_voice_clip(text):
    command = match_quick_command(text)
    assert command is None or command.tool != "start_voice_clip"


@pytest.mark.parametrize(
    "text, reply",
    [
        ("ok", "OK."),
        ("OK", "OK."),
        ("okay!", "OK."),
        ("Okk", "OK."),
        ("k", "OK."),
        ("got it", "OK."),
        ("alright", "OK."),
        ("ok cool", "OK."),
        ("thanks", "You're welcome."),
        ("Thank you so much!", "You're welcome."),
        ("ok thanks", "You're welcome."),
        ("cool, thanks koi", "You're welcome."),
        ("Thanks Jarvis", "You're welcome."),
        ("perfect thanks", "You're welcome."),
    ],
)
def test_acknowledgement_gets_a_short_reply(text, reply):
    assert match_acknowledgement(text) == reply


@pytest.mark.parametrize(
    "text",
    [
        "ok play some music",
        "ok so what is overfitting",
        "thanks, now pause",
        "no",
        "yes",
        "hello",
        "oh",
        "ok jarvis",
        "hey koi",
        "ok?",
        "ok\nand then",
        "",
    ],
)
def test_other_messages_are_not_acknowledgements(text):
    assert match_acknowledgement(text) is None


@pytest.mark.parametrize(
    "last_reply",
    [
        "I can hand this to a Claude Code session. Shall I start one?",
        "I can open it for you if you want.",
        "Let me know if you'd like the full lyrics.",
        "Want me to set a reminder for that",
        "I can show the full lyrics if you’d like.",
        # An offer stays an offer when a closing line follows it.
        "Shall I start one? Anything else I can help with?",
        "I can open it for you if you want. Anything else?",
        "Did that fix it? Anything else?",
        # "or anything else" is part of the offer before it.
        "Would you like to see your full shopping list or do something else?",
        "Dinner added back as task #2. "
        "Want me to set a reminder time or anything else?",
        "Anything else, or shall I start the session?",
        "Anything else or should I stop the music?",
        "Playing lo-fi beats. Want something else?",
        "Playing lo-fi beats. Want something more upbeat?",
        "Let me know if you need help finding the QR code again!",
    ],
)
def test_ok_after_a_question_is_an_answer_for_the_model(last_reply):
    assert match_acknowledgement("ok", last_reply) is None


@pytest.mark.parametrize("text", ["ok", "sure", "OK!", "okay thanks", "fine"])
@pytest.mark.parametrize(
    "last_reply",
    [
        "\u8981\u6211\u5e6b\u4f60\u958b\u555f Spotify \u55ce\uff1f",
        "\u8981\u5514\u8981\u6211\u5e6b\u4f60\u8a2d\u5b9a\u63d0\u9192",
        "\u6211\u53ef\u4ee5\u5e6b\u4f60\u52a0\u5165\u6e05\u55ae\uff0c\u8981\u55ce\uff1f",
        "Shall I add it\uff1f",
        "Add it to your tasks\ufe56",
    ],
)
def test_ok_after_a_question_in_chinese_is_an_answer_for_the_model(text, last_reply):
    assert match_acknowledgement(text, last_reply) is None


def test_ok_after_a_statement_in_chinese_is_acknowledged():
    assert (
        match_acknowledgement("ok", "\u5df2\u7d93\u52a0\u5165\u6e05\u55ae\u3002")
        == "OK."
    )


def test_ok_after_a_statement_is_acknowledged():
    last = (
        "Reminder #2 set for 20:00 today (Mon 30 Nov): do the lecture check in. "
        "A Windows notification will pop up at that time."
    )
    assert match_acknowledgement("ok", last) == "OK."


@pytest.mark.parametrize(
    "last_reply",
    [
        "Tomorrow (Tue 1 Dec) you have a CS101 lecture at 11:00 and a "
        "CS202 drop-in at 17:00. Anything else I can help you with?",
        "- **17:00 to 18:00**: CS202 drop-in at Main Building LT 2 (1.02) "
        "Anything else I can help you with?",
        "Anything else?",
        "Done.\n\nAnything else I can help you with today?",
        "Voice Clip has been stopped. Let me know if you need anything else!",
        "Done. Your reminder is saved as task #1. Want anything else for today?",
        "Today is Sunday 22 November 2026. Is there anything else you’d like to know?",
        "Done. Is there something else I can help with?",
        "Skipped. What else can I do for you?",
        "Done. How else can I help?",
        "Done. Need anything else?",
        "Done. Would you like anything else?",
        "Done. Feel free to ask if you need anything else.",
        "Paused. Anything else? Let me know if there's anything else.",
        "Playing lo-fi beats. Anything else you'd like to hear?",
    ],
)
def test_ok_after_a_closing_anything_else_is_acknowledged(last_reply):
    assert match_acknowledgement("ok", last_reply) == "OK."
    assert match_acknowledgement("thanks", last_reply) == "You're welcome."


class _VoiceClip(BaseTool):
    tool_id = "start_voice_clip"

    def __init__(self):
        self.calls = 0

    @property
    def spec(self):
        return ToolSpec(
            name="start_voice_clip", description="vc", parameters={"type": "object"}
        )

    def execute(self, **params):
        self.calls += 1
        return ToolResult(
            tool_name="start_voice_clip", content="Voice Clip is starting."
        )


def test_orchestrator_starts_voice_clip_for_a_typo_without_the_model():
    engine = MagicMock()
    tool = _VoiceClip()
    result = OrchestratorAgent(engine, "m", tools=[tool]).run("SV")
    assert tool.calls == 1
    assert result.content == "Voice Clip is starting."
    engine.generate.assert_not_called()


def test_orchestrator_acknowledges_ok_in_a_fresh_buddy_chat_without_the_model():
    # A reminder shown in Koi's bubble is not in the chat, so only her
    # system prompt comes before the "ok".
    engine = MagicMock()
    ctx = AgentContext()
    ctx.conversation.add(Message(role=Role.SYSTEM, content=KOI))
    result = OrchestratorAgent(engine, "m", tools=[_VoiceClip()]).run("ok", context=ctx)
    assert result.content == "OK."
    assert result.tool_results == []
    engine.generate.assert_not_called()


def test_orchestrator_acknowledges_ok_after_anything_else_without_the_model():
    engine = MagicMock()
    ctx = AgentContext()
    ctx.conversation.add(
        Message(role=Role.USER, content="what have I got on tomorrow?")
    )
    ctx.conversation.add(
        Message(
            role=Role.ASSISTANT,
            content="Tomorrow you have a CS101 lecture at 11:00. "
            "Anything else I can help you with?",
        )
    )
    result = OrchestratorAgent(engine, "m", tools=[_VoiceClip()]).run("ok", context=ctx)
    assert result.content == "OK."
    engine.generate.assert_not_called()


def test_orchestrator_acknowledges_without_any_tools():
    engine = MagicMock()
    result = OrchestratorAgent(engine, "m").run("thanks")
    assert result.content == "You're welcome."
    engine.generate.assert_not_called()


def test_orchestrator_leaves_ok_after_a_question_to_the_model():
    engine = MagicMock()
    engine.generate.return_value = {"content": "Starting it.", "tool_calls": []}
    ctx = AgentContext()
    ctx.conversation.add(Message(role=Role.USER, content="the buddy freezes"))
    ctx.conversation.add(
        Message(role=Role.ASSISTANT, content="Shall I start a Claude Code session?")
    )
    OrchestratorAgent(engine, "m", tools=[_VoiceClip()]).run("ok", context=ctx)
    engine.generate.assert_called()


def test_orchestrator_leaves_ok_after_a_question_in_chinese_to_the_model():
    engine = MagicMock()
    engine.generate.return_value = {"content": "\u597d\u3002", "tool_calls": []}
    ctx = AgentContext()
    ctx.conversation.add(Message(role=Role.USER, content="spotify"))
    ctx.conversation.add(
        Message(
            role=Role.ASSISTANT,
            content="\u8981\u6211\u5e6b\u4f60\u958b\u555f Spotify \u55ce\uff1f",
        )
    )
    OrchestratorAgent(engine, "m", tools=[_VoiceClip()]).run("ok", context=ctx)
    engine.generate.assert_called()


def test_acknowledgements_follow_the_quick_commands_switch():
    engine = MagicMock()
    engine.generate.return_value = {"content": "OK!", "tool_calls": []}
    OrchestratorAgent(engine, "m", quick_commands=False).run("ok")
    engine.generate.assert_called()
