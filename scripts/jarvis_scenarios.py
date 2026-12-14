"""Replay real conversations against the real local model and check what Jarvis does.

Unit tests use mock engines, so they cannot tell whether the local model
actually calls a tool for "vc" or just says it did. This script builds the
served agent the way ``jarvis serve`` does (same config, model, system prompt,
SOUL.md/USER.md and tool definitions), but every tool is replaced by a fake
that records the call and returns a canned result. Nothing is started, added
or searched for real, and the running Jarvis server is not touched; only
Ollama is used.

Each scenario runs several times because the model samples. A scenario passes
only if every run passes.

Usage (from the repo root):

    .venv\\Scripts\\python.exe scripts\\jarvis_scenarios.py
    .venv\\Scripts\\python.exe scripts\\jarvis_scenarios.py --runs 5 -k voice
    .venv\\Scripts\\python.exe scripts\\jarvis_scenarios.py --show

Scenarios live in ``scripts/jarvis_scenarios.toml``. When Jarvis gets
something wrong, add the conversation there first, watch it fail, then fix.
The keys of a scenario are listed at the top of that file.

``expect_args`` checks what the tools were called with, keyed by tool name::

    expect_args = { quick_list_add = { title = "cook dinner", list = ["", "=tasks"] } }

Some call of each named tool must match every listed argument. A text value
must appear in the argument, ignoring case; a value starting with ``=`` must
be the whole argument, ignoring case and extra spaces (``"=tasks"`` rejects
``"task list"``); ``""`` means the argument is absent or blank; a list accepts
any one of its values. Whether the tool was called at all is checked by
``expect_tools``, not here.
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomllib

from openjarvis.agents import reply_evidence
from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.orchestrator import claims_unbacked_action
from openjarvis.core.types import Conversation, Message, Role, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

HERE = Path(__file__).resolve().parent
DEFAULT_FILE = HERE / "jarvis_scenarios.toml"
DEFAULT_RESULT = "Done."


class FakeTool(BaseTool):
    """A tool with the real definition that only records its calls."""

    def __init__(self, spec: ToolSpec, calls: list, results: dict[str, str]):
        self._spec = spec
        self.tool_id = spec.name
        self._calls = calls
        self._results = results

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def execute(self, **params: Any) -> ToolResult:
        self._calls.append((self._spec.name, params))
        return ToolResult(
            tool_name=self._spec.name,
            content=self._results.get(self._spec.name, DEFAULT_RESULT),
            success=True,
        )


@dataclass
class Scenario:
    name: str
    say: str
    history: list[tuple[str, str]] = field(default_factory=list)
    # User messages sent (and answered for real) before `say`.
    lead_up: list[str] = field(default_factory=list)
    expect_tools: list[str] = field(default_factory=list)
    any_of_tools: list[str] = field(default_factory=list)
    forbid_tools: list[str] = field(default_factory=list)
    no_tools: bool = False
    expect_text: list[str] = field(default_factory=list)
    forbid_text: list[str] = field(default_factory=list)
    # {tool: {argument: wanted}}: some call of the tool matches every
    # argument; see arg_matches for what a wanted value means.
    expect_args: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Canned results for this scenario only, over the file's [tool_results].
    tool_results: dict[str, str] = field(default_factory=dict)
    # How many times `say` is sent to the same agent, each time as a new
    # request on the same starting conversation, the way the server runs
    # every request on one agent. Every reply is checked.
    repeat: int = 1


def places_from(config: Any) -> dict[str, str]:
    """``{home}`` and ``{home_city}`` from the weather tool's default location."""
    home = str(config.tools.weather.default_location or "").strip()
    home = home or "Bristol, United Kingdom"
    return {"{home}": home, "{home_city}": home.split(",")[0].strip()}


def _fill(value: Any, places: dict[str, str]) -> Any:
    if isinstance(value, str):
        for key, text in places.items():
            value = value.replace(key, text)
        return value
    if isinstance(value, list):
        return [_fill(item, places) for item in value]
    if isinstance(value, dict):
        return {key: _fill(item, places) for key, item in value.items()}
    return value


def load(
    path: Path, places: dict[str, str] | None = None
) -> tuple[list[Scenario], dict[str, str]]:
    data = _fill(tomllib.loads(path.read_text(encoding="utf-8")), places or {})
    results = {str(k): str(v) for k, v in data.get("tool_results", {}).items()}
    scenarios = []
    for raw in data.get("scenario", []):
        raw = dict(raw)
        raw["history"] = [tuple(pair) for pair in raw.get("history", [])]
        scenarios.append(Scenario(**raw))
    return scenarios, results


def real_tool_specs(config: Any) -> list[ToolSpec]:
    """The definitions of the tools ``jarvis serve`` would give the agent."""
    import openjarvis.tools  # noqa: F401  (registers the tools)
    from openjarvis.agents.tool_resolver import _MEMORY_TOOLS
    from openjarvis.cli.serve import _resolve_allowed_tools
    from openjarvis.core.registry import ToolRegistry
    from openjarvis.tools._paths import file_tool_kwargs

    allowed, _ = _resolve_allowed_tools(config)
    specs = []
    for name in ToolRegistry.keys():
        if name not in allowed:
            continue
        cls = ToolRegistry.get(name)
        if isinstance(cls, BaseTool):
            specs.append(cls.spec)
            continue
        if not (isinstance(cls, type) and issubclass(cls, BaseTool)):
            continue
        tool = (
            cls(backend=None)
            if name in _MEMORY_TOOLS
            else cls(**file_tool_kwargs(name, config))
        )
        specs.append(tool.spec)
    return specs


def build_agent(config: Any, model: str, engine: Any, tools: list[BaseTool]):
    """An agent built like the one in ``jarvis serve``, with *tools*."""
    import openjarvis.agents  # noqa: F401
    from openjarvis.core.registry import AgentRegistry

    agent_cls = AgentRegistry.get(config.server.agent)
    kwargs: dict[str, Any] = {
        "tools": tools,
        "max_turns": config.agent.max_turns,
        "agent_id": config.server.agent,
    }
    if "prompt_builder" in inspect.signature(agent_cls.__init__).parameters:
        from openjarvis.prompt.builder import SystemPromptBuilder

        kwargs["prompt_builder"] = SystemPromptBuilder(
            agent_template=config.agent.default_system_prompt or "",
            memory_files_config=config.memory_files,
            system_prompt_config=config.system_prompt,
        )
    return agent_cls(engine, model, **kwargs)


def arg_matches(value: Any, wanted: Any) -> bool:
    """Whether one tool argument satisfies one ``expect_args`` value.

    *wanted* is text the argument must contain (case-insensitive), ``=text``
    for text the whole argument must equal (case and extra spaces ignored),
    ``""`` for an argument that is absent or blank, or a list of such
    alternatives.
    """
    if isinstance(wanted, list):
        return any(arg_matches(value, option) for option in wanted)
    have = "" if value is None else " ".join(str(value).split()).lower()
    want = " ".join(str(wanted).split()).lower()
    if want.startswith("="):
        return have == want[1:].strip()
    if not want:
        return not have
    return want in have


def check(
    sc: Scenario, called: list[str], reply: str, calls: list | None = None
) -> list[str]:
    problems = []
    for tool, wanted in sc.expect_args.items():
        args_seen = [args for name, args in (calls or []) if name == tool]
        if not args_seen:
            continue  # "did not call" is reported below when expected
        if not any(
            all(arg_matches(args.get(key), want) for key, want in wanted.items())
            for args in args_seen
        ):
            problems.append(f"{tool} arguments {args_seen} lack {wanted}")
    for name in sc.expect_tools:
        if name not in called:
            problems.append(f"did not call {name}")
    if sc.any_of_tools and not set(sc.any_of_tools) & set(called):
        problems.append(f"called none of {', '.join(sc.any_of_tools)}")
    for name in sc.forbid_tools:
        if name in called:
            problems.append(f"called {name}")
    if sc.no_tools and called:
        problems.append(f"called {', '.join(called)} but should answer directly")
    if not [n for n in called if n != "think"] and claims_unbacked_action(reply):
        problems.append("claims an action without calling a tool")
    low = reply.lower()
    for text in sc.expect_text:
        if text.lower() not in low:
            problems.append(f"reply lacks {text!r}")
    for text in sc.forbid_text:
        if text.lower() in low:
            problems.append(f"reply contains {text!r}")
    if not reply.strip():
        problems.append("empty reply")
    return problems


def _copy(conversation: Conversation) -> Conversation:
    """The same messages in a new conversation, so no request changes the next."""
    return Conversation(
        messages=list(conversation.messages),
        max_messages=conversation.max_messages,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--file", type=Path, default=DEFAULT_FILE)
    ap.add_argument("--runs", type=int, default=3, help="runs per scenario")
    ap.add_argument("-k", default="", help="only scenarios whose name contains this")
    ap.add_argument("--model", default="", help="override the configured model")
    ap.add_argument("--show", action="store_true", help="print every reply")
    ap.add_argument(
        "--no-guard",
        action="store_true",
        help="turn off the agent's check for claimed but missing tool calls",
    )
    args = ap.parse_args()
    if args.no_guard:
        import openjarvis.agents.orchestrator as orchestrator

        orchestrator.claims_unbacked_action = lambda text: False

    from openjarvis.core.config import load_config
    from openjarvis.engine import get_engine

    config = load_config()
    model = args.model or config.server.model or config.intelligence.default_model
    resolved = get_engine(config, config.engine.default, model=model)
    if resolved is None:
        print("No inference engine is reachable (is Ollama running?).")
        return 2
    _, engine = resolved

    scenarios, results = load(args.file, places_from(config))
    if args.k:
        scenarios = [s for s in scenarios if args.k.lower() in s.name.lower()]
    specs = real_tool_specs(config)
    print(
        f"Model {model}, {len(specs)} tools, {len(scenarios)} scenarios x {args.runs}"
    )

    failed = 0
    for sc in scenarios:
        bad_runs: list[str] = []
        took = []
        for run in range(args.runs):
            calls: list = []
            tools = [FakeTool(s, calls, {**results, **sc.tool_results}) for s in specs]
            agent = build_agent(config, model, engine, tools)
            reply_evidence.clear()
            ctx = AgentContext()
            for role, content in sc.history:
                ctx.conversation.add(Message(role=Role(role), content=content))
            # Earlier turns run for real, so their replies carry tool evidence
            # into the checked turn the way they do in the server.
            for said in sc.lead_up:
                earlier = agent.run(said, context=ctx)
                ctx.conversation.add(Message(role=Role.USER, content=said))
                ctx.conversation.add(
                    Message(role=Role.ASSISTANT, content=earlier.content)
                )
            run_problems: list[str] = []
            for request in range(max(sc.repeat, 1)):
                label = f"run {run + 1}"
                if sc.repeat > 1:
                    label += f" request {request + 1}"
                calls.clear()
                start = time.monotonic()
                result = agent.run(
                    sc.say, context=AgentContext(conversation=_copy(ctx.conversation))
                )
                took.append(time.monotonic() - start)
                called = [name for name, _ in calls]
                problems = check(sc, called, result.content, calls)
                if args.show or problems:
                    tools_note = (
                        ", ".join(
                            f"{name}({json.dumps(a, ensure_ascii=False)})"
                            if a
                            else name
                            for name, a in calls
                        )
                        or "no tools"
                    )
                    print(f"    {label} [{tools_note}] {result.content[:300]!r}")
                if problems:
                    prefix = f"request {request + 1}: " if sc.repeat > 1 else ""
                    run_problems.append(prefix + "; ".join(problems))
            if run_problems:
                bad_runs.append(f"run {run + 1}: " + " | ".join(run_problems))
        mark = "PASS" if not bad_runs else "FAIL"
        avg = sum(took) / len(took)
        passed = args.runs - len(bad_runs)
        print(f"{mark}  {sc.name}  ({passed}/{args.runs}, {avg:.1f} s)")
        for line in bad_runs:
            print(f"      {line}")
        failed += bool(bad_runs)
    print(f"\n{len(scenarios) - failed}/{len(scenarios)} scenarios passed every run")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
