# Desktop Buddy

The desktop buddy is a small pixel-art character who sits above the Windows taskbar, always on top. Hover her to type a message; Jarvis answers in her speech bubble, and her face shows what Jarvis is doing. She can play background music, start Voice Clip and add links to your start page, and because those are Jarvis tools, the same requests also work from `jarvis chat`, Telegram or any other channel.

![The buddy answering a message from Jarvis](../assets/desktop-buddy.png)

The app lives in `apps/desktop-buddy/` (Electron, React and TypeScript). It needs Node.js 22 or later.

## Start the buddy

In PowerShell, from the OpenJarvis folder:

```powershell
jarvis buddy --install   # first time only
jarvis buddy enable-tools
jarvis buddy
```

- `--install` runs `npm install` in the app folder.
- `enable-tools` adds the buddy's tools to `[tools] enabled` in your `config.toml`, so the server's agent can use them. Restart `jarvis serve` afterwards if it was already running.
- `jarvis buddy` starts `jarvis serve` in its own window if nothing answers at the configured address, waits until it is ready, then opens the buddy. It runs the built app (`npm run build` creates it) or, without one, the live-reload dev mode. Options: `--dev`, `--host`, `--port`, `--no-server`.

Only one buddy runs at a time: starting her again brings the open one forward. Close the buddy from her tray icon with **Close Koi**. The tray also has **Stop music** and **Forget conversation**.

## Moving, sizing and finding her

- **Move**: drag her face. She can go right up to any edge or corner; her speech bubble and message box move round her so they stay on screen without covering her. She stays where you put her, also after a restart, as long as that screen is still connected.
- **Resize**: hold Ctrl and scroll on her face, use **Size** in her right-click menu (Small, Medium, Large, Extra large, Bigger, Smaller, Reset size), or the **Koi size** slider in her settings. With the message box focused, Ctrl+= and Ctrl+- resize her and Ctrl+0 resets her. She grows and shrinks around her feet, so she stays in place.
- **Bring her back**: press **Win+Alt+J** (Ctrl+Alt+J if another app already uses it; the settings show which), or click her tray icon. Either way she comes back on screen, on top, with the message box ready for typing. **Move to corner**, in her right-click menu and the tray, puts her back in the bottom-right corner of the screen your pointer is on.
- **Hide**: **Hide Koi and lyrics** in her right-click menu or the tray. The lyrics window stops too. She stays hidden until you bring her back.

She floats above other windows, including the taskbar, and only her face, speech bubble and message box take the mouse: clicks on the clear space around her reach the window behind. She cannot be minimised, and if a screen is unplugged, its resolution or scaling changes, or Windows wakes from sleep, she moves back onto a connected screen by herself.

If the buddy is started by a desktop launcher, set `OPENJARVIS_LAUNCHER` to the launcher's path (a `.vbs` file runs through `wscript.exe`). Her right-click menu and tray then also offer **Open Dashboard**. The tray's **Quit Jarvis** runs the launcher with `stop` and closes the buddy.

**Restart Jarvis**, also in the tray, restarts the server and the buddy, so that both run their newest version. The dashboard stays open. If Jarvis is in the middle of something, you choose between **Restart when finished** and **Restart now**; choosing **Restart Jarvis** again while it waits lets you cancel. If Jarvis is not running, it is started. If the server cannot restart, for example because of a mistake in `config.toml`, she says why and everything stays as it was. She comes back in the same place with her waiting reminders, but no longer knows the conversation.

The buddy closes only once a new one has started. For this the launcher is run with `koi`, and should open the buddy with the environment it was given: `OPENJARVIS_REPLACES_KOI=1` tells the new buddy to take the place of the old one.

Use **Wrong lyrics** in the right-click menu to correct the current song when lyrics are available. **Copy** shows in her bubble while the pointer is on it, or when you reach the bubble with Tab. It copies the whole reply, or its translation while that is shown. To copy only a part, select it and press Ctrl+C. Koi and browser Chat keep separate histories.

A launcher that starts the Jarvis server and the buddy together can also set `OPENJARVIS_STARTING=1`. The buddy then appears straight away and says Jarvis is waking up. Messages typed meanwhile are held and answered as soon as the server responds, and she says when Jarvis is up. If the server has not answered after four minutes, she offers **Start Jarvis** as usual.

## How replies and moods work

The buddy sends the conversation to `POST /v1/chat/completions` with `stream: true` and no `tools`, so the server's agent answers and runs any tools itself. The buddy never runs a tool on its own when Jarvis is the brain.

While a reply is on its way, the buddy listens to the live agent events on `/v1/agents/events`:

| Mood     | When                                    |
| -------- | --------------------------------------- |
| Thinking | the request is sent, or a tool finished |
| Working  | Jarvis is running a tool                |
| Happy    | the reply arrived                       |
| Sad      | Jarvis reported an error                |

Between replies her resting face follows the time of day: bright in the morning (06:00), smiling through the day (11:00), affectionate in the evening (18:00) and tired late at night (23:00).

A long reply gets a taller bubble, up to most of the screen's height, and scrolls inside it if it still does not fit. The bubble stays up for about as long as the reply takes to read, and while the pointer rests on it.

If Jarvis does not answer at all, the bubble says so and offers a **Start Jarvis** button.

While a reply is on its way, the square in her message box or **Esc** stops it. Jarvis starts no further tool, but a tool already running may finish. Your message goes back into the box, selected, so you can change it or type another over it. If you have typed something else there meanwhile, that stays and the stopped message is dropped.

A message that could not be sent, or whose reply failed, goes back into the message box. If you have typed something else there meanwhile, that stays, and **Put my message back** in the bubble adds the message above it. She never sends it again by herself. When Jarvis had already received it or used a tool, the bubble says to check first, because sending it again could do the same thing twice.

### Reminders in her bubble

A reminder that comes due stays in her bubble, with the time it was due, until you choose **Dismiss** or one of the **Snooze** times: 10 minutes, 1 hour, or tomorrow at 9:00. She never takes the keyboard from the app you are using. When several are waiting, the newest shows first with a count such as "1 of 3", and **Next** goes through them. Her replies come first: while one is up, **Show reminder** goes back to the reminders, and they return by themselves once the reply fades. Dismissing one here only closes it in her bubble. Snoozing one also takes its Windows notification away, and one you snooze in Chat or on the dashboard leaves her bubble. One you snooze on the Windows notification stays in her bubble, because Windows does not tell Jarvis. Of a repeating reminder she keeps only the latest time. Several that were missed while Jarvis or the PC was off come as one, and **Show them** opens the dashboard's Reminders page. Reminders not dismissed when you close her are not shown again.

### Quick replies

Two things keep her answers fast with a local model:

- **The model is loaded before you type.** When she starts, when Jarvis comes up, after the PC wakes and when the pointer rests on her or her message box, the buddy calls `POST /v1/buddy/warm`, which loads the model Jarvis serves. Loading takes 15 seconds or more, and Ollama unloads an idle model after 5 minutes unless `[engine.ollama] keep_alive` says otherwise (for example `keep_alive = "8h"` in `config.toml`).
- **Her prompt stays the same from message to message.** She sends `memory_context: false`, so Jarvis adds no note excerpts and the model can reuse the prompt it read for the previous message. Jarvis can still search your notes with its `knowledge_search` and `memory_search` tools when you ask about them.

If your server uses an API key (`OPENJARVIS_API_KEY`), paste it in the buddy's settings. It is sent as `Authorization: Bearer` on HTTP requests and in the `openjarvis.auth.v1` WebSocket subprotocol for the event stream, never in a URL.

The other brains in the settings talk to a model directly. Their tool requests are still carried out by Jarvis through `/v1/buddy/tools/<name>`, which accepts only the buddy's tools.

## The tools

| Tool                    | What it does                                                         |
| ----------------------- | -------------------------------------------------------------------- |
| `play_background_music` | Finds a track by search text or YouTube link and plays its audio     |
| `stop_music`            | Stops the music                                                      |
| `set_music_volume`      | Sets the volume from 0 to 100, also for the track playing now        |
| `start_voice_clip`      | Starts `jarvis voiceclip` in its own window unless it is running     |
| `stop_voice_clip`       | Stops a Voice Clip server that Jarvis started                        |
| `add_url_to_startpage`  | Adds a link with its page title to a group on your start page board  |

### Music

Music uses yt-dlp to find the stream and ffplay (from FFmpeg) to play it with no window:

```powershell
pip install yt-dlp
```

Install FFmpeg so that `ffplay.exe` is on `PATH`, or set `OPENJARVIS_FFPLAY` (and `OPENJARVIS_YTDLP`) to the full paths before starting Jarvis.

Only one track plays at a time, even across Jarvis processes: the current player is recorded in `%USERPROFILE%\.openjarvis\music\player.json`, and a new track replaces it. The player belongs to the Jarvis process that started it and stops when that process ends, so nothing keeps playing after Jarvis closes. A one-off `jarvis ask "play some music"` stops the music when the command finishes, so ask the running server (the buddy or a channel) instead. The usual background music, the list of kept music and the volume are in `music\settings.json`, and the last track is in `music\last.json`.

The **Music** page of the buddy's settings lists your music, with the player below it. Type in the box at the top to search YouTube Music for songs and playlists, or YouTube for videos and live streams. The headphones play 30 seconds of a song while your own music waits, and **+** keeps a song, playlist or search in your list. The **...** menu of an entry removes it, or picks it for `bg music`.

Press a playlist to see its songs. **Play** starts from the first, **Shuffle** mixes them, and pressing a song starts there. It plays through by itself, and songs that YouTube no longer plays are passed over. To open a playlist that a search does not find, paste its link into the box. The playlist has to be public or unlisted.

The player has the place in the song, the volume, and in a playlist also shuffle and the song before. Her right-click menu has the same list and controls under **Music**.

#### Your own YouTube playlists

**Sign in with Google** on the Music page opens Google's page in your browser. After that the page lists your playlists, private ones too, and the videos you liked. In your own playlists the **...** menu of a song moves or removes it, and **+** on any song adds it to one of them. A search also gets **In your playlists**.

It uses the Google project you made for Jarvis's Google sources (Calendar, Gmail and so on). Switch on **YouTube Data API v3** once in that project: the page says so and opens the place when it is off. While the project's publishing status is **Testing**, Google ends the sign-in after 7 days and you sign in again.

The sign-in is kept in `%USERPROFILE%\.openjarvis\connectors\youtube.json`, may only manage YouTube, and is never used to play music. **Sign out** deletes the file. YouTube allows each project about 200 changes a day.

Quiet recordings are raised to about the level of loud ones, without clipping. If music is still too quiet at 100, raise the PC volume: "volume 80" in Koi's box does that.

### Voice Clip

`start_voice_clip` runs `jarvis voiceclip` in a console window that stays open, with QR codes for the phone page and the certificate. It listens only on the PC's address on the network it shares with the phone (Wi-Fi, the phone's hotspot or USB tethering), so no options are needed. It counts Voice Clip as running when something listens on its port (8443, or `OPENJARVIS_VOICECLIP_PORT`). To start it with other options, set them before starting Jarvis; a `--bind` or `--public` there, or `bind` or `public` in `[voiceclip]`, replaces the automatic address:

```powershell
$env:OPENJARVIS_VOICECLIP_ARGS = "--bind 192.168.1.23"
jarvis serve
```

See [Voice Clip](voice-clip.md) for the phone setup.

### Start page

The start page tool edits your board in the start page's Supabase project. Every save raises the board's version by one and only succeeds if nobody else saved in between; when another device did, it reads the board again and retries once. Links already on the board are reported rather than added twice. When you name a group ("add x to the AI group") it is matched loosely by name; otherwise the tool lists the groups and Jarvis picks the best fit.

Set it up and sign in once:

```powershell
jarvis buddy login-startpage
```

1. Enter the Supabase project URL and its public key (anon or publishable), the same pair the start page uses. They are saved as tool credentials (`STARTPAGE_SUPABASE_URL` and `STARTPAGE_SUPABASE_KEY` in `credentials.toml`).
2. Enter your email. You receive a sign-in email.
3. Paste the 6 digit code or the unclicked link, or click the link in a browser on this PC and press Enter.

The session is stored encrypted in the Jarvis vault (`jarvis vault`) and refreshes itself. Check it with `jarvis buddy startpage-status`; end it with `jarvis buddy logout-startpage`. Once the project is set up you can also sign in from the buddy's settings.

For the code to appear in the email, the project's "Magic Link" email template must contain `{{ .Token }}`. For clicking the link to work, add `http://localhost:17888/auth` to the project's Redirect URLs.

## Troubleshooting

- **"Jarvis isn't running yet"**: press **Start Jarvis**, or run `jarvis serve` yourself. If the buddy is set to another address than the server, fix it in settings.
- **She chats but never plays music**: run `jarvis buddy enable-tools` and restart the server.
- **"yt-dlp was not found"** or **"ffplay was not found"**: install them or set `OPENJARVIS_YTDLP` and `OPENJARVIS_FFPLAY`.
- **"Jarvis wants an API key"**: paste the server's key in settings.
- **The first reply after a break is slow**: Ollama unloaded the model. Set `keep_alive` under `[engine.ollama]` in `config.toml` (for example `"8h"`) and restart Jarvis.
- **She is gone from the screen**: press **Win+Alt+J** or click her tray icon. If she comes back somewhere awkward, use **Move to corner**. If neither shortcut works, the settings say which one she registered; with none shown, another app holds both.
