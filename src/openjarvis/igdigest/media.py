"""Download a reel and prepare it for judging.

yt-dlp fetches the video, caption and thumbnail; ffmpeg makes a small
thumbnail for the collection and contact sheets (one frame every 3 seconds,
18 frames per sheet) for the judge; faster-whisper transcribes the speech.
A photo post has no video, so its picture (which yt-dlp saves as the
thumbnail) becomes the single frame the judge sees.
Videos, audio and full-size images are deleted straight away: only the
thumbnail, the transcript and the contact sheets are kept until judging.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from openjarvis.igdigest.collector import reel_url
from openjarvis.igdigest.settings import IgDigestSettings

VIDEO_EXT = (".mp4", ".webm", ".mkv", ".mov")
IMAGE_EXT = (".jpg", ".jpeg", ".webp", ".png")

# With --ignore-no-formats-error, yt-dlp still writes the info JSON and the
# picture of a photo post (or of each photo in a carousel), then exits with
# this error for every item that has no video.
NO_VIDEO_ERROR = "no video formats found"


def run(cmd: list, timeout: int = 600) -> subprocess.CompletedProcess:
    env = {**os.environ, "KMP_DUPLICATE_LIB_OK": "TRUE", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [str(c) for c in cmd],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


def ytdlp_command(settings: IgDigestSettings) -> list:
    """Resolve how to run yt-dlp: configured path, PATH, or the Python module."""
    if settings.ytdlp_path:
        return [settings._path(settings.ytdlp_path)]
    found = shutil.which("yt-dlp")
    if found:
        return [found]
    conda = Path.home() / "anaconda3" / "Scripts" / "yt-dlp.exe"
    if conda.exists():
        return [conda]
    return [sys.executable, "-m", "yt_dlp"]


def format_transcript(segments) -> str:
    """``[mm:ss] text`` lines from speech segments."""
    lines = []
    for seg in segments:
        text = (getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        start = int(getattr(seg, "start", 0) or 0)
        lines.append(f"[{start // 60:02d}:{start % 60:02d}] {text}")
    return "\n".join(lines)


class Transcriber:
    """Lazy wrapper around Jarvis's faster-whisper speech backend."""

    def __init__(self, settings: IgDigestSettings) -> None:
        self._settings = settings
        self._backend = None

    def __call__(self, media: Path) -> str:
        if self._backend is None:
            from openjarvis.speech.faster_whisper import FasterWhisperBackend

            self._backend = FasterWhisperBackend(
                model_size=self._settings.whisper_model,
                device=self._settings.whisper_device,
                compute_type=self._settings.whisper_compute_type,
            )
        result = self._backend.transcribe(
            media.read_bytes(), format=media.suffix.lstrip(".") or "mp4"
        )
        return format_transcript(result.segments) or result.text


def _upload_date(value: Optional[str], fallback: Optional[str]) -> Optional[str]:
    if value and len(value) == 8 and value.isdigit():
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return fallback


def _only_missing_video(r: subprocess.CompletedProcess) -> bool:
    """True when every yt-dlp error is about a photo having no video."""
    errors = [
        line for line in (r.stderr or "").splitlines() if line.startswith("ERROR:")
    ]
    return bool(errors) and all(NO_VIDEO_ERROR in e.lower() for e in errors)


def prepare(
    item: Dict[str, Any],
    settings: IgDigestSettings,
    transcribe: Callable[[Path], str],
) -> Optional[str]:
    """Download, transcribe and make frames for one reel.

    Writes ``pending/<id>/meta.json``, ``transcript.txt`` and ``frames_NN.jpg``
    and ``thumbs/<id>.jpg``. Returns an error reason, or None on success.
    """
    rid = item["id"]
    url = reel_url(rid, item.get("video", True))
    d = settings.pending_dir / rid
    tmp = d / "media"
    tmp.mkdir(parents=True, exist_ok=True)
    ffmpeg = settings.ffmpeg_path or "ffmpeg"
    try:
        r = run(
            [
                *ytdlp_command(settings),
                "--no-progress",
                "--no-warnings",
                "--ignore-no-formats-error",
                "--write-info-json",
                "--write-thumbnail",
                "-o",
                tmp / "%(id)s.%(ext)s",
                url,
            ],
            timeout=300,
        )
        info_file = next(tmp.glob("*.info.json"), None)
        media = sorted(p for p in tmp.iterdir() if p.suffix.lower() in VIDEO_EXT)
        pics = sorted(p for p in tmp.iterdir() if p.suffix.lower() in IMAGE_EXT)
        downloaded = r.returncode == 0 or (bool(pics) and _only_missing_video(r))
        if not downloaded or not info_file:
            shutil.rmtree(d, ignore_errors=True)
            last = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["unknown error"]
            return "download failed: " + last[0][:200]
        info = json.loads(info_file.read_text(encoding="utf-8"))

        meta = {
            "id": rid,
            "url": reel_url(rid, bool(media)),
            "creator": item.get("creator")
            or info.get("channel")
            or info.get("uploader_id")
            or info.get("uploader"),
            "caption": info.get("description") or item.get("caption") or "",
            "posted": _upload_date(info.get("upload_date"), item.get("posted")),
            "duration": round(info["duration"]) if info.get("duration") else None,
            "source": item.get("source"),
            "has_video": bool(media),
            "collected": datetime.now().isoformat(timespec="seconds"),
        }

        if pics:
            settings.thumbs_dir.mkdir(parents=True, exist_ok=True)
            run(
                [
                    ffmpeg,
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    pics[0],
                    "-vf",
                    "scale=240:-2",
                    "-q:v",
                    "6",
                    settings.thumbs_dir / f"{rid}.jpg",
                ]
            )
        if media:
            v = media[0]
            try:
                text = transcribe(v)
            except Exception as exc:  # judge can still use caption and frames
                text = f"[transcription failed] {type(exc).__name__}: {str(exc)[:300]}"
            (d / "transcript.txt").write_text(text, encoding="utf-8")
            run(
                [
                    ffmpeg,
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    v,
                    "-vf",
                    "fps=1/3,scale=270:480,tile=6x3",
                    d / "frames_%02d.jpg",
                ]
            )
        elif pics:
            run(
                [
                    ffmpeg,
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    pics[0],
                    "-vf",
                    "scale=540:-2",
                    d / "frames_01.jpg",
                ]
            )
        (d / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


__all__ = ["Transcriber", "format_transcript", "prepare", "ytdlp_command"]
