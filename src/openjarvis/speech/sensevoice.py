"""SenseVoice speech-to-text backend (local, sherpa-onnx).

Strong on Cantonese, also English, Mandarin, Japanese and Korean, and fast on
CPU. Uses the same model and text clean-up as Voice Clip, so the fine-tuned
Cantonese/English model in ``~/.openjarvis/models/`` works for voice chat too.
Select it with ``[speech] backend = "sensevoice"``; the model folder follows
``[voiceclip] model_dir`` (or the Voice Clip default).
"""

from __future__ import annotations

import importlib.util
import logging
import threading
from pathlib import Path
from typing import List, Optional

from openjarvis.core.registry import SpeechRegistry
from openjarvis.speech._stubs import SpeechBackend, TranscriptionResult

logger = logging.getLogger(__name__)

_LANGS = ("yue", "en", "zh", "ja", "ko")


def sensevoice_language(language: Optional[str]) -> str:
    """Map a Jarvis language setting (``yue``, ``zh-HK``, ``en-GB``) to SenseVoice."""
    code = (language or "").strip().lower().replace("_", "-")
    if not code or code == "auto":
        return "auto"
    if code.startswith("yue") or code in ("zh-hk", "cantonese"):
        return "yue"
    return code[:2] if code[:2] in _LANGS else "auto"


@SpeechRegistry.register("sensevoice")
class SenseVoiceBackend(SpeechBackend):
    """Local speech-to-text with SenseVoice-Small through sherpa-onnx."""

    backend_id = "sensevoice"

    def __init__(
        self,
        model_dir: Optional[str] = None,
        *,
        force_yue: Optional[bool] = None,
        clean: bool = True,
    ) -> None:
        from openjarvis.voiceclip import config as vc_config
        from openjarvis.voiceclip.cleanup import UserDictionary

        cfg = vc_config.load_config()
        if model_dir:
            cfg.model_dir = model_dir
        self._model_dir, self._name = vc_config.resolve_model_dir(cfg)
        self._force_yue = cfg.force_yue if force_yue is None else force_yue
        paths = vc_config.DataPaths(vc_config.data_dir(cfg))
        self._dictionary = UserDictionary(paths.replacements, paths.vocab)
        self._clean = clean
        self._transcriber = None
        self._lock = threading.Lock()
        self._last_error: Optional[str] = None

    @property
    def model_dir(self) -> Path:
        return self._model_dir

    def _ensure(self):
        with self._lock:
            if self._transcriber is None:
                from openjarvis.voiceclip.transcribers import SenseVoiceTranscriber

                self._transcriber = SenseVoiceTranscriber(
                    self._model_dir,
                    force_yue=self._force_yue,
                    name=self._name,
                    preload=(),
                )
            return self._transcriber

    def transcribe(
        self,
        audio: bytes,
        *,
        format: str = "wav",
        language: Optional[str] = None,
    ) -> TranscriptionResult:
        """Transcribe any container PyAV can read (``format`` is not needed)."""
        from openjarvis.voiceclip.cleanup import clean_text
        from openjarvis.voiceclip.transcribers import SAMPLE_RATE, decode_audio

        try:
            transcriber = self._ensure()
            pcm = decode_audio(audio)
            text, lang = transcriber.transcribe_pcm(pcm, sensevoice_language(language))
        except Exception as exc:
            self._last_error = str(exc)
            raise
        if self._clean:
            text = clean_text(text, lang, self._dictionary)
        self._last_error = None
        return TranscriptionResult(
            text=text,
            language=lang or None,
            duration_seconds=len(pcm) / SAMPLE_RATE,
        )

    def health(self) -> bool:
        """Ready when sherpa-onnx and PyAV are installed and the model is present.

        Does not load the model, so checking is cheap.
        """
        from openjarvis.voiceclip.config import has_model

        missing = [
            m for m in ("sherpa_onnx", "av", "numpy") if not importlib.util.find_spec(m)
        ]
        if missing:
            self._last_error = (
                f"{', '.join(missing)} not installed. "
                "Install with: uv pip install sherpa-onnx opencc-python-reimplemented"
            )
            return False
        if not has_model(self._model_dir):
            self._last_error = f"SenseVoice model not found in {self._model_dir}"
            return False
        return True

    def last_error(self) -> Optional[str]:
        return self._last_error

    def supported_formats(self) -> List[str]:
        return ["wav", "mp3", "m4a", "ogg", "flac", "webm"]
