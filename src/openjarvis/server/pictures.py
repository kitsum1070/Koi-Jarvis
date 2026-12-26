"""Pictures in chat: what may be sent, and which models may see them.

Pictures stay on this PC. A request that would send one anywhere else is
refused here, whatever the client checked before.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from openjarvis.server.models import ChatMessage

MAX_PICTURES = 4
MAX_PICTURE_BYTES = 5 * 1024 * 1024


class PictureError(ValueError):
    """The pictures in a request cannot be used; the text says why."""


def _is_picture(data: bytes) -> bool:
    return data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) or (
        data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    )


def check_pictures(messages: Sequence[ChatMessage]) -> bool:
    """Whether *messages* hold pictures. Raises ``PictureError`` for unusable ones."""
    pictures = 0
    for message in messages:
        if not message.images:
            continue
        if message.role != "user":
            raise PictureError("Only user messages can hold pictures.")
        pictures += len(message.images)
        if pictures > MAX_PICTURES:
            raise PictureError(f"Send at most {MAX_PICTURES} pictures at a time.")
        for encoded in message.images:
            if len(encoded) > MAX_PICTURE_BYTES * 4 // 3 + 4:
                size = MAX_PICTURE_BYTES // (1024 * 1024)
                raise PictureError(f"A picture is larger than {size} MB.")
            try:
                data = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                data = b""
            if not _is_picture(data):
                raise PictureError("Pictures must be PNG, JPEG or WebP files.")
    return pictures > 0


def _on_this_pc(address: str) -> bool:
    host = urlsplit(address if "://" in address else f"//{address}").hostname or ""
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    # 0.0.0.0 is what OLLAMA_HOST holds when Ollama also listens to the network.
    return ip.is_loopback or ip.is_unspecified


def _runs_in_cloud(model: str, what: str) -> str:
    return f"{model} runs in the cloud, and {what} stay on this PC."


def away_from_this_pc(engine: Any, model: str, what: str) -> str | None:
    """Why *model* on *engine* may not be sent *what*, or None if it runs here.

    *what* is "pictures" or "files". Raises ``EngineConnectionError`` if Ollama
    does not answer.
    """
    from openjarvis.agents.metering import serving_engine
    from openjarvis.engine.ollama import OllamaEngine
    from openjarvis.server.cloud_router import is_cloud_model

    # Ollama passes models with a cloud tag ("gpt-oss:120b-cloud") on to its
    # own servers.
    tag = model.strip().lower().partition(":")[2]
    if is_cloud_model(model) or tag == "cloud" or tag.endswith(("-cloud", ":cloud")):
        return _runs_in_cloud(model, what)
    try:
        serving = serving_engine(engine, model)
    except ValueError:
        return f"{model} is not installed."
    if getattr(serving, "is_cloud", False) is True:
        return _runs_in_cloud(model, what)
    # An engine without an address runs inside Jarvis.
    host = getattr(serving, "_host", None)
    if isinstance(host, str) and not _on_this_pc(host):
        name = "Ollama" if isinstance(serving, OllamaEngine) else model
        return f"{name} runs on another computer, and {what} stay on this PC."
    if isinstance(serving, OllamaEngine):
        details = serving.show(model)
        if not details:
            return f"{model} is not installed."
        if details.get("remote_host") or details.get("remote_model"):
            return _runs_in_cloud(model, what)
    return None


def picture_refusal(engine: Any, model: str) -> str | None:
    """Why *model* on *engine* may not be sent pictures, or None if it may.

    Raises ``EngineConnectionError`` if Ollama does not answer.
    """
    from openjarvis.agents.metering import serving_engine
    from openjarvis.engine.ollama import OllamaEngine

    refusal = away_from_this_pc(engine, model, "pictures")
    if refusal is not None:
        return refusal
    serving = serving_engine(engine, model)
    if not isinstance(serving, OllamaEngine):
        return f"Pictures need a model that runs in Ollama, and {model} does not."
    if "vision" not in (serving.show(model).get("capabilities") or []):
        return f"{model} cannot look at pictures."
    return None


__all__ = [
    "MAX_PICTURES",
    "MAX_PICTURE_BYTES",
    "PictureError",
    "away_from_this_pc",
    "check_pictures",
    "picture_refusal",
]
