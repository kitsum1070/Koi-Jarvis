---
title: Koi-Jarvis
description: A personal assistant that runs on your own Windows PC
search:
  boost: 2
hide:
  - navigation
---

# Koi-Jarvis

A personal assistant that runs on your own Windows PC. A 9B model served by Ollama does the thinking on a consumer graphics card, and you talk to it through a pixel-art companion on the desktop, a web dashboard, Telegram or your phone.

<p align="center">
  <img src="assets/desktop-buddy.png" alt="Koi, the desktop buddy, greeting you in her speech bubble above a message box" width="320">
</p>

## What it does

| Feature | |
|---|---|
| [Desktop buddy](user-guide/desktop-buddy.md) | Koi sits above the taskbar. Hover over her to type a message: her face shows what Jarvis is doing and her speech bubble shows the reply. |
| [PC control](user-guide/pc-control.md) | Plays and pauses media, shows synced lyrics under the buddy, changes the volume, sets reminders that pop up on screen, opens apps, websites, folders and documents, and starts coding sessions in a chosen folder. |
| [Voice Clip](user-guide/voice-clip.md) | Turns an Android phone into a microphone and remote keyboard. The PC recognises the speech locally (Cantonese, English, Mandarin and Japanese), cleans it up and pastes it into the active window, or sends it to Jarvis as a question and shows the reply on the phone. |
| [Quick lists](user-guide/quick-lists-telegram.md) | Add a task or a list item in one short message from Telegram or any other connected channel, and tick it off later. |
| [IG Digest](user-guide/ig-digest.md) | Every three days a separate Instagram account collects new reels and transcribes them. A judge grades each reel Gold, Silver, Bronze or Trash, so only the useful ones reach the dashboard. |
| [Operators](user-guide/operators.md) | Scheduled agents record metrics for every run. They can only call tools whose capabilities their manifest declares, and each one has its own rate limits. |
| [Dashboard](user-guide/keyboard.md) | A dark web dashboard for chat, agents, logs and IG Digest that works fully from the keyboard. Press **?** on any page to see the shortcuts. |

## Get started

[Windows setup](getting-started/windows-setup.md) installs everything from a clone of the repository and adds a Start menu shortcut. [Configuration](getting-started/configuration.md) lists every setting in `~/.openjarvis/config.toml`, and the [project map](development/project-map.md) shows how the server, dashboard, buddy and Voice Clip fit together.

## Built on OpenJarvis

Koi-Jarvis started from a snapshot of [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) taken in November 2026. OpenJarvis provides the framework underneath: agents, inference engines, memory, tools, channels, telemetry, the `jarvis` command line and the evaluation tools. It is developed at [Hazy Research](https://hazyresearch.stanford.edu/) and the [Scaling Intelligence Lab](https://scalingintelligence.stanford.edu/) at Stanford, and its [paper](https://arxiv.org/abs/2605.17172) describes the framework itself.

The OpenJarvis framework section of this site keeps the framework's own guides: architecture, the Python SDK, tutorials, deployment, evaluations and the API reference. Its install pages describe the OpenJarvis installers, not the Koi-Jarvis setup.
