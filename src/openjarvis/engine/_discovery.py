"""Engine discovery — probe running engines and aggregate available models."""

from __future__ import annotations

import logging
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Tuple
from urllib.parse import urlsplit

from openjarvis.core.config import JarvisConfig
from openjarvis.core.registry import EngineRegistry
from openjarvis.engine._base import InferenceEngine

logger = logging.getLogger(__name__)

_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
# A listening loopback socket accepts in well under a millisecond, even while
# the server behind it is busy, so this only has to cover scheduling delays.
_PORT_CHECK_SECONDS = 0.25

# How long ``jarvis serve`` gives a local engine that is still starting (for
# example Ollama right after login) before it reports the engine as missing.
LOCAL_ENGINE_WAIT_SECONDS = 15.0
_WAIT_POLL_SECONDS = 0.5


def _host_and_port(engine: Any) -> Tuple[str, int] | None:
    """``(hostname, port)`` of *engine*'s ``_host`` URL, or None without one."""
    host = getattr(engine, "_host", None)
    if not isinstance(host, str):
        return None
    try:
        parts = urlsplit(host)
        name, port = parts.hostname, parts.port
    except ValueError:
        return None
    if not name:
        return None
    if port is None:
        port = 443 if parts.scheme == "https" else 80
    return name, port


def _is_cloud(engine: Any) -> bool:
    return bool(getattr(engine, "is_cloud", False))


def _is_own_server(engine: Any, config: JarvisConfig) -> bool:
    """Return True when *engine* points at this Jarvis API server.

    vLLM and Uzu default to port 8000, the API server's own port. The server
    answers ``/v1/models`` (and its web UI answers any other path with 200),
    so without this check discovery takes the running server for an engine.
    """
    server = getattr(config, "server", None)
    server_port = getattr(server, "port", None)
    if not isinstance(server_port, int):
        return False
    address = _host_and_port(engine)
    if address is None:
        return False
    name, port = address
    if port != server_port:
        return False
    return name in _LOOPBACK_NAMES or name == getattr(server, "host", None)


def _nothing_listening(engine: InferenceEngine) -> bool:
    """Return True when *engine* points at a loopback port with no listener.

    On Windows a connection to a closed local port is refused only after
    about two seconds, and ``localhost`` is tried as ``::1`` and then as
    ``127.0.0.1``, so each ``health()`` of an engine that is not running costs
    two to four seconds. A plain TCP connect with a short timeout answers the
    same question much faster. Engines without a loopback ``_host`` are never
    skipped.
    """
    address = _host_and_port(engine)
    if address is None:
        return False
    name, port = address
    if name not in _LOOPBACK_NAMES:
        return False
    try:
        addresses = socket.getaddrinfo(name, port, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for family, socktype, proto, _canonname, address in addresses:
        try:
            with socket.socket(family, socktype, proto) as sock:
                sock.settimeout(_PORT_CHECK_SECONDS)
                sock.connect(address)
                return False
        except OSError:
            continue
    return True


def _healthy(engine: InferenceEngine) -> bool:
    """``engine.health()``, skipped for local engines that are not running."""
    if _nothing_listening(engine):
        return False
    return engine.health()


def _healthy_within(key: str, engine: InferenceEngine, wait_seconds: float) -> bool:
    """Return True once *engine* is healthy, checking for up to *wait_seconds*.

    Cloud engines are checked once: their health depends on API keys and
    installed packages, which do not change while waiting.
    """
    if _healthy(engine):
        return True
    if wait_seconds <= 0 or _is_cloud(engine):
        return False
    address = getattr(engine, "_host", None)
    logger.warning(
        "Engine %r%s is not answering yet; waiting up to %.0f s for it",
        key,
        f" at {address}" if address else "",
        wait_seconds,
    )
    start = time.monotonic()
    deadline = start + wait_seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(_WAIT_POLL_SECONDS, remaining))
        if _healthy(engine):
            logger.warning(
                "Engine %r answered after %.1f s", key, time.monotonic() - start
            )
            return True


# Map registry keys to config host attribute (None = no host arg)
_HOST_MAP: Dict[str, str | None] = {
    "ollama": "ollama_host",
    "vllm": "vllm_host",
    "llamacpp": "llamacpp_host",
    "sglang": "sglang_host",
    "mlx": "mlx_host",
    "lmstudio": "lmstudio_host",
    "exo": "exo_host",
    "nexa": "nexa_host",
    "uzu": "uzu_host",
    "apple_fm": "apple_fm_host",
    "lemonade": "lemonade_host",
    "cloud": None,
    "litellm": None,
    "gemma_cpp": None,
    # In-process: drives the Apple FM SDK directly, so there is no host.
    "afm": None,
}


def _make_engine(key: str, config: JarvisConfig) -> InferenceEngine:
    """Instantiate a registered engine with the appropriate config host."""
    cls = EngineRegistry.get(key)

    # LiteLLM cannot enumerate every model supported by every provider.  Its
    # list_models() contract therefore advertises the configured default
    # model, which must be supplied when discovery constructs the engine.
    if key == "litellm":
        return cls(default_model=config.intelligence.default_model or None)

    # gemma_cpp: pass config fields instead of host
    if key == "gemma_cpp":
        cfg = config.engine.gemma_cpp
        return cls(
            model_path=cfg.model_path or None,
            tokenizer_path=cfg.tokenizer_path or None,
            model_type=cfg.model_type or None,
            num_threads=cfg.num_threads,
        )

    # afm: in-process engine, configured by behaviour rather than a host
    if key == "afm":
        cfg = config.engine.afm
        return cls(
            instructions=cfg.instructions,
            use_case=cfg.use_case,
            guardrails=cfg.guardrails,
            sampling=cfg.sampling,
        )

    if key == "ollama":
        cfg = config.engine.ollama
        return cls(host=cfg.host or None, keep_alive=cfg.keep_alive)

    host_attr = _HOST_MAP.get(key)
    if host_attr is not None:
        host = getattr(config.engine, host_attr, None)
        if host:
            return cls(host=host)
    return cls()


def _maybe_register_mining_sidecar_engine() -> None:
    """If a mining sidecar exists with a ``vllm_endpoint``, register a derived
    vLLM engine class pointing at it.  Idempotent.  Quiet on error.

    The trigger is the *shape* of the sidecar (presence of ``vllm_endpoint``),
    not the value of its ``provider`` field — this leaves room for future
    non-engine-replacing providers (e.g., a hypothetical cpu-pearl) whose
    sidecars don't include ``vllm_endpoint``.
    """
    try:
        from openjarvis.mining import Sidecar
        from openjarvis.mining._constants import SIDECAR_PATH
    except ImportError:
        return

    if EngineRegistry.contains("vllm-pearl-mining"):
        return  # idempotent

    payload = Sidecar.read(SIDECAR_PATH)
    if payload is None:
        return

    endpoint = payload.get("vllm_endpoint")
    model = payload.get("model")
    if not endpoint or not model:
        return  # data-driven gate: no vllm_endpoint → don't register

    from openjarvis.engine._openai_compat import _OpenAICompatibleEngine

    # Strip a trailing "/v1" path segment so _default_host is the bare
    # base URL and _api_prefix="/v1" combines correctly in request paths.
    api_prefix = "/v1"
    base_url = endpoint.rstrip("/")
    if base_url.endswith(api_prefix):
        base_url = base_url[: -len(api_prefix)]

    _cls = type(
        "VllmPearlMiningEngine",
        (_OpenAICompatibleEngine,),
        {
            "engine_id": "vllm-pearl-mining",
            "_default_host": base_url,
            "_api_prefix": api_prefix,
        },
    )
    EngineRegistry.register_value("vllm-pearl-mining", _cls)


def discover_engines(config: JarvisConfig) -> List[Tuple[str, InferenceEngine]]:
    """Probe registered engines and return ``[(key, instance)]`` for healthy ones.

    Results are sorted with the config default engine first.
    """
    _maybe_register_mining_sidecar_engine()

    # Probe engines concurrently: each health() does a blocking network
    # check with its own timeout, so a serial loop costs the SUM of all
    # probe timeouts (dead localhost ports especially). Running them in
    # threads collapses that to roughly the slowest single probe. The
    # healthy.sort() below normalizes order, so completion order is
    # irrelevant and the result is identical to the serial version (#263).
    keys = list(EngineRegistry.keys())

    def _probe(key: str) -> Tuple[str, InferenceEngine] | None:
        try:
            engine = _make_engine(key, config)
            if _is_own_server(engine, config):
                logger.debug("Engine %r points at this Jarvis server; skipped", key)
                return None
            if _healthy(engine):
                return (key, engine)
        except Exception as exc:
            logger.debug("Engine %r failed during discovery: %s", key, exc)
        return None

    healthy: List[Tuple[str, InferenceEngine]] = []
    if keys:
        with ThreadPoolExecutor(max_workers=len(keys)) as pool:
            for result in pool.map(_probe, keys):
                if result is not None:
                    healthy.append(result)

    default_key = config.engine.default

    def sort_key(item: Tuple[str, Any]) -> Tuple[int, str]:
        return (0 if item[0] == default_key else 1, item[0])

    healthy.sort(key=sort_key)
    return healthy


def discover_models(
    engines: List[Tuple[str, InferenceEngine]],
) -> Dict[str, List[str]]:
    """Call ``list_models()`` on each engine and return a dict."""
    result: Dict[str, List[str]] = {}
    for key, engine in engines:
        try:
            result[key] = engine.list_models()
        except Exception as exc:
            logger.debug("Failed to list models for engine %r: %s", key, exc)
            result[key] = []
    return result


def get_engine(
    config: JarvisConfig,
    engine_key: str | None = None,
    model: str | None = None,
    *,
    wait_seconds: float = 0.0,
) -> Tuple[str, InferenceEngine] | None:
    """Get a specific engine by key, or the default with a named fallback.

    An explicit ``engine_key`` is authoritative and is never silently
    substituted. When the configured default engine is unavailable, another
    engine is used only if it is on the allowed side of the local/cloud
    boundary, and the replacement is logged:

    - a local default (Ollama, LM Studio, ...) falls back only to another
      local engine, never to a cloud one;
    - a cloud default prefers another cloud engine, then a local one;
    - an unknown default prefers a local engine.

    When *model* is given, an engine is selected only if it can actually
    serve that model (``engine.can_serve(model)``). This stops the cloud
    fallback from being chosen — when the local engine is down — for a model
    whose provider client is missing, which otherwise surfaces as a confusing
    "OpenAI client not available" instead of a helpful "start your local
    engine" message (see #532). When *model* is ``None`` selection stays
    model-agnostic (unchanged behaviour).

    *wait_seconds* gives the requested engine (``engine_key``, or else the
    default) that long to start answering when it is a local engine, before
    giving up or falling back. Per-request callers leave it at 0.

    Returns ``(key, engine_instance)`` or ``None`` if no engine is available.
    """

    def _serves(engine: InferenceEngine) -> bool:
        return model is None or engine.can_serve(model)

    if engine_key:
        if not EngineRegistry.contains(engine_key):
            logger.warning("Requested engine %r is not registered", engine_key)
            return None
        try:
            engine = _make_engine(engine_key, config)
            if _healthy_within(engine_key, engine, wait_seconds) and _serves(engine):
                return (engine_key, engine)
        except Exception as exc:
            logger.debug("Engine %r health check failed: %s", engine_key, exc)
        logger.warning(
            "Requested engine %r is unavailable%s; no substitute was selected",
            engine_key,
            f" for model {model!r}" if model else "",
        )
        return None

    default_key = config.engine.default
    default_is_cloud: bool | None = None
    problem = "it is not set" if not default_key else "it is not registered"
    if default_key and EngineRegistry.contains(default_key):
        default_cls = EngineRegistry.get(default_key)
        default_is_cloud = bool(getattr(default_cls, "is_cloud", False))
        problem = "it could not be created"
        try:
            engine = _make_engine(default_key, config)
            default_is_cloud = _is_cloud(engine)
            address = getattr(engine, "_host", None)
            problem = "no healthy reply" + (f" from {address}" if address else "")
            if _healthy_within(default_key, engine, wait_seconds):
                if _serves(engine):
                    return (default_key, engine)
                problem = f"it cannot serve model {model!r}"
        except Exception as exc:
            logger.debug("Engine %r health check failed: %s", default_key, exc)

    usable = [
        (key, engine)
        for key, engine in discover_engines(config)
        if key != default_key and _serves(engine)
    ]
    local = [item for item in usable if not _is_cloud(item[1])]
    cloud = [item for item in usable if _is_cloud(item[1])]
    if default_is_cloud is False:
        candidates = local
    elif default_is_cloud:
        candidates = cloud + local
    else:
        candidates = local + cloud

    if not candidates:
        skipped = ""
        if cloud:
            skipped = (
                f"; cloud engine(s) {', '.join(repr(k) for k, _ in cloud)} were "
                "not used because the default engine is local. Start "
                f"{default_key!r}, or set [engine] default to a cloud engine"
            )
        logger.warning(
            "Default engine %r is unavailable (%s) and no other %s is running%s",
            default_key,
            problem,
            "local engine" if default_is_cloud is False else "engine",
            skipped,
        )
        return None

    chosen = candidates[0]
    chosen_is_cloud = _is_cloud(chosen[1])
    if default_is_cloud is not None and chosen_is_cloud != default_is_cloud:
        boundary = " across the local/cloud boundary"
    elif default_is_cloud is None and chosen_is_cloud:
        boundary = ", a cloud engine"
    else:
        boundary = ""
    logger.warning(
        "Default engine %r is unavailable (%s); using %r%s",
        default_key,
        problem,
        chosen[0],
        boundary,
    )
    return chosen


__all__ = [
    "LOCAL_ENGINE_WAIT_SECONDS",
    "discover_engines",
    "discover_models",
    "get_engine",
]
