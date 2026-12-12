"""The loop guard counts repeated tool calls within one run, never across runs.

``jarvis serve`` builds one agent and runs every request on it, sometimes on
several threads at once. A guard kept on the agent counted the same
``weather(when=tomorrow)`` from earlier requests and blocked the third one.
These tests drive every agent class that uses the guard with the Rust backend
and with the Python fallback.
"""

from __future__ import annotations

import json
import re
import threading
from typing import Any, Callable, Dict, List, Optional

import pytest

from openjarvis.agents.deep_research import DeepResearchAgent
from openjarvis.agents.loop_guard import LoopGuard, LoopGuardConfig
from openjarvis.agents.monitor_operative import MonitorOperativeAgent
from openjarvis.agents.native_react import NativeReActAgent
from openjarvis.agents.operative import OperativeAgent
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.events import EventBus, EventType
from openjarvis.core.types import Role, ToolResult
from openjarvis.engine._stubs import InferenceEngine
from openjarvis.tools._stubs import BaseTool, ToolSpec

# "ask 3 tomorrow": call weather(when="tomorrow") until the run holds three
# tool results, then answer.
_ASK = re.compile(r"^ask (\d+) (\w+)$")
_LOOP_GUARD = "Loop guard:"


class _ScriptedEngine(InferenceEngine):
    """A model that follows the ``ask N when`` script in the run's own messages.

    Each reply depends only on the messages of the run asking, so runs that
    share one agent (and this engine) each follow their own script.
    """

    engine_id = "scripted"

    def __init__(self, *, react: bool = False, calls_per_turn: int = 1) -> None:
        self._react = react
        self._calls_per_turn = calls_per_turn

    def generate(
        self,
        messages: list,
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kw: Any,
    ) -> Dict[str, Any]:
        wanted, when, done = 0, "", 0
        for message in messages:
            text = message.text.strip()
            if message.role == Role.USER:
                match = _ASK.match(text)
                if match:
                    wanted, when = int(match.group(1)), match.group(2)
                elif text.startswith("Observation:"):
                    done += 1
            elif message.role == Role.TOOL:
                done += 1
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        arguments = json.dumps({"when": when})
        if done >= wanted:
            content = "Final Answer: done" if self._react else "done"
            return {"content": content, "usage": usage, "finish_reason": "stop"}
        if self._react:
            content = f"Thought: check\nAction: weather\nAction Input: {arguments}"
            return {"content": content, "usage": usage, "finish_reason": "stop"}
        count = min(self._calls_per_turn, wanted - done)
        calls = [
            {"id": f"call_{done}_{i}", "name": "weather", "arguments": arguments}
            for i in range(count)
        ]
        return {
            "content": "",
            "tool_calls": calls,
            "usage": usage,
            "finish_reason": "tool_calls",
        }

    async def stream(self, messages: list, *, model: str, **kw: Any):
        yield self.generate(messages, model=model)["content"]

    def list_models(self) -> List[str]:
        return ["scripted"]

    def health(self) -> bool:
        return True


class _WeatherTool(BaseTool):
    tool_id = "weather"

    def __init__(self, on_call: Optional[Callable[[str], None]] = None) -> None:
        self._on_call = on_call

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="weather",
            description="Weather forecast.",
            parameters={
                "type": "object",
                "properties": {"when": {"type": "string"}},
            },
        )

    def execute(self, **params: Any) -> ToolResult:
        when = str(params.get("when", ""))
        if self._on_call is not None:
            self._on_call(when)
        return ToolResult(
            tool_name="weather", content=f"Forecast for {when}: dry.", success=True
        )


def _orchestrator(engine, tools, bus):
    return OrchestratorAgent(engine, "m", tools=tools, bus=bus, **_COMMON)


def _native_react(engine, tools, bus):
    return NativeReActAgent(engine, "m", tools=tools, bus=bus, **_COMMON)


def _operative(engine, tools, bus):
    return OperativeAgent(engine, "m", tools=tools, bus=bus, **_COMMON)


def _monitor_operative(engine, tools, bus):
    return MonitorOperativeAgent(engine, "m", tools=tools, bus=bus, **_COMMON)


def _deep_research(engine, tools, bus):
    return DeepResearchAgent(engine, "m", tools=tools, bus=bus, **_COMMON)


_COMMON: Dict[str, Any] = {"max_turns": 12, "temperature": 0.0, "max_tokens": 64}
_AGENTS = {
    "orchestrator": _orchestrator,
    "native_react": _native_react,
    "operative": _operative,
    "monitor_operative": _monitor_operative,
    "deep_research": _deep_research,
}


@pytest.fixture(params=["rust", "python"])
def backend(request, monkeypatch) -> str:
    """Run the test with the Rust guard, then with the pure-Python fallback."""
    if request.param == "rust":
        pytest.importorskip("openjarvis_rust")
    else:
        import openjarvis._rust_bridge as bridge

        def _no_rust():
            raise ImportError("openjarvis_rust is not available")

        monkeypatch.setattr(bridge, "get_rust_module", _no_rust)
    uses_rust = LoopGuard(LoopGuardConfig())._rust_impl is not None
    assert uses_rust == (request.param == "rust")
    return request.param


@pytest.fixture(params=sorted(_AGENTS))
def agent_name(request) -> str:
    return request.param


def _make_agent(name: str, tool: Optional[_WeatherTool] = None, **engine_kw):
    bus = EventBus(record_history=True)
    engine = _ScriptedEngine(react=name == "native_react", **engine_kw)
    agent = _AGENTS[name](engine, [tool or _WeatherTool()], bus)
    return agent, bus


def _outcomes(result) -> List[str]:
    return [
        "blocked" if r.content.startswith(_LOOP_GUARD) else "ran"
        for r in result.tool_results
    ]


def _triggered(bus: EventBus) -> int:
    return sum(1 for e in bus.history if e.event_type == EventType.LOOP_GUARD_TRIGGERED)


def _reference(whens: List[str]) -> tuple[List[str], int]:
    """What one fresh guard does with these calls: outcomes and flags raised."""
    bus = EventBus(record_history=True)
    guard = LoopGuard(LoopGuardConfig(), bus=bus)
    outcomes = []
    for when in whens:
        verdict = guard.check_call("weather", json.dumps({"when": when}))
        outcomes.append("blocked" if verdict.blocked else "ran")
    return outcomes, _triggered(bus)


def test_same_call_in_later_runs_is_never_flagged(backend, agent_name) -> None:
    agent, bus = _make_agent(agent_name)
    for _ in range(7):
        result = agent.run("ask 1 tomorrow")
        assert _outcomes(result) == ["ran"]
        assert result.content == "done"
    assert _triggered(bus) == 0


def test_repeats_within_one_run_are_still_warned_then_blocked(
    backend, agent_name
) -> None:
    agent, bus = _make_agent(agent_name)
    agent.run("ask 1 tomorrow")
    agent.run("ask 1 tomorrow")

    result = agent.run("ask 5 tomorrow")

    expected, flags = _reference(["tomorrow"] * 5)
    assert _outcomes(result) == expected
    assert _triggered(bus) == flags
    assert flags > 0
    if backend == "rust":
        # Second identical call warns (and runs), the third is blocked.
        assert expected == ["ran", "ran", "blocked", "blocked", "blocked"]
    else:
        # The fallback flags the fourth and fifth calls. Its reason text holds
        # the running count, so each flag is a first warning and the call runs.
        assert expected == ["ran"] * 5
        assert flags == 2


def test_each_run_starts_with_a_clean_guard_after_a_blocked_run(
    backend, agent_name
) -> None:
    agent, bus = _make_agent(agent_name)
    agent.run("ask 5 tomorrow")
    before = _triggered(bus)

    result = agent.run("ask 1 tomorrow")

    assert _outcomes(result) == ["ran"]
    assert _triggered(bus) == before


def test_concurrent_runs_do_not_share_guard_state(backend, agent_name) -> None:
    # Both runs make the same calls in lock step: each round, both runs have
    # checked their call before either goes on. A shared guard would count
    # both runs' calls together.
    rounds = 3
    barrier = threading.Barrier(2, timeout=5)

    def in_lock_step(_when: str) -> None:
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass

    agent, bus = _make_agent(agent_name, _WeatherTool(in_lock_step))
    results: Dict[str, Any] = {}

    def run(key: str) -> None:
        results[key] = agent.run(f"ask {rounds} tomorrow")

    threads = [threading.Thread(target=run, args=(k,)) for k in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert set(results) == {"a", "b"}

    expected, flags = _reference(["tomorrow"] * rounds)
    assert _outcomes(results["a"]) == expected
    assert _outcomes(results["b"]) == expected
    assert _triggered(bus) == 2 * flags


def test_a_run_starting_does_not_clear_a_run_in_progress(backend, agent_name) -> None:
    # Run A pauses inside its first tool call while run B goes from start to
    # finish on the same agent; A then repeats its call three more times.
    a_paused = threading.Event()
    b_done = threading.Event()
    first_call = threading.Lock()

    def pause_first_tomorrow(when: str) -> None:
        if when == "tomorrow" and first_call.acquire(blocking=False):
            a_paused.set()
            b_done.wait(timeout=10)

    agent, bus = _make_agent(agent_name, _WeatherTool(pause_first_tomorrow))
    results: Dict[str, Any] = {}
    thread_a = threading.Thread(
        target=lambda: results.update(a=agent.run("ask 4 tomorrow"))
    )
    thread_a.start()
    assert a_paused.wait(timeout=10)
    results["b"] = agent.run("ask 1 today")
    b_done.set()
    thread_a.join(timeout=60)

    expected_a, flags_a = _reference(["tomorrow"] * 4)
    expected_b, flags_b = _reference(["today"])
    assert _outcomes(results["a"]) == expected_a
    assert _outcomes(results["b"]) == expected_b
    assert _triggered(bus) == flags_a + flags_b


def test_parallel_tool_calls_in_one_turn_share_the_run_guard(backend) -> None:
    # The orchestrator checks parallel calls on worker threads; they must
    # still count against the run's guard.
    agent, bus = _make_agent("orchestrator", calls_per_turn=5)

    result = agent.run("ask 5 tomorrow")

    expected, flags = _reference(["tomorrow"] * 5)
    assert sorted(_outcomes(result)) == sorted(expected)
    assert _triggered(bus) == flags
    assert flags > 0


def test_context_compression_still_applies(agent_name) -> None:
    from openjarvis.agents._stubs import AgentContext
    from openjarvis.core.types import Message

    if agent_name == "monitor_operative":
        pytest.skip("monitor_operative does not compress its context")
    agent, _ = _make_agent(agent_name)
    seen: List[int] = []
    original = agent._engine.generate

    def counting(messages, **kw):
        seen.append(len(messages))
        return original(messages, **kw)

    agent._engine.generate = counting
    ctx = AgentContext()
    for i in range(150):
        role = Role.USER if i % 2 == 0 else Role.ASSISTANT
        ctx.conversation.add(Message(role=role, content=f"turn {i}"))

    result = agent.run("ask 1 tomorrow", context=ctx)

    assert _outcomes(result) == ["ran"]
    assert len(seen) == 2
    assert max(seen) <= LoopGuardConfig().max_context_messages
