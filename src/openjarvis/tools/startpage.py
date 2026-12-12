"""Add a link to the user's start page board, stored in Supabase.

The board is one JSON document per account in the ``boards`` table. Its
``version`` must go up by exactly one on every save; that is how open start
page tabs notice a change, and the update is conditional on the version read
so a save from another device in between is never overwritten.

Credentials:

* The Supabase project URL and its public (anon or publishable) key are tool
  credentials (``STARTPAGE_SUPABASE_URL`` and ``STARTPAGE_SUPABASE_KEY``)
  in ``credentials.toml``.
* The signed-in session lives in the encrypted Jarvis vault under
  ``startpage.session``. Sign in with ``jarvis buddy login-startpage``.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional, Protocol
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

TOOL_NAME = "add_url_to_startpage"
URL_KEY = "STARTPAGE_SUPABASE_URL"
ANON_KEY = "STARTPAGE_SUPABASE_KEY"
SESSION_VAULT_KEY = "startpage.session"
VERIFIER_VAULT_KEY = "startpage.code_verifier"

HOME_PAGE_NAME = "Home"
TABLE = "boards"

# Where the emailed link lands. Must be listed under Redirect URLs in the
# Supabase project's authentication settings.
REDIRECT_PORT = 17888
REDIRECT_PATH = "/auth"
REDIRECT_URL = f"http://localhost:{REDIRECT_PORT}{REDIRECT_PATH}"
LINK_WAIT_SECONDS = 15 * 60

_REFRESH_MARGIN_SECONDS = 60
_MAX_TITLE_BYTES = 200_000
_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) openjarvis-startpage"


class StartpageError(RuntimeError):
    """A problem the user can act on; the message is safe to show."""


# ---------------------------------------------------------------------------
# Board helpers (pure)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LinkGroup:
    id: str
    name: str
    page: str
    count: int


def list_link_groups(state: dict[str, Any]) -> list[LinkGroup]:
    """Link groups in display order, with the name of the page they sit on."""
    pages = state.get("pages") or []
    pages = [p for p in pages if isinstance(p, dict)]
    first = pages[0] if pages else None

    def page_name(page_id: Any) -> str:
        fallback = (first or {}).get("name") or HOME_PAGE_NAME
        if not page_id:
            return fallback
        for page in pages:
            if page.get("id") == page_id:
                return page.get("name") or fallback
        return fallback

    groups = state.get("groups") or {}
    out: list[LinkGroup] = []
    for gid in state.get("groupOrder") or []:
        group = groups.get(gid)
        if not isinstance(group, dict) or group.get("kind") is not None:
            continue
        out.append(
            LinkGroup(
                id=gid,
                name=str(group.get("name", "")),
                page=page_name(group.get("page")),
                count=len(group.get("bookmarkIds") or []),
            )
        )
    return out


_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalise_url(raw: str) -> str:
    """Add ``https://`` when missing and tidy the link like a browser does."""
    trimmed = (raw or "").strip()
    if not trimmed:
        raise StartpageError("No link was given.")
    with_scheme = trimmed if _SCHEME_RE.match(trimmed) else f"https://{trimmed}"
    try:
        parts = urlsplit(with_scheme)
        port = parts.port
    except ValueError:
        raise StartpageError("That does not look like a valid link.") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise StartpageError("Only web links can go on the start page.")
    host = (parts.hostname or "").lower()
    if not host or any(ch.isspace() for ch in with_scheme):
        raise StartpageError("That does not look like a valid link.")
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    netloc = host
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        netloc = f"{host}:{port}"
    if parts.username or parts.password:
        userinfo = parts.username or ""
        if parts.password:
            userinfo += f":{parts.password}"
        netloc = f"{userinfo}@{netloc}"
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, parts.query, parts.fragment))


def add_bookmark_to_state(
    state: dict[str, Any], group_id: str, bookmark: dict[str, Any]
) -> dict[str, Any]:
    """The start page reducer's rule: only link groups take links; ids never repeat."""
    groups = state.get("groups") or {}
    group = groups.get(group_id)
    if not isinstance(group, dict) or group.get("kind") is not None:
        raise StartpageError(f"Group {group_id} cannot hold links.")
    bookmarks = state.get("bookmarks") or {}
    if bookmark["id"] in bookmarks:
        raise StartpageError(f"Bookmark id {bookmark['id']} already exists.")
    next_group = {
        **group,
        "bookmarkIds": [*(group.get("bookmarkIds") or []), bookmark["id"]],
    }
    return {
        **state,
        "groups": {**groups, group_id: next_group},
        "bookmarks": {**bookmarks, bookmark["id"]: bookmark},
    }


def find_existing_bookmark(
    state: dict[str, Any], url: str
) -> Optional[tuple[dict[str, Any], Optional[dict[str, Any]]]]:
    target = url.rstrip("/").lower()
    for bookmark in (state.get("bookmarks") or {}).values():
        if not isinstance(bookmark, dict):
            continue
        if str(bookmark.get("url", "")).rstrip("/").lower() == target:
            group = next(
                (
                    g
                    for g in (state.get("groups") or {}).values()
                    if isinstance(g, dict)
                    and bookmark.get("id") in (g.get("bookmarkIds") or [])
                ),
                None,
            )
            return bookmark, group
    return None


def match_group_by_hint(
    groups: list[LinkGroup], hint: Optional[str]
) -> Optional[LinkGroup]:
    """A hint like "AI" or "the volunteer group" picks a group by name, loosely."""
    if not hint:
        return None
    needle = hint.strip().lower()
    if not needle:
        return None
    for group in groups:
        if group.name.strip().lower() == needle or group.id == hint.strip():
            return group
    partial = [
        g
        for g in groups
        if needle in g.name.lower()
        or (g.name.strip() and g.name.strip().lower() in needle)
    ]
    return partial[0] if len(partial) == 1 else None


def parse_group_choice(answer: str, groups: list[LinkGroup]) -> Optional[LinkGroup]:
    """Pull a group out of free text, tolerating quotes, prose and names for ids."""
    text = (answer or "").strip()
    for group in groups:
        if group.id and group.id in text:
            return group
    cleaned = re.sub(r"^[\"'`\s]+|[\"'`\s.]+$", "", text).lower()
    for group in groups:
        if group.name.strip().lower() == cleaned:
            return group
    return None


def title_from_html(text: str) -> Optional[str]:
    og = re.search(
        r"<meta[^>]+property=[\"']og:title[\"'][^>]+content=[\"']([^\"']+)[\"']",
        text,
        re.IGNORECASE,
    )
    title = og.group(1) if og else None
    if title is None:
        match = re.search(r"<title[^>]*>([\s\S]*?)</title>", text, re.IGNORECASE)
        title = match.group(1) if match else None
    if not title:
        return None
    decoded = re.sub(r"\s+", " ", html.unescape(title).replace("\xa0", " ")).strip()
    return decoded or None


def fetch_title(url: str, client: Optional[httpx.Client] = None) -> str:
    """The page's title, or its host name when the page cannot be read."""
    fallback = re.sub(r"^www\.", "", urlsplit(url).hostname or url)
    own = client is None
    http = client or httpx.Client(timeout=6.0, follow_redirects=True)
    try:
        response = http.get(url, headers={"user-agent": _USER_AGENT})
        if response.status_code >= 400:
            return fallback
        return title_from_html(response.text[:_MAX_TITLE_BYTES]) or fallback
    except Exception:  # noqa: BLE001 - any failure means "use the host name"
        return fallback
    finally:
        if own:
            http.close()


def code_from_redirect_location(location: Optional[str]) -> Optional[str]:
    """Pull the one-time code out of a sign-in link or the page it redirects to."""
    if not location:
        return None
    try:
        parts = urlsplit(location)
    except ValueError:
        return None
    if not parts.scheme:
        return None
    query = parse_qs(parts.query).get("code")
    if query:
        return query[0]
    fragment = parse_qs(parts.fragment).get("code")
    return fragment[0] if fragment else None


# ---------------------------------------------------------------------------
# Secret storage
# ---------------------------------------------------------------------------


class SecretStore(Protocol):
    def get(self, key: str) -> Optional[str]: ...

    def set(self, key: str, value: str) -> None: ...

    def delete(self, key: str) -> None: ...


class VaultStore:
    """The encrypted Jarvis vault (``jarvis vault``)."""

    def _module(self):
        from openjarvis.cli import vault_cmd

        return vault_cmd

    def get(self, key: str) -> Optional[str]:
        value = self._module()._load_vault().get(key)
        return value if isinstance(value, str) else None

    def set(self, key: str, value: str) -> None:
        vault = self._module()
        try:
            data = vault._load_vault()
            data[key] = value
            vault._save_vault(data)
        except ImportError as exc:
            raise StartpageError(str(exc)) from None

    def delete(self, key: str) -> None:
        vault = self._module()
        data = vault._load_vault()
        if key in data:
            del data[key]
            vault._save_vault(data)


def load_project_settings() -> tuple[str, str]:
    """The Supabase project URL and public key from Jarvis credentials."""
    from openjarvis.core.credentials import get_tool_credential

    url = (get_tool_credential(TOOL_NAME, URL_KEY) or "").strip().rstrip("/")
    key = (get_tool_credential(TOOL_NAME, ANON_KEY) or "").strip()
    return url, key


def save_project_settings(url: str, key: str) -> None:
    from openjarvis.core.credentials import save_credential

    clean = url.strip().rstrip("/")
    if not re.match(r"^https://[^\s/]+$", clean):
        raise StartpageError(
            "The Supabase address must look like https://xyz.supabase.co"
        )
    save_credential(TOOL_NAME, URL_KEY, clean)
    save_credential(TOOL_NAME, ANON_KEY, key.strip())


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)[:64]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _error_text(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return f"Supabase answered with status {response.status_code}."
    if isinstance(data, dict):
        for key in ("error_description", "msg", "message", "error"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value
    return f"Supabase answered with status {response.status_code}."


@dataclass(slots=True)
class AddResult:
    message: str
    added: bool = False
    needs_group: bool = False
    groups: tuple[LinkGroup, ...] = ()


class StartpageClient:
    """Signs in to the start page's Supabase project and edits its board."""

    def __init__(
        self,
        url: str,
        key: str,
        *,
        store: Optional[SecretStore] = None,
        http: Optional[httpx.Client] = None,
        title_fetcher: Optional[Callable[[str], str]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.url = url.rstrip("/")
        self.key = key
        self._store = store or VaultStore()
        self._http = http or httpx.Client(timeout=15.0)
        self._title_fetcher = title_fetcher or fetch_title
        self._clock = clock
        self._lock = threading.RLock()
        self._listener: Optional[ThreadingHTTPServer] = None
        self._listener_timer: Optional[threading.Timer] = None

    @classmethod
    def from_credentials(cls, **kwargs: Any) -> "StartpageClient":
        url, key = load_project_settings()
        return cls(url, key, **kwargs)

    @property
    def configured(self) -> bool:
        return bool(self.url and self.key)

    def _require_configured(self) -> None:
        if not self.configured:
            raise StartpageError(
                "The start page is not set up yet. Run 'jarvis buddy login-startpage'."
            )

    def _headers(self, token: Optional[str] = None) -> dict[str, str]:
        return {
            "apikey": self.key,
            "Authorization": f"Bearer {token or self.key}",
            "Content-Type": "application/json",
        }

    # -- session -----------------------------------------------------------

    def _load_session(self) -> Optional[dict[str, Any]]:
        raw = self._store.get(SESSION_VAULT_KEY)
        if not raw:
            return None
        try:
            session = json.loads(raw)
        except ValueError:
            return None
        return session if isinstance(session, dict) else None

    def _save_session(self, payload: dict[str, Any]) -> dict[str, Any]:
        access = payload.get("access_token")
        refresh = payload.get("refresh_token")
        if not access or not refresh:
            raise StartpageError("Supabase did not return a session.")
        expires_at = payload.get("expires_at")
        if not isinstance(expires_at, (int, float)):
            expires_at = self._clock() + float(payload.get("expires_in") or 3600)
        user = payload.get("user") or {}
        session = {
            "access_token": access,
            "refresh_token": refresh,
            "expires_at": float(expires_at),
            "user_id": user.get("id", ""),
            "email": user.get("email", ""),
        }
        self._store.set(SESSION_VAULT_KEY, json.dumps(session))
        return session

    def _refresh(self, session: dict[str, Any]) -> dict[str, Any]:
        response = self._http.post(
            f"{self.url}/auth/v1/token",
            params={"grant_type": "refresh_token"},
            headers=self._headers(),
            json={"refresh_token": session["refresh_token"]},
        )
        if response.status_code >= 400:
            if response.status_code in (400, 401, 403):
                self._store.delete(SESSION_VAULT_KEY)
                raise StartpageError(
                    "The start page sign-in has expired. "
                    "Run 'jarvis buddy login-startpage'."
                )
            raise StartpageError(_error_text(response))
        return self._save_session(response.json())

    def session(self) -> Optional[dict[str, Any]]:
        """The current session, refreshed when it is about to expire."""
        with self._lock:
            session = self._load_session()
            if session is None:
                return None
            if (
                float(session.get("expires_at", 0)) - self._clock()
                < _REFRESH_MARGIN_SECONDS
            ):
                session = self._refresh(session)
            return session

    def status(self) -> dict[str, Any]:
        if not self.configured:
            return {"configured": False, "signedIn": False, "email": None}
        session = self._load_session()
        return {
            "configured": True,
            "signedIn": session is not None,
            "email": (session or {}).get("email") or None,
        }

    # -- sign-in -----------------------------------------------------------

    def send_code(self, email: str, *, listen: bool = True) -> None:
        """Email a sign-in code and link. Clicking the link finishes sign-in here."""
        self._require_configured()
        address = (email or "").strip()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", address):
            raise StartpageError("Enter the email address you use for the start page.")
        verifier, challenge = _pkce_pair()
        self._store.set(VERIFIER_VAULT_KEY, verifier)
        if listen:
            self.listen_for_link()
        response = self._http.post(
            f"{self.url}/auth/v1/otp",
            params={"redirect_to": REDIRECT_URL},
            headers=self._headers(),
            json={
                "email": address,
                "create_user": False,
                "code_challenge": challenge,
                "code_challenge_method": "s256",
            },
        )
        if response.status_code >= 400:
            self.stop_listening()
            raise StartpageError(_error_text(response))

    def verify(self, email: str, code_or_link: str) -> dict[str, Any]:
        """Accept the 6 digit code, or the whole emailed link pasted in unclicked."""
        self._require_configured()
        text = (code_or_link or "").strip()
        if re.match(r"^https?://", text, re.IGNORECASE):
            return self.exchange_code(self.code_from_link(text))
        token = re.sub(r"\s", "", text)
        if not token:
            raise StartpageError("Paste the code or the link from the email.")
        response = self._http.post(
            f"{self.url}/auth/v1/verify",
            headers=self._headers(),
            json={"type": "email", "email": email.strip(), "token": token},
        )
        if response.status_code >= 400:
            raise StartpageError(_error_text(response))
        session = self._save_session(response.json())
        self.stop_listening()
        return session

    def code_from_link(self, link: str) -> str:
        """Follow a pasted link without a browser to find the code it carries.

        The link is one-shot, so it must not have been clicked already.
        """
        direct = code_from_redirect_location(link)
        if direct:
            return direct
        response = self._http.get(link, follow_redirects=False, timeout=10.0)
        location = response.headers.get("location", "")
        code = code_from_redirect_location(location)
        if code:
            return code
        problem = re.search(r"error_description=([^&]+)", location)
        if problem:
            from urllib.parse import unquote_plus

            raise StartpageError(unquote_plus(problem.group(1)))
        raise StartpageError(
            f"That link gave no sign-in code (status {response.status_code}). "
            "It may have been used already."
        )

    def exchange_code(self, code: str) -> dict[str, Any]:
        verifier = self._store.get(VERIFIER_VAULT_KEY)
        if not verifier:
            raise StartpageError("Send a new sign-in email first, then use its link.")
        response = self._http.post(
            f"{self.url}/auth/v1/token",
            params={"grant_type": "pkce"},
            headers=self._headers(),
            json={"auth_code": code, "code_verifier": verifier},
        )
        if response.status_code >= 400:
            raise StartpageError(_error_text(response))
        session = self._save_session(response.json())
        self._store.delete(VERIFIER_VAULT_KEY)
        self.stop_listening()
        return session

    def listen_for_link(self) -> None:
        """Serve the redirect address until a code arrives or the wait runs out."""
        with self._lock:
            if self._listener is not None:
                return
            client = self

            class _Handler(BaseHTTPRequestHandler):
                def log_message(self, *args: Any) -> None:  # silence access logs
                    return

                def _reply(self, status: int, body: str) -> None:
                    page = (
                        "<!doctype html><meta charset='utf-8'>"
                        "<title>Start page sign-in</title>"
                        "<body style='font-family:sans-serif;padding:2em'>"
                        f"<p>{body}</p></body>"
                    ).encode("utf-8")
                    self.send_response(status)
                    self.send_header("content-type", "text/html; charset=utf-8")
                    self.send_header("content-length", str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)

                def do_GET(self) -> None:  # noqa: N802 - http.server API
                    parts = urlsplit(self.path)
                    if parts.path != REDIRECT_PATH:
                        return self._reply(404, "Nothing here.")
                    query = parse_qs(parts.query)
                    problem = (query.get("error_description") or [None])[0]
                    code = (query.get("code") or [None])[0]
                    if problem:
                        return self._reply(
                            400, f"Sign-in failed: {html.escape(problem)}"
                        )
                    if not code:
                        return self._reply(400, "That link carried no sign-in code.")
                    try:
                        client.exchange_code(code)
                    except Exception as exc:  # noqa: BLE001
                        return self._reply(
                            400, f"Sign-in failed: {html.escape(str(exc))}"
                        )
                    return self._reply(200, "Signed in. You can close this tab.")

            try:
                server = ThreadingHTTPServer(("127.0.0.1", REDIRECT_PORT), _Handler)
            except OSError as exc:
                raise StartpageError(
                    f"Could not listen on {REDIRECT_URL}: {exc}"
                ) from None
            server.daemon_threads = True
            self._listener = server
            threading.Thread(
                target=server.serve_forever, name="startpage-signin", daemon=True
            ).start()
            timer = threading.Timer(LINK_WAIT_SECONDS, self.stop_listening)
            timer.daemon = True
            timer.start()
            self._listener_timer = timer

    def stop_listening(self) -> None:
        with self._lock:
            server, self._listener = self._listener, None
            timer, self._listener_timer = self._listener_timer, None
        if timer is not None:
            timer.cancel()
        if server is not None:
            # shutdown() blocks until serve_forever returns; run it off-thread
            # because this can be called from a request handler thread.
            threading.Thread(
                target=lambda: (server.shutdown(), server.server_close()), daemon=True
            ).start()

    def sign_out(self) -> None:
        session = self._load_session()
        if session is not None and self.configured:
            try:
                self._http.post(
                    f"{self.url}/auth/v1/logout",
                    params={"scope": "local"},
                    headers=self._headers(session.get("access_token")),
                )
            except httpx.HTTPError:
                pass
        self._store.delete(SESSION_VAULT_KEY)
        self._store.delete(VERIFIER_VAULT_KEY)

    # -- board -------------------------------------------------------------

    def _signed_in(self) -> dict[str, Any]:
        self._require_configured()
        session = self.session()
        if session is None or not session.get("user_id"):
            raise StartpageError(
                "Not signed in to the start page yet. "
                "Run 'jarvis buddy login-startpage'."
            )
        return session

    def fetch_board(self) -> tuple[int, dict[str, Any]]:
        session = self._signed_in()
        response = self._http.get(
            f"{self.url}/rest/v1/{TABLE}",
            params={"select": "version,state", "user_id": f"eq.{session['user_id']}"},
            headers=self._headers(session["access_token"]),
        )
        if response.status_code >= 400:
            raise StartpageError(_error_text(response))
        rows = response.json()
        if not isinstance(rows, list) or not rows:
            raise StartpageError("The start page has no saved board yet.")
        row = rows[0]
        state = row.get("state")
        version = row.get("version")
        if not isinstance(state, dict) or not isinstance(version, int):
            raise StartpageError("The saved board is not in the expected format.")
        return version, state

    def save_board(self, state: dict[str, Any], base: int) -> bool:
        """Save only if nobody else saved since *base*; returns whether it saved."""
        session = self._signed_in()
        response = self._http.patch(
            f"{self.url}/rest/v1/{TABLE}",
            params={
                "user_id": f"eq.{session['user_id']}",
                "version": f"eq.{base}",
                "select": "version",
            },
            headers={
                **self._headers(session["access_token"]),
                "Prefer": "return=representation",
            },
            json={"state": state, "version": base + 1},
        )
        if response.status_code >= 400:
            raise StartpageError(_error_text(response))
        rows = response.json()
        return isinstance(rows, list) and len(rows) > 0

    def groups(self) -> list[LinkGroup]:
        _, state = self.fetch_board()
        return list_link_groups(state)

    def add_url(self, raw_url: str, hint: Optional[str] = None) -> AddResult:
        """Find the title, pick the group, insert, and save; retry once on a clash."""
        url = normalise_url(raw_url)
        title: Optional[str] = None
        for _attempt in range(2):
            version, state = self.fetch_board()
            existing = find_existing_bookmark(state, url)
            if existing:
                bookmark, group = existing
                where = f' in "{group.get("name")}"' if group else ""
                return AddResult(
                    f"That link is already on the start page{where} "
                    f'as "{bookmark.get("title")}".'
                )
            groups = list_link_groups(state)
            if not groups:
                raise StartpageError("The start page has no link groups to put it in.")
            group = match_group_by_hint(groups, hint)
            if group is None and hint:
                group = parse_group_choice(hint, groups)
            if group is None and len(groups) == 1:
                group = groups[0]
            if group is None:
                names = "; ".join(f"{g.name} ({g.page} page)" for g in groups)
                lead = (
                    f'No group matches "{hint}". '
                    if hint
                    else "Which group should it go in? "
                )
                return AddResult(
                    f"{lead}Groups: {names}. Call {TOOL_NAME} again with group_hint "
                    "set to the best fitting group name.",
                    needs_group=True,
                    groups=tuple(groups),
                )
            if title is None:
                title = self._title_fetcher(url)
            bookmark = {"id": str(uuid.uuid4()), "title": title, "url": url}
            updated = add_bookmark_to_state(state, group.id, bookmark)
            if self.save_board(updated, version):
                return AddResult(
                    f'Added "{title}" to {group.name} on the {group.page} page.',
                    added=True,
                )
        raise StartpageError("The start page kept changing while saving. Try again.")


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


@ToolRegistry.register("add_url_to_startpage")
class AddUrlToStartpageTool(BaseTool):
    """Add a web link to the user's start page."""

    tool_id = TOOL_NAME
    is_local = False

    def __init__(
        self,
        client_factory: Optional[Callable[[], StartpageClient]] = None,
        **_: Any,
    ) -> None:
        self._client_factory = client_factory or StartpageClient.from_credentials

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=TOOL_NAME,
            description=(
                "Add a web link to the user's personal start page. Use when the "
                "user asks to add, save, bookmark or put a URL on the start "
                "page. Pass group_hint when the user names a group; without "
                "one, the tool lists the groups so you can pick the best fit "
                "and call it again."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The link to add, exactly as the user gave it.",
                    },
                    "group_hint": {
                        "type": "string",
                        "description": "Optional group or category name for the link.",
                    },
                },
                "required": ["url"],
                "additionalProperties": False,
            },
            category="productivity",
            latency_estimate=2.0,
            timeout_seconds=40.0,
            required_capabilities=["network:fetch"],
            metadata={"requires_api_key": f"{URL_KEY},{ANON_KEY}"},
        )

    def execute(self, **params: Any) -> ToolResult:
        url = params.get("url")
        hint = params.get("group_hint")
        if not isinstance(url, str) or not url.strip():
            return self._fail("No link was given.")
        if hint is not None and not isinstance(hint, str):
            return self._fail("group_hint must be text.")
        try:
            result = self._client_factory().add_url(url, hint or None)
        except StartpageError as exc:
            return self._fail(str(exc))
        except httpx.HTTPError:
            return self._fail("Could not reach the start page service.")
        return ToolResult(
            tool_name=TOOL_NAME,
            content=result.message,
            metadata={
                "added": result.added,
                "needs_group": result.needs_group,
                "groups": [g.name for g in result.groups],
            },
        )

    @staticmethod
    def _fail(message: str) -> ToolResult:
        return ToolResult(tool_name=TOOL_NAME, content=message, success=False)


__all__ = [
    "AddResult",
    "AddUrlToStartpageTool",
    "LinkGroup",
    "REDIRECT_URL",
    "StartpageClient",
    "StartpageError",
    "VaultStore",
    "add_bookmark_to_state",
    "code_from_redirect_location",
    "fetch_title",
    "find_existing_bookmark",
    "list_link_groups",
    "load_project_settings",
    "match_group_by_hint",
    "normalise_url",
    "parse_group_choice",
    "save_project_settings",
    "title_from_html",
]
