# Upstream Sync

This copy of OpenJarvis started as a snapshot of the public project at <https://github.com/open-jarvis/OpenJarvis>, without its git history. The upstream sync job runs once a week, looks at what has changed upstream since then, and applies the ones worth having here: security fixes, bug fixes and features that suit one person running OpenJarvis locally on Windows alongside an Android phone. Everything else is skipped and listed in a report with the reason.

The job works directly on the local `main` branch. It never pushes, never changes `origin` or any other remote, and never edits the git config, hooks or ignore files.

## What one run does

1. **Safety checks.** The run stops straight away, without changing anything, if the repository is not on `main`, if tracked files have uncommitted changes (untracked files are fine), if a merge, rebase, cherry-pick or revert is in progress, or if another sync is still running.
2. **Fetch.** Upstream `main` is fetched by URL into the private ref `refs/upstream-sync/main`. No remote is added.
3. **Starting point.** On the first run the job finds the upstream commit this copy was taken from. It looks for an upstream commit with exactly the same files as the local first commit. If there is none, it compares the local first commit with upstream commits from the 60 days before it and picks the one with the smallest difference. The choice and how it was made are saved and shown in every report.
4. **Pre-filter.** Upstream commits since the last review are taken oldest first, following upstream's main line (a merge commit counts as one change). Commits that only touch paths this copy does not use (such as `.github/`, macOS packaging or Linux service files) or files it writes itself (`README.md`, `CHANGELOG.md`, `NOTICE`, `docs/index.md`, `mkdocs.yml`), and pure release version bumps, are skipped without calling the model. Any commit that mentions security, a CVE or a vulnerability always goes to triage.
5. **Triage.** The remaining commits go to a small, low-cost model in batches. For each commit it gets the message, the `--stat` summary and a shortened diff, plus the list of files changed locally. It answers in JSON with a decision (`apply` or `skip`), a category, a one-sentence benefit in plain English, a risk level and a reason. A reply that is not valid JSON is retried once; if it is still unusable the commit is marked **needs review**.
6. **Apply.** Each commit marked `apply` is cherry-picked with `git cherry-pick -x`, so it keeps upstream's message and author and gains a `(cherry picked from commit ...)` line. Its changes to `README.md`, `CHANGELOG.md`, `NOTICE`, `docs/index.md` and `mkdocs.yml` are left out, because this copy writes its own, and so are its changes to paths in `irrelevant_paths` that no longer exist here (for example the removed desktop app). The report lists the files left out. If any other file conflicts, the cherry-pick is cancelled, the commit is recorded as a **conflict** and the run moves on to the next one.
7. **Checks.** Before applying, the job runs `ruff check` on the Python files the commits touch and `pytest` on the matching test files, so it knows which failures were already there. After applying, it runs the same checks again. If they show new failures, every commit from this run is taken back out (main returns to where it was at the start) and the commits are then tried one at a time, keeping those that pass.
8. **Report.** A Markdown and an HTML report are written, and the saved state is updated.

The upstream commit messages, their diffs and the names of locally changed files are sent to the triage model. Nothing else from the repository is sent.

## Running it by hand

From the repository folder in PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\upstream_sync\sync.py --dry-run
```

| Option | Effect |
|---|---|
| `--dry-run` | Fetches and triages, then reports what would be applied. Nothing in git changes. |
| `--no-llm` | Does not call the model. Commits that need a decision are listed as needs review and are triaged on the next normal run. |
| `--since <sha>` | Starts after this upstream commit instead of the saved starting point. |
| `--skip <sha> ...` | Marks commits as skipped so they stop appearing in reports. |
| `--report-only` | Writes a report of the items still waiting, without fetching or changing anything. |
| `--no-verify` | Applies without running the checks. |
| `--model`, `--model-command`, `--batch-size`, `--max-candidates` | Override the matching config values for one run. |

A sensible first step is a `--dry-run`, then reading the report before the first real run.

The job needs the folder with `main` checked out. If that folder is a git worktree without its own `.venv`, run it with the Python of the worktree that has one; the checks still test the code in the folder being synced:

```powershell
path\to\other\worktree\.venv\Scripts\python.exe scripts\upstream_sync\sync.py --dry-run
```

## Scheduling

These commands register a task that runs every Sunday at 10:00 while you are signed in. It also runs on battery power, and if the computer was off at that time it runs as soon as possible afterwards.

```powershell
Set-Location path\to\Koi-Jarvis
powershell -ExecutionPolicy Bypass -File .\scripts\upstream_sync\register-task.ps1
```

The task uses the repository's `.venv`, or the `.venv` of another worktree of the same repository when the folder has none. Use `-VenvPath` to choose one, and `-Day`, `-Time` (24-hour `HH:mm`), `-ExtraArguments "--dry-run"` or `-ShowConsole` to change the schedule or behaviour. To start the task straight away or remove it:

```powershell
Start-ScheduledTask -TaskName "OpenJarvis upstream sync"
powershell -ExecutionPolicy Bypass -File .\scripts\upstream_sync\unregister-task.ps1
```

## Reports and what to do with them

Everything lives in `%USERPROFILE%\.openjarvis\upstream-sync\` (set `OPENJARVIS_UPSTREAM_SYNC_HOME` or use `--state-dir` to move it):

| File | Contents |
|---|---|
| `reports\latest.html` | The most recent report. Dated copies sit next to it. |
| `state.json` | Starting point, last reviewed upstream commit, decisions and waiting items. |
| `config.json` | Your settings, if you create it. Only the keys in it replace the defaults. |
| `config.defaults.json` | Every default setting, rewritten on each run. Copy a key into `config.json` to change it. |
| `logs\sync-<date>.log` | Run log. |

Reports list what was applied, what was skipped and why, and three kinds of item that need you:

- **Conflicts** clash with local changes. The report shows the exact PowerShell commands to apply the commit by hand. Once it is in your history, the next run notices the `cherry picked from commit` line and stops listing it.
- **Failed the checks** applied cleanly but broke the checks, so they were taken back out. The report shows the check output.
- **Needs review** got no usable decision. They are triaged again on the next run.

Conflicts and failed checks are tried again on each run, because later upstream commits sometimes make them apply cleanly. To stop seeing one, mark it as skipped:

```powershell
.\.venv\Scripts\python.exe scripts\upstream_sync\sync.py --skip 1a2b3c4d5e --report-only
```

## Configuration

`config.json` overrides any of these defaults. The most useful keys:

| Key | Default | Meaning |
|---|---|---|
| `model_command` | `["claude"]` | Command that runs the triage model. The prompt is passed on standard input. |
| `model` | `"haiku"` | Model name passed to the command. |
| `model_args` | print mode, JSON output, all tools off | Arguments for the command. `{model}` and `{system_prompt}` are filled in. |
| `max_budget_usd_per_call` | `null` | Optional spending cap per call. |
| `batch_size` | `6` | Commits per model call. |
| `max_diff_chars_per_commit` | `3000` | Diff text sent per commit. Lock files are left out of the diff. |
| `max_prompt_chars` | `24000` | Upper limit for one call, roughly 6,000 tokens. |
| `max_candidates_per_run` | `40` | New upstream commits reviewed per run. The rest wait for the next run. |
| `irrelevant_paths` | `.github/`, macOS and Linux service paths, removed upstream features | Paths the pre-filter skips. A pattern ending in `/` is a folder; others use `*` wildcards. |
| `keep_local` | `README.md`, `CHANGELOG.md`, `NOTICE`, `docs/index.md`, `mkdocs.yml` | Exact paths whose upstream changes are always left out. |
| `profile` | Short description of this copy | Tells the model what counts as useful. |
| `verify.steps` | `ruff check`, then `pytest` | Checks after applying. `{python}`, `{python_files}` and `{test_files}` are filled in. |
| `verify.timeout_seconds` | `900` | Time limit for all checks in one pass. |

If `ruff` or `pytest` is not installed in the virtual environment, that check is listed as unavailable in the report and does not block the run.

## Cost

A typical week upstream brings 20 to 30 commits. After the pre-filter that is usually 4 or 5 model calls of about 5,000 input tokens each, so roughly 25,000 input and 3,000 output tokens a week. The first run after the copy was taken may cover more commits; it stops at `max_candidates_per_run` and continues the following week. The report shows the actual token use for each run.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests\scripts\test_upstream_sync.py -q
```

The tests build throwaway upstream and local repositories in a temporary folder and replace the model with a small fake command, so they never touch this repository or call a real model.
