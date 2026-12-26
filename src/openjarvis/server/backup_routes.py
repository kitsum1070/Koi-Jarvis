"""Backups of Jarvis's data, for the dashboard's Settings."""

from __future__ import annotations

import logging
from typing import Any, NoReturn

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from openjarvis.backup import restore, service, store
from openjarvis.backup.contents import PARTS
from openjarvis.backup.errors import BackupError, BackupNotFound

logger = logging.getLogger(__name__)

# Plain functions, which FastAPI runs in a thread: copying takes a while, and
# replies must not wait for it.
router = APIRouter(prefix="/v1/backups", tags=["backups"])


class RestoreParts(BaseModel):
    parts: list[str]


def _refuse(exc: Exception) -> NoReturn:
    status = 500
    if isinstance(exc, BackupNotFound):
        status = 404
    elif isinstance(exc, BackupError):
        status = 409
    else:
        logger.warning("Backup request failed", exc_info=exc)
    raise HTTPException(status, store.explain(exc)) from exc


@router.get("")
def show() -> dict[str, Any]:
    try:
        backups = store.list_backups()
    except OSError as exc:
        _refuse(exc)
    return {
        "automatic": service.automatic(),
        "keep": service.keep_daily(),
        "folder": str(store.saved_folder()),
        "problem": service.last_problem(),
        "parts": [{"id": key, "label": label} for key, label in PARTS.items()],
        "backups": [
            {
                "id": item.id,
                "created_at": item.created_at,
                "kind": item.kind,
                "size": item.size,
                "parts": item.parts,
                "damaged": list(item.damaged),
            }
            for item in backups
        ],
        "waiting": restore.requested(),
        "last_restore": restore.last_result(),
    }


@router.post("")
def make() -> dict[str, Any]:
    try:
        store.create(store.MANUAL)
    except Exception as exc:  # noqa: BLE001 - every failure is told
        _refuse(exc)
    return show()


@router.post("/{backup_id}/restore")
def restore_at_next_start(backup_id: str, body: RestoreParts) -> dict[str, Any]:
    """Check the backup, and put it back when Jarvis is next started."""
    try:
        restore.request(backup_id, body.parts)
    except Exception as exc:  # noqa: BLE001 - every failure is told
        _refuse(exc)
    return show()


@router.delete("/waiting")
def cancel_restore() -> dict[str, Any]:
    try:
        restore.cancel_request()
    except OSError as exc:
        _refuse(exc)
    return show()


@router.delete("/{backup_id}")
def delete(backup_id: str) -> dict[str, Any]:
    try:
        service.delete(backup_id)
    except Exception as exc:  # noqa: BLE001 - every failure is told
        _refuse(exc)
    return show()


__all__ = ["router"]
