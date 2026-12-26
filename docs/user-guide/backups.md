---
title: Backups
description: Back up Jarvis's data on your own disk, and put it back
---

# Backups

While Jarvis runs, it makes one backup of its data a day and keeps the last 14. Backups stay on the same disk, in the folder `backups/saved` of the Jarvis data folder (`~/.openjarvis`, or `OPENJARVIS_HOME`). They help after a mistake or a damaged file. They do not help if the disk fails or is lost, so copy that folder somewhere else from time to time.

Make, restore and delete backups in the dashboard under Settings > **Data**, or in a terminal with [`jarvis backup`](cli.md#jarvis-backup).

## What is in a backup

| Part | What it holds |
|---|---|
| Reminders | `reminders.db` |
| Lists and tasks | `quick_lists.db` |
| Chats | `chats.db`, the dashboard's chats |
| Memories | `memory.db`, `knowledge_graph.db`, learned facts, `MEMORY.md` and `USER.md` |
| Agents and schedules | `agents.db`, `scheduler.db` and the folders `operators`, `agent_configs`, `agents` and `templates` |
| IG Digest | `collection.db` and `profile.md` |
| Settings and skills | `config.toml` without its keys, `SOUL.md`, personas, prompts, recipes, skills, tool descriptions and Voice Clip's word lists |

Text from files you indexed is part of `memory.db`, so it is in the backups too.

A chat or memory you delete stays in older backups until those are deleted. Daily ones go after 14 newer ones, so within 14 days if Jarvis runs every day. One you made yourself keeps it until you delete that backup, and one made before a restore until five newer ones of its kind have been made.

## What is not in a backup

- **Koi's own settings**, such as her theme, size and place on the screen. A restore leaves them as they are. Koi keeps no chats that could be backed up: she remembers the last 24 messages until she is closed.
- **Sign-ins and keys.** Saved credentials, connected accounts, messaging connections and the keys in `config.toml` are left out, so that a copied backup gives nobody access. A restore keeps the ones Jarvis has now. If a key is missing afterwards, Settings names it.
- **Uploads and text from connected apps**, which can be added again.
- **IG Digest pictures**, models, logs, traces and usage records.
- **Folders outside the Jarvis data folder**, such as a skills folder that `config.toml` places elsewhere.

Keys are recognised by the name of the setting and by what they look like. A key written into a skill, a prompt or a memory is copied with it.

## Restoring

Choose a backup in Settings and the parts to put back. Nothing changes until Jarvis is started again. In a terminal, stop Jarvis and use `jarvis backup restore`, which works at once. Close other Jarvis windows first, such as an open `jarvis chat`.

1. Every file of the backup is checked.
2. Jarvis makes a backup of the data as it is now. Restore that one to undo the restore. The last five of these are kept.
3. The new files are prepared beside the old ones and put in place together. If anything fails, or the computer loses power, the old files are put back before Jarvis opens its data.

What was added to the chosen parts since the backup is taken out, except from chats. What Jarvis has done since then stays done:

- A reminder that has been shown, snoozed or cancelled is not shown again, unless its time is still to come. A repeating one goes on at its next time.
- A scheduled task or agent that ran does not run again for the same time.
- What an agent has spent still counts against its budget.
- Reminder and list numbers given since the backup are not given to anything else.

### Chats

A restore only adds to the chats:

- Chats and messages written since the backup stay.
- A chat deleted since the backup comes back. To leave deleted chats deleted, do not choose Chats.
- A backup made before Jarvis started to include chats does not offer them, and leaves them as they are.
- Restoring the backup made in step 2 takes the chats that came back out again, except those you have written in.

If `chats.db` was lost or damaged, each browser that still has its [older copy](chats.md#chats-from-before) sends it again, because it may have moved there after the backup was made. A chat you deleted after the backup can come back that way too.

### Damaged files

A file that is too damaged to copy is not in the backup made in step 2. It is kept next to the restored one, under a name with `damaged` and the date.

## Settings

```toml
[backup]
automatic = true  # false turns the daily backup off
keep = 14         # how many daily backups to keep
```

Only daily backups and those made before a restore are deleted automatically. Backups you made yourself stay until you delete them, and nothing else in the `backups` folder is touched.

A daily backup needs 200 MB of free space beyond its own size. If it fails, Settings says why and Jarvis tries again an hour later.
