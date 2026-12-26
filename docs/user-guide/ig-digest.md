# IG Digest

IG Digest watches Instagram for you. Every three days a separate Instagram account (the *collecting account*) gathers up to 15 new reels, downloads and transcribes them, and a judge decides whether each one is worth keeping:

| Verdict | Meaning |
|---|---|
| **Gold** | Genuinely useful, non-obvious and well supported |
| **Silver** | Useful, but partly obvious, padded or narrow |
| **Bronze** | Some value, mostly known or low effort |
| **Trash** | Nothing worth keeping; dropped straight away |

Gold, Silver and Bronze reels go into your **collection**, which you can browse at any time on the **IG Digest** page. The **Dashboard** shows the Gold and Silver reels you have not watched yet; click one to read its takeaway, key points and anything to be careful about, then open the reel from there only if it is worth it. Every takeaway is shown in English and in Traditional Chinese (Hong Kong) so you can skim it in either language. Every reel links back to the original post on Instagram.

!!! warning "Automating Instagram puts the account at risk"
    Instagram's terms do not allow automated access, and it can ask for a security check, limit actions or suspend accounts that behave like bots. IG Digest keeps the risk low: it uses a dedicated collecting account (never your main one), a normal Chrome window with a saved login, only reads pages and follows at most a few creators a day, never likes, comments, saves, shares, posts or sends messages, and never calls Instagram's private API. The risk is still not zero, so only use an account you can afford to lose. When Instagram shows a security check, the run stops and the IG Digest page tells you; it never types a code or answers a challenge for you.

---

## Where reels come from

The collecting account reads four sources, in this order:

1. **DMs**: reels your main account sends to the collecting account. Send a reel here whenever you want it summarised.
2. **Saved**: posts saved by the collecting account.
3. **Following**: the newest posts from creators it follows.
4. **Reels**: Instagram's recommendations.

Reels that come from DMs or Saved are judged on their merits, because you picked them. The others are judged against your taste profile.

Creators of Gold reels are added to a follow queue, and the collecting account follows up to three queued creators a day. Followed creators whose reels are only ever Bronze or Trash (across at least eight reels) are listed in the run log as candidates to unfollow; nothing is unfollowed automatically.

## What you need

- Google Chrome and the browser and keyring packages:

    ```powershell
    uv pip install playwright keyring
    ```

- `yt-dlp` and `ffmpeg` on your `PATH` (or set `ytdlp_path` and `ffmpeg_path`, see [Settings](#settings)).
- The desktop speech extra for local transcription (faster-whisper): `uv sync --extra desktop`.
- For the default judge, the headless command-line model tool set in `judge_command`, signed in. For the local judge, a vision model in Ollama, for example `ollama pull gemma3:4b`.

## First run

### Moving an existing digest across

If you already have a digest folder with `reels.json`, import it once:

```powershell
jarvis igdigest import --from C:\path\to\ig_digest
```

The import:

- copies Gold, Silver and OK reels into the collection, renaming **OK** to **Bronze**;
- leaves Trash reels out of the collection but remembers them, so they are never downloaded again;
- keeps your thumbs up and down ratings and which reels you had read;
- copies the thumbnails, your taste profile (`profile.md`, with OK renamed to Bronze), `follow_queue.txt` and `followed.txt` into the Jarvis data folder (`~/.openjarvis/igdigest/`).

Running it again is safe; reels already in the collection are left alone.

The existing browser login in `%LOCALAPPDATA%\ig_digest\browser` is used as it is, and the collecting account's username is read from the settings file next to it, so you do not need to sign in again. Check with:

```powershell
jarvis igdigest login
```

### Starting from scratch

```powershell
jarvis igdigest login --setup --show
```

This asks for the collecting account's username and password (the password goes to Windows Credential Manager, never to a file) and opens a visible Chrome window so you can complete any security check. Add the username and, for DM collection, your main account to `config.toml`:

```toml
[igdigest]
username = "your_collecting_account"
main_account = "your_main_account"
```

Edit `~/.openjarvis/igdigest/profile.md` to describe what you want to keep. The judge reads it before every run.

## Daily run

Run everything once by hand to check it works:

```powershell
jarvis igdigest daily
```

`daily` is `collect` (sign in, follow queued creators, gather and download new reels, transcribe them) followed by `judge` (learn from new ratings and label changes, judge every pending reel, add the keepers to the collection). You can run the two steps separately with `jarvis igdigest collect` and `jarvis igdigest judge`. Videos, audio and frames are deleted once a reel is judged; only a small thumbnail is kept. `jarvis igdigest status` shows the last run, how many reels are waiting and the collection counts. The judge writes each takeaway in English and Hong Kong Chinese; reels without a Chinese takeaway, such as ones imported from an older collection, get one at the end of the next `judge` step (40 per run), or all at once with `jarvis igdigest translate`. Logs are in `~/.openjarvis/igdigest/logs/`.

### Scheduling it

Automatic runs use `jarvis igdigest daily --scheduled`, which is meant to run once a day. Each check decides what to do:

- **Not due yet**: nothing happens. Collection is due every 3 days (`interval_days`), counted from the last scheduled collection.
- **Due**: a normal run, the same as `jarvis igdigest daily`.
- **Due but paused**: only reels your main account sent by DM are collected and judged. Saved, Following, Reels and the follow queue are skipped.

Automatic collection is paused while either of these is true:

- no reel has been marked watched for 2 days (`idle_days`);
- 15 or more Gold and Silver reels are unwatched (`max_unwatched`). Bronze is not counted, because it never appears on the Dashboard.

Opening a reel on the IG Digest page counts as watching, and so does **Mark watched** on the Dashboard; opening a reel on Instagram does not. After an idle pause, marking any reel as watched restarts the cycle: the next daily check collects, then every 3 days after that. The unwatched limit does not restart the cycle; collection simply carries on at the next due check once you are below the limit. Set `idle_days` or `max_unwatched` to `0` to turn that rule off. The IG Digest page says when collection is paused and why, and `jarvis igdigest status` shows the same under `schedule`.

Running `jarvis igdigest daily` (or `collect`) yourself ignores the schedule and the pauses.

IG Digest ships an operator, `ig_digest`, which runs the check at 09:00 every day. Its only job is to call the `igdigest_run_daily` tool once and report what happened. You can trigger one tick by hand:

```powershell
jarvis operators run ig_digest
```

and activate the schedule with `jarvis operators activate ig_digest`. Operator ticks only run while a Jarvis process with the scheduler and an agent engine is running. The cron time uses the configured operator time zone. If none is set, Jarvis uses the local time zone, falling back to UTC when it cannot determine the local zone.

For a run that happens even when Jarvis is not open, register a Windows scheduled task that calls the daily step directly (it needs no chat model for this step):

```powershell
$jarvis = (Get-Command jarvis).Source
$action = New-ScheduledTaskAction -Execute $jarvis -Argument "igdigest daily --scheduled"
$trigger = New-ScheduledTaskTrigger -Daily -At 9:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3)
Register-ScheduledTask -TaskName "Jarvis IG Digest" -Action $action -Trigger $trigger -Settings $settings
```

Only one run can happen at a time, and a check that has just collected moves the next due date on, so an operator tick and the scheduled task never collect twice.

If your task runs `igdigest daily` every 3 days, switch it to the daily scheduled check so the pause rules apply:

```powershell
$jarvis = (Get-Command jarvis).Source
$action = New-ScheduledTaskAction -Execute $jarvis -Argument "igdigest daily --scheduled"
Set-ScheduledTask -TaskName "Jarvis IG Digest" -Action $action -Trigger (New-ScheduledTaskTrigger -Daily -At 9:00)
```

### Turning off the standalone task

If you ran IG Digest on its own before, Windows has a scheduled task called **IG Digest daily**. Once the Jarvis run has worked for a day or two, turn that task off so Instagram is not visited twice a day. This disables it without deleting it:

```powershell
Disable-ScheduledTask -TaskName "IG Digest daily"
```

Check it with `Get-ScheduledTask -TaskName "IG Digest daily" | Select-Object TaskName, State`. To remove it completely later, use `Unregister-ScheduledTask -TaskName "IG Digest daily" -Confirm:$false`.

## Browsing the collection

Open **IG Digest** in the sidebar. The panel at the side holds two choices.

**Lists** say what you have done with a reel:

- **New**: reels you have not opened yet.
- **Watched**: reels you have opened, last watched first.
- **Starred**: reels you want to find again. Press the star on a picture, or **Star** on an opened reel. A star is only a bookmark; it teaches the judge nothing.
- **Removed**: appears once something is removed, see below.

**Topics** narrow the list to one subject, with the number of reels beside each. **All** shows every topic.

Above the pictures you can search titles, takeaways in English or Chinese, key points, recipes, creators and a reel's ID, or four or more characters of it; choose the order (best, newest, oldest or shortest first, last watched first for reels you have seen, and last removed first under Removed); and filter by Gold, Silver, Bronze or starred only. The filter shows how many reels each rating has. Under **Watched**, **Starred at the top** keeps your starred reels first.

Under each picture are the title, the rating, the length, how long ago the reel was collected (`3d` is three days, `2w` two weeks) and the start of the takeaway. A reel without a picture shows its title on the colour of its topic.

Point at a reel, or move to it with the keyboard, and a button with three dots appears on its picture; on a touch screen it is always there. Its menu marks the reel as watched or new, gives a thumbs up or down, removes it, or opens it on Instagram, all without opening the reel, so a reel you rate or remove this way is not counted as watched. Under **Removed** the menu restores a reel.

### Reading a reel

Click a reel. The takeaway comes first, in English and Chinese, then the key points, anything to be careful about, the recipe for cooking reels (metric units and UK ingredient names) and what to try. The line under the takeaway says when the reel was collected and where it came from. The small icons by the picture have their names on hover, and a click on the picture opens the post on Instagram. From there you can:

- **Star** it;
- **Mark as new** to put it back under New, or **Mark as watched**;
- open the original post on Instagram, in a new tab;
- change the rating or topic from the two menus under the title. The judge's own label is marked **(judge)** in the menu, so you can put it back;
- give a thumbs up or down. A thumbs down also removes the reel. Ratings and changed labels are used at the start of the next run to update the "Learned from ratings" section of your taste profile, so the judge learns what you like;
- remove the reel. An **Undo** button appears straight away, and removed reels stay under **Removed** for 7 days (`undo_days`), where you can restore them. Restoring clears a thumbs down. After that they are deleted for good, but still remembered so they are never collected again.

Opening a reel counts as watching it: it comes off the Dashboard and keeps automatic collection going (see [Scheduling it](#scheduling-it)). It does not jump away, though. It stays under New, dimmed and marked **Opened**, until you leave the page or press **Move it to Watched now**.

The left and right arrows go to the previous and next reel of the same topic, and **Esc** goes back to the list, to the reel you came from.

### Topics of your own

**Edit topics** adds, renames, reorders, sorts and removes topics. None of this changes a reel: renaming keeps every reel in the topic, and removing a topic shows its reels under **Other** and deletes nothing. A removed topic that still has reels stays listed under **Removed topics**, and **Put back** returns it to its old place with those reels, however much you have changed since. Adding a topic under the name of a removed one brings that topic back too. To move one reel, open it and choose another topic.

Each change is saved on its own, so the page can be open in two windows without one undoing the other's topics.

The judge still files new reels under the six topics it started with (Cooking, Language, Life hacks, Study, World and Other). It puts nothing in a topic you added; those hold the reels you move there, and moving a reel into one of them teaches the judge nothing.

### Making the page yours

**Customise** changes the size of the pictures, the spacing, whether the takeaway shows under each title and whether it is in English or Chinese, round or square corners, the size of the topic list and whether it sits at the left, the top or the right, and the background (a gradient in the colours of the opened reel or of the first colourful picture in the list, or plain). **Back to the standard look** undoes all of it.

On an opened reel, **Arrange** lets you move its parts (takeaway, key points, be careful, recipe, buttons, picture and other reels) between a left column, the middle, a right column and a bottom row. Drag a part, or use the buttons and the menu on it; hide a part with its cross and bring it back with **Show**. Drag a grey handle, or focus it and press the left and right arrows, to change a column's width. Three ready layouts are one press away.

Stars, topics, the order and the look are saved by Jarvis, so they are the same in every browser and are part of the backups.

**Collection**, at the foot of the side panel, says when the next collection is, or why it is paused.

The same actions are available from the command line:

```powershell
jarvis igdigest list --verdict gold,silver --unwatched
jarvis igdigest list --search salmon
jarvis igdigest remove salmon recipe
jarvis igdigest restore
```

`remove` accepts a reel id, an Instagram link or a few words from the title. If the words match several reels, it lists them and removes nothing. `restore` without an id brings back the most recent removal.

## Using it from chat or Telegram

Give an agent the IG Digest tools and you can ask things like "what Gold reels haven't I watched?", "remove the salmon recipe reel" or "undo that". The tools are:

| Tool | What it does |
|---|---|
| `igdigest_list` | List or search the collection |
| `igdigest_remove` | Remove a reel by id, link or description |
| `igdigest_undo_remove` | Restore a removed reel (the latest one by default) |
| `igdigest_mark_watched` | Mark a reel as watched or unwatched |
| `igdigest_rate` | Rate a reel up or down; down also removes it |
| `igdigest_run_daily` | Run the scheduled check (used by the operator); `force` collects from every source now |

For chat, add them to the agent's tools, for example in `config.toml`:

```toml
[agent]
tools = "igdigest_list,igdigest_remove,igdigest_undo_remove,igdigest_mark_watched,igdigest_rate"
```

For Telegram, bind a bot to a managed agent (see [Quick Lists on Telegram](quick-lists-telegram.md)) and select the same tools for that agent. When a description matches more than one reel, the agent is told which ones match and asks you to pick, so nothing is removed by mistake.

## Choosing the judge

The default judge is a headless command-line model, called once per batch of reels with read-only access to the folder holding the transcripts and contact sheets. It keeps the judging quality you are used to.

To judge on your own machine instead, switch to a local vision model through a Jarvis engine. Contact sheets (one frame every 3 seconds) are sent to the model as images:

```toml
[igdigest]
judge = "local"
local_engine = "ollama"
local_model = "gemma3:4b"
```

Small local models are faster to set up but less reliable at spotting weak or dubious reels. Switch back by setting `judge = "cli"`. To use a different command-line model, change `judge_command`, `judge_model` and, if its flags differ, `judge_args`.

## Settings

All settings live in the `[igdigest]` section of `~/.openjarvis/config.toml` and are optional.

| Setting | Default | Meaning |
|---|---|---|
| `data_dir` | `~/.openjarvis/igdigest` | Collection database, thumbnails, logs and pending reels |
| `browser_profile` | `%LOCALAPPDATA%\ig_digest\browser` | Chrome profile holding the collecting account's login |
| `username`, `main_account` | read from `%LOCALAPPDATA%\ig_digest\config.json` if present | Collecting account and the account that sends DMs |
| `sources` | `["dm", "saved", "following", "reels"]` | Where to look for reels, in order |
| `max_new` | `15` | Reels processed per run |
| `max_follows` | `3` | Creators followed per run |
| `interval_days` | `3` | Days between scheduled collections |
| `idle_days` | `2` | Pause scheduled collection after this many days without a watched reel (`0` turns it off) |
| `max_unwatched` | `15` | Pause scheduled collection while this many Gold and Silver reels are unwatched (`0` turns it off) |
| `whisper_model` | `small` | faster-whisper model (CPU, int8) |
| `judge` | `cli` | `cli` or `local` |
| `judge_command`, `judge_model`, `judge_args` | preset | Command-line judge |
| `local_engine`, `local_model` | `ollama`, `gemma3:4b` | Local judge |
| `profile_path` | `<data_dir>/profile.md` | Taste profile |
| `undo_days` | `7` | How long removed reels can be restored |

## API

The server exposes the collection under `/v1/igdigest` (protected by the API key like every other `/v1` route): `GET /reels` (filters `verdict`, `unwatched`, `q`, `category`, `removed`), `GET /unwatched`, `GET /reels/{id}`, `POST /reels/{id}/watched`, `POST /reels/{id}/rating`, `POST /reels/{id}/labels` (`verdict`, `category`), `POST /reels/{id}/star` (`starred`), `POST /reels/{id}/remove`, `POST /reels/{id}/restore`, `GET /thumbs/{id}`, `GET /topics` (the topics in order, each with a fixed `key` and a `name`, and the removed ones), `POST /topics/add`, `/topics/rename`, `/topics/order`, `/topics/remove` and `/topics/restore` (one change each), `GET` and `PATCH /prefs` (the page's look and order; a `PATCH` sets the settings it names and keeps the rest) and `GET /status` (counts per verdict and category, the topics, the automatic `schedule` and any pause).
