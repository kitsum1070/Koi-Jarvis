"""Routes used by the desktop buddy (``apps/desktop-buddy``).

Replies come from ``/v1/chat/completions`` like any other client. These
routes cover what the buddy does without a chat turn: the tray's "Stop
music", the volume slider, start page sign-in from its settings panel,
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
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

BUDDY_TOOLS = frozenset(
    {
        "add_url_to_startpage",
        "play_background_music",
        "set_music_volume",
        "start_voice_clip",
        "stop_music",
        "stop_voice_clip",
    }
)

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


class MusicSettings(BaseModel):
    volume: Optional[int] = Field(default=None, ge=0, le=100)
    default_query: Optional[str] = Field(default=None, max_length=300)


class SendCode(BaseModel):
    email: str = Field(max_length=320)


class Verify(BaseModel):
    email: str = Field(max_length=320)
    code: str = Field(max_length=4000)


class Warm(BaseModel):
    model: Optional[str] = Field(default=None, max_length=200)


# Models being loaded right now, so repeated warm requests do not pile up.
_warming: set[str] = set()


@router.post("/warm")
async def warm(body: Warm, request: Request):
    """Load the reply model ahead of the first message.

    Ollama unloads an idle model and loading it again takes 15 seconds or
    more, so the buddy calls this when it starts and when the pointer rests
    on it, while the user is still typing.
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
        await asyncio.to_thread(engine.prepare, model)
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


@router.get("/music")
async def music_status():
    from openjarvis.tools.music import get_player

    player = get_player()
    current = await asyncio.to_thread(player.now_playing)
    prefs = player.preferences()
    return {
        "playing": bool(current),
        "title": (current or {}).get("title"),
        "volume": prefs["volume"],
        "defaultQuery": prefs["default_query"],
    }


@router.post("/music/stop")
async def music_stop(request: Request):
    _require_json(request)
    from openjarvis.tools.music import get_player

    stopped = await asyncio.to_thread(get_player().stop)
    return {"stopped": stopped}


@router.post("/music/settings")
async def music_settings(body: MusicSettings, request: Request):
    _require_json(request)
    from openjarvis.tools.music import get_player

    player = get_player()
    try:
        if body.default_query is not None:
            player.save_preferences(default_query=body.default_query)
        if body.volume is not None:
            await asyncio.to_thread(player.set_volume, body.volume)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    prefs = player.preferences()
    return {"volume": prefs["volume"], "defaultQuery": prefs["default_query"]}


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
