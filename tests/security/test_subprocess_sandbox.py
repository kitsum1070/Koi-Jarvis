"""Tests for subprocess sandbox — secure process execution."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from openjarvis.core import get_python_executable
from openjarvis.security.subprocess_sandbox import (
    build_safe_env,
    kill_process_tree,
    run_sandboxed,
)

# ---------------------------------------------------------------------------
# build_safe_env tests
# ---------------------------------------------------------------------------


class TestBuildSafeEnv:
    def test_only_safe_vars_included(self) -> None:
        env = build_safe_env()
        # All keys should be from the safe set
        safe_keys = {
            "PATH",
            "HOME",
            "USER",
            "LANG",
            "TERM",
            "SHELL",
            "LC_ALL",
            "LC_CTYPE",
            "TMPDIR",
            "TZ",
        }
        if sys.platform == "win32":
            safe_keys |= {
                "SYSTEMROOT",
                "COMSPEC",
                "PATHEXT",
                "TEMP",
                "TMP",
                "USERPROFILE",
            }
        for key in env:
            assert key in safe_keys

    def test_passthrough_works(self) -> None:
        os.environ["MY_CUSTOM_VAR_FOR_TEST"] = "hello"
        try:
            env = build_safe_env(passthrough=["MY_CUSTOM_VAR_FOR_TEST"])
            assert env.get("MY_CUSTOM_VAR_FOR_TEST") == "hello"
        finally:
            del os.environ["MY_CUSTOM_VAR_FOR_TEST"]

    def test_extra_vars_added(self) -> None:
        env = build_safe_env(extra={"FOO": "bar", "BAZ": "qux"})
        assert env["FOO"] == "bar"
        assert env["BAZ"] == "qux"

    def test_unknown_env_var_excluded(self) -> None:
        os.environ["SUPER_SECRET_KEY_XYZ"] = "secret"
        try:
            env = build_safe_env()
            assert "SUPER_SECRET_KEY_XYZ" not in env
        finally:
            del os.environ["SUPER_SECRET_KEY_XYZ"]


# ---------------------------------------------------------------------------
# run_sandboxed tests
# ---------------------------------------------------------------------------


def _python(code: str) -> str:
    """Return a command that runs *code* in both sh and cmd.exe."""
    assert '"' not in code
    return f'"{get_python_executable()}" -c "{code}"'


class TestRunSandboxed:
    def test_simple_echo(self) -> None:
        result = run_sandboxed("echo hello", timeout=10.0)
        assert result.returncode == 0
        assert "hello" in result.stdout
        assert not result.timed_out
        assert not result.killed

    def test_timeout_kills_process(self) -> None:
        result = run_sandboxed(_python("import time; time.sleep(60)"), timeout=1.0)
        assert result.timed_out
        assert result.killed
        assert result.returncode == -1

    def test_timeout_kills_child_processes(self, tmp_path: Path) -> None:
        started, survived = tmp_path / "started", tmp_path / "survived"
        child = tmp_path / "child.py"
        child.write_text(
            "import pathlib, time\n"
            f"pathlib.Path({str(started)!r}).touch()\n"
            "time.sleep(6)\n"
            f"pathlib.Path({str(survived)!r}).touch()\n"
        )
        parent = tmp_path / "parent.py"
        parent.write_text(
            "import subprocess, sys\n"
            f"subprocess.run([sys.executable, {str(child)!r}])\n"
        )

        result = run_sandboxed(f'"{get_python_executable()}" "{parent}"', timeout=3.0)

        assert result.timed_out
        assert started.exists()
        time.sleep(4)
        assert not survived.exists()

    def test_working_dir(self, tmp_path: Path) -> None:
        result = run_sandboxed(
            _python("import os; print(os.getcwd())"),
            working_dir=str(tmp_path),
            timeout=10.0,
        )
        assert result.returncode == 0
        assert Path(result.stdout.strip()).samefile(tmp_path)

    def test_env_isolation(self) -> None:
        os.environ["TEST_SECRET"] = "super_secret_value"
        try:
            result = run_sandboxed(
                _python("import os; print(os.environ.get('TEST_SECRET'))"),
                timeout=10.0,
            )
            assert result.returncode == 0
            assert result.stdout.strip() == "None"
        finally:
            del os.environ["TEST_SECRET"]

    def test_output_truncation(self) -> None:
        # Generate output larger than max_output_bytes
        result = run_sandboxed(
            _python("print('A' * 200)"),
            timeout=10.0,
            max_output_bytes=50,
        )
        assert result.returncode == 0
        assert result.stdout == "A" * 50

    def test_non_zero_exit_code(self) -> None:
        result = run_sandboxed("exit 42", timeout=10.0)
        assert result.returncode == 42
        assert not result.timed_out


# ---------------------------------------------------------------------------
# kill_process_tree tests
# ---------------------------------------------------------------------------


class TestKillProcessTree:
    def test_no_crash_on_nonexistent_pid(self) -> None:
        # Should not raise on a PID that doesn't exist
        kill_process_tree(999999999)

    def test_stops_a_running_process(self) -> None:
        proc = subprocess.Popen(
            [get_python_executable(), "-c", "import time; time.sleep(60)"],
            start_new_session=sys.platform != "win32",
        )
        kill_process_tree(proc.pid)
        assert proc.wait(timeout=10) != 0
