"""Start, stop and restore channel bindings saved through the Agent Manager.

Bindings created in the Messaging tab (``POST /v1/managed-agents/{id}/channels``)
are stored in the ``channel_bindings`` table.  :class:`ChannelRuntime` starts
them, both when a binding is created and when the server starts again, so
bind-time and restart behave the same way.

Supported types:

* ``telegram``: an in-process :class:`~openjarvis.channels.telegram.TelegramChannel`
  registered on the :class:`~openjarvis.server.channel_bridge.ChannelBridge`;
  chat goes to the bound agent, slash commands are answered by the bridge.
* ``sendblue``: an in-process SendBlue channel used by the webhook route.
* ``slack``: the Socket Mode daemon subprocess (``channels/slack_daemon.py``).
* ``imessage``: the chat.db polling daemon, macOS only.

Every binding is started by its own supervisor thread, so a slow or failing
binding never blocks server start-up or the other bindings.  Network failures
(for example Wi-Fi that is not up yet after a reboot) are retried with capped
exponential backoff; invalid credentials are reported and not retried.  Only
one listener runs per bot token: duplicate bindings are marked ``shared``, and
a token already used by the channel from ``config.toml`` is left to it.

A paused agent's bindings are stopped and marked ``paused``, and start again when
it is resumed.  They keep their claim on a shared connection meanwhile, so that
resuming brings back exactly what was there.
"""

from __future__ import annotations

import logging
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional

from fastapi import APIRouter, Request

from openjarvis.agents.budget import budget_message, over_budget
from openjarvis.agents.manager import is_paused
from openjarvis.agents.metering import (
    SpendMeter,
    record_spend,
    spend_of,
    stop_if_over_budget,
)
from openjarvis.server.work import MESSAGE

logger = logging.getLogger(__name__)

# Binding states reported by the status endpoint.
STATE_PENDING = "pending"
STATE_CONNECTING = "connecting"
STATE_CONNECTED = "connected"
STATE_RECONNECTING = "reconnecting"
STATE_INVALID_CREDENTIALS = "invalid_credentials"
STATE_FAILED = "failed"
STATE_SHARED = "shared"
STATE_SKIPPED = "skipped"
STATE_UNSUPPORTED = "unsupported"
STATE_STOPPED = "stopped"
STATE_PAUSED = "paused"

SUPPORTED_TYPES = ("telegram", "sendblue", "slack", "imessage")
_TELEGRAM_TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]+$")
_SLACK_DAEMON_MODULE = "openjarvis.channels.slack_daemon"


class FatalStartError(Exception):
    """A start failure that retrying cannot fix (for example a bad token)."""


class RetryableStartError(Exception):
    """A start failure that may succeed later (for example no network yet)."""


@dataclass
class BindingStatus:
    binding_id: str
    agent_id: str
    channel_type: str
    state: str = STATE_PENDING
    last_error: str = ""
    warning: str = ""
    attempts: int = 0
    next_retry_at: Optional[float] = None
    shared_with: str = ""
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class _Worker:
    binding: Dict[str, Any]
    starter: "_Starter"
    stop_event: threading.Event = field(default_factory=threading.Event)
    thread: Optional[threading.Thread] = None
    handle: Any = None
    handle_lock: threading.Lock = field(default_factory=threading.Lock)


def _redact(text: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        if secret and len(secret) >= 4:
            text = text.replace(secret, "<redacted>")
    return text


def _normalise_chat_ids(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, (list, tuple, set)):
        parts = [str(p).strip() for p in raw]
    else:
        parts = [p.strip() for p in str(raw).split(",")]
    return ",".join(p for p in parts if p)


# The type ``AgentManager.create_agent`` stores when none is given.  The
# Agents wizard never sends one, so this type alone is not a choice.
_CREATION_DEFAULT_AGENT_TYPE = "monitor_operative"


def _served_model(app_state: Any, engine: Any) -> str:
    return getattr(app_state, "model", "") or getattr(engine, "_model", "") or ""


def _channel_agent_kwargs(app_state: Any, agent_id: str) -> Dict[str, Any]:
    """Constructor arguments every channel agent gets."""
    return {
        "bus": getattr(app_state, "bus", None),
        "capability_policy": getattr(app_state, "capability_policy", None),
        "rate_limiter": getattr(app_state, "rate_limiter", None),
        "agent_id": agent_id,
        # Nobody can answer a tool confirmation prompt from a chat app.
        "interactive": True,
        "confirm_callback": lambda _prompt: True,
    }


def _bound_agent_record(app_state: Any, agent_id: str) -> Optional[Dict[str, Any]]:
    manager = getattr(app_state, "agent_manager", None)
    if manager is None or not agent_id:
        return None
    try:
        record = manager.get_agent(agent_id)
    except Exception as exc:
        logger.warning("Could not read agent %s for its channel: %s", agent_id, exc)
        return None
    return record if isinstance(record, dict) else None


def _agent_config(record: Dict[str, Any]) -> Dict[str, Any]:
    config = record.get("config")
    return config if isinstance(config, dict) else {}


def _has_own_setup(record: Dict[str, Any]) -> bool:
    """Whether the agent was given tools or a type other than the default."""
    tools = _agent_config(record).get("tools")
    if isinstance(tools, str):
        tools = [part for part in tools.split(",") if part.strip()]
    if tools:
        return True
    agent_type = str(record.get("agent_type") or "")
    return bool(agent_type) and agent_type != _CREATION_DEFAULT_AGENT_TYPE


def _number_settings(config: Dict[str, Any]) -> Dict[str, Any]:
    """``max_turns``, ``temperature`` and ``max_tokens`` that parse as numbers."""
    settings: Dict[str, Any] = {}
    for key, cast in (("max_turns", int), ("temperature", float), ("max_tokens", int)):
        value = config.get(key)
        if value is None or isinstance(value, bool):
            continue
        try:
            settings[key] = cast(value)
        except (TypeError, ValueError):
            logger.debug("Ignoring %s=%r in agent config", key, value)
    return settings


def _init_parameters(agent_cls: Any) -> Dict[str, Any]:
    import inspect

    return dict(inspect.signature(agent_cls.__init__).parameters)


def _construct_agent(
    agent_cls: Any, engine: Any, model: str, kwargs: Dict[str, Any]
) -> Any:
    """Create *agent_cls*, passing only the keyword arguments it accepts."""
    import inspect

    params = _init_parameters(agent_cls)
    if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        kwargs = {k: v for k, v in kwargs.items() if k in params}
    return agent_cls(engine, model, **kwargs)


def _build_configured_channel_agent(
    app_state: Any, engine: Any, record: Dict[str, Any], agent_id: str
) -> Any:
    """Build the bound agent from its own type, tools and settings.

    Tools are resolved by the same resolver as the agent's scheduled runs and
    its Agents page chat.  Returns ``None`` when the type is not available.
    """
    import openjarvis.agents  # noqa: F401  (registers the agent types)
    from openjarvis.agents.tool_resolver import resolve_agent_tools
    from openjarvis.core.registry import AgentRegistry

    agent_type = str(record.get("agent_type") or _CREATION_DEFAULT_AGENT_TYPE)
    if not AgentRegistry.contains(agent_type):
        logger.warning(
            "Agent %s has the unknown type %r, so its channel uses the default "
            "channel agent.",
            agent_id,
            agent_type,
        )
        return None
    agent_cls = AgentRegistry.get(agent_type)
    accepts_tools = bool(getattr(agent_cls, "accepts_tools", False))
    tool_fallback = bool(getattr(agent_cls, "supports_managed_tool_fallback", False))

    config = _agent_config(record)
    app_config = getattr(app_state, "config", None)
    model = str(config.get("model") or "") or _served_model(app_state, engine)

    mcp_tools: List[Any] = []
    mcp_clients: List[Any] = []
    if config.get("mcp_tools", True) is not False and (accepts_tools or tool_fallback):
        try:
            from openjarvis.server.agent_manager_routes import _get_mcp_tools

            _, adapters = _get_mcp_tools(app_state)
            mcp_tools = list(adapters.values())
            mcp_clients = list(getattr(app_state, "_mcp_clients", []) or [])
        except Exception as exc:
            logger.warning("MCP tools unavailable for channel agent: %s", exc)

    memory_backend = getattr(app_state, "memory_backend", None)
    if memory_backend is None:
        try:
            from openjarvis.server.agent_manager_routes import (
                _get_or_create_memory_backend,
            )

            memory_backend = _get_or_create_memory_backend(app_state, app_config)
        except Exception as exc:
            logger.debug("No memory backend for channel agent: %s", exc)

    try:
        toolkit = resolve_agent_tools(
            record,
            engine=engine,
            model=model,
            memory_backend=memory_backend,
            channel_backend=getattr(app_state, "channel_backend", None)
            or getattr(app_state, "channel_bridge", None),
            mcp_tools=mcp_tools,
            mcp_clients=mcp_clients,
            knowledge_db_path=getattr(app_state, "knowledge_db_path", None),
            app_config=app_config,
        )
    except Exception:
        logger.warning(
            "Could not load the tools of agent %s; its channel uses the default "
            "channel agent.",
            agent_id,
            exc_info=True,
        )
        return None
    tools = list(toolkit.instances)

    execution_cls = agent_cls
    if tools and not accepts_tools:
        if tool_fallback:
            # Same substitution as the agent's scheduled runs: a type with no
            # tool loop of its own runs its tools through the orchestrator.
            from openjarvis.agents.orchestrator import OrchestratorAgent

            execution_cls = OrchestratorAgent
        else:
            logger.warning(
                "Agent %s is a %s agent, which cannot use tools; its channel "
                "runs without %s.",
                agent_id,
                agent_type,
                ", ".join(toolkit.by_name),
            )
            toolkit.close()
            tools = []

    kwargs = _channel_agent_kwargs(app_state, agent_id)
    kwargs.update(_number_settings(config))
    if tools:
        kwargs["tools"] = tools
    system_prompt = config.get("system_prompt")
    if system_prompt:
        kwargs["system_prompt"] = str(system_prompt)
    # SOUL.md / MEMORY.md / USER.md.  As in the main chat, only types that
    # name ``prompt_builder`` get it: the builder replaces the system prompt
    # of types with their own (deep_research).
    names_builder = "prompt_builder" in _init_parameters(execution_cls)
    if names_builder and (app_config is not None or system_prompt):
        from openjarvis.prompt.builder import SystemPromptBuilder

        template = str(system_prompt or "") or str(
            getattr(getattr(app_config, "agent", None), "default_system_prompt", "")
            or ""
        )
        kwargs["prompt_builder"] = SystemPromptBuilder(
            agent_template=template,
            memory_files_config=getattr(app_config, "memory_files", None),
            system_prompt_config=getattr(app_config, "system_prompt", None),
        )

    try:
        agent = _construct_agent(execution_cls, engine, model, kwargs)
    except Exception:
        toolkit.close()
        logger.warning(
            "Could not build the %s agent %s for its channel; using the default "
            "channel agent.",
            agent_type,
            agent_id,
            exc_info=True,
        )
        return None

    from openjarvis.security.runtime import wire_agent_security

    wire_agent_security(
        agent,
        bus=kwargs["bus"],
        capability_policy=kwargs["capability_policy"],
        rate_limiter=kwargs["rate_limiter"],
        agent_id=agent_id,
    )
    # The toolkit closes resources such as the knowledge store when it is
    # garbage collected, so it must live as long as the agent using them.
    agent._channel_toolkit = toolkit
    logger.info(
        "Channel agent for %s: %s with %s",
        agent_id,
        execution_cls.__name__,
        ", ".join(toolkit.by_name) if tools else "no tools",
    )
    return agent


def _build_default_channel_agent(app_state: Any, engine: Any, agent_id: str) -> Any:
    """A DeepResearchAgent with the knowledge and quick-list tools."""
    model_name = _served_model(app_state, engine)
    tools: List[Any] = []
    try:
        from openjarvis.server.agent_manager_routes import (
            _build_deep_research_tools,
        )

        tools.extend(
            _build_deep_research_tools(
                engine=engine,
                model=model_name,
                knowledge_db_path=getattr(app_state, "knowledge_db_path", None) or "",
            )
            or []
        )
    except Exception as exc:
        logger.debug("Knowledge tools unavailable for channel agent: %s", exc)
    try:
        from openjarvis.tools.quick_lists import build_quick_list_tools

        tools.extend(build_quick_list_tools())
    except Exception as exc:
        logger.debug("Quick-list tools unavailable for channel agent: %s", exc)
    if not tools:
        return None

    from openjarvis.agents.deep_research import DeepResearchAgent

    return DeepResearchAgent(
        engine=engine,
        model=model_name,
        tools=tools,
        **_channel_agent_kwargs(app_state, agent_id),
    )


def build_channel_agent(app_state: Any, agent_id: str) -> Any:
    """Build the agent that answers chat on an in-process bound channel.

    The bound agent's own type, tools and settings are used.  An agent left
    at the creation defaults (type ``monitor_operative`` and no tools), or one
    that cannot be read or built, gets the default channel agent instead: a
    DeepResearchAgent with the knowledge and quick-list tools.  Returns
    ``None`` when no engine is available.
    """
    engine = getattr(app_state, "engine", None)
    if engine is None:
        return None
    meter = SpendMeter()
    engine = meter.wrap(engine)
    record = _bound_agent_record(app_state, agent_id)
    agent = None
    if record is not None and _has_own_setup(record):
        agent = _build_configured_channel_agent(app_state, engine, record, agent_id)
    if agent is None:
        agent = _build_default_channel_agent(app_state, engine, agent_id)
    if agent is not None:
        agent._channel_meter = meter
    return agent


class BoundAgent:
    """Answers a binding's chat with its agent as it is saved at that moment.

    Edits can come from the dashboard, a terminal or a slash command, so the
    record is read before every message. The agent is built again only when its
    type, settings or model changed.
    """

    def __init__(
        self, app_state: Any, agent_id: str, factory: Callable[[Any, str], Any]
    ) -> None:
        self._app_state = app_state
        self._agent_id = agent_id
        self._factory = factory
        self._lock = threading.Lock()
        self._agent: Any = None
        self._setup: Any = None

    def current(self) -> Any:
        """The agent with its present settings, or ``None`` without an engine."""
        return self._for(_bound_agent_record(self._app_state, self._agent_id))

    def _for(self, record: Optional[Dict[str, Any]]) -> Any:
        engine = getattr(self._app_state, "engine", None)
        setup = (
            engine,
            _served_model(self._app_state, engine),
            record and (record.get("agent_type"), record.get("config")),
        )
        with self._lock:
            unreadable = record is None and self._agent is not None
            if self._agent is None or (setup != self._setup and not unreadable):
                self._agent = self._factory(self._app_state, self._agent_id)
                self._setup = setup
            return self._agent

    def run(self, text: str) -> Any:
        work = getattr(self._app_state, "work", None)
        with work.doing(MESSAGE) if work is not None else nullcontext():
            return self._run(text)

    def _run(self, text: str) -> Any:
        from openjarvis.agents._stubs import AgentResult

        record = _bound_agent_record(self._app_state, self._agent_id)
        if record and record.get("status") == "archived":
            return AgentResult(content="This agent was deleted.")
        if record and is_paused(record):
            # Paused in a terminal or a moment ago; its channel stops shortly.
            return AgentResult(content="This agent is paused.")
        if record and over_budget(record):
            self._count(None, None)
            return AgentResult(content=budget_message(record))
        agent = self._for(record)
        if agent is None:
            raise RuntimeError("No model is available to answer.")
        result = None
        try:
            result = agent.run(text)
            return result
        finally:
            self._count(agent, result)

    def _count(self, agent: Any, result: Any) -> None:
        """Add what a message used to the agent's totals. Never raises."""
        manager = getattr(self._app_state, "agent_manager", None)
        meter = getattr(agent, "_channel_meter", None)
        try:
            if isinstance(meter, SpendMeter):
                spend = spend_of(result, meter.take())
                record_spend(manager, self._agent_id, spend)
            bus = getattr(self._app_state, "bus", None)
            stop_if_over_budget(manager, bus, self._agent_id)
        except Exception:
            logger.warning(
                "Could not count a message to agent %s", self._agent_id, exc_info=True
            )


# ---------------------------------------------------------------------------
# Per-type starters
# ---------------------------------------------------------------------------


class _Starter:
    """Lifecycle for one channel type.  Subclasses raise the errors above."""

    channel_type = ""
    #: Whether the channel can be lost after starting and must be watched.
    supervised = True

    def __init__(self, runtime: "ChannelRuntime") -> None:
        self.runtime = runtime

    def secrets(self, config: Dict[str, Any]) -> List[str]:
        return []

    def validate(self, config: Dict[str, Any]) -> None:
        """Raise :class:`FatalStartError` for missing or malformed settings."""

    def exclusive_key(self, config: Dict[str, Any]) -> Optional[str]:
        """Resource that only one binding may hold (for example a bot token)."""
        return None

    def warning(self, config: Dict[str, Any]) -> str:
        return ""

    def start(self, binding: Dict[str, Any]) -> Any:
        raise NotImplementedError

    def is_alive(self, handle: Any) -> bool:
        return True

    def stop(self, handle: Any) -> None:
        """Release *handle*; must be safe to call more than once."""


class _TelegramStarter(_Starter):
    channel_type = "telegram"

    def secrets(self, config: Dict[str, Any]) -> List[str]:
        return [str(config.get("bot_token") or "")]

    def validate(self, config: Dict[str, Any]) -> None:
        token = str(config.get("bot_token") or "").strip()
        if not token:
            raise FatalStartError("No bot_token saved for this Telegram binding.")
        if not _TELEGRAM_TOKEN_RE.match(token):
            raise FatalStartError(
                "The saved Telegram bot_token is not in the 123456:ABC... format "
                "that @BotFather issues."
            )

    def exclusive_key(self, config: Dict[str, Any]) -> Optional[str]:
        return "telegram:" + str(config.get("bot_token") or "").strip()

    def warning(self, config: Dict[str, Any]) -> str:
        if _normalise_chat_ids(config.get("allowed_chat_ids")):
            return ""
        return (
            "allowed_chat_ids is not set, so the bot ignores every message. "
            "Set it to your own chat id."
        )

    def start(self, binding: Dict[str, Any]) -> Any:
        config = binding.get("config") or {}
        token = str(config.get("bot_token") or "").strip()
        self.runtime.telegram_probe(token)

        bridge = self.runtime.ensure_bridge()
        channel = self.runtime.telegram_factory(
            bot_token=token,
            allowed_chat_ids=_normalise_chat_ids(config.get("allowed_chat_ids")),
            parse_mode=str(config.get("parse_mode") or "Markdown"),
            bus=getattr(self.runtime.app_state, "bus", None),
        )
        agent = self.runtime.bound_agent(binding["agent_id"])
        executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"telegram-{binding['id']}"
        )

        def _reply(message: Any) -> None:
            try:
                reply = bridge.handle_incoming(
                    message.sender or message.conversation_id,
                    message.content,
                    key,
                )
            except Exception:
                logger.exception("Telegram message handling failed")
                reply = "Sorry, I couldn't process that right now."
            if reply:
                channel.send(
                    message.conversation_id,
                    reply,
                    conversation_id=getattr(message, "message_id", ""),
                )

        def _on_message(message: Any) -> None:
            # Keep the Telegram poller responsive while the agent works;
            # one worker keeps replies in order.
            try:
                executor.submit(_reply, message)
            except RuntimeError:
                logger.debug("Telegram binding stopped; message dropped")

        channel.on_message(_on_message)
        # _reply reads ``key``; no message arrives before channel.connect().
        key = self.runtime.register_on_bridge(
            bridge, "telegram", binding["id"], channel, agent
        )
        handle = {"channel": channel, "key": key, "executor": executor}
        try:
            channel.connect()
        except Exception as exc:
            self.stop(handle)
            raise RetryableStartError(f"Telegram connect failed: {exc}") from exc
        if not self.is_alive(handle):
            self.stop(handle)
            raise RetryableStartError("Telegram listener did not start.")
        return handle

    def is_alive(self, handle: Any) -> bool:
        from openjarvis.channels._stubs import ChannelStatus

        status = handle["channel"].status()
        return status in (ChannelStatus.CONNECTED, ChannelStatus.CONNECTING)

    def stop(self, handle: Any) -> None:
        if not handle:
            return
        bridge = self.runtime.current_bridge()
        if (
            bridge is not None
            and bridge.get_channel(handle["key"]) is handle["channel"]
        ):
            bridge.unregister_channel(handle["key"])
        try:
            handle["channel"].disconnect()
        except Exception:
            logger.debug("Telegram disconnect failed", exc_info=True)
        handle["executor"].shutdown(wait=False, cancel_futures=True)


class _SendBlueStarter(_Starter):
    channel_type = "sendblue"
    supervised = False

    def secrets(self, config: Dict[str, Any]) -> List[str]:
        return [
            str(config.get("api_secret_key") or ""),
            str(config.get("webhook_secret") or ""),
        ]

    def validate(self, config: Dict[str, Any]) -> None:
        if not config.get("api_key_id") or not config.get("api_secret_key"):
            raise FatalStartError(
                "SendBlue binding is missing api_key_id or api_secret_key."
            )

    def exclusive_key(self, config: Dict[str, Any]) -> Optional[str]:
        # The webhook route serves a single SendBlue channel.
        return "sendblue"

    def start(self, binding: Dict[str, Any]) -> Any:
        from openjarvis.channels._stubs import ChannelStatus
        from openjarvis.channels.sendblue import SendBlueChannel

        config = binding.get("config") or {}
        channel = SendBlueChannel(
            api_key_id=config.get("api_key_id", ""),
            api_secret_key=config.get("api_secret_key", ""),
            from_number=config.get("from_number", ""),
            webhook_secret=config.get("webhook_secret", ""),
        )
        channel.connect()
        if channel.status() == ChannelStatus.ERROR:
            raise FatalStartError("SendBlue channel rejected its credentials.")
        bridge = self.runtime.ensure_bridge()
        agent = self.runtime.bound_agent(binding["agent_id"])
        bridge.register_channel("sendblue", channel, agent)
        self.runtime.app_state.sendblue_channel = channel
        logger.info("SendBlue channel connected: %s", config.get("from_number", ""))
        return {"channel": channel, "key": "sendblue"}

    def stop(self, handle: Any) -> None:
        if not handle:
            return
        state = self.runtime.app_state
        bridge = self.runtime.current_bridge()
        if (
            bridge is not None
            and bridge.get_channel(handle["key"]) is handle["channel"]
        ):
            bridge.unregister_channel(handle["key"])
        if getattr(state, "sendblue_channel", None) is handle["channel"]:
            state.sendblue_channel = None
        handle["channel"].disconnect()


class _SlackStarter(_Starter):
    channel_type = "slack"

    def secrets(self, config: Dict[str, Any]) -> List[str]:
        return [str(config.get("bot_token") or ""), str(config.get("app_token") or "")]

    def validate(self, config: Dict[str, Any]) -> None:
        if not config.get("bot_token") or not config.get("app_token"):
            raise FatalStartError("Slack binding is missing bot_token or app_token.")

    def exclusive_key(self, config: Dict[str, Any]) -> Optional[str]:
        return "slack:" + str(config.get("bot_token") or "").strip()

    def start(self, binding: Dict[str, Any]) -> Any:
        config = binding.get("config") or {}
        engine = getattr(self.runtime.app_state, "engine", None)
        model = getattr(engine, "_model", "qwen3.5:9b") or "qwen3.5:9b"
        try:
            proc = self.runtime.slack_spawner(
                bot_token=config["bot_token"],
                app_token=config["app_token"],
                model=model,
            )
        except OSError as exc:
            raise RetryableStartError(f"Slack daemon failed to start: {exc}") from exc
        logger.info("Slack daemon started (PID %s)", getattr(proc, "pid", "?"))
        return proc

    def is_alive(self, handle: Any) -> bool:
        return handle is not None and handle.poll() is None

    def stop(self, handle: Any) -> None:
        if handle is None or handle.poll() is not None:
            return
        try:
            handle.terminate()
            handle.wait(timeout=5)
        except Exception:
            try:
                handle.kill()
            except Exception:
                logger.debug("Slack daemon kill failed", exc_info=True)


class _IMessageStarter(_Starter):
    channel_type = "imessage"

    def validate(self, config: Dict[str, Any]) -> None:
        if not config.get("identifier"):
            raise FatalStartError("iMessage binding is missing its identifier.")

    def exclusive_key(self, config: Dict[str, Any]) -> Optional[str]:
        return "imessage"

    def start(self, binding: Dict[str, Any]) -> Any:
        config = binding.get("config") or {}
        agent = self.runtime.bound_agent(binding["agent_id"])
        if agent is None:
            raise RetryableStartError("No inference engine available yet.")

        def handler(text: str) -> str:
            result = agent.run(text)
            return result.content or "No results."

        stop_event = threading.Event()
        runner = self.runtime.imessage_runner
        thread = threading.Thread(
            target=runner,
            kwargs={
                "chat_identifier": config["identifier"],
                "handler": handler,
                "stop_event": stop_event,
            },
            daemon=True,
            name=f"imessage-{binding['id']}",
        )
        thread.start()
        return {"thread": thread, "stop_event": stop_event}

    def is_alive(self, handle: Any) -> bool:
        return handle["thread"].is_alive()

    def stop(self, handle: Any) -> None:
        if not handle:
            return
        handle["stop_event"].set()
        handle["thread"].join(timeout=5)


# ---------------------------------------------------------------------------
# Defaults that touch the network or processes (replaced in tests)
# ---------------------------------------------------------------------------


def probe_telegram_token(token: str, timeout: float = 10.0) -> None:
    """Check the token with ``getMe``; distinguish bad tokens from no network."""
    import httpx

    try:
        resp = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=timeout)
    except httpx.HTTPError as exc:
        raise RetryableStartError(
            f"Telegram is not reachable yet ({type(exc).__name__})."
        ) from None
    if resp.status_code in (401, 404):
        raise FatalStartError("Telegram rejected the bot token (unauthorised).")
    if resp.status_code >= 400:
        raise RetryableStartError(f"Telegram returned HTTP {resp.status_code}.")


def _default_telegram_factory(**kwargs: Any) -> Any:
    from openjarvis.channels.telegram import TelegramChannel

    return TelegramChannel(**kwargs)


def _default_slack_spawner(**kwargs: Any) -> Any:
    from openjarvis.channels.slack_daemon import spawn_slack_daemon

    return spawn_slack_daemon(**kwargs)


def _default_imessage_runner(**kwargs: Any) -> None:
    from openjarvis.channels.imessage_daemon import run_daemon

    run_daemon(**kwargs)


def stop_stale_slack_daemon() -> bool:
    """Stop a Slack daemon left behind by a previous server process.

    The PID file is only trusted when that PID still belongs to a Slack daemon
    process, because after a reboot the number may belong to anything.
    """
    from pathlib import Path

    from openjarvis.channels import slack_daemon

    pid_path = Path(slack_daemon._PID_FILE)
    if not pid_path.exists():
        return False
    try:
        pid = int(pid_path.read_text().strip())
    except (OSError, ValueError):
        pid_path.unlink(missing_ok=True)
        return False
    try:
        import psutil

        proc = psutil.Process(pid)
        if _SLACK_DAEMON_MODULE not in " ".join(proc.cmdline()):
            pid_path.unlink(missing_ok=True)
            return False
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        pid_path.unlink(missing_ok=True)
        return False
    pid_path.unlink(missing_ok=True)
    logger.info("Stopped a Slack daemon left over from a previous run (PID %d)", pid)
    return True


# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------


class ChannelRuntime:
    """Owns the live channels started for saved bindings."""

    def __init__(
        self,
        app_state: Any,
        *,
        backoff_base: float = 2.0,
        backoff_cap: float = 300.0,
        settle_seconds: float = 3.0,
        health_interval: float = 15.0,
        follow_interval: float = 5.0,
        platform: str = sys.platform,
        telegram_probe: Callable[[str], None] = probe_telegram_token,
        telegram_factory: Callable[..., Any] = _default_telegram_factory,
        slack_spawner: Callable[..., Any] = _default_slack_spawner,
        imessage_runner: Callable[..., None] = _default_imessage_runner,
        agent_factory: Callable[[Any, str], Any] = build_channel_agent,
        stale_slack_cleanup: Callable[[], Any] = stop_stale_slack_daemon,
    ) -> None:
        self.app_state = app_state
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self.settle_seconds = settle_seconds
        self.health_interval = health_interval
        self.follow_interval = follow_interval
        self.platform = platform
        self.telegram_probe = telegram_probe
        self.telegram_factory = telegram_factory
        self.slack_spawner = slack_spawner
        self.imessage_runner = imessage_runner
        self.agent_factory = agent_factory
        self._stale_slack_cleanup = stale_slack_cleanup
        self._lock = threading.RLock()
        self._bridge_lock = threading.Lock()
        self._statuses: Dict[str, BindingStatus] = {}
        self._workers: Dict[str, _Worker] = {}
        self._owners: Dict[str, str] = {}
        self._stopping = False
        self._stop_event = threading.Event()
        self._follow_lock = threading.Lock()
        self._follower: Optional[threading.Thread] = None
        self._restored = False
        self._starters: Dict[str, _Starter] = {
            cls.channel_type: cls(self)
            for cls in (
                _TelegramStarter,
                _SendBlueStarter,
                _SlackStarter,
                _IMessageStarter,
            )
        }
        # The channel built from ``[channel]`` in config.toml, if any.  Its
        # tokens are off limits so a binding never starts a second poller.
        self._config_channels = self._snapshot_config_channels()

    # -- bridge helpers -----------------------------------------------------

    def _snapshot_config_channels(self) -> List[Any]:
        bridge = getattr(self.app_state, "channel_bridge", None)
        if bridge is None:
            return []
        channels = getattr(bridge, "_channels", None)
        if isinstance(channels, dict):
            return list(channels.values())
        return [bridge]

    def config_channel_tokens(self) -> set:
        tokens = set()
        for channel in self._config_channels:
            token = getattr(channel, "_token", "") or getattr(channel, "_bot_token", "")
            if token:
                tokens.add(str(token))
        return tokens

    def current_bridge(self) -> Any:
        from openjarvis.server.channel_bridge import ChannelBridge

        bridge = getattr(self.app_state, "channel_bridge", None)
        return bridge if isinstance(bridge, ChannelBridge) else None

    def ensure_bridge(self) -> Any:
        """Return the app's ChannelBridge, wrapping a config channel if needed."""
        from openjarvis.server.channel_bridge import ChannelBridge

        with self._bridge_lock:
            existing = getattr(self.app_state, "channel_bridge", None)
            if isinstance(existing, ChannelBridge):
                return existing
            from openjarvis.server.session_store import SessionStore

            channels: Dict[str, Any] = {}
            if existing is not None:
                # Keep the config channel covered by the bridge's disconnect().
                key = getattr(existing, "channel_id", "") or "config"
                channels[str(key)] = existing
            bus = getattr(self.app_state, "bus", None)
            if bus is None:
                from openjarvis.core.events import EventBus

                bus = EventBus()
            bridge = ChannelBridge(
                channels=channels,
                session_store=SessionStore(),
                bus=bus,
                agent_manager=getattr(self.app_state, "agent_manager", None),
            )
            self.app_state.channel_bridge = bridge
            return bridge

    def bound_agent(self, agent_id: str) -> Optional[BoundAgent]:
        """The agent that answers a binding, or ``None`` if none can be built."""
        agent = BoundAgent(self.app_state, agent_id, self.agent_factory)
        return agent if agent.current() is not None else None

    def register_on_bridge(
        self, bridge: Any, channel_type: str, binding_id: str, channel: Any, agent: Any
    ) -> str:
        """Register *channel* on *bridge* under a free key and return the key.

        The key is *channel_type* while no channel holds it, otherwise
        ``channel_type:binding_id``.  The key is chosen and registered under
        one lock, so bindings that start at the same time never share a key.
        """
        with self._bridge_lock:
            taken = bridge.get_channel(channel_type) is not None
            key = f"{channel_type}:{binding_id}" if taken else channel_type
            bridge.register_channel(key, channel, agent)
            return key

    # -- status -------------------------------------------------------------

    def _set(self, binding_id: str, **changes: Any) -> None:
        with self._lock:
            status = self._statuses.get(binding_id)
            if status is None:
                return
            for name, value in changes.items():
                setattr(status, name, value)
            status.updated_at = time.time()

    def statuses(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [s.to_dict() for s in self._statuses.values()]

    def status(self, binding_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            status = self._statuses.get(binding_id)
            return status.to_dict() if status else None

    def backoff_delay(self, failures: int) -> float:
        """Capped exponential backoff: base, 2x base, 4x base, ... up to cap."""
        return min(self.backoff_cap, self.backoff_base * (2 ** max(0, failures - 1)))

    # -- lifecycle ----------------------------------------------------------

    def restore_all(self) -> List[Dict[str, Any]]:
        """Start every saved binding.  Never raises."""
        with self._lock:
            if self._restored:
                return self.statuses()
            self._restored = True
        manager = getattr(self.app_state, "agent_manager", None)
        if manager is None:
            return []
        try:
            agents = list(manager.list_agents() or [])
        except Exception as exc:
            logger.warning("Could not read agents to restore channels: %s", exc)
            return []
        bindings: List[Dict[str, Any]] = []
        for agent in agents:
            agent_id = agent.get("id", agent.get("agent_id", ""))
            try:
                bindings.extend(manager.list_channel_bindings(agent_id) or [])
            except Exception as exc:
                logger.warning("Could not read bindings of agent %s: %s", agent_id, exc)
        if any(b.get("channel_type") == "slack" for b in bindings):
            try:
                self._stale_slack_cleanup()
            except Exception:
                logger.debug("Stale Slack daemon cleanup failed", exc_info=True)
        # Oldest first, so the binding that holds a shared connection is the same
        # one after every start.
        bindings.sort(key=lambda binding: binding.get("position", 0))
        for binding in bindings:
            self.start_binding(binding)
        if bindings:
            logger.info("Restoring %d saved channel binding(s)", len(bindings))
        return self.statuses()

    def start_binding(self, binding: Dict[str, Any]) -> Dict[str, Any]:
        """Start one binding in the background and return its status.  Never raises."""
        binding_id = str(binding.get("id") or "")
        channel_type = str(binding.get("channel_type") or "")
        status = BindingStatus(
            binding_id=binding_id,
            agent_id=str(binding.get("agent_id") or ""),
            channel_type=channel_type,
        )
        try:
            return self._start_binding(binding, status)
        except Exception as exc:
            logger.exception("Channel binding %s could not be started", binding_id)
            status.state = STATE_FAILED
            status.last_error = str(exc)
            with self._lock:
                self._statuses[binding_id] = status
            return status.to_dict()

    def _start_binding(
        self, binding: Dict[str, Any], status: BindingStatus
    ) -> Dict[str, Any]:
        binding_id = status.binding_id
        config = binding.get("config") or {}
        with self._lock:
            if self._stopping:
                status.state = STATE_STOPPED
                status.last_error = "Server is shutting down."
                return status.to_dict()
            existing = self._workers.get(binding_id)
            if existing is not None and binding_id in self._statuses:
                return self._statuses[binding_id].to_dict()
            self._statuses[binding_id] = status
            self._keep_following()

            starter = self._starters.get(status.channel_type)
            if starter is None:
                status.state = STATE_UNSUPPORTED
                status.last_error = (
                    f"{status.channel_type or 'This'} bindings are not started "
                    "automatically."
                )
                return status.to_dict()
            if status.channel_type == "imessage" and self.platform != "darwin":
                status.state = STATE_UNSUPPORTED
                status.last_error = "iMessage needs macOS; skipped on this platform."
                logger.info(
                    "Skipping iMessage binding %s: %s", binding_id, status.last_error
                )
                return status.to_dict()
            try:
                starter.validate(config)
            except FatalStartError as exc:
                status.state = STATE_INVALID_CREDENTIALS
                status.last_error = str(exc)
                logger.warning(
                    "Not starting %s binding %s: %s",
                    status.channel_type,
                    binding_id,
                    exc,
                )
                return status.to_dict()
            status.warning = starter.warning(config)
            if status.warning:
                logger.warning(
                    "%s binding %s: %s", status.channel_type, binding_id, status.warning
                )

            if status.channel_type == "telegram":
                token = str(config.get("bot_token") or "").strip()
                if token in self.config_channel_tokens():
                    status.state = STATE_SKIPPED
                    status.last_error = (
                        "This bot token is already used by the channel configured "
                        "in config.toml; that channel keeps handling it."
                    )
                    logger.info(
                        "Telegram binding %s: %s", binding_id, status.last_error
                    )
                    return status.to_dict()

            key = starter.exclusive_key(config)
            if key is not None:
                owner = self._owners.get(key)
                if owner is not None and owner != binding_id and self._holds(owner):
                    status.state = STATE_SHARED
                    status.shared_with = owner
                    status.last_error = (
                        f"Binding {owner} already runs this {status.channel_type} "
                        "connection; it takes over if that binding is removed."
                    )
                    return status.to_dict()
                self._owners[key] = binding_id

            if self._agent_paused(status.agent_id):
                status.state = STATE_PAUSED
                return status.to_dict()

            worker = _Worker(binding=dict(binding), starter=starter)
            self._workers[binding_id] = worker
            status.state = STATE_CONNECTING
            worker.thread = threading.Thread(
                target=self._supervise,
                args=(worker,),
                daemon=True,
                name=f"channel-restore-{status.channel_type}-{binding_id}",
            )
            worker.thread.start()
            return status.to_dict()

    # -- pausing ------------------------------------------------------------

    def _holds(self, binding_id: str) -> bool:
        """Whether a binding runs, or is only waiting for its agent to resume."""
        status = self._statuses.get(binding_id)
        return binding_id in self._workers or (
            status is not None and status.state == STATE_PAUSED
        )

    def _agent_paused(self, agent_id: str) -> bool:
        record = _bound_agent_record(self.app_state, agent_id)
        return record is not None and is_paused(record)

    def follow_agents(self) -> None:
        """Stop the bindings of paused agents and start those of resumed ones.

        Called at once when the dashboard pauses or resumes an agent, and
        regularly for one changed in a terminal or by a chat command.
        """
        with self._follow_lock:
            with self._lock:
                agent_ids = {status.agent_id for status in self._statuses.values()}
            for agent_id in agent_ids:
                record = _bound_agent_record(self.app_state, agent_id)
                if record is None or self._stopping:
                    continue
                if record.get("status") == "archived":
                    self.stop_agent(agent_id)
                else:
                    self._follow_agent(agent_id, is_paused(record))

    def _follow_agent(self, agent_id: str, paused: bool) -> None:
        with self._lock:
            behind = [
                s.binding_id
                for s in self._statuses.values()
                if s.agent_id == agent_id
                and (
                    s.binding_id in self._workers if paused else s.state == STATE_PAUSED
                )
            ]
        for binding_id in behind:
            binding = self._saved_binding(binding_id)
            if binding is None:
                continue
            if paused:
                logger.info("Agent %s is paused, so its messaging stops", agent_id)
                self.stop_binding(binding_id, remove_status=False, promote=False)
            # For a paused agent this keeps the binding's place and says so.
            self.start_binding(binding)

    def _saved_binding(self, binding_id: str) -> Optional[Dict[str, Any]]:
        manager = getattr(self.app_state, "agent_manager", None)
        try:
            return manager._get_binding(binding_id) if manager else None
        except Exception:
            logger.debug("Could not read binding %s", binding_id, exc_info=True)
            return None

    def _keep_following(self) -> None:
        """Follow the agents from the first binding on."""
        if self._follower is None:
            self._follower = threading.Thread(
                target=self._follow_loop, daemon=True, name="channel-agents"
            )
            self._follower.start()

    def _follow_loop(self) -> None:
        while not self._stop_event.wait(self.follow_interval):
            try:
                self.follow_agents()
            except Exception:
                logger.warning("Messaging could not follow the agents", exc_info=True)

    def _supervise(self, worker: _Worker) -> None:
        binding = worker.binding
        binding_id = str(binding.get("id") or "")
        starter = worker.starter
        secrets = starter.secrets(binding.get("config") or {})
        failures = 0
        attempts = 0
        stop = worker.stop_event
        while not stop.is_set():
            attempts += 1
            self._set(
                binding_id,
                attempts=attempts,
                next_retry_at=None,
                state=STATE_CONNECTING if attempts == 1 else STATE_RECONNECTING,
            )
            try:
                handle = starter.start(binding)
            except FatalStartError as exc:
                message = _redact(str(exc), secrets)
                self._set(
                    binding_id, state=STATE_INVALID_CREDENTIALS, last_error=message
                )
                logger.warning(
                    "%s binding %s will not be retried: %s",
                    starter.channel_type,
                    binding_id,
                    message,
                )
                self._release(binding_id, worker)
                return
            except Exception as exc:
                failures += 1
                if self._wait_retry(worker, failures, _redact(str(exc), secrets)):
                    return
                continue

            with worker.handle_lock:
                worker.handle = handle
            if stop.is_set():
                break

            if starter.supervised and stop.wait(self.settle_seconds):
                break
            if starter.supervised and not starter.is_alive(handle):
                self._drop_handle(worker)
                failures += 1
                if self._wait_retry(
                    worker, failures, "The connection stopped right after starting."
                ):
                    return
                continue

            failures = 0
            self._set(binding_id, state=STATE_CONNECTED, last_error="")
            logger.info("%s binding %s connected", starter.channel_type, binding_id)
            if not starter.supervised:
                return
            lost = False
            while not stop.wait(self.health_interval):
                if not starter.is_alive(handle):
                    lost = True
                    break
            if not lost:
                break
            self._drop_handle(worker)
            failures += 1
            if self._wait_retry(worker, failures, "The connection was lost."):
                return
        self._drop_handle(worker)

    def _wait_retry(self, worker: _Worker, failures: int, message: str) -> bool:
        """Record a failure and sleep; return True if the worker should exit."""
        binding_id = str(worker.binding.get("id") or "")
        delay = self.backoff_delay(failures)
        self._set(
            binding_id,
            state=STATE_RECONNECTING,
            last_error=message,
            next_retry_at=time.time() + delay,
        )
        logger.warning(
            "%s binding %s failed (%s); retrying in %.0fs",
            worker.starter.channel_type,
            binding_id,
            message,
            delay,
        )
        return worker.stop_event.wait(delay)

    def _drop_handle(self, worker: _Worker) -> None:
        with worker.handle_lock:
            handle, worker.handle = worker.handle, None
        if handle is not None:
            try:
                worker.starter.stop(handle)
            except Exception:
                logger.debug("Channel stop failed", exc_info=True)

    def _release(self, binding_id: str, worker: _Worker) -> None:
        """Forget a worker that ended on its own and free its exclusive key."""
        with self._lock:
            if self._workers.get(binding_id) is worker:
                del self._workers[binding_id]
            for key, owner in list(self._owners.items()):
                if owner == binding_id:
                    del self._owners[key]
            successors = [
                s.binding_id
                for s in self._statuses.values()
                if s.state == STATE_SHARED and s.shared_with == binding_id
            ]
        if successors and not self._stopping:
            # A duplicate with different credentials may still work.
            self._promote(successors)

    def stop_binding(
        self,
        binding_id: str,
        *,
        remove_status: bool = True,
        promote: bool = True,
        join_timeout: float = 10.0,
    ) -> bool:
        """Stop a binding's channel.  A shared duplicate takes over if present."""
        with self._lock:
            worker = self._workers.pop(binding_id, None)
            freed = [k for k, owner in self._owners.items() if owner == binding_id]
            for key in freed:
                del self._owners[key]
            if remove_status:
                self._statuses.pop(binding_id, None)
            successors = [
                s.binding_id
                for s in self._statuses.values()
                if s.state == STATE_SHARED and s.shared_with == binding_id
            ]
        if worker is not None:
            worker.stop_event.set()
            if (
                worker.thread is not None
                and worker.thread is not threading.current_thread()
            ):
                # A supervisor still inside a start call notices the stop
                # request when it returns and releases what it started.
                worker.thread.join(timeout=max(0.0, join_timeout))
            self._drop_handle(worker)
        if not remove_status:
            self._set(binding_id, state=STATE_STOPPED, next_retry_at=None)
        if promote and successors and not self._stopping:
            self._promote(successors)
        return worker is not None

    def restart_binding(
        self, binding: Dict[str, Any], wait: float = 5.0
    ) -> Dict[str, Any]:
        """Start a saved binding again and return how that went."""
        binding_id = str(binding.get("id") or "")
        # Duplicates keep waiting: this binding takes its place again at once.
        self.stop_binding(binding_id, promote=False)
        status = self.start_binding(binding)
        deadline = time.monotonic() + wait
        while status["state"] in (STATE_PENDING, STATE_CONNECTING):
            if time.monotonic() > deadline:
                break
            time.sleep(0.05)
            status = self.status(binding_id) or status
        return status

    def stop_agent(self, agent_id: str) -> None:
        """Stop every channel of a deleted agent.

        A channel of another agent that shares the connection takes over.
        """
        with self._lock:
            statuses = [s for s in self._statuses.values() if s.agent_id == agent_id]
        # Waiting duplicates go first, so none of them takes over.
        statuses.sort(key=lambda status: status.state != STATE_SHARED)
        for status in statuses:
            self.stop_binding(status.binding_id)

    def _promote(self, binding_ids: List[str]) -> None:
        for successor in binding_ids:
            binding = self._saved_binding(successor)
            with self._lock:
                self._statuses.pop(successor, None)
            if binding:
                self.start_binding(binding)

    def shutdown(self) -> None:
        """Stop every supervisor and channel this runtime started."""
        self._stop_event.set()
        with self._lock:
            self._stopping = True
            binding_ids = list(self._workers)
            for worker in self._workers.values():
                worker.stop_event.set()
        deadline = time.monotonic() + 10.0
        for binding_id in binding_ids:
            self.stop_binding(
                binding_id,
                remove_status=False,
                promote=False,
                join_timeout=deadline - time.monotonic(),
            )


# ---------------------------------------------------------------------------
# App wiring
# ---------------------------------------------------------------------------


def get_channel_runtime(app_or_state: Any) -> ChannelRuntime:
    """Return the runtime stored on the app, creating it when missing."""
    state = getattr(app_or_state, "state", app_or_state)
    runtime = getattr(state, "channel_runtime", None)
    if runtime is None:
        runtime = ChannelRuntime(state)
        state.channel_runtime = runtime
    return runtime


def _status_router() -> Any:
    router = APIRouter(prefix="/v1/channels", tags=["channels"])

    @router.get("/bindings/status")
    async def binding_status(request: Request) -> Dict[str, Any]:
        """Per-binding connection state, for showing reconnecting in the UI."""
        runtime = getattr(request.app.state, "channel_runtime", None)
        return {"bindings": runtime.statuses() if runtime is not None else []}

    return router


def install_channel_runtime(app: Any, *, restore: bool = True) -> ChannelRuntime:
    """Attach the runtime, its status route and start-up/shutdown hooks."""
    runtime = get_channel_runtime(app)
    app.include_router(_status_router())

    async def _restore() -> None:
        # Supervisors run in threads; this returns straight away.
        runtime.restore_all()

    async def _shutdown() -> None:
        runtime.shutdown()

    if restore:
        app.router.on_startup.append(_restore)
    # Run before the app's own shutdown handler, which disconnects the bridge,
    # so no supervisor reconnects a channel while the server stops.
    app.router.on_shutdown.insert(0, _shutdown)
    return runtime


__all__ = [
    "BindingStatus",
    "BoundAgent",
    "ChannelRuntime",
    "FatalStartError",
    "RetryableStartError",
    "SUPPORTED_TYPES",
    "build_channel_agent",
    "get_channel_runtime",
    "install_channel_runtime",
    "probe_telegram_token",
    "stop_stale_slack_daemon",
]
