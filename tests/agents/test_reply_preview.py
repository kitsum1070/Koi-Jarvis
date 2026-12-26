"""The reply shown while it is written never says more than the finished one."""

from __future__ import annotations

import dataclasses
import json

import pytest

from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.reply_text import text_listener
from openjarvis.core.run_control import RunControl, use_run
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


class _Engine:
    """Writes each scripted step piece by piece, as a streaming engine does."""

    engine_id = "scripted"

    def __init__(self, *steps: tuple[list[str], list[dict]] | list[str]) -> None:
        self._steps = [
            step if isinstance(step, tuple) else (step, []) for step in steps
        ]

    def generate(self, messages, **kwargs):
        pieces, tool_calls = self._steps.pop(0)
        listener = text_listener()
        for piece in pieces:
            if listener is not None:
                listener(piece)
        return {"content": "".join(pieces), "tool_calls": tool_calls, "usage": {}}


class _Music(BaseTool):
    tool_id = "play_music"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="play_music",
            description="Plays music",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, **params) -> ToolResult:
        assert text_listener() is None, "a tool's own model calls are not the reply"
        return ToolResult(tool_name="play_music", content="Playing.", success=True)


_PLAY = [{"id": "1", "name": "play_music", "arguments": json.dumps({})}]


def _run(engine, *, preview: bool = True) -> tuple[str, list[tuple[str, dict]]]:
    events: list[tuple[str, dict]] = []
    run = RunControl(lambda name, data: events.append((name, data)), preview=preview)
    agent = OrchestratorAgent(
        engine, "m", tools=[_Music()], temperature=0.0, max_tokens=50
    )
    with use_run(run):
        result = agent.run("tell me something about music")
    return result.content, [e for e in events if e[0].startswith("reply")]


def _on_screen(events) -> list[str]:
    """What the preview showed after each event."""
    shown, text = [], ""
    for name, data in events:
        text = "" if name == "reply_withdrawn" else text + data["text"]
        shown.append(text)
    return shown


def test_words_appear_as_they_are_written():
    content, events = _run(_Engine(["Mu", "sic is ", "fun", "."]))

    assert content == "Music is fun."
    assert _on_screen(events) == ["Music is "]


def test_text_without_spaces_between_words_appears_at_once():
    _, events = _run(_Engine(["音樂", "很好聽", "。"]))

    assert _on_screen(events) == ["音樂", "音樂很好聽", "音樂很好聽。"]


def test_nothing_is_shown_to_a_client_that_did_not_ask():
    assert _run(_Engine(["Music is ", "fun."]), preview=False)[1] == []


def test_words_before_a_tool_call_are_taken_back():
    content, events = _run(
        _Engine((["One moment ", "please."], _PLAY), ["It ", "plays."])
    )

    assert content == "It plays."
    assert _on_screen(events) == ["One moment ", "", "It "]


def test_a_claim_that_nothing_backs_is_never_shown():
    content, events = _run(
        _Engine(
            ["Sure! ", "I've ", "started ", "the ", "music."],
            ["Shall I play ", "something?"],
        )
    )

    assert content == "Shall I play something?"
    assert _on_screen(events) == ["Sure! ", "Sure! I've ", "", "Shall I play "]


def test_the_same_words_are_shown_once_a_tool_backs_them():
    _, events = _run(_Engine(([], _PLAY), ["I've started ", "the music."]))

    assert _on_screen(events) == ["I've started ", "I've started the "]


@pytest.mark.parametrize(
    "pieces",
    [
        ["<thi", "nk>The user ", "wants</th", "ink>\n\nMusic ", "is fun."],
        ["The user wants</think>", "Music ", "is fun."],
    ],
)
def test_reasoning_is_not_shown(pieces):
    content, events = _run(_Engine(pieces))

    assert content == "Music is fun."
    assert _on_screen(events)[-1] == "Music is "
    assert not any("think" in text or "<" in text for text in _on_screen(events))


def test_a_refused_tool_does_not_back_a_claim():
    """With a picture, a tool nobody asked for is refused, so nothing was done."""

    class _Notes(_Music):
        @property
        def spec(self) -> ToolSpec:
            return dataclasses.replace(
                super().spec, required_capabilities=["memory:write"]
            )

    engine = _Engine(
        ([], _PLAY),
        ["It says no. ", "I've added ", "it to your list."],
        ["It says ", "no."],
    )
    events: list[tuple[str, dict]] = []
    run = RunControl(lambda name, data: events.append((name, data)), preview=True)
    agent = OrchestratorAgent(engine, "m", tools=[_Notes()])
    with use_run(run):
        result = agent.run("What does it say?", AgentContext(images=["aGk="]))

    assert result.content == "It says no."
    shown = _on_screen([e for e in events if e[0].startswith("reply")])
    assert not any("added" in text for text in shown)


def test_the_start_read_ahead_is_the_start_a_first_message_sends():
    seen = []

    class _Recorder(_Engine):
        def generate(self, messages, **kwargs):
            seen.append((messages, kwargs["tools"]))
            return super().generate(messages, **kwargs)

    agent = OrchestratorAgent(_Recorder(["Hi."]), "m", tools=[_Music()])
    messages, tools = agent.opening_prompt()
    agent.run("Name one planet")

    [(asked, asked_tools)] = seen
    assert tools == asked_tools
    assert [m.role for m in messages] == [m.role for m in asked]
    assert messages[0].content == asked[0].content
    assert OrchestratorAgent(_Engine(), "m").opening_prompt() is None
