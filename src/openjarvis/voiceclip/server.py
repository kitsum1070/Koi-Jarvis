"""The Voice Clip HTTPS server: phone page, recognition, clipboard, keys, Ask Jarvis.

Endpoints (unchanged from the standalone tool, so an installed phone app keeps
working):

    GET  /, /index.html, /favicon.ico, /static/<file>, /ca.crt   no token
    GET  /config                                                  token
    POST /text, /audio, /key, /undo, /ask                         token
    GET  /chat/options, /chat/events                              token
    POST /chat/send, /chat/answer, /chat/stop, /chat/new,
         /chat/target                                             token

The ``/chat`` endpoints are ask mode with a choice of AI (Jarvis models or
Claude Code, see ``chat.py``); ``/ask`` stays for pages from before them.

The token comes in the ``X-Token`` header, or ``?k=`` on the first visit.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol

from openjarvis.voiceclip import PAGE_DIR
from openjarvis.voiceclip.chat import ChatError, ChatHub, ClaudeLauncher, Target
from openjarvis.voiceclip.cleanup import (
    EMPTY_DICTIONARY,
    UserDictionary,
    clean_text,
    seed_dictionaries,
    short_language,
    strip_punct,
)
from openjarvis.voiceclip.config import (
    DataPaths,
    VoiceClipConfig,
    data_dir,
    has_model,
    model_help,
    resolve_model_dir,
)
from openjarvis.voiceclip.jarvis_proxy import JarvisClient, JarvisError
from openjarvis.voiceclip.security import (
    CertificateError,
    ensure_cert,
    lan_ip,
    load_token,
    prepare_data_dir,
    token_matches,
)
from openjarvis.voiceclip.win32 import key_allowed

STATIC_DIR = PAGE_DIR / "static"
# One plain file name directly inside static/, nothing else: no path to
# normalise, so there is no way to reach token.txt or ca.key.
_STATIC_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
UNAUTHORISED = "unauthorised, reopen the address printed by jarvis voiceclip"


class Transcriber(Protocol):
    name: str

    def transcribe(self, audio: bytes, language: str = "auto") -> tuple[str, str]: ...


@dataclass
class VoiceClipApp:
    """Server state shared by all request threads."""

    token: str
    transcriber: Transcriber | None = None
    paste_allowed: bool = True
    dictionary: UserDictionary = EMPTY_DICTIONARY
    jarvis: JarvisClient | None = None
    chat: ChatHub | None = None
    ca_crt: Path | None = None
    log_path: Path | None = None
    clips_dir: Path | None = None
    default_language: str = "auto"
    debug: bool = False
    # clipboard and keyboard; tests pass a fake with the same four functions
    pc: Any = None
    # The text most recently typed into the PC by Ctrl+V, for the phone's undo
    # button. Cleared when the caret may have moved (any key from the phone) or
    # after a clipboard-only delivery, so Backspace never deletes anything but
    # that text.
    last_paste: str | None = None
    paste_lock: threading.Lock = field(default_factory=threading.Lock)
    log_lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if self.pc is None:
            from openjarvis.voiceclip import win32

            self.pc = win32

    def log_line(self, *parts: object) -> None:
        if not self.log_path:
            return
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with self.log_lock, open(self.log_path, "a", encoding="utf-8") as f:
            f.write(stamp + "  " + "  ".join(str(p) for p in parts) + "\n")


class Handler(BaseHTTPRequestHandler):
    timeout = 15  # seconds of silence before an idle connection is dropped
    MAX_BODY = 25 * 1024 * 1024  # a minute of opus audio is well under 1 MB
    server_version = "VoiceClip"
    sys_version = ""
    STATIC_TYPES = {
        ".png": "image/png",
        ".svg": "image/svg+xml",
        ".ico": "image/x-icon",
        ".json": "application/manifest+json",
        ".webmanifest": "application/manifest+json",
    }

    @property
    def app(self) -> VoiceClipApp:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # quieter console
        pass

    # ---- responses ----

    def _send(self, code: int, body: bytes, ctype: str = "text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(
            code,
            json.dumps(obj, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))

    def _content_length(self) -> int:
        try:
            return int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            return -1

    def _static(self, name: str) -> None:
        """Public files: manifest, icons, favicon."""
        if not _STATIC_NAME.fullmatch(name):
            self._send(404, b"not found")
            return
        full = STATIC_DIR / name
        if not full.is_file():
            self._send(404, b"not found")
            return
        ctype = self.STATIC_TYPES.get(full.suffix.lower(), "application/octet-stream")
        self._send(200, full.read_bytes(), ctype)

    # ---- request parsing ----

    def _query(self) -> str:
        return self.path.split("?", 1)[1] if "?" in self.path else ""

    def _query_param(self, name: str) -> str:
        for part in self._query().split("&"):
            if part.startswith(name + "="):
                return part[len(name) + 1 :]
        return ""

    def _authorised(self) -> bool:
        given = self.headers.get("X-Token") or self._query_param("k")
        return token_matches(given, self.app.token)

    def _wants_paste(self) -> bool:
        return self.app.paste_allowed and "paste=1" in self._query()

    def _finish(self, text: str) -> str:
        """Last step after clean_text: honour the page's punctuation setting."""
        return strip_punct(text) if "punct=0" in self._query() else text

    def _payload(self) -> dict | None:
        try:
            payload = json.loads(self._body().decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            payload = None
        if not isinstance(payload, dict):
            self._json(400, {"error": "bad json"})
            return None
        return payload

    # ---- routing ----

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(
                200, (PAGE_DIR / "index.html").read_bytes(), "text/html; charset=utf-8"
            )
        elif path == "/favicon.ico":
            self._static("favicon.ico")
        elif path.startswith("/static/"):
            self._static(path[len("/static/") :])
        elif path == "/ca.crt":  # the phone installs this once as a CA certificate
            ca = self.app.ca_crt
            if ca is None or not ca.is_file():
                self._send(404, b"not found")
            else:
                self._send(200, ca.read_bytes(), "application/x-x509-ca-cert")
        elif not self._authorised():
            self._json(403, {"error": UNAUTHORISED})
        elif path == "/config":
            t = self.app.transcriber
            self._json(
                200,
                {
                    "whisper": t is not None,
                    "model": t.name if t else None,
                    "paste": self.app.paste_allowed,
                    "ask": self.app.jarvis is not None or self.app.chat is not None,
                    "chat": self.app.chat is not None,
                },
            )
        elif path == "/chat/options":
            if self._chat() is not None:
                self._json(200, self.app.chat.options())
        elif path == "/chat/events":
            if self._chat() is not None:
                self._get_events()
        else:
            self._send(404, b"not found")

    def do_POST(self):
        path = self.path.split("?")[0]
        length = self._content_length()
        if length > self.MAX_BODY:
            self._json(413, {"error": "request too large"})
            return
        if length < 0:
            self._json(400, {"error": "bad Content-Length"})
            return
        if not self._authorised():
            self._json(403, {"error": UNAUTHORISED})
            return
        route = {
            "/text": self._post_text,
            "/audio": self._post_audio,
            "/key": self._post_key,
            "/undo": self._post_undo,
            "/ask": self._post_ask,
            "/chat/send": self._post_chat_send,
            "/chat/answer": self._post_chat_answer,
            "/chat/stop": self._post_chat_stop,
            "/chat/new": self._post_chat_new,
            "/chat/target": self._post_chat_target,
        }.get(path)
        if route is None:
            self._send(404, b"not found")
        else:
            route()

    # ---- delivery to the PC ----

    def _deliver(self, text: str, extra: dict) -> None:
        app = self.app
        if not text:
            self._json(200, {"text": "", **extra})
            return
        try:
            app.pc.set_clipboard(text)
        except OSError as e:
            self._json(500, {"error": str(e)})
            return
        pasted = False
        if self._wants_paste():
            time.sleep(0.05)
            try:
                app.pc.press_ctrl_v()
                pasted = True
            except OSError as e:
                extra = {**extra, "warning": f"paste failed: {e}"}
        with app.paste_lock:
            app.last_paste = text if pasted else None
        self._json(200, {"text": text, "pasted": pasted, **extra})
        print(f"[{'paste' if pasted else 'clip'}] {text}", flush=True)

    def _post_text(self):
        payload = self._payload()
        if payload is None:
            return
        text = str(payload.get("text", "")).strip()
        lang = str(payload.get("language", ""))
        if "clean=1" in self._query():
            # text from the phone's Google recogniser: same filler rules and dictionary
            raw = text
            text = self._finish(
                clean_text(text, short_language(lang), self.app.dictionary)
            )
            self.app.log_line(
                "chosen",
                f"page={self.headers.get('X-Page', 'old')}",
                f"source={payload.get('source', '?')}",
                f"lang={lang}",
                f"google_error={payload.get('google_error', '')!r}",
                f"google_events={payload.get('google_events', '?')}",
                f"google={payload.get('google', '')!r}",
                f"raw={raw!r}",
                f"clean={text!r}",
            )
        else:
            text = self._finish(text)
        self._deliver(text, {"language": lang})

    def _post_audio(self):
        app = self.app
        if app.transcriber is None:
            self._json(503, {"error": "local recognition is off on the server"})
            return
        audio = self._body()
        if len(audio) < 200:
            self._json(200, {"text": "", "language": ""})
            return
        partial = "partial=1" in self._query()
        quiet = "quiet=1" in self._query()
        if not partial and app.clips_dir:
            name = (
                time.strftime("%Y%m%d-%H%M%S")
                + f"-{int(time.time() * 1000) % 1000:03d}.webm"
            )
            (app.clips_dir / name).write_bytes(audio)
        want = self._query_param("lang") or app.default_language
        t0 = time.time()
        try:
            raw, lang = app.transcriber.transcribe(audio, want)
        except Exception as e:  # decode or model error, report it to the phone
            app.log_line(
                "partial" if partial else "final", f"bytes={len(audio)}", f"ERROR {e}"
            )
            if partial:  # a half-written container is expected mid-recording
                self._json(200, {"text": "", "language": "", "partial": True})
            else:
                self._json(500, {"error": f"transcribe failed: {e}"})
            return
        text = self._finish(clean_text(raw, lang, app.dictionary))
        took = time.time() - t0
        if not partial:
            app.log_line(
                "pc-quiet" if quiet else "final",
                f"page={self.headers.get('X-Page', 'old')}",
                f"mic={self.headers.get('X-Mic', '?')}",
                f"bytes={len(audio)}",
                f"want={want}",
                f"lang={lang}",
                f"took={took:.2f}s",
                f"raw={raw!r}",
                f"clean={text!r}",
            )
            if app.debug:
                print(
                    f"[debug] want={want} lang={lang} took={took:.2f}s "
                    f"raw={raw!r} clean={text!r}",
                    flush=True,
                )
        if quiet:  # recognise only (Ask Jarvis mode): nothing touches the PC
            self._json(
                200,
                {
                    "text": text,
                    "language": lang,
                    "seconds": round(took, 1),
                    "quiet": True,
                },
            )
            return
        if partial:  # live preview only, nothing touches the PC
            self._json(200, {"text": text, "language": lang, "partial": True})
            return
        self._deliver(text, {"language": lang, "seconds": round(took, 1)})

    def _post_key(self):
        """Caret control from the phone: {"key": "left", "mods": ["shift"]}"""
        payload = self._payload()
        if payload is None:
            return
        try:
            key = str(payload.get("key", ""))
            mods = tuple(str(m) for m in payload.get("mods", []) or [])
        except TypeError:
            self._json(400, {"error": "bad json"})
            return
        if not key_allowed(key, mods):
            self._json(400, {"error": "unknown key"})
            return
        app = self.app
        try:
            app.pc.send_keys(key, mods)
        except OSError as e:
            self._json(500, {"error": str(e)})
            return
        with app.paste_lock:
            app.last_paste = None
        self._json(200, {"ok": True})

    def _post_undo(self):
        """Delete the last pasted text with Backspace (the phone's 刪上句 button)."""
        app = self.app
        with app.paste_lock:
            text, app.last_paste = app.last_paste, None
        if not text:
            self._json(409, {"error": "nothing to undo"})
            return
        try:
            app.pc.press_backspaces(len(text))
        except OSError as e:
            self._json(500, {"error": str(e)})
            return
        app.log_line(
            "undo", f"page={self.headers.get('X-Page', 'old')}", f"text={text!r}"
        )
        print(f"[undo] {text}", flush=True)
        self._json(200, {"undone": text})

    # ---- Ask Jarvis ----

    def _post_ask(self):
        """Send the sentence to Jarvis instead of the PC.

        Body: {"text": ..., "language": ..., "reset": bool}
        """
        app = self.app
        if app.jarvis is None:
            self._json(
                503,
                {
                    "error": "Ask Jarvis is switched off on the server",
                    "code": "ask_off",
                },
            )
            return
        payload = self._payload()
        if payload is None:
            return
        text = str(payload.get("text", "")).strip()
        lang = str(payload.get("language", ""))
        if "clean=1" in self._query():
            text = clean_text(text, short_language(lang), app.dictionary)
        text = self._finish(text)
        if not text:
            self._json(200, {"question": "", "reply": ""})
            return
        t0 = time.time()
        try:
            reply = app.jarvis.ask(text, reset=bool(payload.get("reset")))
        except JarvisError as e:
            app.log_line("ask", f"question={text!r}", f"ERROR {e.code} {e.message}")
            print(f"[ask] {text}\n[jarvis] {e.message}", flush=True)
            self._json(e.status, {"error": e.message, "code": e.code})
            return
        took = time.time() - t0
        app.log_line(
            "ask", f"model={reply.model}", f"took={took:.1f}s",
            f"question={text!r}", f"reply={reply.text!r}",
        )  # fmt: skip
        short = reply.text if len(reply.text) <= 200 else reply.text[:200] + " ..."
        print(f"[ask] {text}\n[jarvis] {short}", flush=True)
        self._json(
            200,
            {
                "question": text,
                "reply": reply.text,
                "model": reply.model,
                "seconds": round(took, 1),
            },
        )

    # ---- ask mode with a choice of AI (/chat) ----

    def _chat(self) -> ChatHub | None:
        if self.app.chat is None:
            self._json(
                503,
                {"error": "ask mode is switched off on the server", "code": "ask_off"},
            )
        return self.app.chat

    def _chat_error(self, exc: ChatError) -> None:
        self._json(exc.status, {"error": exc.message, "code": exc.code})

    def _get_events(self) -> None:
        try:
            after = int(self._query_param("after") or 0)
            wait = float(self._query_param("wait") or 0)
        except ValueError:
            self._json(400, {"error": "bad after or wait"})
            return
        chat = re.sub(r"[^0-9a-f]", "", self._query_param("chat"))
        snapshot = self.app.chat.events(after=after, chat=chat, wait=wait)
        try:
            self._json(200, snapshot)
        except (OSError, ssl.SSLError):
            pass  # the phone gave up waiting (screen off, page closed)

    def _post_chat_send(self):
        """Body: {"text", "target", "new", "language", "source"}"""
        hub = self._chat()
        payload = self._payload() if hub is not None else None
        if payload is None:
            return
        text = str(payload.get("text", "")).strip()
        lang = str(payload.get("language", ""))
        if "clean=1" in self._query():
            text = clean_text(text, short_language(lang), self.app.dictionary)
        text = self._finish(text)
        try:
            target = Target.parse(payload.get("target"))
            reply = hub.send(
                text,
                target,
                new=bool(payload.get("new")),
                source=str(payload.get("source", "")),
            )
        except ChatError as exc:
            self._chat_error(exc)
            return
        self._json(200, reply)

    def _post_chat_answer(self):
        """Body: {"id", "allow", "always", "answers", "message", "mode"}"""
        hub = self._chat()
        payload = self._payload() if hub is not None else None
        if payload is None:
            return
        answers = payload.get("answers")
        if answers is not None and not (
            isinstance(answers, dict)
            and all(
                isinstance(k, str) and isinstance(v, str) for k, v in answers.items()
            )
        ):
            self._json(400, {"error": "answers must map questions to text"})
            return
        try:
            hub.answer(
                str(payload.get("id", "")),
                bool(payload.get("allow")),
                always=bool(payload.get("always")),
                answers={k[:500]: v[:2000] for k, v in (answers or {}).items()} or None,
                message=str(payload.get("message", "")),
                mode=str(payload.get("mode", "")),
            )
        except ChatError as exc:
            self._chat_error(exc)
            return
        self._json(200, {"ok": True})

    def _post_chat_stop(self):
        hub = self._chat()
        if hub is not None:
            hub.stop()
            self._json(200, {"ok": True})

    def _post_chat_new(self):
        hub = self._chat()
        if hub is not None:
            hub.new_chat()
            self._json(200, {"ok": True})

    def _post_chat_target(self):
        """Body: {"target"}; changes the live Claude Code model or mode now."""
        hub = self._chat()
        payload = self._payload() if hub is not None else None
        if payload is None:
            return
        try:
            applied = hub.apply_settings(Target.parse(payload.get("target")))
        except ChatError as exc:
            self._chat_error(exc)
            return
        self._json(200, {"applied": applied})


# ---- server and TLS ----


class VoiceClipServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets two servers share a port and steal each
    # other's requests, so never reuse: fail and handle it in bind_server.
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, address, app: VoiceClipApp, ssl_context=None):
        self.app = app
        self.ssl_context: ssl.SSLContext | None = ssl_context
        super().__init__(address, Handler)

    def finish_request(self, request, client_address):
        """TLS handshake in the request thread, with a timeout, so one silent
        client cannot hold up the accept loop for everybody else."""
        if self.ssl_context is None:
            super().finish_request(request, client_address)
            return
        request.settimeout(Handler.timeout)
        try:
            tls = self.ssl_context.wrap_socket(request, server_side=True)
        except (OSError, ssl.SSLError):
            return
        try:
            super().finish_request(tls, client_address)
        finally:
            try:
                tls.close()
            except OSError:
                pass


def make_server(
    app: VoiceClipApp, host: str = "127.0.0.1", port: int = 0, ssl_context=None
) -> VoiceClipServer:
    return VoiceClipServer((host, port), app, ssl_context)


def server_context(paths: DataPaths) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(paths.cert), str(paths.key))
    return ctx


# ---- port conflicts ----


def port_listeners(port: int) -> set[int]:
    """PIDs of processes listening on the TCP port (parsed from netstat)."""
    out = subprocess.run(
        ["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True
    ).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if (
            len(parts) >= 5
            and parts[0] == "TCP"
            and parts[1].endswith(f":{port}")
            and parts[3] == "LISTENING"
        ):
            pids.add(int(parts[4]))
    return pids


def process_cmdline(pid: int) -> str:
    ps = f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True
    )
    return r.stdout.strip() or f"PID {pid}"


def is_stale_voiceclip(cmdline: str) -> bool:
    """A previous ``jarvis voiceclip`` (not some other program) holds the port."""
    low = cmdline.lower()
    return "voiceclip" in low and ("jarvis" in low or "openjarvis" in low)


def bind_server(cfg: VoiceClipConfig, app: VoiceClipApp) -> VoiceClipServer | None:
    """Bind the port. A stale ``jarvis voiceclip`` is stopped automatically;
    anything else gets a message with the exact commands to fix it."""
    port = cfg.port
    for attempt in range(3):
        try:
            return make_server(app, cfg.bind, port)
        except OSError:
            pass
        if sys.platform != "win32":
            break
        holders = {pid: process_cmdline(pid) for pid in port_listeners(port)}
        if not holders:
            time.sleep(0.5)
            continue
        stale = [
            pid
            for pid, cl in holders.items()
            if is_stale_voiceclip(cl) and pid != os.getpid()
        ]
        if stale and attempt < 2:
            for pid in stale:
                print(
                    f"Port {port} is held by an old jarvis voiceclip (PID {pid}). "
                    "Stopping it ..."
                )
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)], capture_output=True
                )
            time.sleep(0.5)
            continue
        print(f"Port {port} is already in use:")
        for pid, cl in holders.items():
            print(f"  PID {pid}: {cl}")
            if "server.py" in cl:
                print(
                    "  (this looks like the old standalone Voice Clip; "
                    "close its window)"
                )
        print("Stop it in PowerShell with:")
        for pid in holders:
            print(f"  Stop-Process -Id {pid} -Force")
        print(f"Or run on another port:  jarvis voiceclip --port {port + 1}")
        return None
    print(f"Port {port} is already in use. Try:  jarvis voiceclip --port {port + 1}")
    return None


# ---- start-up ----


def phone_urls(cfg: VoiceClipConfig, token: str) -> tuple[str, str]:
    ip = cfg.bind if cfg.bind != "0.0.0.0" else lan_ip()
    base = f"https://{ip}:{cfg.port}"
    return f"{base}/?k={token}", f"{base}/ca.crt"


def qr_block(page: str, ca: str) -> list[str]:
    """QR codes for the phone page and the CA certificate, side by side."""
    from openjarvis.voiceclip import qr

    left_matrix, right_matrix = qr.encode(page), qr.encode(ca)
    if left_matrix is None or right_matrix is None:
        return []
    left, right = qr.console_lines(left_matrix), qr.console_lines(right_matrix)
    width = len(left[0])
    gap = " " * 4
    rows = [
        f"{'Open Voice Clip':<{width}}{gap}First time only: certificate",
        f"{'(scan with the phone camera)':<{width}}{gap}"
        "(install it, then scan the left one)",
    ]
    for i in range(max(len(left), len(right))):
        a = left[i] if i < len(left) else " " * width
        b = right[i] if i < len(right) else ""
        rows.append(a + gap + b)
    return rows


def print_qr_block(page: str, ca: str) -> None:
    """Print ``qr_block`` when the console can show block characters."""
    rows = qr_block(page, ca)
    try:
        "".join(rows).encode(sys.stdout.encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        return
    print()
    for row in rows:
        print(row)
    print()


def _load_transcriber(cfg: VoiceClipConfig) -> tuple[Transcriber | None, str | None]:
    """The local recogniser, or None with the reason printed for the user."""
    if cfg.engine == "google-only":
        return None, None
    # Conda ships Intel OpenMP with numpy/MKL and ctranslate2 brings its own
    # copy; without this the process aborts with "OMP: Error #15".
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    install = "Install it with:  uv pip install sherpa-onnx opencc-python-reimplemented"
    if cfg.engine == "whisper":
        print(f"Loading whisper model '{cfg.whisper_model}' ...", flush=True)
        try:
            from openjarvis.voiceclip.transcribers import WhisperTranscriber

            return WhisperTranscriber(cfg.whisper_model), None
        except ImportError as exc:
            return (
                None,
                f"faster-whisper is missing ({exc}). "
                "Install it with:  uv pip install faster-whisper",
            )
    folder, name = resolve_model_dir(cfg)
    note = model_help(cfg, folder)
    if not has_model(folder):
        return None, note
    if note:
        print(note + "\n")
    print("Loading SenseVoice ...", flush=True)
    try:
        from openjarvis.voiceclip.transcribers import SenseVoiceTranscriber

        t = SenseVoiceTranscriber(folder, force_yue=cfg.force_yue, name=name)
    except ImportError as exc:
        return None, f"sherpa-onnx or PyAV is missing ({exc}). {install}"
    print(f"Model: {t.name} ({folder.name})")
    return t, None


def _jarvis_status(client: JarvisClient) -> str:
    import httpx

    try:
        r = httpx.get(client.base_url + "/health", timeout=1.5, trust_env=False)
        if r.status_code < 500:
            return f"Ask Jarvis: Jarvis is running at {client.base_url}"
    except httpx.HTTPError:
        pass
    return (
        f"Ask Jarvis: Jarvis is not running at {client.base_url} "
        "(start it with  jarvis serve)"
    )


def run(cfg: VoiceClipConfig, *, new_token: bool = False) -> int:
    """``jarvis voiceclip``: start the server and serve until Ctrl+C."""
    if sys.platform != "win32":
        print("Voice Clip is Windows only (it uses the Win32 clipboard and keyboard).")
        return 1
    if cfg.bind == "0.0.0.0" and not cfg.public:
        print(
            "Listening on all interfaces. On university or halls Wi-Fi every device "
            "there can reach this server. Use --bind <PC address on the phone hotspot "
            "or USB tether>, or --public to allow this (home network only)."
        )
        return 2
    paths = DataPaths(data_dir(cfg))
    prepare_data_dir(paths)
    seed_dictionaries(paths.replacements, paths.vocab)
    if cfg.debug:
        cfg.log = cfg.save_audio = True
    from openjarvis.voiceclip import win32

    win32.lower_priority()

    token = load_token(paths, new=new_token)
    app = VoiceClipApp(
        token=token,
        paste_allowed=cfg.paste,
        dictionary=UserDictionary(paths.replacements, paths.vocab),
        ca_crt=paths.ca_crt,
        default_language=cfg.language,
        debug=cfg.debug,
        pc=win32,
    )
    if cfg.log:
        app.log_path = paths.log
        print(f"Logging recognitions to {paths.log}")
    if cfg.save_audio:
        paths.clips.mkdir(exist_ok=True)
        app.clips_dir = paths.clips
        print(f"Saving clips to {paths.clips}")
    if cfg.ask_jarvis:
        app.jarvis = JarvisClient(
            cfg.jarvis_url, api_key=cfg.jarvis_api_key, timeout=cfg.jarvis_timeout
        )
    if cfg.ask_jarvis or cfg.claude_code:
        app.chat = ChatHub(
            jarvis=app.jarvis,
            claude=ClaudeLauncher() if cfg.claude_code else None,
            folders=cfg.claude_folders,
            log=app.log_line,
        )

    srv = bind_server(cfg, app)
    if srv is None:
        return 1
    transcriber, problem = _load_transcriber(cfg)
    app.transcriber = transcriber
    try:
        ensure_cert(paths)
    except CertificateError as exc:
        print(exc)
        srv.server_close()
        return 1
    srv.ssl_context = server_context(paths)
    page, ca = phone_urls(cfg, token)
    print(f"Open on your phone:  {page}")
    print(f"CA certificate (install once on the phone):  {ca}")
    print(f"Replacements and vocabulary:  {paths.replacements}  {paths.vocab}")
    if app.jarvis is not None:
        print(_jarvis_status(app.jarvis))
    if app.chat is not None and app.chat.claude is not None:
        app.chat.claude.prepare_async()
        roots = ", ".join(cfg.claude_folders) or str(Path.home())
        print(
            f"Claude Code folders: {roots} and the folders directly inside "
            "([voiceclip] claude_folders)"
        )
    if problem:
        print(
            "\nPC recognition is off, the phone can still use Google:\n"
            + problem
            + "\n"
        )
    print_qr_block(page, ca)
    print("Ctrl+C to stop.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.chat is not None:
            app.chat.close()
        srv.server_close()
    return 0


def print_url(cfg: VoiceClipConfig) -> int:
    """``jarvis voiceclip --print-url``: show the phone addresses and exit."""
    paths = DataPaths(data_dir(cfg))
    prepare_data_dir(paths)
    page, ca = phone_urls(cfg, load_token(paths))
    print(f"Open on your phone:  {page}")
    print(f"CA certificate:      {ca}")
    if not paths.ca_crt.exists():
        print("(the certificate is created when the server starts: jarvis voiceclip)")
    else:
        print_qr_block(page, ca)
    return 0


__all__ = [
    "Handler",
    "VoiceClipApp",
    "VoiceClipServer",
    "bind_server",
    "make_server",
    "phone_urls",
    "print_url",
    "run",
]
