"""A reply that ends by announcing another try, with no call behind it."""

import pytest

from openjarvis.agents import orchestrator
from openjarvis.agents._stubs import AgentContext
from openjarvis.core.types import ToolResult
from tests.agents.test_tool_requests import _agent, _call, _step

FAILED = ToolResult(
    tool_name="reminder_set", content="I can't read that time.", success=False
)


def _asked(monkeypatch, *steps, fails=1):
    """What runs when the first *fails* calls come back with an error."""
    ran = []
    agent, engine = _agent(list(steps), ran)
    execute = agent._executor.execute
    left = [FAILED] * fails

    monkeypatch.setattr(
        agent._executor, "execute", lambda call: left.pop() if left else execute(call)
    )
    return agent.run("聽日下晝三點提我打俾阿媽", AgentContext()), ran, engine


@pytest.mark.parametrize(
    "reply",
    [
        "I'm getting an error from the reminder tool. Let me try a simpler time:",
        "工具出錯。讓我再試一次：",
    ],
)
def test_the_model_is_asked_once_for_the_call_it_announced(monkeypatch, reply):
    result, ran, engine = _asked(
        monkeypatch,
        _step("", _call("reminder_set", text="Call mum", when="聽日三點")),
        _step(reply),
        _step("", _call("reminder_set", text="Call mum", when="tomorrow 3pm")),
        _step("It is set."),
    )

    assert [given["when"] for _, given in ran] == ["tomorrow 3pm"]
    assert result.content == "It is set."
    assert engine.generate.call_count == 4


def test_what_may_have_been_sent_is_not_tried_again():
    ran = []
    send = _call("channel_send", channel="telegram", conversation_id="1", content="hi")
    agent, engine = _agent(
        [_step("", send), _step("It timed out. Let me try again:"), _step("", send)],
        ran,
    )
    execute = agent._executor.execute

    def times_out(call):
        execute(call)
        return ToolResult(tool_name=call.name, content="Timed out", success=False)

    agent._executor.execute = times_out
    agent.run("tell Sam on telegram hi", AgentContext())
    assert len(ran) == 1 and engine.generate.call_count == 2


@pytest.mark.parametrize(
    ("text", "announces"),
    [
        ("Let me check if there's already a reminder set:", True),
        ("我再試一次：", True),
        ("Let me know if you want more.", False),
        ("Here is what it says:\n- one", False),
        ("The list has two things: milk and eggs.", False),
        ("I'll be brief. The list:", False),
    ],
)
def test_what_announces_a_call(text, announces):
    assert (orchestrator._ANNOUNCES_RE.search(text) is not None) == announces
