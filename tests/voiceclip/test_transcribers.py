"""Audio decoding and the SenseVoice language logic.

sherpa-onnx is replaced by a fake recogniser, so these run without the model.
The real-model smoke test runs only when the model and a recording are
available (VOICECLIP_TEST_CLIP points at a Cantonese webm clip).
"""

from __future__ import annotations

import io
import os
import sys
import types
import wave
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("av")

from openjarvis.voiceclip import transcribers  # noqa: E402
from openjarvis.voiceclip.transcribers import (  # noqa: E402
    SAMPLE_RATE,
    SenseVoiceTranscriber,
    decode_audio,
)


def wav(samples) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.asarray(samples) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def test_quiet_audio_is_brought_up():
    tone = 0.004 * np.sin(np.arange(16000) / 5)  # raw phone mic level
    pcm = decode_audio(wav(tone))
    assert 0.4 < np.abs(pcm).max() < 0.6


def test_normal_audio_is_untouched():
    tone = 0.8 * np.sin(np.arange(16000) / 5)
    assert abs(np.abs(decode_audio(wav(tone))).max() - 0.8) < 0.01


def test_silence_is_not_amplified_into_noise():
    hiss = np.full(16000, 1 / 32767)  # one bit of noise
    assert np.abs(decode_audio(wav(hiss))).max() < 0.02


def test_resampled_to_16k_mono():
    pcm = decode_audio(wav(0.5 * np.sin(np.arange(8000) / 5)))
    assert pcm.dtype == np.float32 and pcm.ndim == 1 and len(pcm) == 8000


def test_garbage_raises():
    with pytest.raises(Exception):
        decode_audio(b"not audio at all" * 50)


# ---- SenseVoice logic with a fake sherpa-onnx ----


class _Result:
    def __init__(self, text, lang):
        self.text, self.lang = text, lang


class _Stream:
    result = None

    def accept_waveform(self, rate, pcm):
        assert rate == SAMPLE_RATE


class _Recogniser:
    """Auto mode says Mandarin in Simplified; forced modes echo their language."""

    made: list[str] = []

    def __init__(self, language):
        self.language = language

    @classmethod
    def from_sense_voice(cls, model, tokens, num_threads, language, use_itn):
        assert model.endswith("model.int8.onnx") and tokens.endswith("tokens.txt")
        cls.made.append(language)
        return cls(language)

    def create_stream(self):
        return _Stream()

    def decode_stream(self, stream):
        if self.language == "auto":
            stream.result = _Result("我系学生 ", "<|zh|>")
        elif self.language == "en":
            stream.result = _Result("hello there", "<|en|>")
        else:
            stream.result = _Result("我系学生", f"<|{self.language}|>")


@pytest.fixture
def fake_sherpa(monkeypatch):
    mod = types.ModuleType("sherpa_onnx")
    mod.OfflineRecognizer = _Recogniser
    _Recogniser.made = []
    monkeypatch.setitem(sys.modules, "sherpa_onnx", mod)
    return _Recogniser


@pytest.fixture
def one_second(monkeypatch):
    monkeypatch.setattr(transcribers, "decode_audio", lambda data: np.zeros(16000))


def make(tmp_path, **kw) -> SenseVoiceTranscriber:
    t = SenseVoiceTranscriber(tmp_path, preload=(), **kw)
    t.s2hk = lambda s: s.replace("学", "學")  # no opencc needed
    return t


def test_auto_detected_mandarin_is_decoded_again_as_cantonese(
    tmp_path, fake_sherpa, one_second
):
    text, lang = make(tmp_path).transcribe(b"x", "auto")
    assert (text, lang) == ("我系學生", "yue")
    assert fake_sherpa.made == ["auto", "yue"]


def test_force_yue_can_be_switched_off(tmp_path, fake_sherpa, one_second):
    assert make(tmp_path, force_yue=False).transcribe(b"x", "auto") == (
        "我系學生",
        "zh",
    )


def test_language_key_forces_the_language(tmp_path, fake_sherpa, one_second):
    t = make(tmp_path)
    assert t.transcribe(b"x", "en") == ("hello there", "en")
    assert t.transcribe(b"x", "ja")[1] == "ja"
    assert fake_sherpa.made == ["auto", "en", "ja"]  # each recogniser made once
    t.transcribe(b"x", "en")
    assert fake_sherpa.made.count("en") == 1


def test_short_clip_is_empty(tmp_path, fake_sherpa, monkeypatch):
    monkeypatch.setattr(transcribers, "decode_audio", lambda data: np.zeros(3200))
    assert make(tmp_path).transcribe(b"x", "yue") == ("", "")


def test_name_is_kept(tmp_path, fake_sherpa):
    assert make(tmp_path, name="sensevoice-x").name == "sensevoice-x"


# ---- the real model ----


def _real_model() -> Path | None:
    from openjarvis.voiceclip.config import (
        FINETUNED_MODEL,
        ORIGINAL_MODEL,
        has_model,
        models_root,
    )

    env = os.environ.get("VOICECLIP_TEST_MODEL_DIR")
    candidates = [Path(env)] if env else []
    # the test home is isolated, so also look in the real Jarvis home
    for root in (models_root(), Path.home() / ".openjarvis" / "models"):
        candidates += [root / FINETUNED_MODEL, root / ORIGINAL_MODEL]
    return next((c for c in candidates if has_model(c)), None)


@pytest.mark.slow
def test_real_model_smoke():
    pytest.importorskip("sherpa_onnx")
    clip = os.environ.get("VOICECLIP_TEST_CLIP")
    model = _real_model()
    if not clip or not Path(clip).is_file() or model is None:
        pytest.skip("set VOICECLIP_TEST_CLIP (and copy the model) to run")
    t = SenseVoiceTranscriber(model, preload=())
    data = Path(clip).read_bytes()
    for language in ("auto",) + SenseVoiceTranscriber.LANGS:
        text, lang = t.transcribe(data, language)
        assert text
        if language != "auto":
            assert lang == language
    # half-written webm (live preview) may fail but must not break the model
    try:
        t.transcribe(data[: len(data) // 2], "yue")
    except Exception:
        pass
    assert t.transcribe(data, "yue")[0]
