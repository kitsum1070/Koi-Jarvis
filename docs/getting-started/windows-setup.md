---
title: Windows setup
description: Install Koi-Jarvis from a clone of the repository on Windows 10 or 11
---

# Windows setup

Koi-Jarvis runs from a clone of the repository on Windows 10 or 11. The buddy, PC control and Voice Clip only work on Windows.

## Requirements

| Tool | Used for |
|---|---|
| [uv](https://docs.astral.sh/uv/) | The Python environment in `.venv` |
| [Node.js](https://nodejs.org/) 22.22 or later | Building the dashboard and the buddy |
| [Rust](https://rustup.rs/) with the Visual Studio C++ build tools | Building the Rust extension |
| [Ollama](https://ollama.com/) | Serving the model |

The setup script checks for each of them and prints the install command for anything missing.

## Install

```powershell
git clone https://github.com/kitsum1070/Koi-Jarvis.git
Set-Location Koi-Jarvis
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```

The script installs the Python packages into `.venv`, builds the Rust extension (a few minutes the first time), installs the dashboard's and the buddy's packages, builds the buddy and downloads `qwen3.5:9b`. On the first run it also writes `~/.openjarvis/config.toml`. Nothing outside the folder is changed apart from the package caches, Ollama's models and `~/.openjarvis`.

| Option | Effect |
|---|---|
| `-Model <name>` | Downloads another Ollama model and makes it the default on the first run |
| `-Extras <name>` | Installs more optional extras from `pyproject.toml`, for example `-Extras browser` for the Chrome automation IG Digest uses |
| `-SkipModel` | Skips the model download, so Ollama is not needed yet |

## Start Jarvis

Add a **Jarvis** entry to the Start menu. `-Desktop` adds a desktop shortcut and `-StartAtSignIn` starts Jarvis when you sign in:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-shortcuts.ps1
```

The shortcut starts Ollama, the server, the dashboard and the buddy. With Firefox installed, the dashboard gets its own window and the server stops once that window and the buddy are both closed; otherwise the dashboard opens in your default browser. **Quit Jarvis** in the buddy's tray menu always stops everything.

To start the parts by hand, run the server and dashboard in one window and the buddy in another:

```powershell
.venv\Scripts\jarvis.exe gui
```

```powershell
.venv\Scripts\jarvis.exe buddy
```

## Update

Stop Jarvis, pull the changes and run the setup script again. It rebuilds what changed and keeps your settings.

```powershell
git pull
```

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```

## Next steps

[Configuration](configuration.md) lists every setting in `config.toml`. The pages under User Guide cover each feature, starting with the [desktop buddy](../user-guide/desktop-buddy.md).
