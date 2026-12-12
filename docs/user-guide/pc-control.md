# PC Control

Jarvis can act on the Windows PC it runs on: control whatever music or video is playing, show its lyrics on screen with the desktop buddy, change the volume, set reminders that pop up on screen, open apps, websites, folders and documents, and start a Claude Code session for coding work. These work from the dashboard chat, the desktop buddy and Voice Clip's Ask Jarvis mode.

All of it is Windows only.

## Quick commands

Short, unambiguous commands run straight away, without waiting for the language model:

| Say | What happens |
|---|---|
| `pause`, `play`, `resume` | Pauses or resumes what is playing |
| `next`, `skip this song`, `previous song` | Skips forward or back |
| `what's playing`, `who sings this` | Reads the title and artist from the player |
| `volume 30`, `louder`, `turn it down`, `mute`, `unmute` | Changes the PC volume |
| `remind me to cook dinner at 1630` | Sets a reminder |
| `my reminders` | Lists the reminders still to come |
| `open spotify`, `open downloads`, `open bluetooth settings` | Opens it |
| `vc`, `stop voice clip` | Starts or stops Voice Clip |
| `hide lyrics`, `lyrics on`, `show the full lyrics` | Lyrics on screen |
| `lyrics are late`, `the lyrics are 2 seconds early`, `wrong lyrics` | Fixes this song's lyrics |

"Jarvis", "please" and punctuation are ignored, so `Jarvis, skip this song please` works too. Anything longer or less clear ("ugh, put the next one on", "can you ping me in 20 minutes to take the washing out") goes to the model, which calls the same tools.

Bare `stop` and `continue` are not quick commands, because in a chat they usually mean something else.

## Music and volume

`media_control` works with any player that shows up in the Windows media flyout: YouTube Music or YouTube in a browser, Spotify, the Media Player app and others. After a skip it reports the new track, for example "Skipped to the next track: Feel Good Inc. by Gorillaz (Firefox)", so Jarvis never has to guess.

The volume commands change the PC's main volume (0 to 100). Setting a volume also unmutes the PC.

Jarvis's own background music (`play some lofi`) is a separate player. `pause` and `stop the music` end it; to change the track, ask for something else to play.

## Lyrics

While music plays, the desktop buddy shows the lyrics on screen, the line being sung lighting up word by word, in one of five designs with a song card that links to the song's page (see the buddy's README for the designs and her Lyrics menu). Jarvis reads what is playing from Windows, the same way as `media_control`, and finds timed lyrics:

1. in a `.lrc` file in `%USERPROFILE%\.openjarvis\lyrics` (named `Artist - Title.lrc`, or with `[ti:]` and `[ar:]` tags);
2. on lrclib.net, only once **Look up lyrics online** is on in the buddy's settings. Jarvis then sends the song's title, artist and length, once per song, and keeps what it finds in `%USERPROFILE%\.openjarvis\lyrics.db`;
3. on YouTube Music, with the same setting, when lrclib.net has no timed lyrics for the song. Jarvis searches for its title and artist and takes the lyrics of the result whose title, artist and length match.

With the same setting, the song card asks YouTube Music for the song's page, album and year when it opens and shows them, once per song, and Jarvis keeps the answer with the song's lyrics. The cover art comes from the player itself and never leaves the PC.

Songs from YouTube and Bilibili are looked up only when the video's title looks like a song, so vlogs, covers, live versions and adverts stay quiet. When the lyrics are wrong, `wrong lyrics` tries the next best match and hides them when there is none; when they run late or early, `lyrics are late` (or `early by 1.5 seconds`) moves that song's timing, and Jarvis remembers it.

The `lyrics` tool also answers questions about the song: `what does this line mean`, `what's the next line`, `show the full lyrics`.

Jarvis watches the player only while a buddy wants lyrics, and stops 30 seconds after the last one goes. To turn lyrics off completely, or to use another lyrics folder:

```toml
[lyrics]
enabled = false                              # no reading of the player at all
folder = "D:\\music\\lyrics"                 # instead of %USERPROFILE%\.openjarvis\lyrics
providers = ["local"]                        # never look online, whatever the setting says
                                             # (the default is ["local", "lrclib", "ytmusic"])
```

Jarvis reads the player faster with the `lyrics` extra (`uv pip install -e ".[lyrics]"`); without it, it falls back to a PowerShell reader. The extra also brings `ytmusicapi`, which YouTube Music lookups need.

## Reminders

Say when in your own words: `16:30`, `1630`, `4.30pm`, `in 20 minutes`, `in an hour and a half`, `tomorrow at 9`, `friday at 3pm`, `half past 4`. Jarvis works out the date itself and repeats it back, for example "Reminder #3 set for 16:30 today (Mon 23 Nov): cook dinner."

An hour without am or pm means the next time it comes round: `at 4` said at 14:00 means 16:00. With a later day, 7 to 12 mean the morning and 1 to 6 the afternoon, so `tomorrow at 3` is 15:00.

When a reminder comes due:

- a Windows notification from **Jarvis** appears and stays until you dismiss it (it also stays in the notification centre);
- the desktop buddy comes forward and shows it in her speech bubble.

Reminders are kept in `%USERPROFILE%\.openjarvis\reminders.db` and delivered by the Jarvis server, so they only pop up while Jarvis is running. One that came due while Jarvis was closed pops up when it next starts, marked with the time it was due; after 12 hours it is only marked as missed. If the notification cannot be shown, Jarvis tries again 30 seconds later and then less often (at most every 5 minutes) until it appears or the 12 hours run out; the buddy's speech bubble is shown only once.

To see or cancel them, say `my reminders` or `cancel the dinner reminder` (or its number). Repeating reminders ("every day") are not supported yet. A to-do with no time still goes to your task list.

Windows shows the notification only when notifications are allowed for Jarvis in **Settings > System > Notifications**, and holds it back while Do not disturb is on. For reminders without the chime, add this to `config.toml`:

```toml
[reminders]
sound = false
```

## Opening things

`open_on_pc` takes your words and finds the match on the PC, in this order:

1. a web link or a bare address such as `bbc.co.uk`;
2. a named site (`youtube`, `gmail`, `calendar`, `github`), folder (`downloads`, `documents`, `desktop`, or one you add) or settings page (`bluetooth settings`, `sound settings`, `wifi settings`);
3. a full folder or file path;
4. an app from the Start menu (`spotify`, `vs code`, `whatsapp`, `word`);
5. a document whose name has all the words, searched in Desktop, Documents, Downloads, a folder you named `workspace`, and any `search_folders`.

When several documents match, Jarvis lists them and asks which one. Its window is brought to the front of the others. Windows does not let a background program take the keyboard focus, so click the window before you type in it.

Programs and scripts (`.exe`, `.bat`, `.ps1`, `.py`, shortcuts and similar) are never opened as files, so a path from a web page or document cannot make Jarvis run code. Apps start only from their Start menu entry.

Add your own sites and folders, and more places to search for documents, in `config.toml`:

```toml
[tools.open_on_pc]
sites = { "bbc sport" = "https://www.bbc.co.uk/sport" }
folders = { "coursework" = "D:\\projects\\coursework" }
search_folders = ["D:\\projects"]
```

## Claude Code sessions

For work the local model cannot do well, such as investigating a bug, changing code or reading across many files, ask Jarvis to hand it over:

- `create a claude session, model opus with high effort, to investigate why my tasks disappear`
- `get claude code to fix the bug where I can't type while you're thinking`

Jarvis opens a new terminal window running Claude Code in the project folder, with the task (and what was said in the chat) as the first message. Name a model (`opus`, `sonnet`, `haiku`, `fable`) or an effort (`low` to `max`) and it is passed on. You carry on in that window; Jarvis does not see the session.

Sessions start only in the folders listed in `[voiceclip] claude_folders`, the same list the phone uses, or in folders directly inside them. Without a folder name, the session starts in `default_folder`, or in the first allowed folder if that is not set. Both settings:

```toml
[tools.coding_session]
command = "claude"                          # or a full path
default_folder = "D:\\projects\\my-app"
```

## Turning tools on

The tools are named `media_control`, `lyrics`, `reminder_set`, `reminder_list`, `reminder_cancel`, `open_on_pc` and `start_coding_session`. List the ones you want under `[tools] enabled` in `config.toml`, then restart the Jarvis server (and the buddy) so the change takes effect.

Quick commands only run tools that are enabled; a command whose tool is off goes to the model like any other message. In the Python SDK, `OrchestratorAgent(..., quick_commands=False)` sends every message to the model.
