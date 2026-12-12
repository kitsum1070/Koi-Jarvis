"""Ask mode chats: choosing an AI, Claude Code steps and approvals, long polling.

Claude Code is replaced by a fake session that records what the hub asked of
it, and the tests play the runner's events into the hub by hand. Nothing is
started and no model is called.
"""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path

import pytest

from openjarvis.voiceclip import claude_session as cs
from openjarvis.voiceclip.chat import (
    ChatError,
    ChatHub,
    ClaudeLauncher,
    Target,
    approval_view,
    list_folders,
    summarise_tool,
    tool_detail,
)
from openjarvis.voiceclip.jarvis_proxy import JarvisError
from tests.voiceclip.helpers import FakeJarvis, call

# ---- fakes ----


class FakeSession:
    def __init__(
        self, *, runner_dir, node, cwd, model, mode, resume, on_event, on_exit
    ):
        self.cwd, self.model, self.mode, self.resume = cwd, model, mode, resume
        self.emit, self.exit = on_event, on_exit
        self.sent: list[str] = []
        self.responses: list[tuple] = []
        self.calls: list = []
        self.closed = False

    def start(self):
        self.calls.append("start")

    def send(self, text):
        self.sent.append(text)

    def respond(self, perm_id, allow, **kw):
        self.responses.append((perm_id, allow, kw))

    def interrupt(self):
        self.calls.append("interrupt")

    def set_mode(self, mode):
        self.calls.append(("mode", mode))

    def set_model(self, model):
        self.calls.append(("model", model))

    def close(self):
        self.closed = True


@pytest.fixture
def folders(tmp_path) -> Path:
    root = tmp_path / "work"
    for name in ("app", "lib", ".git", "node_modules", "_cache"):
        (root / name).mkdir(parents=True)
    (root / "notes.txt").write_text("x", encoding="utf-8")
    return root


@pytest.fixture
def sessions() -> list[FakeSession]:
    return []


@pytest.fixture
def hub(folders, sessions) -> ChatHub:
    def factory(**kw):
        s = FakeSession(**kw)
        sessions.append(s)
        return s

    launcher = ClaudeLauncher(
        prepare=lambda: (Path("runner"), "node"), session_factory=factory
    )
    return ChatHub(
        jarvis=FakeJarvis(),
        claude=launcher,
        folders=[str(folders)],
        echo=lambda line: None,
    )


def kinds(hub: ChatHub, after: int = 0) -> list[str]:
    return [
        e["kind"] for e in hub.events(after=after, chat=hub.events()["chat"])["events"]
    ]


def wait_for(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


def claude(folders: Path, **kw) -> Target:
    return Target(kind="claude", folder=str(folders / "app"), **kw)


# ---- folders and targets ----


def test_folders_are_roots_and_visible_children(folders):
    assert list_folders([str(folders)]) == [
        str(folders),
        str(folders / "app"),
        str(folders / "lib"),
    ]
    assert list_folders([str(folders / "missing")]) == []


def test_target_parsing():
    assert Target.parse(None) == Target()
    assert (
        Target.parse({"kind": "jarvis", "model": "qwen3:8b", "mode": "plan"}).mode
        == "default"
    )
    t = Target.parse(
        {"kind": "claude", "model": "haiku", "folder": "D:/x", "mode": "plan"}
    )
    assert (t.kind, t.model, t.mode) == ("claude", "haiku", "plan")
    for bad in (
        {"kind": "gpt"},
        {"kind": "claude", "mode": "bypassPermissions"},
        {"kind": "claude", "model": "x"},
        "claude",
    ):
        with pytest.raises(ChatError):
            Target.parse(bad)


def test_claude_only_in_allowed_folders(hub, folders):
    with pytest.raises(ChatError) as e:
        hub.send("hi", Target(kind="claude", folder=str(folders.parent)))
    assert e.value.code == "bad_folder"
    with pytest.raises(ChatError):
        hub.send("hi", Target(kind="claude", folder=str(folders / ".git")))


# ---- Jarvis ----


def test_jarvis_reply_arrives_as_events(hub):
    reply = hub.send("hello", Target(kind="jarvis", model="other-model"), source="打字")
    assert reply["question"] == "hello"
    assert wait_for(lambda: "done" in kinds(hub))
    events = hub.events()["events"]
    assert [e["kind"] for e in events] == ["user", "text", "done"]
    assert (
        events[0]["source"] == "打字" and events[1]["text"] == "Tomorrow will be sunny."
    )
    assert hub.jarvis.models_used == ["other-model"]
    assert hub.events()["busy"] is False


def test_jarvis_follow_up_keeps_history_until_new_chat(hub):
    hub.send("one", Target())
    assert wait_for(lambda: not hub.events()["busy"])
    hub.send("two", Target())
    assert wait_for(lambda: not hub.events()["busy"])
    hub.new_chat()
    hub.send("three", Target())
    assert wait_for(lambda: not hub.events()["busy"])
    assert [reset for _, reset in hub.jarvis.questions] == [True, False, True]


def test_jarvis_error_becomes_an_event(hub):
    hub.jarvis.error = JarvisError("jarvis_down", "Jarvis is not running", 503)
    hub.send("hello", Target())
    assert wait_for(lambda: "done" in kinds(hub))
    error = next(e for e in hub.events()["events"] if e["kind"] == "error")
    assert error["code"] == "jarvis_down"


def test_empty_text_is_ignored(hub):
    assert hub.send("   ", Target()) == {"question": ""}
    assert hub.events()["events"] == []


# ---- Claude Code ----


def test_claude_session_starts_in_the_folder_and_gets_the_text(hub, folders, sessions):
    hub.send("fix the tests", claude(folders, model="sonnet", mode="acceptEdits"))
    (s,) = sessions
    assert (s.cwd, s.model, s.mode, s.resume) == (
        str(folders / "app"),
        "sonnet",
        "acceptEdits",
        "",
    )
    assert s.calls == ["start"] and s.sent == ["fix the tests"]
    hub.send("and the docs", claude(folders, model="sonnet", mode="acceptEdits"))
    assert len(sessions) == 1 and s.sent == ["fix the tests", "and the docs"]


def test_claude_steps_and_result(hub, folders, sessions):
    hub.send("look around", claude(folders))
    s = sessions[0]
    init = {
        "type": "init",
        "session_id": "abc",
        "cwd": str(folders / "app"),
        "model": "m",
        "mode": "default",
    }
    s.emit(init)
    s.emit(init)  # the SDK repeats init at every turn
    s.emit(
        {"type": "tool", "name": "Bash", "input": {"command": "git status\ngit log"}}
    )
    s.emit({"type": "text", "text": "All clean."})
    s.emit({"type": "result", "ok": True, "session_id": "abc"})
    events = hub.events()["events"]
    assert [e["kind"] for e in events] == ["user", "info", "tool", "text", "done"]
    assert events[2]["summary"] == "git status"
    assert events[4]["ok"] is True and hub.events()["busy"] is False


def test_approval_round_trip(hub, folders, sessions):
    hub.send("write it", claude(folders))
    s = sessions[0]
    s.emit(
        {
            "type": "permission",
            "id": "t1",
            "tool": "Write",
            "can_always": True,
            "input": {"file_path": str(folders / "app" / "a.txt"), "content": "hi"},
        }
    )
    snap = hub.events()
    approval = snap["events"][-1]
    assert approval["kind"] == "approval" and approval["form"] == "tool"
    assert approval["detail"].startswith("a.txt") and snap["pending"] == ["t1"]
    hub.answer("t1", True, always=True)
    assert s.responses == [
        ("t1", True, {"always": True, "answers": None, "message": "", "mode": ""})
    ]
    last = hub.events()["events"][-1]
    assert last["kind"] == "approval_done" and last["allow"] is True
    with pytest.raises(ChatError) as e:
        hub.answer("t1", True)
    assert e.value.code == "no_approval"


def test_denied_tool_error_is_not_repeated(hub, folders, sessions):
    hub.send("write it", claude(folders))
    s = sessions[0]
    s.emit(
        {"type": "permission", "id": "t1", "tool": "Bash", "input": {"command": "rm x"}}
    )
    hub.answer("t1", False)
    s.emit({"type": "tool_error", "id": "t1", "text": "denied"})
    s.emit({"type": "tool_error", "id": "t2", "text": "real failure"})
    errors = [e for e in hub.events()["events"] if e["kind"] == "tool_error"]
    assert [e["text"] for e in errors] == ["real failure"]


def test_question_and_plan_forms():
    q = approval_view(
        {
            "id": "1",
            "tool": "AskUserQuestion",
            "input": {
                "questions": [
                    {
                        "question": "Which?",
                        "header": "Pick",
                        "multiSelect": True,
                        "options": [
                            {"label": "A", "description": "first"},
                            {"label": "B", "description": ""},
                        ],
                    }
                ]
            },
        }
    )
    assert q["form"] == "question" and q["questions"][0]["multi"] is True
    assert [o["label"] for o in q["questions"][0]["options"]] == ["A", "B"]
    p = approval_view(
        {"id": "2", "tool": "ExitPlanMode", "input": {"plan": "1. do it"}}
    )
    assert p["form"] == "plan" and p["plan"] == "1. do it"


def test_stop_interrupts_and_cancels_waiting_requests(hub, folders, sessions):
    hub.send("go", claude(folders))
    s = sessions[0]
    s.emit(
        {"type": "permission", "id": "t1", "tool": "Bash", "input": {"command": "x"}}
    )
    hub.stop()
    assert "interrupt" in s.calls
    done = hub.events()["events"][-1]
    assert done["kind"] == "approval_done" and done["cancelled"] is True
    s.emit({"type": "result", "ok": False, "errors": ["interrupted"]})
    assert hub.events()["events"][-1]["stopped"] is True


def test_live_mode_and_model_changes(hub, folders, sessions):
    hub.send("go", claude(folders))
    s = sessions[0]
    assert hub.apply_settings(claude(folders, mode="plan", model="opus")) is True
    assert s.calls[1:] == [("mode", "plan"), ("model", "opus")]
    assert (
        hub.apply_settings(Target(kind="claude", folder=str(folders / "lib"))) is False
    )
    hub.send("again", claude(folders, mode="default", model="opus"))
    assert s.calls[-1] == ("mode", "default")


def test_switching_ai_or_folder_starts_a_new_chat(hub, folders, sessions):
    hub.send("go", claude(folders))
    first = hub.events()["chat"]
    hub.send("go", Target(kind="claude", folder=str(folders / "lib")))
    assert hub.events()["chat"] != first
    assert wait_for(lambda: sessions[0].closed) and len(sessions) == 2
    hub.send("hello", Target())
    assert wait_for(lambda: sessions[1].closed)


def test_first_message_reuses_the_empty_chat(hub):
    chat = hub.events()["chat"]
    hub.send("hello", Target())
    assert hub.events()["chat"] == chat


def test_runner_crash_is_reported_and_the_session_resumes(hub, folders, sessions):
    hub.send("go", claude(folders))
    s = sessions[0]
    s.emit({"type": "init", "session_id": "abc"})
    s.exit(1, "boom")
    error = next(e for e in hub.events()["events"] if e["kind"] == "error")
    assert error["code"] == "claude_exit" and "boom" in error["message"]
    hub.send("again", claude(folders))
    assert sessions[1].resume == "abc"


def test_events_from_an_old_session_are_ignored(hub, folders, sessions):
    hub.send("go", claude(folders))
    old = sessions[0]
    hub.new_chat()
    old.emit({"type": "text", "text": "late"})
    assert hub.events()["events"] == []


# ---- long polling ----


def test_long_poll_wakes_on_a_new_event(hub):
    chat = hub.events()["chat"]
    got = {}

    def waiter():
        got["snap"] = hub.events(after=0, chat=chat, wait=5)

    t = threading.Thread(target=waiter)
    t.start()
    time.sleep(0.1)
    started = time.monotonic()
    hub.send("hello", Target())
    t.join(3)
    assert time.monotonic() - started < 2 and got["snap"]["events"][0]["kind"] == "user"


def test_another_chat_gets_everything(hub):
    hub.send("hello", Target())
    snap = hub.events(after=999, chat="old", wait=0)
    assert snap["events"][0]["kind"] == "user"


# ---- descriptions ----


def test_tool_summaries(tmp_path):
    cwd = str(tmp_path)
    assert summarise_tool(
        "Read", {"file_path": str(tmp_path / "src" / "a.py")}, cwd
    ) == str(Path("src") / "a.py")
    assert summarise_tool("Grep", {"pattern": "TODO"}) == "TODO"
    assert (
        summarise_tool("WebFetch", {"url": "https://example.com"})
        == "https://example.com"
    )
    assert len(summarise_tool("Bash", {"command": "x" * 500})) <= 160
    detail = tool_detail(
        "Edit", {"file_path": "a.py", "old_string": "a = 1", "new_string": "a = 2"}
    )
    assert "- a = 1" in detail and "+ a = 2" in detail


# ---- Claude Code session process ----


def test_runner_env_is_private_and_unlinked():
    env = cs.runner_env(
        {
            "PATH": "x",
            "CLAUDECODE": "1",
            "CLAUDE_CODE_SESSION_ID": "s",
            "CLAUDE_CODE_MESSAGING_TOKEN": "t",
        }
    )
    assert env["PATH"] == "x"
    assert (
        "CLAUDECODE" not in env
        and "CLAUDE_CODE_SESSION_ID" not in env
        and "CLAUDE_CODE_MESSAGING_TOKEN" not in env
    )
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"


def test_session_start_message_forces_private_settings():
    written = io.StringIO()

    class Proc:
        stdin = written
        stdout = io.StringIO('{"type":"init","session_id":"abc"}\nnot json\n')
        stderr = io.StringIO("")

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

    events, exits = [], []
    s = cs.ClaudeSession(
        runner_dir=Path("r"),
        node="node",
        cwd="D:/x",
        mode="plan",
        on_event=events.append,
        on_exit=lambda c, e: exits.append(c),
        popen=lambda *a, **k: Proc(),
    )
    s.start()
    assert wait_for(lambda: exits)
    start = json.loads(written.getvalue().splitlines()[0])
    assert (
        start["type"] == "start" and start["mode"] == "plan" and start["cwd"] == "D:/x"
    )
    assert start["settings"]["autoUploadSessions"] is False
    assert start["settings"]["disableRemoteControl"] is True
    assert start["settings"]["agentPushNotifEnabled"] is False
    assert start["settings"]["disableClaudeAiConnectors"] is True
    assert events == [{"type": "init", "session_id": "abc"}]
    s.respond("t1", False, message="no")
    assert json.loads(written.getvalue().splitlines()[-1]) == {
        "type": "permission",
        "id": "t1",
        "allow": False,
        "message": "no",
    }


def test_runner_is_copied_with_the_chat_script():
    from openjarvis.agents.claude_code import _RUNNER_SRC, RUNNER_FILES

    assert "chat.mjs" in RUNNER_FILES and (_RUNNER_SRC / "chat.mjs").is_file()


# ---- over HTTP ----


@pytest.fixture
def chat_url(app, base_url, hub):
    hub.jarvis = app.jarvis
    app.chat = hub
    return base_url


def test_http_send_and_poll(chat_url, app):
    code, body = call(
        chat_url + "/chat/send?clean=1",
        {
            "text": "誒我諗住聽日去圖書館。",
            "language": "yue",
            "target": {"kind": "jarvis"},
        },
    )
    assert code == 200 and json.loads(body)["question"] == "我諗住聽日去圖書館。"
    assert wait_for(lambda: not app.chat.events()["busy"])
    code, body = call(chat_url + "/chat/events?after=0&chat=&wait=0")
    snap = json.loads(body)
    assert code == 200 and [e["kind"] for e in snap["events"]] == [
        "user",
        "text",
        "done",
    ]


def test_http_options(chat_url, folders):
    code, body = call(chat_url + "/chat/options")
    opts = json.loads(body)
    assert code == 200 and opts["jarvis"]["models"] == ["fake-model", "other-model"]
    assert opts["claude"]["folders"][0] == str(folders)


def test_http_errors(chat_url, folders):
    code, body = call(
        chat_url + "/chat/send",
        {"text": "hi", "target": {"kind": "claude", "mode": "bypassPermissions"}},
    )
    assert code == 400 and json.loads(body)["code"] == "bad_target"
    code, body = call(chat_url + "/chat/answer", {"id": "nope", "allow": True})
    assert code == 409 and json.loads(body)["code"] == "no_approval"
    code, _ = call(
        chat_url + "/chat/answer", {"id": "x", "allow": True, "answers": {"q": 1}}
    )
    assert code == 400
    code, _ = call(chat_url + "/chat/events?after=0", token="wrong")
    assert code == 403


def test_http_off_when_no_hub(base_url, app):
    code, body = call(base_url + "/chat/send", {"text": "hi"})
    assert code == 503 and json.loads(body)["code"] == "ask_off"
