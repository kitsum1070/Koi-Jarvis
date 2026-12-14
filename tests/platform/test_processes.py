"""Process helpers, with a fake psutil so PID reuse can be simulated."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import types

import pytest

from openjarvis.platform import processes as proc_util


class FakeProcess:
    def __init__(self, pid, *, name="python.exe", created=100.0, running=True):
        self.pid = pid
        self._name = name
        self._created = created
        self._running = running
        self.children_list = []
        self.events = []

    def is_running(self):
        return self._running

    def create_time(self):
        return self._created

    def name(self):
        return self._name

    def children(self, recursive=False):
        assert recursive
        return self.children_list

    def terminate(self):
        self.events.append("terminate")

    def kill(self):
        self.events.append("kill")


@pytest.fixture
def psutil(monkeypatch):
    table = {}

    class NoSuchProcess(Exception):
        pass

    def process(pid):
        if pid not in table:
            raise NoSuchProcess(pid)
        return table[pid]

    module = types.SimpleNamespace(
        Process=process,
        NoSuchProcess=NoSuchProcess,
        survivors=[],
        waited=[],
    )

    def wait_procs(procs, timeout):
        module.waited.append((list(procs), timeout))
        return [], list(module.survivors)

    module.wait_procs = wait_procs
    module.table = table
    monkeypatch.setitem(sys.modules, "psutil", module)
    return module


def test_port_open_sees_a_listening_socket():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert proc_util.port_open(port)
    assert not proc_util.port_open(port, timeout=0.2)


def test_record_round_trip(tmp_path):
    record = proc_util.ProcessRecord(tmp_path / "state" / "music.json")
    assert record.read() is None
    record.write({"pid": 7, "create_time": 1.5})
    assert record.read() == {"pid": 7, "create_time": 1.5}
    assert not list(record.path.parent.glob("*.tmp"))
    record.clear()
    record.clear()
    assert record.read() is None


def test_record_ignores_damaged_files(tmp_path):
    path = tmp_path / "r.json"
    record = proc_util.ProcessRecord(path)
    path.write_text("{not json", encoding="utf-8")
    assert record.read() is None
    path.write_text("[1, 2]", encoding="utf-8")
    assert record.read() is None


def test_process_create_time(psutil):
    psutil.table[5] = FakeProcess(5, created=42.0)
    assert proc_util.process_create_time(5) == 42.0
    assert proc_util.process_create_time(6) is None


def test_process_create_time_of_this_process_is_real():
    pytest.importorskip("psutil")
    assert proc_util.process_create_time(os.getpid()) > 0


@pytest.mark.parametrize(
    ("record", "hint", "expected"),
    [
        ({"pid": 5, "create_time": 100.0}, "", True),
        ({"pid": 5, "create_time": 101.5}, "python", True),
        ({"pid": 5}, "PYTHON", True),
        ({"pid": 5, "create_time": 200.0}, "", False),
        ({"pid": 5, "create_time": 100.0}, "mpv", False),
        ({"pid": 9, "create_time": 100.0}, "", False),
        ({"pid": 0}, "", False),
        ({"pid": "5"}, "", False),
        ({}, "", False),
    ],
)
def test_matches_record_guards_against_pid_reuse(psutil, record, hint, expected):
    psutil.table[5] = FakeProcess(5, name="python.exe", created=100.0)
    assert proc_util.matches_record(record, hint) is expected


def test_matches_record_rejects_a_stopped_process(psutil):
    psutil.table[5] = FakeProcess(5, running=False)
    assert not proc_util.matches_record({"pid": 5})


def test_terminate_tree_ends_children_first_and_kills_survivors(psutil):
    root = FakeProcess(5)
    child = FakeProcess(6)
    root.children_list = [child]
    psutil.table[5] = root
    psutil.survivors = [child]
    assert proc_util.terminate_tree(5, timeout=1.0) is True
    assert psutil.waited == [([child, root], 1.0)]
    assert child.events == ["terminate", "kill"]
    assert root.events == ["terminate"]


def test_terminate_tree_reports_a_missing_process(psutil):
    assert proc_util.terminate_tree(99) is False


def test_terminate_tree_still_ends_the_root_when_children_fail(psutil):
    root = FakeProcess(5)

    def broken(recursive=False):
        raise PermissionError("denied")

    root.children = broken
    psutil.table[5] = root
    assert proc_util.terminate_tree(5)
    assert root.events == ["terminate"]


class FakePopen:
    def __init__(self, waits, *, done=False):
        self.pid = 123
        self._waits = list(waits)
        self._done = done
        self.events = []

    def poll(self):
        return 0 if self._done else None

    def terminate(self):
        self.events.append("terminate")

    def kill(self):
        self.events.append("kill")

    def wait(self, timeout):
        self.events.append("wait")
        outcome = self._waits.pop(0)
        if outcome:
            raise outcome


def test_stop_popen_leaves_a_finished_process_alone():
    proc = FakePopen([], done=True)
    proc_util.stop_popen(proc)
    assert proc.events == []


def test_stop_popen_terminates_then_kills():
    proc = FakePopen([None])
    proc_util.stop_popen(proc)
    assert proc.events == ["terminate", "wait"]
    stubborn = FakePopen([subprocess.TimeoutExpired("x", 1), None])
    proc_util.stop_popen(stubborn)
    assert stubborn.events == ["terminate", "wait", "kill", "wait"]


def test_stop_popen_warns_when_kill_does_not_work(caplog):
    timeout = subprocess.TimeoutExpired("x", 1)
    proc = FakePopen([timeout, timeout])
    proc_util.stop_popen(proc)
    assert "did not exit after kill" in caplog.text


def test_stop_popen_on_a_real_child():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    proc_util.stop_popen(child, timeout=5)
    assert child.poll() is not None


def test_binding_is_skipped_off_windows(monkeypatch):
    monkeypatch.setattr(proc_util, "IS_WINDOWS", False)
    assert proc_util.bind_to_this_process(os.getpid()) is False


@pytest.mark.skipif(sys.platform != "win32", reason="Job Objects are Windows only")
def test_a_real_child_can_join_the_job():
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        creationflags=proc_util.hidden_flags(),
    )
    try:
        assert proc_util.bind_to_this_process(child.pid) is True
    finally:
        proc_util.stop_popen(child, timeout=5)
