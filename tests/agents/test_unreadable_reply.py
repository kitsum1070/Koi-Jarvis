"""A reply that cannot be finished says what its tools have already done."""

from __future__ import annotations

import httpx
import pytest

from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.run_control import RunControl, use_run
from openjarvis.core.types import ToolResult
from openjarvis.engine.ollama import OllamaEngine
from openjarvis.tools._stubs import BaseTool, ToolSpec

respx = pytest.importorskip("respx")

REMINDER = "Reminder #1 set for 09:00 tomorrow (Thu 24 Dec): call mum."


class _Reminder(BaseTool):
    tool_id = "reminder_set"

    def __init__(self) -> None:
        self.calls = 0

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="reminder_set",
            description="Sets a reminder",
            parameters={"type": "object", "properties": {}},
            required_capabilities=["memory:write"],
        )

    def execute(self, **params) -> ToolResult:
        self.calls += 1
        return ToolResult(tool_name="reminder_set", content=REMINDER, success=True)


def _unreadable() -> httpx.Response:
    return httpx.Response(
        500, json={"error": "XML syntax error on line 4: unexpected EOF"}
    )


def _sets_a_reminder() -> httpx.Response:
    call = {"function": {"name": "reminder_set", "arguments": {}}}
    message = {"role": "assistant", "content": "", "tool_calls": [call]}
    return httpx.Response(200, json={"message": message, "done": True})


def _ask(*replies: httpx.Response) -> tuple[str, int, int]:
    """The error the user is shown, the requests sent and the reminders set."""
    reminder = _Reminder()
    agent = OrchestratorAgent(
        OllamaEngine(host="http://testhost:11434"),
        "m",
        tools=[reminder],
        temperature=0.0,
        max_tokens=50,
    )
    with respx.mock:
        route = respx.post("http://testhost:11434/api/chat").mock(
            side_effect=list(replies)
        )
        with use_run(RunControl()), pytest.raises(RuntimeError) as failed:
            agent.run("Remind me to call mum tomorrow at 9 and add milk to my list")
    return str(failed.value), route.call_count, reminder.calls


def test_a_reminder_set_before_the_failure_is_named() -> None:
    told, requests, reminders = _ask(_sets_a_reminder(), _unreadable(), _unreadable())

    assert (requests, reminders) == (3, 1)
    assert f"this was already done:\n\n- {REMINDER}" in told
    assert "leave that part out" in told
    assert "Nothing was done" not in told


def test_a_failure_before_any_tool_says_nothing_was_done() -> None:
    told, requests, reminders = _ask(_unreadable(), _unreadable())

    assert (requests, reminders) == (2, 0)
    assert "Nothing was done. Please send your message again." in told
