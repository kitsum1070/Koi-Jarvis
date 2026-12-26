"""Open an app, website, folder, settings page or file on the PC.

Targets are resolved in code, in this order, so the model only passes the
user's words ("spotify", "my downloads", "youtube", "bluetooth settings"):

1. a web link (``https://`` or a bare domain such as ``bbc.co.uk``);
2. a named site, a named folder or a Windows settings page (defaults below,
   extended with ``[tools.open_on_pc] sites`` and ``folders`` in config.toml);
3. an existing folder or file path;
4. an app from the Start menu, matched by name;
5. a folder or file whose name has all the words, found in the usual folders.

Names may be in any language. Traditional and Simplified Chinese count as the
same name, and so do letters with and without accents.

Programs and scripts (.exe, .bat, .ps1, .py, shortcuts and so on) are never
opened as files, so a path from a web page or a document cannot run code.
Apps can only be started from their Start menu entry.
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from openjarvis.core import chinese
from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.platform import processes as proc_util
from openjarvis.platform import windows as win
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

TOOL_NAME = "open_on_pc"

DEFAULT_SITES = {
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "google calendar": "https://calendar.google.com",
    "calendar": "https://calendar.google.com",
    "github": "https://github.com",
    "instagram": "https://www.instagram.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "bbc news": "https://www.bbc.co.uk/news",
    "bbc weather": "https://www.bbc.co.uk/weather",
    "jarvis": "http://127.0.0.1:5173",
    "jarvis dashboard": "http://127.0.0.1:5173",
}

SETTINGS_PAGES = {
    "settings": "ms-settings:",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "wi fi": "ms-settings:network-wifi",
    "network": "ms-settings:network",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "audio": "ms-settings:sound",
    "notifications": "ms-settings:notifications",
    "battery": "ms-settings:batterysaver",
    "power": "ms-settings:powersleep",
    "windows update": "ms-settings:windowsupdate",
    "update": "ms-settings:windowsupdate",
    "apps": "ms-settings:appsfeatures",
    "default apps": "ms-settings:defaultapps",
    "storage": "ms-settings:storagesense",
    "mouse": "ms-settings:mousetouchpad",
    "keyboard": "ms-settings:keyboard",
    "printers": "ms-settings:printers",
    "focus": "ms-settings:quiethours",
    "do not disturb": "ms-settings:quiethours",
}

# Opening one of these would run code instead of showing a document: programs,
# scripts, shortcuts, installers, Office files with macros and other formats
# that Windows hands to an interpreter.
BLOCKED_SUFFIXES = frozenset(
    ".exe .com .bat .cmd .ps1 .psm1 .psd1 .vbs .vbe .js .jse .wsf .wsh .msi .msp "
    ".scr .hta .cpl .reg .lnk .url .pif .jar .py .pyw .pyc .sh .appref-ms .msc "
    ".application .gadget .inf .scf .ws .wsc .sct .xll .xbap .website "
    ".docm .dotm .xlsm .xltm .xlam .pptm .potm .ppam .ppsm .sldm "
    ".chm .iqy .slk .rdp .settingcontent-ms .library-ms .search-ms .searchconnector-ms "
    ".appinstaller .msix .msixbundle .appx .appxbundle .diagcab .mht .mhtml".split()
)

_FILLER = re.compile(
    r"^(?:(?:please\s+)?(?:open|launch|start|run|show|bring up|pull up|go to|load)\s+)?"
    r"(?:up\s+)?(?:the\s+|my\s+|a\s+|an\s+)?",
    re.IGNORECASE,
)
_TAIL = re.compile(
    r"\s+(?:app|application|program|website|site|page|folder|for me|please)$"
)
# The same for Chinese: "please open my". A lone 開 stays, because names start
# with it too (開會筆記, "meeting notes").
_CHINESE_FILLER = re.compile(
    r"^(?:(?:唔該|麻煩|麻烦|請|请)?你?(?:幫我|帮我|同我)?"
    r"(?:打開|打开|開啟|开启|啟動|启动)(?:我的|我嘅|[個个](?!人))?|我的|我嘅)\s*"
)
_CHINESE_TAIL = re.compile(
    r"\s*(?:嘅|的|個|个)?\s*(?:資料夾|资料夹|文件夾|文件夹|應用程式|应用程序|程式|網站|网站|app)$",
    re.IGNORECASE,
)
_SAYS_FOLDER = re.compile(
    r"\bfolder\b|資料夾|资料夹|文件夾|文件夹|目錄|目录", re.IGNORECASE
)
_SKIP_APP_WORDS = (
    "uninstall",
    "readme",
    "read me",
    "help",
    "documentation",
    "release notes",
    "license",
    "website",
    "support center",
    "manual",
)
_APP_ALIASES = {
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "explorer": "file explorer",
    "files": "file explorer",
    "file manager": "file explorer",
    "terminal": "terminal",
    "powershell": "windows powershell",
    "cmd": "command prompt",
    "calc": "calculator",
    "task manager": "task manager",
    "yt music": "youtube music",
}
# What a name in Simplified Chinese (see _norm) may be called on this PC. The
# Start menu follows the language of Windows, so both are looked for.
_CHINESE_NAMES = {
    "微信": "wechat",
    "网易云音乐": "netease cloud music",
    "计算器": "calculator",
    "计算机": "calculator",
    "计数机": "calculator",
    "记事本": "notepad",
    "小画家": "paint",
    "画图": "paint",
    "档案总管": "file explorer",
    "文件资源管理器": "file explorer",
    "工作管理员": "task manager",
    "任务管理器": "task manager",
    "相机": "camera",
    "日历": "calendar",
    "谷歌": "google",
    "下载": "downloads",
    "文件": "documents",
    "文档": "documents",
    "桌面": "desktop",
    "图片": "pictures",
    "相片": "pictures",
    "音乐": "music",
    "影片": "videos",
    "视频": "videos",
    "设定": "settings",
    "设置": "settings",
    "蓝牙设定": "bluetooth settings",
    "蓝牙设置": "bluetooth settings",
}
_FILE_SKIP_WORDS = {
    "file",
    "document",
    "doc",
    "pdf",
    "the",
    "my",
    "slides",
    "notes",
    "folder",
}
_MAX_SCAN_ENTRIES = 40_000
_SCAN_SECONDS = 3.0


@dataclass
class Target:
    kind: str  # website, settings, folder, file, app
    value: str  # URL, settings URI, path or Start menu app id
    label: str


def _norm(text: str) -> str:
    """*text* as it is compared: lower case, no punctuation, accents or script."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = chinese.to_simplified(unicodedata.normalize("NFC", text))
    text = text.replace("&", " and ").replace("’", "'")
    text = re.sub(r"[^\w+#' ]+|_", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def clean_target(raw: str) -> str:
    text = " ".join((raw or "").split()).strip(" .!?\"'。！？「」『』《》")
    if chinese.has_chinese(text) and not _is_path(text):
        kept = _CHINESE_FILLER.sub("", text, count=1)
        text = _CHINESE_TAIL.sub("", kept).strip("「」『』《》 ") or kept or text
    text = _FILLER.sub("", text, count=1).strip()
    return _TAIL.sub("", text.lower()).strip() if _TAIL.search(text.lower()) else text


def _is_path(text: str) -> bool:
    return bool(re.match(r"^\"?(?:[a-z]:|~|[\\/])", text, re.IGNORECASE))


def _config_section() -> dict[str, Any]:
    try:
        from openjarvis.core.user_config import config_section

        return config_section("tools", "open_on_pc")
    except Exception:  # noqa: BLE001 - config is optional here
        return {}


def known_folders(extra: Optional[dict[str, str]] = None) -> dict[str, Path]:
    home = Path.home()
    folders: dict[str, Path] = {}
    for name in ("downloads", "documents", "desktop", "pictures", "music", "videos"):
        for base in (home, home / "OneDrive"):
            if (base / name.capitalize()).is_dir():
                folders.setdefault(name, base / name.capitalize())
    folders["home"] = home
    folders["user folder"] = home
    for name, path in (extra or {}).items():
        if isinstance(name, str) and isinstance(path, str):
            folders[_norm(name)] = Path(os.path.expandvars(os.path.expanduser(path)))
    return folders


def match_app(query: str, apps: list[dict[str, str]]) -> Optional[dict[str, str]]:
    """The Start menu app whose name best fits *query* (None if unsure)."""
    q = _norm(query)
    q = _APP_ALIASES.get(q, q)
    if not q:
        return None
    if q in _CHINESE_NAMES:
        exact = [a for a in apps if _norm(a["name"]) == q]
        return exact[0] if exact else match_app(_CHINESE_NAMES[q], apps)
    q_words = q.split()
    best: tuple[float, int, Optional[dict[str, str]]] = (0.0, 0, None)
    for app in apps:
        name = _norm(app["name"])
        if not name or any(w in name for w in _SKIP_APP_WORDS):
            continue
        if name == q:
            score = 100.0
        elif name.startswith(q + " ") or q.startswith(name + " "):
            score = 85.0
        elif all(w in name.split() for w in q_words):
            score = 75.0
        elif chinese.has_chinese(q) and len(q) > 1 and q in name:
            score = 70.0
        else:
            ratio = difflib.SequenceMatcher(None, q, name).ratio()
            score = 60.0 * ratio if ratio >= 0.82 else 0.0
        if score > best[0] or (score == best[0] and score and len(name) < best[1]):
            best = (score, len(name), app)
    return best[2] if best[0] >= 50 else None


def _looks_like_url(text: str) -> Optional[str]:
    t = text.strip()
    if re.match(r"^https?://\S+$", t, re.IGNORECASE):
        return t
    if re.match(
        r"^(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/\S*)?$", t, re.IGNORECASE
    ):
        return "https://" + t
    return None


def _name_of(path: Path) -> str:
    return _norm(path.name if path.is_dir() else path.stem)


def find_files(words: list[str], roots: list[Path], *, limit: int = 6) -> list[Path]:
    """Files whose names contain every word, newest first (bounded scan)."""
    return _find(words, roots, limit, folders=False)


def find_folders(words: list[str], roots: list[Path], *, limit: int = 6) -> list[Path]:
    """Folders whose names contain every word, newest first (bounded scan)."""
    return _find(words, roots, limit, folders=True)


def _find(
    words: list[str], roots: list[Path], limit: int, *, folders: bool
) -> list[Path]:
    words = [w for w in words if w]
    if not words:
        return []
    found: list[Path] = []
    seen = 0
    deadline = time.monotonic() + _SCAN_SECONDS
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d
                for d in dirnames
                if not d.startswith(".")
                and d.lower()
                not in ("node_modules", "__pycache__", ".venv", "venv", "appdata")
            ]
            if dirpath.count(os.sep) - str(root).count(os.sep) >= 5:
                dirnames[:] = []
            for name in dirnames if folders else filenames:
                seen += 1
                low = _norm(name)
                if all(w in low for w in words) and (
                    folders or Path(name).suffix.lower() not in BLOCKED_SUFFIXES
                ):
                    found.append(Path(dirpath) / name)
            if seen > _MAX_SCAN_ENTRIES or time.monotonic() > deadline:
                break
    wanted = " ".join(words)
    found.sort(
        key=lambda p: (_name_of(p) == wanted, p.stat().st_mtime if p.exists() else 0),
        reverse=True,
    )
    return found[:limit]


def _choose(text: str, found: list[Path], kind: str) -> tuple[Optional[Target], str]:
    """The one that was meant, or a question when several fit ("" for none)."""
    exact = [p for p in found if _name_of(p) == _norm(text)]
    if len(exact) == 1:
        found = exact
    if len(found) == 1:
        return Target(kind, str(found[0]), found[0].name), ""
    if found:
        listing = "; ".join(str(f) for f in found[:5])
        return (
            None,
            f"More than one {kind} matches '{text}': {listing}. "
            "Say which one (the full path).",
        )
    return None, ""


class Opener:
    """Resolves and opens targets; the Windows calls can be replaced in tests."""

    def __init__(
        self,
        *,
        apps: Optional[Callable[[], list[dict[str, str]]]] = None,
        launcher: Optional[Callable[[Target], None]] = None,
        raiser: Optional[Callable[[dict[int, str], str], Optional[str]]] = None,
        windows: Optional[Callable[[], dict[int, str]]] = None,
        settings: Optional[dict[str, Any]] = None,
    ) -> None:
        self._apps = apps or win.start_apps
        self._launcher = launcher or _launch
        self._raiser = raiser or (
            lambda before, hint: win.raise_new_window(before, title_hint=hint)
        )
        self._windows = windows or win.visible_windows
        self._settings = settings

    @property
    def settings(self) -> dict[str, Any]:
        if self._settings is None:
            self._settings = _config_section()
        return self._settings

    def resolve(self, raw: str) -> tuple[Optional[Target], str]:
        """(target, problem). Problem is set when nothing (or too much) matched."""
        text = clean_target(raw)
        if not text:
            return None, "Say what to open."
        url = _looks_like_url(text)
        if url:
            return Target("website", url, url), ""
        wants_folder = bool(_SAYS_FOLDER.search(raw)) and not _is_path(text)
        key = self._name(text)
        sites = {
            **DEFAULT_SITES,
            **{
                _norm(k): v
                for k, v in (self.settings.get("sites") or {}).items()
                if isinstance(v, str)
            },
        }
        if (
            not wants_folder
            and key in sites
            and sites[key].lower().startswith(("http://", "https://"))
        ):
            return Target("website", sites[key], text), ""
        settings_key = re.sub(r"\s*settings?$", "", key).strip() or "settings"
        if key.endswith("settings") or key == "settings" or key in ("control panel",):
            uri = SETTINGS_PAGES.get(settings_key, "ms-settings:")
            label = (
                "Settings" if settings_key == "settings" else f"{settings_key} settings"
            )
            return Target("settings", uri, label), ""
        folders = known_folders(self.settings.get("folders") or {})
        folder_key = re.sub(r"\s*folder$", "", key).strip()
        if folder_key in folders and folders[folder_key].is_dir():
            return Target("folder", str(folders[folder_key]), folder_key), ""
        raw_path = os.path.expandvars(os.path.expanduser(text.strip('"')))
        if re.match(r"^[\\/]{2}", raw_path):
            return None, "Jarvis does not open files on other computers."
        path = Path(raw_path)
        if path.is_absolute() and path.exists():
            if path.is_dir():
                return Target("folder", str(path), path.name or str(path)), ""
            if path.suffix.lower() in BLOCKED_SUFFIXES:
                return (
                    None,
                    f"{path.name} is a program or script, and Jarvis only "
                    "opens documents and folders.",
                )
            return Target("file", str(path), path.name), ""
        words = [w for w in _norm(text).split() if w not in _FILE_SKIP_WORDS]
        roots = self._search_roots(folders)
        if wants_folder:
            target, problem = _choose(text, find_folders(words, roots), "folder")
            if target or problem:
                return target, problem
        try:
            app = match_app(text, self._apps())
        except Exception as exc:  # noqa: BLE001 - fall through to files
            logger.debug("Could not list Start menu apps: %s", exc)
            app = None
        if app is not None:
            if app["id"].lower().startswith(("http://", "https://")):
                return Target("website", app["id"], app["name"]), ""
            return Target("app", app["id"], app["name"]), ""
        files = find_files(words, roots)
        found = [] if wants_folder else find_folders(words, roots)
        # A folder with exactly this name is a better answer than files that
        # only mention it. Otherwise folders count when no file fits.
        exact = [p for p in found if _name_of(p) == _norm(text)]
        if files and not exact:
            target, problem = _choose(text, files, "file")
        elif any(_name_of(p) == _norm(text) for p in files):
            target, problem = _choose(text, files + exact, "file or folder")
        else:
            target, problem = _choose(text, exact or found, "folder")
        if target or problem:
            return target, problem
        return None, (
            f"Could not find an app, website, folder or file called "
            f"'{text}' on this PC."
        )

    def _name(self, text: str) -> str:
        """*text* as it is looked up, with common Chinese names in English."""
        key = _norm(text)
        own = {
            _norm(k)
            for section in ("sites", "folders")
            for k in (self.settings.get(section) or {})
        }
        return key if key in own else _CHINESE_NAMES.get(key, key)

    def _search_roots(self, folders: dict[str, Path]) -> list[Path]:
        roots = [
            folders.get(n) for n in ("desktop", "documents", "downloads", "workspace")
        ]
        roots += [
            Path(os.path.expanduser(p))
            for p in self.settings.get("search_folders") or []
            if isinstance(p, str)
        ]
        return [r for r in roots if r is not None]

    def resolve_exact(self, raw: str) -> Optional[Target]:
        """A target only when the words name it exactly (for quick commands)."""
        text = clean_target(raw)
        key = self._name(text)
        if not key:
            return None
        if _looks_like_url(text):
            return Target("website", _looks_like_url(text) or "", text)
        sites = {
            **DEFAULT_SITES,
            **{
                _norm(k): v
                for k, v in (self.settings.get("sites") or {}).items()
                if isinstance(v, str)
            },
        }
        if key in sites and sites[key].lower().startswith(("http://", "https://")):
            return Target("website", sites[key], text)
        settings_key = re.sub(r"\s*settings?$", "", key).strip()
        if key.endswith("settings") and (
            settings_key in SETTINGS_PAGES or not settings_key
        ):
            uri = SETTINGS_PAGES.get(settings_key or "settings", "ms-settings:")
            return Target(
                "settings",
                uri,
                f"{settings_key} settings" if settings_key else "Settings",
            )
        folders = known_folders(self.settings.get("folders") or {})
        if key in folders and folders[key].is_dir():
            return Target("folder", str(folders[key]), key)
        try:
            apps = self._apps()
        except Exception:  # noqa: BLE001
            return None
        wanted = _APP_ALIASES.get(key, key)
        names = {wanted, _norm(text)}
        exact = [a for a in apps if _norm(a["name"]) in names]
        if len(exact) >= 1 and not exact[0]["id"].lower().startswith(
            ("http://", "https://")
        ):
            return Target("app", exact[0]["id"], exact[0]["name"])
        return None

    def open(self, raw: str) -> tuple[bool, str]:
        if not proc_util.IS_WINDOWS:
            return False, "Opening things only works on Windows."
        target, problem = self.resolve(raw)
        if target is None:
            return False, problem
        try:
            before = self._windows()
        except OSError:
            before = {}
        try:
            self._launcher(target)
        except OSError as exc:
            return False, f"Windows could not open {target.label}: {exc}"
        hint = target.label.split()[0] if target.kind == "app" else ""
        title = self._raiser(before, hint)
        what = {
            "website": f"Opened {target.value} in the browser",
            "settings": f"Opened Windows {target.label}",
            "folder": f"Opened the {target.label} folder ({target.value})",
            "file": f"Opened {target.value}",
            "app": f"Opened {target.label}",
        }[target.kind]
        if title:
            return True, f"{what}. Its window is in front: {title}."
        return (
            True,
            f"{what}. If its window is not in front, it may be behind "
            "others or in the taskbar.",
        )


def _launch(target: Target) -> None:
    if target.kind == "app":
        # Start menu ids open the same way as clicking the Start menu entry.
        import subprocess

        subprocess.Popen(
            ["explorer.exe", f"shell:AppsFolder\\{target.value}"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return
    os.startfile(target.value)  # type: ignore[attr-defined]  # Windows only


@ToolRegistry.register("open_on_pc")
class OpenOnPcTool(BaseTool):
    """Open an app, website, folder, Windows settings page or document."""

    tool_id = TOOL_NAME

    def __init__(self, opener: Optional[Opener] = None, **_: Any) -> None:
        self._opener = opener

    @property
    def opener(self) -> Opener:
        if self._opener is None:
            self._opener = Opener()
        return self._opener

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Open something on this PC: an app ('spotify', 'vs code', "
                "'whatsapp'), a website ('youtube', 'bbc.co.uk'), a folder by "
                "name or path ('downloads', 'thesis'), a Windows settings "
                "page ('bluetooth settings') or a document or file by name or "
                "path. Use it for 'open', 'pull up', 'bring up' or 'show me' a "
                "file, app or site. Pass the user's words, in the language "
                "they used (never translate a name); it finds the match "
                "on the PC itself, so do not search memory first."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": (
                            "What to open, in the user's words, e.g. 'spotify' "
                            "or 'my downloads folder'."
                        ),
                    }
                },
                "required": ["target"],
                "additionalProperties": False,
            },
            category="desktop",
            timeout_seconds=30.0,
            required_capabilities=["code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        ok, text = self.opener.open(str(params.get("target") or ""))
        return ToolResult(tool_name=self.tool_id, content=text, success=ok)


__all__ = [
    "BLOCKED_SUFFIXES",
    "Opener",
    "OpenOnPcTool",
    "Target",
    "clean_target",
    "find_files",
    "find_folders",
    "match_app",
]
