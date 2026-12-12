# Voice Clip

Voice Clip turns an Android phone into a microphone and remote keyboard for a Windows PC. You speak into the phone, the PC recognises the speech locally, cleans the text and puts it into the clipboard, and can paste it straight into whatever window you are typing in. A key pad on the phone sends undo, redo, arrows, Enter, select all and "delete last sentence" to the PC.

It understands Cantonese, English (including English words inside Cantonese sentences), Mandarin and Japanese, and can detect the language itself. In **Ask Jarvis** mode the same sentence goes to an AI on the PC instead of the clipboard: one of Jarvis's models, or Claude Code working in a folder you choose. The reply appears on the phone, read aloud if you like, and Claude Code asks on the phone before it changes files or runs commands.

Voice Clip runs on Windows only (it uses the Windows clipboard and keyboard). The phone page is built for Chrome on Android and has been used on Samsung phones.

## How it fits together

- The PC runs `jarvis voiceclip`, an HTTPS server on port 8443.
- The phone opens the page that server serves, records your voice and sends the recording to the PC. Recognition runs on the PC with SenseVoice (sherpa-onnx), by default the fine-tuned Cantonese and English model.
- Alternatively the phone can use Chrome's own speech recognition ("Google" engine). That sends your voice to Google; the PC engine keeps it on your network.
- Every request carries an access token, and the connection is encrypted with a certificate from your own small certificate authority (CA) that you install once on the phone.

Everything Voice Clip writes lives in `%USERPROFILE%\.openjarvis\voiceclip\`: the access token, the CA and server certificate, your word lists, and the log and recordings when you turn those on. Models live in `%USERPROFILE%\.openjarvis\models\`. (If you set `OPENJARVIS_HOME`, both move with it.)

## First-time setup on the PC

### 1. Install the speech packages

From the repository folder, in PowerShell:

```powershell
uv sync --extra server --extra voiceclip
```

`uv sync` removes anything from extras you leave out, so add the other extras you normally use to the same command.

HTTPS certificates are made with `openssl`, which comes with Git for Windows.

### 2. Get the model

Voice Clip recognises speech with SenseVoice, run through sherpa-onnx. Download `sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2` from the [sherpa-onnx releases](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) (about 230 MB) and extract it into `%USERPROFILE%\.openjarvis\models`.

A fine-tuned model in the same folder named `sensevoice-yue-en-ft-2026-10-16` is used instead when it is there; `--original-model` switches back to the original. A model somewhere else can be used with `--model-dir` or `model_dir` in the settings below.

With no model, Voice Clip starts without PC recognition and prints the commands that put one in place, and the phone can still use the Google engine. If `legacy_dir` points at an older Voice Clip folder, those commands copy its models instead.

### 3. Start it once

At home:

```powershell
jarvis voiceclip --public
```

On the first start Voice Clip creates its folder (readable only by your account and administrators), a new access token, a new CA and a server certificate, then prints two addresses:

```text
Open on your phone:  https://192.168.1.23:8443/?k=...
CA certificate (install once on the phone):  https://192.168.1.23:8443/ca.crt
```

Windows Firewall may ask whether Python may accept connections. Tick **Private networks** only.

`--public` is needed whenever Voice Clip listens on every network adapter; without it, it refuses to start, so it is never exposed to a campus or halls network by accident. Away from home use `--bind` instead (see [Security](#security)).

### 4. Your word lists

Your own corrections are two plain text files, `replacements.txt` and `vocab.txt`, in `%USERPROFILE%\.openjarvis\voiceclip`. They are created as empty templates on the first start.

## First-time setup on the Samsung phone

The phone has to trust the new CA once. If the phone still trusts a CA from an earlier Voice Clip install, remove that one first, because its key is no longer used.

1. Connect the phone to the same Wi-Fi as the PC (or the PC to the phone's hotspot or USB tether).
2. Remove the old CA: **Settings > Security and privacy > Other security settings > View security certificates > User**, tap **Voice Clip CA**, then **Remove**. The new one is called **Voice Clip CA (Jarvis)**.
3. In Chrome, open the printed `/ca.crt` address. Chrome downloads `ca.crt`.
4. Install it: **Settings > Security and privacy > Other security settings > Install from device storage > CA certificate**, tap **Install anyway**, and pick `ca.crt`. The wording varies between Android versions; searching Settings for "CA certificate" finds it.
5. Open the printed address with `?k=` in Chrome. Allow the microphone when asked. The page stores the token and removes it from the address bar. Check that Chrome shows the page as secure.
6. If you had installed the old Voice Clip app on the home screen and the PC address is the same, it keeps working: step 5 gave it the new token. Otherwise use Chrome's menu, **Add to home screen** or **Install app**.

Only ever click through a certificate warning at home on the very first run. Once the CA is installed, a warning means something is wrong (someone intercepting, or a different PC): close the page.

## Daily use

The quickest way is to ask Jarvis: tell the desktop buddy (or any Jarvis channel) "start voice clip". Jarvis opens Voice Clip in its own console window, listening only on the PC's address on the network it shares with the phone: the Wi-Fi, the phone's hotspot or USB tethering, never a VPN or a virtual adapter. If the PC is on no such network, Jarvis says so instead. "Stop voice clip" closes it again.

The window shows two QR codes:

- **Open Voice Clip** (left): scan it with the phone's camera and Chrome opens the Voice Clip page with the access token. After the first visit the phone remembers the token, so an icon added to the home screen keeps working.
- **First time only: certificate** (right): downloads `ca.crt`; install it as described in [First-time setup on the Samsung phone](#first-time-setup-on-the-samsung-phone), then scan the left code.

To start Voice Clip by hand instead:

```powershell
jarvis voiceclip --public
```

or, on the phone's hotspot or USB tether, with the PC's address on that link:

```powershell
jarvis voiceclip --bind 192.168.1.23
```

`jarvis voiceclip --print-url` shows the phone address and the QR codes again without starting the server.

On the phone:

- **Mic button**: tap to start, tap again (anywhere) to stop. The text lands in the PC clipboard and, with **自動貼上電腦** on, is pasted where the cursor is.
- **Language key** (left of the mic): 粵, EN, 普, 日, and 自動 (detect, PC engine only). Use 粵 for Cantonese and mixed sentences, EN for English-only sentences.
- **刪上句** (right of the mic): deletes the last pasted sentence with Backspace. While recording it becomes **取消** and throws the recording away.
- **Text box**: type with the phone keyboard and send; the text goes to the PC as typed.
- **History cards**: tap one to send it again.
- **Key pad**: undo, redo, Home, End, Enter, select all, copy, paste, Shift, Backspace, Delete and arrows (or a joystick, in the settings).
- **Settings** (menu, top left): engine, auto paste, live preview, punctuation, Enter-to-send, keep screen on, cursor control style, and Ask Jarvis options.

### Fixing words the model gets wrong

Both files are in `%USERPROFILE%\.openjarvis\voiceclip\` and are picked up on the next sentence, no restart needed.

- `replacements.txt`: one `wrong => right` per line, for names and jargon the model mishears (English matches ignore case).
- `vocab.txt`: one English term per line (7 letters or more). A run of English words spelled close to a term is replaced by it, so "reinforce learning" becomes "reinforcement learning".

Fillers (誒, 呃, 嗯, um, uh), restarts (聽日聽日) and the 系/係 mix-up are removed automatically.

### Diagnosing bad results

`--log` appends every recognition (raw and cleaned) to `log.txt`, `--save-audio` keeps each recording in `clips\`, and `--debug` does both and prints each result in the console. Both stay in the Voice Clip folder; delete them once you have what you need, because they hold everything you dictated.

## Ask Jarvis mode

Ask Jarvis sends what you say or type to an AI on the PC instead of the clipboard, and shows the reply on the phone. You choose the AI on the phone:

- **Jarvis**, with its default model or any model it lists (for example your local Ollama models).
- **Claude Code**, working in a folder on the PC. It can read and change files and run commands there, and the phone shows each step as it happens.

To start:

1. For Jarvis, start it on the PC in a second window: `jarvis serve`. Claude Code needs no extra window, only Node.js and a Claude Code login on the PC (run `claude` once in a terminal if you have never signed in).
2. Start Voice Clip as usual. It prints whether it can reach Jarvis and where Claude Code may work.
3. On the phone, tap **J** (top right) so it turns green. A bar under the top row shows which AI gets your sentences; tap it to choose.
4. Speak or type as normal. The question, the reply and Claude Code's steps appear as cards. Tap a reply to send it to the PC clipboard, or tap **讀出** to hear it.

### Choosing the AI

The picker has two tabs:

- **Jarvis**: pick a model, or **預設** for the one Jarvis uses by default.
- **Claude Code**: pick the folder, the model (**預設** uses your normal Claude Code setting) and how much Claude Code may do without asking:

| Choice | What it means |
|---|---|
| 問我 | Claude Code asks on the phone before it edits files or runs commands. |
| 自動改檔 | File edits go ahead without asking; commands still ask. |
| 只計劃 | Claude Code only reads and writes a plan, then asks you to approve it. |

Changing the model or the permission choice takes effect at once, even in the middle of a task. Changing the AI or the folder starts a new conversation with your next sentence.

### Approving Claude Code's actions

When Claude Code wants to do something that needs permission, the phone vibrates and shows a card with the command or the change:

- **允許** lets it go ahead once.
- **今次對話都允許** also allows the same kind of action for the rest of this conversation. Nothing is written to your Claude Code settings.
- **拒絕** stops that action; Claude Code is told and carries on or asks you what to do.

A plan from **只計劃** comes with **照做，改嘢前問我**, **照做，自動改檔** or **繼續計劃**. When Claude Code asks you a question with options, tap one or more, or type your own answer, then **送出答案**.

**■ 停** (next to the AI bar) stops whatever the AI is doing. Any request still waiting is cancelled.

### Conversations

The conversation is kept on the PC, so you can lock the phone or reload the page and carry on; the cards come back when you return to ask mode. **開新對話** in the settings starts afresh. Claude Code saves each conversation like a terminal session, so at the PC `claude --resume` lists it and you can continue at the keyboard.

In the settings, **讀出 AI 嘅回覆** reads every reply aloud with the phone's own speech voice (no internet needed); starting a recording stops it.

### Where your conversation goes

The phone only ever talks to Voice Clip, with its usual token. Voice Clip forwards Jarvis questions to the Jarvis API on the same PC (`http://127.0.0.1:8000` by default, taken from `[server]` in `config.toml`). If Jarvis has an API key (`jarvis auth create-key` or `OPENJARVIS_API_KEY`), Voice Clip reads it from the same place and sends it to Jarvis; the key never reaches the phone.

A Jarvis question goes to the model you picked. With a local engine it stays on the PC; with a cloud engine it leaves the PC.

Claude Code runs on the PC with the PC's own Claude Code login, and its prompts go to Anthropic as they do from a terminal. The conversation itself stays on the PC and your phone. Voice Clip switches off everything that would show it on other devices signed in to the same Claude account, whatever your Claude Code settings say:

- mirroring sessions to claude.ai, and Remote Control
- push notifications to the Claude apps
- claude.ai connectors that are linked to your account
- messages from your other Claude Code sessions

Your Claude Code settings, `CLAUDE.md` files, hooks and permission rules still apply, as they would in a terminal.

### Where Claude Code may work

Claude Code only starts in the folders listed in `claude_folders` (below) and the folders directly inside them. With nothing set, that is your user folder. Hidden folders and folders such as `node_modules` are left out.

```toml
[voiceclip]
claude_folders = ["D:\\projects", "D:\\projects\\coursework"]
```

The first start after installing or updating OpenJarvis sets up Claude Code's runner in `%USERPROFILE%\.openjarvis\claude_code_runner\`, which takes about a minute; the phone shows **Claude Code 喺電腦準備緊** until it is ready.

If the phone says **電腦上面嘅 Jarvis 未開**, Jarvis is not running or listens on another port; set `jarvis_url` (below). `--no-claude` takes Claude Code out of the picker, and `--no-ask` switches Jarvis off; with both, ask mode is off.

## Using the Cantonese model in Jarvis voice chat

The same SenseVoice model is available to the rest of Jarvis as the `sensevoice` speech backend. In `%USERPROFILE%\.openjarvis\config.toml`:

```toml
[speech]
backend = "sensevoice"
language = "yue"   # or leave empty to detect
```

It uses the model chosen for Voice Clip and applies the same clean-up and word lists.

## Settings

Command-line options override the `[voiceclip]` table in `config.toml`:

```toml
[voiceclip]
port = 8443
bind = "0.0.0.0"         # or the PC's address on one network
public = false           # needed with bind = "0.0.0.0"
engine = "sensevoice"    # "sensevoice", "whisper" or "google-only"
whisper_model = "small"  # for engine = "whisper"
model_dir = ""           # empty: the fine-tuned model if present, else the original
original_model = false
language = "auto"        # used when the page sends no language
force_yue = true         # re-decode as Cantonese when auto detection says Mandarin
paste = true
log = false
save_audio = false
ask_jarvis = true
jarvis_url = ""          # empty: http://127.0.0.1:<[server] port>
jarvis_timeout = 120
claude_code = true       # offer Claude Code in ask mode
claude_folders = []      # where Claude Code may work; empty: your user folder
```

| Option | Meaning |
|---|---|
| `--port N` | HTTPS port (default 8443) |
| `--bind ADDRESS` | Listen on one network only |
| `--public` | Allow listening on every network (home only) |
| `--engine sensevoice\|whisper` | Local recogniser; whisper is slower and weaker on Cantonese |
| `--model NAME` | faster-whisper model for `--engine whisper` |
| `--model-dir PATH` | SenseVoice model folder |
| `--original-model` | Use the original SenseVoice |
| `--language CODE` | Default language (auto, yue, en, zh, ja, ko) |
| `--no-force-yue` | Keep Mandarin when detection says Mandarin |
| `--google-only` | No PC recognition; the phone uses Google |
| `--no-paste` | Clipboard only, never press Ctrl+V |
| `--log`, `--save-audio`, `--debug` | Diagnostics, see above |
| `--no-ask`, `--jarvis-url URL` | Ask Jarvis options |
| `--no-claude` | Leave Claude Code out of ask mode |
| `--new-token` | Replace the access token |
| `--print-url` | Show the phone address and exit |

## Security

Voice Clip can type into whatever window has focus, so it is locked down:

- **Access token.** Only the page, its icons and the CA certificate load without it. Anyone who sees the `?k=` address can control the PC until you run `jarvis voiceclip --new-token` and open the new address on the phone. That includes starting Claude Code in your `claude_folders`, so keep the list to folders you would work in from the phone, or use `--no-claude`.
- **Your own CA, limited to private addresses.** The CA can only vouch for `voice-clip`, `localhost` and private IP ranges, so even a stolen CA key cannot fake a real website on your phone.
- **Private folder.** The Voice Clip folder is limited to your account and administrators when it is first created. Administrators can still read it.
- **Limits.** Idle connections are dropped after 15 seconds and uploads over 25 MB are refused.

Away from home, the safest link is **USB tethering**: plug the phone in, turn on **Settings > Connections > Mobile Hotspot and Tethering > USB tethering**, find the new adapter's 192.168.x.x address with `ipconfig`, and run `jarvis voiceclip --bind <that address>`. Nobody else is on a cable, and both devices keep their own Wi-Fi. The phone's hotspot is the next best choice. On university or halls Wi-Fi, other students can reach any port you listen on, and many such networks block phone-to-PC traffic anyway. A VPN does not help here and often blocks the local link.

To allow only the Voice Clip port, and only from private 192.168 addresses (hotspot, tether, home router), run in an administrator PowerShell:

```powershell
New-NetFirewallRule -DisplayName "Voice Clip 8443" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8443 -RemoteAddress 192.168.0.0/16 -Profile Any
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Phone says 未授權 | The token changed. Open the `?k=` address printed by `jarvis voiceclip` (or `--print-url`) once in Chrome. |
| Certificate warning | The phone does not trust the new CA yet. Install `ca.crt` as above and remove the old **Voice Clip CA**. |
| "Listening on all interfaces" and it stops | Add `--public` at home, or `--bind <address>`. |
| "Port 8443 is already in use" | Another program, often an earlier Voice Clip, is using the port; close it, or run the printed `Stop-Process` command. An old `jarvis voiceclip` is stopped automatically. |
| "SenseVoice model not found" | Run the printed `Copy-Item` command (see step 2). |
| "sherpa-onnx or PyAV is missing" | Run step 1. |
| Chinese comes out in Simplified characters | `opencc-python-reimplemented` is missing; run step 1. |
| "openssl not found" | Install Git for Windows. |
| Phone cannot reach the PC | Same network? Check Windows Firewall allows the port on this network, and that the network does not isolate clients (use the hotspot or USB tether). |
| PC engine shows (未開) | The model failed to load; read the PC console. |
| 電腦上面嘅 Jarvis 未開 | Start `jarvis serve`, or point `jarvis_url` at the right port. |
| Jarvis 唔接受 API key | Set `OPENJARVIS_API_KEY` or `[server.auth] api_key` to the key Jarvis uses. |
| Claude Code 喺電腦開唔到 | Read the detail under the message. Usually Node.js or npm is missing (install Node.js 22 or later), or the runner could not be installed without internet. |
| Claude Code 停咗 with a login error | Run `claude` once in a PowerShell window on the PC and sign in. |
| A folder is missing from the picker | Add it, or the folder above it, to `claude_folders`. Hidden folders and names starting with `_` are never listed. |
