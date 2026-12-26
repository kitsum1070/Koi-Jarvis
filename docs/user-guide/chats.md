---
title: Chats
description: Where the dashboard's chats are kept, and how older ones move there
---

# Chats

Jarvis keeps the dashboard's chats in one file on the computer it runs on: `chats.db` in the Jarvis data folder (`~/.openjarvis`, or `OPENJARVIS_HOME`). Every browser and tab that opens this Jarvis shows the same chats. Chats with Koi are not kept: she remembers the last 24 messages until she is closed or you choose **Forget conversation** in her tray menu.

Keeping them there sends nothing online. What you write still goes to the model you choose, which can be a cloud model.

Pictures are not kept with a chat. See [Pictures in Chat](chat-pictures.md). Of an attached file, the chat keeps the name but not the text. See [Files in Chat](chat-files.md).

## Chats from before

Until now each browser kept its own chats. The first time a browser opens the new dashboard, it copies them to Jarvis. This happens in every browser that has some, and the chats end up in one list.

- If the copying is cut short, it starts again by itself. Nothing is doubled.
- The copy in the browser stays. Under Settings > **Data** > Chats, **Compare with Jarvis** checks every message in it. If Jarvis has everything, you can delete the copy there. Nothing else deletes it.
- A chat Jarvis cannot accept is named there and stays in the browser. **Export this copy** saves the browser's copy as a file.

## Long chats and long texts

A local model reads a limited amount at once: 16,384 tokens unless `JARVIS_NUM_CTX` says otherwise. With Jarvis's instructions and tools in it, that leaves room for about 4,500 words of English, or about 5,000 Chinese characters. The chat you see always stays whole. Of what is longer, the model gets less:

1. Very long files and other results of tools are shortened in the middle.
2. The oldest messages are left out. The model is told so, and should say that it can no longer see that part when you ask about it. Start a new chat for a new subject, and repeat what matters.
3. A message that is too long by itself is read from its start and its end. The reply says how much was left out, so you can send the text in parts.

A larger `JARVIS_NUM_CTX` leaves more room, but needs more memory on the graphics card, and replies become much slower once the model no longer fits on it.

## When Jarvis is not running

Messages that Jarvis has not confirmed are kept in the browser and sent again until it does. Chat says so above the message box. They are sent the next time that browser opens the dashboard, if you close it before.

A reply that was being written when its page closed keeps the text it had, and says that it was cut short. The model is told so with your next message.

With one chat open in two tabs, each tab shows what the other wrote when you come back to it. A reply the other tab is still writing says that it may have been cut short, and fills in every few seconds until it ends.

## Deleting

A deleted chat is gone from `chats.db` and from the older copy in the browser you delete it in. Another browser's older copy can still hold it until you delete that copy, but the chat does not come back from there. Jarvis keeps only its random ID, to recognise it.

[Backups](backups.md) made before still have it. The daily ones are deleted after 14 newer ones, so within 14 days if Jarvis runs every day. One you made yourself keeps it until you delete that backup. Restoring the chats of such a backup brings it back.

Jarvis also records each request with its reply and what its tools returned, as a trace in `traces.db`. The **Insights** page shows the latest ones. A request from Chat is recorded with its chat, so deleting the chat, or clearing all chats, removes those traces too. If Jarvis cannot remove them at that moment, it does so the next time it starts.

What you ask Koi belongs to no chat. Jarvis deletes those traces when they are 30 days old. It looks a minute after it starts and then every hour, as long as traces are switched on.

Some traces stay:

- Those made before Jarvis recorded the chat with each trace. The dialog names the day when you delete a chat that is older than that.
- What you ask Koi before both she and Jarvis have been updated to do this. Those traces do not say that they are hers.
- What you ask in the terminal or through an agent. None of those belong to a chat.

Traces are not in backups. To record none at all, set `enabled = false` under `[traces]` in `config.toml`.

Deleting a chat does not delete what Jarvis learned from it (Settings > **What Jarvis remembers**).

## Copies

Jarvis's daily [backups](backups.md) have the chats too. Restoring one brings back chats that are missing, and leaves newer ones in place. **Export** under Settings > **Data** > Chats saves all of them as one file, and **Import** puts the chats of such a file in place of all present ones.
