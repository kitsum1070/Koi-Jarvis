"""OrchestratorAgent — multi-turn agent with tool-calling loop.

Supports two modes:

- **function_calling** (default): Uses OpenAI-format tool definitions and
  parses ``tool_calls`` from the engine response.
- **structured**: Uses a THOUGHT/TOOL/INPUT/FINAL_ANSWER text format
  (like ReAct) with a canonical system prompt from the orchestrator
  prompt registry.  This is the format used by the SFT/GRPO training
  pipelines, making the Orchestrator a distinctive trainable agent type.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import re
from typing import Any, Callable, List, Optional

from openjarvis.agents import reply_evidence
from openjarvis.agents._stubs import AgentContext, AgentResult, ToolUsingAgent
from openjarvis.core.events import EventBus
from openjarvis.core.registry import AgentRegistry
from openjarvis.core.types import Message, Role, ToolCall, ToolResult
from openjarvis.engine._stubs import InferenceEngine
from openjarvis.tools._stubs import BaseTool

logger = logging.getLogger(__name__)

# A reply that says an action happened or is about to happen ("I'll start
# Voice Clip", "Music is now playing"). Small local models sometimes write this
# without calling the tool, so nothing happens, and the next turn reads the
# claim from the history and repeats it.
_ACTION_VERBS = (
    "start|stop|open|close|launch|restart|bring|play|pause|add|remove|delete|"
    "mark|rate|rename|complete|reopen|set|turn|run|create|search|look up|check|"
    "save|undo"
)
_ACTION_PAST = (
    "started|stopped|opened|closed|launched|restarted|brought|played|paused|"
    "added|removed|deleted|marked|rated|renamed|completed|reopened|set|turned|"
    "ran|created|searched|looked up|checked|saved|undone"
)
# "running" is left out: "I'm running on your PC" describes Jarvis itself.
_ACTION_ING = (
    "starting|stopping|opening|closing|launching|restarting|bringing|playing|"
    "pausing|adding|removing|deleting|marking|rating|renaming|completing|"
    "reopening|setting|turning|creating|searching|looking up|checking|saving"
)
_APOS = "['’]"
_ACTION_CLAIM_RE = re.compile(
    rf"\b(?:i{_APOS}?ll|i will|i{_APOS}?m going to|i am going to|let me)\s+"
    r"(?:now\s+|just\s+|go ahead and\s+|quickly\s+)?"
    rf"(?:{_ACTION_VERBS})\b"
    rf"|\b(?:i{_APOS}?m|i am)\s+(?:now\s+)?(?:{_ACTION_ING})\b"
    rf"|\b(?:i{_APOS}?ve|i have|i)\s+(?:now\s+|just\s+|already\s+)?"
    rf"(?:{_ACTION_PAST})\b"
    r"|\b(?:is|are)\s+now\s+(?:running|playing|started|stopped|open|on|active|"
    r"live|added|removed|saved)\b"
    r"|\b(?:has|have)\s+(?:now\s+|just\s+)?(?:been\s+)?"
    r"(?:started|stopped|opened|launched|added|removed|"
    r"saved|marked|set|turned|brought)\b"
    r"|\bshould\s+(?:now\s+)?be\s+(?:running|playing|visible|at the front|"
    r"in front|on your screen|popping up|appearing)\b"
    r"|\bshould\s+(?:now\s+)?(?:have\s+)?(?:appear|appeared|pop up|popped up|"
    r"show up|shown up)\b",
    re.IGNORECASE,
)

_UNBACKED_CLAIM_NUDGE = (
    "Your last reply says something was done or is being done, but you called "
    "no tool, so nothing happened. If the user asked for an action or for "
    "information you have a tool for, call that tool now. Otherwise reply "
    "again without saying that anything was started, changed, searched or is "
    "running."
)


def claims_unbacked_action(text: str) -> bool:
    """Whether *text* says an action was taken (see ``_ACTION_CLAIM_RE``)."""
    return bool(text) and _ACTION_CLAIM_RE.search(text) is not None


@AgentRegistry.register("orchestrator")
class OrchestratorAgent(ToolUsingAgent):
    """Multi-turn agent that routes between tools and the LLM.

    Implements a tool-calling loop:
    1. Send messages with tool definitions to the engine.
    2. If the response contains tool_calls, execute them and loop.
    3. If no tool_calls, return the final answer.
    4. Stop after ``max_turns`` iterations.

    In **structured** mode the agent instead uses a
    ``THOUGHT: / TOOL: / INPUT: / FINAL_ANSWER:`` text protocol
    identical to the format used by the orchestrator SFT/GRPO
    training pipelines.
    """

    agent_id = "orchestrator"
    _default_temperature = 0.7
    _default_max_tokens = 1024
    _default_max_turns = 10

    def __init__(
        self,
        engine: InferenceEngine,
        model: str,
        *,
        tools: Optional[List[BaseTool]] = None,
        bus: Optional[EventBus] = None,
        max_turns: Optional[int] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        mode: str = "function_calling",
        system_prompt: Optional[str] = None,
        prompt_builder: Optional[Any] = None,
        parallel_tools: bool = True,
        interactive: bool = False,
        confirm_callback=None,
        capability_policy: Optional[Any] = None,
        agent_id: Optional[str] = None,
        rate_limiter: Optional[Any] = None,
        before_tool_call: Optional[Callable[[str, dict[str, Any]], bool]] = None,
        quick_commands: bool = True,
    ) -> None:
        super().__init__(
            engine,
            model,
            tools=tools,
            bus=bus,
            max_turns=max_turns,
            temperature=temperature,
            max_tokens=max_tokens,
            interactive=interactive,
            confirm_callback=confirm_callback,
            prompt_builder=prompt_builder,
            capability_policy=capability_policy,
            agent_id=agent_id,
            rate_limiter=rate_limiter,
        )
        self._mode = mode
        self._system_prompt = system_prompt
        self._parallel_tools = parallel_tools
        self._before_tool_call = before_tool_call
        self._quick_commands = quick_commands

    def run(
        self,
        input: str,
        context: Optional[AgentContext] = None,
        **kwargs: Any,
    ) -> AgentResult:
        quick = self._run_quick_command(input)
        if quick is None:
            quick = self._acknowledge(input, context)
        if quick is not None:
            return quick
        if self._mode == "structured":
            return self._run_structured(input, context, **kwargs)
        return self._run_function_calling(
            input, context, prefetched=self._prefetch(input), **kwargs
        )

    # ------------------------------------------------------------------
    # Quick commands ("pause", "next song", "remind me to X at 5")
    # ------------------------------------------------------------------

    def _run_quick_command(self, input: str) -> Optional[AgentResult]:
        """Run a one-meaning command's tool directly, without the model.

        Returns None (ask the model as usual) when the message is not such a
        command, its tool is not enabled for this agent, or governance
        refuses the call.
        """
        if not self._quick_commands or not self._tools:
            return None
        from openjarvis.agents.quick_commands import match_quick_command

        try:
            command = match_quick_command(input)
        except Exception:  # noqa: BLE001 - never block a normal reply
            logger.debug("Quick command matching failed", exc_info=True)
            return None
        if command is None:
            return None
        if command.tool not in {spec.name for spec in self._executor.available_tools()}:
            return None
        call = ToolCall(
            id="quick_0", name=command.tool, arguments=json.dumps(command.arguments)
        )
        if self._check_tool_allowed(call) is not None:
            return None
        logger.info("Quick command: %s %s", command.tool, command.arguments)
        self._emit_turn_start(input)
        result = self._executor.execute(call)
        content = result.content.strip() or (
            "Done." if result.success else "That did not work."
        )
        self._emit_turn_end(turns=0, content_length=len(content), quick_command=True)
        reply_evidence.record(
            content, [reply_evidence.Step(call.name, call.arguments, result.content)]
        )
        return AgentResult(
            content=content,
            tool_results=[result],
            turns=0,
            metadata={
                "quick_command": command.tool,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        )

    def _acknowledge(
        self, input: str, context: Optional[AgentContext]
    ) -> Optional[AgentResult]:
        """Answer a bare "ok" or "thanks" in a few words, without the model.

        Returns None (ask the model) for anything else, and for an "ok" that
        answers a question or offer in Jarvis's previous message.
        """
        if not self._quick_commands:
            return None
        from openjarvis.agents.quick_commands import match_acknowledgement

        last_reply = ""
        if context is not None:
            for message in reversed(context.conversation.messages):
                if message.role == Role.ASSISTANT and message.text.strip():
                    last_reply = message.text
                    break
        try:
            content = match_acknowledgement(input, last_reply)
        except Exception:  # noqa: BLE001 - never block a normal reply
            logger.debug("Acknowledgement matching failed", exc_info=True)
            return None
        if content is None:
            return None
        self._emit_turn_start(input)
        self._emit_turn_end(turns=0, content_length=len(content), quick_command=True)
        return AgentResult(
            content=content,
            turns=0,
            metadata={
                "quick_command": "acknowledgement",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        )

    def _complete_arguments(self, name: str, arguments: Any, input: str) -> Any:
        """Fill tool settings the user named but the model left out."""
        if not self._quick_commands or not isinstance(arguments, str):
            return arguments
        from openjarvis.agents.quick_commands import complete_arguments

        return complete_arguments(name, arguments, input)

    def _prefetch(self, input: str) -> Optional[tuple[ToolCall, ToolResult]]:
        """Run the tool a question plainly depends on before the model answers.

        Only for questions about the lyrics being sung (see
        ``match_lyrics_question``); the model then answers with the result in
        front of it, as if it had called the tool itself.
        """
        if not self._quick_commands or not self._tools:
            return None
        from openjarvis.agents.quick_commands import match_lyrics_question

        try:
            command = match_lyrics_question(input)
        except Exception:  # noqa: BLE001 - never block a normal reply
            logger.debug("Lyrics question matching failed", exc_info=True)
            return None
        if command is None:
            return None
        if command.tool not in {spec.name for spec in self._executor.available_tools()}:
            return None
        call = ToolCall(
            id="prefetch_0", name=command.tool, arguments=json.dumps(command.arguments)
        )
        if self._check_tool_allowed(call) is not None:
            return None
        logger.info("Fetched first: %s %s", command.tool, command.arguments)
        return call, self._executor.execute(call)

    # ------------------------------------------------------------------
    # Governance hook
    # ------------------------------------------------------------------

    @staticmethod
    def _governance_denial(tool_name: str, reason: str) -> ToolResult:
        return ToolResult(
            tool_name=tool_name,
            content=(
                f"[Governance] Tool '{tool_name}' was not approved ({reason}). "
                "Adjust your plan and try a different approach."
            ),
            success=False,
        )

    def _check_tool_allowed(self, tc: ToolCall) -> Optional[ToolResult]:
        """Call before_tool_call hook if set.

        Returns None to allow execution, or a denial ToolResult to inject
        instead of running the tool. Invalid arguments and hook failures deny
        execution so a governance integration cannot fail open.
        """
        if self._before_tool_call is None:
            return None

        try:
            tool_args = json.loads(tc.arguments) if tc.arguments else {}
        except (json.JSONDecodeError, TypeError):
            return self._governance_denial(tc.name, "invalid tool arguments")
        if not isinstance(tool_args, dict):
            return self._governance_denial(tc.name, "tool arguments are not an object")

        try:
            allowed = self._before_tool_call(tc.name, tool_args)
        except Exception:
            logger.exception("before_tool_call hook failed for tool %s", tc.name)
            return self._governance_denial(tc.name, "governance check failed")
        if allowed:
            return None
        return self._governance_denial(tc.name, "policy denied the call")

    # ------------------------------------------------------------------
    # Structured mode (THOUGHT/TOOL/INPUT/FINAL_ANSWER)
    # ------------------------------------------------------------------

    def _run_structured(
        self,
        input: str,
        context: Optional[AgentContext] = None,
        **kwargs: Any,
    ) -> AgentResult:
        self._emit_turn_start(input)
        loop_guard = self._new_loop_guard()

        # Build system prompt
        if self._system_prompt:
            sys_prompt = self._system_prompt
        else:
            from openjarvis.learning.intelligence.orchestrator.prompt_registry import (
                build_system_prompt,
            )

            sys_prompt = build_system_prompt(tools=self._tools)

        messages = self._build_messages(input, context, system_prompt=sys_prompt)

        all_tool_results: list[ToolResult] = []
        turns = 0

        for _turn in range(self._max_turns):
            turns += 1

            if loop_guard:
                messages = loop_guard.compress_context(messages)

            result = self._generate(messages)
            content = result.get("content", "")

            parsed = self._parse_structured_response(content)

            # FINAL_ANSWER -> done
            if parsed["final_answer"]:
                self._emit_turn_end(turns=turns)
                return AgentResult(
                    content=parsed["final_answer"],
                    tool_results=all_tool_results,
                    turns=turns,
                )

            # TOOL -> execute
            if parsed["tool"]:
                messages.append(Message(role=Role.ASSISTANT, content=content))

                tool_call = ToolCall(
                    id=f"orch_{turns}",
                    name=parsed["tool"],
                    arguments=self._normalize_structured_tool_input(
                        parsed["tool"],
                        parsed["input"],
                    ),
                )
                denial = self._check_tool_allowed(tool_call)
                if denial is not None:
                    tool_result = denial
                else:
                    tool_result = self._executor.execute(tool_call)
                all_tool_results.append(tool_result)

                if tool_result.success:
                    observation = f"Observation: {tool_result.content}"
                else:
                    observation = (
                        f"Observation: Tool '{tool_result.tool_name}' failed: "
                        f"{tool_result.content}"
                    )
                messages.append(Message(role=Role.USER, content=observation))
                continue

            # Neither -> treat content as final answer
            self._emit_turn_end(turns=turns)
            return AgentResult(
                content=content,
                tool_results=all_tool_results,
                turns=turns,
            )

        # Max turns exceeded
        return self._max_turns_result(all_tool_results, turns)

    def _normalize_structured_tool_input(
        self,
        tool_name: str,
        raw_input: str,
    ) -> str:
        """Map unambiguous structured text input to a string parameter."""
        if not raw_input:
            return "{}"

        try:
            parsed_input = json.loads(raw_input)
        except json.JSONDecodeError:
            invalid_json = True
            string_value = raw_input
        else:
            invalid_json = False
            if isinstance(parsed_input, dict):
                return raw_input
            # INPUT is a text protocol. A non-object JSON value such as 42,
            # true, null, or [1, 2] may still be the intended text for a tool's
            # string parameter. Quoted JSON strings are decoded to remove only
            # their surrounding quotes; other values retain their source text.
            string_value = parsed_input if isinstance(parsed_input, str) else raw_input

        tool_spec = None
        for candidate in reversed(self._tools):
            candidate_spec = candidate.spec
            if candidate_spec.name == tool_name:
                tool_spec = candidate_spec
                break
        if tool_spec is None:
            return raw_input

        parameters = tool_spec.parameters
        parameter_container_type = parameters.get("type")
        if parameter_container_type not in (None, "object"):
            return raw_input

        properties = parameters.get("properties", {})
        required = parameters.get("required", [])
        if not isinstance(properties, dict) or not isinstance(required, list):
            return raw_input

        if len(required) == 1 and required[0] in properties:
            parameter_name = required[0]
        elif not required and len(properties) == 1:
            parameter_name = next(iter(properties))
        else:
            return raw_input

        parameter_schema = properties[parameter_name]
        if not isinstance(parameter_schema, dict):
            return raw_input
        parameter_type = parameter_schema.get("type")
        accepts_string = parameter_type == "string" or (
            isinstance(parameter_type, list) and "string" in parameter_type
        )
        if not accepts_string:
            return raw_input

        allow_object_text = (
            tool_spec.metadata.get("structured_allow_object_text") is True
        )
        starts_like_object = raw_input.lstrip("\ufeff \t\r\n").startswith("{")
        if invalid_json and starts_like_object and not allow_object_text:
            return raw_input

        return json.dumps({parameter_name: string_value})

    @staticmethod
    def _parse_structured_response(text: str) -> dict:
        """Parse THOUGHT/TOOL/INPUT/FINAL_ANSWER from model output."""
        result = {
            "thought": "",
            "tool": "",
            "input": "",
            "final_answer": "",
        }

        thought_match = re.search(
            r"THOUGHT:\s*(.+?)(?=\nTOOL:|\nFINAL[_ ]?ANSWER:|\Z)",
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if thought_match:
            result["thought"] = thought_match.group(1).strip()

        final_match = re.search(
            r"FINAL[_ ]?ANSWER:\s*(.+)",
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if final_match:
            result["final_answer"] = final_match.group(1).strip()
            return result

        tool_match = re.search(r"TOOL:\s*(.+)", text, re.IGNORECASE)
        if tool_match:
            result["tool"] = tool_match.group(1).strip()

        input_match = re.search(
            r"INPUT:\s*(.+?)(?=\nTHOUGHT:|\nTOOL:|\nFINAL|\Z)",
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if input_match:
            result["input"] = input_match.group(1).strip()

        return result

    # ------------------------------------------------------------------
    # Function-calling mode (original behaviour)
    # ------------------------------------------------------------------

    def _run_function_calling(
        self,
        input: str,
        context: Optional[AgentContext] = None,
        prefetched: Optional[tuple[ToolCall, ToolResult]] = None,
        **kwargs: Any,
    ) -> AgentResult:
        self._emit_turn_start(input)
        loop_guard = self._new_loop_guard()

        # Build initial messages
        messages = self._build_messages(
            input,
            context,
            system_prompt=self._system_prompt,
        )
        # Earlier replies come back from clients as plain text; restore the
        # tool calls behind them so the model trusts (and does not redo) them.
        messages = reply_evidence.expand_history(messages)
        turn_start = len(messages)

        # Get OpenAI-format tool definitions
        openai_tools = self._executor.get_openai_tools() if self._tools else []

        all_tool_results: list[ToolResult] = []
        if prefetched is not None:
            # The tool the question depends on already ran; the model sees its
            # call and result as its own first step.
            call, fetched = prefetched
            messages.append(Message(role=Role.ASSISTANT, content="", tool_calls=[call]))
            messages.append(
                Message(
                    role=Role.TOOL,
                    content=fetched.content,
                    tool_call_id=call.id,
                    name=call.name,
                )
            )
            all_tool_results.append(fetched)
        turns = 0
        total_prompt_tokens = 0
        total_completion_tokens = 0
        nudged = False

        for _turn in range(self._max_turns):
            turns += 1

            if loop_guard:
                messages = loop_guard.compress_context(messages)

            # Build generate kwargs
            gen_kwargs: dict[str, Any] = {}
            if openai_tools:
                gen_kwargs["tools"] = openai_tools

            result = self._generate(messages, **gen_kwargs)

            # Accumulate token usage
            usage = result.get("usage", {})
            total_prompt_tokens += usage.get("prompt_tokens", 0)
            total_completion_tokens += usage.get("completion_tokens", 0)

            content = result.get("content", "")
            raw_tool_calls = result.get("tool_calls", [])

            # No tool calls -> check continuation, then final answer
            if not raw_tool_calls:
                content = self._check_continuation(result, messages)
                content = self._strip_think_tags(content)
                if (
                    openai_tools
                    and not any(r.tool_name != "think" for r in all_tool_results)
                    and not nudged
                    and turns < self._max_turns
                    and claims_unbacked_action(content)
                ):
                    # Ask once for the tool call (or an honest reply) instead
                    # of returning a claim that nothing backs.
                    logger.info("Reply claims an action without a tool call")
                    nudged = True
                    messages.append(Message(role=Role.ASSISTANT, content=content))
                    messages.append(
                        Message(role=Role.USER, content=_UNBACKED_CLAIM_NUDGE)
                    )
                    continue
                self._emit_turn_end(turns=turns, content_length=len(content))
                reply_evidence.record(
                    content, reply_evidence.steps_from_messages(messages, turn_start)
                )
                return AgentResult(
                    content=content,
                    tool_results=all_tool_results,
                    turns=turns,
                    metadata={
                        "prompt_tokens": total_prompt_tokens,
                        "completion_tokens": total_completion_tokens,
                        "total_tokens": total_prompt_tokens + total_completion_tokens,
                    },
                )

            # Build ToolCall objects from raw dicts
            tool_calls = [
                ToolCall(
                    id=tc.get("id", f"call_{i}"),
                    name=tc.get("name", ""),
                    arguments=self._complete_arguments(
                        tc.get("name", ""), tc.get("arguments", "{}"), input
                    ),
                )
                for i, tc in enumerate(raw_tool_calls)
            ]

            # Append assistant message with tool calls
            messages.append(
                Message(
                    role=Role.ASSISTANT,
                    content=content,
                    tool_calls=tool_calls,
                )
            )

            # Execute each tool (with loop guard check) and append results
            if self._parallel_tools and len(tool_calls) > 1:
                # Governance callbacks often wrap stateful policy engines and
                # are not assumed to be thread-safe. Evaluate them in request
                # order before dispatching the approved tool work in parallel.
                results_map: dict[int, tuple[ToolCall, ToolResult]] = {}
                approved_calls: list[ToolCall] = []
                for tc in tool_calls:
                    denial = self._check_tool_allowed(tc)
                    if denial is None:
                        approved_calls.append(tc)
                    else:
                        results_map[id(tc)] = (tc, denial)

                def _exec_tool(tc: ToolCall) -> tuple:
                    if loop_guard:
                        verdict = loop_guard.check_call(
                            tc.name,
                            tc.arguments,
                        )
                        if verdict.blocked:
                            return tc, ToolResult(
                                tool_name=tc.name,
                                content=f"Loop guard: {verdict.reason}",
                                success=False,
                            )
                    return tc, self._executor.execute(tc)

                if approved_calls:
                    with concurrent.futures.ThreadPoolExecutor(
                        max_workers=len(approved_calls),
                    ) as pool:
                        futures = {
                            pool.submit(_exec_tool, tc): tc for tc in approved_calls
                        }
                        for future in concurrent.futures.as_completed(futures):
                            tc_orig = futures[future]
                            results_map[id(tc_orig)] = future.result()

                # Append results in original order
                for tc in tool_calls:
                    _, tool_result = results_map[id(tc)]
                    all_tool_results.append(tool_result)
                    messages.append(
                        Message(
                            role=Role.TOOL,
                            content=tool_result.content,
                            tool_call_id=tc.id,
                            name=tc.name,
                        )
                    )
            else:
                # Sequential execution
                for tc in tool_calls:
                    # Governance hook check before execution
                    denial = self._check_tool_allowed(tc)
                    if denial is not None:
                        all_tool_results.append(denial)
                        messages.append(
                            Message(
                                role=Role.TOOL,
                                content=denial.content,
                                tool_call_id=tc.id,
                                name=tc.name,
                            )
                        )
                        continue

                    # Loop guard check before execution
                    if loop_guard:
                        verdict = loop_guard.check_call(
                            tc.name,
                            tc.arguments,
                        )
                        if verdict.blocked:
                            tool_result = ToolResult(
                                tool_name=tc.name,
                                content=f"Loop guard: {verdict.reason}",
                                success=False,
                            )
                            all_tool_results.append(tool_result)
                            messages.append(
                                Message(
                                    role=Role.TOOL,
                                    content=tool_result.content,
                                    tool_call_id=tc.id,
                                    name=tc.name,
                                )
                            )
                            continue

                    tool_result = self._executor.execute(tc)
                    all_tool_results.append(tool_result)

                    # Append tool response message
                    messages.append(
                        Message(
                            role=Role.TOOL,
                            content=tool_result.content,
                            tool_call_id=tc.id,
                            name=tc.name,
                        )
                    )

        # Max turns exceeded
        final_content = self._strip_think_tags(content) if content else ""
        self._emit_turn_end(turns=turns, max_turns_exceeded=True)
        return AgentResult(
            content=final_content or "Maximum turns reached without a final answer.",
            tool_results=all_tool_results,
            turns=turns,
            metadata={
                "max_turns_exceeded": True,
                "prompt_tokens": total_prompt_tokens,
                "completion_tokens": total_completion_tokens,
                "total_tokens": total_prompt_tokens + total_completion_tokens,
            },
        )


__all__ = ["OrchestratorAgent"]
