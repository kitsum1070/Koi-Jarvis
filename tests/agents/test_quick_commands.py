"""Tests for quick commands and the reply evidence they leave behind."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from openjarvis.agents import reply_evidence
from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.agents.quick_commands import (
    complete_arguments,
    match_lyrics_question,
    match_quick_command,
)
from openjarvis.core.types import Message, Role, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


@pytest.mark.parametrize(
    "text, tool, args",
    [
        ("pause", "media_control", {"action": "pause"}),
        ("Jarvis, skip this song please", "media_control", {"action": "next"}),
        ("previous song", "media_control", {"action": "previous"}),
        ("what's playing?", "media_control", {"action": "status"}),
        ("who sings this", "media_control", {"action": "status"}),
        ("set volume to 30%", "media_control", {"action": "set_volume", "level": 30}),
        ("turn it down", "media_control", {"action": "volume_down"}),
        ("mute", "media_control", {"action": "mute"}),
        ("vc", "start_voice_clip", {}),
        ("stop voice clip", "stop_voice_clip", {}),
        ("my reminders", "reminder_list", {}),
        ("hide lyrics", "lyrics", {"action": "hide"}),
        ("lyrics off", "lyrics", {"action": "hide"}),
        ("show lyrics", "lyrics", {"action": "show"}),
        ("lyrics on", "lyrics", {"action": "show"}),
        ("lyrics are late", "lyrics", {"action": "earlier", "seconds": 0.5}),
        (
            "lyrics are half a second late",
            "lyrics",
            {"action": "earlier", "seconds": 0.5},
        ),
        (
            "the lyrics are 2 seconds early",
            "lyrics",
            {"action": "later", "seconds": 2.0},
        ),
        (
            "lyrics are early by 1.5 seconds",
            "lyrics",
            {"action": "later", "seconds": 1.5},
        ),
        ("wrong lyrics", "lyrics", {"action": "wrong"}),
        ("these are the wrong lyrics", "lyrics", {"action": "wrong"}),
        (
            "these arent even the right lyrics for this song",
            "lyrics",
            {"action": "wrong"},
        ),
        ("those aren't the correct lyrics", "lyrics", {"action": "wrong"}),
        ("the lyrics are wrong for this song", "lyrics", {"action": "wrong"}),
        ("show the full lyrics", "lyrics", {"action": "full"}),
        (
            "Remind me to cook dinner at 1630",
            "reminder_set",
            {"text": "cook dinner", "when": "at 1630"},
        ),
    ],
)
def test_matches(text, tool, args):
    command = match_quick_command(text)
    assert command is not None
    assert (command.tool, command.arguments) == (tool, args)


@pytest.mark.parametrize(
    "text",
    [
        "stop",
        "continue",
        "play some lofi",
        "play music",
        "set the volume to 130",
        "skip the intro of my essay",
        "what is overfitting",
        "who is this",
        "remind me to stretch every hour",
        "what does this line mean",
        "lyrics are 20 seconds late",
        "write lyrics about rain",
        "pause\nand then explain resolution",
    ],
)
def test_leaves_everything_else_to_the_model(text):
    assert match_quick_command(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "where the fk is the qr code",
        "Where is the QR code?",
        "where's the qr",
        "I can't see the QR code",
        "can't find the voice clip qr code",
        "i don't see the qr code",
        "where is the vc qr code",
    ],
)
def test_lost_qr_code_brings_voice_clip_to_the_front(text):
    command = match_quick_command(text)
    assert command is not None
    assert (command.tool, command.arguments) == ("start_voice_clip", {})


@pytest.mark.parametrize(
    "text",
    [
        "where can I make a qr code",
        "what is a qr code",
        "where is the qr code for my wifi",
        "scan the qr code",
        "qr code",
        "how do I read a qr code on my phone",
    ],
)
def test_other_qr_code_questions_go_to_the_model(text):
    assert match_quick_command(text) is None


class _Media(BaseTool):
    tool_id = "media_control"

    def __init__(self):
        self.calls = []

    @property
    def spec(self):
        return ToolSpec(
            name="media_control", description="media", parameters={"type": "object"}
        )

    def execute(self, **params):
        self.calls.append(params)
        return ToolResult(
            tool_name="media_control", content="Skipped to the next track: B."
        )


def test_orchestrator_runs_quick_command_without_the_model():
    reply_evidence.clear()
    engine = MagicMock()
    media = _Media()
    result = OrchestratorAgent(engine, "m", tools=[media]).run("next song")
    assert result.content == "Skipped to the next track: B."
    assert media.calls == [{"action": "next"}]
    engine.generate.assert_not_called()
    assert result.metadata["quick_command"] == "media_control"


def test_quick_command_needs_its_tool_enabled():
    engine = MagicMock()
    engine.generate.return_value = {"content": "Hello.", "tool_calls": []}
    OrchestratorAgent(engine, "m", tools=[_Media()]).run("vc")  # no start_voice_clip
    engine.generate.assert_called()


def test_quick_commands_can_be_switched_off():
    engine = MagicMock()
    engine.generate.return_value = {"content": "ok", "tool_calls": []}
    OrchestratorAgent(engine, "m", tools=[_Media()], quick_commands=False).run(
        "next song"
    )
    engine.generate.assert_called()


def test_earlier_tool_backed_reply_gets_its_tool_call_back():
    reply_evidence.clear()
    media = _Media()
    first = OrchestratorAgent(MagicMock(), "m", tools=[media]).run("next song")

    engine = MagicMock()
    engine.generate.return_value = {"content": "It was B.", "tool_calls": []}
    agent = OrchestratorAgent(engine, "m", tools=[media], quick_commands=False)
    ctx = AgentContext()
    ctx.conversation.add(Message(role=Role.USER, content="next song"))
    ctx.conversation.add(Message(role=Role.ASSISTANT, content=first.content))
    agent.run("what did you skip to?", context=ctx)

    sent = engine.generate.call_args.args[0]
    roles = [m.role for m in sent]
    tool_index = roles.index(Role.TOOL)
    assert sent[tool_index - 1].tool_calls[0].name == "media_control"
    assert sent[tool_index].content == "Skipped to the next track: B."
    assert sent[tool_index + 1].content == first.content


def test_unknown_history_is_left_alone():
    reply_evidence.clear()
    messages = [Message(role=Role.ASSISTANT, content="Hi there.")]
    assert reply_evidence.expand_history(messages) == messages


@pytest.mark.parametrize(
    "text",
    [
        "what does this line mean",
        "Jarvis, what does this line mean?",
        "what's the next line",
        "what did she just sing",
        "translate this verse",
        "what is he saying",
    ],
)
def test_lyrics_questions_fetch_the_line_first(text):
    command = match_lyrics_question(text)
    assert command is not None
    assert (command.tool, command.arguments) == ("lyrics", {"action": "current"})


@pytest.mark.parametrize(
    "text",
    [
        "what does this line of code mean: x = 1",
        "what does this line in the file do",
        "write lyrics about rain",
        "show the full lyrics",
        "hide lyrics",
        "who sings this",
        "explain the first line of my essay",
        "what does the next line of this poem mean",
    ],
)
def test_other_questions_are_not_lyrics_questions(text):
    assert match_lyrics_question(text) is None


class _Lyrics(BaseTool):
    tool_id = "lyrics"

    def __init__(self):
        self.calls = []

    @property
    def spec(self):
        return ToolSpec(
            name="lyrics", description="lyrics", parameters={"type": "object"}
        )

    def execute(self, **params):
        self.calls.append(params)
        return ToolResult(
            tool_name="lyrics", content='Line being sung now: "Is this just fantasy?"'
        )


def test_lyrics_question_reaches_the_model_with_the_line():
    reply_evidence.clear()
    lyrics = _Lyrics()
    engine = MagicMock()
    engine.generate.return_value = {
        "content": "It asks whether life is real.",
        "tool_calls": [],
    }
    agent = OrchestratorAgent(engine, "m", tools=[lyrics])
    result = agent.run("what does this line mean")

    assert lyrics.calls == [{"action": "current"}]
    sent = engine.generate.call_args.args[0]
    tool_msgs = [m for m in sent if m.role == Role.TOOL]
    assert tool_msgs and "Is this just fantasy?" in tool_msgs[0].content
    call_msg = sent[sent.index(tool_msgs[0]) - 1]
    assert call_msg.role == Role.ASSISTANT and call_msg.tool_calls[0].name == "lyrics"
    assert result.content == "It asks whether life is real."
    assert [r.tool_name for r in result.tool_results] == ["lyrics"]


def test_lyrics_question_without_the_tool_goes_straight_to_the_model():
    engine = MagicMock()
    engine.generate.return_value = {"content": "Which line?", "tool_calls": []}
    OrchestratorAgent(engine, "m", tools=[_Media()]).run("what does this line mean")
    sent = engine.generate.call_args.args[0]
    assert not [m for m in sent if m.role == Role.TOOL]


@pytest.mark.parametrize(
    "request_text, given, expected",
    [
        (
            "create a claude session, model opus with high effort to investigate",
            {"task": "t"},
            {"task": "t", "model": "opus", "effort": "high"},
        ),
        (
            "use sonnet at max effort",
            {"task": "t"},
            {"task": "t", "model": "sonnet", "effort": "max"},
        ),
        (
            "claude session with extra high effort",
            {"task": "t"},
            {"task": "t", "effort": "xhigh"},
        ),
        (
            "effort: low please, haiku",
            {"task": "t"},
            {"task": "t", "model": "haiku", "effort": "low"},
        ),
        (
            "model opus, high effort",
            {"task": "t", "model": "sonnet", "effort": "low"},
            {"task": "t", "model": "sonnet", "effort": "low"},
        ),
        ("compare opus and sonnet output", {"task": "t"}, {"task": "t"}),
        ("fix the high cpu bug", {"task": "t"}, {"task": "t"}),
    ],
)
def test_coding_session_gets_the_model_and_effort_the_user_named(
    request_text, given, expected
):
    filled = complete_arguments("start_coding_session", json.dumps(given), request_text)
    assert json.loads(filled) == expected


def test_other_tools_and_bad_arguments_are_left_alone():
    assert (
        complete_arguments("media_control", '{"a": 1}', "opus high effort")
        == '{"a": 1}'
    )
    assert complete_arguments("start_coding_session", "not json", "opus") == "not json"
    assert complete_arguments("start_coding_session", "[1]", "opus") == "[1]"


class _Coding(BaseTool):
    tool_id = "start_coding_session"

    def __init__(self):
        self.calls = []

    @property
    def spec(self):
        return ToolSpec(
            name="start_coding_session",
            description="coding",
            parameters={"type": "object"},
        )

    def execute(self, **params):
        self.calls.append(params)
        return ToolResult(tool_name="start_coding_session", content="Started.")


def test_orchestrator_fills_the_named_model_into_the_tool_call():
    reply_evidence.clear()
    coding = _Coding()
    engine = MagicMock()
    engine.generate.side_effect = [
        {
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "name": "start_coding_session",
                    "arguments": json.dumps({"task": "look into it"}),
                }
            ],
        },
        {"content": "Started a session.", "tool_calls": []},
    ]
    OrchestratorAgent(engine, "m", tools=[coding]).run(
        "start a claude session with opus on high effort to look into it"
    )
    assert coding.calls == [{"task": "look into it", "model": "opus", "effort": "high"}]
