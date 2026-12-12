"""One Claude Code session for the phone, run by ``chat.mjs`` (Agent SDK).

The runner talks JSON lines over stdin and stdout (see ``chat.mjs``). This
module starts it, forwards the phone's messages and answers, and hands every
event back through ``on_event``. Sessions are saved by Claude Code in
``~/.claude/projects`` on this PC like any terminal session, so
``claude --resume <id>`` picks one up at the keyboard.

Privacy: these sessions are kept to this PC. Settings that would mirror the
session to claude.ai, push notifications to the Claude apps, start Remote
Control, connect claude.ai cloud connectors or accept messages from other
sessions are forced off (``PRIVATE_SETTINGS``), whatever the user settings say.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

#: Flag-level settings for every phone session (highest user-controlled layer).
PRIVATE_SETTINGS: dict[str, Any] = {
    "autoUploadSessions": False,  # mirror the session to claude.ai
    "remoteControlAtStartup": False,
    "disableRemoteControl": True,
    "inputNeededNotifEnabled": False,  # push to the Claude apps on the account
    "agentPushNotifEnabled": False,
    "disableClaudeAiConnectors": True,  # account-synced claude.ai connectors
    "crossSessionInbound": "refuse",  # messages from other sessions
}

#: Environment for the runner on top of the PC's own.
PRIVATE_ENV = {
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
}

#: Variables that tie a process to a running Claude Code session. Removed so a
#: Voice Clip started from inside one never links the phone session to it.
_PARENT_SESSION_VARS = (
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_PID",
    "CLAUDE_EFFORT",
    "AI_AGENT",
)

#: Added to Claude Code's own system prompt.
PHONE_PROMPT = (
    "The user is talking to you from their phone through Voice Clip, not at "
    "the PC keyboard. Keep replies short and easy to read on a small screen. "
    "Tool calls that need permission are approved or denied on the phone."
)

MODES = ("default", "acceptEdits", "plan")


def runner_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    for name in _PARENT_SESSION_VARS:
        env.pop(name, None)
    env.update(PRIVATE_ENV)
    return env


class ClaudeSession:
    """A running ``node chat.mjs``. Methods are safe to call from any thread."""

    def __init__(
        self,
        *,
        runner_dir: Path,
        node: str,
        cwd: str,
        model: str = "",
        mode: str = "default",
        resume: str = "",
        on_event: Callable[[dict], None],
        on_exit: Callable[[int, str], None],
        popen: Callable[..., Any] = subprocess.Popen,
    ):
        self.runner_dir = runner_dir
        self.node = node
        self.cwd = cwd
        self.model = model
        self.mode = mode if mode in MODES else "default"
        self.resume = resume
        self._on_event = on_event
        self._on_exit = on_exit
        self._popen = popen
        self._proc: Any = None
        self._write_lock = threading.Lock()
        self._stderr: deque[str] = deque(maxlen=40)
        self._closing = False

    # ---- life cycle ----

    def start(self) -> None:
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        )
        self._proc = self._popen(
            [self.node, "chat.mjs"],
            cwd=str(self.runner_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=runner_env(),
            creationflags=flags,
        )
        self._write(
            {
                "type": "start",
                "cwd": self.cwd,
                "model": self.model,
                "mode": self.mode,
                "resume": self.resume,
                "settings": PRIVATE_SETTINGS,
                "append": PHONE_PROMPT,
            }
        )
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def close(self) -> None:
        """End the session. Claude Code keeps it on disk for ``--resume``."""
        self._closing = True
        proc = self._proc
        if proc is None:
            return
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        except Exception:  # noqa: BLE001 - fakes in tests may not support wait
            pass

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    # ---- commands ----

    def send(self, text: str) -> None:
        self._write({"type": "user", "text": text})

    def respond(
        self,
        perm_id: str,
        allow: bool,
        *,
        always: bool = False,
        answers: dict[str, str] | None = None,
        message: str = "",
        mode: str = "",
    ) -> None:
        reply: dict[str, Any] = {"type": "permission", "id": perm_id, "allow": allow}
        if always:
            reply["always"] = True
        if answers:
            reply["answers"] = answers
        if message:
            reply["message"] = message
        if mode:
            reply["mode"] = mode
        self._write(reply)

    def interrupt(self) -> None:
        self._write({"type": "interrupt"})

    def set_mode(self, mode: str) -> None:
        if mode in MODES:
            self.mode = mode
            self._write({"type": "mode", "mode": mode})

    def set_model(self, model: str) -> None:
        self.model = model
        self._write({"type": "model", "model": model})

    # ---- plumbing ----

    def _write(self, obj: dict) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            return
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with self._write_lock:
            try:
                proc.stdin.write(line)
                proc.stdin.flush()
            except (OSError, ValueError):
                pass  # the exit handler reports why the runner went away

    def _read_stdout(self) -> None:
        proc = self._proc
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                logger.debug("claude runner: %s", line)
                continue
            if isinstance(event, dict):
                try:
                    self._on_event(event)
                except Exception:  # noqa: BLE001 - never kill the reader
                    logger.exception("claude runner event failed: %s", event)
        try:
            code = proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            code = -1
        self._on_exit(0 if self._closing else code, self.stderr_tail())

    def _read_stderr(self) -> None:
        for line in self._proc.stderr:
            line = line.rstrip()
            if line:
                self._stderr.append(line)

    def stderr_tail(self, limit: int = 600) -> str:
        text = "\n".join(self._stderr)
        return text[-limit:]


__all__ = [
    "MODES",
    "PHONE_PROMPT",
    "PRIVATE_ENV",
    "PRIVATE_SETTINGS",
    "ClaudeSession",
    "runner_env",
]
