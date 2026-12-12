"""Local speech recognition: audio decoding, SenseVoice and faster-whisper.

Both transcribers take the raw bytes the phone uploads (webm/opus, or any
container PyAV can read) and return ``(text, language)``. Heavy imports
(PyAV, numpy, sherpa-onnx, faster-whisper) happen on first use only.
"""

from __future__ import annotations

import io
import logging
import os
import re
import threading
from pathlib import Path

from openjarvis.voiceclip.cleanup import HAN

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MIN_SECONDS = 0.4
# 4 threads decode a 10 s clip in 0.24 s vs 0.17 s with all 16, and leave the
# rest of the CPU free: with all threads, the live preview (a decode every
# second) made the mouse and PC audio stutter.
DECODE_THREADS = min(4, os.cpu_count() or 4)
_HAS_HAN = re.compile("[" + HAN + "]")


def decode_audio(data: bytes):
    """Decode any container/codec PyAV understands (webm/opus from the phone,
    wav, m4a ...) to mono float32 at 16 kHz. Done here rather than through
    faster-whisper's helper because that helper breaks on newer PyAV."""
    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    chunks = []
    with av.open(io.BytesIO(data), mode="r") as container:
        stream = container.streams.audio[0]
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray())
        for out in resampler.resample(None):  # flush
            chunks.append(out.to_ndarray())
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm = np.concatenate(chunks, axis=1).reshape(-1).astype(np.float32) / 32768.0
    # The phone's raw microphone (no call processing) can peak below 0.01.
    # Bring quiet clips up to a normal level; louder clips are left alone.
    # Gain is capped so pure silence is not blown up into hiss.
    peak = float(np.abs(pcm).max()) if len(pcm) else 0.0
    if 0.0 < peak < 0.3:
        pcm *= min(0.5 / peak, 300.0)
    return pcm


def _hong_kong_converter():
    """OpenCC Simplified to Hong Kong Traditional, or identity when missing."""
    try:
        from opencc import OpenCC

        return OpenCC("s2hk").convert
    except ImportError:
        print(
            "opencc not installed, Chinese output stays Simplified "
            "(pip install opencc-python-reimplemented)"
        )
        return lambda t: t


class SenseVoiceTranscriber:
    """SenseVoice (Alibaba FunAudioLLM) via sherpa-onnx. Trained on Cantonese,
    Mandarin, English, Japanese, Korean; detects the language itself and is
    non-autoregressive, so a few hundred ms per clip on CPU."""

    LANGS = ("yue", "en", "zh", "ja", "ko")

    def __init__(
        self,
        model_dir: str | Path,
        *,
        force_yue: bool = True,
        name: str = "sensevoice",
        preload: tuple[str, ...] = ("yue", "en"),
    ):
        import sherpa_onnx

        model_dir = Path(model_dir)
        self.model_dir = model_dir
        self.name = name
        self.lock = threading.Lock()

        def make(language: str):
            return sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(model_dir / "model.int8.onnx"),
                tokens=str(model_dir / "tokens.txt"),
                num_threads=DECODE_THREADS,
                language=language,
                use_itn=True,
            )

        self._make = make
        self._recs = {"auto": make("auto")}
        # Short or unclear Cantonese is often labelled Mandarin by the language
        # detector and then decoded as Mandarin. When that happens, decode again
        # forced to Cantonese.
        self.force_yue = force_yue
        # SenseVoice writes Chinese in Simplified; convert to Hong Kong Traditional.
        self.s2hk = _hong_kong_converter()
        self._mk_lock = threading.Lock()
        # the language key on the phone mostly uses these; load them now rather
        # than on first use
        if preload:
            threading.Thread(
                target=lambda: [self._rec(lang) for lang in preload], daemon=True
            ).start()

    def _rec(self, language: str):
        with self._mk_lock:
            if language not in self._recs:
                self._recs[language] = self._make(language)
            return self._recs[language]

    def transcribe_pcm(self, pcm, language: str = "auto") -> tuple[str, str]:
        if len(pcm) < MIN_SECONDS * SAMPLE_RATE:
            return "", ""
        with self.lock:
            if language in self.LANGS:
                text, lang = self._decode(self._rec(language), pcm)[0], language
            else:
                text, lang = self._decode(self._rec("auto"), pcm)
                if lang == "zh" and self.force_yue:
                    text, lang = self._decode(self._rec("yue"), pcm)[0], "yue"
        if _HAS_HAN.search(text):  # English clips can still contain Chinese words
            text = self.s2hk(text)
        return text, lang

    def transcribe(self, audio: bytes, language: str = "auto") -> tuple[str, str]:
        """language: 'auto' or one of LANGS (the phone's language key forces it)."""
        return self.transcribe_pcm(decode_audio(audio), language)

    @staticmethod
    def _decode(rec, pcm) -> tuple[str, str]:
        stream = rec.create_stream()
        stream.accept_waveform(SAMPLE_RATE, pcm)
        rec.decode_stream(stream)
        return stream.result.text.strip(), stream.result.lang.strip("<|>")


class WhisperTranscriber:
    """faster-whisper fallback (--engine whisper). Slower and weak on Cantonese."""

    PROMPT = "廣東話、英文夾雜。"

    def __init__(self, model_name: str):
        from faster_whisper import WhisperModel

        self.name = f"whisper-{model_name}"
        self.lock = threading.Lock()
        self.model = WhisperModel(
            model_name,
            device="cpu",
            compute_type="int8",
            cpu_threads=os.cpu_count() or 4,
        )

    def transcribe(self, audio: bytes, language: str = "auto") -> tuple[str, str]:
        pcm = decode_audio(audio)
        if len(pcm) < MIN_SECONDS * SAMPLE_RATE:
            return "", ""
        forced = None
        if language in ("yue", "en", "zh"):
            # only large-v3 knows yue
            forced = language if (language != "yue" or "large" in self.name) else "zh"
        with self.lock:
            segments, info = self.model.transcribe(
                pcm,
                language=forced,
                multilingual=forced is None,
                beam_size=1,
                vad_filter=True,
                initial_prompt=self.PROMPT,
            )
            text = "".join(s.text for s in segments).strip()
        return text, info.language
