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
| `remind me to take my pills every day at 9am` | Sets a reminder that repeats |
| `snooze`, `snooze it for an hour`, `snooze the dinner reminder until 5pm` | Shows a reminder that has gone off again later |
| `todo: buy milk`, `make a note to buy milk`, `add milk to my shopping list` | Adds it to your tasks or that list |
| `note: the wifi code is 1234`, `note to self: ask about the slides` | Adds it to the list called notes; `show my notes` shows it |
| `todo: call Mum at 5pm`, `reminder: call Mum at 5pm`, `don't let me forget to call Mum at 5pm` | Sets a reminder, because there is a time |
| `my reminders` | Lists the reminders still to come |
| `open spotify`, `open downloads`, `open bluetooth settings` | Opens it |
| `what time is it`, `what's the date`, `time in Hong Kong` | Reads the clock |
| `vc`, `stop voice clip` | Starts or stops Voice Clip |
| `hide lyrics`, `lyrics on`, `show the full lyrics` | Lyrics on screen |
| `lyrics to yellow by coldplay` | The words of any song by name, playing or not |
| `lyrics are late`, `the lyrics are 2 seconds early`, `wrong lyrics` | Fixes this song's lyrics |

"Jarvis", "please" and punctuation are ignored, so `Jarvis, skip this song please` works too. What you note down or want to be reminded of is the exception: it is kept word for word, with its capitals and its last mark, so `note: the code is AbC9!` saves "the code is AbC9!". Only the time or the name of the list is taken out, and a closing "please" after it. Anything longer or less clear ("ugh, put the next one on", "can you ping me in 20 minutes to take the washing out") goes to the model, which calls the same tools.

The common ones also work in Chinese, Cantonese or Mandarin, in either script: `暫停`, `下一首`, `上一首`, `呢首歌叫咩名`, `大聲啲`, `音量30`, `靜音`, `隱藏歌詞`, `我嘅提醒`, `打開Spotify`, `而家幾點`. Reminders in Chinese go to the model.

Bare `stop` and `continue` are not quick commands, because in a chat they usually mean something else.

## Music and volume

`media_control` works with any player that shows up in the Windows media flyout: YouTube Music or YouTube in a browser, Spotify, the Media Player app and others. After a skip it reports the new track, for example "Skipped to the next track: Feel Good Inc. by Gorillaz (Firefox)", so Jarvis never has to guess.

The volume commands change the PC's main volume (0 to 100). Setting a volume also unmutes the PC.

Jarvis's own background music (`play some lofi`) is a separate player. `pause` and `stop the music` end it; to change the track, ask for something else to play.

## Lyrics

While music plays, the desktop buddy shows the lyrics on screen, the line being sung lighting up word by word, in one of five designs with a song card that links to the song's page (see the buddy's README for the designs and her Lyrics menu). Jarvis reads what is playing from Windows, the same way as `media_control`, and finds timed lyrics:

1. in a `.lrc` file in `%USERPROFILE%\.openjarvis\lyrics` (named `Artist - Title.lrc`, or with `[ti:]` and `[ar:]` tags);
2. on lrclib.net, only once **Look up lyrics online** is on in the buddy's settings. Jarvis then sends the song's title, artist and length, and keeps what it finds in `%USERPROFILE%\.openjarvis\lyrics.db`;
3. on YouTube Music, with the same setting, when lrclib.net has no timed lyrics for the song, or several that disagree. Jarvis searches for its title and artist and takes the lyrics of the result whose title, artist and length match.

Results are compared by their words, not only by their title: Jarvis keeps to the language of the version playing, prefers the original words to romanised copies and translations, and shows nothing when it cannot tell which song is meant. `scripts/lyrics_eval.py` measures this on a set of labelled songs.

With the same setting, the song card asks YouTube Music for the song's page, album and year when it opens and shows them, once per song, and Jarvis keeps the answer with the song's lyrics. The cover art comes from the player itself and never leaves the PC.

Songs from YouTube and Bilibili are looked up only when the video's title looks like a song, so vlogs and adverts stay quiet; **Look for lyrics anyway** in the buddy's Lyrics menu looks one up all the same. Live versions and covers get the words without the timing. When the lyrics are wrong, `wrong lyrics` tries the next best match and hides them when there is none, and **Choose lyrics** in the menu lists everything found; when they run late or early, `lyrics are late` (or `early by 1.5 seconds`) moves that song's timing, and Jarvis remembers it.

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

Say when in your own words: `16:30`, `1630`, `4.30pm`, `in 20 minutes`, `in an hour and a half`, `tomorrow at 9`, `friday at 3pm`, `24 December at 6pm`, `on the 24th`, `24/12` (day first), `half past 4`, `5 minutes before 3pm`. A date without a year means the next one. Chinese works too, in either script: `八點半`, `今晚八點`, `聽朝七點一刻`, `二十分鐘後`, `星期五三點`, `12月24號下晝六點`. `下星期五` is the Friday of next week. A time that may mean two things, such as `五六點`, is refused. Jarvis works out the date itself and repeats it back, for example "Reminder #3 set for 16:30 today (Mon 23 Nov): cook dinner."

An hour without am or pm means the next time it comes round: `at 4` said at 14:00 means 16:00. With a later day, 7 to 12 mean the morning and 1 to 6 the afternoon, so `tomorrow at 3` is 15:00. At night, 12 and 1 to 4 are after midnight: `at 12 tonight` is midnight, and `friday night at 1` is 01:00 on Saturday. For words that fit more than one time, such as `before 5pm` or `between 3 and 4pm`, Jarvis asks which.

For a reminder that repeats, say `every day at 9am`, `every weekday at 8`, `every friday at 3pm`, `on mondays and thursdays at 6pm` or `every weekend at 10`, or in Chinese `每晚十點` and `逢星期一朝早九點`. Jarvis repeats the rule and the next time back. It asks if the time or the day is missing. Other repeats (every hour, every other day, monthly, twice a day, or until a date) are not supported: Jarvis says so and sets nothing.

When a reminder comes due:

- a Windows notification from **Jarvis** appears and stays until you dismiss or snooze it (it also stays in the notification centre);
- the desktop buddy comes forward and shows it in her speech bubble until you dismiss or snooze it, with a count when several are waiting.

Reminders are kept in `%USERPROFILE%\.openjarvis\reminders.db` and delivered by the Jarvis server, so they only pop up while Jarvis is running. One that came due while Jarvis was closed pops up when it next starts, marked with the time it was due. Those more than 12 hours late are marked as missed. One of them is shown as "Missed", and several together in one notification, in the buddy's bubble too, with a button that opens the dashboard's Reminders page. The dashboard counts them for a day. To set a missed reminder for a new time, choose **Reschedule** beside it on the dashboard's Reminders page. If the notification cannot be shown, Jarvis tries again 30 seconds later and then less often (at most every 5 minutes) until it appears, you snooze the reminder, or the 12 hours run out; the buddy's speech bubble is shown only once.

To snooze one, use **Snooze** on the notification (10 minutes, 1 hour or 3 hours), say `snooze` within 12 hours, press a time in the desktop buddy's bubble, or choose **Remind me again** on the Reminders page. All but the first take the notification away, so it cannot be snoozed twice. Windows runs the snooze on its own notification, so Jarvis's list does not show it and the buddy's bubble keeps it.

A repeating reminder keeps to its times whatever you do with a single one: snoozing, dismissing or skipping one changes nothing else. If Jarvis was closed for several of them, only the latest is shown, or told of as missed if it is more than 12 hours late. The clock time stays the same when the clocks change. A time that the change skips goes off an hour later that day, and one that happens twice goes off the first time.

To see or cancel them, say `my reminders` or `cancel the dinner reminder` (or its number, which stays the same for a repeating one). For a repeating reminder Jarvis asks whether you mean the next one or all of them. The Reminders page offers **Skip this time** and **Stop repeating**. A to-do with no time still goes to your task list.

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
