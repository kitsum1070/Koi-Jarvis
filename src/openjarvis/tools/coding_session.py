"""Start a Claude Code session in its own terminal window on the PC.

Jarvis runs on a small local model, so hard work (investigating a bug,
changing code, research across files) is better handed to Claude Code. This
tool opens a new console window running the ``claude`` command in a project
folder, with the task as the first message. The user carries on in that
window; Jarvis does not see the session.

Sessions only start in the folders listed in ``[voiceclip] claude_folders``
(the same list the phone uses) or in folders directly inside them. Optional
settings, in ``[tools.coding_session]``:

    command = "claude"                       # or a full path
    default_folder = "D:\\projects\\my-app"
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

from openjarvis.core import chinese
from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.platform import processes as proc_util
from openjarvis.platform import windows as win
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

TOOL_NAME = "start_coding_session"
MODELS = ("opus", "sonnet", "haiku", "fable")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
_MAX_TASK = 4000

_HEADER = (
    "(This request was sent from Jarvis, the user's desktop assistant, by "
    "chat or voice, so it may be short or transcribed loosely.)\n\n"
)


# Words around a folder's name that are not part of it.
_NOT_THE_NAME = re.compile(
    r"\b(?:the|my|repo|project|folder)\b|^(?:我的|我嘅)"
    r"|(?:嘅|的)?(?:資料夾|资料夹|文件夾|文件夹)$"
)


class SessionError(RuntimeError):
    """A problem worth telling the user about."""


def _settings() -> tuple[dict[str, Any], list[str]]:
    try:
        from openjarvis.core.user_config import read_config

        data = read_config()
    except Exception:  # noqa: BLE001
        data = {}
    section = (data.get("tools") or {}).get("coding_session") or {}
    roots = (data.get("voiceclip") or {}).get("claude_folders") or []
    if isinstance(roots, str):
        roots = [roots]
    return (section if isinstance(section, dict) else {}), [
        r for r in roots if isinstance(r, str)
    ]


def find_command(configured: str = "") -> str:
    if configured:
        path = Path(os.path.expandvars(os.path.expanduser(configured)))
        if path.is_file():
            return str(path)
        found = shutil.which(configured)
        if found:
            return found
    found = shutil.which("claude")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "claude.exe"
    if local.is_file():
        return str(local)
    raise SessionError(
        "Claude Code is not installed on this PC (the 'claude' command was not found)."
    )


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", chinese.to_simplified(text.lower()))


def resolve_folder(name: str, roots: list[str], default: str = "") -> Path:
    """The project folder for *name*, limited to the roots and their children."""
    root_paths = [Path(os.path.expanduser(r)).resolve() for r in roots] or [Path.home()]

    def allowed(path: Path) -> bool:
        path = path.resolve()
        return any(path == r or path.parent == r for r in root_paths)

    text = (name or "").strip().strip('"')
    if not text:
        if default and Path(default).is_dir() and allowed(Path(default)):
            return Path(default).resolve()
        return root_paths[0]
    path = Path(os.path.expandvars(os.path.expanduser(text)))
    if path.is_absolute():
        if path.is_dir() and allowed(path):
            return path.resolve()
        raise SessionError(f"{text} is not a folder Jarvis may start a session in.")
    wanted = _norm(_NOT_THE_NAME.sub("", text.lower()))
    children: dict[str, Path] = {}
    for root in root_paths:
        children[_norm(root.name)] = root
        try:
            for child in root.iterdir():
                if child.is_dir() and not child.name.startswith("."):
                    children.setdefault(_norm(child.name), child)
        except OSError:
            continue
    if not wanted:
        raise SessionError(f"No project folder called '{text}' was found.")
    if wanted in children:
        return children[wanted].resolve()
    partial = [
        p for key, p in children.items() if key and (wanted in key or key in wanted)
    ]
    if len(partial) == 1:
        return partial[0].resolve()
    close = difflib.get_close_matches(wanted, list(children), n=1, cutoff=0.75)
    if close:
        return children[close[0]].resolve()
    raise SessionError(f"No project folder called '{text}' was found.")


def build_args(command: str, task: str, model: str = "", effort: str = "") -> list[str]:
    args = [command]
    if model:
        args += ["--model", model]
    if effort:
        args += ["--effort", effort]
    title = " ".join(task.split())[:40]
    args += ["-n", f"Jarvis: {title}", _HEADER + task]
    return args


def session_env() -> dict[str, str]:
    """This process's environment without markers of an enclosing session.

    When the Jarvis server was itself started from a Claude Code session, the
    new session would otherwise think it is a child of that one (and, for
    example, not save its transcript).
    """
    keep = _persistent_env_names()
    return {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith("CLAUDE") or k.upper() in keep
    }


def _persistent_env_names() -> set[str]:
    """Variables the user or system set permanently (those are kept)."""
    names: set[str] = set()
    if not proc_util.IS_WINDOWS:
        return names
    import winreg

    places = (
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        ),
    )
    for hive, path in places:
        try:
            with winreg.OpenKey(hive, path) as key:
                index = 0
                while True:
                    try:
                        names.add(winreg.EnumValue(key, index)[0].upper())
                    except OSError:
                        break
                    index += 1
        except OSError:
            continue
    return names


def _launch(args: list[str], folder: Path) -> int:
    flags = proc_util.CREATE_NEW_CONSOLE | proc_util.CREATE_NEW_PROCESS_GROUP
    env = session_env()
    try:
        # Keep the session open when Jarvis restarts.
        child = subprocess.Popen(
            args,
            cwd=str(folder),
            env=env,
            creationflags=flags | win.CREATE_BREAKAWAY_FROM_JOB,
            close_fds=True,
        )
    except OSError:
        child = subprocess.Popen(
            args, cwd=str(folder), env=env, creationflags=flags, close_fds=True
        )
    return child.pid


class SessionStarter:
    def __init__(
        self,
        *,
        launcher: Optional[Callable[[list[str], Path], int]] = None,
        raiser: Optional[Callable[[dict[int, str]], Optional[str]]] = None,
        windows: Optional[Callable[[], dict[int, str]]] = None,
        settings: Optional[tuple[dict[str, Any], list[str]]] = None,
    ) -> None:
        self._launcher = launcher or _launch
        self._raiser = raiser or (
            lambda before: win.raise_new_window(before, wait=10.0, title_hint="claude")
        )
        self._windows = windows or win.visible_windows
        self._settings = settings

    def start(
        self, task: str, folder: str = "", model: str = "", effort: str = ""
    ) -> tuple[bool, str]:
        if not proc_util.IS_WINDOWS:
            return False, "Starting a coding session only works on Windows."
        task = (task or "").strip()
        if not task:
            return False, "Say what the session should do."
        if len(task) > _MAX_TASK:
            return False, "That task is too long to pass on; shorten it."
        model = (model or "").strip().lower()
        effort = (effort or "").strip().lower()
        if model and model not in MODELS:
            return False, f"Unknown model '{model}'. Use one of: {', '.join(MODELS)}."
        if effort and effort not in EFFORTS:
            return (
                False,
                f"Unknown effort '{effort}'. Use one of: {', '.join(EFFORTS)}.",
            )
        section, roots = self._settings or _settings()
        try:
            command = find_command(str(section.get("command") or ""))
            where = resolve_folder(
                folder, roots, str(section.get("default_folder") or "")
            )
        except SessionError as exc:
            return False, str(exc)
        try:
            before = self._windows()
        except OSError:
            before = {}
        try:
            self._launcher(build_args(command, task, model, effort), where)
        except OSError as exc:
            return False, f"Could not start Claude Code: {exc}"
        title = self._raiser(before)
        extra = ", ".join(
            x
            for x in (
                f"model {model}" if model else "",
                f"effort {effort}" if effort else "",
            )
            if x
        )
        text = f"Started a Claude Code session in {where}" + (
            f" ({extra})" if extra else ""
        )
        text += f" with the task: {task[:200]}"
        if title:
            text += ". Its terminal window is in front of the others; carry on there."
        else:
            text += ". Its terminal window is opening; carry on there."
        return True, text


@ToolRegistry.register("start_coding_session")
class StartCodingSessionTool(BaseTool):
    """Open a terminal running Claude Code with a task, in a project folder."""

    tool_id = TOOL_NAME

    def __init__(self, starter: Optional[SessionStarter] = None, **_: Any) -> None:
        self._starter = starter

    @property
    def starter(self) -> SessionStarter:
        if self._starter is None:
            self._starter = SessionStarter()
        return self._starter

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Start a Claude Code session (the AI coding agent) in a new "
                "terminal window on the PC, with a task for it. Use it when the "
                "user asks for a Claude or Claude Code session, or to hand over "
                "coding, debugging or investigating work. Write the task so it "
                "makes sense on its own: include what the user said and any "
                "details from this chat."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "task": {
                        "type": "string",
                        "description": (
                            "The full request for the session, with the "
                            "context from this chat."
                        ),
                    },
                    "folder": {
                        "type": "string",
                        "description": (
                            "Project folder name or path, e.g. 'OpenJarvis'. "
                            "Empty: the Jarvis project."
                        ),
                    },
                    "model": {
                        "type": "string",
                        "enum": list(MODELS),
                        "description": (
                            "The model the user asked for ('model opus' -> opus). "
                            "Always set it when the user names one; "
                            "leave it out otherwise."
                        ),
                    },
                    "effort": {
                        "type": "string",
                        "enum": list(EFFORTS),
                        "description": (
                            "The effort the user asked for ('high effort' -> high). "
                            "Always set it when the user names one; "
                            "leave it out otherwise."
                        ),
                    },
                },
                "required": ["task"],
                "additionalProperties": False,
            },
            category="desktop",
            timeout_seconds=30.0,
            required_capabilities=["code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        ok, text = self.starter.start(
            str(params.get("task") or ""),
            str(params.get("folder") or ""),
            str(params.get("model") or ""),
            str(params.get("effort") or ""),
        )
        return ToolResult(tool_name=self.tool_id, content=text, success=ok)


__all__ = [
    "EFFORTS",
    "MODELS",
    "SessionError",
    "SessionStarter",
    "StartCodingSessionTool",
    "build_args",
    "find_command",
    "resolve_folder",
]
