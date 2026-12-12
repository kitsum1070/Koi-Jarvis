"""Voice Clip settings, data folder and model selection.

Settings come from the ``[voiceclip]`` table of the Jarvis ``config.toml``
(the core config loader ignores tables it does not know), and command-line
options override them. Example::

    [voiceclip]
    port = 8443
    bind = "192.168.1.23"     # or public = true to listen on every interface
    engine = "sensevoice"     # "sensevoice", "whisper" or "google-only"
    model_dir = ""            # empty: ~/.openjarvis/models/<default model>
    claude_folders = ["D:\\\\projects"]   # where the phone may start Claude Code

Runtime state (token, CA, certificates, log, clips, user dictionaries) lives
in ``<Jarvis home>/voiceclip`` and models in ``<Jarvis home>/models``.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from openjarvis.core.paths import get_config_path, get_data_dir

logger = logging.getLogger(__name__)

#: SenseVoice-Small fine-tuned on Hong Kong Cantonese with English mixed in.
FINETUNED_MODEL = "sensevoice-yue-en-ft-2026-10-16"
#: The original SenseVoice-Small release from sherpa-onnx.
ORIGINAL_MODEL = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
ORIGINAL_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{ORIGINAL_MODEL}.tar.bz2"
)
MODEL_FILE = "model.int8.onnx"

ENGINES = ("sensevoice", "whisper", "google-only")
LANGUAGES = ("auto", "yue", "en", "zh", "ja", "ko")


@dataclass
class VoiceClipConfig:
    """Everything ``jarvis voiceclip`` can be told, with the old defaults."""

    port: int = 8443
    bind: str = "0.0.0.0"
    public: bool = False  # allow bind 0.0.0.0 (home network only)
    engine: str = "sensevoice"
    whisper_model: str = "small"
    language: str = "auto"  # used when the page does not send a language
    force_yue: bool = True
    original_model: bool = False
    paste: bool = True
    log: bool = False
    save_audio: bool = False
    debug: bool = False
    model_dir: str = ""
    data_dir: str = ""
    ask_jarvis: bool = True
    jarvis_url: str = ""  # empty: http://127.0.0.1:<[server] port>
    jarvis_timeout: float = 120.0
    # Claude Code from the phone's ask mode, started only in these folders and
    # the folders directly inside them (empty: your home folder)
    claude_code: bool = True
    claude_folders: list[str] = field(default_factory=list)
    legacy_dir: str = ""
    # filled from [server] and [server.auth]; not read from [voiceclip]
    jarvis_api_key: str = field(default="", repr=False)


_FIELDS = {f.name for f in dataclasses.fields(VoiceClipConfig)} - {"jarvis_api_key"}


def _read_toml(path: Path) -> dict[str, Any]:
    if sys.version_info >= (3, 11):
        import tomllib
    else:  # pragma: no cover - Python 3.10
        import tomli as tomllib
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("Could not read %s: %s", path, exc)
        return {}


def config_file() -> Path:
    """The Jarvis config.toml, honouring ``OPENJARVIS_CONFIG``."""
    env = os.environ.get("OPENJARVIS_CONFIG")
    return Path(env).expanduser() if env else get_config_path()


def load_config(
    overrides: Mapping[str, Any] | None = None,
    *,
    path: Path | None = None,
) -> VoiceClipConfig:
    """Build the settings from config.toml, then apply non-None ``overrides``."""
    raw = _read_toml(path or config_file())
    section = raw.get("voiceclip", {}) or {}
    cfg = VoiceClipConfig()
    for key, value in section.items():
        if key in _FIELDS:
            setattr(cfg, key, value)
        else:
            logger.warning("Unknown [voiceclip] setting ignored: %s", key)
    for key, value in (overrides or {}).items():
        if value is not None:
            setattr(cfg, key, value)

    server = raw.get("server", {}) or {}
    if not cfg.jarvis_url:
        host = str(server.get("host", "127.0.0.1") or "127.0.0.1")
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        cfg.jarvis_url = f"http://{host}:{int(server.get('port', 8000) or 8000)}"
    cfg.jarvis_api_key = os.environ.get("OPENJARVIS_API_KEY", "") or str(
        (server.get("auth", {}) or {}).get("api_key", "") or ""
    )
    if isinstance(cfg.claude_folders, str):
        cfg.claude_folders = [cfg.claude_folders]
    if not isinstance(cfg.claude_folders, list) or not all(
        isinstance(f, str) for f in cfg.claude_folders
    ):
        raise ValueError("claude_folders must be a list of folder paths")
    if cfg.engine not in ENGINES:
        raise ValueError(f"engine must be one of {', '.join(ENGINES)}")
    if cfg.language not in LANGUAGES:
        raise ValueError(f"language must be one of {', '.join(LANGUAGES)}")
    return cfg


# ---- folders ----


def data_dir(cfg: VoiceClipConfig | None = None) -> Path:
    if cfg is not None and cfg.data_dir:
        return Path(cfg.data_dir).expanduser()
    return get_data_dir() / "voiceclip"


def models_root() -> Path:
    return get_data_dir() / "models"


@dataclass(frozen=True)
class DataPaths:
    """Files Voice Clip writes. None of them may ever be served to the phone."""

    root: Path

    @property
    def token(self) -> Path:
        return self.root / "token.txt"

    @property
    def ca_key(self) -> Path:
        return self.root / "ca.key"

    @property
    def ca_crt(self) -> Path:
        return self.root / "ca.crt"

    @property
    def cert(self) -> Path:
        return self.root / "cert.pem"

    @property
    def key(self) -> Path:
        return self.root / "key.pem"

    @property
    def sans(self) -> Path:
        return self.root / "cert.sans"

    @property
    def log(self) -> Path:
        return self.root / "log.txt"

    @property
    def clips(self) -> Path:
        return self.root / "clips"

    @property
    def replacements(self) -> Path:
        return self.root / "replacements.txt"

    @property
    def vocab(self) -> Path:
        return self.root / "vocab.txt"


# ---- model selection ----


def has_model(folder: Path) -> bool:
    return (folder / MODEL_FILE).is_file() and (folder / "tokens.txt").is_file()


def default_model_dir() -> Path:
    """The fine-tuned model when present, else the original (the old rule)."""
    root = models_root()
    finetuned = root / FINETUNED_MODEL
    return finetuned if has_model(finetuned) else root / ORIGINAL_MODEL


def resolve_model_dir(cfg: VoiceClipConfig) -> tuple[Path, str]:
    """Return the SenseVoice folder to load and the name shown on the phone.

    The default selection keeps the plain name ``sensevoice``; anything else
    is ``sensevoice-<folder name>``, as before.
    """
    default = default_model_dir()
    if cfg.model_dir:
        folder = Path(cfg.model_dir).expanduser()
    elif cfg.original_model:
        folder = models_root() / ORIGINAL_MODEL
    else:
        folder = default
    same = os.path.normcase(str(folder.resolve())) == os.path.normcase(
        str(default.resolve())
    )
    return folder, "sensevoice" if same else "sensevoice-" + folder.name


def _legacy_models(cfg: VoiceClipConfig) -> Path | None:
    candidate = cfg.legacy_dir or os.environ.get("OPENJARVIS_VOICECLIP_LEGACY_DIR", "")
    if not candidate:
        return None
    folder = Path(candidate) / "src" / "models"
    return folder if folder.is_dir() else None


def copy_command(model_name: str, cfg: VoiceClipConfig) -> str:
    """PowerShell 5.1 commands that copy one model folder into place."""
    dest = models_root()
    legacy = _legacy_models(cfg)
    source = (
        str(legacy / model_name)
        if legacy is not None
        else rf"<old Voice Clip folder>\src\models\{model_name}"
    )
    return (
        f'New-Item -ItemType Directory -Force -Path "{dest}" | Out-Null\n'
        f'Copy-Item -Recurse -Path "{source}" -Destination "{dest}"'
    )


def model_help(cfg: VoiceClipConfig, folder: Path) -> str | None:
    """A message for the console when the chosen model is missing, else None.

    Also returns a note when only the original model is present, because the
    fine-tuned one is clearly better on mixed Cantonese and English.
    """
    root = models_root()
    if not has_model(folder):
        lines = [
            f"SenseVoice model not found in {folder}",
            "",
            "Copy your fine-tuned model from the old Voice Clip folder",
            "(PowerShell):",
            "",
            copy_command(FINETUNED_MODEL, cfg),
            "",
            f"Or download the original model from {ORIGINAL_MODEL_URL}",
            f"and extract it so that {root / ORIGINAL_MODEL / MODEL_FILE} exists.",
            "Another folder can be set with --model-dir or [voiceclip] model_dir.",
        ]
        return "\n".join(lines)
    if (
        not cfg.model_dir
        and not cfg.original_model
        and folder.name == ORIGINAL_MODEL
        and not has_model(root / FINETUNED_MODEL)
    ):
        return (
            "Using the original SenseVoice. To use your fine-tuned model, copy it"
            " with (PowerShell):\n\n" + copy_command(FINETUNED_MODEL, cfg)
        )
    return None
