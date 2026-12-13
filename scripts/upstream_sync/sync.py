"""Review the public upstream project and apply useful commits to local main.

Usage::

    python scripts/upstream_sync/sync.py [--dry-run] [--no-llm] [--since SHA]
                                         [--skip SHA ...] [--report-only]

See docs/development/upstream-sync.md for the full description.
"""

from __future__ import annotations

import argparse
import logging
import shlex
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from upstream_sync import config as config_mod  # noqa: E402
from upstream_sync.baseline import detect_baseline  # noqa: E402
from upstream_sync.gitutil import CommitInfo, Git, GitError, PickResult  # noqa: E402
from upstream_sync.report import write_reports  # noqa: E402
from upstream_sync.triage import (  # noqa: E402
    Usage,
    path_matches,
    prefilter,
    prepare,
    triage,
)
from upstream_sync.verify import VerifyResult, run_verification  # noqa: E402

log = logging.getLogger("upstream_sync")

DECIDED = {"applied", "already_present", "skipped"}
PENDING = {"conflict", "needs_review", "verify_failed"}
REPO_DEFAULT = Path(__file__).resolve().parents[2]


class Abort(Exception):
    """Stop the run before anything was changed, with a message for the report."""


def console_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")
    return str(exe)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="sync.py",
        description="Review upstream OpenJarvis commits and apply useful ones "
        "to the local main branch.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Triage and report, but "
        "change nothing in git (the upstream fetch still happens).",
    )
    p.add_argument(
        "--no-llm",
        action="store_true",
        help="Do not call the triage "
        "model; commits that need a decision are listed for review.",
    )
    p.add_argument(
        "--since",
        metavar="SHA",
        help="Treat this upstream commit as the last one reviewed and start after it.",
    )
    p.add_argument(
        "--skip",
        metavar="SHA",
        nargs="+",
        action="extend",
        default=[],
        help="Mark upstream commits as skipped so they stop being reported.",
    )
    p.add_argument(
        "--report-only",
        action="store_true",
        help="Write a report of the "
        "items still waiting, without fetching or changing anything.",
    )
    p.add_argument(
        "--no-verify",
        action="store_true",
        help="Skip the checks after applying commits.",
    )
    p.add_argument(
        "--repo",
        type=Path,
        default=REPO_DEFAULT,
        help="Repository path (default: the repository containing this script).",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="Folder for state, "
        "config, logs and reports (default: %%USERPROFILE%%\\.openjarvis"
        "\\upstream-sync).",
    )
    p.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Config file (default: config.json in the state folder).",
    )
    p.add_argument("--upstream-url", help="Override the upstream repository URL.")
    p.add_argument("--model", help="Override the triage model name.")
    p.add_argument(
        "--model-command",
        help="Override the triage command, for example a full path to the executable.",
    )
    p.add_argument("--batch-size", type=int, help="Commits per triage call.")
    p.add_argument(
        "--max-candidates",
        type=int,
        help="Most new upstream commits to review in one run.",
    )
    return p.parse_args(argv)


def build_config(args: argparse.Namespace, state_dir: Path) -> dict[str, Any]:
    cfg = config_mod.load_config(state_dir, args.config)
    if args.upstream_url:
        cfg["upstream_url"] = args.upstream_url
    if args.model:
        cfg["model"] = args.model
    if args.model_command:
        cfg["model_command"] = shlex.split(args.model_command, posix=False)
    if args.batch_size:
        cfg["batch_size"] = max(1, args.batch_size)
    if args.max_candidates:
        cfg["max_candidates_per_run"] = max(1, args.max_candidates)
    if args.no_verify:
        cfg["verify"]["enabled"] = False
    return cfg


def setup_logging(state_dir: Path) -> None:
    log.setLevel(logging.INFO)
    log.handlers.clear()
    log.propagate = False
    folder = state_dir / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(
        folder / f"sync-{datetime.now():%Y-%m-%d}.log", encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    if sys.stderr is not None:
        log.addHandler(logging.StreamHandler(sys.stderr))


def entry_for(info: CommitInfo, status: str, **fields: Any) -> dict[str, Any]:
    entry = {
        "sha": info.sha,
        "subject": info.subject,
        "status": status,
        "is_merge": info.is_merge,
        "category": "",
        "benefit": "",
        "risk": "",
        "reason": "",
        "detail": "",
    }
    entry.update({k: v for k, v in fields.items() if v is not None})
    return entry


class SyncRun:
    def __init__(
        self,
        args: argparse.Namespace,
        cfg: dict[str, Any],
        state: dict[str, Any],
        state_dir: Path,
    ) -> None:
        self.args = args
        self.cfg = cfg
        self.state = state
        self.state_dir = state_dir
        self.repo = args.repo.resolve()
        self.git = Git(self.repo)
        self.python = console_python()
        self.entries: dict[str, dict[str, Any]] = {}
        self.checks: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.usage = Usage()
        self.known: dict[str, set[str]] = {}
        modes = []
        if args.dry_run:
            modes.append("dry run")
        if args.no_llm:
            modes.append("no model")
        if args.report_only:
            modes = ["report only"]
        self.report: dict[str, Any] = {
            "started": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "date": datetime.now().strftime("%Y-%m-%d"),
            "mode": ", ".join(modes) or "normal",
            "status": "completed",
            "message": "",
            "repo": str(self.repo),
            "python": self.python,
            "script": str(Path(__file__).resolve()),
            "script_args": self._location_args(),
            "upstream_url": cfg["upstream_url"],
            "upstream_tip": None,
            "baseline": state.get("baseline"),
            "last_reviewed_before": state.get("last_reviewed"),
            "last_reviewed_after": None,
            "remaining": 0,
        }

    def _location_args(self) -> list[str]:
        """Arguments needed to point a follow-up command at the same repo and state."""
        extra: list[str] = []
        if self.repo != REPO_DEFAULT.resolve():
            extra += ["--repo", str(self.repo)]
        if self.args.state_dir:
            extra += ["--state-dir", str(self.state_dir)]
        if self.args.config:
            extra += ["--config", str(self.args.config.resolve())]
        return extra

    # Entry points -------------------------------------------------------

    def execute(self) -> int:
        try:
            self._sync()
            code = 0
        except Abort as exc:
            self.report["status"] = "stopped before making changes"
            self.report["message"] = str(exc)
            log.warning("Stopped: %s", exc)
            code = 2
        except Exception as exc:  # noqa: BLE001 - report every failure
            log.exception("Sync failed")
            self._recover()
            self.report["status"] = "error"
            self.report["message"] = f"The sync failed: {exc}"
            code = 1
        self.finish()
        return code

    def report_only(self) -> int:
        for sha, item in self.state.get("pending", {}).items():
            entry = {"sha": sha, "is_merge": False, "files": [], "detail": ""}
            entry.update(item)
            self.entries[sha] = entry
        self.report["message"] = (
            "Report only: nothing was fetched or changed. Listing the items that "
            "are still waiting."
        )
        self.report["last_reviewed_after"] = self.state.get("last_reviewed")
        self.report["upstream_url"] = (
            self.state.get("upstream_url") or self.cfg["upstream_url"]
        )
        self.report["upstream_tip"] = (self.state.get("last_run") or {}).get(
            "upstream_tip"
        )
        self.finish()
        return 0

    def finish(self) -> None:
        self.report["entries"] = list(self.entries.values())
        self.report["verification"] = self.checks
        self.report["notes"] = self.notes
        self.report["usage"] = vars(self.usage)
        self.report["finished"] = config_mod.now_iso()
        md, html_path = write_reports(self.state_dir, self.report)
        log.info("Report written to %s", html_path)
        if sys.stdout is not None:
            print(f"Report: {html_path}")
            print(f"Markdown: {md}")

    # Main flow ----------------------------------------------------------

    def _gate(self) -> None:
        if not self.git.resolve("HEAD"):
            raise Abort(f"{self.repo} is not a git repository with commits.")
        problems: list[str] = []
        branch = self.git.current_branch()
        wanted = self.cfg["local_branch"]
        if branch != wanted:
            problems.append(
                f"The repository is on {branch or 'a detached HEAD'}, not {wanted}."
            )
        changes = self.git.tracked_changes()
        if changes:
            sample = ", ".join(line[3:] for line in changes[:5])
            problems.append(
                f"There are uncommitted changes to {len(changes)} tracked files "
                f"({sample}). Commit or stash them first."
            )
        operation = self.git.operation_in_progress()
        if operation:
            problems.append(f"{operation[0].upper()}{operation[1:]} is in progress.")
        if not problems:
            return
        if self.args.dry_run:
            self.notes += [f"Dry run, so continuing although: {p}" for p in problems]
            return
        raise Abort(" ".join(problems) + " Nothing was changed.")

    def _sync(self) -> None:
        self._gate()
        cfg, git, state = self.cfg, self.git, self.state
        ref = cfg["upstream_ref"]
        log.info("Fetching %s %s", cfg["upstream_url"], cfg["upstream_branch"])
        try:
            git.fetch(
                cfg["upstream_url"],
                cfg["upstream_branch"],
                ref,
                timeout=cfg["fetch_timeout_seconds"],
            )
        except GitError as exc:
            raise Abort(f"Could not fetch the upstream repository: {exc}") from exc
        tip = git.resolve(ref)
        if not tip:
            raise Abort(f"The upstream branch was not found at {ref}.")
        self.report["upstream_tip"] = tip

        self._choose_start(tip)
        last = state["last_reviewed"]
        baseline = state["baseline"]["sha"]
        self.report["baseline"] = state["baseline"]

        new = git.first_parent_range(last, tip)
        cap = cfg["max_candidates_per_run"]
        self.report["remaining"] = max(0, len(new) - cap)
        new = new[:cap]
        pending = [s for s in state["pending"] if s not in new and git.resolve(s)]
        work = pending + [s for s in new if s not in state["decided"]]
        log.info(
            "%d pending and %d new upstream commits to review", len(pending), len(new)
        )

        local_files = git.changed_between(baseline, "HEAD")
        if last != baseline:
            local_files &= git.changed_between(last, "HEAD")
        already = git.picked_upstream_shas()

        infos: dict[str, CommitInfo] = {}
        to_triage = []
        known_apply: dict[str, dict[str, Any]] = {}
        for sha in work:
            info = git.commit_info(sha)
            infos[sha] = info
            previous = state["pending"].get(sha) or {}
            if sha in already:
                self.entries[sha] = entry_for(
                    info,
                    "already_present",
                    reason="Already cherry-picked locally.",
                    category=previous.get("category"),
                    benefit=previous.get("benefit"),
                )
                continue
            if previous.get("decision") == "apply":
                known_apply[sha] = previous
                continue
            route, reason, security = prefilter(info, cfg)
            if route == "skip":
                category = (
                    "ci"
                    if all(f.startswith(".github/") for f in info.files)
                    else "other"
                )
                self.entries[sha] = entry_for(
                    info,
                    "skipped",
                    category=category,
                    risk="low",
                    reason=f"Pre-filter: {reason}",
                )
                continue
            to_triage.append(prepare(git, info, cfg, security))

        decisions: dict[str, dict[str, str]] = {}
        if to_triage and self.args.no_llm:
            for cand in to_triage:
                self.entries[cand.sha] = entry_for(
                    cand.info,
                    "needs_review",
                    reason="The triage model was turned off for this run (--no-llm).",
                )
        elif to_triage:
            log.info("Triaging %d commits", len(to_triage))
            decisions, review, self.usage = triage(
                to_triage, cfg, sorted(local_files), self.state_dir
            )
            for sha, reason in review.items():
                self.entries[sha] = entry_for(infos[sha], "needs_review", reason=reason)

        apply_list: list[CommitInfo] = []
        for sha in work:
            if sha in self.entries:
                continue
            fields = decisions.get(sha) or known_apply.get(sha)
            if not fields:
                continue
            keep = {k: fields.get(k) for k in ("category", "benefit", "risk", "reason")}
            if fields.get("decision") == "apply":
                apply_list.append(infos[sha])
                self.entries[sha] = entry_for(
                    infos[sha], "would_apply", decision="apply", **keep
                )
            else:
                self.entries[sha] = entry_for(infos[sha], "skipped", **keep)

        if apply_list and not self.args.dry_run:
            self._apply(apply_list)

        self.report["last_reviewed_after"] = new[-1] if new else last
        if not self.args.dry_run:
            self._save(new[-1] if new else last)

    def _choose_start(self, tip: str) -> None:
        state, git = self.state, self.git
        if self.args.since:
            since = git.resolve(self.args.since)
            if not since or not git.is_ancestor(since, tip):
                raise Abort(
                    f"{self.args.since} is not a commit on the upstream branch."
                )
            state["last_reviewed"] = since
            if not state.get("baseline"):
                state["baseline"] = {
                    "sha": since,
                    "method": "set with --since",
                    "detail": "Starting point given on the command line.",
                    "chosen_at": config_mod.now_iso(),
                }
            self.notes.append(f"Starting after {since[:12]} as requested with --since.")
        elif not state.get("baseline"):
            log.info("Looking for the upstream commit this copy was taken from")
            base = detect_baseline(
                git,
                self.cfg["upstream_ref"],
                self.cfg["baseline_window_days"],
                self.cfg["baseline_max_commits"],
            )
            state["baseline"] = base
            state["last_reviewed"] = base["sha"]
            self.notes.append(f"Starting point found: {base['detail']}")
            if self.args.dry_run:
                # Keep the slow search result; it does not decide any commit.
                saved = config_mod.load_state(self.state_dir)
                saved["baseline"] = base
                saved["last_reviewed"] = saved.get("last_reviewed") or base["sha"]
                config_mod.save_state(self.state_dir, saved)
        last = state.get("last_reviewed") or state["baseline"]["sha"]
        state["last_reviewed"] = last
        if not git.resolve(last) or not git.is_ancestor(last, tip):
            raise Abort(
                f"The last reviewed upstream commit {last[:12]} is no longer part of "
                "the upstream branch (its history was rewritten). Run again with "
                "--since <sha> to choose a new starting point."
            )

    # Applying -----------------------------------------------------------

    def _apply(self, apply_list: list[CommitInfo]) -> None:
        git = self.git
        pre_head = git.head()
        created: list[str] = []
        applied: list[CommitInfo] = []
        if self.cfg["verify"].get("enabled", True):
            planned = sorted({f for info in apply_list for f in info.files})
            before_run = self._verify_files(
                planned, "Before applying (to spot failures that were already there)"
            )
            self.known = before_run.known_failures()
        for info in apply_list:
            entry = self.entries[info.sha]
            moved = self._repo_moved()
            if moved:
                entry.update(
                    status="needs_review",
                    detail=f"Not attempted because {moved}. Tried again next run.",
                )
                continue
            log.info("Cherry-picking %s %s", info.short, info.subject)
            result = self._pick(info)
            if result.status == "applied":
                assert result.new_head
                created.append(result.new_head)
                applied.append(info)
                entry.update(status="applied", local_commit=result.new_head[:12])
                if result.kept_local:
                    entry["detail"] = self._kept_note(result.kept_local)
            elif result.status == "empty" and result.kept_local:
                entry.update(
                    status="skipped",
                    detail="Nothing left to apply. "
                    + self._kept_note(result.kept_local),
                )
            elif result.status == "empty":
                entry.update(
                    status="already_present",
                    detail="Applying it changed nothing; the copy already has it.",
                )
            else:
                entry.update(
                    status="conflict",
                    files=result.files,
                    detail=self._short_detail(result.detail),
                )
        if not created:
            return
        check = self._verify(pre_head, "All commits applied in this run")
        if check.status != "failed":
            return
        safe, why = self._safe_to_reset(pre_head, created)
        if not safe:
            self.report["message"] = (
                "The checks failed, but the applied commits were left in place because "
                f"{why}. Review them before continuing."
            )
            for info in applied:
                self.entries[info.sha]["detail"] = "Checks failed; not taken back out."
            return
        git.reset_hard(pre_head)
        self.notes.append(
            f"The checks failed with all {len(applied)} commits applied, so they were "
            f"taken back out (main is back at {pre_head[:12]})."
        )
        for info in applied:
            self.entries[info.sha].update(
                status="verify_failed",
                local_commit="",
                detail="Reverted: tests failed.",
            )
        vcfg = self.cfg["verify"]
        if (
            not vcfg.get("retry_individually")
            or len(applied) > vcfg["max_individual_retries"]
        ):
            return
        if len(applied) == 1:
            return
        self.notes.append(
            "Trying the commits one at a time and keeping those that pass."
        )
        for info in applied:
            entry = self.entries[info.sha]
            before = git.head()
            result = self._pick(info)
            if result.status != "applied":
                entry.update(
                    status="conflict"
                    if result.status == "conflict"
                    else "already_present",
                    files=result.files,
                    detail="Could not be applied on its own: "
                    + self._short_detail(result.detail),
                )
                continue
            assert result.new_head
            check = self._verify(before, f"{info.short} on its own")
            if check.status != "failed":
                entry.update(
                    status="applied",
                    local_commit=result.new_head[:12],
                    detail="Kept after passing the checks on its own.",
                )
                continue
            safe, why = self._safe_to_reset(before, [result.new_head])
            if not safe:
                entry.update(
                    status="applied",
                    local_commit=result.new_head[:12],
                    detail=f"Checks failed but it was left in place because {why}.",
                )
                return
            git.reset_hard(before)
            entry.update(detail="Reverted: tests failed, also on its own.")

    def _pick(self, info: CommitInfo) -> PickResult:
        irrelevant = self.cfg["irrelevant_paths"]
        return self.git.cherry_pick(
            info,
            keep_local=self.cfg["keep_local"],
            irrelevant=lambda path: path_matches(path, irrelevant),
        )

    @staticmethod
    def _kept_note(paths: Sequence[str]) -> str:
        shown = ", ".join(paths[:5]) + (" ..." if len(paths) > 5 else "")
        return f"Upstream changes to these files were left out: {shown}."

    def _verify(self, since: str, label: str) -> VerifyResult:
        changed = sorted(self.git.changed_between(since, "HEAD"))
        return self._verify_files(changed, label, self.known)

    def _verify_files(
        self,
        changed: Sequence[str],
        label: str,
        known: dict[str, set[str]] | None = None,
    ) -> VerifyResult:
        result = run_verification(self.repo, changed, self.cfg, self.python, known)
        log.info("Checks for %s: %s", label, result.summary())
        self.checks.append(
            {
                "label": label,
                "status": result.status,
                "summary": result.summary(),
                "steps": [vars(s) for s in result.steps],
            }
        )
        unavailable = [s.name for s in result.steps if s.status == "unavailable"]
        if unavailable:
            note = (
                f"Some checks could not run because the tool is not installed: "
                f"{', '.join(unavailable)}."
            )
            if note not in self.notes:
                self.notes.append(note)
        return result

    def _repo_moved(self) -> str:
        """Explain why applying must stop, if the repository changed mid-run."""
        if self.git.current_branch() != self.cfg["local_branch"]:
            return "the branch was switched during the run"
        if self.git.tracked_changes():
            return "uncommitted changes appeared during the run"
        if self.git.operation_in_progress():
            return "another git operation started during the run"
        return ""

    def _safe_to_reset(self, target: str, created: Sequence[str]) -> tuple[bool, str]:
        git = self.git
        if git.current_branch() != self.cfg["local_branch"]:
            return False, "the branch changed during the run"
        if git.tracked_changes():
            return False, "uncommitted changes appeared during the run"
        if not git.is_ancestor(target, "HEAD"):
            return False, "the branch history changed during the run"
        ours = set(git.lines("rev-list", f"{target}..HEAD"))
        if ours != set(created):
            return False, "commits not made by this run were added in the meantime"
        return True, ""

    @staticmethod
    def _short_detail(text: str) -> str:
        lines = [
            ln for ln in text.splitlines() if ln.strip() and not ln.startswith("hint:")
        ]
        return " ".join(lines[:3])[:400]

    def _recover(self) -> None:
        """Leave git in a normal state after an unexpected failure."""
        try:
            if self.git.git_path("CHERRY_PICK_HEAD").exists():
                self.git.run("cherry-pick", "--abort", check=False)
        except Exception:  # noqa: BLE001
            log.exception("Could not clean up after the failure")

    # State --------------------------------------------------------------

    def _save(self, last_reviewed: str) -> None:
        state = self.state
        now = config_mod.now_iso()
        for sha, entry in self.entries.items():
            status = entry["status"]
            record = {
                k: entry.get(k)
                for k in ("subject", "category", "benefit", "risk", "reason", "detail")
                if entry.get(k)
            }
            if status in DECIDED:
                record.update(outcome=status, decided_at=now)
                if entry.get("local_commit"):
                    record["local_commit"] = entry["local_commit"]
                state["decided"][sha] = record
                state["pending"].pop(sha, None)
            elif status in PENDING:
                old = state["pending"].get(sha, {})
                record.update(
                    status=status,
                    is_merge=entry.get("is_merge", False),
                    files=entry.get("files") or [],
                    first_seen=old.get("first_seen", now),
                    last_attempt=now,
                    attempts=int(old.get("attempts", 0)) + 1,
                )
                if entry.get("decision") == "apply":
                    record["decision"] = "apply"
                state["pending"][sha] = record
        state["last_reviewed"] = last_reviewed
        state["repo"] = str(self.repo)
        state["upstream_url"] = self.cfg["upstream_url"]
        counts: dict[str, int] = {}
        for entry in self.entries.values():
            counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        state["last_run"] = {
            "at": now,
            "counts": counts,
            "upstream_tip": self.report["upstream_tip"],
        }
        config_mod.save_state(self.state_dir, state)


def apply_skips(
    git: Git, state: dict[str, Any], shas: Sequence[str], ref: str
) -> list[str]:
    messages = []
    for given in shas:
        key = given.strip().lower()
        matches = [s for s in state["pending"] if s.startswith(key)]
        full = matches[0] if len(matches) == 1 else git.resolve(key)
        if full and full not in state["pending"] and not git.is_ancestor(full, ref):
            full = None
        if not full:
            messages.append(f"--skip {given}: no such upstream commit.")
            continue
        old = state["pending"].pop(full, {})
        state["decided"][full] = {
            "subject": old.get("subject", ""),
            "outcome": "skipped",
            "reason": "Marked as skipped by you.",
            "decided_at": config_mod.now_iso(),
        }
        messages.append(f"Marked {full[:12]} as skipped.")
    return messages


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    state_dir = (args.state_dir or config_mod.default_state_dir()).resolve()
    state_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(state_dir)
    cfg = build_config(args, state_dir)
    lock = config_mod.RunLock(state_dir, cfg["lock_stale_hours"])
    try:
        lock.acquire()
    except config_mod.LockError as exc:
        log.error("%s", exc)
        run = SyncRun(args, cfg, config_mod.load_state(state_dir), state_dir)
        run.report["status"] = "stopped before making changes"
        run.report["message"] = str(exc)
        run.finish()
        return 2
    try:
        state = config_mod.load_state(state_dir)
        run = SyncRun(args, cfg, state, state_dir)
        if args.skip:
            for message in apply_skips(run.git, state, args.skip, cfg["upstream_ref"]):
                log.info("%s", message)
                run.notes.append(message)
            config_mod.save_state(state_dir, state)
        if args.report_only:
            return run.report_only()
        return run.execute()
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
