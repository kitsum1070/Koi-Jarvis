"""Voice Clip settings: config.toml, overrides, folders and model selection."""

from __future__ import annotations

from pathlib import Path

import pytest

from openjarvis.voiceclip import config as vc


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_match_the_old_server(tmp_path):
    cfg = vc.load_config(path=tmp_path / "missing.toml")
    assert (cfg.port, cfg.bind, cfg.public) == (8443, "0.0.0.0", False)
    assert (cfg.engine, cfg.whisper_model, cfg.language) == (
        "sensevoice",
        "small",
        "auto",
    )
    assert cfg.force_yue and cfg.paste and not cfg.original_model
    assert not cfg.log and not cfg.save_audio and cfg.ask_jarvis
    assert cfg.jarvis_url == "http://127.0.0.1:8000"


def test_voiceclip_table_is_read(tmp_path):
    path = write(
        tmp_path,
        '[voiceclip]\nport = 9443\nbind = "192.168.1.23"\nengine = "whisper"\n'
        'model_dir = "D:/models/sv"\nforce_yue = false\n',
    )
    cfg = vc.load_config(path=path)
    assert cfg.port == 9443 and cfg.bind == "192.168.1.23" and cfg.engine == "whisper"
    assert cfg.model_dir == "D:/models/sv" and cfg.force_yue is False


def test_command_line_overrides_win_and_none_is_ignored(tmp_path):
    path = write(tmp_path, "[voiceclip]\nport = 9443\npaste = false\n")
    cfg = vc.load_config({"port": 7443, "paste": None, "bind": None}, path=path)
    assert cfg.port == 7443 and cfg.paste is False and cfg.bind == "0.0.0.0"


def test_unknown_setting_is_ignored_with_a_warning(tmp_path, caplog):
    cfg = vc.load_config(path=write(tmp_path, "[voiceclip]\nprot = 1\n"))
    assert cfg.port == 8443
    assert "prot" in caplog.text


@pytest.mark.parametrize(
    "overrides", [{"engine": "google"}, {"language": "fr"}], ids=["engine", "language"]
)
def test_invalid_values_are_refused(tmp_path, overrides):
    with pytest.raises(ValueError):
        vc.load_config(overrides, path=tmp_path / "missing.toml")


def test_jarvis_url_and_key_come_from_the_server_section(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENJARVIS_API_KEY", raising=False)
    path = write(
        tmp_path,
        '[server]\nhost = "0.0.0.0"\nport = 8123\n\n'
        '[server.auth]\napi_key = "oj_sk_x"\n',
    )
    cfg = vc.load_config(path=path)
    assert cfg.jarvis_url == "http://127.0.0.1:8123"
    assert cfg.jarvis_api_key == "oj_sk_x"
    assert "oj_sk_x" not in repr(cfg)


def test_api_key_environment_variable_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_API_KEY", "oj_sk_env")
    path = write(tmp_path, '[server.auth]\napi_key = "oj_sk_file"\n')
    assert vc.load_config(path=path).jarvis_api_key == "oj_sk_env"


def test_explicit_jarvis_url(tmp_path):
    path = write(tmp_path, '[voiceclip]\njarvis_url = "http://127.0.0.1:9000"\n')
    assert vc.load_config(path=path).jarvis_url == "http://127.0.0.1:9000"


def test_broken_toml_falls_back_to_defaults(tmp_path):
    assert vc.load_config(path=write(tmp_path, "[voiceclip\nport=")).port == 8443


def test_folders_live_under_the_jarvis_home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    assert vc.data_dir() == tmp_path.resolve() / "voiceclip"
    assert vc.models_root() == tmp_path.resolve() / "models"
    custom = vc.VoiceClipConfig(data_dir=str(tmp_path / "elsewhere"))
    assert vc.data_dir(custom) == tmp_path / "elsewhere"
    paths = vc.DataPaths(tmp_path / "voiceclip")
    assert paths.token.name == "token.txt" and paths.ca_key.name == "ca.key"


def make_model(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "model.int8.onnx").write_bytes(b"onnx")
    (folder / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    return folder


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    return tmp_path.resolve()


def test_fine_tuned_model_is_preferred(home):
    make_model(home / "models" / vc.ORIGINAL_MODEL)
    ft = make_model(home / "models" / vc.FINETUNED_MODEL)
    folder, name = vc.resolve_model_dir(vc.VoiceClipConfig())
    assert folder == ft and name == "sensevoice"


def test_original_model_when_fine_tuned_is_missing(home):
    orig = make_model(home / "models" / vc.ORIGINAL_MODEL)
    assert vc.resolve_model_dir(vc.VoiceClipConfig()) == (orig, "sensevoice")


def test_original_model_flag_gets_its_own_name(home):
    make_model(home / "models" / vc.FINETUNED_MODEL)
    orig = make_model(home / "models" / vc.ORIGINAL_MODEL)
    folder, name = vc.resolve_model_dir(vc.VoiceClipConfig(original_model=True))
    assert folder == orig and name == "sensevoice-" + vc.ORIGINAL_MODEL


def test_model_dir_setting(home, tmp_path):
    other = make_model(tmp_path / "mine" / "sv-ft2")
    folder, name = vc.resolve_model_dir(vc.VoiceClipConfig(model_dir=str(other)))
    assert folder == other and name == "sensevoice-sv-ft2"


def test_a_folder_without_tokens_is_not_a_model(tmp_path):
    (tmp_path / "model.int8.onnx").write_bytes(b"x")
    assert not vc.has_model(tmp_path)


def test_missing_model_message_has_the_copy_command(home, tmp_path):
    legacy = tmp_path / "old-voice-clip"
    (legacy / "src" / "models").mkdir(parents=True)
    cfg = vc.VoiceClipConfig(legacy_dir=str(legacy))
    folder, _ = vc.resolve_model_dir(cfg)
    msg = vc.model_help(cfg, folder)
    source = legacy / "src" / "models" / vc.FINETUNED_MODEL
    assert (
        f'Copy-Item -Recurse -Path "{source}" -Destination "{home / "models"}"' in msg
    )
    assert f'New-Item -ItemType Directory -Force -Path "{home / "models"}"' in msg
    assert vc.ORIGINAL_MODEL_URL in msg
    # PowerShell 5.1 syntax only
    assert "&&" not in msg and "||" not in msg


def test_missing_model_message_without_the_old_folder(home, tmp_path, monkeypatch):
    monkeypatch.delenv("OPENJARVIS_VOICECLIP_LEGACY_DIR", raising=False)
    cfg = vc.VoiceClipConfig()
    msg = vc.model_help(cfg, vc.resolve_model_dir(cfg)[0])
    assert "<old Voice Clip folder>" in msg


def test_note_when_only_the_original_model_is_present(home):
    make_model(home / "models" / vc.ORIGINAL_MODEL)
    cfg = vc.VoiceClipConfig()
    msg = vc.model_help(cfg, vc.resolve_model_dir(cfg)[0])
    assert msg and "Copy-Item" in msg and "fine-tuned" in msg


def test_no_message_when_the_fine_tuned_model_is_present(home):
    make_model(home / "models" / vc.FINETUNED_MODEL)
    cfg = vc.VoiceClipConfig()
    assert vc.model_help(cfg, vc.resolve_model_dir(cfg)[0]) is None
