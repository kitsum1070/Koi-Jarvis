"""List what Jarvis remembers, and delete single memories (Settings page)."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response

from openjarvis.memory.note_files import read_note_file
from openjarvis.memory.overview import (
    LEARNED,
    NOTES,
    PROFILE,
    SAVED,
    IndexedFile,
    Memory,
    delete_note,
    delete_saved,
    learned_memories,
    note_memories,
    saved_memories,
)
from openjarvis.memory.store import FactStore, create_fact_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/memories", tags=["memory"])

# What reading or changing any of the four places can raise.
_FAILURES = (OSError, sqlite3.Error, ValueError)


def _config(request: Request) -> Any:
    config = getattr(request.app.state, "config", None)
    if config is None:
        from openjarvis.core.config import load_config

        config = load_config()
    return config


def _fact_store(request: Request, config: Any) -> FactStore:
    """The store the server learns into, or the same file when learning is off."""
    service = getattr(request.app.state, "memory_service", None)
    if service is not None:
        return service.store
    memory = config.memory
    return create_fact_store(
        memory.backend, path=memory.facts_path, max_facts=memory.max_facts
    )


def _note_file(config: Any, place: str) -> tuple[Path, bool]:
    """The file behind *place*, and whether it goes into the prompt."""
    from openjarvis.prompt.builder import memory_file_paths

    files = config.memory_files
    used = memory_file_paths(files)[place == PROFILE]
    path = used or (files.user_path if place == PROFILE else files.memory_path)
    return Path(path).expanduser(), bool(used)


def _read_in_part(config: Any, place: str, path: Path) -> bool:
    """Whether the prompt has room for only part of a notes file."""
    limits = config.system_prompt
    limit = limits.user_max_chars if place == PROFILE else limits.memory_max_chars
    return len(read_note_file(path)) > limit


def _saved(config: Any) -> tuple[list[Memory], list[IndexedFile]]:
    if config.memory.default_backend != "sqlite":
        raise ValueError("only the sqlite backend can be listed")
    return saved_memories(Path(config.memory.db_path).expanduser())


@router.get("")
def list_memories(request: Request, response: Response) -> dict[str, Any]:
    """Every memory by place. A place that cannot be read says so."""
    response.headers["Cache-Control"] = "no-store"
    config = _config(request)
    learning = getattr(request.app.state, "memory_service", None) is not None
    recalled = bool(config.agent.context_from_memory)
    files: list[IndexedFile] = []
    places = []
    for place in (LEARNED, SAVED, PROFILE, NOTES):
        memories: list[Memory] = []
        in_use = read_in_part = False
        readable = True
        try:
            if place == LEARNED:
                memories = learned_memories(_fact_store(request, config))
                in_use = learning and recalled
            elif place == SAVED:
                memories, files = _saved(config)
                in_use = recalled
            else:
                path, in_use = _note_file(config, place)
                memories = note_memories(path, place)
                read_in_part = in_use and _read_in_part(config, place, path)
        except _FAILURES as exc:
            # The type only: some messages quote what was being read.
            logger.warning("Could not read %s memories: %s", place, type(exc).__name__)
            readable = False
        places.append(
            {
                "place": place,
                "in_use": in_use,
                "read_in_part": read_in_part,
                "readable": readable,
                "memories": [
                    {
                        "id": m.id,
                        "text": m.text,
                        "created_at": m.created_at,
                        "held_back": m.held_back,
                    }
                    for m in memories
                ],
            }
        )
    return {
        "learning": learning,
        "places": places,
        "files": [{"name": f.name, "passages": f.passages} for f in files],
    }


def _delete_saved(request: Request, config: Any, memory_id: str) -> bool:
    from openjarvis.server.agent_manager_routes import _get_or_create_memory_backend

    backend = _get_or_create_memory_backend(request.app.state, config)
    if backend is None:
        raise OSError("no memory backend")
    return delete_saved(Path(config.memory.db_path).expanduser(), backend, memory_id)


@router.delete("/{place}/{memory_id}")
def delete_memory(
    place: Literal["learned", "saved", "notes", "profile"],
    memory_id: str,
    request: Request,
) -> dict[str, bool]:
    """Delete one memory, so that the next reply no longer has it."""
    config = _config(request)
    try:
        if place == LEARNED:
            deleted = _fact_store(request, config).forget(memory_id)
        elif place == SAVED:
            deleted = _delete_saved(request, config, memory_id)
        else:
            from openjarvis.prompt.builder import refresh_prompt_files

            deleted = delete_note(_note_file(config, place)[0], memory_id)
            if deleted:
                refresh_prompt_files()
    except (*_FAILURES, RuntimeError) as exc:  # the search index raises RuntimeError
        logger.warning("Could not delete a %s memory: %s", place, type(exc).__name__)
        raise HTTPException(
            status_code=503, detail="Jarvis could not delete this memory. Try again."
        ) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="This memory was already gone.")
    return {"deleted": True}


__all__ = ["router"]
