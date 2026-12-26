# Desktop buddy

Koi, a small pixel-art character that sits above the taskbar, always on top. Hover her for a message box; Jarvis answers in a speech bubble beside her. Jarvis writes the replies and runs her tools, so music, Voice Clip and the start page work the same here as in any other Jarvis channel.

![Koi answering a message from Jarvis](docs/screenshot.png)

## Start her

From the OpenJarvis folder, in PowerShell:

```powershell
jarvis buddy --install   # first time only: installs the app's packages
jarvis buddy
```

`jarvis buddy` starts the Jarvis server in its own window if it is not running yet, waits for it, then opens the buddy. It uses the built app in `out\` when there is one and the live-reload dev mode otherwise (`--dev` forces dev mode). Close the buddy from her tray icon (**Close Koi**). With `OPENJARVIS_LAUNCHER` set to a launcher script, the tray also offers **Open dashboard** and **Quit Jarvis**.

Switch on her tools in Jarvis once, then restart the Jarvis server:

```powershell
jarvis buddy enable-tools
```

This adds the music, Voice Clip and start page tools to `[tools] enabled` in your Jarvis `config.toml`.

## What she can do

- `bg music`, `play some rainy jazz` or a YouTube link: Jarvis finds the track with yt-dlp and plays the audio through ffplay with no window. `stop music` stops it, `music volume 30` changes the volume. Her right-click menu has a **Music** submenu to pause, go on to the next result and play anything on your list, and the **Music** page of her settings does the rest. Only one track plays at a time, and the music stops when the Jarvis server stops.
- `voice clip`: starts the phone dictation server (`jarvis voiceclip`) in its own window, unless it is already running. `stop voice clip` closes a server that Jarvis started. To pass options such as `--public` (needed at home so the phone can reach it), set `OPENJARVIS_VOICECLIP_ARGS` before starting Jarvis, for example `$env:OPENJARVIS_VOICECLIP_ARGS = "--public"`.
- `add <url> to the start page` (optionally "to the AI group"): adds the link to your start page board with the page's title. Without a group name Jarvis picks the best fitting group.
- `note: the wifi code is 1234`, `todo: buy milk`: noted down at once, without waiting for the model. With a time, as in `todo: call Mum at 5pm` or `remind me to call Mum at 5`, it becomes a reminder. `show my notes` and `my reminders` show them.
- Anything else is a chat with Jarvis.

yt-dlp (`pip install yt-dlp`) and ffplay (part of FFmpeg) must be installed. If they are not on `PATH`, set `OPENJARVIS_YTDLP` and `OPENJARVIS_FFPLAY` to their full paths before starting Jarvis.

## Lyrics

While music plays on this PC, the lyrics show in a small island at the top of the screen, the line being sung lighting up word by word. It works with any player in the Windows media flyout (Spotify, YouTube Music or YouTube in a browser, the Media Player app) and with Jarvis's own background music.

Jarvis reads the song from Windows, finds its timed lyrics and keeps her in step with the player, through pauses, seeks and song changes. The lyrics come from three places, in this order:

| Source                                              | When                                                                                                                                                                          |
| --------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A `.lrc` file in `%USERPROFILE%\.openjarvis\lyrics` | Always, and first. Name it `Artist - Title.lrc`, or give it `[ti:]` and `[ar:]` tags.                                                                                         |
| lrclib.net                                          | Only once **Look up lyrics online** is on in her settings. Jarvis sends the song's title, artist and length, and keeps the answer on this PC.                                 |
| YouTube Music                                       | With the same setting, when lrclib.net has no timed lyrics for the song, or several that disagree. Jarvis searches for its title and artist, and keeps the answer on this PC. |

Anyone can file anything under a song's title on a lyrics site, so Jarvis compares the words of all results before it shows one. It looks for the song under every name it goes by (晴天, Sunny Day), keeps to the language of the version playing, and prefers the original words to a romanised copy or a translation. For a live or sped up version it keeps the words and leaves out the timing, which would be wrong. When it cannot tell which song is meant it shows nothing, and offers what it found under **Choose lyrics**.

Between verses a note and a bar fill up until the next line. A song without lyrics shows its title, and adverts and videos that are not songs show nothing. A paused song keeps its line, dimmed, for a few seconds. Her right-click menu has a **Lyrics** submenu whose first line says what is going on, for example "No lyrics found for this song" or "Online lookup is off".

| Lyrics menu                                    | What it does                                                                                                                                           |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Show lyrics                                    | Turns the lyrics on or off; the tray menu has it too                                                                                                   |
| Earlier by 0.5 s, Later by 0.5 s, Reset timing | Moves this song's lyrics when they run late or early                                                                                                   |
| Wrong lyrics                                   | Tries the next best lyrics for this song, or hides them when there are none                                                                            |
| Choose lyrics                                  | Lists every set of lyrics found, with artist, length and language; the one you pick stays with the song                                                |
| Look again                                     | Looks the song up afresh, and forgets which lyrics were wrong or picked. For a video that does not look like a song it says **Look for lyrics anyway** |
| Hide for this song (Show for this song)        | Keeps one song without lyrics                                                                                                                          |
| Show full lyrics                               | Shows the whole song in her bubble                                                                                                                     |
| Song details                                   | Opens the song card (see below)                                                                                                                        |

Jarvis remembers these choices for each song. Chat does the same: `hide lyrics`, `lyrics on`, `lyrics are half a second late`, `the lyrics are 2 seconds early`, `wrong lyrics`, `show the full lyrics`, `lyrics to yellow by coldplay` for any song by name, and she can answer `what does this line mean`.

### How lyrics look

Settings, under **Lyrics**, choose one of five designs. Each change shows on the desktop at once, and **Preview** plays a short sample song with them.

| Design   | Where                                                                   | Shows                                                       |
| -------- | ----------------------------------------------------------------------- | ----------------------------------------------------------- |
| Island   | Top of the screen (the default), top right, by the clock, or beside her | The line being sung, under the song's title                 |
| Captions | Bottom or top of the screen                                             | One or two lines, filling word by word or in a smooth sweep |
| Stack    | Beside her                                                              | Two to five lines, the one being sung largest               |
| Bubble   | Beside her, as a speech bubble                                          | The line being sung, and the next one as it gets close      |
| Vertical | Beside her                                                              | Two to five lines in columns, read from the right           |

With more than one monitor connected, **Screen** puts the island or the captions on the one you pick, or on hers (the default). They move there at once and stay there wherever she goes. While that monitor is unplugged they show on her screen, and go back when it returns.

The background fits each line, so a short line gets a small one. **Colours** picks dark, light, glass, candy or pixel; **Background** picks solid, translucent, text only (with an outline that reads on any wallpaper) or custom, where two sliders set how solid the background and the text are. **Text size** goes from 80% to 200%.

The lyrics let clicks through to whatever is under them. With **Show what is under the pointer** on, they also turn clear in a small circle round the pointer, so you can read what they cover without moving them.

The song's cover art (or a note) sits next to the lyrics. A click on it opens the song card, with the title, the artist, and whichever of album, year, the app playing it and the lyrics' source are ticked in settings. With **Song links** on, the title, artist and album open the song's page in the music app playing it (YouTube Music when it is a browser or anything else), or in the service picked under **More options**. Year and exact YouTube Music pages need **Look up lyrics online**. The card's **Earlier** and **Later** move this song's timing. The card closes when the song changes, or a few seconds after the pointer leaves it.

**More options** has the highlight colour, what shows between verses (a note and bar, dots, or nothing), whether the card opens on hover, and whether lyrics hide while an app is full screen.

The lyrics on the screen stay above other windows but never take the keyboard. Lyrics beside her stay in view while her message box shows; only where there is no room for them on the other side (at the very top or bottom of a screen) do they make way while you type. Screen readers skip the lines (her Lyrics menu and `what does this line mean` give the same in words). Lyrics hide while a game, film or F11 page is full screen (a maximised window does not count), which can be changed in settings.

Lyrics need Jarvis running on this PC. Jarvis reads the music faster with its `lyrics` extra (`uv pip install -e ".[lyrics]"` in the OpenJarvis folder); without it, it uses a slower PowerShell reader.

## Moods

| Sprite     | When                                               |
| ---------- | -------------------------------------------------- |
| Typing     | Jarvis is thinking                                 |
| Star       | a tool is running in Jarvis                        |
| Star heart | the reply arrived; she relaxes after a few seconds |
| Heart      | a reminder is due                                  |
| Crying     | something went wrong                               |

When she is resting, her face follows the clock: star from 06:00, smile from 11:00, heart from 18:00 and tired from 23:00.

Drag her face to move her; a click on it focuses the message box. Ctrl+scroll on her face resizes her, and her right-click menu has **Size**, **Move to corner**, **Music**, **Lyrics**, **Settings**, **Hide** and **Close Koi**. **Win+Alt+J** (Ctrl+Alt+J when Win+Alt+J is taken) or a click on the tray icon brings her back on screen and on top. Starting her again while she is open brings the open buddy forward instead of adding a second one.

She remembers the last 24 messages of your chat, so that you can refer to what was just said. Nothing of it is saved: it is gone when she is closed, or sooner with **Forget conversation** in the tray menu.

She asks Jarvis to load its model when she starts and when the pointer rests on her, so the model is ready by the time you finish typing. To keep it loaded between messages, set `keep_alive` under `[engine.ollama]` in your Jarvis `config.toml` (for example `keep_alive = "8h"`); Ollama's default unloads it after 5 idle minutes, and loading it again takes 15 seconds or more. She also asks Jarvis to leave note excerpts out of her prompt, so that once the model is loaded, it can reuse most of what it read for her previous message.

If Jarvis is not running, she says so and shows a **Start Jarvis** button, which runs `jarvis serve` for her address. When a launcher starts Jarvis at the same time as her (`OPENJARVIS_STARTING=1`), she says Jarvis is starting instead, and answers anything you type once it is ready.

With Jarvis answering, her bubble fills while the reply is being written. A long reply stays at its start, so you can read along and scroll. Now and then the text is replaced: Jarvis takes back words that turn out not to be the reply.

A message that fails goes back into her message box, or behind a **Put my message back** button if you have typed something else there. While a reply is on its way, the square in her message box, **Stop** in the bubble or **Esc** stops it: Jarvis starts no further tool, what was written stays in the bubble, and your message goes back into the box, unless you have typed something else there.

Reminders that come due stay in her bubble until you dismiss or snooze them, one at a time with a count, and come back after a reply. They never take the keyboard from the app you are using. **Snooze** shows one again in 10 minutes, in an hour or tomorrow at 9:00, and takes its Windows notification away. One snoozed in Chat or on the dashboard leaves her bubble too. Snoozing on the Windows notification leaves the one in her bubble as it is. Of a repeating reminder only the latest time waits. The morning summary, when it is switched on in Jarvis, waits in her bubble in the same way, without **Snooze**.

## Settings

The gear at the end of her message box opens them beside her, on the screen she is on. Drag their title bar to put them anywhere; she stays where she is, and they open there next time if she is still on that screen. Take her to another screen and open settings come along. The cross, **Esc**, the gear again or a click anywhere but her or the settings closes them, except while you are pasting an API key or sign-in code from another window. Changes save by themselves. While Jarvis is not running, every section says so and offers to start it.

- **Koi**: light or dark, her size, and the language her words are translated into.
- **Music**: what is playing, with play, pause, the volume and **Next**, which goes on to the next result of the same search. Pause keeps the place in the song. Find music on YouTube by name or link, play a result, and **Keep** the ones you like. **Your music** is the list of what you kept, songs and searches alike; one of them is the usual, which `bg music` plays. The volume changes as the slider moves. All of it is stored in Jarvis.
- **Lyrics**: the design and how it looks (see How lyrics look), whether lyrics show, online lookup (off until you turn it on), the timing for all songs (move it earlier if lyrics run behind, for example with Bluetooth headphones), hiding while an app is full screen, Chinese lyrics in Traditional or Simplified characters (or as found), and **Clear saved lyrics**, which also forgets each song's timing and hidden songs. All but the look are stored in Jarvis too.
- **Jarvis**: where her replies come from. Jarvis is the default. The others stay available as fallbacks that talk to a model directly; their tool requests still run in Jarvis, so Jarvis must be running for music, Voice Clip and the start page. **Model** lists what is on offer, and **Another model...** takes a name that is not listed.
  - **Address and API key**: the address defaults to `http://127.0.0.1:8000` (or the one `jarvis buddy` started). Add the key only if your Jarvis server uses one (`OPENJARVIS_API_KEY`).
  - **Start page**: sign in with an emailed code or link, once the start page is set up in Jarvis (see below).

API keys are encrypted with Windows DPAPI and stored under your Windows profile.

| Replies from | Default model           | Where your words go                                                    |
| ------------ | ----------------------- | ---------------------------------------------------------------------- |
| Jarvis       | the model Jarvis serves | Wherever your Jarvis engine runs (on this PC with Ollama).             |
| Ollama       | `qwen3:8b`              | Nowhere. Runs on the GPU in this PC.                                   |
| Gemini       | `gemini-2.5-flash`      | Google. Use the paid tier; free tier prompts can be read by reviewers. |
| Claude       | `claude-opus-5-5`       | Anthropic. Not used for training, not visible on your other devices.   |

## Start page sign-in

The start page tool writes to the same Supabase board as the start page. Set it up and sign in once:

```powershell
jarvis buddy login-startpage
```

It asks for the Supabase project URL and public (anon or publishable) key, the same pair the start page uses, and stores them as Jarvis tool credentials. It then emails you a sign-in code and link: paste the 6 digit code or the unclicked link, or click the link in a browser on this PC and press Enter. The session is kept encrypted in the Jarvis vault and refreshes itself. `jarvis buddy startpage-status` and `jarvis buddy logout-startpage` check and end it.

For the code to appear in the email, the Supabase project's "Magic Link" email template must contain `{{ .Token }}`. For clicking the link to work, add `http://localhost:17888/auth` to the project's Redirect URLs.

## Development

```powershell
cd apps\desktop-buddy
npm run check      # format check, typecheck, tests, build
npm test           # unit tests only
npm run dev        # live reload
node scripts\hidden.cjs    # a short check of Koi and the dashboard, with nothing on the screen
node scripts\drive.cjs "hello" "bg music"   # sends her messages, screenshots to %TEMP%
```

`node scripts\hidden.cjs` opens the real Koi and dashboard with nothing on the screen, on pretend monitors, and runs your own steps on them. [scripts/README.md](scripts/README.md) says how, and what still has to be looked at on the desktop.

`scripts\drive.cjs` runs the same way, against `scripts\mock-jarvis.cjs` unless `OPENJARVIS_URL` points at a test server, and with a throwaway profile so your settings stay as they are.

`node scripts\messages-reminders.cjs` checks replies shown while they are written, failed messages, Stop, snoozing and several reminders at once in the same way, with the mouse and the keyboard.

Lyrics checks, all muted and with a throwaway profile. The last two show her on the screen:

```powershell
node scripts\drive.cjs --lyrics     # lyrics beside her in eight layouts, against the stand-in Jarvis
node scripts\lyrics-looks.cjs      # every design: placement, see-through spot, song card, links, preview
node scripts\lyrics-settings.cjs   # the Lyrics settings: each choice reaches the desktop, keyboard, axe (set AXE)
node scripts\lyrics-timing.cjs      # timing on the real desktop: a silent test player, the running Jarvis
node scripts\lyrics-controls.cjs    # every lyrics control, through the real menus and settings
```

The last two run Jarvis's silent test player (`scripts\lyrics_fixture.py` in the repo), which pins Jarvis to itself while it plays, so whatever you are listening to is left alone.

The window code keeps her in view: her spot (the point under her feet, see `src/shared/placement.ts`) is saved when she is dragged, her face can stand flush against any screen edge while the window stays inside the screen and the page moves her message box and bubble round her (`src/shared/layout.ts`), she sits in the topmost band (`'screen-saver'` level, above the taskbar), she cannot be minimised, every few seconds a check puts her back if something moved her off screen, minimised her or took her off the top, and the window is reloaded or recreated if its page or the GPU process crashes. The clear parts of the window pass clicks through (`setIgnoreMouseEvents` with `forward`).

Layout: `src/main` (Electron main: `index.ts` starts the app; `buddyWindow.ts`, `settingsWindow.ts` and `lyricsWindow.ts` place the three windows; `tray.ts` has the tray, her menu and the shortcut; `ipc.ts` answers the pages; `lyrics.ts` follows the playing song; `music.ts` builds her Music menu; `reminders.ts` keeps the reminders not dismissed yet; plus the conversation loop, Jarvis client, fallback providers and settings), `src/preload` (bridge), `src/renderer` (React UI), `src/shared` (types, layout, the lyrics timing in `lyrics.ts` and the lyrics look in `lyricsLook.ts`), `assets` (sprites). The tools themselves live in Jarvis: `src/openjarvis/tools/music.py` (the player is `src/openjarvis/media/music_player.py`), `voice_clip.py` and `startpage.py`; lyrics come from `src/openjarvis/lyrics` and `src/openjarvis/media/now_playing.py`.
