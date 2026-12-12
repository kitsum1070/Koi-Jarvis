"""Voice Clip: phone-to-PC dictation for Windows.

An Android phone opens an HTTPS page served by this PC, records speech (or
uses Chrome's Web Speech API), and the PC transcribes it locally, cleans the
text and puts it into the clipboard, optionally pressing Ctrl+V into the
focused window. The page also has a remote key pad and an "Ask Jarvis" mode
that sends the recognised text to an AI on the PC instead: a Jarvis model or
a Claude Code session in a chosen folder, with its steps and permission
requests shown on the phone.

Modules:
    config        settings from ``[voiceclip]`` in config.toml, data and model paths
    security      access token, private CA and server certificate, folder ACL
    cleanup       filler removal, word fixes, vocabulary snapping, punctuation
    transcribers  audio decoding, SenseVoice (sherpa-onnx) and faster-whisper
    win32         clipboard and SendInput through ctypes (Windows only)
    jarvis_proxy  forwards "Ask Jarvis" questions to the Jarvis API server
    chat          ask mode conversations: the chosen AI, events, approvals
    claude_session  one Claude Code session run by the Agent SDK runner
    server        HTTP request handler and the ``jarvis voiceclip`` entry point

Nothing here imports Win32 or the speech models at import time, so the package
can be imported (and tested) on any platform.
"""

from __future__ import annotations

__all__ = ["PAGE_DIR"]

from pathlib import Path

#: Folder with the phone page (index.html) and its static assets.
PAGE_DIR = Path(__file__).resolve().parent / "web"
