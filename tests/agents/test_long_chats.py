"""The orchestrator with chats and texts that the model has no room for."""

from __future__ import annotations

import pytest

from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.context_fit import total_tokens
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.types import Conversation, Message, Role, ToolResult
from openjarvis.engine._base import EngineContextLengthError
from openjarvis.tools._stubs import BaseTool, ToolSpec
from tests.agents.fake_engine import FakeEngine

FACT = "The committee agreed on several small changes to the reading list. "
TOO_LONG = EngineContextLengthError("exceeds the available context size")


class SmallEngine(FakeEngine):
    """An engine that remembers what it was sent and knows its window."""

    def __init__(self, responses, window=4096):
        super().__init__(responses)
        self._window = window
        self.sent: list[list[Message]] = []

    def generate(self, messages, **kwargs):
        self.sent.append(list(messages))
        return super().generate(messages, **kwargs)

    def context_window(self, model):
        return self._window


class ReadTool(BaseTool):
    tool_id = "file_read"

    @property
    def spec(self):
        return ToolSpec(name="file_read", description="Read a file.")

    def execute(self, **params):
        return ToolResult("file_read", FACT * 2000, success=True)


def long_chat(turns=60) -> AgentContext:
    messages = [Message(role=Role.SYSTEM, content="You are Koi.")]
    for turn in range(turns):
        messages.append(Message(role=Role.USER, content=f"Question {turn}"))
        messages.append(Message(role=Role.ASSISTANT, content=FACT * 5))
    return AgentContext(conversation=Conversation(messages=messages))


def test_a_long_chat_keeps_its_instructions_and_its_end():
    engine = SmallEngine([{"content": "Yes."}])
    result = OrchestratorAgent(engine, "m").run("Is that so?", context=long_chat())
    assert result.content == "Yes."
    (sent,) = engine.sent
    assert total_tokens(sent) < 4096
    assert "You are Koi." in sent[0].content
    assert sent[-1].content == "Is that so?"


def test_a_long_file_is_shortened_for_the_model_only():
    call = {"id": "1", "name": "file_read", "arguments": "{}"}
    engine = SmallEngine([{"tool_calls": [call]}, {"content": "It is about lists."}])
    agent = OrchestratorAgent(engine, "m", tools=[ReadTool()])
    result = agent.run("What does notes.txt say?")
    assert result.content == "It is about lists."
    assert result.tool_results[0].content == FACT * 2000
    assert total_tokens(engine.sent[1]) < 4096
    assert "is left out here" in engine.sent[1][-1].content


@pytest.mark.parametrize(
    ("text", "note"),
    [
        (FACT * 2000, "Your message was too long"),
        ("委員會同意。" * 3000, "你的訊息太長"),
    ],
)
def test_the_user_is_told_when_their_message_was_cut(text, note):
    engine = SmallEngine([{"content": "A summary."}])
    result = OrchestratorAgent(engine, "m").run(f"Summarise: {text}")
    assert result.content.startswith("A summary.\n\n")
    assert note in result.content


def test_a_refusal_is_tried_again_with_less():
    engine = SmallEngine([{"raise": TOO_LONG}, {"content": "Yes."}], window=None)
    result = OrchestratorAgent(engine, "m").run("Is that so?", context=long_chat())
    assert result.content == "Yes."
    first, second = engine.sent
    assert len(second) < len(first)


def test_it_gives_up_after_a_few_refusals():
    engine = SmallEngine([{"raise": TOO_LONG}])
    with pytest.raises(EngineContextLengthError):
        OrchestratorAgent(engine, "m").run("Is that so?", context=long_chat())
    assert len(engine.sent) == 3
