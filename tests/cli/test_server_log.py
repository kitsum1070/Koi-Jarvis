"""Tests for the background server's log (``openjarvis.cli.server_log``)."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import textwrap
import threading
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.cli.server_log import (
    HealthCheckFilter,
    RotatingLogFile,
    TimestampedStream,
)

_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}(?: |$)")
_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)


def _access_record(path: str, status: int = 200) -> logging.LogRecord:
    """A record shaped like the one Uvicorn's HTTP protocols log per request."""
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:50000", "GET", path, "1.1", status),
        None,
    )


def _open_sink(path: Path, **kwargs) -> RotatingLogFile:
    return RotatingLogFile(path, os.open(path, _FLAGS, 0o600), **kwargs)


def _run(script: str, *args: str, stdout=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script), *args],
        stdout=stdout if stdout is not None else subprocess.PIPE,
        stderr=stdout if stdout is not None else subprocess.STDOUT,
        timeout=120,
        check=False,
    )


class TestHealthCheckFilter:
    def test_drops_health_probes_only(self) -> None:
        keep = HealthCheckFilter().filter
        assert not keep(_access_record("/health"))
        assert not keep(_access_record("/health?probe=1"))
        assert not keep(_access_record("/health", status=503))
        assert keep(_access_record("/v1/models"))
        assert keep(_access_record("/healthz"))
        assert keep(_access_record("/v1/speech/health"))
        assert keep(_access_record("/v1/health/report"))

    def test_keeps_other_messages(self) -> None:
        record = logging.LogRecord(
            "uvicorn.error", logging.INFO, __file__, 1, "GET /health is up", (), None
        )
        assert HealthCheckFilter().filter(record)


class TestTimestampedStream:
    def test_each_complete_line_gets_a_timestamp(self, tmp_path: Path) -> None:
        log = tmp_path / "server.log"
        sink = _open_sink(log)
        stream = TimestampedStream(sink)
        try:
            print("first", file=stream)
            stream.write("second\nthird")
            assert log.read_text(encoding="utf-8").splitlines()[-1].endswith("second")
            stream.write(" continued\r\n\n")
            print("unicode ✓", file=stream)
            stream.write("unfinished")
            stream.drain()
        finally:
            os.close(sink.fd)
        lines = log.read_text(encoding="utf-8").splitlines()
        assert all(_STAMP.match(line) for line in lines), lines
        bodies = [_STAMP.sub("", line) for line in lines]
        assert bodies == [
            "first",
            "second",
            "third continued",
            "",
            "unicode ✓",
            "unfinished",
        ]

    def test_threads_do_not_splice_lines(self, tmp_path: Path) -> None:
        log = tmp_path / "server.log"
        sink = _open_sink(log)
        stream = TimestampedStream(sink)
        started = threading.Event()
        try:
            stream.write("main ")

            def other() -> None:
                stream.write("other ")
                started.set()
                stream.write("thread\n")

            worker = threading.Thread(target=other)
            worker.start()
            started.wait(5)
            worker.join(5)
            stream.write("thread\n")
        finally:
            os.close(sink.fd)
        bodies = [_STAMP.sub("", line) for line in log.read_text().splitlines()]
        assert bodies == ["other thread", "main thread"]

    def test_behaves_like_a_text_stream(self, tmp_path: Path) -> None:
        sink = _open_sink(tmp_path / "server.log")
        stream = TimestampedStream(sink)
        try:
            assert stream.writable() and not stream.isatty()
            assert stream.encoding == "utf-8"
            assert stream.fileno() == sink.fd
            # click detects binary streams by whether they accept bytes.
            with pytest.raises(TypeError):
                stream.write(b"bytes")  # type: ignore[arg-type]
        finally:
            os.close(sink.fd)


class TestRotation:
    def test_size_stays_bounded_with_numbered_copies(self, tmp_path: Path) -> None:
        log = tmp_path / "server.log"
        sink = _open_sink(log, max_bytes=2048, backup_count=2)
        stream = TimestampedStream(sink)
        try:
            for index in range(300):
                print(f"line {index:04d} " + "x" * 40, file=stream)
        finally:
            os.close(sink.fd)
        assert log.stat().st_size <= 2048
        assert (tmp_path / "server.log.1").stat().st_size <= 2048
        assert (tmp_path / "server.log.2").exists()
        assert not (tmp_path / "server.log.3").exists()
        # The newest copy continues exactly where the live file starts.
        newest = (tmp_path / "server.log.1").read_text().splitlines()
        live = log.read_text().splitlines()
        last_copied = int(newest[-1].split("line ")[1][:4])
        first_live = int(live[0].split("line ")[1][:4])
        assert first_live == last_copied + 1
        assert "line 0299" in live[-1]

    def test_existing_large_log_is_moved_to_the_first_copy(
        self, tmp_path: Path
    ) -> None:
        log = tmp_path / "server.log"
        old = b"".join(b"old line %d\n" % i for i in range(500))
        log.write_bytes(old)
        sink = _open_sink(log, max_bytes=1024, backup_count=3)
        try:
            sink.rotate_if_full()
        finally:
            os.close(sink.fd)
        assert (tmp_path / "server.log.1").read_bytes() == old
        assert log.read_bytes() == b""

    def test_failed_copy_keeps_the_log(self, tmp_path: Path) -> None:
        log = tmp_path / "server.log"
        sink = _open_sink(log, max_bytes=64, backup_count=1)
        try:
            os.write(sink.fd, b"x" * 100)
            with patch(
                "openjarvis.cli.server_log.shutil.copyfile", side_effect=OSError
            ):
                sink.write(b"more\n")
        finally:
            os.close(sink.fd)
        assert log.read_bytes() == b"x" * 100 + b"more\n"


def test_log_survives_a_handle_held_by_the_launching_process(tmp_path: Path) -> None:
    """The venv launcher keeps the log open; rotation must still work."""
    log = tmp_path / "server.log"
    old = b"".join(b"previous run line %d\n" % i for i in range(400))
    log.write_bytes(old)
    script = """
        import sys
        from pathlib import Path
        from openjarvis.cli import server_log

        server_log.install(Path(sys.argv[1]), max_bytes=4096, backup_count=2)
        print("new run")
        for index in range(200):
            print(f"line {index:03d} " + "y" * 40)
    """
    # Like `jarvis start`, pass the log as stdout and stderr and keep it open.
    with open(log, "a") as held:
        result = _run(script, str(log), stdout=held)
        assert result.returncode == 0, log.read_text()
        assert log.stat().st_size <= 4096
        live = log.read_text().splitlines()
        assert all(_STAMP.match(line) for line in live), live[:3]
        assert "line 199" in live[-1]
        assert (tmp_path / "server.log.1").exists()
        assert (tmp_path / "server.log.2").exists()
        assert not (tmp_path / "server.log.3").exists()


def test_previous_run_is_kept_as_the_first_copy(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    old = b"".join(b"previous run line %d\n" % i for i in range(400))
    log.write_bytes(old)
    script = """
        import sys
        from pathlib import Path
        from openjarvis.cli import server_log

        server_log.install(Path(sys.argv[1]), max_bytes=4096)
        print("new run")
    """
    with open(log, "a") as held:
        result = _run(script, str(log), stdout=held)
    assert result.returncode == 0, log.read_text()
    assert (tmp_path / "server.log.1").read_bytes() == old
    assert [_STAMP.sub("", line) for line in log.read_text().splitlines()] == [
        "new run"
    ]


def test_real_server_output_is_timestamped_without_health_probes(
    tmp_path: Path,
) -> None:
    log = tmp_path / "server.log"
    script = """
        import os
        import sys
        import threading
        import time
        import urllib.request
        import warnings
        from pathlib import Path

        from openjarvis.cli import server_log

        server_log.install(Path(sys.argv[1]))

        import click
        import uvicorn
        from rich.console import Console


        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})


        config = uvicorn.Config(
            app, host="127.0.0.1", port=0, log_level="info", lifespan="off"
        )
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run)
        thread.start()
        deadline = time.monotonic() + 60
        while not server.started:
            if time.monotonic() > deadline or not thread.is_alive():
                raise SystemExit("the test server did not start")
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        for path in (
            "/health", "/v1/models", "/health?probe=1", "/healthz",
            "/v1/speech/health", "/health",
        ):
            urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=30).read()
        server.should_exit = True
        thread.join(60)
        print("plain print")
        click.echo("click echo")
        Console().print("rich console")
        warnings.warn("a python warning")
        os.write(1, b"native line" + os.linesep.encode())
        print("no newline at exit", end="")
    """
    with open(log, "a") as held:
        result = _run(script, str(log), stdout=held)
    text = log.read_text(encoding="utf-8")
    assert result.returncode == 0, text
    lines = text.splitlines()

    assert '"GET /v1/models HTTP/1.1" 200' in text
    assert '"GET /healthz HTTP/1.1" 200' in text
    assert '"GET /v1/speech/health HTTP/1.1" 200' in text
    assert '"GET /health HTTP/1.1"' not in text
    assert "/health?probe=1" not in text
    for expected in (
        "Uvicorn running on",
        "plain print",
        "click echo",
        "rich console",
        "a python warning",
        "no newline at exit",
    ):
        matches = [line for line in lines if expected in line]
        assert matches, (expected, text)
        assert all(_STAMP.match(line) for line in matches), matches
    # Output written below Python's streams still reaches the log.
    assert "native line" in lines


def test_module_runs_the_jarvis_command_line(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    with open(log, "a") as held:
        result = subprocess.run(
            [sys.executable, "-m", "openjarvis.cli.server_log", str(log), "--version"],
            stdout=held,
            stderr=held,
            timeout=120,
            check=False,
        )
    text = log.read_text(encoding="utf-8")
    assert result.returncode == 0, text
    assert "RuntimeWarning" not in text
    version_lines = [line for line in text.splitlines() if "version" in line]
    assert version_lines and all(_STAMP.match(line) for line in version_lines), text


def test_command_still_runs_when_the_log_cannot_be_opened(tmp_path: Path) -> None:
    fallback = tmp_path / "plain.log"
    unusable = tmp_path / "server.log"
    unusable.mkdir()
    with open(fallback, "a") as held:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "openjarvis.cli.server_log",
                str(unusable),
                "--version",
            ],
            stdout=held,
            stderr=held,
            timeout=120,
            check=False,
        )
    text = fallback.read_text(encoding="utf-8")
    assert result.returncode == 0, text
    assert "Could not set up the rotating server log" in text
    assert "version" in text


def test_start_runs_serve_through_the_log_runner(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    with (
        patch("openjarvis.cli.daemon_cmd._read_pid", return_value=None),
        patch("openjarvis.cli.daemon_cmd._read_pid_unlocked", return_value=None),
        patch("openjarvis.cli.daemon_cmd._state_lock", return_value=nullcontext()),
        patch("openjarvis.cli.daemon_cmd._write_pid_unlocked"),
        patch("openjarvis.cli.daemon_cmd.load_config"),
        patch("openjarvis.cli.daemon_cmd.DEFAULT_CONFIG_DIR", tmp_path),
        patch("openjarvis.cli.daemon_cmd._LOG_FILE", log),
        patch("openjarvis.cli.daemon_cmd.subprocess.Popen") as popen,
    ):
        popen.return_value = MagicMock(pid=4321)
        result = CliRunner().invoke(cli, ["start", "--port", "8123"])
    assert result.exit_code == 0, result.output
    command = popen.call_args.args[0]
    assert command[:5] == [
        sys.executable,
        "-m",
        "openjarvis.cli.server_log",
        str(log),
        "serve",
    ]
    assert command[5:] == ["--port", "8123"]
    # Output from before the log runner takes over still goes to the log.
    assert popen.call_args.kwargs["stdout"].name == str(log)
