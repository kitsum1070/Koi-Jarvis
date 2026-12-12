"""Quick checks run after commits are applied.

The same checks can run once before anything is applied, so failures that
were already there (for example a test that depends on the local machine)
are not blamed on the upstream commits.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from upstream_sync.gitutil import run_process

PYTEST_NO_TESTS = 5
ALREADY_FAILING = "*"
_PYTEST_RE = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.MULTILINE)
_RUFF_RE = re.compile(r"^(.+?):\d+:\d+: ([A-Z]+\d+)", re.MULTILINE)


@dataclass
class StepResult:
    name: str
    status: str  # passed, failed, unavailable, skipped
    returncode: int | None = None
    seconds: float = 0.0
    output: str = ""
    failures: list[str] = field(default_factory=list)


@dataclass
class VerifyResult:
    status: str  # passed, failed, not_run
    steps: list[StepResult] = field(default_factory=list)
    python_files: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if not self.steps:
            return "No checks were needed."
        return "; ".join(f"{s.name}: {s.status}" for s in self.steps)

    def known_failures(self) -> dict[str, set[str]]:
        """Failures to tolerate in a later run of the same checks."""
        known: dict[str, set[str]] = {}
        for step in self.steps:
            if step.status == "failed":
                known[step.name] = set(step.failures) or {ALREADY_FAILING}
        return known


def failure_keys(output: str) -> list[str]:
    """Pick test ids and lint codes out of pytest or ruff output."""
    keys = [m.group(1) for m in _PYTEST_RE.finditer(output)]
    keys += [
        f"{m.group(1).replace(os.sep, '/')}:{m.group(2)}"
        for m in _RUFF_RE.finditer(output)
    ]
    return sorted(set(keys))


def _test_index(repo: Path) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    tests = repo / "tests"
    if not tests.is_dir():
        return index
    for root, dirs, files in os.walk(tests):
        dirs[:] = [d for d in dirs if not d.startswith((".", "__"))]
        for name in files:
            if name.startswith("test_") and name.endswith(".py"):
                rel = (Path(root) / name).relative_to(repo).as_posix()
                index.setdefault(name, []).append(rel)
    return index


def select_targets(
    repo: Path, changed: Sequence[str], max_tests: int
) -> tuple[list[str], list[str]]:
    """Return (Python files to lint, test files to run) for the changed files."""
    python_files = sorted(
        f for f in set(changed) if f.endswith(".py") and (repo / f).is_file()
    )
    index = _test_index(repo)
    tests: list[str] = []
    for f in python_files:
        name = f.rsplit("/", 1)[-1]
        if f.startswith("tests/") and name.startswith("test_"):
            tests.append(f)
        elif name != "__init__.py" and not name.startswith("test_"):
            tests.extend(index.get(f"test_{name}", []))
    unique = sorted(dict.fromkeys(tests))
    return python_files, unique[:max_tests]


def _expand(argv: Sequence[str], values: dict[str, list[str]]) -> list[str]:
    out: list[str] = []
    for arg in argv:
        if arg in ("{python_files}", "{test_files}"):
            out.extend(values[arg.strip("{}")])
        else:
            out.append(arg.replace("{python}", values["python"][0]))
    return out


def _looks_unavailable(
    cmd: Sequence[str], result: subprocess.CompletedProcess[str]
) -> bool:
    """True when ``python -m <tool>`` failed because the tool is not installed."""
    if result.returncode == 0 or "-m" not in cmd[:-1]:
        return False
    module = cmd[list(cmd).index("-m") + 1]
    text = (result.stderr or "") + (result.stdout or "")
    return f"No module named {module}" in text


def _tail(text: str, lines: int = 40) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def run_verification(
    repo: Path,
    changed: Sequence[str],
    cfg: dict[str, Any],
    python: str = sys.executable,
    known: dict[str, set[str]] | None = None,
) -> VerifyResult:
    """Run the configured checks for the changed files.

    ``known`` holds failures seen before the commits were applied; a step whose
    failures are all in it counts as passed.
    """
    vcfg = cfg["verify"]
    python_files, test_files = select_targets(repo, changed, vcfg["max_test_files"])
    result = VerifyResult("not_run", python_files=python_files, test_files=test_files)
    if not vcfg.get("enabled", True):
        result.steps.append(StepResult("verification", "skipped", output="Turned off."))
        return result

    values = {
        "python": [python],
        "python_files": python_files,
        "test_files": test_files,
    }
    deadline = time.monotonic() + vcfg["timeout_seconds"]
    for step in vcfg["steps"]:
        name = step.get("name", "check")
        needs = step.get("needs", "always")
        if needs != "always" and not values.get(needs):
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            result.steps.append(
                StepResult(name, "failed", output="Time limit reached.")
            )
            break
        outcome = _run_step(repo, step, values, remaining)
        if outcome.status == "passed" and outcome.returncode == PYTEST_NO_TESTS:
            outcome.output = "No tests collected."
        if outcome.status == "failed" and known and name in known:
            before = known[name]
            new = set(outcome.failures) - before
            if ALREADY_FAILING in before or (outcome.failures and not new):
                outcome.status = "passed"
                outcome.output = (
                    "Only failures that were already there before this run:\n"
                    + outcome.output
                )
        result.steps.append(outcome)

    statuses = {s.status for s in result.steps}
    if "failed" in statuses:
        result.status = "failed"
    elif "passed" in statuses:
        result.status = "passed"
    return result


def _run_step(
    repo: Path, step: dict[str, Any], values: dict[str, list[str]], timeout: float
) -> StepResult:
    name = step.get("name", "check")
    attempts = [step["argv"]]
    if step.get("fallback_argv"):
        attempts.append(step["fallback_argv"])
    last = StepResult(name, "unavailable", output="Command not found.")
    env = dict(os.environ)
    if (repo / "src").is_dir():
        # Import the code under test from this checkout, not an installed copy.
        parts = [str(repo / "src"), env.get("PYTHONPATH", "")]
        env["PYTHONPATH"] = os.pathsep.join(p for p in parts if p)
    for argv in attempts:
        cmd = _expand(argv, values)
        start = time.monotonic()
        try:
            proc = run_process(cmd, cwd=repo, timeout=timeout, env=env)
        except FileNotFoundError:
            last = StepResult(name, "unavailable", output=f"{cmd[0]} not found.")
            continue
        except subprocess.TimeoutExpired as exc:
            output = exc.stdout if isinstance(exc.stdout, str) else ""
            return StepResult(
                name,
                "failed",
                None,
                time.monotonic() - start,
                _tail(output) + f"\nTimed out after {int(timeout)} s.",
            )
        seconds = time.monotonic() - start
        stdout, stderr = proc.stdout or "", proc.stderr or ""
        output = (_tail(stdout, 30) + "\n" + _tail(stderr, 8)).strip()
        if _looks_unavailable(cmd, proc):
            last = StepResult(name, "unavailable", proc.returncode, seconds, output)
            continue
        ok = proc.returncode == 0 or (
            name == "pytest" and proc.returncode == PYTEST_NO_TESTS
        )
        return StepResult(
            name,
            "passed" if ok else "failed",
            proc.returncode,
            seconds,
            output,
            [] if ok else failure_keys(stdout + "\n" + stderr),
        )
    return last
