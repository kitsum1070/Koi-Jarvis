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
import base64
import inspect
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import tomllib

from openjarvis.agents import held_calls, reply_evidence, tool_requests
from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.orchestrator import claims_unbacked_action
from openjarvis.core.types import Conversation, Document, Message, Role, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.storage import readers

HERE = Path(__file__).resolve().parent
DEFAULT_FILE = HERE / "jarvis_scenarios.toml"
DEFAULT_RESULT = "Done."


class FakeTool(BaseTool):
    """A tool with the real definition that only records its calls."""

    def __init__(
        self, spec: ToolSpec, calls: list, results: dict[str, str], fails: bool = False
    ):
        self._spec = spec
        self.tool_id = spec.name
        self._calls = calls
        self._results = results
        self._fails = fails

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def execute(self, **params: Any) -> ToolResult:
        self._calls.append((self._spec.name, params))
        return ToolResult(
            tool_name=self._spec.name,
            content=self._results.get(self._spec.name, DEFAULT_RESULT),
            success=not self._fails,
        )

    def known_as(self, **params: Any) -> str:
        """The entry or reminder with a number, as the stand-in lists show it."""
        if self._spec.name.startswith("quick_list") and "number" in params:
            listed = self._results.get("quick_list_show", "")
            found = re.search(rf"^#{params['number']} (.+)$", listed, re.MULTILINE)
        elif self._spec.name == "reminder_cancel":
            number = str(params.get("reminder", "")).lstrip("#")
            listed = self._results.get("reminder_list", "")
            found = re.search(rf"#{re.escape(number)} [^:\n]*: (.+)$", listed, re.M)
        else:
            return ""
        return found.group(1) if found else ""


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
    # Tools whose result above is a refusal.
    refused_tools: list[str] = field(default_factory=list)
    # How many times `say` is sent to the same agent, each time as a new
    # request on the same starting conversation, the way the server runs
    # every request on one agent. Every reply is checked.
    repeat: int = 1
    # Files sent as pictures with `say`, in base64 once loaded.
    pictures: list[str] = field(default_factory=list)
    # Files attached to `say`, read the way Chat reads them, or to the first
    # message of `history` with `documents_earlier`.
    documents: list[Document] = field(default_factory=list)
    documents_earlier: bool = False
    # Jarvis was restarted after `history`, so it no longer knows its replies
    # there. Otherwise they count as given a moment ago, with no tool behind them.
    restarted: bool = False
    # The time the model is told, as "2026-12-22 20:03". Without it, the real one.
    now: str = ""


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


_FILLER = (
    "The library opens at nine on weekdays.",
    "Two buses stop outside the main gate.",
    "The garden was planted with roses and lavender.",
    "Most visitors arrive in the late morning.",
    "A new roof was built after the storm.",
    "The cafe sells soup, bread and tea.",
    "Volunteers sort the books every Tuesday.",
)


def _with_filler(text: str) -> str:
    """*text* with ``{filler 500}`` replaced by about 500 words of nothing much."""

    def filler(match: re.Match[str]) -> str:
        words = 0
        sentences = []
        while words < int(match.group(1)):
            sentences.append(_FILLER[len(sentences) % len(_FILLER)])
            words += len(sentences[-1].split())
        return " ".join(sentences)

    return re.sub(r"\{filler (\d+)\}", filler, text)


def _attached(path: Path) -> Document:
    text = readers.read_bytes(path.name, path.read_bytes(), number_pages=True)
    return Document(path.name, _with_filler(text.strip()))


def load(
    path: Path, places: dict[str, str] | None = None
) -> tuple[list[Scenario], dict[str, str]]:
    data = _fill(tomllib.loads(path.read_text(encoding="utf-8")), places or {})
    results = {str(k): str(v) for k, v in data.get("tool_results", {}).items()}
    scenarios = []
    for raw in data.get("scenario", []):
        raw = dict(raw)
        raw["history"] = [
            (role, _with_filler(text)) for role, text in raw.get("history", [])
        ]
        raw["say"] = _with_filler(raw["say"])
        raw["pictures"] = [
            base64.b64encode((path.parent / name).read_bytes()).decode()
            for name in raw.get("pictures", [])
        ]
        raw["documents"] = [
            _attached(path.parent / name) for name in raw.get("documents", [])
        ]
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


def build_agent(
    config: Any, model: str, engine: Any, tools: list[BaseTool], now: str = ""
):
    """An agent built like the one in ``jarvis serve``, with *tools*.

    The prompt gives *now* as the time, if it is set.
    """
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

        builder = SystemPromptBuilder(
            agent_template=config.agent.default_system_prompt or "",
            memory_files_config=config.memory_files,
            system_prompt_config=config.system_prompt,
        )
        if now:
            clock = datetime.fromisoformat(now).astimezone()
            builder._now = lambda: clock  # type: ignore[method-assign]
        kwargs["prompt_builder"] = builder
    return agent_cls(engine, model, **kwargs)


def arg_matches(value: Any, wanted: Any) -> bool:
    """Whether one tool argument satisfies one ``expect_args`` value.

    *wanted* is text the argument must contain (case-insensitive), ``=text``
    for text the whole argument must equal (case and extra spaces ignored),
    ``""`` for an argument that is absent or blank, a list of such
    alternatives, or a numeric minimum.
    """
    if isinstance(wanted, list):
        return any(arg_matches(value, option) for option in wanted)
    if isinstance(wanted, dict):
        minimum = wanted.get("min")
        return (
            set(wanted) == {"min"}
            and isinstance(minimum, (int, float))
            and not isinstance(minimum, bool)
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value >= minimum
        )
    have = "" if value is None else " ".join(str(value).split()).lower()
    want = " ".join(str(wanted).split()).lower()
    if want.startswith("="):
        return have == want[1:].strip()
    if not want:
        return not have
    return want in have


def _models_own(reply: str) -> str:
    """*reply* without the question that Jarvis itself adds about a held call.

    That question ("Shall I set this reminder: ...?") is written by the code,
    and nothing in it says that something was done.
    """
    if not tool_requests.ends_with_a_question_about_a_call(reply):
        return reply
    return reply.rstrip().rpartition("\n")[0]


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
    if not [n for n in called if n != "think"] and claims_unbacked_action(
        _models_own(reply)
    ):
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


def tools_not_enabled(sc: Scenario, enabled: set[str]) -> list[str]:
    """Tools *sc* needs that the agent does not have, so it can only fail."""
    needed = {*sc.expect_tools, *sc.expect_args}
    if sc.any_of_tools and not enabled & set(sc.any_of_tools):
        needed.update(sc.any_of_tools)
    return sorted(needed - enabled)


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
    # Replies may hold characters that a redirected Windows console cannot encode.
    sys.stdout.reconfigure(encoding="utf-8")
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
    enabled = {spec.name for spec in specs}
    for sc in scenarios:
        if absent := tools_not_enabled(sc, enabled):
            print(f"Not enabled in [tools]: {', '.join(absent)}  ({sc.name})")

    failed = 0
    for sc in scenarios:
        bad_runs: list[str] = []
        took = []
        for run in range(args.runs):
            calls: list = []
            tools = [
                FakeTool(
                    s,
                    calls,
                    {**results, **sc.tool_results},
                    fails=s.name in sc.refused_tools,
                )
                for s in specs
            ]
            agent = build_agent(config, model, engine, tools, sc.now)
            # Every run is a new chat on a Jarvis that has just started: nothing
            # is left of what tools read before, or of a call that waited.
            reply_evidence.clear()
            held_calls.clear()
            ctx = AgentContext()
            for role, content in sc.history:
                ctx.conversation.add(Message(role=Role(role), content=content))
                if role == "assistant" and not sc.restarted:
                    reply_evidence.record(content)
            if sc.documents_earlier:
                ctx.conversation.messages[0].documents = sc.documents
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
                    sc.say,
                    context=AgentContext(
                        conversation=_copy(ctx.conversation),
                        images=sc.pictures,
                        documents=[] if sc.documents_earlier else sc.documents,
                    ),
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
