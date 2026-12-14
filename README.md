# Koi-Jarvis

A personal assistant that runs on your own Windows PC. A 9B model served by Ollama does the thinking on a consumer graphics card, and you talk to it through a pixel-art companion on the desktop, a web dashboard, Telegram or your phone.

<p align="center">
  <img src="docs/assets/desktop-buddy.png" alt="Koi, the desktop buddy, greeting you in her speech bubble above a message box" width="320">
</p>

Koi-Jarvis is built on [OpenJarvis](https://github.com/open-jarvis/OpenJarvis), a framework for building AI agents that run on your own hardware. [Built on OpenJarvis](#built-on-openjarvis) explains which parts come from the framework.

## What it does

| Feature | |
|---|---|
| [Desktop buddy](docs/user-guide/desktop-buddy.md) | Koi sits above the taskbar. Hover over her to type a message: her face shows what Jarvis is doing and her speech bubble shows the reply. Built with Electron, React and TypeScript. |
| [PC control](docs/user-guide/pc-control.md) | Plays and pauses media, shows synced lyrics under the buddy, changes the volume, sets reminders that pop up on screen, opens apps, websites, folders and documents, and starts coding sessions in a chosen folder. |
| [Voice Clip](docs/user-guide/voice-clip.md) | Turns an Android phone into a microphone and remote keyboard. The PC recognises the speech locally (Cantonese, English, Mandarin and Japanese), cleans it up and pastes it into the active window, or sends it to Jarvis as a question and shows the reply on the phone. |
| [Quick lists](docs/user-guide/quick-lists-telegram.md) | Add a task or a list item in one short message from Telegram or any other connected channel, and tick it off later. |
| [IG Digest](docs/user-guide/ig-digest.md) | Every three days a separate Instagram account collects new reels and transcribes them. A judge grades each reel Gold, Silver, Bronze or Trash, so only the useful ones reach the dashboard. |
| [Operators](docs/user-guide/operators.md) | Scheduled agents record metrics for every run. They can only call tools whose capabilities their manifest declares, and each one has its own rate limits. |
| [Dashboard](docs/user-guide/keyboard.md) | A dark web dashboard for chat, agents, logs and IG Digest that works fully from the keyboard. Press **?** on any page to see the shortcuts. |

## Testing against the real model

The unit tests run against mock engines, so they can pass even when the real model gets something wrong. A 9B model follows tool descriptions loosely, and sometimes says it has done something without calling the tool. Two scripts cover that gap:

- `scripts/jarvis_scenarios.py` replays conversations from `scripts/jarvis_scenarios.toml` against the real model, using the same configuration, system prompt and tool definitions as the server. Every tool is replaced by a fake that records the call, so nothing actually happens on the PC. The model's output varies between runs, so each scenario runs several times and only passes if every run does.
- `scripts/jarvis_traces.py` shows what the model replied, which tools it called and what they returned, over a chosen time window.

Each bug is first added to the scenario file as the conversation that went wrong, and fixed once it fails there.

```powershell
.venv\Scripts\python.exe scripts\jarvis_scenarios.py --runs 3
```

```powershell
uv run pytest tests/ -m "not live and not cloud and not hub"
```

## Getting started

You need Windows 10 or 11, [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) 22.22 or later, [Rust](https://rustup.rs/) with the Visual Studio C++ build tools, and [Ollama](https://ollama.com/). The setup script names the install command for anything missing. The buddy, PC control and Voice Clip only work on Windows.

```powershell
git clone https://github.com/kitsum1070/Koi-Jarvis.git
Set-Location Koi-Jarvis
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```

The setup script installs the Python and Node packages, builds the Rust extension and the buddy, downloads `qwen3.5:9b` and writes `~/.openjarvis/config.toml` on the first run. Run it again after pulling changes; it keeps your settings.

To start everything from one shortcut, add a **Jarvis** entry to the Start menu (`-Desktop` and `-StartAtSignIn` add more shortcuts):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-shortcuts.ps1
```

The shortcut starts Ollama, the server, the dashboard and the buddy. With Firefox installed, the dashboard gets its own window and the server stops once that window and the buddy are both closed; otherwise the dashboard opens in your default browser. **Quit Jarvis** in the buddy's tray menu always stops everything. To start the parts by hand instead, run `.venv\Scripts\jarvis.exe gui` for the server and dashboard, and `.venv\Scripts\jarvis.exe buddy` in a second window.

The guides under [docs/user-guide](docs/user-guide) cover each feature's settings, and the [project map](docs/development/project-map.md) shows how the server, dashboard, buddy and Voice Clip fit together.

## Built on OpenJarvis

Koi-Jarvis started from a snapshot of [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) taken in November 2026. OpenJarvis provides the framework underneath: agents, inference engines, memory, tools, channels, telemetry, the `jarvis` command line and the evaluation tools. It is developed at Hazy Research and the Scaling Intelligence Lab at Stanford. Its [documentation](https://open-jarvis.github.io/OpenJarvis/) and [paper](https://arxiv.org/abs/2605.17172) describe the framework itself.

The first commit in this repository is that snapshot, without one 77 MB macOS Ollama binary, so the changes since then can be listed against it:

```powershell
git diff --stat (git rev-list --max-parents=0 HEAD) HEAD
```

A [weekly check](docs/development/upstream-sync.md) flags new OpenJarvis releases worth bringing in.

## Licence

Apache License 2.0, the same licence as OpenJarvis. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Koi and the dog in `apps/desktop-buddy/assets` were drawn by Kit Sum Chan.
