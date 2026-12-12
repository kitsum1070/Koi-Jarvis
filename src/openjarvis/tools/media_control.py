"""Control whatever is playing on the PC, and the PC's volume.

Players that show up in the Windows media flyout (YouTube Music or YouTube in
a browser, Spotify, the Media Player app and so on) are reached through the
Windows media session API, run in a short PowerShell script so no extra
Python package is needed. It reports what was playing before and after, so
Jarvis can say which track it skipped to instead of guessing. When that API
cannot be used, the media keys are pressed instead.

The PC volume is read and set through the Windows Core Audio API (ctypes).

Jarvis's own background music (``play_background_music``) is a separate
player with no media session, so pause and stop also end it.
"""

from __future__ import annotations

import base64
import json
import logging
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools import _desktop_process as proc_util
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

TOOL_NAME = "media_control"

PLAYER_ACTIONS = ("play", "pause", "toggle", "next", "previous", "stop", "status")
VOLUME_ACTIONS = ("volume_up", "volume_down", "set_volume", "mute", "unmute")
ACTIONS = PLAYER_ACTIONS + VOLUME_ACTIONS
VOLUME_STEP = 10

_SCRIPT_TIMEOUT = 15.0

# Media keys, used when the media session API is unavailable.
_VK = {
    "toggle": 0xB3,
    "play": 0xB3,
    "pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
}

# Windows identifies players by app id; these are the ones worth naming.
_APP_NAMES = (
    ("cinhimbnkkaeohfgghhklpknlkffjgod", "YouTube Music"),
    ("spotify", "Spotify"),
    ("308046b0af4a39cb", "Firefox"),
    ("firefox", "Firefox"),
    ("msedge", "Edge"),
    ("chrome", "Chrome"),
    ("zunemusic", "Media Player"),
    ("vlc", "VLC"),
)

# Runs one action on a media session and prints JSON (see the file).
_SESSION_SCRIPT_PATH = Path(__file__).parent / "data" / "media_session.ps1"


class MediaError(RuntimeError):
    """A problem worth telling the user about."""


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def app_name(app_id: str) -> str:
    """A readable player name for a Windows app id (empty when unknown)."""
    low = (app_id or "").lower()
    for needle, name in _APP_NAMES:
        if needle in low:
            return name
    base = low.split("!")[0].rsplit("\\", 1)[-1]
    if base.endswith(".exe"):
        return base[:-4].capitalize()
    return ""


def describe_track(info: Optional[dict[str, Any]]) -> str:
    """'Title by Artist (Player)', leaving out what is unknown."""
    if not info:
        return ""
    title = str(info.get("title") or "").strip()
    artist = str(info.get("artist") or "").strip()
    player = app_name(str(info.get("app") or ""))
    text = title or "an untitled track"
    if artist:
        text += f" by {artist}"
    if player:
        text += f" ({player})"
    return text


def summarise_session_result(action: str, data: dict[str, Any]) -> tuple[bool, str]:
    """Turn the script's JSON into (success, text for the user)."""
    before = data.get("before")
    after = data.get("after") or before
    if not before:
        return False, "Nothing is playing on the PC, and no media app is open."
    if action == "status":
        status = str(before.get("status") or "").lower()
        if status == "playing":
            return True, f"Playing now: {describe_track(before)}."
        return True, f"Nothing is playing. Last paused: {describe_track(before)}."
    if not data.get("ok"):
        return False, (
            f"{app_name(str(before.get('app') or '')) or 'The player'} did not "
            f"accept '{action}' for {describe_track(before)}."
        )
    status = str((after or {}).get("status") or "").lower()
    if action in ("next", "previous"):
        changed = (after or {}).get("title") != before.get("title")
        word = "next" if action == "next" else "previous"
        if changed:
            return True, f"Skipped to the {word} track: {describe_track(after)}."
        if action == "previous":
            return True, f"Went back. Playing: {describe_track(after)}."
        return True, (
            f"Asked the player to skip, but it still shows {describe_track(after)}."
        )
    if action in ("pause", "stop") or (action == "toggle" and status != "playing"):
        return True, f"Paused {describe_track(after)}."
    if status == "playing":
        return True, f"Playing {describe_track(after)}."
    return True, f"Sent '{action}' to {describe_track(after)}."


def volume_target(action: str, current: int, level: Any = None) -> int:
    """The new volume (0 to 100) for a volume action."""
    if action == "set_volume":
        if level is None or isinstance(level, bool):
            raise MediaError("Say which volume to set, from 0 to 100.")
        try:
            value = round(float(level))
        except (TypeError, ValueError):
            raise MediaError("The volume must be a number from 0 to 100.") from None
        return max(0, min(100, value))
    step = VOLUME_STEP
    if level is not None and not isinstance(level, bool):
        try:
            step = max(1, min(100, abs(round(float(level)))))
        except (TypeError, ValueError):
            pass
    if action == "volume_up":
        return min(100, current + step)
    if action == "volume_down":
        return max(0, current - step)
    return current


# ---------------------------------------------------------------------------
# Windows: media sessions (PowerShell) and media keys
# ---------------------------------------------------------------------------


def run_session_script(action: str) -> dict[str, Any]:
    """Run *action* on the current media session and return the script's JSON."""
    if action not in PLAYER_ACTIONS:
        raise ValueError(f"unknown player action: {action}")
    template = _SESSION_SCRIPT_PATH.read_text(encoding="utf-8")
    script = template.replace("__ACTION__", action)
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    done = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ],
        capture_output=True,
        timeout=_SCRIPT_TIMEOUT,
        stdin=subprocess.DEVNULL,
        creationflags=proc_util.hidden_flags(),
    )
    out = done.stdout.decode("utf-8", errors="replace").strip()
    if done.returncode != 0 or not out:
        err = done.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise MediaError(err[0] if err else "the media session script failed")
    data = json.loads(out.splitlines()[-1])
    if not isinstance(data, dict):
        raise MediaError("the media session script returned something unexpected")
    return data


def press_media_key(action: str) -> None:
    """Press the media key for *action* (works with most players)."""
    import ctypes

    vk = _VK[action]
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    extended, key_up = 0x0001, 0x0002
    user32.keybd_event(vk, 0, extended, 0)
    user32.keybd_event(vk, 0, extended | key_up, 0)


class _CoreAudio:
    """The default speakers' master volume through IAudioEndpointVolume."""

    _CLSID_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
    _IID_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
    _IID_ENDPOINT_VOLUME = "{5CDF2C82-841E-4546-9722-0CF74078229A}"

    def __init__(self) -> None:
        import ctypes

        self._ct = ctypes
        self._ole32 = ctypes.WinDLL("ole32")
        self._ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._ole32.CoInitializeEx.restype = ctypes.c_long
        self._ole32.CoCreateInstance.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self._ole32.CoCreateInstance.restype = ctypes.c_long

    def _guid(self, text: str) -> Any:
        import uuid

        raw = uuid.UUID(text).bytes_le
        return (self._ct.c_ubyte * 16).from_buffer_copy(raw)

    def _method(self, obj: int, index: int, *argtypes: Any) -> Callable[..., int]:
        ct = self._ct
        vtable = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
        proto = ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *argtypes)
        fn = proto(vtable[index])
        return lambda *args: fn(obj, *args)

    @staticmethod
    def _check(hr: int, what: str) -> None:
        if hr < 0:
            raise MediaError(
                f"Windows audio refused to {what} (0x{hr & 0xFFFFFFFF:08X})."
            )

    def _release(self, obj: int) -> None:
        ct = self._ct
        vtable = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
        ct.WINFUNCTYPE(ct.c_ulong, ct.c_void_p)(vtable[2])(obj)

    def _with_volume(
        self, fn: Callable[[Callable[..., Callable[..., int]]], Any]
    ) -> Any:
        ct = self._ct
        # 0 = COINIT_MULTITHREADED. S_FALSE or "changed mode" both mean COM is
        # already usable on this thread.
        self._ole32.CoInitializeEx(None, 0)
        enumerator = ct.c_void_p()
        clsid = self._guid(self._CLSID_ENUMERATOR)
        iid = self._guid(self._IID_ENUMERATOR)
        self._check(
            self._ole32.CoCreateInstance(
                ct.byref(clsid), None, 0x17, ct.byref(iid), ct.byref(enumerator)
            ),
            "open the audio devices",
        )
        device = ct.c_void_p()
        volume = ct.c_void_p()
        try:
            get_default = self._method(
                enumerator.value, 4, ct.c_int, ct.c_int, ct.POINTER(ct.c_void_p)
            )
            # eRender = 0, eMultimedia = 1
            self._check(get_default(0, 1, ct.byref(device)), "find the speakers")
            activate = self._method(
                device.value,
                3,
                ct.c_void_p,
                ct.c_ulong,
                ct.c_void_p,
                ct.POINTER(ct.c_void_p),
            )
            iid_vol = self._guid(self._IID_ENDPOINT_VOLUME)
            self._check(
                activate(ct.byref(iid_vol), 0x17, None, ct.byref(volume)),
                "open the volume control",
            )

            def method(index: int, *argtypes: Any) -> Callable[..., int]:
                return self._method(volume.value, index, *argtypes)

            return fn(method)
        finally:
            for obj in (volume, device, enumerator):
                if obj.value:
                    self._release(obj.value)

    def get(self) -> tuple[int, bool]:
        """(volume 0 to 100, muted)."""
        ct = self._ct

        def read(method: Callable[..., Callable[..., int]]) -> tuple[int, bool]:
            level = ct.c_float()
            muted = ct.c_int()
            self._check(
                method(9, ct.POINTER(ct.c_float))(ct.byref(level)), "read the volume"
            )
            self._check(method(15, ct.POINTER(ct.c_int))(ct.byref(muted)), "read mute")
            return round(level.value * 100), bool(muted.value)

        return self._with_volume(read)

    def set(self, level: Optional[int] = None, muted: Optional[bool] = None) -> None:
        ct = self._ct

        def write(method: Callable[..., Callable[..., int]]) -> None:
            if level is not None:
                self._check(
                    method(7, ct.c_float, ct.c_void_p)(
                        max(0, min(100, level)) / 100.0, None
                    ),
                    "set the volume",
                )
            if muted is not None:
                self._check(method(14, ct.c_int, ct.c_void_p)(int(muted), None), "mute")

        self._with_volume(write)


# ---------------------------------------------------------------------------
# Controller
# ---------------------------------------------------------------------------


class MediaController:
    """Runs media and volume actions; every Windows call can be replaced in tests."""

    def __init__(
        self,
        *,
        session_runner: Optional[Callable[[str], dict[str, Any]]] = None,
        key_presser: Optional[Callable[[str], None]] = None,
        audio: Optional[Any] = None,
        background_music: Optional[Any] = None,
    ) -> None:
        self._session_runner = session_runner or run_session_script
        self._key_presser = key_presser or press_media_key
        self._audio = audio
        self._music = background_music

    @property
    def audio(self) -> Any:
        if self._audio is None:
            self._audio = _CoreAudio()
        return self._audio

    @property
    def music(self) -> Any:
        if self._music is None:
            from openjarvis.tools.music import get_player

            self._music = get_player()
        return self._music

    def _background_track(self) -> Optional[dict[str, Any]]:
        try:
            return self.music.now_playing()
        except Exception:  # noqa: BLE001 - the music tool may be unavailable
            return None

    def run(self, action: str, level: Any = None) -> tuple[bool, str]:
        if action not in ACTIONS:
            return (
                False,
                f"Unknown action '{action}'. Use one of: {', '.join(ACTIONS)}.",
            )
        if not proc_util.IS_WINDOWS:
            return False, "Media control only works on Windows."
        if action in VOLUME_ACTIONS:
            return self._volume(action, level)
        return self._player(action)

    def _volume(self, action: str, level: Any) -> tuple[bool, str]:
        try:
            current, muted = self.audio.get()
            if action == "mute":
                self.audio.set(muted=True)
                return True, "The PC is muted."
            if action == "unmute":
                self.audio.set(muted=False)
                return True, f"The PC is unmuted (volume {current})."
            target = volume_target(action, current, level)
            self.audio.set(level=target, muted=False if muted and target > 0 else None)
            new_level, _ = self.audio.get()
        except MediaError as exc:
            return False, str(exc)
        except OSError as exc:
            return False, f"Could not reach the Windows volume control: {exc}"
        note = " and unmuted" if muted and target > 0 else ""
        return True, f"PC volume set to {new_level} (was {current}){note}."

    def _player(self, action: str) -> tuple[bool, str]:
        background = self._background_track()
        if background and action in ("pause", "stop", "toggle"):
            self.music.stop()
            title = background.get("title") or "the background music"
            return True, f"Stopped Jarvis's background music ({title})."
        if background and action in ("next", "previous"):
            return True, (
                f"Jarvis's background music ({background.get('title')}) plays one "
                "track and cannot skip. Ask Jarvis to play something else instead."
            )
        try:
            data = self._session_runner(action)
        except (MediaError, OSError, ValueError, subprocess.SubprocessError) as exc:
            logger.debug("Media session API unavailable: %s", exc)
            return self._fallback(action, background)
        ok, text = summarise_session_result(action, data)
        if background and action == "status":
            text = (
                f"Jarvis's background music is playing: {background.get('title')}. "
                + (text if data.get("before") else "")
            )
            ok = True
        return ok, text.strip()

    def _fallback(
        self, action: str, background: Optional[dict[str, Any]]
    ) -> tuple[bool, str]:
        if action == "status":
            if background:
                return (
                    True,
                    f"Jarvis's background music is playing: {background.get('title')}.",
                )
            return False, "Could not read what is playing on the PC."
        try:
            self._key_presser(action)
        except OSError as exc:
            return False, f"Could not press the media key: {exc}"
        return True, (
            f"Pressed the {action} media key. Jarvis cannot see which track is "
            "playing, so it cannot confirm the result."
        )


_CONTROLLER: Optional[MediaController] = None


def get_controller() -> MediaController:
    global _CONTROLLER
    if _CONTROLLER is None:
        _CONTROLLER = MediaController()
    return _CONTROLLER


@ToolRegistry.register("media_control")
class MediaControlTool(BaseTool):
    """Play, pause, skip and change the volume of whatever is playing on the PC."""

    tool_id = TOOL_NAME

    def __init__(self, controller: Optional[MediaController] = None, **_: Any) -> None:
        self._controller = controller

    @property
    def controller(self) -> MediaController:
        return self._controller or get_controller()

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Control the music or video playing on this PC in any app "
                "(YouTube Music, YouTube, Spotify, a browser tab) and the PC "
                "volume. Use it for: pause, resume, skip / next song, previous "
                "song, volume up or down, set volume to a number, mute, unmute, "
                "and action=status for 'what song is this', 'who sings this' or "
                "'what's playing' (it reads the title and artist from the "
                "player, so never ask the user for them). To start new music "
                "from a search, use play_background_music instead."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(ACTIONS),
                        "description": (
                            "play = resume, pause, toggle = play/pause, next = "
                            "skip this song, previous, stop, status = what is "
                            "playing, volume_up, volume_down, set_volume, mute, "
                            "unmute."
                        ),
                    },
                    "level": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 100,
                        "description": (
                            "For set_volume: the volume from 0 to 100. For "
                            "volume_up / volume_down: how much to change it "
                            f"(default {VOLUME_STEP})."
                        ),
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            category="media",
            timeout_seconds=_SCRIPT_TIMEOUT + 5,
            required_capabilities=["code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action") or "").strip().lower()
        ok, text = self.controller.run(action, params.get("level"))
        return ToolResult(tool_name=self.tool_id, content=text, success=ok)


__all__ = [
    "ACTIONS",
    "MediaControlTool",
    "MediaController",
    "MediaError",
    "app_name",
    "describe_track",
    "get_controller",
    "summarise_session_result",
    "volume_target",
]
