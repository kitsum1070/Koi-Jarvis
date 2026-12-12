"""Ask mode chats: one conversation at a time with Jarvis or Claude Code.

The phone sends each message with the AI it wants (the *target*), then
long-polls ``/chat/events`` for what happens: the question as the AI got it,
Claude Code's steps, permission requests, replies and the end of each turn.
The conversation lives here, so the phone can sleep, reload or come back
later and carry on where it left off.

Targets:

    {"kind": "jarvis", "model": ""}                  Jarvis, its default model
    {"kind": "jarvis", "model": "qwen3:8b"}          Jarvis, a model it lists
    {"kind": "claude", "folder": "D:\\\\work\\\\app",
     "model": "sonnet", "mode": "default"}           Claude Code in that folder

Claude Code only starts in folders from ``[voiceclip] claude_folders`` (each
folder and the folders directly inside it).
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from openjarvis.voiceclip.jarvis_proxy import JarvisError

KINDS = ("jarvis", "claude")
CLAUDE_MODELS = ("", "opus", "sonnet", "haiku")
CLAUDE_MODES = ("default", "acceptEdits", "plan")
MAX_TEXT = 8000
MAX_EVENTS = 400
MAX_WAIT = 25.0
_SKIP_DIRS = {"node_modules", "__pycache__", "venv", "env", "site-packages"}


class ChatError(Exception):
    """A problem with a chat request, with a code the phone page understands."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def list_folders(roots: list[str]) -> list[str]:
    """Each root and the visible folders directly inside it, without repeats."""
    seen: set[str] = set()
    found: list[str] = []
    for root in roots:
        base = Path(root).expanduser()
        if not base.is_dir():
            continue
        try:
            children = sorted(
                (
                    p
                    for p in base.iterdir()
                    if p.is_dir()
                    and not p.name.startswith((".", "_", "$"))
                    and p.name.lower() not in _SKIP_DIRS
                ),
                key=lambda p: p.name.lower(),
            )
        except OSError:
            children = []
        for p in [base, *children]:
            key = os.path.normcase(os.path.abspath(p))
            if key not in seen:
                seen.add(key)
                found.append(str(p))
    return found


@dataclass
class Target:
    kind: str = "jarvis"
    model: str = ""  # empty: the AI's default
    folder: str = ""  # Claude Code only
    mode: str = "default"  # Claude Code only

    @classmethod
    def parse(cls, raw: Any) -> Target:
        if raw is None:
            return cls()
        if not isinstance(raw, dict):
            raise ChatError("bad_target", "target must be an object")
        kind = str(raw.get("kind") or "jarvis")
        if kind not in KINDS:
            raise ChatError("bad_target", f"unknown AI: {kind}")
        model = str(raw.get("model") or "")[:200]
        if kind == "jarvis":
            return cls(kind="jarvis", model=model)
        mode = str(raw.get("mode") or "default")
        if model not in CLAUDE_MODELS:
            raise ChatError("bad_target", f"unknown Claude model: {model}")
        if mode not in CLAUDE_MODES:
            raise ChatError("bad_target", f"unknown permission mode: {mode}")
        return cls(
            kind="claude", model=model, folder=str(raw.get("folder") or ""), mode=mode
        )

    def same_session(self, other: Target | None) -> bool:
        """Same conversation: same AI, and for Claude Code the same folder."""
        if other is None or other.kind != self.kind:
            return False
        return self.kind != "claude" or _same_path(self.folder, other.folder)

    def label(self) -> str:
        name = "Claude Code" if self.kind == "claude" else "Jarvis"
        return f"{name} {self.model}" if self.model else name


# ---- describing tool calls for a small screen ----


def _short_path(path: str, cwd: str) -> str:
    if not path or not cwd:
        return path
    try:
        rel = os.path.relpath(path, cwd)
    except ValueError:  # another drive
        return path
    return path if rel.startswith("..") else rel


def _one_line(text: str, limit: int = 160) -> str:
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return line if len(line) <= limit else line[: limit - 3] + "..."


def summarise_tool(name: str, data: Any, cwd: str = "") -> str:
    """One line saying what a tool call does, e.g. ``git status`` or a path."""
    d = data if isinstance(data, dict) else {}
    if name in ("Bash", "PowerShell"):
        return _one_line(str(d.get("command", "")))
    if name in ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        return _short_path(str(d.get("file_path") or d.get("notebook_path") or ""), cwd)
    if name in ("Glob", "Grep"):
        where = _short_path(str(d.get("path", "")), cwd)
        return _one_line(str(d.get("pattern", "")) + (f"  ({where})" if where else ""))
    if name == "WebFetch":
        return _one_line(str(d.get("url", "")))
    if name in ("WebSearch", "ToolSearch"):
        return _one_line(str(d.get("query", "")))
    if name in ("Task", "Agent"):
        return _one_line(str(d.get("description") or d.get("subagent_type") or ""))
    if name == "TodoWrite":
        todos = d.get("todos")
        return f"{len(todos)} items" if isinstance(todos, list) else ""
    if name == "AskUserQuestion":
        qs = d.get("questions")
        if isinstance(qs, list) and qs and isinstance(qs[0], dict):
            return _one_line(str(qs[0].get("question", "")))
        return ""
    if name == "ExitPlanMode":
        return ""
    return _one_line(json.dumps(d, ensure_ascii=False))


def _clip(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "\n..."


def _diff(old: str, new: str, limit: int = 1500) -> str:
    minus = "\n".join("- " + line for line in _clip(old, limit).splitlines())
    plus = "\n".join("+ " + line for line in _clip(new, limit).splitlines())
    return f"{minus}\n{plus}".strip()


def tool_detail(name: str, data: Any, cwd: str = "") -> str:
    """The part of a tool call worth reading before approving it."""
    d = data if isinstance(data, dict) else {}
    path = _short_path(str(d.get("file_path", "")), cwd)
    if name in ("Bash", "PowerShell"):
        detail = str(d.get("command", ""))
        if d.get("description"):
            detail += f"\n\n# {d['description']}"
        return detail
    if name == "Edit":
        return f"{path}\n\n" + _diff(
            str(d.get("old_string", "")), str(d.get("new_string", ""))
        )
    if name == "MultiEdit":
        edits = d.get("edits") if isinstance(d.get("edits"), list) else []
        parts = [
            _diff(str(e.get("old_string", "")), str(e.get("new_string", "")), 600)
            for e in edits[:5]
            if isinstance(e, dict)
        ]
        more = f"\n\n({len(edits) - 5} more edits)" if len(edits) > 5 else ""
        return f"{path}\n\n" + "\n\n".join(parts) + more
    if name == "Write":
        return f"{path}\n\n" + _clip(str(d.get("content", "")), 1500)
    return _clip(json.dumps(d, ensure_ascii=False, indent=1), 2000)


def _questions(data: Any) -> list[dict]:
    qs = data.get("questions") if isinstance(data, dict) else None
    out = []
    for q in qs if isinstance(qs, list) else []:
        if not isinstance(q, dict):
            continue
        options = [
            {
                "label": str(o.get("label", "")),
                "description": str(o.get("description", "")),
            }
            for o in (q.get("options") if isinstance(q.get("options"), list) else [])
            if isinstance(o, dict)
        ]
        out.append(
            {
                "question": str(q.get("question", "")),
                "header": str(q.get("header", "")),
                "multi": bool(q.get("multiSelect")),
                "options": options,
            }
        )
    return out


def approval_view(ev: dict, cwd: str = "") -> dict:
    """What the phone shows for one permission request."""
    tool = str(ev.get("tool", ""))
    data = ev.get("input")
    view = {
        "id": str(ev.get("id", "")),
        "tool": tool,
        "title": str(ev.get("title", "")),
        "subtitle": str(ev.get("subtitle", "") or ev.get("path", "")),
        "reason": str(ev.get("reason", "")),
        "can_always": bool(ev.get("can_always")),
        "sub": bool(ev.get("sub")),
    }
    if tool == "AskUserQuestion":
        view["form"] = "question"
        view["questions"] = _questions(data)
    elif tool == "ExitPlanMode":
        view["form"] = "plan"
        view["plan"] = str(data.get("plan", "")) if isinstance(data, dict) else ""
    else:
        view["form"] = "tool"
        view["summary"] = summarise_tool(tool, data, cwd)
        view["detail"] = tool_detail(tool, data, cwd)
    return view


# ---- Claude Code runner ----


class ClaudeLauncher:
    """Installs the runner once (in the background) and starts sessions."""

    def __init__(
        self,
        prepare: Callable[[], tuple[Path, str]] | None = None,
        session_factory: Callable[..., Any] | None = None,
    ):
        self._prepare_fn = prepare
        self._factory = session_factory
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._runner: tuple[Path, str] | None = None
        self._error = ""
        self._preparing = False

    def prepare_async(self) -> None:
        with self._lock:
            if self._runner or self._preparing:
                return
            self._preparing = True
            self._done.clear()
        threading.Thread(target=self._prepare, daemon=True).start()

    def _prepare(self) -> None:
        fn = self._prepare_fn
        if fn is None:
            from openjarvis.agents.claude_code import ensure_runner as fn
        runner, error = None, ""
        try:
            runner = fn()
        except Exception as exc:  # noqa: BLE001 - reported to the phone
            stderr = getattr(exc, "stderr", b"") or b""
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", "replace")
            error = f"{exc}" + (f"\n{stderr.strip()[-400:]}" if stderr else "")
        with self._lock:
            self._runner, self._error, self._preparing = runner, error, False
        self._done.set()

    def status(self) -> tuple[bool, str, str]:
        """``(ready, code, detail)``; starts preparing when nothing has yet."""
        with self._lock:
            runner, preparing, error = self._runner, self._preparing, self._error
        if runner:
            return True, "", ""
        if error:
            return False, "claude_unavailable", error
        if not preparing:
            self.prepare_async()
        return False, "claude_preparing", "Claude Code is being set up on the PC"

    def start(self, **kwargs: Any) -> Any:
        with self._lock:
            runner = self._runner
        if runner is None:
            self.prepare_async()
            self._done.wait(timeout=300)
            with self._lock:
                runner, error = self._runner, self._error
            if runner is None:
                raise ChatError(
                    "claude_unavailable", error or "Claude Code is not ready", 503
                )
        factory = self._factory
        if factory is None:
            from openjarvis.voiceclip.claude_session import ClaudeSession as factory
        session = factory(runner_dir=runner[0], node=runner[1], **kwargs)
        session.start()
        return session


# ---- the conversation ----


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


class ChatHub:
    """The phone's AI conversation: events, the chosen AI and open approvals."""

    def __init__(
        self,
        *,
        jarvis: Any = None,
        claude: ClaudeLauncher | None = None,
        folders: list[str] | None = None,
        log: Callable[..., None] | None = None,
        echo: Callable[[str], None] | None = None,
        max_events: int = MAX_EVENTS,
    ):
        self.jarvis = jarvis
        self.claude = claude
        self._roots = list(folders or []) or [str(Path.home())]
        self._log = log or (lambda *parts: None)
        self._echo = echo or (lambda line: print(line, flush=True))
        self._max_events = max_events
        self._cond = threading.Condition()
        self._events: list[dict] = []
        self._seq = 0
        self._chat = _new_id()
        self._target: Target | None = None
        self._busy = False
        self._started = 0.0
        self._turn = 0  # bumped by stop and new chat; late Jarvis replies are dropped
        self._session: Any = None
        self._token: object | None = None  # identifies the live Claude session
        self._announced: object | None = None  # session whose start was shown
        self._session_id = ""
        self._resume = ""  # Claude session to resume after the runner stopped
        self._cwd = ""
        self._pending: dict[str, dict] = {}
        self._denied: set[str] = set()
        self._stopped = False
        self._jarvis_reset = True

    # ---- events ----

    def _emit(self, kind: str, **data: Any) -> dict:
        """Add an event; the caller holds ``self._cond``."""
        self._seq += 1
        event = {"seq": self._seq, "kind": kind, "time": round(time.time(), 1), **data}
        self._events.append(event)
        if len(self._events) > self._max_events:
            del self._events[: len(self._events) - self._max_events]
        self._cond.notify_all()
        return event

    def events(self, after: int = 0, chat: str = "", wait: float = 0.0) -> dict:
        """Events after ``after`` in chat ``chat``; all of them for another chat.

        Waits up to ``wait`` seconds for something new (long polling).
        """
        deadline = time.monotonic() + max(0.0, min(float(wait), MAX_WAIT))
        with self._cond:
            while chat == self._chat and self._seq <= after:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            if chat != self._chat:
                after = 0
            return {
                "chat": self._chat,
                "seq": self._seq,
                "events": [e for e in self._events if e["seq"] > after],
                "busy": self._busy,
                "target": asdict(self._target) if self._target else None,
                "pending": list(self._pending),
            }

    # ---- what the phone can pick ----

    def folders(self) -> list[str]:
        return list_folders(self._roots)

    def check_folder(self, folder: str) -> str:
        if not folder:
            raise ChatError("bad_folder", "pick a folder for Claude Code")
        for allowed in self.folders():
            if _same_path(folder, allowed):
                return allowed
        raise ChatError("bad_folder", "that folder is not in claude_folders")

    def options(self) -> dict:
        jarvis: dict[str, Any] = {"available": False, "default": "", "models": []}
        if self.jarvis is None:
            jarvis.update(
                code="ask_off", error="Ask Jarvis is switched off on the server"
            )
        else:
            try:
                default, models = self.jarvis.models()
                jarvis.update(available=True, default=default, models=models)
            except JarvisError as exc:
                jarvis.update(code=exc.code, error=exc.message)
        claude: dict[str, Any] = {
            "available": False,
            "models": list(CLAUDE_MODELS),
            "modes": list(CLAUDE_MODES),
            "folders": [],
        }
        if self.claude is None:
            claude.update(
                code="claude_off", error="Claude Code is switched off on the server"
            )
        else:
            ready, code, detail = self.claude.status()
            claude.update(available=ready, folders=self.folders())
            if not ready:
                claude.update(code=code, error=detail)
        with self._cond:
            return {
                "jarvis": jarvis,
                "claude": claude,
                "target": asdict(self._target) if self._target else None,
                "busy": self._busy,
                "chat": self._chat,
            }

    # ---- commands from the phone ----

    def send(
        self, text: str, target: Target, *, new: bool = False, source: str = ""
    ) -> dict:
        text = (text or "").strip()[:MAX_TEXT]
        if not text:
            return {"question": ""}
        if target.kind == "jarvis" and self.jarvis is None:
            raise ChatError("ask_off", "Ask Jarvis is switched off on the server", 503)
        if target.kind == "claude":
            if self.claude is None:
                raise ChatError(
                    "claude_off", "Claude Code is switched off on the server", 503
                )
            target.folder = self.check_folder(target.folder)
        start_claude = False
        with self._cond:
            same = not new and target.same_session(self._target)
            if same and self._busy and target.kind == "jarvis":
                raise ChatError("busy", "Jarvis is still answering", 409)
            if not same and (self._events or self._session is not None):
                self._new_chat_locked()  # an empty chat is simply reused
            previous = self._target
            self._target = target
            self._emit("user", text=text, label=target.label(), source=source[:60])
            self._busy = True
            self._stopped = False
            self._started = time.monotonic()
            chat = self._chat
            if target.kind == "jarvis":
                reset, self._jarvis_reset = self._jarvis_reset, False
                threading.Thread(
                    target=self._ask_jarvis,
                    args=(text, target.model, reset, self._turn),
                    daemon=True,
                ).start()
                session = None
            else:
                session = self._session
                if session is not None and previous is not None:
                    if previous.mode != target.mode:
                        session.set_mode(target.mode)
                    if previous.model != target.model:
                        session.set_model(target.model)
                start_claude = session is None
        self._log("chat", f"to={target.label()}", f"text={text!r}")
        self._echo(f"[chat] {target.label()} <- {text}")
        if start_claude:
            session = self._start_claude(target)
        if session is not None:
            session.send(text)
        return {"question": text, "label": target.label(), "chat": chat}

    def answer(
        self,
        perm_id: str,
        allow: bool,
        *,
        always: bool = False,
        answers: dict[str, str] | None = None,
        message: str = "",
        mode: str = "",
    ) -> None:
        with self._cond:
            if self._pending.pop(perm_id, None) is None:
                raise ChatError("no_approval", "that request is no longer waiting", 409)
            if not allow:
                self._denied.add(perm_id)
            session = self._session
            self._emit("approval_done", id=perm_id, allow=allow, always=always)
        self._log("approval", f"id={perm_id}", f"allow={allow}", f"always={always}")
        self._echo(f"[chat] {'allowed' if allow else 'denied'} {perm_id}")
        if session is not None:
            session.respond(
                perm_id,
                allow,
                always=always,
                answers=answers,
                message=message[:2000],
                mode=mode if mode in ("default", "acceptEdits") else "",
            )

    def stop(self) -> None:
        with self._cond:
            self._turn += 1
            session = self._session
            self._cancel_pending_locked()
            if session is not None:
                self._stopped = self._busy
            elif self._busy:
                self._busy = False
                self._emit("done", ok=False, stopped=True, seconds=self._seconds())
        if session is not None:
            session.interrupt()

    def new_chat(self) -> None:
        with self._cond:
            self._new_chat_locked()

    def apply_settings(self, target: Target) -> bool:
        """Change the live Claude session's model or permission mode now."""
        with self._cond:
            current, session = self._target, self._session
            if target.kind != "claude" or not target.same_session(current):
                return False
            if current.mode != target.mode:
                current.mode = target.mode
                if session is not None:
                    session.set_mode(target.mode)
                else:
                    self._emit("mode", mode=target.mode)
            if current.model != target.model:
                current.model = target.model
                if session is not None:
                    session.set_model(target.model)
            return True

    def close(self) -> None:
        with self._cond:
            session, self._session, self._token = self._session, None, None
        if session is not None:
            session.close()

    # ---- internals ----

    def _seconds(self) -> float:
        return round(time.monotonic() - self._started, 1) if self._started else 0.0

    def _cancel_pending_locked(self) -> None:
        for perm_id in list(self._pending):
            self._denied.add(perm_id)
            self._emit("approval_done", id=perm_id, allow=False, cancelled=True)
        self._pending.clear()

    def _new_chat_locked(self) -> None:
        old, self._session, self._token = self._session, None, None
        self._chat = _new_id()
        self._events = []
        self._busy = False
        self._stopped = False
        self._turn += 1
        self._pending.clear()
        self._denied.clear()
        self._jarvis_reset = True
        self._session_id = self._resume = ""
        self._cond.notify_all()
        if old is not None:
            threading.Thread(target=old.close, daemon=True).start()

    def _ask_jarvis(self, text: str, model: str, reset: bool, turn: int) -> None:
        try:
            reply = self.jarvis.ask(text, reset=reset, model=model or None)
        except JarvisError as exc:
            with self._cond:
                if turn != self._turn:
                    return
                self._busy = False
                self._emit("error", code=exc.code, message=exc.message)
                self._emit("done", ok=False, seconds=self._seconds())
            self._echo(f"[chat] Jarvis: {exc.message}")
            return
        with self._cond:
            if turn != self._turn:
                return
            self._busy = False
            label = f"Jarvis {reply.model}" if reply.model else "Jarvis"
            self._emit("text", text=reply.text, label=label, model=reply.model)
            seconds = self._seconds()
            self._emit("done", ok=True, seconds=seconds)
        self._log("chat", f"from={label}", f"took={seconds}s", f"reply={reply.text!r}")
        short = reply.text if len(reply.text) <= 200 else reply.text[:200] + " ..."
        self._echo(f"[chat] {label} -> {short}")

    def _start_claude(self, target: Target) -> Any:
        token = object()
        with self._cond:
            self._token = token
            self._cwd = target.folder
            resume = self._resume
        try:
            session = self.claude.start(
                cwd=target.folder,
                model=target.model,
                mode=target.mode,
                resume=resume,
                on_event=lambda ev: self._on_claude_event(token, ev),
                on_exit=lambda code, err: self._on_claude_exit(token, code, err),
            )
        except Exception as exc:  # noqa: BLE001 - reported to the phone
            code = exc.code if isinstance(exc, ChatError) else "claude_start"
            message = exc.message if isinstance(exc, ChatError) else str(exc)
            with self._cond:
                if self._token is token:
                    self._token = None
                    self._busy = False
                    self._emit("error", code=code, message=message)
            self._echo(f"[chat] Claude Code did not start: {message}")
            return None
        with self._cond:
            if self._token is not token:  # a new chat began meanwhile
                stale = session
            else:
                self._session, stale = session, None
        if stale is not None:
            threading.Thread(target=stale.close, daemon=True).start()
            return None
        return session

    def _on_claude_event(self, token: object, ev: dict) -> None:
        kind = ev.get("type")
        with self._cond:
            if token is not self._token:
                return
            target = self._target
            label = target.label() if target else "Claude Code"
            if kind == "init":
                # The SDK repeats init at every turn; announce each session once.
                session_id = str(ev.get("session_id") or "")
                if self._announced is token and session_id == self._session_id:
                    return
                self._announced, self._session_id = token, session_id
                self._emit(
                    "info",
                    what="claude_start",
                    cwd=str(ev.get("cwd") or self._cwd),
                    model=str(ev.get("model") or ""),
                    mode=str(ev.get("mode") or ""),
                    session_id=self._session_id,
                    version=str(ev.get("version") or ""),
                )
            elif kind == "text":
                self._busy = True
                self._emit(
                    "text",
                    text=str(ev.get("text", "")),
                    label=label,
                    sub=bool(ev.get("sub")),
                )
            elif kind == "tool":
                self._busy = True
                name = str(ev.get("name", ""))
                self._emit(
                    "tool",
                    id=str(ev.get("id", "")),
                    name=name,
                    summary=summarise_tool(name, ev.get("input"), self._cwd),
                    sub=bool(ev.get("sub")),
                )
            elif kind == "tool_error":
                if ev.get("id") not in self._denied:
                    self._emit(
                        "tool_error",
                        text=_clip(str(ev.get("text", "")), 600),
                        sub=bool(ev.get("sub")),
                    )
            elif kind == "permission":
                view = approval_view(ev, self._cwd)
                self._pending[view["id"]] = view
                self._emit("approval", **view)
                self._echo(
                    f"[chat] Claude Code asks: {view['tool']} {view.get('summary', '')}"
                )
            elif kind == "permission_cancelled":
                perm_id = str(ev.get("id", ""))
                if self._pending.pop(perm_id, None) is not None:
                    self._denied.add(perm_id)
                    self._emit("approval_done", id=perm_id, allow=False, cancelled=True)
            elif kind == "mode":
                mode = str(ev.get("mode", ""))
                if mode in CLAUDE_MODES and target is not None:
                    target.mode = mode
                    self._emit("mode", mode=mode)
            elif kind == "result":
                self._busy = False
                ok = bool(ev.get("ok"))
                errors = ev.get("errors") if isinstance(ev.get("errors"), list) else []
                self._session_id = str(ev.get("session_id") or self._session_id)
                self._emit(
                    "done",
                    ok=ok,
                    stopped=self._stopped,
                    seconds=self._seconds(),
                    error="" if ok else "; ".join(str(e) for e in errors)[:600],
                )
                self._stopped = False
            elif kind == "fatal":
                self._busy = False
                self._emit(
                    "error",
                    code="claude_error",
                    message=str(ev.get("message", ""))[:800],
                )
        if kind == "result":
            self._log(
                "chat",
                f"from={label}",
                f"ok={ev.get('ok')}",
                f"turns={ev.get('turns')}",
            )
            self._echo(
                f"[chat] {label} finished ({'ok' if ev.get('ok') else 'not ok'})"
            )

    def _on_claude_exit(self, token: object, code: int, stderr: str) -> None:
        with self._cond:
            if token is not self._token:
                return
            self._session, self._token = None, None
            self._resume = self._session_id
            self._cancel_pending_locked()
            if code != 0:
                message = f"Claude Code stopped (exit code {code})"
                if stderr:
                    message += "\n" + stderr
                self._emit("error", code="claude_exit", message=message)
            if self._busy:
                self._busy = False
                self._emit("done", ok=code == 0, seconds=self._seconds())


__all__ = [
    "CLAUDE_MODELS",
    "CLAUDE_MODES",
    "ChatError",
    "ChatHub",
    "ClaudeLauncher",
    "Target",
    "approval_view",
    "list_folders",
    "summarise_tool",
    "tool_detail",
]
