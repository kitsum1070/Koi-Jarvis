"""Judges decide a verdict and write the summary for each pending reel.

Two judges share one interface:

* :class:`CliJudge` runs a headless command-line model (``judge_command`` and
  ``judge_model`` in settings). It gets read-only access to the pending
  folder so it can open the contact sheets itself.
* :class:`LocalJudge` uses a Jarvis inference engine with a vision model
  (``local_engine`` and ``local_model``); contact sheets are sent through
  ``Message.images``.

Both also update the "Learned from ratings" part of the taste profile.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from openjarvis.igdigest.settings import CATEGORIES, EM_DASH, IgDigestSettings

logger = logging.getLogger(__name__)

FRAME_HINT = (
    "Contact sheets show one frame every 3 seconds, 18 frames per sheet. Look at "
    "them when the reel relies on on-screen text or visuals, or has no speech."
)


def instructions() -> str:
    return (
        resources.files("openjarvis.igdigest")
        .joinpath("data", "JUDGE.md")
        .read_text(encoding="utf-8")
    )


# ---------------------------------------------------------------- pending reels


@dataclass
class PendingReel:
    id: str
    folder: Path
    meta: Dict[str, Any]
    transcript: str = ""
    frames: List[Path] = field(default_factory=list)

    def brief(self, *, frame_paths: bool) -> str:
        m = self.meta
        lines = [
            f"### Reel {self.id}",
            f"- creator: {m.get('creator') or 'unknown'}",
            f"- source: {m.get('source') or 'unknown'}",
            f"- posted: {m.get('posted') or 'unknown'}",
            f"- duration: {m.get('duration') or 'unknown'} s",
            f"- has video: {bool(m.get('has_video'))}",
            "",
            "Caption:",
            (m.get("caption") or "(none)").strip()[:2000],
            "",
            "Transcript:",
            (self.transcript or "(no speech)").strip()[:6000],
        ]
        if frame_paths and self.frames:
            lines += ["", "Contact sheets:", *[f"- {p}" for p in self.frames]]
        elif not self.frames:
            lines += ["", "Contact sheets: none"]
        return "\n".join(lines)


def load_pending(pending_dir: Path) -> List[PendingReel]:
    out = []
    if not pending_dir.is_dir():
        return out
    for d in sorted(pending_dir.iterdir()):
        meta_file = d / "meta.json"
        if not d.is_dir() or not meta_file.is_file():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except ValueError:
            continue
        transcript_file = d / "transcript.txt"
        out.append(
            PendingReel(
                id=d.name,
                folder=d,
                meta=meta,
                transcript=transcript_file.read_text(encoding="utf-8")
                if transcript_file.is_file()
                else "",
                frames=sorted(d.glob("frames_*.jpg")),
            )
        )
    return out


# ---------------------------------------------------------------- parsing


@dataclass
class JudgeOutput:
    items: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Dict[str, Any]] = field(default_factory=list)
    log: str = ""


def parse_json_payload(text: str) -> Any:
    """Find the first JSON object or array in a model reply."""
    if not text:
        raise ValueError("empty reply")
    decoder = json.JSONDecoder()
    stripped = text.strip()
    for i, ch in enumerate(stripped):
        if ch not in "{[":
            continue
        try:
            value, _ = decoder.raw_decode(stripped[i:])
            return value
        except ValueError:
            continue
    raise ValueError("no JSON found in reply")


def split_entries(payload: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split a reply into judged items and skipped reels."""
    if isinstance(payload, dict) and ("items" in payload or "skipped" in payload):
        entries = list(payload.get("items") or [])
        skipped = [s for s in payload.get("skipped") or [] if isinstance(s, dict)]
    elif isinstance(payload, list):
        entries, skipped = payload, []
    elif isinstance(payload, dict):
        entries, skipped = [payload], []
    else:
        raise ValueError("reply is not a JSON object or list")
    items = []
    for e in entries:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        if e.get("skip"):
            skipped.append({"id": str(e["id"]), "reason": str(e["skip"])})
        else:
            items.append(e)
    return items, [s for s in skipped if s.get("id")]


def finalise(
    entry: Dict[str, Any], reel: PendingReel, thumbs_dir: Path
) -> Dict[str, Any]:
    """Merge a judged entry with facts from the reel's metadata.

    Identity fields (url, creator, dates) always come from the metadata, never
    from the model.
    """
    m = reel.meta
    item = {k: v for k, v in entry.items() if v not in (None, "", [])}
    thumb = thumbs_dir / f"{reel.id}.jpg"
    item.update(
        {
            "id": reel.id,
            "url": m.get("url") or f"https://www.instagram.com/reel/{reel.id}/",
            "creator": m.get("creator"),
            "posted": m.get("posted"),
            "duration": m.get("duration"),
            "source": m.get("source"),
            "collected_at": m.get("collected"),
            "thumbnail": thumb.name if thumb.exists() else None,
            "judged_from": entry.get("used")
            or entry.get("source_used")
            or entry.get("judged_from"),
        }
    )
    item.pop("used", None)
    for key in ("title", "takeaway", "action", "caution"):
        if isinstance(item.get(key), str):
            item[key] = item[key].replace(EM_DASH, ", ").strip()
    if isinstance(item.get("takeaway_zh"), str):
        item["takeaway_zh"] = clean_zh(item["takeaway_zh"])
    if isinstance(item.get("insights"), list):
        item["insights"] = [str(x).replace(EM_DASH, ", ") for x in item["insights"]]
    return item


def clean_zh(text: str) -> str:
    """Swap the em dash (single or the doubled Chinese dash) for a full-width comma."""
    return text.replace(EM_DASH * 2, "，").replace(EM_DASH, "，").strip()


def parse_translations(text: str) -> Dict[str, str]:
    """Read ``{"items": [{"id": ..., "takeaway_zh": ...}]}`` into id -> text."""
    payload = parse_json_payload(text)
    if isinstance(payload, dict):
        payload = payload.get("items", [payload])
    if not isinstance(payload, list):
        raise ValueError("translations must be a list")
    out: Dict[str, str] = {}
    for e in payload:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        zh = e.get("takeaway_zh") or e.get("zh")
        if isinstance(zh, str) and zh.strip():
            out[str(e["id"])] = clean_zh(zh)
    return out


def _translate_prompt(reels: Sequence[Dict[str, Any]]) -> str:
    rows = "\n".join(
        json.dumps(
            {"id": r["id"], "title": r.get("title"), "takeaway": r["takeaway"]},
            ensure_ascii=False,
        )
        for r in reels
    )
    return (
        "Translate the takeaway of each Instagram reel summary below into "
        "Traditional Chinese as written in Hong Kong (standard written Chinese "
        "with Hong Kong characters and vocabulary, for example 的士, 薯仔, 雪櫃, "
        "粟粉). Keep the meaning and length; "
        "the reader skims it to decide whether to watch the reel. Keep English "
        "phrases a language lesson teaches, names, numbers, `code` and **bold** "
        "markers as they are. Use full-width Chinese punctuation and never the "
        "em dash.\n\n"
        + rows
        + '\n\nReply with JSON only: {"items": [{"id": "...", "takeaway_zh": "..."}]}'
    )


def parse_learned(text: str) -> List[str]:
    payload = parse_json_payload(text)
    if isinstance(payload, dict):
        payload = payload.get("learned", [])
    if not isinstance(payload, list):
        raise ValueError("learned must be a list")
    return [str(x) for x in payload if str(x).strip()]


def _judge_labels(r: Dict[str, Any]) -> tuple[Any, Any]:
    """A reel's category and what the judge first gave, as the judge can use them.

    A topic the user made is not a category the judge can choose, so moving a
    reel into one is not a correction: the judge's own category stands.
    """
    category, judged = r.get("category"), r.get("ai_category")
    if category not in CATEGORIES:
        return (judged if judged in CATEGORIES else None), None
    return category, (judged if judged != category else None)


def teaches(r: Dict[str, Any]) -> bool:
    """Whether a rated or relabelled reel holds anything the judge can learn."""
    if r.get("rating"):
        return True
    if r.get("ai_verdict") and r["ai_verdict"] != r.get("verdict"):
        return True
    return _judge_labels(r)[1] is not None


def _feedback_row(r: Dict[str, Any]) -> Dict[str, Any]:
    category, judged_category = _judge_labels(r)
    row = {
        "rating": r.get("rating"),
        "verdict": r.get("verdict"),
        "category": category,
        "creator": r.get("creator"),
        "title": r.get("title"),
        "takeaway": r.get("takeaway"),
    }
    if r.get("ai_verdict") and r["ai_verdict"] != r.get("verdict"):
        row["judged_verdict"] = r["ai_verdict"]
    if judged_category:
        row["judged_category"] = judged_category
    return {k: v for k, v in row.items() if v is not None}


def _learn_prompt(profile: str, ratings: Sequence[Dict[str, Any]]) -> str:
    rows = "\n".join(json.dumps(_feedback_row(r), ensure_ascii=False) for r in ratings)
    return (
        "You maintain the taste profile used to judge Instagram reels.\n\n"
        "Current profile:\n\n"
        + profile
        + "\n\nNew feedback. rating: up = liked, down = disliked. "
        "judged_verdict and judged_category are what the judge gave before "
        "the user corrected them to verdict and category; learn from the "
        "correction.\n"
        + rows
        + '\n\nRewrite only the "Learned from ratings" section as short, '
        "concrete patterns (topics, styles or creators to favour or avoid). "
        "Merge with the existing points instead of duplicating them; at most "
        "15 points. British English, never the em dash "
        'character. Reply with JSON only: {"learned": ["...", "..."]}'
    )


def _context(profile: str, recent_titles: Sequence[str]) -> str:
    parts = [instructions(), "\n## Taste profile\n\n" + profile.strip()]
    if recent_titles:
        parts.append(
            "\n## Already in the collection (for spotting duplicates)\n\n"
            + "\n".join(f"- {t}" for t in recent_titles[:80])
        )
    return "\n".join(parts)


# ---------------------------------------------------------------- judges


class BaseJudge(ABC):
    name = "base"

    def __init__(self, settings: IgDigestSettings) -> None:
        self.settings = settings

    @abstractmethod
    def judge(
        self,
        reels: Sequence[PendingReel],
        profile: str,
        recent_titles: Sequence[str] = (),
    ) -> JudgeOutput:
        """Judge *reels*. Reels missing from the output stay pending."""

    @abstractmethod
    def learn(self, profile: str, ratings: Sequence[Dict[str, Any]]) -> List[str]:
        """Return the new "Learned from ratings" points."""

    def translate(self, reels: Sequence[Dict[str, Any]]) -> Dict[str, str]:
        """Return reel id -> Hong Kong Chinese takeaway for stored *reels*."""
        return {}

    def _collect(
        self, reels: Sequence[PendingReel], items, skipped, log=""
    ) -> JudgeOutput:
        by_id = {r.id: r for r in reels}
        out = JudgeOutput(log=log)
        for e in items:
            reel = by_id.get(str(e.get("id")))
            if reel is not None:
                out.items.append(finalise(e, reel, self.settings.thumbs_dir))
        out.skipped = [s for s in skipped if str(s.get("id")) in by_id]
        return out


Runner = Callable[[List[str], Path, int], subprocess.CompletedProcess]


def _default_runner(
    cmd: List[str], cwd: Path, timeout: int
) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        stdin=subprocess.DEVNULL,
    )


class CliJudge(BaseJudge):
    """Headless command-line model, called once per batch of reels."""

    name = "cli"

    def __init__(
        self, settings: IgDigestSettings, runner: Runner | None = None
    ) -> None:
        super().__init__(settings)
        self._runner = runner or _default_runner

    def command(self) -> str:
        cmd = self.settings.judge_command
        found = shutil.which(cmd)
        if found:
            return found
        local = Path.home() / ".local" / "bin" / f"{cmd}.exe"
        return str(local) if local.exists() else cmd

    def _run(self, prompt_text: str, workdir: Path, name: str) -> str:
        workdir.mkdir(parents=True, exist_ok=True)
        prompt_file = workdir / name
        prompt_file.write_text(prompt_text, encoding="utf-8")
        short = (
            f"Read the file {prompt_file} and follow it exactly. "
            "Reply with the JSON only."
        )
        values = {
            "prompt": short,
            "prompt_file": str(prompt_file),
            "model": self.settings.judge_model,
            "workdir": str(workdir),
        }
        args = [a.format(**values) for a in self.settings.judge_args]
        try:
            r = self._runner(
                [self.command(), *args], workdir, self.settings.judge_timeout
            )
        finally:
            prompt_file.unlink(missing_ok=True)
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "").strip()[-500:]
            raise RuntimeError(f"judge command failed ({r.returncode}): {tail}")
        return r.stdout or ""

    def judge(self, reels, profile, recent_titles=()):
        if not reels:
            return JudgeOutput()
        prompt = "\n\n".join(
            [
                _context(profile, recent_titles),
                "## Reels to judge\n\n"
                + FRAME_HINT
                + " Open them with your file reading tool; they are image files.",
                *[r.brief(frame_paths=True) for r in reels],
                'Reply with JSON only: {"items": [ one object per reel, '
                "in the format above ]}",
            ]
        )
        text = self._run(prompt, self.settings.pending_dir, "judge_prompt.md")
        items, skipped = split_entries(parse_json_payload(text))
        return self._collect(reels, items, skipped, log=text[-2000:])

    def learn(self, profile, ratings):
        if not ratings:
            return []
        text = self._run(
            _learn_prompt(profile, ratings),
            self.settings.pending_dir,
            "learn_prompt.md",
        )
        return parse_learned(text)

    def translate(self, reels):
        if not reels:
            return {}
        text = self._run(
            _translate_prompt(reels),
            self.settings.pending_dir,
            "translate_prompt.md",
        )
        return parse_translations(text)


class LocalJudge(BaseJudge):
    """Vision model on a Jarvis engine; one call per reel."""

    name = "local"

    def __init__(self, settings: IgDigestSettings, engine: Any = None) -> None:
        super().__init__(settings)
        self._engine = engine

    def engine(self) -> Any:
        if self._engine is None:
            from openjarvis.core.config import load_config
            from openjarvis.engine import get_engine

            resolved = get_engine(
                load_config(),
                self.settings.local_engine or None,
                self.settings.local_model,
            )
            if resolved is None:
                raise RuntimeError(
                    f"engine {self.settings.local_engine!r} with model "
                    f"{self.settings.local_model!r} is not available; is it running?"
                )
            self._engine = resolved[1]
        return self._engine

    def _ask(self, system: str, user: str, images: Optional[List[str]] = None) -> str:
        from openjarvis.core.types import Message, Role

        result = self.engine().generate(
            [
                Message(role=Role.SYSTEM, content=system),
                Message(role=Role.USER, content=user, images=images or None),
            ],
            model=self.settings.local_model,
            temperature=self.settings.local_temperature,
            max_tokens=2000,
        )
        return (
            str(result.get("content") or "")
            if isinstance(result, dict)
            else str(result)
        )

    def _images(self, reel: PendingReel) -> List[str]:
        paths = list(reel.frames[: max(0, self.settings.local_max_images)])
        if not paths:
            thumb = self.settings.thumbs_dir / f"{reel.id}.jpg"
            if thumb.exists():
                paths = [thumb]
        return [base64.b64encode(p.read_bytes()).decode("ascii") for p in paths]

    def judge(self, reels, profile, recent_titles=()):
        system = _context(profile, recent_titles)
        items: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        log = []
        for reel in reels:
            images = self._images(reel)
            note = (
                f"{len(images)} contact sheet image(s) are attached. {FRAME_HINT}"
                if images
                else "No images are attached."
            )
            user = (
                reel.brief(frame_paths=False)
                + f"\n\n{note}\n\nReply with one JSON object for reel {reel.id} only."
            )
            try:
                got, skip = split_entries(
                    parse_json_payload(self._ask(system, user, images))
                )
            except Exception as exc:
                log.append(f"{reel.id}: {exc}")
                continue
            for e in got:
                e["id"] = reel.id
            items.extend(got[:1])
            skipped.extend(
                {"id": reel.id, "reason": s.get("reason", "")} for s in skip[:1]
            )
        return self._collect(reels, items, skipped, log="\n".join(log))

    def learn(self, profile, ratings):
        if not ratings:
            return []
        return parse_learned(
            self._ask(
                "You update taste profiles. Reply with JSON only.",
                _learn_prompt(profile, ratings),
            )
        )

    def translate(self, reels):
        if not reels:
            return {}
        return parse_translations(
            self._ask(
                "You translate English into Hong Kong Chinese. Reply with JSON only.",
                _translate_prompt(reels),
            )
        )


def make_judge(settings: IgDigestSettings, **kwargs: Any) -> BaseJudge:
    kind = (settings.judge or "cli").strip().lower()
    if kind == "cli":
        return CliJudge(settings, runner=kwargs.get("runner"))
    if kind == "local":
        return LocalJudge(settings, engine=kwargs.get("engine"))
    raise ValueError(f"unknown judge {settings.judge!r}; use 'cli' or 'local'")


__all__ = [
    "BaseJudge",
    "CliJudge",
    "JudgeOutput",
    "LocalJudge",
    "PendingReel",
    "finalise",
    "instructions",
    "load_pending",
    "make_judge",
    "parse_json_payload",
    "parse_learned",
    "parse_translations",
    "split_entries",
]
