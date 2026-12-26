"""What a managed agent's model calls cost and how many tokens they used."""

from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from openjarvis.core.events import EventType

if TYPE_CHECKING:
    from openjarvis.agents._stubs import AgentResult

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Spend:
    """Dollars and tokens used by one run, chat or message."""

    cost: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0


def _dollars(value: Any) -> float:
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return float(value) if number and math.isfinite(value) and value > 0 else 0.0


def _count(value: Any) -> int:
    whole = isinstance(value, int) and not isinstance(value, bool)
    return value if whole and value > 0 else 0


def _estimated_tokens(text: str) -> int:
    """About four Latin letters to a token, and one token for other scripts."""
    plain = sum(1 for char in text if char.isascii())
    return plain // 4 + len(text) - plain


def serving_engine(engine: Any, model: str) -> Any:
    """The engine that answers for *model*, under any wrappers."""
    from openjarvis.engine.multi import MultiEngine

    for _ in range(10):
        if isinstance(engine, MultiEngine):
            engine = engine._engine_for(model)
            continue
        attributes = getattr(engine, "__dict__", {})
        inner = attributes.get("_inner") or attributes.get("_engine")
        if inner is None:
            break
        engine = inner
    return engine


class _Reply:
    """One streamed reply, counted once however it ends."""

    def __init__(self, engine: Any, messages: Any, options: dict[str, Any]) -> None:
        self._engine = engine
        self._messages = messages
        self._options = options
        self._text: list[str] = []
        self._usage: dict[str, Any] = {}

    def saw(self, chunk: Any) -> None:
        if chunk.content:
            self._text.append(chunk.content)
        if chunk.tool_calls:
            self._text.append(json.dumps(chunk.tool_calls, default=str))
        if isinstance(chunk.usage, dict):
            self._usage = chunk.usage

    def spend(self) -> Spend:
        sent = _count(self._usage.get("prompt_tokens"))
        received = _count(self._usage.get("completion_tokens"))
        if not sent and not received and self._text:
            # The provider said nothing, so go by the length of the text.
            tools = self._options.get("tools")
            sent = sum(_estimated_tokens(m.text) + 4 for m in self._messages)
            sent += _estimated_tokens(json.dumps(tools, default=str)) if tools else 0
            received = _estimated_tokens("".join(self._text))
        if "cost_usd" in self._usage:
            return Spend(_dollars(self._usage["cost_usd"]), sent, received)
        model = str(self._options.get("model") or "")
        if getattr(serving_engine(self._engine, model), "is_cloud", False) is not True:
            return Spend(0.0, sent, received)
        from openjarvis.engine.cloud import estimate_cost

        return Spend(estimate_cost(model, sent, received), sent, received)


class SpendMeter:
    """Adds up what the engines it wraps are asked to do."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._spend = Spend()
        self._open: list[_Reply] = []

    def add(self, spend: Spend) -> None:
        with self._lock:
            self._spend.cost += spend.cost
            self._spend.input_tokens += spend.input_tokens
            self._spend.output_tokens += spend.output_tokens

    def open(self, reply: _Reply) -> None:
        with self._lock:
            self._open.append(reply)

    def close(self, reply: _Reply) -> None:
        with self._lock:
            if reply not in self._open:
                return
            self._open.remove(reply)
        try:
            self.add(reply.spend())
        except Exception:  # noqa: BLE001 - counting must not break the reply
            logger.warning("Could not count the use of a reply", exc_info=True)

    def take(self) -> Spend:
        """Return what was used since the last call and start again from 0.

        A chat closed half way was still paid for, and its stream may not have
        ended yet, so replies still open are counted as far as they got.
        """
        with self._lock:
            unfinished = list(self._open)
        for reply in unfinished:
            self.close(reply)
        with self._lock:
            spend, self._spend = self._spend, Spend()
        return spend

    def wrap(self, engine: Any) -> Any:
        return MeteredEngine(engine, self)


class MeteredEngine:
    """Engine proxy that reports every call to a :class:`SpendMeter`.

    Everything but the generation calls goes to the wrapped engine, so flags
    such as ``_publishes_events`` keep their meaning.
    """

    def __init__(self, inner: Any, meter: SpendMeter) -> None:
        self._inner = inner
        self._meter = meter

    def generate(self, messages: Any, **kwargs: Any) -> Any:
        result = self._inner.generate(messages, **kwargs)
        if isinstance(result, dict):
            usage = result.get("usage")
            usage = usage if isinstance(usage, dict) else {}
            self._meter.add(
                Spend(
                    _dollars(result.get("cost_usd")),
                    _count(usage.get("prompt_tokens")),
                    _count(usage.get("completion_tokens")),
                )
            )
        return result

    async def stream(self, messages: Any, **kwargs: Any) -> Any:
        from openjarvis.engine._stubs import StreamChunk

        reply = _Reply(self._inner, messages, kwargs)
        self._meter.open(reply)
        try:
            async for token in self._inner.stream(messages, **kwargs):
                reply.saw(StreamChunk(content=token))
                yield token
        finally:
            self._meter.close(reply)

    async def stream_full(self, messages: Any, **kwargs: Any) -> Any:
        reply = _Reply(self._inner, messages, kwargs)
        self._meter.open(reply)
        try:
            async for chunk in self._inner.stream_full(messages, **kwargs):
                reply.saw(chunk)
                yield chunk
        finally:
            self._meter.close(reply)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.__dict__["_inner"], name)


def spend_of(result: AgentResult | None, metered: Spend) -> Spend:
    """What a run used, from its model calls or from what the agent reports.

    Agents with their own client, such as the hybrid ones, never call the
    metered engine for their paid model, so the larger figure is the true one.
    """
    reported = result.metadata if result else {}
    cost = _dollars(reported.get("cost_usd")) or _dollars(reported.get("cost"))
    sent = _count(reported.get("prompt_tokens"))
    received = _count(reported.get("completion_tokens"))
    if not sent and not received:
        sent = _count(reported.get("total_tokens"))
        sent = sent or _count(reported.get("tokens_used"))
    tokens = (metered.input_tokens, metered.output_tokens)
    if sent + received > sum(tokens):
        tokens = (sent, received)
    return Spend(max(cost, metered.cost), *tokens)


def record_spend(manager: Any, agent_id: str, spend: Spend) -> None:
    """Add *spend* to the agent's totals."""
    if spend.cost or spend.input_tokens or spend.output_tokens:
        manager.update_agent(
            agent_id,
            total_cost_increment=spend.cost,
            total_tokens_increment=spend.input_tokens + spend.output_tokens,
            input_tokens_increment=spend.input_tokens,
            output_tokens_increment=spend.output_tokens,
        )


def stop_if_over_budget(manager: Any, bus: Any, agent_id: str) -> None:
    """Mark an agent that used up its budget, and say so once."""
    if not manager.stop_if_over_budget(agent_id):
        return
    agent = manager.get_agent(agent_id)
    config = agent["config"]
    logger.warning("Agent %s (%s) used up its budget", agent["name"], agent_id)
    if bus is not None:
        bus.publish(
            EventType.AGENT_BUDGET_EXCEEDED,
            {
                "agent_id": agent_id,
                "agent_name": agent["name"],
                "total_cost": agent["total_cost"],
                "total_tokens": agent["total_tokens"],
                "max_cost": config.get("max_cost", 0),
                "max_tokens": config.get("max_total_tokens", 0),
            },
        )


__all__ = [
    "MeteredEngine",
    "Spend",
    "SpendMeter",
    "record_spend",
    "serving_engine",
    "spend_of",
    "stop_if_over_budget",
]
