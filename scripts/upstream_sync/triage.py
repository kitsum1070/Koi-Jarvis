"""Pre-filtering and model triage of upstream commits."""

from __future__ import annotations

import fnmatch
import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from upstream_sync.config import SYSTEM_PROMPT
from upstream_sync.gitutil import CommitInfo, Git, run_process

log = logging.getLogger("upstream_sync")

DECISIONS = {"apply", "skip"}
CATEGORIES = {"security", "bugfix", "feature", "performance", "docs", "ci", "other"}
RISKS = {"low", "medium", "high"}
EM_DASH = chr(0x2014)
EN_DASH = chr(0x2013)


@dataclass
class Candidate:
    info: CommitInfo
    security_hint: bool = False
    stat: str = ""
    diff: str = ""

    @property
    def sha(self) -> str:
        return self.info.sha


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_tokens: int = 0
    cost_usd: float = 0.0
    prompt_chars: int = 0
    errors: list[str] = field(default_factory=list)

    def add(self, wrapper: dict[str, Any], prompt_chars: int) -> None:
        usage = wrapper.get("usage") or {}
        self.input_tokens += int(usage.get("input_tokens") or 0)
        self.output_tokens += int(usage.get("output_tokens") or 0)
        self.cache_tokens += int(usage.get("cache_read_input_tokens") or 0)
        self.cache_tokens += int(usage.get("cache_creation_input_tokens") or 0)
        self.cost_usd += float(wrapper.get("total_cost_usd") or 0.0)
        self.prompt_chars += prompt_chars


class ModelError(RuntimeError):
    pass


class ModelUnavailable(ModelError):
    pass


# Pre-filter -----------------------------------------------------------------


def path_matches(path: str, patterns: Sequence[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    for pattern in patterns:
        if pattern.endswith("/"):
            if path.startswith(pattern):
                return True
        elif "/" in pattern:
            if fnmatch.fnmatchcase(path, pattern):
                return True
        elif fnmatch.fnmatchcase(name, pattern):
            return True
    return False


def prefilter(info: CommitInfo, cfg: dict[str, Any]) -> tuple[str, str, bool]:
    """Return (route, reason, security_hint); route is "triage" or "skip"."""
    security = bool(re.search(cfg["security_pattern"], info.message, re.IGNORECASE))
    if security:
        return "triage", "mentions security", True
    if not info.files:
        return "skip", "Changes no files.", False
    keep_local = cfg.get("keep_local", ())
    if all(
        p in keep_local or path_matches(p, cfg["irrelevant_paths"]) for p in info.files
    ):
        sample = ", ".join(info.files[:3]) + (" ..." if len(info.files) > 3 else "")
        return (
            "skip",
            f"Only touches paths this copy does not use or writes itself ({sample}).",
            False,
        )
    bump = re.search(cfg["version_bump_pattern"], info.subject, re.IGNORECASE)
    if bump:
        names = {p.rsplit("/", 1)[-1] for p in info.files}
        version_names = {v.rsplit("/", 1)[-1] for v in cfg["version_files"]}
        if names <= version_names:
            return "skip", "Release version bump only.", False
    return "triage", "", False


# Prompt ---------------------------------------------------------------------


def render_commit(cand: Candidate, index: int, cfg: dict[str, Any]) -> str:
    info = cand.info
    message = info.message
    if len(message) > cfg["max_message_chars"]:
        message = message[: cfg["max_message_chars"]] + " ... (message truncated)"
    kind = "merge (applied against its first parent)" if info.is_merge else "commit"
    if cand.security_hint:
        kind += ", mentions security: check it carefully"
    return (
        f"### Commit {index}: sha={info.sha[:12]} ({kind}, {info.date[:10]})\n"
        f"Message:\n{message}\n\nFiles (--stat):\n{cand.stat}\n\n"
        f"Diff:\n{cand.diff}\n"
    )


def local_summary(files: Sequence[str], limit: int) -> str:
    if not files:
        return "None."
    if len(files) <= limit:
        return "\n".join(f"- {f}" for f in files)
    counts: dict[str, int] = {}
    for f in files:
        top = "/".join(f.split("/")[:2]) if "/" in f else f
        counts[top] = counts.get(top, 0) + 1
    rows = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return f"{len(files)} files, grouped by folder:\n" + "\n".join(
        f"- {name} ({n} files)" for name, n in rows
    )


def build_prompt(
    rendered: Sequence[str],
    shas: Sequence[str],
    cfg: dict[str, Any],
    local_files: Sequence[str],
    note: str = "",
) -> str:
    sha_list = ", ".join(s[:12] for s in shas)
    parts = [
        f"Project: {cfg['profile']}",
        "",
        "Files changed locally in this copy (higher conflict risk if a commit "
        "touches them):",
        local_summary(local_files, cfg["max_local_files_listed"]),
        "",
        "For each commit below decide whether to apply it to the private copy.",
        f"Reply with JSON only, exactly this shape, one entry per commit ({sha_list}):",
        '{"commits": [{"sha": "<sha as given>", "decision": "apply or skip", '
        '"category": "security, bugfix, feature, performance, docs, ci or other", '
        '"benefit": "<one sentence in plain English for a non-technical reader>", '
        '"risk": "low, medium or high", "reason": "<short reason for the decision>"}]}',
    ]
    if note:
        parts += ["", note]
    parts += ["", *rendered]
    return "\n".join(parts)


def make_batches(
    cands: Sequence[Candidate], cfg: dict[str, Any]
) -> list[list[Candidate]]:
    batches: list[list[Candidate]] = []
    current: list[Candidate] = []
    size = 0
    budget = cfg["max_prompt_chars"] - 3000  # room for instructions
    for cand in cands:
        length = len(render_commit(cand, 0, cfg))
        if current and (len(current) >= cfg["batch_size"] or size + length > budget):
            batches.append(current)
            current, size = [], 0
        current.append(cand)
        size += length
    if current:
        batches.append(current)
    return batches


# Model call -----------------------------------------------------------------


def model_argv(cfg: dict[str, Any]) -> list[str]:
    values = {"model": cfg["model"], "system_prompt": SYSTEM_PROMPT}
    argv = list(cfg["model_command"])
    for arg in cfg["model_args"]:
        for key, value in values.items():
            arg = arg.replace("{" + key + "}", value)
        argv.append(arg)
    if cfg.get("max_budget_usd_per_call"):
        argv += ["--max-budget-usd", str(cfg["max_budget_usd_per_call"])]
    return argv


def call_model(
    prompt: str, cfg: dict[str, Any], cwd: Path
) -> tuple[str, dict[str, Any]]:
    """Run the configured command with the prompt on stdin.

    Returns the model's text and the JSON wrapper printed by the command.
    """
    argv = model_argv(cfg)
    try:
        result = run_process(
            argv, cwd=cwd, input_text=prompt, timeout=cfg["model_timeout_seconds"]
        )
    except subprocess.TimeoutExpired as exc:
        raise ModelError(f"Model command timed out after {exc.timeout} s") from exc
    except FileNotFoundError as exc:
        raise ModelUnavailable(f"Model command not found: {argv[0]}") from exc
    except OSError as exc:
        raise ModelUnavailable(f"Model command could not start: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-500:]
        raise ModelError(f"Model command exited with {result.returncode}: {detail}")
    try:
        wrapper = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ModelError(f"Model command did not print JSON: {exc}") from exc
    if not isinstance(wrapper, dict):
        raise ModelError("Model command printed JSON that is not an object")
    if wrapper.get("is_error"):
        raise ModelError(f"Model reported an error: {str(wrapper.get('result'))[:300]}")
    text = wrapper.get("result")
    if not isinstance(text, str):
        raise ModelError("Model output has no text result")
    return text, wrapper


# Parsing --------------------------------------------------------------------


def _extract_json(text: str) -> Any:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    start = min(
        (i for i in (cleaned.find("{"), cleaned.find("[")) if i >= 0), default=-1
    )
    end = max(cleaned.rfind("}"), cleaned.rfind("]"))
    if start < 0 or end <= start:
        raise ValueError("no JSON found in the reply")
    return json.loads(cleaned[start : end + 1])


def clean_text(value: Any, limit: int = 300) -> str:
    text = " ".join(str(value).split())
    text = text.replace(EM_DASH, " - ").replace(EN_DASH, "-")
    return text[:limit]


def parse_reply(
    text: str, shas: Sequence[str]
) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Validate a triage reply.

    Returns (valid results keyed by full sha, error message keyed by full sha
    for every commit without a valid entry).
    """
    errors: dict[str, str] = {}
    try:
        data = _extract_json(text)
    except (ValueError, json.JSONDecodeError) as exc:
        return {}, {sha: f"invalid JSON ({exc})" for sha in shas}
    entries = data.get("commits") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        return {}, {sha: "reply has no commits list" for sha in shas}

    results: dict[str, dict[str, str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        given = str(entry.get("sha", "")).strip().lower()
        if len(given) < 7:
            continue
        matches = [s for s in shas if s.startswith(given) or given.startswith(s)]
        if len(matches) != 1:
            continue
        sha = matches[0]
        problem = _validate(entry)
        if problem:
            errors[sha] = problem
            continue
        results[sha] = {
            "decision": str(entry["decision"]).strip().lower(),
            "category": str(entry["category"]).strip().lower(),
            "benefit": clean_text(entry["benefit"]),
            "risk": str(entry["risk"]).strip().lower(),
            "reason": clean_text(entry["reason"]),
        }
        errors.pop(sha, None)
    for sha in shas:
        if sha not in results and sha not in errors:
            errors[sha] = "missing from the reply"
    return results, errors


def _validate(entry: dict[str, Any]) -> str:
    def norm(key: str) -> str:
        return str(entry.get(key, "")).strip().lower()

    if norm("decision") not in DECISIONS:
        return f"bad decision {entry.get('decision')!r}"
    if norm("category") not in CATEGORIES:
        return f"bad category {entry.get('category')!r}"
    if norm("risk") not in RISKS:
        return f"bad risk {entry.get('risk')!r}"
    for key in ("benefit", "reason"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            return f"missing {key}"
    return ""


# Orchestration --------------------------------------------------------------

Runner = Callable[[str, dict[str, Any], Path], tuple[str, dict[str, Any]]]


def prepare(
    git: Git, info: CommitInfo, cfg: dict[str, Any], security: bool
) -> Candidate:
    return Candidate(
        info=info,
        security_hint=security,
        stat=git.diff_stat(info, cfg["max_stat_lines"]),
        diff=git.diff_text(info, cfg["max_diff_chars_per_commit"], cfg["diff_exclude"]),
    )


def triage(
    cands: Sequence[Candidate],
    cfg: dict[str, Any],
    local_files: Sequence[str],
    cwd: Path,
    runner: Runner = call_model,
) -> tuple[dict[str, dict[str, str]], dict[str, str], Usage]:
    """Triage candidates in batches.

    Returns (decisions keyed by sha, needs-review reasons keyed by sha, usage).
    Each batch gets one retry for the commits whose entries were invalid.
    """
    decided: dict[str, dict[str, str]] = {}
    review: dict[str, str] = {}
    usage = Usage()
    unavailable = ""

    for batch in make_batches(cands, cfg):
        if unavailable:
            review.update({c.sha: unavailable for c in batch})
            continue
        todo = list(batch)
        note = ""
        for attempt in range(2):
            shas = [c.sha for c in todo]
            rendered = [render_commit(c, i + 1, cfg) for i, c in enumerate(todo)]
            prompt = build_prompt(rendered, shas, cfg, local_files, note)
            try:
                usage.calls += 1
                text, wrapper = runner(prompt, cfg, cwd)
                usage.add(wrapper, len(prompt))
                results, errors = parse_reply(text, shas)
            except ModelUnavailable as exc:
                unavailable = str(exc)
                usage.errors.append(unavailable)
                results, errors = {}, {s: unavailable for s in shas}
            except ModelError as exc:
                usage.errors.append(str(exc))
                log.warning("Triage call failed: %s", exc)
                results, errors = {}, {s: str(exc) for s in shas}
            decided.update(results)
            todo = [c for c in todo if c.sha in errors]
            if not todo or unavailable:
                break
            note = (
                "Your previous reply could not be used ("
                + "; ".join(sorted(set(errors.values())))[:300]
                + "). Reply again with valid JSON only, using the exact shape above."
            )
        for cand in todo:
            reason = errors[cand.sha]
            if not unavailable:
                reason = f"Triage reply unusable after a retry: {reason}"
            review[cand.sha] = reason
    return decided, review, usage
