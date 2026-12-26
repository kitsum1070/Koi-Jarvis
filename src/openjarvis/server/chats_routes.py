"""The dashboard's chats, kept on this computer instead of in one browser.

Jarvis also records each request and its reply as a trace (``traces.db``). A
request from the dashboard says which chat it belongs to, and that is noted
with its trace, so that deleting the chat removes those traces as well. Koi has
no chats, so her requests are noted as hers and go by age (``traces/koi.py``).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterable
from contextlib import contextmanager
from typing import Annotated, Any, Iterator

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from pydantic import AfterValidator, BaseModel, Field

from openjarvis.chats import ChatDeleted, ChatStore
from openjarvis.server.models import ChatCompletionRequest
from openjarvis.traces.store import FROM_KOI

logger = logging.getLogger(__name__)

# Plain functions, which FastAPI runs in a thread: a disk can be slow, and
# replies must not wait for it.
router = APIRouter(prefix="/v1/chats", tags=["chats"])

_opening = threading.Lock()

ChatId = Annotated[str, Field(min_length=1, max_length=200)]
# The latest moment JavaScript has a date for.
Moment = Annotated[int, Field(ge=0, le=8_640_000_000_000_000)]


def _valid_message(message: dict[str, Any]) -> dict[str, Any]:
    """Check what a chat cannot be shown without, and keep the rest as it is."""
    if not isinstance(message.get("id"), str) or not message["id"]:
        raise ValueError("a message needs an id")
    if message.get("role") not in ("user", "assistant"):
        raise ValueError("a message is from the user or the assistant")
    if not isinstance(message.get("content"), str):
        raise ValueError("a message needs its text")
    return message


class ChatChanges(BaseModel):
    """A chat's new or changed messages, not all of them."""

    title: str | None = None
    model: str
    createdAt: Moment
    updatedAt: Moment
    messages: list[Annotated[dict[str, Any], AfterValidator(_valid_message)]] = []


class WholeChat(ChatChanges):
    id: ChatId
    title: str


class AllChats(BaseModel):
    chats: list[WholeChat]


def _open(app: FastAPI) -> ChatStore:
    with _opening:
        store = getattr(app.state, "chat_store", None)
        if store is None:
            store = app.state.chat_store = ChatStore()
            # Any that an earlier run deleted the chat of but could not remove.
            _forget_traces(app, store.deleted())
        return store


def close_chat_store(app: FastAPI) -> None:
    with _opening:
        store = getattr(app.state, "chat_store", None)
        app.state.chat_store = None
    if store is not None:
        store.close()


class _ChatTraces:
    """The trace store for one request, which notes the chat it is from."""

    def __init__(self, app: FastAPI, traces: Any, chat_id: str) -> None:
        self._app = app
        self._traces = traces
        self._chat_id = chat_id

    def save(self, trace: Any) -> None:
        try:
            if _open(self._app).is_deleted(self._chat_id):
                # Deleted while the reply was being written.
                return
        except (OSError, sqlite3.Error):
            pass
        trace.metadata["chat_id"] = self._chat_id
        self._traces.save(trace)


class _KoiTraces:
    """The trace store for one request, which notes that it is from Koi."""

    def __init__(self, traces: Any) -> None:
        self._traces = traces

    def save(self, trace: Any) -> None:
        trace.metadata["from"] = FROM_KOI
        self._traces.save(trace)


def traces_for(app: FastAPI, asked: ChatCompletionRequest) -> Any:
    """Where the request *asked* saves its trace, or None."""
    traces = getattr(app.state, "trace_store", None)
    if traces is None:
        return None
    if asked.chat_id:
        return _ChatTraces(app, traces, asked.chat_id)
    return _KoiTraces(traces) if asked.from_koi else traces


def traces_since(app: FastAPI) -> int:
    """Since when a trace says which chat it is from, in milliseconds."""
    traces = getattr(app.state, "trace_store", None)
    try:
        return int(traces.chats_since() * 1000) if traces is not None else 0
    except sqlite3.Error:
        return 0


def _forget_traces(app: FastAPI, chat_ids: Iterable[str]) -> None:
    """Remove the traces of deleted chats. The chats stay deleted if it fails."""
    traces = getattr(app.state, "trace_store", None)
    if traces is None:
        return
    try:
        traces.forget_chats(chat_ids)
    except sqlite3.Error as exc:
        # Tried again when Jarvis next opens its chats.
        logger.warning("Could not remove the traces of deleted chats: %s", exc)


@contextmanager
def _store(request: Request) -> Iterator[ChatStore]:
    try:
        yield _open(request.app)
    except ChatDeleted as exc:
        raise HTTPException(410, "This chat was deleted.") from exc
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Could not use the chats database: %s", exc)
        raise HTTPException(
            503, "Jarvis could not read or write its chats file, chats.db."
        ) from exc


@router.get("")
def list_chats(
    request: Request,
    response: Response,
    with_messages: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    with _store(request) as store:
        chats = store.everything() if with_messages else store.summaries()
        return {
            "store": store.id,
            "restored": store.restored(),
            "tracesSince": traces_since(request.app),
            "chats": chats,
            "deleted": store.deleted(),
        }


@router.put("")
def replace_chats(body: AllChats, request: Request) -> dict[str, int]:
    with _store(request) as store:
        gone = store.replace(chat.model_dump() for chat in body.chats)
    _forget_traces(request.app, gone)
    return {"count": len(body.chats)}


# An ID from an imported file can have a slash in it, hence ":path".
@router.get("/{chat_id:path}")
def read_chat(chat_id: str, request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    with _store(request) as store:
        chat = store.get(chat_id)
    if chat is None:
        raise HTTPException(404, "There is no such chat.")
    return chat


@router.put("/{chat_id:path}")
def save_chat(chat_id: ChatId, body: ChatChanges, request: Request) -> dict[str, int]:
    with _store(request) as store:
        count = store.save(
            chat_id,
            title=body.title,
            model=body.model,
            created_at=body.createdAt,
            updated_at=body.updatedAt,
            messages=body.messages,
        )
    return {"messageCount": count}


@router.delete("/{chat_id:path}")
def delete_chat(chat_id: ChatId, request: Request) -> dict[str, bool]:
    with _store(request) as store:
        deleted = store.delete(chat_id)
    _forget_traces(request.app, [chat_id])
    return {"deleted": deleted}


__all__ = ["close_chat_store", "router", "traces_for"]
