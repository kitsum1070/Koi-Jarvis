"""A reply that asks for the same reminder twice sets one."""

from __future__ import annotations

import json

from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.run_control import RunControl, use_run
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


class _Engine:
    engine_id = "scripted"

    def __init__(self, *steps: list[dict] | str) -> None:
        self._steps = list(steps)
        self.seen: list[list] = []

    def generate(self, messages, **kwargs):
        self.seen.append(list(messages))
        step = self._steps.pop(0)
        if isinstance(step, str):
            return {"content": step, "tool_calls": [], "usage": {}}
        return {"content": "", "tool_calls": step, "usage": {}}


class _Reminder(BaseTool):
    tool_id = "reminder_set"

    def __init__(self) -> None:
        self.set: list[dict] = []

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="reminder_set",
            description="Sets a reminder",
            parameters={"type": "object", "properties": {}},
            required_capabilities=["memory:write"],
        )

    def execute(self, **params) -> ToolResult:
        self.set.append(params)
        text = f"Reminder #{len(self.set)} set for 20:23: {params['text']}"
        return ToolResult(tool_name="reminder_set", content=text, success=True)


def _call(number: int, text: str, when: str) -> dict:
    arguments = json.dumps({"text": text, "when": when}, ensure_ascii=False)
    return {"id": str(number), "name": "reminder_set", "arguments": arguments}


def _ask(*steps) -> tuple[_Reminder, _Engine, list[ToolResult]]:
    reminder, engine = _Reminder(), _Engine(*steps)
    agent = OrchestratorAgent(engine, "m", tools=[reminder])
    with use_run(RunControl()):
        result = agent.run("二十分鐘後提我熄爐")
    return reminder, engine, result.tool_results


def test_the_same_reminder_twice_in_one_step_is_set_once() -> None:
    twice = [_call(1, "熄爐", "in 20 minutes"), _call(2, "熄爐", "in 20 minutes")]
    reminder, engine, results = _ask(twice, "好，20:23 提你熄爐。")

    assert reminder.set == [{"text": "熄爐", "when": "in 20 minutes"}]
    # The model is told the same for both, so it does not try a third time.
    told = [m.content for m in engine.seen[1] if m.role == "tool"]
    assert told == ["Reminder #1 set for 20:23: 熄爐"] * 2
    assert [r.success for r in results] == [True, True]


def test_the_same_reminder_in_two_steps_is_set_once() -> None:
    again = [_call(1, "熄爐", "in 20 minutes")]
    reminder, _engine, _results = _ask(again, again, "好，20:23 提你熄爐。")
    assert len(reminder.set) == 1


def test_two_reminders_in_one_reply_are_both_set() -> None:
    both = [_call(1, "熄爐", "in 20 minutes"), _call(2, "收衫", "in 30 minutes")]
    reminder, _engine, _results = _ask(both, "好，兩個提醒都設好了。")
    # Calls made together run at the same time, so either may be done first.
    assert sorted(r["text"] for r in reminder.set) == sorted(["熄爐", "收衫"])
