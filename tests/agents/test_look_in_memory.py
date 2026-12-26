"""A list or calendar that was read points the model to memory as well."""

from __future__ import annotations

import json

import pytest

from openjarvis.agents import reply_evidence
from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.orchestrator import _LOOK_IN_MEMORY, OrchestratorAgent
from openjarvis.core.types import Conversation, Message, Role, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

ASK = "我之前記低份論文幾時交？"
LIST = "Tasks\n#1 cook dinner at 1630"
NOTE = "[notes] 論文大綱要喺1月15號前交俾導師"


@pytest.fixture(autouse=True)
def _nothing_remembered():
    reply_evidence.clear()
    yield
    reply_evidence.clear()


class _Tool(BaseTool):
    def __init__(self, name: str, text: str, success: bool = True) -> None:
        self._name, self._text, self._success = name, text, success

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name=self._name, description="", parameters={})

    def execute(self, **params) -> ToolResult:
        return ToolResult(
            tool_name=self._name, content=self._text, success=self._success
        )


class _Engine:
    """Each step is the names of the tools to call together, or the reply."""

    engine_id = "scripted"

    def __init__(self, *steps: list[str] | str) -> None:
        self._steps = list(steps)
        self.seen: list[Message] = []

    def generate(self, messages, **kwargs):
        self.seen = list(messages)
        step = self._steps.pop(0)
        if isinstance(step, str):
            return {"content": step, "tool_calls": [], "usage": {}}
        calls = [
            {"id": f"{name}_{len(messages)}", "name": name, "arguments": json.dumps({})}
            for name in step
        ]
        return {"content": "", "tool_calls": calls, "usage": {}}


def _read(*steps, without: str = "", failing: str = "") -> dict[str, str]:
    """What the model read of each tool before its reply."""
    texts = {
        "quick_list_show": LIST,
        "google_calendar_events": "Nothing planned.",
        "memory_search": NOTE,
        "weather": "Dry.",
    }
    tools = [_Tool(n, t, n != failing) for n, t in texts.items() if n != without]
    engine = _Engine(*steps, "1月15號。")
    agent = OrchestratorAgent(engine, "m", tools=tools, quick_commands=False)
    agent.run(ASK)
    return {m.name: m.content for m in engine.seen if m.role == Role.TOOL}


@pytest.mark.parametrize("place", ["quick_list_show", "google_calendar_events"])
def test_a_list_or_calendar_points_to_memory(place: str) -> None:
    assert _read([place])[place].endswith(f"\n\n{_LOOK_IN_MEMORY}")


def test_two_places_read_together_both_point_to_memory() -> None:
    read = _read(["quick_list_show", "google_calendar_events"])
    assert all(text.endswith(_LOOK_IN_MEMORY) for text in read.values())


@pytest.mark.parametrize(
    "steps",
    [
        [["memory_search"], ["quick_list_show"]],
        [["quick_list_show", "memory_search"]],
    ],
)
def test_not_when_memory_is_searched_already(steps) -> None:
    assert _read(*steps) == {"quick_list_show": LIST, "memory_search": NOTE}


def test_not_without_the_memory_tool() -> None:
    assert _read(["quick_list_show"], without="memory_search") == {
        "quick_list_show": LIST
    }


def test_not_under_other_tools_or_a_failure() -> None:
    assert _read(["weather"]) == {"weather": "Dry."}
    assert _read(["quick_list_show"], failing="quick_list_show") == {
        "quick_list_show": LIST
    }


def test_the_line_is_for_the_model_only() -> None:
    tool = _Tool("quick_list_show", LIST)
    memory = _Tool("memory_search", NOTE)
    engine = _Engine(["quick_list_show"], "冇。")
    agent = OrchestratorAgent(engine, "m", tools=[tool, memory], quick_commands=False)
    result = agent.run(ASK)
    assert [r.content for r in result.tool_results] == [LIST]
    assert result.content == "冇。"


def _asked(*steps: list[str] | str) -> tuple[OrchestratorAgent, _Engine, str]:
    tools = [_Tool("quick_list_show", LIST), _Tool("memory_search", NOTE)]
    engine = _Engine(*steps)
    agent = OrchestratorAgent(engine, "m", tools=tools, quick_commands=False)
    return agent, engine, agent.run(ASK).content


def test_the_line_is_gone_in_the_next_message() -> None:
    agent, engine, reply = _asked(["quick_list_show"], "冇寫低。", "唔使客氣。")
    assert _LOOK_IN_MEMORY in engine.seen[-1].content

    chat = Conversation(
        messages=[
            Message(role=Role.USER, content=ASK),
            Message(role=Role.ASSISTANT, content=reply),
        ]
    )
    agent.run("咁我自己搵下", AgentContext(conversation=chat))
    # The list that was read is still there, without the line.
    assert [m.content for m in engine.seen if m.role == Role.TOOL] == [LIST]
    assert not any(_LOOK_IN_MEMORY in m.text for m in engine.seen)


@pytest.mark.parametrize(
    "reply", [f"清單冇。\n\n{_LOOK_IN_MEMORY}", f"清單冇。{_LOOK_IN_MEMORY}"]
)
def test_a_reply_that_copies_the_line_is_shown_without_it(reply: str) -> None:
    assert _asked(["quick_list_show"], reply)[2] == "清單冇。"
