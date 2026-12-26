"""What was asked in Koi goes from the traces after 30 days, and nothing else."""

from __future__ import annotations

import sqlite3
import threading

import pytest

from openjarvis.core.types import StepType, Trace, TraceStep
from openjarvis.traces import koi
from openjarvis.traces.store import TraceStore

DAY = 86400
NOW = 1_800_000_000.0


@pytest.fixture
def store(tmp_path):
    s = TraceStore(tmp_path / "traces.db")
    yield s
    s.close()


def _save(store: TraceStore, words: str, days_ago: float, **metadata) -> Trace:
    at = NOW - days_ago * DAY
    trace = Trace(
        query=words,
        agent="orchestrator",
        result=f"answer {words}",
        started_at=at,
        ended_at=at + 5,
        metadata=metadata,
        steps=[
            TraceStep(
                step_type=StepType.TOOL_CALL,
                timestamp=at,
                output={"result": f"found {words}"},
            )
        ],
    )
    store.save(trace)
    return trace


def _clean(store: TraceStore) -> int:
    return koi.KoiTraceCleanUp(store, clock=lambda: NOW).run_once()


def _left(store: TraceStore) -> set[str]:
    return {trace.query for trace in store.list_traces()}


HERS = {"from": "koi"}


def test_hers_go_after_30_days(store):
    _save(store, "old", 30.01, **HERS)
    _save(store, "older", 400, **HERS)
    young = _save(store, "young", 29.99, **HERS)

    assert _clean(store) == 2

    assert _left(store) == {"young"}
    assert store.get(young.trace_id).steps[0].output == {"result": "found young"}
    assert store._fetchall("SELECT COUNT(*) FROM trace_steps") == [(1,)]
    assert _clean(store) == 0


def test_no_other_trace_goes_however_old(store):
    _save(store, "terminal", 400)
    _save(store, "chat", 400, chat_id="a")
    _save(store, "chat that says koi too", 400, chat_id="a", **HERS)
    _save(store, "koi", 400)
    _save(store, "elsewhere", 400, source="koi")
    _save(store, "not json", 400, score=float("nan"))
    _save(store, "hers", 400, **HERS)

    assert _clean(store) == 1

    assert "hers" not in _left(store)
    assert store.count() == 6


def test_nothing_of_hers_is_left_in_the_file(store, tmp_path):
    _save(store, "zebracorn", 31, **HERS)
    _save(store, "yakbird", 1, **HERS)

    _clean(store)

    left = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    assert b"zebracorn" not in left
    assert b"yakbird" in left
    assert store.search("zebracorn") == []
    assert len(store.search("yakbird")) == 1


def test_a_failure_removes_nothing_and_is_tried_again(store):
    _save(store, "old", 31, **HERS)
    other = sqlite3.connect(store._db_path, isolation_level=None)
    store._conn.execute("PRAGMA busy_timeout = 1")
    other.execute("BEGIN IMMEDIATE")
    try:
        assert _clean(store) == 0
        assert _left(store) == {"old"}
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert _clean(store) == 1


def test_it_looks_again_and_again_until_stopped(monkeypatch):
    monkeypatch.setattr(koi, "FIRST_WAIT", 0.0)
    monkeypatch.setattr(koi, "CHECK_EVERY", 0.01)
    looked = threading.Semaphore(0)

    class Traces:
        def forget_koi(self, before: float) -> int:
            looked.release()
            return 0

    clean_up = koi.KoiTraceCleanUp(Traces())
    clean_up.start()
    assert looked.acquire(timeout=5) and looked.acquire(timeout=5)
    clean_up.stop()
    clean_up._thread.join(5)
    assert not clean_up._thread.is_alive()
