"""Background music tools: play, stop and set the volume of Jarvis's music.

The player itself lives in :mod:`openjarvis.media.music_player`.
"""

from __future__ import annotations

from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.media import music_player
from openjarvis.media.music_player import YTDLP_TIMEOUT, MusicPlayer
from openjarvis.tools._stubs import BaseTool, ToolSpec


class _MusicTool(BaseTool):
    is_local = False

    def __init__(self, player: Optional[MusicPlayer] = None, **_: Any) -> None:
        self._player = player

    @property
    def player(self) -> MusicPlayer:
        return self._player or music_player.get_player()

    def _fail(self, message: str) -> ToolResult:
        return ToolResult(tool_name=self.tool_id, content=message, success=False)


@ToolRegistry.register("play_background_music")
class PlayMusicTool(_MusicTool):
    """Play music from YouTube in the background on this computer."""

    tool_id = "play_background_music"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Find music on YouTube and play it in the background on this "
                "computer. Use for 'bg music', 'play some music', 'put on "
                "lofi'. Leave query empty for the user's usual background "
                "music. Replaces anything already playing."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Optional search text or YouTube link, e.g. 'rainy "
                            "jazz cafe'. Empty means the usual background music."
                        ),
                    },
                    "volume": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 100,
                        "description": (
                            "Music volume from 0 to 100, only if the user names one."
                        ),
                    },
                },
                "additionalProperties": False,
            },
            category="media",
            latency_estimate=8.0,
            timeout_seconds=YTDLP_TIMEOUT + 20,
            required_capabilities=["network:fetch", "code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        query = params.get("query", "")
        if query is not None and not isinstance(query, str):
            return self._fail("query must be text.")
        volume = params.get("volume")
        if isinstance(volume, bool):
            return self._fail("volume must be a number from 0 to 100.")
        try:
            record = self.player.play(query or "", volume)
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            return self._fail(str(exc))
        except OSError as exc:
            return self._fail(f"Could not start the music player: {exc}")
        return ToolResult(
            tool_name=self.tool_id,
            content=f"Now playing: {record['title']} (volume {record['volume']}).",
            metadata={"title": record["title"], "volume": record["volume"]},
        )


@ToolRegistry.register("stop_music")
class StopMusicTool(_MusicTool):
    """Stop the background music."""

    tool_id = "stop_music"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description="Stop the background music that is playing on this computer.",
            parameters={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            category="media",
            timeout_seconds=15.0,
            required_capabilities=["code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        stopped = self.player.stop()
        return ToolResult(
            tool_name=self.tool_id,
            content="Music stopped." if stopped else "Nothing was playing.",
            metadata={"stopped": stopped},
        )


@ToolRegistry.register("set_music_volume")
class SetMusicVolumeTool(_MusicTool):
    """Change the background music volume."""

    tool_id = "set_music_volume"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Set the background music volume from 0 to 100. Applies to the "
                "track playing now and to later tracks."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "volume": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 100,
                        "description": "Volume from 0 (silent) to 100 (full).",
                    }
                },
                "required": ["volume"],
                "additionalProperties": False,
            },
            category="media",
            timeout_seconds=15.0,
            required_capabilities=["code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        volume = params.get("volume")
        if volume is None or isinstance(volume, bool):
            return self._fail("volume must be a number from 0 to 100.")
        try:
            level, record = self.player.set_volume(volume)
        except ValueError as exc:
            return self._fail(str(exc))
        except (FileNotFoundError, OSError) as exc:
            return self._fail(f"Could not restart the music player: {exc}")
        if record is None:
            text = f"Volume set to {level}. It applies to the next track."
        else:
            text = f"Volume set to {level} for {record['title']}."
        return ToolResult(
            tool_name=self.tool_id, content=text, metadata={"volume": level}
        )


__all__ = [
    "PlayMusicTool",
    "SetMusicVolumeTool",
    "StopMusicTool",
]
