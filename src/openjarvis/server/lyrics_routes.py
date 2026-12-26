"""Lyrics routes: the live stream for the desktop buddy, and its actions.

``/v1/lyrics/stream`` is a WebSocket. The client says ``hello`` with
whether it wants lyrics; the server answers with a ``snapshot`` and then
sends ``playback``, ``lyrics``, ``display`` and ``track`` messages (see
``openjarvis.lyrics.service``). A client may send ``resync`` to get a fresh
snapshot (after the PC wakes, or when its page reloads).

Everything lives under ``/v1/``, so the API key middleware and the origin
guard protect it like the other routes. Write routes only take JSON bodies.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal, Optional

from fastapi import (
    APIRouter,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/lyrics", tags=["lyrics"])

#: Messages waiting for one slow client before the oldest is dropped.
QUEUE_SIZE = 200


def _service():
    from openjarvis.lyrics.service import get_service

    return get_service()


def _require_json(request: Request) -> None:
    content_type = request.headers.get("content-type", "")
    if content_type.split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="Send a JSON body.")


class Display(BaseModel):
    show: bool


class Offset(BaseModel):
    #: Change by this many milliseconds (positive shows lyrics earlier).
    delta_ms: Optional[int] = Field(default=None, ge=-10_000, le=10_000)
    reset: bool = False


class HideSong(BaseModel):
    hidden: bool = True


class Pick(BaseModel):
    #: One of the ``ref`` values in the lyrics message's ``choices``.
    ref: str = Field(min_length=1, max_length=1000)


class SettingsPatch(BaseModel):
    show: Optional[bool] = None
    online: Optional[bool] = None
    global_offset_ms: Optional[int] = Field(default=None, ge=-1000, le=1000)
    hide_fullscreen: Optional[bool] = None
    chinese: Optional[Literal["as_found", "traditional", "simplified"]] = None
    pin: Optional[str] = Field(default=None, max_length=200)


def _action(fn, *args: Any) -> dict[str, Any]:
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/now")
async def now() -> dict[str, Any]:
    return _service().snapshot()


@router.get("/full")
async def full() -> dict[str, Any]:
    return _service().full_text()


@router.get("/cover")
async def cover() -> Response:
    """The playing song's cover art, as the player gave it (404 when it gave none)."""
    data, kind = _service().cover()
    if not data:
        raise HTTPException(status_code=404, detail="No cover art for this song.")
    return Response(data, media_type=kind, headers={"Cache-Control": "no-store"})


@router.get("/details")
def details() -> dict[str, Any]:
    """Year, album and YouTube Music page for the playing song, looked up once."""
    return _action(_service().details)


@router.post("/display")
async def display(body: Display, request: Request) -> dict[str, Any]:
    _require_json(request)
    return await asyncio.to_thread(_service().set_display, body.show)


@router.post("/offset")
async def offset(body: Offset, request: Request) -> dict[str, Any]:
    _require_json(request)
    svc = _service()
    if body.reset:
        return await asyncio.to_thread(_action, svc.reset_offset)
    return await asyncio.to_thread(_action, svc.nudge_offset, body.delta_ms or 0)


@router.post("/wrong")
async def wrong(request: Request) -> dict[str, Any]:
    _require_json(request)
    return await asyncio.to_thread(_action, _service().wrong)


@router.post("/choose")
async def choose(body: Pick, request: Request) -> dict[str, Any]:
    _require_json(request)
    return await asyncio.to_thread(_action, _service().choose, body.ref)


@router.post("/look-again")
async def look_again(request: Request) -> dict[str, Any]:
    _require_json(request)
    return await asyncio.to_thread(_action, _service().look_again)


@router.post("/hide-song")
async def hide_song(body: HideSong, request: Request) -> dict[str, Any]:
    _require_json(request)
    return await asyncio.to_thread(_action, _service().hide_song, body.hidden)


@router.get("/settings")
async def get_settings() -> dict[str, Any]:
    return _service().settings()


@router.put("/settings")
async def put_settings(body: SettingsPatch, request: Request) -> dict[str, Any]:
    _require_json(request)
    changes = body.model_dump(exclude_none=True)
    return await asyncio.to_thread(lambda: _service().update_settings(**changes))


@router.delete("/cache")
async def clear_cache() -> dict[str, Any]:
    await asyncio.to_thread(_service().clear_cache)
    return {"cleared": True}


@router.websocket("/stream")
async def stream(websocket: WebSocket) -> None:
    from openjarvis.server.auth_middleware import authenticate_websocket

    expected_key = getattr(websocket.app.state, "api_key", "")
    authorized, subprotocol = authenticate_websocket(websocket, expected_key)
    if not authorized:
        await websocket.close(code=1008)
        return
    await websocket.accept(subprotocol=subprotocol)
    loop = asyncio.get_running_loop()
    outbox: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)

    def put(msg: dict[str, Any]) -> None:
        if outbox.full():
            try:
                outbox.get_nowait()
            except asyncio.QueueEmpty:
                pass
        outbox.put_nowait(msg)

    def send(msg: dict[str, Any]) -> None:
        try:
            loop.call_soon_threadsafe(put, msg)
        except RuntimeError:
            pass  # the loop closed

    svc = _service()
    sub = await asyncio.to_thread(svc.subscribe, send)
    recv: Optional[asyncio.Task] = None
    out: Optional[asyncio.Task] = None
    try:
        recv = asyncio.create_task(websocket.receive_json())
        out = asyncio.create_task(outbox.get())
        while True:
            done, _ = await asyncio.wait(
                {recv, out}, return_when=asyncio.FIRST_COMPLETED
            )
            if recv in done:
                try:
                    message = recv.result()
                except (WebSocketDisconnect, RuntimeError):
                    break
                except ValueError:
                    message = None
                if isinstance(message, dict):
                    kind = message.get("type")
                    if kind == "hello":
                        await asyncio.to_thread(
                            svc.hello,
                            sub,
                            want=bool(message.get("want", True)),
                            client=str(message.get("client") or ""),
                        )
                    elif kind == "resync":
                        await asyncio.to_thread(svc.resync, sub)
                recv = asyncio.create_task(websocket.receive_json())
            if out in done:
                await websocket.send_json(out.result())
                out = asyncio.create_task(outbox.get())
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001 - one broken client must not hurt the others
        logger.debug("Lyrics stream ended", exc_info=True)
    finally:
        for task in (recv, out):
            if task is not None:
                task.cancel()
        await asyncio.to_thread(svc.unsubscribe, sub)


__all__ = ["router"]
