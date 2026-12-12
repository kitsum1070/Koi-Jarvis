"""One-off import of an existing IG Digest folder into the collection.

Reads ``reels.json``, ``seen.json``, ``feedback.json``, ``state.json``,
``profile.md``, ``follow_queue.txt``, ``followed.txt`` and ``site/thumbs``.
The old ``OK`` verdict becomes ``Bronze``. Trash reels are not added to the
collection but stay recorded as seen, so they are never downloaded again.
Running the import twice is safe: reels already present are left alone.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from openjarvis.igdigest.profile import migrate_verdicts
from openjarvis.igdigest.settings import IgDigestSettings
from openjarvis.igdigest.store import CollectionStore, normalise_verdict


@dataclass
class ImportReport:
    kept: int = 0
    trash: int = 0
    seen: int = 0
    already: int = 0
    thumbs: int = 0
    ratings: int = 0
    files: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = [
            f"{self.kept} reels added to the collection",
            f"{self.trash} Trash reels recorded as seen",
            f"{self.seen} other seen reels recorded",
            f"{self.thumbs} thumbnails copied",
            f"{self.ratings} ratings kept",
        ]
        if self.already:
            parts.append(f"{self.already} already in the collection")
        if self.files:
            parts.append("copied " + ", ".join(self.files))
        return "; ".join(parts)


def _load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def map_item(old: Dict[str, Any], feedback: Dict[str, Any]) -> Dict[str, Any]:
    """Convert one ``reels.json`` entry to the collection's item format."""
    verdict = normalise_verdict(old.get("verdict")) or "Bronze"
    thumb = old.get("thumb") or ""
    fb = feedback.get(old.get("id"), {}) if isinstance(feedback, dict) else {}
    item = {
        "id": old.get("id"),
        "url": old.get("url") or f"https://www.instagram.com/reel/{old.get('id')}/",
        "creator": old.get("creator"),
        "category": old.get("category"),
        "verdict": verdict,
        "title": old.get("title"),
        "takeaway": old.get("takeaway"),
        "insights": old.get("insights") or [],
        "action": old.get("action"),
        "caution": old.get("caution"),
        "recipe": old.get("recipe"),
        "watch_full": bool(old.get("watch_full")),
        "judged_from": old.get("source"),
        "source": old.get("collected_from"),
        "posted": old.get("posted"),
        "duration": old.get("duration"),
        "collected_at": old.get("added"),
        "thumbnail": Path(thumb).name if thumb else None,
    }
    if fb.get("rating") in ("up", "down"):
        item["rating"] = fb["rating"]
        item["rated_at"] = fb.get("rated_at")
    if fb.get("read"):
        item["watched_at"] = fb.get("rated_at") or old.get("added")
    return item


def import_legacy(
    src: Path, settings: IgDigestSettings, store: CollectionStore
) -> ImportReport:
    src = Path(src)
    if not (src / "reels.json").is_file() and not (src / "seen.json").is_file():
        raise FileNotFoundError(f"no reels.json or seen.json in {src}")
    settings.ensure_dirs()
    report = ImportReport()
    reels = _load(src / "reels.json", [])
    seen = _load(src / "seen.json", {})
    feedback = _load(src / "feedback.json", {})
    state = _load(src / "state.json", {})
    thumbs_src = src / "site" / "thumbs"

    existing = store.seen_ids()
    kept_items = []
    for old in reels if isinstance(reels, list) else []:
        if not isinstance(old, dict) or not old.get("id"):
            continue
        item = map_item(old, feedback)
        if item["verdict"] == "Trash":
            if old["id"] not in existing:
                report.trash += 1
            store.add_items([item])
            continue
        if store.get(item["id"]):
            report.already += 1
            continue
        kept_items.append(item)

    for item in kept_items:
        name = item.get("thumbnail")
        if name:
            source_thumb = thumbs_src / name
            target = settings.thumbs_dir / name
            if (
                source_thumb.is_file()
                and source_thumb.resolve().parent == thumbs_src.resolve()
            ):
                if not target.exists():
                    shutil.copy2(source_thumb, target)
                    report.thumbs += 1
            elif not target.exists():
                item["thumbnail"] = None
    result = store.add_items(kept_items)
    report.kept = result.added
    report.errors.extend(
        e for e in result.errors if "already in the collection" not in e
    )
    report.ratings = sum(1 for i in kept_items if i.get("rating"))

    for rid, entry in seen.items() if isinstance(seen, dict) else []:
        if rid in existing or store.get(rid):
            continue
        entry = entry if isinstance(entry, dict) else {}
        status = (
            normalise_verdict(entry.get("status")) or entry.get("status") or "skipped"
        )
        before = len(store.unseen([rid]))
        store.mark_seen(
            rid, status, str(entry.get("reason") or ""), str(entry.get("at") or "")
        )
        if before and status != "Trash":
            report.seen += 1

    if isinstance(state, dict):
        for key in ("last_run", "last_learned"):
            if state.get(key) and not store.get_meta(key):
                store.set_meta(key, str(state[key]))

    profile_src = src / "profile.md"
    if profile_src.is_file() and not settings.profile_file.exists():
        settings.profile_file.parent.mkdir(parents=True, exist_ok=True)
        settings.profile_file.write_text(
            migrate_verdicts(profile_src.read_text(encoding="utf-8")), encoding="utf-8"
        )
        report.files.append("profile.md")
    for name, target in (
        ("follow_queue.txt", settings.follow_queue_path),
        ("followed.txt", settings.followed_path),
    ):
        if (src / name).is_file() and not target.exists():
            shutil.copy2(src / name, target)
            report.files.append(name)
    return report


__all__ = ["ImportReport", "import_legacy", "map_item"]
