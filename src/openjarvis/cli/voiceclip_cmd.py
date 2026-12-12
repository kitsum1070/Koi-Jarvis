"""``jarvis voiceclip``: phone-to-PC dictation server (Windows)."""

from __future__ import annotations

import click


@click.command("voiceclip")
@click.option("--port", type=int, default=None, help="HTTPS port (default 8443).")
@click.option(
    "--bind",
    default=None,
    help="Interface to listen on, e.g. the PC's address on the phone hotspot or "
    "USB tether (default all interfaces, which needs --public).",
)
@click.option(
    "--public",
    is_flag=True,
    default=None,
    help="Allow listening on all interfaces (home network only).",
)
@click.option(
    "--engine",
    type=click.Choice(["sensevoice", "whisper"]),
    default=None,
    help="Local recogniser. sensevoice (default): fast, good Cantonese. "
    "whisper: faster-whisper fallback.",
)
@click.option(
    "--model",
    "whisper_model",
    default=None,
    help="faster-whisper model when --engine whisper (small, medium, large-v3).",
)
@click.option(
    "--model-dir",
    default=None,
    type=click.Path(file_okay=False),
    help="SenseVoice model folder (default ~/.openjarvis/models/<model>).",
)
@click.option(
    "--original-model",
    is_flag=True,
    default=None,
    help="Use the original SenseVoice instead of the fine-tuned one.",
)
@click.option(
    "--language",
    type=click.Choice(["auto", "yue", "en", "zh", "ja", "ko"]),
    default=None,
    help="Language when the page does not send one (default auto).",
)
@click.option(
    "--no-force-yue",
    is_flag=True,
    default=False,
    help="Keep Mandarin output when the detector says Mandarin.",
)
@click.option(
    "--google-only",
    is_flag=True,
    default=False,
    help="No local recogniser; the phone uses Google only.",
)
@click.option("--no-paste", is_flag=True, default=False, help="Never press Ctrl+V.")
@click.option(
    "--log",
    is_flag=True,
    default=None,
    help="Append every recognition (raw and cleaned) to log.txt.",
)
@click.option(
    "--save-audio",
    is_flag=True,
    default=None,
    help="Save every final clip to clips/ for diagnosis.",
)
@click.option(
    "--debug",
    is_flag=True,
    default=None,
    help="Same as --log --save-audio, and print raw and cleaned text per clip.",
)
@click.option(
    "--no-ask",
    is_flag=True,
    default=False,
    help="Switch off the phone's Ask Jarvis mode.",
)
@click.option(
    "--no-claude",
    is_flag=True,
    default=False,
    help="Do not offer Claude Code in the phone's ask mode.",
)
@click.option(
    "--jarvis-url",
    default=None,
    help="Jarvis API server for Ask Jarvis (default from [server] in config.toml).",
)
@click.option(
    "--new-token",
    is_flag=True,
    default=False,
    help="Discard the access token and create a new one.",
)
@click.option(
    "--print-url",
    is_flag=True,
    default=False,
    help="Print the phone address and exit.",
)
def voiceclip(
    port: int | None,
    bind: str | None,
    public: bool | None,
    engine: str | None,
    whisper_model: str | None,
    model_dir: str | None,
    original_model: bool | None,
    language: str | None,
    no_force_yue: bool,
    google_only: bool,
    no_paste: bool,
    log: bool | None,
    save_audio: bool | None,
    debug: bool | None,
    no_ask: bool,
    no_claude: bool,
    jarvis_url: str | None,
    new_token: bool,
    print_url: bool,
) -> None:
    """Speak on your phone, the text lands in the PC clipboard.

    Serves an HTTPS page for an Android phone on the same network. The PC
    recognises speech locally (SenseVoice, fine-tuned for Cantonese and
    English) and pastes it where you are typing. Settings can also go in the
    [voiceclip] table of config.toml.
    """
    from openjarvis.voiceclip import config as vc_config

    overrides = {
        "port": port,
        "bind": bind,
        "public": public or None,
        "engine": "google-only" if google_only else engine,
        "whisper_model": whisper_model,
        "model_dir": model_dir,
        "original_model": original_model or None,
        "language": language,
        "force_yue": False if no_force_yue else None,
        "paste": False if no_paste else None,
        "log": log or None,
        "save_audio": save_audio or None,
        "debug": debug or None,
        "ask_jarvis": False if no_ask else None,
        "claude_code": False if no_claude else None,
        "jarvis_url": jarvis_url,
    }
    try:
        cfg = vc_config.load_config(overrides)
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc

    from openjarvis.voiceclip import server

    if print_url:
        raise SystemExit(server.print_url(cfg))
    raise SystemExit(server.run(cfg, new_token=new_token))
