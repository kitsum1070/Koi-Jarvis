"""FastAPI routes for the IG Digest reel collection (``/v1/igdigest``).

Covered by the server's API-key middleware like every other ``/v1`` route.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from openjarvis.igdigest.settings import (
    CATEGORIES,
    KEPT_VERDICTS,
    IgDigestSettings,
    load_settings,
)
from openjarvis.igdigest.store import ID_RE, CollectionStore


class WatchedBody(BaseModel):
    watched: bool = True


class RatingBody(BaseModel):
    rating: Optional[str] = None


class StarBody(BaseModel):
    starred: bool = True


class TopicBody(BaseModel):
    """One change to the topics: the topic's key, and a name or an order."""

    key: str = ""
    name: str = ""
    keys: List[str] = []


class PrefsBody(BaseModel):
    prefs: Dict[str, Any]


class LabelsBody(BaseModel):
    verdict: Optional[str] = None
    category: Optional[str] = None


def _public(reel: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(reel)
    out["thumbnail_url"] = (
        f"/v1/igdigest/thumbs/{reel['id']}" if reel.get("thumbnail") else None
    )
    out.pop("thumbnail", None)
    return out


def create_igdigest_router(
    *,
    settings_factory: Callable[[], IgDigestSettings] | None = None,
    store_factory: Callable[[IgDigestSettings], CollectionStore] | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/v1/igdigest", tags=["igdigest"])

    def settings() -> IgDigestSettings:
        return (settings_factory or load_settings)()

    def store() -> CollectionStore:
        if store_factory is not None:
            return store_factory(settings())
        from openjarvis.igdigest.service import get_store

        return get_store(settings())

    def _check_id(reel_id: str) -> str:
        if not ID_RE.match(reel_id):
            raise HTTPException(status_code=400, detail="Invalid reel id")
        return reel_id

    def _found(
        reel: Optional[Dict[str, Any]], detail: str = "Reel not found"
    ) -> Dict[str, Any]:
        if reel is None:
            raise HTTPException(status_code=404, detail=detail)
        return _public(reel)

    @router.get("/reels")
    async def list_reels(
        verdict: str = Query("", description="Comma-separated, e.g. gold,silver"),
        unwatched: bool = False,
        q: str = Query("", max_length=200),
        category: str = Query("", max_length=40),
        removed: bool = False,
        limit: int = Query(200, ge=1, le=1000),
        offset: int = Query(0, ge=0),
    ):
        verdicts = [v for v in verdict.split(",") if v.strip()]
        reels = store().list(
            verdicts=verdicts,
            unwatched=unwatched,
            query=q,
            category=category,
            removed=removed,
            limit=limit,
            offset=offset,
        )
        return {"reels": [_public(r) for r in reels], "count": len(reels)}

    @router.get("/unwatched")
    async def unwatched_highlights(limit: int = Query(6, ge=1, le=50)):
        """Unwatched Gold and Silver reels, best first (for the dashboard)."""
        s = store()
        reels = s.list(verdicts=["Gold", "Silver"], unwatched=True, limit=limit)
        counts = s.counts()["verdicts"]
        total = counts["Gold"]["unwatched"] + counts["Silver"]["unwatched"]
        return {"reels": [_public(r) for r in reels], "total": total}

    @router.get("/reels/{reel_id}")
    async def get_reel(reel_id: str):
        return _found(store().get(_check_id(reel_id)))

    @router.post("/reels/{reel_id}/watched")
    async def mark_watched(reel_id: str, body: WatchedBody):
        return _found(store().mark_watched(_check_id(reel_id), body.watched))

    @router.post("/reels/{reel_id}/rating")
    async def rate(reel_id: str, body: RatingBody):
        if body.rating not in ("up", "down", None):
            raise HTTPException(
                status_code=400, detail="rating must be up, down or null"
            )
        return _found(store().rate(_check_id(reel_id), body.rating))

    @router.post("/reels/{reel_id}/star")
    async def star(reel_id: str, body: StarBody):
        return _found(store().star(_check_id(reel_id), body.starred))

    def _topics(change: Callable[[CollectionStore], Dict[str, Any]]) -> Dict[str, Any]:
        try:
            return change(store())
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Topics change one step at a time, each applied to the list as it is now,
    # so two open windows cannot overwrite each other's topics.
    @router.get("/topics")
    async def get_topics():
        return store().topic_state()

    @router.post("/topics/add")
    async def add_topic(body: TopicBody):
        return _topics(lambda s: s.add_topic(body.name))

    @router.post("/topics/rename")
    async def rename_topic(body: TopicBody):
        return _topics(lambda s: s.rename_topic(body.key, body.name))

    @router.post("/topics/order")
    async def order_topics(body: TopicBody):
        return _topics(lambda s: s.order_topics(body.keys))

    @router.post("/topics/remove")
    async def remove_topic(body: TopicBody):
        return _topics(lambda s: s.remove_topic(body.key))

    @router.post("/topics/restore")
    async def restore_topic(body: TopicBody):
        return _topics(lambda s: s.restore_topic(body.key))

    @router.get("/prefs")
    async def get_prefs():
        return {"prefs": store().prefs()}

    @router.patch("/prefs")
    async def patch_prefs(body: PrefsBody):
        """Set the settings given and keep the rest."""
        try:
            return {"prefs": store().change_prefs(body.prefs)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/reels/{reel_id}/labels")
    async def relabel(reel_id: str, body: LabelsBody):
        try:
            reel = store().relabel(
                _check_id(reel_id), verdict=body.verdict, category=body.category
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _found(reel)

    @router.post("/reels/{reel_id}/remove")
    async def remove(reel_id: str):
        s = store()
        reel = s.remove(_check_id(reel_id))
        if reel is None:
            existing = s.get(reel_id)
            if existing is not None:
                return {"reel": _public(existing), "undo_days": s.undo_days}
            raise HTTPException(status_code=404, detail="Reel not found")
        return {"reel": _public(reel), "undo_days": s.undo_days}

    @router.post("/reels/{reel_id}/restore")
    async def restore(reel_id: str):
        return _found(
            store().undo_remove(_check_id(reel_id)),
            "Reel not found or the undo window has ended",
        )

    @router.get("/thumbs/{reel_id}")
    async def thumbnail(reel_id: str):
        _check_id(reel_id)
        cfg = settings()
        reel = store().get(reel_id)
        if reel is None or not reel.get("thumbnail"):
            raise HTTPException(status_code=404, detail="No thumbnail")
        root = cfg.thumbs_dir.resolve()
        path = (root / reel["thumbnail"]).resolve()
        if (
            not path.is_relative_to(root)
            or path.suffix.lower() != ".jpg"
            or not path.is_file()
        ):
            raise HTTPException(status_code=404, detail="No thumbnail")
        return FileResponse(
            str(path),
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=86400"},
        )

    @router.get("/status")
    async def status():
        from openjarvis.igdigest.pipeline import read_status
        from openjarvis.igdigest.schedule import plan

        cfg = settings()
        s = store()
        st = await asyncio.to_thread(read_status, cfg)
        return {
            "run": st,
            "schedule": plan(cfg, s).status(),
            "counts": s.counts(),
            "last_run": s.get_meta("last_run") or None,
            "judge": cfg.judge,
            "judge_model": cfg.judge_model if cfg.judge == "cli" else cfg.local_model,
            "undo_days": s.undo_days,
            "verdicts": list(KEPT_VERDICTS),
            "categories": list(CATEGORIES),
            "topics": s.topics(),
        }

    return router


__all__ = ["create_igdigest_router"]
