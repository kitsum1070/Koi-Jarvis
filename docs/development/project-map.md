# Project map

Where each part of Koi-Jarvis lives, what it is responsible for and how the parts talk to each other. Read this before changing code that crosses more than one part.

## The parts

| Part | Folder | Built with | Started by |
|---|---|---|---|
| Server and agents | `src/openjarvis` | Python 3.12, FastAPI, Click | `jarvis serve` (foreground) or `jarvis start` (background) |
| Command line | `src/openjarvis/cli` | Click | the `jarvis` command |
| Web dashboard | `frontend` | React, Vite, Tailwind, Zustand | `jarvis gui` (Vite dev server), or served from `src/openjarvis/server/static` after `npm run build` |
| Desktop buddy | `apps/desktop-buddy` | Electron, React, TypeScript | `jarvis buddy` |
| Voice Clip | `src/openjarvis/voiceclip` | Python standard library HTTPS server, one HTML page | `jarvis voiceclip` or the `start_voice_clip` tool |
| Rust extension | `rust` | Rust, PyO3, maturin | imported by Python as `openjarvis_rust` |
| Launcher | `scripts/windows` | PowerShell, VBScript | the Jarvis shortcut from `install-shortcuts.ps1`; starts Ollama, the server, the dashboard and the buddy |

The buddy, PC control, lyrics, reminders, media control and Voice Clip need Windows. The server, the command line and the dashboard also run on Linux and macOS.

## Ports

| Port | What listens | Who connects |
|---|---|---|
| 8000 | Jarvis server | dashboard, buddy, Voice Clip, command line |
| 5173 | Vite dev server for the dashboard | the browser; it forwards `/v1`, `/api` and `/health` to 8000 |
| 11434 | Ollama | the server's engine; the buddy when its own fallback model is Ollama |
| 8443 | Voice Clip | the phone's browser |

The server, Vite and Ollama listen on 127.0.0.1. Voice Clip has to be reachable from the phone, so it listens on the address set by `[voiceclip] bind` (for example a USB tethering address), or on every interface with `--public`.

## How a message is answered

1. The dashboard, the buddy or Voice Clip sends `POST /v1/chat/completions` to the server (`server/routes.py`). Telegram and other channels arrive through `server/channel_bridge.py`.
2. The server picks the agent from `[server] agent` in `config.toml`, by default `orchestrator` (`agents/orchestrator.py`).
3. The orchestrator first tries the quick commands in `agents/quick_commands.py`. A message such as "pause" or "volume 40" runs its tool straight away and never reaches the model.
4. Otherwise the model gets the system prompt, the conversation and the tool definitions, and may call tools. The system prompt is built by `prompt/builder.py`: the built-in identity from `[agent] default_system_prompt`, then `~/.openjarvis/SOUL.md` and today's date.
5. Every tool call goes through `ToolExecutor` (`tools/_stubs.py`), which applies the rate limit, the capability check from `security/capabilities.py`, taint tracking and confirmation, in that order.
6. The reply streams back as server-sent events. Tool start and end events also go out on the `/v1/agents/events` WebSocket, which the buddy uses to change Koi's face.

Telemetry and traces of every request are written to SQLite files in `~/.openjarvis`. `scripts/jarvis_traces.py` reads them.

## Who calls which part of the server

| Client | Main endpoints |
|---|---|
| Dashboard | `/v1/chat/completions`, `/v1/models`, `/v1/managed-agents`, `/v1/connectors`, `/v1/igdigest`, `/v1/translate`, `/v1/telemetry`, `/v1/traces`, `/v1/agents/events` |
| Buddy | `/v1/chat/completions`, `/v1/agents/events`, `/v1/lyrics` and its `/v1/lyrics/stream` WebSocket, `/v1/buddy`, `/v1/translate` |
| Voice Clip | `/v1/info`, `/v1/models`, `/v1/chat/completions` |

When an API key is set (`OPENJARVIS_API_KEY` or `[server.auth] api_key`), every client sends it as a Bearer token, and WebSockets pass it in the `openjarvis.auth.v1` subprotocol. Most request and event shapes are written by hand on both sides, so a change to a route or event has to be made in the server, `frontend/src/lib/api.ts` and `apps/desktop-buddy/src/main/jarvis/client.ts` together. The values all three must agree on (the WebSocket subprotocol, the tools the buddy may call, the translation languages and limits) live in `client-contract.json`, copied byte for byte into `src/openjarvis/server`, `frontend/src/lib` and `apps/desktop-buddy/src/shared`; `tests/server/test_client_contract.py` fails when the copies drift. The lyrics snapshot the buddy reads is pinned by `apps/desktop-buddy/src/shared/lyrics-snapshot.example.json`, checked from both sides.

## Settings and data

| Where | What |
|---|---|
| `~/.openjarvis/config.toml` | All settings. `OPENJARVIS_HOME` moves the whole folder. |
| `~/.openjarvis/SOUL.md` | The assistant's persona and house rules, added to the system prompt after the built-in identity. |
| `~/.openjarvis/*.db` | SQLite stores: telemetry, traces, memory, agents, scheduler, reminders, quick lists, lyrics. |
| `~/.openjarvis/voiceclip`, `~/.openjarvis/igdigest` | Voice Clip certificates, token and clips; IG Digest collection and thumbnails. |
| `%APPDATA%\desktop-assistant` | The buddy's own settings and its encrypted keys for fallback models. |

Sections that only one feature reads, such as `[voiceclip]`, `[lyrics]`, `[reminders]`, `[tools.open_on_pc]` and `[tools.coding_session]`, are read by that feature through `core/user_config.py` and are not part of `JarvisConfig` in `core/config.py`.

## Code added by Koi-Jarvis

Everything else in `src/openjarvis` comes from OpenJarvis. Keeping changes to those files small makes it easier to bring in later OpenJarvis fixes (see [Upstream Sync](upstream-sync.md)).

| Area | Files |
|---|---|
| Feature packages | `voiceclip`, `igdigest`, `lyrics`, `media`, `reminders`, `quick_lists` |
| Windows helpers | `platform/windows.py` (windows, PowerShell, ports, Start menu apps) and `platform/processes.py` (Job Object, process records) |
| Settings | `core/user_config.py` |
| Tools | `tools/open_on_pc.py`, `coding_session.py`, `media_control.py`, `music.py`, `lyrics.py`, `reminders.py`, `quick_lists.py`, `voice_clip.py`, `startpage.py`, `google_calendar.py`, `open_meteo_weather.py`, `igdigest_tools.py`, `record_metric.py` |
| Server | `server/buddy_routes.py`, `lyrics_routes.py`, `translate_routes.py`, `chinese_script.py`, `igdigest_routes.py`, `channel_restore.py`, `origin_guard.py`, `morning_summary.py`, `summary_routes.py` |
| Agents | `agents/quick_commands.py`, `reply_evidence.py`, `claude_code_runner/chat.mjs` |
| Operators and scheduling | `operators/runtime.py`, `telemetry/operator_metrics.py`, `scheduler/service.py`, `scheduler/timezones.py` |
| Command line | `cli/buddy_cmd.py`, `voiceclip_cmd.py`, `igdigest_cmd.py`, `server_log.py` |
| Speech | `speech/sensevoice.py` |

The feature packages and `platform` sit below the tools, server and CLI and never import them (`tests/test_layering.py` checks this). Shared services therefore live in the feature packages: the background music player is `media/music_player.py`, and `tools/music.py` only exposes it as tools. `speech/sensevoice.py` is a thin backend over Voice Clip's recogniser, so both use one model, dictionary and `[voiceclip]` settings.

## Adding a tool

1. Write the tool in `src/openjarvis/tools/` and register it with `@ToolRegistry.register("tool_name")`. Use a string literal: `tests/security/test_capabilities.py` finds tools by reading the decorators.
2. Import the module in `src/openjarvis/tools/__init__.py`.
3. Add its capabilities to `DEFAULT_TOOL_CAPABILITIES` in `src/openjarvis/security/capabilities.py`.
4. If the buddy should call it, add the name to `buddyTools` in the three copies of `client-contract.json` and to `apps/desktop-buddy/src/main/tools/registry.ts`.
5. Add unit tests under `tests/tools/`, and add the conversations that should use it to `scripts/jarvis_scenarios.toml`.

## Tests and checks

| Part | Command | Runs in CI |
|---|---|---|
| Python | `uv run pytest tests/ -m "not live and not cloud and not hub"` | Linux, full suite; Windows, a small subset |
| Python lint | `uv run ruff check src tests` and `uv run ruff format --check src tests` | yes |
| Real model | `.venv\Scripts\python.exe scripts\jarvis_scenarios.py --runs 3` | no, needs Ollama and the model |
| Dashboard | `npm test` and `npm run build` in `frontend` | yes |
| Buddy | `npm run check` in `apps/desktop-buddy` (format, types, tests, build) | yes, on Windows |
| Voice Clip page | `tests/voiceclip/test_page_js.py`, which runs the page's JavaScript tests with Node | with the Python suite |
| Rust | `cargo clippy` and `cargo test --workspace` in `rust` | yes |

The unit tests replace the model with mock engines. A change to prompts, tool descriptions or quick commands is only done when the scenarios pass on the real model too. About a hundred Python tests fail on Windows only, for platform reasons such as file permissions and path separators; CI runs the full suite on Linux.

## Releasing

The version comes from git tags: `jarvis --version` shows `X.Y.Z` when installed from the commit tagged `vX.Y.Z`, and the next patch number with `.devN` after N more commits.

1. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - <date>` and add an empty `## [Unreleased]` above it.
2. Commit that and push `main`.
3. Tag the commit and push the tag: `git tag vX.Y.Z`, then `git push origin vX.Y.Z`.
4. The installed version only changes when the package is rebuilt: run `uv sync --inexact --reinstall-package openjarvis`, then check `jarvis --version`.

## Folders at the top level

| Folder | Contents |
|---|---|
| `apps` | The desktop buddy. |
| `assets` | The logo shown in reminder notifications and the Slack app icon. |
| `configs` | Presets for `jarvis init --preset`. |
| `deploy` | Docker, systemd, launchd and Windows service files from OpenJarvis. |
| `docs` | This documentation site (`mkdocs.yml`). |
| `examples` | OpenJarvis examples used by the tutorials. |
| `frontend` | The web dashboard. |
| `rust` | The Rust workspace behind `openjarvis_rust`. |
| `scripts` | `setup.ps1`, the Windows launcher in `windows`, scenario and trace tools, the upstream check, lyrics evaluation, and OpenJarvis's Linux and macOS installers. |
| `src/openjarvis` | The Python package. |
| `tests` | Python tests, laid out like `src/openjarvis`. |
