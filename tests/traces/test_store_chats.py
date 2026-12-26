"""The traces of a dashboard chat go when the chat is deleted."""

from __future__ import annotations

import sqlite3
import time

import pytest

from openjarvis.core.types import StepType, Trace, TraceStep
from openjarvis.traces.store import TraceStore


@pytest.fixture
def store(tmp_path):
    s = TraceStore(tmp_path / "traces.db")
    yield s
    s.close()


def _trace(words: str, chat: str = "") -> Trace:
    return Trace(
        query=f"question {words}",
        agent="orchestrator",
        result=f"answer {words}",
        metadata={"chat_id": chat} if chat else {},
        messages=[{"role": "user", "content": f"history {words}"}],
        steps=[
            TraceStep(
                step_type=StepType.TOOL_CALL,
                timestamp=1.0,
                input={"tool": "file_read", "path": f"path {words}"},
                output={"result": f"found {words}"},
            )
        ],
    )


def _on_disk(path) -> bytes:
    return b"".join(
        file.read_bytes() for file in path.parent.iterdir() if file.is_file()
    )


def test_a_chats_traces_go_with_their_steps(store):
    store.save(_trace("zebra", chat="a"))
    store.save(_trace("yak", chat="a"))
    kept = [_trace("gnu", chat="b"), _trace("koi")]
    for trace in kept:
        store.save(trace)

    assert store.forget_chats(["a"]) == 2

    assert sorted(t.query for t in store.list_traces()) == [
        "question gnu",
        "question koi",
    ]
    assert [t.steps[0].output["result"] for t in map(store.get, _ids(kept))] == [
        "found gnu",
        "found koi",
    ]
    steps = store._fetchall("SELECT COUNT(*) FROM trace_steps")
    assert steps == [(2,)]


def _ids(traces: list[Trace]) -> list[str]:
    return [trace.trace_id for trace in traces]


def test_nothing_of_a_deleted_trace_is_left_in_the_file(store, tmp_path):
    store.save(_trace("zebracorn", chat="a"))
    store.save(_trace("yakbird", chat="b"))
    assert b"zebracorn" in _on_disk(tmp_path / "traces.db")

    store.forget_chats(["a"])

    assert store.search("zebracorn") == []
    assert [found["query"] for found in store.search("yakbird")] == ["question yakbird"]
    left = _on_disk(tmp_path / "traces.db")
    assert b"zebracorn" not in left
    assert b"yakbird" in left


def test_traces_without_a_chat_are_never_removed(store):
    store.save(_trace("koi"))

    assert store.forget_chats(["", "a"]) == 0
    assert store.forget_chats([]) == 0

    assert store.count() == 1


def test_many_chats_at_once(store):
    for number in range(1200):
        store.save(_trace(str(number), chat=f"chat-{number}"))

    assert store.forget_chats(f"chat-{number}" for number in range(1100)) == 1100

    assert store.count() == 100


def test_the_chat_is_read_back_with_the_trace(store):
    trace = _trace("zebra", chat="a")
    store.save(trace)

    assert store.get(trace.trace_id).metadata == {"chat_id": "a"}
    assert store.get(trace.trace_id).messages == trace.messages


def test_a_new_file_has_no_traces_from_before(store, tmp_path):
    assert store.chats_since() == 0
    store.close()

    again = TraceStore(tmp_path / "traces.db")
    assert again.chats_since() == 0
    again.close()


def _older_file(path, rows: int) -> None:
    """A traces file as Jarvis made it before traces said which chat they are from."""
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE traces (
            id INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT NOT NULL UNIQUE,
            query TEXT NOT NULL DEFAULT '', agent TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '', engine TEXT NOT NULL DEFAULT '',
            result TEXT NOT NULL DEFAULT '', outcome TEXT, feedback REAL,
            started_at REAL NOT NULL DEFAULT 0.0, ended_at REAL NOT NULL DEFAULT 0.0,
            total_tokens INTEGER NOT NULL DEFAULT 0,
            total_latency_seconds REAL NOT NULL DEFAULT 0.0,
            metadata TEXT NOT NULL DEFAULT '{}', messages TEXT NOT NULL DEFAULT '[]'
        )"""
    )
    for number in range(rows):
        conn.execute(
            "INSERT INTO traces (trace_id, query, result) VALUES (?, ?, ?)",
            (f"old-{number}", "an older question", "an older answer"),
        )
    conn.commit()
    conn.close()


def test_an_older_file_keeps_its_traces_and_says_since_when_chats_are_noted(tmp_path):
    _older_file(tmp_path / "traces.db", rows=2)
    before = time.time()

    store = TraceStore(tmp_path / "traces.db")
    since = store.chats_since()
    store.save(_trace("zebra", chat="a"))
    store.forget_chats(["a"])

    assert before <= since <= time.time()
    assert sorted(t.trace_id for t in store.list_traces()) == ["old-0", "old-1"]
    assert store.get("old-0").query == "an older question"
    store.close()

    again = TraceStore(tmp_path / "traces.db")
    assert again.chats_since() == since
    again.close()


def test_an_older_file_without_traces_has_none_from_before(tmp_path):
    _older_file(tmp_path / "traces.db", rows=0)

    store = TraceStore(tmp_path / "traces.db")

    assert store.chats_since() == 0
    store.close()
