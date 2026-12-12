"""Refuse requests that a web page outside Jarvis could have sent.

The API server runs on the user's own machine and, by default, without an API
key. Two browser tricks could still reach it from any web site:

* DNS rebinding. A page on ``evil.example`` re-points that name at 127.0.0.1,
  so the browser treats the server as part of the attacker's site. Its
  requests still carry ``Host: evil.example``, so the server only answers
  ``localhost``, IP addresses, its bind host and configured host names.
* Cross-site requests. CORS only stops a page reading the reply: a "simple"
  POST, a form or a WebSocket from another site still runs the handler. A
  WebSocket handshake, or a request with any method other than GET, HEAD or
  OPTIONS, is refused when the browser reports that it came from a page
  outside the allowed origins (or from the server itself).

Programs that are not browsers (the CLI, the desktop buddy's main process,
the Voice Clip proxy, launcher health checks, webhook senders) send no
``Origin`` header, so they are not affected.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

__all__ = ["ALLOWED_HOSTS_ENV", "LocalRequestGuard", "hosts_from_env"]

#: Comma-separated extra host names, added to ``[server] allowed_hosts``.
ALLOWED_HOSTS_ENV = "OPENJARVIS_ALLOWED_HOSTS"

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Sec-Fetch-Site values that mean another site's page sent the request.
_FOREIGN_SITES = frozenset({"cross-site", "same-site"})
# Webhook senders reach the server through a tunnel whose public name is not
# known in advance, and every webhook route checks the sender's signature or
# shared secret itself. Origin checks still apply to these paths.
_HOST_CHECK_EXEMPT_PREFIXES = ("/webhooks/",)
_DEFAULT_PORTS = {"http": 80, "https": 443}
_BAD_HOST_CHARS = frozenset("/\\@?# \t")
_MAX_ECHO = 120


def _ip_literal(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def _split_host(value: str) -> tuple[str, int | None] | None:
    """Return the lower-case name and port of a Host header, or None if malformed."""
    value = value.strip()
    if not value or any(ch in _BAD_HOST_CHARS for ch in value):
        return None
    try:
        parts = urlsplit(f"//{value}")
        name = parts.hostname
        port = parts.port
    except ValueError:
        return None
    name = (name or "").rstrip(".")
    if not name:
        return None
    return name, port


def _host_name(entry: str) -> str:
    """Normalise a configured host entry (bare name, ``name:port`` or URL)."""
    entry = entry.strip()
    if "://" in entry:
        try:
            entry = urlsplit(entry).netloc
        except ValueError:
            return ""
    parsed = _split_host(entry)
    return parsed[0] if parsed else ""


def _split_origin(value: str) -> tuple[str, str, int | None] | None:
    """Return the scheme, host name and port of an origin, or None if opaque."""
    try:
        parts = urlsplit(value.strip())
        scheme = parts.scheme.lower()
        name = parts.hostname
        port = parts.port
    except ValueError:
        return None
    name = (name or "").rstrip(".")
    if not scheme or not name or "@" in parts.netloc or parts.path not in ("", "/"):
        return None
    return scheme, name, port


def _origin_key(value: str) -> str:
    """Canonical ``scheme://host[:port]`` form, or '' for opaque origins."""
    parsed = _split_origin(value)
    if parsed is None:
        return ""
    scheme, name, port = parsed
    if ":" in name:
        name = f"[{name}]"
    if port is None or port == _DEFAULT_PORTS.get(scheme):
        return f"{scheme}://{name}"
    return f"{scheme}://{name}:{port}"


def _echo(value: str) -> str:
    value = value.strip()
    return value if len(value) <= _MAX_ECHO else value[:_MAX_ECHO] + "..."


def hosts_from_env() -> list[str]:
    """Extra host names from ``OPENJARVIS_ALLOWED_HOSTS``."""
    raw = os.environ.get(ALLOWED_HOSTS_ENV, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


class LocalRequestGuard:
    """ASGI middleware enforcing the Host and Origin rules described above.

    Parameters
    ----------
    allowed_origins:
        Browser origins trusted to call the API (the CORS allowlist). ``*``
        and the opaque ``null`` origin are never trusted.
    allowed_hosts:
        Host names accepted in addition to ``localhost`` and IP addresses,
        such as the bind host or a name the user reaches the server by.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_origins: Iterable[str] = (),
        allowed_hosts: Iterable[str] = (),
    ) -> None:
        self.app = app
        self._origins = frozenset(
            key for key in (_origin_key(o) for o in allowed_origins) if key
        )
        self._hosts = frozenset(
            name for name in (_host_name(h) for h in allowed_hosts) if name
        ) | {"localhost"}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        detail = self.refusal(scope)
        if detail is None:
            await self.app(scope, receive, send)
            return
        logger.warning(
            "Refused %s %s: %s",
            scope.get("method", "WebSocket"),
            scope.get("path", ""),
            detail,
        )
        await self._refuse(scope, receive, send, detail)

    # -- rules ---------------------------------------------------------------

    def host_allowed(self, host: str) -> bool:
        parsed = _split_host(host)
        if parsed is None:
            return False
        name = parsed[0]
        return _ip_literal(name) or name in self._hosts

    def origin_allowed(self, origin: str, host: str | None) -> bool:
        key = _origin_key(origin)
        if not key:
            return False
        if key in self._origins:
            return True
        # Same origin: a page this server delivered itself, such as the built
        # dashboard served from the API port.
        parsed_origin = _split_origin(origin)
        parsed_host = _split_host(host) if host else None
        if parsed_origin is None or parsed_host is None:
            return False
        scheme, name, port = parsed_origin
        default = _DEFAULT_PORTS.get(scheme)
        if default is None:
            return False
        host_name, host_port = parsed_host
        return name == host_name and (port or default) == (host_port or default)

    def refusal(self, scope: Scope) -> str | None:
        """Return why the request must be refused, or None to let it through."""
        headers = Headers(scope=scope)
        host = headers.get("host")
        path = scope.get("path", "")
        if (
            host is not None
            and not path.startswith(_HOST_CHECK_EXEMPT_PREFIXES)
            and not self.host_allowed(host)
        ):
            return (
                f"Host '{_echo(host)}' is not a local address. Reach Jarvis "
                "through 127.0.0.1 or localhost, or add this name to "
                "[server] allowed_hosts in config.toml."
            )
        if scope["type"] == "http" and scope.get("method", "") in _SAFE_METHODS:
            return None
        origin = headers.get("origin")
        if origin is not None:
            if self.origin_allowed(origin, host):
                return None
            return (
                f"Requests from pages on '{_echo(origin)}' are not allowed. "
                "If this is your own app, add its origin to [server] "
                "extra_origins in config.toml."
            )
        if headers.get("sec-fetch-site", "").strip().lower() in _FOREIGN_SITES:
            return "Requests sent by pages on other sites are not allowed."
        return None

    # -- responses -----------------------------------------------------------

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, detail: str) -> None:
        response = JSONResponse({"detail": detail}, status_code=403)
        if scope["type"] == "websocket":
            message = await receive()
            if message.get("type") != "websocket.connect":
                return
            if "websocket.http.response" not in scope.get("extensions", {}):
                # Closing before accept makes the server answer the upgrade
                # request with 403, just without the JSON body.
                await send({"type": "websocket.close", "code": 1008})
                return
        await response(scope, receive, send)
