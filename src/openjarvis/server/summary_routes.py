"""The morning summary for the dashboard, and its settings."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool

from openjarvis.core.config import load_config
from openjarvis.core.user_config import save_settings
from openjarvis.server import morning_summary as summary

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/daily/summary", tags=["daily"])

_MAX_PLACE = 120


class SummarySettings(BaseModel):
    enabled: StrictBool | None = None
    in_koi: StrictBool | None = None
    place: str | None = None


@router.get("")
def get_summary() -> dict[str, Any]:
    """Today's events, what is due and the weather. Looks nothing up when off."""
    if not summary.is_on():
        return {"enabled": False}
    return {"enabled": True, **summary.gather()}


def _settings() -> dict[str, Any]:
    from openjarvis.tools.google_calendar import connected_path

    return {
        "enabled": summary.is_on(),
        "in_koi": summary.in_koi(),
        "place": summary.home_place(),
        "calendar_connected": bool(connected_path()),
    }


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    return _settings()


@router.put("/settings")
def change_settings(body: SummarySettings) -> dict[str, Any]:
    """Save what is given. ``found`` names the place a new town was taken for."""
    changes: dict[tuple[str, ...], Any] = {}
    if body.enabled is not None:
        changes["digest", "summary"] = body.enabled
    if body.in_koi is not None:
        changes["digest", "summary_in_koi"] = body.in_koi
    found = None
    if body.place is not None:
        place = body.place.strip()
        if place:
            found = _find(place)
        changes["tools", "weather", "default_location"] = place
    if changes:
        try:
            save_settings(changes)
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Could not save the morning summary settings: %s", exc)
            raise HTTPException(500, "Could not save to config.toml.") from exc
        load_config.cache_clear()
        summary.ask_again()
    return {**_settings(), "found": found}


def _find(place: str) -> str:
    from openjarvis.tools import open_meteo_weather as weather

    if len(place) > _MAX_PLACE or not place.isprintable():
        raise HTTPException(422, "That is not a place name.")
    try:
        found = weather.find_place(place)
    except weather.WeatherServiceError as exc:
        raise HTTPException(
            502, "The weather service is not answering, so the town was not saved."
        ) from exc
    if found is None:
        raise HTTPException(
            422, f"No place called {place} was found. Try the town and country."
        )
    return weather.place_label(found)
