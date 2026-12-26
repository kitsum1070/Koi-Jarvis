"""Show and change the tools the server's agent may use (Settings page)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, StrictBool

from openjarvis.core.tool_selection import (
    FILE_ONLY,
    SWITCHABLE,
    SelectionError,
    change_selection,
    read_selection,
    resolve,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/tools", tags=["tools"])


class SelectionChange(BaseModel):
    changes: dict[str, StrictBool]


def _config_path(request: Request) -> Path:
    from openjarvis.core.user_config import config_file

    config = getattr(request.app.state, "config", None)
    path = getattr(config, "_config_path", None)
    return Path(path) if path else config_file()


def _mcp_names(request: Request) -> list[str]:
    names = []
    for tool in getattr(request.app.state, "mcp_tools", None) or []:
        try:
            names.append(str(tool.spec.name))
        except Exception:  # noqa: BLE001 - one broken adapter must not hide the rest
            logger.debug("Skipping an MCP tool without a name", exc_info=True)
    return names


def _available() -> dict[str, dict[str, Any]]:
    """Registered tools by name, with whether each has the keys it needs."""
    from openjarvis.server.agent_manager_routes import build_tools_list

    items = {t["name"]: t for t in build_tools_list() if t["source"] == "tool"}
    from openjarvis.core.registry import ToolRegistry

    # The list folds the browser tools into one entry; they are separate here.
    for name in ToolRegistry.keys():
        items.setdefault(name, {"name": name, "configured": True})
    return items


def _asks_first(name: str) -> bool:
    """Whether the tool waits for a confirmation, or cannot be checked."""
    from openjarvis.core.registry import ToolRegistry

    try:
        return bool(ToolRegistry.get(name)().spec.requires_confirmation)
    except Exception:  # noqa: BLE001 - treat a tool that cannot load as locked
        logger.debug("Could not check tool %s", name, exc_info=True)
        return True


def _switchable(available: dict[str, dict[str, Any]]) -> list[str]:
    return [n for n in SWITCHABLE if n in available and not _asks_first(n)]


def switchable_tools() -> list[str]:
    """Tools that may be switched on from the dashboard."""
    return _switchable(_available())


def _startup_names(request: Request, mcp: list[str]) -> set[str]:
    """The tools chosen when this server started."""
    config = getattr(request.app.state, "config", None)
    names, chosen = resolve(
        getattr(getattr(config, "tools", None), "enabled", None),
        getattr(getattr(config, "agent", None), "tools", None),
    )
    return set(names) if chosen else {*names, *mcp}


def _view(request: Request) -> dict[str, Any]:
    names, chosen = read_selection(_config_path(request))
    mcp = _mcp_names(request)
    saved = set(names) if chosen else {*names, *mcp}
    running = _startup_names(request, mcp)
    available = _available()
    switchable = _switchable(available)

    tools = [
        {
            "name": name,
            **SWITCHABLE[name]._asdict(),
            "enabled": name in saved,
            "running": name in running,
            "needs_key": not available[name]["configured"],
        }
        for name in switchable
    ]
    fixed = [
        {"name": name, "label": label, "reason": reason, "enabled": name in saved}
        for name, (label, reason) in FILE_ONLY.items()
        if name in available
    ]
    listed = {*switchable, *FILE_ONLY}
    fixed += [
        {
            "name": name,
            "label": name,
            "reason": "From a connected MCP server"
            if name in mcp
            else "Not available in Settings",
            "enabled": name in saved,
        }
        for name in dict.fromkeys([*mcp, *names])
        if name not in listed
    ]
    agent = getattr(request.app.state, "agent", None)
    return {
        "tools": tools,
        "fixed": fixed,
        "restart_needed": saved != running,
        "agent_uses_tools": bool(getattr(agent, "accepts_tools", False)),
    }


def _unreadable(exc: Exception) -> HTTPException:
    logger.warning("Could not read the tool selection: %s", exc)
    return HTTPException(
        status_code=500,
        detail="Jarvis could not read config.toml. Check the file for mistakes.",
    )


@router.get("/selection")
def get_selection(request: Request) -> dict[str, Any]:
    try:
        return _view(request)
    except (OSError, ValueError) as exc:
        raise _unreadable(exc) from exc


@router.put("/selection")
def put_selection(body: SelectionChange, request: Request) -> dict[str, Any]:
    """Save switched tools; they apply the next time the server starts."""
    allowed = set(switchable_tools())
    refused = sorted(name for name in body.changes if name not in allowed)
    if refused:
        raise HTTPException(
            status_code=403,
            detail=f"Only config.toml can change: {', '.join(refused)}.",
        )
    path = _config_path(request)
    try:
        read_selection(path)
    except (OSError, ValueError) as exc:
        raise _unreadable(exc) from exc
    try:
        change_selection(path, body.changes, implied=_mcp_names(request))
    except SelectionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("Could not save the tool selection: %s", exc)
        raise HTTPException(
            status_code=500, detail="Jarvis could not save to config.toml."
        ) from exc
    return get_selection(request)


__all__ = ["router", "switchable_tools"]
