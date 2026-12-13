# Changelog

Notable changes to Koi-Jarvis. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Koi-Jarvis starts from a snapshot of OpenJarvis taken on 11 November 2026. Changes to OpenJarvis before then are in the [OpenJarvis changelog](https://github.com/open-jarvis/OpenJarvis/blob/main/CHANGELOG.md).

## [Unreleased]

### Changed

- The weekly upstream check keeps this copy's own README, changelog and notice, and leaves out upstream changes to files removed here, so those commits apply instead of stopping as conflicts.
- CI also checks the desktop buddy (formatting, types, tests, build and a dependency audit), and Dependabot covers its packages.

### Removed

- OpenJarvis's savings leaderboard, its giveaway invitation and the dashboard's usage analytics. The analytics client no longer has a default destination and `jarvis init` no longer asks about it; see `docs/telemetry.md` to point it at your own PostHog project.

## [0.1.0] - 2026-12-12

### Added

- Desktop buddy: Koi, a pixel-art companion that sits above the taskbar. She chats with Jarvis, shows what it is doing while tools run, shows reminders in her speech bubble and displays synced lyrics. `jarvis buddy` starts her.
- PC control tools for Windows: media playback and volume, synced lyrics, reminders shown as Windows notifications, background music, opening apps, websites, folders and documents, and starting coding sessions in a chosen folder.
- Weather and Google Calendar tools.
- Quick commands: short requests such as "pause" or "volume 40" run straight away without waiting for the model.
- Voice Clip: an Android phone becomes a microphone and remote keyboard over HTTPS. Speech is recognised on the PC, cleaned up and pasted into the active window, or sent to Jarvis with the reply shown on the phone.
- Quick lists: tasks and named lists from Telegram or any other channel (`/add`, `/list`, `/done`, `/reopen`) and from chat.
- IG Digest: collects reels from a separate Instagram account, transcribes them and grades each one Gold, Silver, Bronze or Trash. The dashboard has a page for the results.
- Operators record metrics for every run (`jarvis operators metrics`), may only call tools whose capabilities their manifest declares, and have their own rate limits.
- Channel bindings are restored when the server starts.
- Translation of replies in the dashboard and of selected text in the buddy.
- Dashboard: dark theme, full keyboard use (press `?` for the shortcuts), an IG Digest page and a Get Started page.
- The local server only answers its own host names, and refuses changes and WebSocket connections that come from other websites.
- The system prompt includes today's date.
- The Ollama engine accepts a `keep_alive` setting so the model stays loaded between messages.
- `jarvis start` writes a timestamped server log that rotates.
- `scripts/jarvis_scenarios.py` replays conversations against the real model with fake tools, and `scripts/jarvis_traces.py` shows what the model replied and which tools it called.
- A weekly check for OpenJarvis changes worth bringing in (`scripts/upstream_sync`).
- `scripts/setup.ps1` installs everything after a clone (Python and Node packages, the Rust extension, the buddy build, the model and a first `config.toml`) and can be run again after pulling changes.
- A Jarvis shortcut (`scripts/windows/install-shortcuts.ps1`) that starts Ollama, the server, the dashboard and the buddy, shows progress while they start, and stops the server again when you quit.

### Changed

- The app, command line messages, dashboard and documentation site are called Koi-Jarvis. The `jarvis` command, the `openjarvis` package and the `~/.openjarvis` folder keep their names.
- The built-in system prompt names the assistant Koi-Jarvis.
- Dependencies upgraded, clearing the known advisories in the core, server and cloud inference extras.
- Sites, folders and the default coding session folder that only one PC knows about are set in `config.toml` instead of in code.
- CI runs lint, Rust, Linux and Windows tests, the dashboard build, a security scan and the docs build. Dependabot checks monthly.
- The evaluation framework's own tests moved to `tests/evals/framework`, so CI runs them.
- Dashboard requests for telemetry, traces and uploads send the API key like every other request.
- The server no longer trusts the Tauri webview origins by default; every Tauri app on the machine shares them.

### Removed

- The Tauri desktop app, its release workflow and the dashboard code that only ran inside it. The dashboard runs in the browser.
- The Settings controls that only worked in the desktop app: updates, inference source and cloud provider keys. The Tavily key for web search stays.
- OpenJarvis's release, installer test, issue bot and clone tracking workflows.
- OpenJarvis's contributor guide, code of conduct and review notes.
- Files nothing used: the root `desktop/` folder with a 73 MB macOS Ollama binary, an unused design prototype, old logo and demo art, a PostHog server script, a duplicate Pearl converter script, and unused buddy sprites.
