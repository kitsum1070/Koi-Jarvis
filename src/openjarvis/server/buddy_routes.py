"""Routes used by the desktop buddy (``apps/desktop-buddy``).

Replies come from ``/v1/chat/completions`` like any other client. These
routes cover what the buddy does without a chat turn: the tray's "Stop
music", the music page of its settings, start page sign-in from there,
loading the reply model before the first message, and running a buddy tool
directly when the buddy uses one of its fallback language models. Only the
buddy's own tools can be run here.

Every route lives under ``/v1/`` so the API key middleware protects it, and
write routes only accept ``application/json`` bodies, which a web page on
another site cannot send to this server without a CORS preflight.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from openjarvis.server import client_contract

logger = logging.getLogger(__name__)

BUDDY_TOOLS = frozenset(client_contract.BUDDY_TOOLS)

router = APIRouter(prefix="/v1/buddy", tags=["desktop-buddy"])

_startpage_client: Any = None


def _require_json(request: Request) -> None:
    content_type = request.headers.get("content-type", "")
    if not content_type.split(";")[0].strip().lower() == "application/json":
        raise HTTPException(status_code=415, detail="Send a JSON body.")


def _startpage():
    """One client per server, so a pending emailed link finds its listener."""
    global _startpage_client
    from openjarvis.tools.startpage import StartpageClient, load_project_settings

    url, key = load_project_settings()
    current = _startpage_client
    if current is None or current.url != url.rstrip("/") or current.key != key:
        _startpage_client = StartpageClient(url, key)
    return _startpage_client


class ToolRun(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


class SavedMusic(BaseModel):
    name: str = Field(max_length=300)
    query: str = Field(min_length=1, max_length=300)
    cover: str = Field(default="", max_length=600, pattern=r"^(https://.*)?$")


class MusicSettings(BaseModel):
    volume: Optional[int] = Field(default=None, ge=0, le=100)
    default_query: Optional[str] = Field(default=None, max_length=300)
    saved: Optional[list[SavedMusic]] = Field(default=None, max_length=51)
    # The volume slider has not come to rest yet.
    moving: bool = False


class MusicPlay(BaseModel):
    """What to play: a search or link, or a match the user picked for a search."""

    query: str = Field(default="", max_length=300)
    page: str = Field(default="", max_length=300, pattern=r"^(https?://.*)?$")
    index: int = Field(default=1, ge=1, le=50)


class MusicSearch(BaseModel):
    query: str = Field(min_length=1, max_length=300)


class MusicFind(MusicSearch):
    kind: Literal["songs", "playlists"] = "songs"


class MusicPlaylist(BaseModel):
    link: str = Field(min_length=1, max_length=300)


class MusicPlaylistPlay(MusicPlaylist):
    start: Optional[int] = Field(default=None, ge=0)
    shuffle: Optional[bool] = None


class PlaylistAdd(MusicPlaylist):
    page: str = Field(max_length=300, pattern=r"^https://")
    position: Optional[int] = Field(default=None, ge=0)


class PlaylistRemove(MusicPlaylist):
    item: str = Field(min_length=1, max_length=200)


class PlaylistMove(PlaylistRemove):
    to: int = Field(ge=0)


class MusicShuffle(BaseModel):
    shuffle: bool


class MusicSeek(BaseModel):
    seconds: float = Field(ge=0, le=360_000)


class MusicPreview(BaseModel):
    page: str = Field(default="", max_length=300, pattern=r"^(https?://.*)?$")


class SendCode(BaseModel):
    email: str = Field(max_length=320)


class Verify(BaseModel):
    email: str = Field(max_length=320)
    code: str = Field(max_length=4000)


class Warm(BaseModel):
    model: Optional[str] = Field(default=None, max_length=200)


# Models being loaded right now, so repeated warm requests do not pile up.
_warming: set[str] = set()


def _load(engine: Any, agent: Any, model: str) -> None:
    """Load *model*, with the agent's instructions and tools already read."""
    opening = getattr(agent, "opening_prompt", None)
    start = opening() if callable(opening) else None
    if start is None:
        engine.prepare(model)
    else:
        engine.prepare_prompt(model, *start)


@router.post("/warm")
async def warm(body: Warm, request: Request):
    """Load the reply model ahead of the first message.

    Ollama unloads an idle model and loading it again takes 15 seconds or
    more, so the buddy calls this when it starts and when the pointer rests
    on it, and the dashboard when its message box opens. A model that has to be
    loaded also reads the instructions and tool descriptions, which takes the
    first message several more seconds otherwise.
    """
    _require_json(request)
    model = (body.model or "").strip() or getattr(request.app.state, "model", "")
    engine = getattr(request.app.state, "engine", None)
    if not model or engine is None:
        return {"model": model, "ready": False}
    if model in _warming:
        return {"model": model, "ready": False, "loading": True}
    _warming.add(model)
    try:
        agent = getattr(request.app.state, "agent", None)
        await asyncio.to_thread(_load, engine, agent, model)
    except Exception:  # noqa: BLE001 - warming is best effort
        logger.debug("Could not load %s ahead of time", model, exc_info=True)
        return {"model": model, "ready": False}
    finally:
        _warming.discard(model)
    return {"model": model, "ready": True}


@router.post("/tools/{tool_name}")
async def run_tool(tool_name: str, body: ToolRun, request: Request):
    """Run one buddy tool with the server's event bus, so moods still follow it."""
    _require_json(request)
    if tool_name not in BUDDY_TOOLS:
        raise HTTPException(status_code=404, detail="Not a desktop buddy tool.")
    import openjarvis.tools  # noqa: F401  # register tools
    from openjarvis.core.registry import ToolRegistry
    from openjarvis.core.types import ToolCall
    from openjarvis.tools._stubs import ToolExecutor

    if not ToolRegistry.contains(tool_name):
        raise HTTPException(status_code=404, detail="That tool is not available.")
    tool = ToolRegistry.get(tool_name)()
    executor = ToolExecutor(
        [tool],
        bus=getattr(request.app.state, "bus", None),
        capability_policy=getattr(request.app.state, "capability_policy", None),
        agent_id="desktop-buddy",
    )
    call = ToolCall(id="buddy", name=tool_name, arguments=json.dumps(body.arguments))
    result = await asyncio.to_thread(executor.execute, call)
    return {"tool": tool_name, "success": result.success, "content": result.content}


def _music_settings_of(player: Any) -> dict[str, Any]:
    prefs = player.preferences()
    return {
        "volume": prefs["volume"],
        "defaultQuery": prefs["default_query"],
        "saved": prefs["saved"],
    }


def _playlist_now(queue: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if queue is None:
        return None
    return {
        "name": queue["name"],
        "link": queue["link"],
        "number": queue["at"] + 1,
        "count": len(queue["order"]),
    }


def _queued_artist(queue: Optional[dict[str, Any]]) -> str:
    """Who the playlist names for its current song; the video itself may name nobody."""
    if not queue:
        return ""
    return str(queue["tracks"][queue["order"][queue["at"]]].get("artist") or "")


def _music_status(player: Any) -> dict[str, Any]:
    from openjarvis.media.music_player import has_more

    now = player.status()
    track = now["track"] or {}
    query = str(track.get("query") or "")
    return {
        "state": now["state"],
        "title": track.get("title"),
        "query": query,
        "page": str(track.get("page") or ""),
        "canSkip": has_more(query),
        "finding": now["finding"],
        "artist": track.get("artist") or _queued_artist(now["queue"]),
        "cover": track.get("cover") or "",
        "duration": track.get("duration"),
        "position": now["position"],
        "live": bool(track.get("live")),
        "shuffle": player.preferences()["shuffle"],
        "playlist": _playlist_now(now["queue"]),
        "preview": now["sample"],
        "previewLeft": now["sample_left"],
        **_music_settings_of(player),
    }


async def _music_do(action: Callable[[Any], Any]) -> Any:
    """Run *action* on the player off the event loop, with problems in plain words."""
    from openjarvis.media.music_player import Superseded, get_player, plain_problem

    player = get_player()
    try:
        return await asyncio.to_thread(action, player)
    except Superseded:
        return None
    except (RuntimeError, ValueError, OSError) as exc:
        logger.info("Music: %s", exc)
        raise HTTPException(status_code=400, detail=plain_problem(exc)) from None


async def _music_then_status(action: Callable[[Any], Any]) -> dict[str, Any]:
    await _music_do(action)
    return await _music_do(_music_status)


@router.get("/music")
async def music_status():
    return await _music_do(_music_status)


@router.post("/music/play")
async def music_play(body: MusicPlay, request: Request):
    """Answers once it plays, a few seconds later, or a newer request replaced it."""
    _require_json(request)
    return await _music_then_status(
        lambda p: p.play(body.query, index=body.index, page=body.page)
    )


@router.post("/music/pause")
async def music_pause(request: Request):
    _require_json(request)
    return await _music_then_status(lambda p: p.pause())


@router.post("/music/resume")
async def music_resume(request: Request):
    """Carries on from a pause, or plays the last track again."""
    _require_json(request)
    return await _music_then_status(lambda p: p.resume())


@router.post("/music/next")
async def music_next(request: Request):
    _require_json(request)
    return await _music_then_status(lambda p: p.skip())


@router.post("/music/search")
async def music_search(body: MusicSearch, request: Request):
    """Matches on YouTube to choose from; nothing starts playing."""
    _require_json(request)
    return {"results": await _music_do(lambda p: p.search(body.query))}


async def _look_up(action: Callable[[Any], Any]) -> Any:
    from openjarvis.media.youtube_music import get_catalogue

    return await _music_do(lambda _: action(get_catalogue()))


@router.post("/music/find")
async def music_find(body: MusicFind, request: Request):
    """Songs or public playlists on YouTube Music; nothing starts playing."""
    _require_json(request)
    return {"results": await _look_up(lambda c: getattr(c, body.kind)(body.query))}


@router.post("/music/playlist")
async def music_playlist(body: MusicPlaylist, request: Request):
    """A playlist with its songs; nothing starts playing."""
    from openjarvis.media.youtube_account import open_playlist

    _require_json(request)
    return await _music_do(lambda _: open_playlist(body.link))


async def _account_do(action: Callable[[Any], Any]) -> Any:
    from openjarvis.media.youtube_account import get_account

    return await _music_do(lambda _: action(get_account()))


@router.get("/music/account")
async def music_account():
    """Whether the user is signed in to YouTube, and how a sign-in is going."""
    return await _account_do(lambda a: a.status())


@router.post("/music/account/sign-in")
async def music_account_sign_in(request: Request):
    """Google's page for the browser; the account says when the user is back."""
    _require_json(request)
    return {"url": await _account_do(lambda a: a.sign_in())}


@router.post("/music/account/sign-out")
async def music_account_sign_out(request: Request):
    _require_json(request)
    await _account_do(lambda a: a.sign_out())
    return await _account_do(lambda a: a.status())


@router.post("/music/account/playlists")
async def music_account_playlists(request: Request):
    _require_json(request)
    return {"results": await _account_do(lambda a: a.playlists())}


@router.post("/music/account/find")
async def music_account_find(body: MusicSearch, request: Request):
    """Songs in the user's own playlists."""
    _require_json(request)
    return {"results": await _account_do(lambda a: a.find(body.query))}


@router.post("/music/playlist/add")
async def music_playlist_add(body: PlaylistAdd, request: Request):
    """Each change answers with the playlist as it is then."""
    _require_json(request)
    return await _account_do(lambda a: a.add(body.link, body.page, body.position))


@router.post("/music/playlist/remove")
async def music_playlist_remove(body: PlaylistRemove, request: Request):
    _require_json(request)
    return await _account_do(lambda a: a.remove(body.link, body.item))


@router.post("/music/playlist/move")
async def music_playlist_move(body: PlaylistMove, request: Request):
    _require_json(request)
    return await _account_do(lambda a: a.move(body.link, body.item, body.to))


@router.post("/music/playlist/play")
async def music_playlist_play(body: MusicPlaylistPlay, request: Request):
    _require_json(request)
    return await _music_then_status(
        lambda p: p.play_list(body.link, start=body.start, shuffle=body.shuffle)
    )


@router.post("/music/previous")
async def music_previous(request: Request):
    _require_json(request)
    return await _music_then_status(lambda p: p.previous())


@router.post("/music/shuffle")
async def music_shuffle(body: MusicShuffle, request: Request):
    _require_json(request)
    return await _music_then_status(lambda p: p.set_shuffle(body.shuffle))


@router.post("/music/seek")
async def music_seek(body: MusicSeek, request: Request):
    _require_json(request)
    return await _music_then_status(lambda p: p.seek(body.seconds))


@router.post("/music/preview")
async def music_preview(body: MusicPreview, request: Request):
    """Part of a song, with the music paused for it. No page ends the preview."""
    _require_json(request)
    return await _music_then_status(
        lambda p: p.preview(body.page) if body.page else p.stop_preview()
    )


@router.post("/music/stop")
async def music_stop(request: Request):
    _require_json(request)
    from openjarvis.media.music_player import get_player

    stopped = await asyncio.to_thread(get_player().stop)
    return {"stopped": stopped}


@router.post("/music/settings")
async def music_settings(body: MusicSettings, request: Request):
    _require_json(request)
    from openjarvis.media.music_player import get_player

    player = get_player()
    try:
        if body.default_query is not None:
            player.save_preferences(default_query=body.default_query)
        if body.saved is not None:
            player.save_preferences(
                saved=[s.model_dump(exclude_defaults=True) for s in body.saved]
            )
        if body.volume is not None:
            await asyncio.to_thread(player.set_volume, body.volume, moving=body.moving)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _music_settings_of(player)


def _startpage_call(fn, *args):
    from openjarvis.tools.startpage import StartpageError

    try:
        return fn(*args)
    except StartpageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:  # noqa: BLE001 - never echo tokens or URLs from httpx
        logger.debug("Start page request failed", exc_info=True)
        raise HTTPException(
            status_code=502, detail="Could not reach the start page service."
        ) from None


@router.get("/startpage/status")
async def startpage_status():
    return await asyncio.to_thread(_startpage_call, lambda: _startpage().status())


@router.post("/startpage/send-code")
async def startpage_send_code(body: SendCode, request: Request):
    _require_json(request)
    await asyncio.to_thread(_startpage_call, lambda: _startpage().send_code(body.email))
    return {"sent": True}


@router.post("/startpage/verify")
async def startpage_verify(body: Verify, request: Request):
    _require_json(request)
    await asyncio.to_thread(
        _startpage_call, lambda: _startpage().verify(body.email, body.code)
    )
    return await asyncio.to_thread(_startpage_call, lambda: _startpage().status())


@router.post("/startpage/sign-out")
async def startpage_sign_out(request: Request):
    _require_json(request)
    await asyncio.to_thread(_startpage_call, lambda: _startpage().sign_out())
    return {"signedIn": False}


__all__ = ["BUDDY_TOOLS", "router"]
