"""Markdown and HTML reports for an upstream sync run."""

from __future__ import annotations

import html
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

SECTIONS = [
    ("applied", "Applied", "Upstream commits added to your main branch in this run."),
    (
        "would_apply",
        "Would be applied",
        "Dry run: these would be applied in a normal run. Nothing was changed.",
    ),
    (
        "conflict",
        "Conflicts",
        "These could not be applied automatically because they clash with "
        "local changes. Nothing was changed for them.",
    ),
    (
        "verify_failed",
        "Failed the checks",
        "These applied cleanly but the quick checks failed, so they were "
        "taken back out.",
    ),
    (
        "needs_review",
        "Needs review",
        "No reliable decision could be made. They will be looked at again next "
        "week unless you mark them as skipped.",
    ),
    ("already_present", "Already present", "Your copy already has these changes."),
    ("skipped", "Skipped", "Not useful for this copy, with the reason."),
]

ATTENTION = {"conflict", "verify_failed", "needs_review"}

CSS = """
body{font-family:Segoe UI,Arial,sans-serif;background:#fff;color:#1f2328;
max-width:1100px;margin:2rem auto;padding:0 1rem;line-height:1.5}
h1{font-size:1.6rem;margin-bottom:.2rem}h2{font-size:1.2rem;margin-top:2rem;
border-bottom:1px solid #d0d7de;padding-bottom:.3rem}
.meta{color:#57606a}.note{color:#57606a;margin:.2rem 0 .8rem}
table{border-collapse:collapse;width:100%;font-size:.92rem}
th,td{border:1px solid #d0d7de;padding:.4rem .6rem;text-align:left;vertical-align:top}
th{background:#f6f8fa}code,pre{font-family:Consolas,monospace;font-size:.85rem}
pre{background:#f6f8fa;border:1px solid #d0d7de;padding:.7rem;overflow-x:auto;
white-space:pre-wrap}.badge{display:inline-block;padding:0 .5rem;border-radius:1rem;
background:#ddf4ff;color:#0969da;font-size:.8rem}.warn{background:#fff8c5;
color:#7d4e00}.bad{background:#ffebe9;color:#a40e26}.ok{background:#dafbe1;color:#116329}
"""


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def manual_commands(entry: dict[str, Any], run: dict[str, Any]) -> str:
    repo = run["repo"]
    pick = "git cherry-pick -x"
    if entry.get("is_merge"):
        pick += " -m 1"
    lines = [
        f"Set-Location -LiteralPath {_ps_quote(repo)}",
        "git status",
        f"{pick} {entry['sha']}",
        "# If git reports conflicts, edit the listed files, then:",
    ]
    files = entry.get("files") or []
    if files:
        lines.append("git add -- " + " ".join(_ps_quote(f) for f in files))
    else:
        lines.append("git add -u")
    lines += [
        "git cherry-pick --continue",
        "# To give up and return to where you were:",
        "git cherry-pick --abort",
    ]
    return "\n".join(lines)


def skip_command(sha: str, run: dict[str, Any]) -> str:
    extra = "".join(" " + _ps_quote(a) for a in run.get("script_args") or [])
    return (
        f"& {_ps_quote(run['python'])} {_ps_quote(run['script'])}{extra} "
        f"--skip {sha[:12]} --report-only"
    )


def _counts(run: dict[str, Any]) -> dict[str, int]:
    counts = {key: 0 for key, _, _ in SECTIONS}
    for entry in run.get("entries", []):
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    return counts


def _headline(run: dict[str, Any]) -> list[tuple[str, str]]:
    base = run.get("baseline") or {}
    usage = run.get("usage") or {}
    rows = [
        ("Run", f"{run.get('started', '')} ({run.get('mode', 'normal')})"),
        ("Result", run.get("status", "")),
        ("Repository", run.get("repo", "")),
        (
            "Upstream",
            str(run.get("upstream_url", ""))
            + (f" at {run['upstream_tip'][:12]}" if run.get("upstream_tip") else ""),
        ),
        (
            "Starting point",
            f"{str(base.get('sha') or '')[:12]} ({base.get('method', 'unknown')})",
        ),
        (
            "Reviewed up to",
            str(
                run.get("last_reviewed_after") or run.get("last_reviewed_before") or ""
            )[:12],
        ),
    ]
    if run.get("remaining"):
        rows.append(("Left for next run", f"{run['remaining']} newer commits"))
    if usage.get("calls"):
        rows.append(
            (
                "Model usage",
                f"{usage['calls']} calls, about "
                f"{usage.get('input_tokens', 0) + usage.get('cache_tokens', 0)} "
                f"input and {usage.get('output_tokens', 0)} output tokens"
                + (f", {usage['cost_usd']:.4f} USD" if usage.get("cost_usd") else ""),
            )
        )
    return rows


def render_markdown(run: dict[str, Any]) -> str:
    out = [f"# Upstream sync report, {run.get('date', '')}", ""]
    if run.get("message"):
        out += [f"**{run['message']}**", ""]
    for label, value in _headline(run):
        out.append(f"- **{label}:** {value}")
    counts = _counts(run)
    out += [
        "",
        " | ".join(f"{title}: {counts.get(key, 0)}" for key, title, _ in SECTIONS),
        "",
    ]
    for key, title, note in SECTIONS:
        entries = [e for e in run.get("entries", []) if e["status"] == key]
        if not entries:
            continue
        out += [f"## {title}", "", note, ""]
        for e in entries:
            out.append(f"### `{e['sha'][:10]}` {e.get('subject', '')}")
            out.append("")
            for label, field in (
                ("Category", "category"),
                ("Risk", "risk"),
                ("Benefit", "benefit"),
                ("Reason", "reason"),
                ("Details", "detail"),
                ("Local commit", "local_commit"),
            ):
                if e.get(field):
                    out.append(f"- {label}: {e[field]}")
            if e.get("files"):
                out.append(
                    "- Conflicting files: " + ", ".join(f"`{f}`" for f in e["files"])
                )
            if key in ("conflict", "verify_failed"):
                out += ["", "Apply it by hand in PowerShell:", "", "```powershell"]
                out += [manual_commands(e, run), "```"]
            if key in ATTENTION:
                out += ["", "Or mark it as skipped:", "", "```powershell"]
                out += [skip_command(e["sha"], run), "```"]
            out.append("")
    out += _verification_md(run)
    return "\n".join(out).rstrip() + "\n"


def _verification_md(run: dict[str, Any]) -> list[str]:
    checks = run.get("verification") or []
    notes = run.get("notes") or []
    if not checks and not notes:
        return []
    out = ["## Checks", ""]
    for note in notes:
        out.append(f"- {note}")
    for check in checks:
        out += ["", f"**{check['label']}:** {check['status']} ({check['summary']})"]
        for step in check.get("steps", []):
            if step.get("output"):
                out += ["", f"{step['name']} ({step['status']}):", "", "```text"]
                out += [step["output"], "```"]
    out.append("")
    return out


def _badge(status: str) -> str:
    cls = {"applied": "ok", "conflict": "bad", "verify_failed": "bad"}.get(
        status, "warn"
    )
    if status in ("skipped", "already_present"):
        cls = ""
    return f'<span class="badge {cls}">{html.escape(status.replace("_", " "))}</span>'


def render_html(run: dict[str, Any]) -> str:
    e = html.escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en-GB"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Upstream sync report, {e(run.get('date', ''))}</title>",
        f"<style>{CSS}</style></head><body>",
        f"<h1>Upstream sync report, {e(run.get('date', ''))}</h1>",
    ]
    if run.get("message"):
        parts.append(f"<p><strong>{e(run['message'])}</strong></p>")
    parts.append("<table>")
    for label, value in _headline(run):
        parts.append(f"<tr><th>{e(label)}</th><td>{e(str(value))}</td></tr>")
    parts.append("</table>")
    counts = _counts(run)
    parts.append(
        '<p class="meta">'
        + " &middot; ".join(f"{e(t)}: {counts.get(k, 0)}" for k, t, _ in SECTIONS)
        + "</p>"
    )
    for key, title, note in SECTIONS:
        entries = [x for x in run.get("entries", []) if x["status"] == key]
        if not entries:
            continue
        parts.append(f"<h2>{e(title)}</h2><p class='note'>{e(note)}</p>")
        parts.append(
            "<table><tr><th>Commit</th><th>What it does</th><th>Category</th>"
            "<th>Risk</th><th>Why</th></tr>"
        )
        for x in entries:
            why = x.get("reason") or ""
            if x.get("detail"):
                why = f"{why} {x['detail']}".strip()
            what = f"<strong>{e(x.get('subject', ''))}</strong>"
            if x.get("benefit"):
                what += f"<br>{e(x['benefit'])}"
            if x.get("files"):
                what += "<br>Conflicting files: " + ", ".join(
                    f"<code>{e(f)}</code>" for f in x["files"]
                )
            if key in ("conflict", "verify_failed"):
                what += (
                    "<br>Apply it by hand in PowerShell:<pre>"
                    + e(manual_commands(x, run))
                    + "</pre>"
                )
            if key in ATTENTION:
                what += (
                    "Or mark it as skipped:<pre>"
                    + e(skip_command(x["sha"], run))
                    + "</pre>"
                )
            parts.append(
                f"<tr><td><code>{e(x['sha'][:10])}</code><br>{_badge(key)}</td>"
                f"<td>{what}</td><td>{e(x.get('category') or '')}</td>"
                f"<td>{e(x.get('risk') or '')}</td><td>{e(why)}</td></tr>"
            )
        parts.append("</table>")
    checks = run.get("verification") or []
    notes = run.get("notes") or []
    if checks or notes:
        parts.append("<h2>Checks</h2>")
        if notes:
            parts.append("<ul>" + "".join(f"<li>{e(n)}</li>" for n in notes) + "</ul>")
        for check in checks:
            parts.append(
                f"<p><strong>{e(check['label'])}:</strong> {e(check['status'])} "
                f"({e(check['summary'])})</p>"
            )
            for step in check.get("steps", []):
                if step.get("output"):
                    parts.append(
                        f"<p>{e(step['name'])} ({e(step['status'])}):</p>"
                        f"<pre>{e(step['output'])}</pre>"
                    )
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def write_reports(state_dir: Path, run: dict[str, Any]) -> tuple[Path, Path]:
    folder = state_dir / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run.setdefault("date", datetime.now().strftime("%Y-%m-%d"))
    md_path = folder / f"upstream-sync-{stamp}.md"
    html_path = folder / f"upstream-sync-{stamp}.html"
    md_path.write_text(render_markdown(run), encoding="utf-8", newline="\n")
    html_path.write_text(render_html(run), encoding="utf-8", newline="\n")
    shutil.copyfile(md_path, folder / "latest.md")
    shutil.copyfile(html_path, folder / "latest.html")
    return md_path, html_path
