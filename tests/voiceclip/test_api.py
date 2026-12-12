"""HTTP endpoints, with the clipboard and keyboard faked so nothing touches the PC."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

import pytest

from openjarvis.voiceclip.server import Handler
from tests.voiceclip.helpers import TOKEN, call


def test_page_and_static_need_no_token(base_url):
    code, body = call(base_url + "/", token=None)
    assert code == 200 and b"PAGE_VERSION" in body
    assert call(base_url + "/index.html", token=None)[0] == 200
    assert call(base_url + "/static/manifest.json", token=None)[0] == 200


def test_ca_certificate_needs_no_token(base_url, app):
    code, body = call(base_url + "/ca.crt", token=None)
    assert code == 200 and body.startswith(b"-----BEGIN CERTIFICATE")


def test_missing_ca_certificate_is_404(base_url, app):
    app.ca_crt.unlink()
    assert call(base_url + "/ca.crt", token=None)[0] == 404


def test_static_cannot_escape_folder(base_url):
    for path in (
        "/static/../server.py",
        "/static/..%5Cserver.py",
        "/static/../token.txt",
    ):
        for token in (None, TOKEN):
            code, body = call(base_url + path, token=token)
            assert code in (403, 404) and b"import" not in body
            assert TOKEN.encode() not in body


def _raw_get(base_url: str, path: str) -> bytes:
    host, port = base_url[len("http://") :].split(":")
    with socket.create_connection((host, int(port))) as s:
        s.sendall(f"GET {path} HTTP/1.0\r\nHost: x\r\n\r\n".encode())
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    return data


@pytest.mark.parametrize(
    "path",
    [
        r"/static/x\..\..\token.txt",
        r"/static/x\..\..\ca.key",
        r"/static/x\..\..\..\voiceclip\token.txt",
        r"/static/..\server.py",
        r"/static/..\..\security.py",
        "/static/./manifest.json",
        "/static/.gitignore",
        "/static/x/manifest.json",
        "/static/%2e%2e/index.html",
        "/static/",
    ],
)
def test_static_cannot_escape_folder_with_backslashes(base_url, path):
    """Raw socket: urllib and browsers rewrite backslashes, raw clients do not."""
    data = _raw_get(base_url, path)
    status = data.split(b"\r\n", 1)[0]
    assert b"404" in status, (path, status)
    assert b"PRIVATE KEY" not in data and b"import" not in data
    assert TOKEN.encode() not in data


def test_favicon_and_icons_still_serve(base_url):
    assert call(base_url + "/favicon.ico", token=None)[0] == 200
    assert call(base_url + "/static/icon-192.png", token=None)[0] == 200
    code, body = call(base_url + "/static/manifest.json", token=None)
    assert code == 200 and b"name" in body


def test_oversized_body_rejected(base_url, pc):
    req = urllib.request.Request(
        base_url + "/audio?paste=1", data=b"x" * 500, method="POST"
    )
    req.add_header("X-Token", TOKEN)
    req.add_header("Content-Length", str(Handler.MAX_BODY + 1))
    try:
        urllib.request.urlopen(req, timeout=5)
        raise AssertionError("expected 413")
    except urllib.error.HTTPError as e:
        assert e.code == 413
    except OSError:
        pass  # the server answered 413 and closed the socket before the client finished
    assert pc.untouched


def test_idle_connection_timeout_is_set():
    assert Handler.timeout == 15
    assert Handler.MAX_BODY == 25 * 1024 * 1024


def test_security_headers(base_url):
    with urllib.request.urlopen(base_url + "/", timeout=5) as r:
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["Referrer-Policy"] == "no-referrer"
        assert r.headers["Cache-Control"] == "no-store"
        assert "Python" not in r.headers.get("Server", "")


@pytest.mark.parametrize(
    "path, body",
    [
        ("/config", None),
        ("/text", {"text": "hi"}),
        ("/key", {"key": "left"}),
        ("/undo", {}),
        ("/audio", b"x" * 500),
        ("/ask", {"text": "hi"}),
    ],
)
def test_token_required(base_url, pc, app, path, body):
    assert call(base_url + path, body, token=None)[0] == 403
    assert call(base_url + path, body, token="wrong")[0] == 403
    assert call(base_url + path, body, token="tëst")[0] == 403  # non-ASCII is fine
    assert pc.untouched
    assert app.jarvis.questions == []


def test_token_in_query(base_url):
    assert call(base_url + "/config?k=" + TOKEN, token=None)[0] == 200


def test_config(base_url):
    code, body = call(base_url + "/config")
    assert code == 200
    assert json.loads(body) == {
        "whisper": True,
        "model": "fake",
        "paste": True,
        "ask": True,
        "chat": False,
    }


def test_config_without_engine_or_jarvis(base_url, app):
    app.transcriber = None
    app.jarvis = None
    cfg = json.loads(call(base_url + "/config")[1])
    assert cfg["whisper"] is False and cfg["model"] is None and cfg["ask"] is False


def test_text_clipboard_only(base_url, pc):
    code, body = call(base_url + "/text", {"text": "hello"})
    assert code == 200 and json.loads(body)["pasted"] is False
    assert pc.clipboard == ["hello"] and pc.keys == []


def test_text_with_paste(base_url, pc):
    call(base_url + "/text?paste=1", {"text": "hello"})
    assert pc.clipboard == ["hello"] and pc.keys == [("v", ("ctrl",))]


def test_no_paste_flag_wins(base_url, pc, app):
    app.paste_allowed = False
    call(base_url + "/text?paste=1", {"text": "hello"})
    assert pc.keys == []


def test_google_text_is_cleaned(base_url, pc):
    code, body = call(
        base_url + "/text?clean=1",
        {"text": "誒我諗住啊聽日去圖書館唔系今日", "language": "yue-Hant-HK"},
    )
    assert json.loads(body)["text"] == "我諗住聽日去圖書館唔係今日"
    assert pc.clipboard == ["我諗住聽日去圖書館唔係今日"]


def test_empty_text_touches_nothing(base_url, pc):
    assert call(base_url + "/text?paste=1", {"text": "  "})[0] == 200
    assert pc.untouched


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'"text"', b"\xff\xfe"])
def test_bad_json(base_url, pc, body):
    assert call(base_url + "/text", body)[0] == 400
    assert call(base_url + "/key", body)[0] == 400
    assert pc.untouched


def test_audio_final_is_cleaned_and_delivered(base_url, pc, app):
    code, body = call(
        base_url + "/audio?paste=1&lang=yue", b"x" * 500, ctype="audio/webm"
    )
    j = json.loads(body)
    assert code == 200 and j["text"] == "我諗住聽日去圖書館。" and j["pasted"] is True
    assert app.transcriber.calls == ["yue"]
    assert pc.clipboard == ["我諗住聽日去圖書館。"]


def test_audio_without_punctuation(base_url, pc):
    code, body = call(
        base_url + "/audio?paste=1&lang=yue&punct=0", b"x" * 500, ctype="audio/webm"
    )
    assert code == 200 and json.loads(body)["text"] == "我諗住聽日去圖書館"
    assert pc.clipboard == ["我諗住聽日去圖書館"]


def test_audio_partial_without_punctuation(base_url, pc):
    code, body = call(
        base_url + "/audio?partial=1&lang=yue&punct=0", b"x" * 500, ctype="audio/webm"
    )
    assert code == 200 and json.loads(body)["text"] == "我諗住聽日去圖書館"
    assert pc.untouched


def test_google_text_without_punctuation(base_url, pc):
    code, body = call(
        base_url + "/text?clean=1&punct=0",
        {"text": "Um, hello, world!", "language": "en-GB"},
    )
    assert code == 200 and json.loads(body)["text"] == "Hello world"
    assert pc.clipboard == ["Hello world"]


def test_resend_without_punctuation(base_url, pc):
    call(base_url + "/text?punct=0", {"text": "你好。"})
    assert pc.clipboard == ["你好"]


def test_audio_language_defaults_to_auto(base_url, app):
    call(base_url + "/audio", b"x" * 500, ctype="audio/webm")
    assert app.transcriber.calls == ["auto"]


def test_audio_language_default_is_configurable(base_url, app):
    app.default_language = "yue"
    call(base_url + "/audio", b"x" * 500, ctype="audio/webm")
    assert app.transcriber.calls == ["yue"]


def test_audio_partial_never_touches_pc(base_url, pc):
    code, body = call(
        base_url + "/audio?partial=1&paste=1", b"x" * 500, ctype="audio/webm"
    )
    assert code == 200 and json.loads(body)["partial"] is True
    assert pc.untouched


def test_audio_quiet_never_touches_pc(base_url, pc):
    code, body = call(
        base_url + "/audio?quiet=1&paste=1", b"x" * 500, ctype="audio/webm"
    )
    assert json.loads(body)["quiet"] is True
    assert pc.untouched


def test_audio_too_short_is_empty(base_url, app):
    code, body = call(base_url + "/audio", b"x" * 50, ctype="audio/webm")
    assert json.loads(body)["text"] == "" and app.transcriber.calls == []


def test_audio_model_error_is_reported(base_url, pc, app):
    app.transcriber.fail = True
    code, body = call(base_url + "/audio", b"x" * 500, ctype="audio/webm")
    assert code == 500 and "model broke" in json.loads(body)["error"]
    # mid-recording previews swallow errors (half-written containers are normal)
    code, body = call(base_url + "/audio?partial=1", b"x" * 500, ctype="audio/webm")
    assert code == 200 and json.loads(body)["text"] == ""
    assert pc.clipboard == []


def test_audio_without_local_engine(base_url, app):
    app.transcriber = None
    assert call(base_url + "/audio", b"x" * 500, ctype="audio/webm")[0] == 503


def test_audio_is_saved_and_logged(base_url, app, tmp_path):
    app.clips_dir = tmp_path / "clips"
    app.clips_dir.mkdir()
    app.log_path = tmp_path / "log.txt"
    call(base_url + "/audio?lang=yue", b"x" * 500, ctype="audio/webm")
    call(base_url + "/audio?partial=1&lang=yue", b"y" * 500, ctype="audio/webm")
    clips = list(app.clips_dir.iterdir())
    assert len(clips) == 1 and clips[0].read_bytes() == b"x" * 500  # no partials
    log = app.log_path.read_text(encoding="utf-8")
    assert (
        "final" in log and "want=yue" in log and "clean='我諗住聽日去圖書館。'" in log
    )


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"key": "left"}, ("left", ())),
        ({"key": "left", "mods": ["shift"]}, ("left", ("shift",))),
        ({"key": "z", "mods": ["ctrl"]}, ("z", ("ctrl",))),
        ({"key": "enter"}, ("enter", ())),
    ],
)
def test_key(base_url, pc, body, expected):
    assert call(base_url + "/key", body)[0] == 200
    assert pc.keys == [expected]


@pytest.mark.parametrize(
    "body",
    [
        {"key": "f4", "mods": ["alt"]},
        {"key": "shift"},
        {"key": "ctrl"},
        {"key": "alt"},
        {"key": "q"},
        {"key": "left", "mods": ["alt"]},
        {"key": "left", "mods": ["win"]},
    ],
)
def test_key_rejects_unknown(base_url, pc, body):
    assert call(base_url + "/key", body)[0] == 400
    assert pc.keys == []


def test_empty_google_result_is_logged_not_pasted(base_url, pc, app, tmp_path):
    app.log_path = tmp_path / "log.txt"
    body = {
        "text": "",
        "language": "yue-Hant-HK",
        "source": "Google yue-Hant-HK",
        "google_error": "audio-capture",
        "google_events": "[[]]",
    }
    assert call(base_url + "/text?clean=1&paste=1", body)[0] == 200
    assert pc.untouched
    assert "google_error='audio-capture'" in app.log_path.read_text(encoding="utf-8")


def test_undo_deletes_the_last_paste(base_url, pc):
    call(base_url + "/text?paste=1", {"text": "hello 世界"})
    code, body = call(base_url + "/undo", {})
    assert code == 200 and json.loads(body)["undone"] == "hello 世界"
    assert pc.keys[-1] == ("backspace", 8)  # one Backspace per character


def test_undo_after_audio_paste(base_url, pc):
    call(base_url + "/audio?paste=1&lang=yue", b"x" * 500, ctype="audio/webm")
    assert call(base_url + "/undo", {})[0] == 200
    assert pc.keys[-1] == ("backspace", len("我諗住聽日去圖書館。"))


def test_undo_only_once(base_url, pc):
    call(base_url + "/text?paste=1", {"text": "hello"})
    call(base_url + "/undo", {})
    assert call(base_url + "/undo", {})[0] == 409
    assert pc.keys.count(("backspace", 5)) == 1


def test_undo_nothing_when_only_copied(base_url, pc):
    call(base_url + "/text", {"text": "hello"})  # clipboard only, nothing typed
    assert call(base_url + "/undo", {})[0] == 409
    assert pc.keys == []


def test_undo_refused_after_caret_moves(base_url, pc):
    call(base_url + "/text?paste=1", {"text": "hello"})
    call(base_url + "/key", {"key": "left"})  # Backspace would now hit the wrong text
    assert call(base_url + "/undo", {})[0] == 409
    assert ("backspace", 5) not in pc.keys


def test_undo_targets_only_the_newest_paste(base_url, pc):
    call(base_url + "/text?paste=1", {"text": "first"})
    call(base_url + "/text?paste=1", {"text": "second one"})
    call(base_url + "/undo", {})
    assert pc.keys[-1] == ("backspace", 10)


def test_unknown_paths_are_404(base_url):
    assert call(base_url + "/nope")[0] == 404
    assert call(base_url + "/nope", {"x": 1})[0] == 404
