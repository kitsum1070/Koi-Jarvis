"""The ``sensevoice`` speech-to-text backend reuses the Voice Clip transcriber."""

from __future__ import annotations

from pathlib import Path

import pytest

from openjarvis.core.config import JarvisConfig
from openjarvis.core.registry import SpeechRegistry
from openjarvis.speech import sensevoice
from openjarvis.speech.sensevoice import SenseVoiceBackend, sensevoice_language
from openjarvis.voiceclip import config as vc


@pytest.fixture(autouse=True)
def _register():
    if not SpeechRegistry.contains("sensevoice"):
        SpeechRegistry.register_value("sensevoice", SenseVoiceBackend)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    return tmp_path.resolve()


def make_model(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "model.int8.onnx").write_bytes(b"onnx")
    (folder / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    return folder


def test_registered():
    assert SpeechRegistry.contains("sensevoice")
    assert SenseVoiceBackend.backend_id == "sensevoice"


def test_not_in_auto_discovery():
    """Opt-in only, so existing voice chat setups are unchanged."""
    from openjarvis.speech._discovery import DISCOVERY_ORDER

    assert "sensevoice" not in DISCOVERY_ORDER


@pytest.mark.parametrize(
    "given, expected",
    [
        (None, "auto"),
        ("", "auto"),
        ("auto", "auto"),
        ("yue", "yue"),
        ("zh-HK", "yue"),
        ("zh_HK", "yue"),
        ("en-GB", "en"),
        ("en", "en"),
        ("zh", "zh"),
        ("ja-JP", "ja"),
        ("fr", "auto"),
    ],
)
def test_language_mapping(given, expected):
    assert sensevoice_language(given) == expected


def test_uses_the_voiceclip_model_folder(home):
    ft = make_model(home / "models" / vc.FINETUNED_MODEL)
    assert SenseVoiceBackend().model_dir == ft


def test_explicit_model_dir(home, tmp_path):
    other = make_model(tmp_path / "other")
    assert SenseVoiceBackend(model_dir=str(other)).model_dir == other


def test_unhealthy_without_model(home):
    backend = SenseVoiceBackend()
    assert backend.health() is False
    assert backend.last_error()


def test_healthy_with_model_and_libraries(home, monkeypatch):
    make_model(home / "models" / vc.ORIGINAL_MODEL)
    monkeypatch.setattr(sensevoice.importlib.util, "find_spec", lambda name: object())
    assert SenseVoiceBackend().health() is True


def test_unhealthy_without_sherpa(home, monkeypatch):
    make_model(home / "models" / vc.ORIGINAL_MODEL)
    monkeypatch.setattr(
        sensevoice.importlib.util,
        "find_spec",
        lambda name: None if name == "sherpa_onnx" else object(),
    )
    backend = SenseVoiceBackend()
    assert backend.health() is False and "sherpa_onnx" in backend.last_error()


def test_discovery_creates_it_when_configured(home, monkeypatch):
    from openjarvis.speech._discovery import get_speech_backend

    make_model(home / "models" / vc.FINETUNED_MODEL)
    monkeypatch.setattr(sensevoice.importlib.util, "find_spec", lambda name: object())
    config = JarvisConfig()
    config.speech.backend = "sensevoice"
    backend = get_speech_backend(config)
    assert isinstance(backend, SenseVoiceBackend)


def test_transcribe_cleans_text_with_the_user_dictionary(home, monkeypatch):
    np = pytest.importorskip("numpy")
    from openjarvis.voiceclip import transcribers

    (home / "voiceclip").mkdir()
    (home / "voiceclip" / "replacements.txt").write_text(
        "批房 => Python\n", encoding="utf-8"
    )

    class FakeTranscriber:
        def transcribe_pcm(self, pcm, language):
            self.language = language
            return "誒我想學批房", "yue"

    fake = FakeTranscriber()
    monkeypatch.setattr(transcribers, "decode_audio", lambda data: np.zeros(32000))
    backend = SenseVoiceBackend()
    backend._transcriber = fake
    result = backend.transcribe(b"audio", format="webm", language="zh-HK")
    assert result.text == "我想學 Python"
    assert result.language == "yue" and result.duration_seconds == 2.0
    assert fake.language == "yue"


def test_transcribe_error_is_remembered(home, monkeypatch):
    from openjarvis.voiceclip import transcribers

    def broken(data):
        raise ValueError("bad audio")

    monkeypatch.setattr(transcribers, "decode_audio", broken)
    backend = SenseVoiceBackend()
    backend._transcriber = object()
    with pytest.raises(ValueError):
        backend.transcribe(b"x")
    assert backend.last_error() == "bad audio"
