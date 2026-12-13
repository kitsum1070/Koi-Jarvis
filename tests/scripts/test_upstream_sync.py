"""Tests for scripts/upstream_sync using throwaway git repositories.

Every repository lives under pytest's tmp_path, git runs with an isolated
global config, and the triage model is replaced by a small fake command.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from upstream_sync import baseline, config, report, sync, triage, verify  # noqa: E402
from upstream_sync.gitutil import CommitInfo, Git  # noqa: E402

pytestmark = pytest.mark.skipif(
    subprocess.run(["git", "--version"], capture_output=True).returncode != 0,
    reason="git is not installed",
)

FAKE_MODEL = r"""
import json, re, sys
from pathlib import Path

prompt = sys.stdin.read()
log = Path(__file__).with_name("model_calls.jsonl")
with log.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "chars": len(prompt)}) + "\n")
retry = "could not be used" in prompt
blocks = re.split(r"^### Commit \d+: ", prompt, flags=re.M)[1:]
out = []
for block in blocks:
    sha = re.match(r"sha=([0-9a-f]+)", block).group(1)
    if "[garbage]" in block or ("[flaky]" in block and not retry):
        continue
    apply = "[apply]" in block or "[flaky]" in block
    out.append({
        "sha": sha,
        "decision": "apply" if apply else "skip",
        "category": "bugfix" if apply else "docs",
        "benefit": "Fixes a problem \u2014 for you.",
        "risk": "low",
        "reason": "Looks useful." if apply else "Not needed.",
    })
text = json.dumps({"commits": out}) if out else "sorry, no JSON here"
print(json.dumps({"type": "result", "is_error": False, "result": text,
                  "usage": {"input_tokens": len(prompt) // 4, "output_tokens": 50},
                  "total_cost_usd": 0.001}))
"""

CHECK_SCRIPT = r"""
import pathlib, sys
bad = [p for p in pathlib.Path("src").rglob("*.py") if "BREAKS_TESTS" in p.read_text()]
for p in bad:
    print("FAILED " + p.as_posix())
sys.exit(1 if bad else 0)
"""


# Helpers --------------------------------------------------------------------


@pytest.fixture(autouse=True)
def isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Test User\n\temail = test@example.invalid\n"
        "[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.delenv("GIT_WORK_TREE", raising=False)


def git(repo: Path, *args: str, date: str | None = None) -> str:
    env = dict(os.environ)
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(repo: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def commit(repo: Path, message: str, files: dict[str, str], day: int) -> str:
    write(repo, files)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, date=f"2026-01-{day:02d}T12:00:00Z")
    return git(repo, "rev-parse", "HEAD")


BASE_FILES = {
    "README.md": "# App\n",
    "src/app/core.py": "def core():\n    return 1\n",
    "src/app/util.py": "def util():\n    return 'a'\n",
    "src/app/settings.py": "NAME = 'app'\nPORT = 8000\n",
    "tests/test_util.py": "def test_util():\n    assert True\n",
}


def make_upstream(tmp: Path) -> tuple[Path, dict[str, str]]:
    up = tmp / "upstream"
    up.mkdir()
    git(up, "init", "-q", "-b", "main")
    shas = {
        "c0": commit(up, "initial", BASE_FILES, 1),
        "c1": commit(up, "add helper", {"src/app/helper.py": "X = 1\n"}, 3),
        "c2": commit(
            up, "tweak core", {"src/app/core.py": "def core():\n    return 2\n"}, 5
        ),
    }
    return up, shas


def make_local(
    tmp: Path, up: Path, sha: str, extra: dict[str, str] | None = None, day: int = 6
) -> Path:
    """Create a non-fork copy of one upstream commit, as a fresh history."""
    local = tmp / "local"
    local.mkdir()
    git(local, "init", "-q", "-b", "main")
    files = git(up, "ls-tree", "-r", "--name-only", sha).splitlines()
    for name in files:
        content = git(up, "show", f"{sha}:{name}") + "\n"
        write(local, {name: content})
    if extra:
        write(local, extra)
    git(local, "add", "-A")
    git(
        local,
        "commit",
        "-q",
        "-m",
        "Initial commit",
        date=f"2026-01-{day:02d}T12:00:00Z",
    )
    return local


def setup_env(tmp: Path, extra_cfg: dict | None = None) -> tuple[Path, Path]:
    state = tmp / "state"
    state.mkdir()
    fake = tmp / "fake_model.py"
    fake.write_text(FAKE_MODEL, encoding="utf-8")
    check = tmp / "check.py"
    check.write_text(CHECK_SCRIPT, encoding="utf-8")
    cfg = {
        "model_command": [sys.executable, str(fake)],
        "verify": {
            "steps": [
                {"name": "check", "argv": ["{python}", str(check)], "needs": "always"}
            ]
        },
    }
    cfg.update(extra_cfg or {})
    (state / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return state, tmp / "model_calls.jsonl"


def run_sync(local: Path, up: Path, state: Path, *extra: str) -> int:
    return sync.main(
        [
            "--repo",
            str(local),
            "--state-dir",
            str(state),
            "--upstream-url",
            str(up),
            *extra,
        ]
    )


def load_state(state: Path) -> dict:
    return json.loads((state / "state.json").read_text(encoding="utf-8"))


def latest_report(state: Path) -> str:
    return (state / "reports" / "latest.md").read_text(encoding="utf-8")


def local_subjects(local: Path) -> list[str]:
    return git(local, "log", "--format=%s").splitlines()


# Baseline -------------------------------------------------------------------


def test_baseline_exact_tree_match(tmp_path: Path) -> None:
    up, shas = make_upstream(tmp_path)
    local = make_local(tmp_path, up, shas["c1"])
    git(local, "fetch", "-q", str(up), "+refs/heads/main:refs/upstream-sync/main")
    result = baseline.detect_baseline(Git(local), "refs/upstream-sync/main", 60, 50)
    assert result["sha"] == shas["c1"]
    assert result["method"] == "exact tree match"


def test_baseline_closest_tree(tmp_path: Path) -> None:
    up, shas = make_upstream(tmp_path)
    commit(
        up, "big later change", {f"src/app/m{i}.py": "Y = 2\n" for i in range(5)}, 20
    )
    local = make_local(tmp_path, up, shas["c2"], extra={"LOCAL.md": "mine\n"}, day=7)
    git(local, "fetch", "-q", str(up), "+refs/heads/main:refs/upstream-sync/main")
    result = baseline.detect_baseline(Git(local), "refs/upstream-sync/main", 60, 50)
    assert result["sha"] == shas["c2"]
    assert result["method"] == "closest tree"
    assert result["diff_files"] == 1


# Pre-filter and parsing -------------------------------------------------------


def info(subject: str, files: list[str], body: str = "") -> CommitInfo:
    return CommitInfo("a" * 40, ["b" * 40], subject, body, "x", "2026-01-01", files)


def test_prefilter_rules() -> None:
    cfg = config.DEFAULT_CONFIG
    assert (
        triage.prefilter(info("ci: bump", [".github/workflows/a.yml"]), cfg)[0]
        == "skip"
    )
    assert triage.prefilter(info("x", ["deploy/launchd/a.plist"]), cfg)[0] == "skip"
    assert (
        triage.prefilter(info("release: v1.2.3", ["pyproject.toml"]), cfg)[0] == "skip"
    )
    assert triage.prefilter(info("empty", []), cfg)[0] == "skip"
    route, _, security = triage.prefilter(
        info("fix: pin action (CVE-2026-1234)", [".github/workflows/a.yml"]), cfg
    )
    assert (route, security) == ("triage", True)
    assert triage.prefilter(info("release: v1.2.3", ["src/a.py"]), cfg)[0] == "triage"
    assert triage.prefilter(info("fix", ["src/a.py", ".github/x"]), cfg)[0] == "triage"
    assert (
        triage.prefilter(info("docs", ["CHANGELOG.md", "desktop/a.rs"]), cfg)[0]
        == "skip"
    )
    assert triage.prefilter(info("docs", ["docs/README.md"]), cfg)[0] == "triage"


def test_parse_reply_validates_and_cleans() -> None:
    a, b, c = "1" * 40, "2" * 40, "3" * 40
    reply = (
        "```json\n"
        + json.dumps(
            {
                "commits": [
                    {
                        "sha": a[:12],
                        "decision": "Apply",
                        "category": "bugfix",
                        "benefit": "Stops a crash \u2014 at start.",
                        "risk": "low",
                        "reason": "ok",
                    },
                    {
                        "sha": b[:12],
                        "decision": "maybe",
                        "category": "bugfix",
                        "benefit": "x",
                        "risk": "low",
                        "reason": "y",
                    },
                ]
            }
        )
        + "\n```"
    )
    results, errors = triage.parse_reply(reply, [a, b, c])
    assert results[a]["decision"] == "apply"
    assert "\u2014" not in results[a]["benefit"]
    assert "bad decision" in errors[b]
    assert errors[c] == "missing from the reply"
    results, errors = triage.parse_reply("not json at all", [a])
    assert not results and "invalid JSON" in errors[a]


def _cand(sha: str, subject: str) -> triage.Candidate:
    return triage.Candidate(CommitInfo(sha, ["0" * 40], subject, "", "x", "2026-01-01"))


def test_triage_retries_once_then_needs_review(tmp_path: Path) -> None:
    calls: list[str] = []

    def runner(prompt: str, cfg: dict, cwd: Path) -> tuple[str, dict]:
        calls.append(prompt)
        return "no json", {"usage": {"input_tokens": 10}}

    decided, review, usage = triage.triage(
        [_cand("a" * 40, "one")], config.DEFAULT_CONFIG, [], tmp_path, runner
    )
    assert not decided and "a" * 40 in review
    assert len(calls) == 2 and "could not be used" in calls[1]
    assert usage.calls == 2


def test_triage_unavailable_command_stops_calls(tmp_path: Path) -> None:
    cfg = dict(
        config.DEFAULT_CONFIG,
        model_command=[str(tmp_path / "missing.exe")],
        batch_size=1,
    )
    cands = [_cand("a" * 40, "one"), _cand("b" * 40, "two")]
    decided, review, usage = triage.triage(cands, cfg, [], tmp_path)
    assert not decided and len(review) == 2
    assert usage.calls == 1
    assert "not found" in review["b" * 40]


def test_model_argv_disables_tools() -> None:
    argv = triage.model_argv(config.DEFAULT_CONFIG)
    command = config.DEFAULT_CONFIG["model_command"]
    assert argv[: len(command) + 1] == [*command, "-p"]
    assert argv[argv.index("--model") + 1] == "haiku"
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--output-format") + 1] == "json"


def test_select_targets_maps_modules_to_tests(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "src/app/util.py": "",
            "tests/app/test_util.py": "",
            "tests/test_other.py": "",
            "docs/a.md": "",
        },
    )
    py, tests = verify.select_targets(
        tmp_path, ["src/app/util.py", "tests/test_other.py", "docs/a.md", "gone.py"], 10
    )
    assert py == ["src/app/util.py", "tests/test_other.py"]
    assert tests == ["tests/app/test_util.py", "tests/test_other.py"]


# End to end -------------------------------------------------------------------


def scenario(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    up, shas = make_upstream(tmp_path)
    local = make_local(tmp_path, up, shas["c2"])
    commit(
        local,
        "local: change port",
        {"src/app/settings.py": "NAME = 'app'\nPORT = 9000\n"},
        8,
    )
    return up, local, shas


def test_full_run_applies_skips_and_persists(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    fix = commit(
        up,
        "fix(util): handle empty [apply]",
        {"src/app/util.py": "def util():\n    return 'b'\n"},
        10,
    )
    commit(up, "ci: tweak workflow", {".github/workflows/ci.yml": "on: push\n"}, 11)
    commit(up, "docs: reword readme [skip]", {"README.md": "# App!\n"}, 12)
    commit(up, "security: pin action version", {".github/workflows/sec.yml": "x\n"}, 13)
    git_config_before = (local / ".git" / "config").read_bytes()
    state, calls = setup_env(tmp_path)

    assert run_sync(local, up, state) == 0

    subjects = local_subjects(local)
    assert subjects[0] == "fix(util): handle empty [apply]"
    body = git(local, "log", "-1", "--format=%B")
    assert f"(cherry picked from commit {fix})" in body
    assert (local / ".git" / "config").read_bytes() == git_config_before
    assert git(local, "rev-parse", "refs/upstream-sync/main") == git(
        up, "rev-parse", "HEAD"
    )
    assert git(local, "remote") == ""

    data = load_state(state)
    outcomes = {v["subject"]: v["outcome"] for v in data["decided"].values()}
    assert outcomes["fix(util): handle empty [apply]"] == "applied"
    assert outcomes["ci: tweak workflow"] == "skipped"
    assert outcomes["docs: reword readme [skip]"] == "skipped"
    assert (
        outcomes["security: pin action version"] == "skipped"
    )  # triaged, not filtered
    assert data["pending"] == {}
    assert data["last_reviewed"] == git(up, "rev-parse", "HEAD")
    call_log = [json.loads(x) for x in calls.read_text().splitlines()]
    assert len(call_log) == 1  # one batch; the CI-only commit never reached the model
    assert "--tools" in call_log[0]["argv"]

    text = latest_report(state)
    assert "Applied" in text and "Pre-filter" in text
    html_text = (state / "reports" / "latest.html").read_text(encoding="utf-8")
    assert "\u2014" not in text + html_text

    # A second run with nothing new makes no model call and changes nothing.
    head = git(local, "rev-parse", "HEAD")
    assert run_sync(local, up, state) == 0
    assert git(local, "rev-parse", "HEAD") == head
    assert len(calls.read_text().splitlines()) == 1


def test_conflict_is_aborted_recorded_and_skippable(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    clash = commit(
        up,
        "fix(settings): new port [apply]",
        {"src/app/settings.py": "NAME = 'app'\nPORT = 7000\n"},
        10,
    )
    commit(
        up,
        "fix(util): later fix [apply]",
        {"src/app/util.py": "def util():\n    return 'c'\n"},
        11,
    )
    state, _ = setup_env(tmp_path)

    assert run_sync(local, up, state) == 0

    assert local_subjects(local)[0] == "fix(util): later fix [apply]"
    assert not (local / ".git" / "CHERRY_PICK_HEAD").exists()
    assert git(local, "status", "--porcelain") == ""
    data = load_state(state)
    assert data["pending"][clash]["status"] == "conflict"
    assert data["pending"][clash]["files"] == ["src/app/settings.py"]
    text = latest_report(state)
    assert f"git cherry-pick -x {clash}" in text and "```powershell" in text

    # Still reported on the next run, until the user skips it.
    assert run_sync(local, up, state) == 0
    assert clash in load_state(state)["pending"]
    assert "Conflicts" in latest_report(state)
    assert run_sync(local, up, state, "--skip", clash[:10], "--report-only") == 0
    data = load_state(state)
    assert clash not in data["pending"]
    assert data["decided"][clash]["outcome"] == "skipped"


def local_only_scenario(tmp_path: Path) -> tuple[Path, Path]:
    """Upstream has a changelog and a desktop app; the local copy rewrote the
    changelog and removed the desktop app."""
    up, _ = make_upstream(tmp_path)
    base = commit(
        up,
        "add changelog and desktop app",
        {"CHANGELOG.md": "# Changes\n\n- one\n", "desktop/app.rs": "fn a() {}\n"},
        6,
    )
    local = make_local(tmp_path, up, base, day=7)
    commit(local, "local: own changelog", {"CHANGELOG.md": "# Mine\n\n- local\n"}, 8)
    git(local, "rm", "-q", "-r", "desktop")
    git(local, "commit", "-q", "-m", "local: remove desktop app")
    return up, local


def upstream_commit(up: Path, message: str, files: dict[str, str], day: int) -> str:
    write(up, files)
    git(up, "add", "-A")
    git(
        up,
        "-c",
        "user.name=Upstream Dev",
        "-c",
        "user.email=dev@upstream.invalid",
        "commit",
        "-q",
        "-m",
        message,
        date=f"2026-01-{day:02d}T12:00:00Z",
    )
    return git(up, "rev-parse", "HEAD")


def test_local_only_files_keep_their_local_state(tmp_path: Path) -> None:
    up, local = local_only_scenario(tmp_path)
    changelog = (local / "CHANGELOG.md").read_text(encoding="utf-8")
    readme = (local / "README.md").read_text(encoding="utf-8")
    mixed = upstream_commit(
        up,
        "fix(util): better value [apply]",
        {
            "CHANGELOG.md": "# Changes\n\n- one\n- util fix\n",
            "desktop/app.rs": "fn a() { b() }\n",
            "desktop/new.rs": "fn b() {}\n",
            "src/app/util.py": "def util():\n    return 'd'\n",
        },
        10,
    )
    clean = upstream_commit(
        up,
        "fix(core): readme and core [apply]",
        {
            "README.md": "# App\n\nMore.\n",
            "src/app/core.py": "def core():\n    return 3\n",
        },
        11,
    )
    only_local = upstream_commit(
        up,
        "docs: security note in changelog [apply]",
        {"CHANGELOG.md": "# Changes\n\n- one\n- util fix\n- note\n"},
        12,
    )
    clash = upstream_commit(
        up,
        "fix(settings): port and changelog [apply]",
        {
            "CHANGELOG.md": "# Changes\n\n- one\n- util fix\n- note\n- port\n",
            "src/app/settings.py": "NAME = 'app'\nPORT = 7000\n",
        },
        13,
    )
    commit(
        local,
        "local: change port",
        {"src/app/settings.py": "NAME = 'app'\nPORT = 9000\n"},
        14,
    )
    state, _ = setup_env(tmp_path)

    assert run_sync(local, up, state) == 0

    assert (local / "CHANGELOG.md").read_text(encoding="utf-8") == changelog
    assert (local / "README.md").read_text(encoding="utf-8") == readme
    assert not (local / "desktop").exists()
    assert "'d'" in (local / "src/app/util.py").read_text(encoding="utf-8")
    assert "3" in (local / "src/app/core.py").read_text(encoding="utf-8")
    assert git(local, "status", "--porcelain") == ""
    assert not (local / ".git" / "CHERRY_PICK_HEAD").exists()
    log = git(local, "log", "-2", "--format=%an|%B%x00").split("\x00")
    assert log[0].strip().startswith("Upstream Dev|fix(core)")
    assert f"(cherry picked from commit {clean})" in log[0]
    assert log[1].strip().startswith("Upstream Dev|fix(util)")
    assert f"(cherry picked from commit {mixed})" in log[1]
    assert "Conflicts" not in log[1]

    data = load_state(state)
    assert data["decided"][mixed]["outcome"] == "applied"
    assert "CHANGELOG.md" in data["decided"][mixed]["detail"]
    assert "desktop/new.rs" in data["decided"][mixed]["detail"]
    assert data["decided"][clean]["outcome"] == "applied"
    assert data["decided"][only_local]["outcome"] == "skipped"
    assert data["pending"][clash]["status"] == "conflict"
    assert data["pending"][clash]["files"] == ["src/app/settings.py"]


def test_defaults_are_written_for_reference_not_frozen(tmp_path: Path) -> None:
    state = tmp_path / "state"
    cfg = config.load_config(state)
    assert cfg["keep_local"] == config.DEFAULT_CONFIG["keep_local"]
    assert (state / "config.defaults.json").exists()
    assert not (state / "config.json").exists()
    (state / "config.json").write_text('{"batch_size": 2}', encoding="utf-8")
    cfg = config.load_config(state)
    assert cfg["batch_size"] == 2
    assert cfg["irrelevant_paths"] == config.DEFAULT_CONFIG["irrelevant_paths"]


def test_verification_failure_rolls_back_then_keeps_good_commits(
    tmp_path: Path,
) -> None:
    up, local, _ = scenario(tmp_path)
    good = commit(
        up,
        "fix(util): good [apply]",
        {"src/app/util.py": "def util():\n    return 'g'\n"},
        10,
    )
    bad = commit(
        up,
        "feat(core): bad [apply]",
        {"src/app/core.py": "def core():\n    return 3  # BREAKS_TESTS\n"},
        11,
    )
    state, _ = setup_env(tmp_path)
    before = git(local, "rev-parse", "HEAD")

    assert run_sync(local, up, state) == 0

    assert git(local, "rev-parse", "HEAD~1") == before
    assert local_subjects(local)[0] == "fix(util): good [apply]"
    assert "BREAKS_TESTS" not in (local / "src/app/core.py").read_text()
    data = load_state(state)
    assert data["decided"][good]["outcome"] == "applied"
    assert data["pending"][bad]["status"] == "verify_failed"
    text = latest_report(state)
    assert "Reverted: tests failed" in text and "taken back out" in text


def test_failures_already_present_are_not_blamed(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    commit(local, "local: legacy", {"src/app/legacy.py": "X = 1  # BREAKS_TESTS\n"}, 9)
    ok = commit(up, "fix(util): fine [apply]", {"src/app/util.py": "Z = 1\n"}, 10)
    bad = commit(
        up,
        "feat(core): bad [apply]",
        {"src/app/core.py": "Q = 1  # BREAKS_TESTS\n"},
        11,
    )
    state, _ = setup_env(tmp_path)

    assert run_sync(local, up, state) == 0

    data = load_state(state)
    assert data["decided"][ok]["outcome"] == "applied"
    assert data["pending"][bad]["status"] == "verify_failed"
    assert "already there" in latest_report(state)


def test_gate_refuses_dirty_tree_and_wrong_branch(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    commit(
        up,
        "fix(util): x [apply]",
        {"src/app/util.py": "def util():\n    return 1\n"},
        10,
    )
    state, calls = setup_env(tmp_path)
    head = git(local, "rev-parse", "HEAD")

    (local / "notes.txt").write_text("untracked is fine\n", encoding="utf-8")
    (local / "README.md").write_text("# edited\n", encoding="utf-8")
    assert run_sync(local, up, state) == 2
    assert "uncommitted changes" in latest_report(state)
    assert (local / "README.md").read_text() == "# edited\n"
    git(local, "checkout", "-q", "--", "README.md")

    git(local, "switch", "-q", "-c", "feature")
    assert run_sync(local, up, state) == 2
    assert "not main" in latest_report(state)
    git(local, "switch", "-q", "main")

    assert git(local, "rev-parse", "HEAD") == head
    assert not calls.exists()
    assert not (state / "state.json").exists() or not load_state(state)["decided"]

    # With the problems gone, the untracked file does not block the run.
    assert run_sync(local, up, state) == 0
    assert local_subjects(local)[0] == "fix(util): x [apply]"
    assert (local / "notes.txt").exists()


def test_lock_blocks_second_run(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    state, _ = setup_env(tmp_path)
    (state / "sync.lock").write_text("pid 1\n", encoding="utf-8")
    assert run_sync(local, up, state) == 2
    assert "Another sync appears to be running" in latest_report(state)
    assert (state / "sync.lock").exists()


def test_dry_run_and_no_llm_change_nothing(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    commit(
        up,
        "fix(util): x [apply]",
        {"src/app/util.py": "def util():\n    return 1\n"},
        10,
    )
    state, calls = setup_env(tmp_path)
    head = git(local, "rev-parse", "HEAD")

    assert run_sync(local, up, state, "--dry-run") == 0
    assert git(local, "rev-parse", "HEAD") == head
    assert "Would be applied" in latest_report(state)
    assert load_state(state)["decided"] == {}

    assert run_sync(local, up, state, "--no-llm") == 0
    assert git(local, "rev-parse", "HEAD") == head
    assert len(calls.read_text().splitlines()) == 1  # only the dry run called it
    pending = load_state(state)["pending"]
    assert [p["status"] for p in pending.values()] == ["needs_review"]

    # The next normal run picks the needs-review item up again.
    assert run_sync(local, up, state) == 0
    assert local_subjects(local)[0] == "fix(util): x [apply]"
    assert load_state(state)["pending"] == {}


def test_invalid_model_output_marks_needs_review(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    bad = commit(up, "fix: odd one [garbage]", {"src/app/util.py": "X = 1\n"}, 10)
    flaky = commit(up, "fix: flaky one [flaky]", {"src/app/core.py": "Y = 1\n"}, 11)
    state, calls = setup_env(tmp_path, {"batch_size": 1})
    assert run_sync(local, up, state) == 0
    data = load_state(state)
    assert data["pending"][bad]["status"] == "needs_review"
    assert data["decided"][flaky]["outcome"] == "applied"
    assert len(calls.read_text().splitlines()) == 4  # two batches, one retry each


def test_since_sets_starting_point(tmp_path: Path) -> None:
    up, local, _ = scenario(tmp_path)
    first = commit(up, "fix: first [apply]", {"src/app/util.py": "A = 1\n"}, 10)
    commit(up, "fix: second [apply]", {"src/app/core.py": "B = 1\n"}, 11)
    state, _ = setup_env(tmp_path)
    assert run_sync(local, up, state, "--since", first) == 0
    assert local_subjects(local)[0] == "fix: second [apply]"
    assert "fix: first [apply]" not in local_subjects(local)


def test_report_escapes_html(tmp_path: Path) -> None:
    run = {
        "repo": "C:\\repo",
        "python": "C:\\py.exe",
        "script": "C:\\s.py",
        "entries": [
            {
                "sha": "a" * 40,
                "subject": "<script>x</script>",
                "status": "conflict",
                "files": ["a b.py"],
                "is_merge": True,
            }
        ],
    }
    page = report.render_html(run)
    assert "<script>x" not in page and "&lt;script&gt;" in page
    assert "git cherry-pick -x -m 1" in page
    md = report.render_markdown(run)
    assert "git add -- 'a b.py'" in md
