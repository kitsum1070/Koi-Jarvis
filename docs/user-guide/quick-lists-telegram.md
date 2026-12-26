# Quick Lists on Telegram

Quick lists let you add a task or a list item in one short message and tick it off later, from Telegram or any other connected channel.

There are two kinds of entry:

- A **task** has no list, for example `Book dentist`.
- A **list item** belongs to a named list. `inbox`, `shopping` and `accommodation` are ready to use, and any other name creates a new list. An item without a list goes to `inbox`.

Either kind can have a [due date](#due-dates). Leave it out and nothing changes.

Every entry gets a number, shown as `#12`. The number never changes, so the one you saw in `/list` stays valid after you add or complete other entries.

---

## Set up a Telegram bot

1. In Telegram, open a chat with **@BotFather**, send `/newbot` and follow the prompts. BotFather replies with a bot token that looks like `123456789:AA...`. Treat it like a password.
2. Send any message to your new bot. Then open `https://api.telegram.org/bot<your token>/getUpdates` in a browser and note the number after `"chat":{"id":`. In a private chat with the bot this is your own Telegram user ID.
3. Bind the bot to an agent, as described below.

!!! warning "Restrict who can use the bot"
    Set `allowed_chat_ids` to the chats that may use the bot. Until it is set, the bot ignores every message, and messages from any chat not listed are always ignored. List several IDs separated by commas, for example `"123456789,987654321"`. Everyone in a listed group chat can use the bot, so list a group only if you trust all its members.

## Bind the bot to an agent

In the dashboard, open **Data Sources**, go to the **Messaging Channels** tab and choose the assistant that should answer. Next to **Telegram** click **Set Up**, paste the bot token and your chat ID, and click **Connect**.

You can also bind through the API. The `config` keys are `bot_token`, `allowed_chat_ids` and, optionally, `parse_mode` (default `Markdown`).

=== "PowerShell"

    ```powershell
    $body = @{
        channel_type = "telegram"
        config = @{ bot_token = "123456789:AA..."; allowed_chat_ids = "123456789" }
    } | ConvertTo-Json
    Invoke-RestMethod -Method Post -ContentType "application/json" -Body $body `
        -Uri "http://127.0.0.1:8000/v1/managed-agents/<agent-id>/channels"
    ```

=== "curl"

    ```bash
    curl -X POST http://127.0.0.1:8000/v1/managed-agents/<agent-id>/channels \
      -H "Content-Type: application/json" \
      -d '{"channel_type": "telegram", "config": {"bot_token": "123456789:AA...", "allowed_chat_ids": "123456789"}}'
    ```

If your server uses an API key, add an `Authorization: Bearer <key>` header.

The bot starts listening straight away. Send `/help` to it to check it is working. Removing the binding (the **Remove** button, or `DELETE /v1/managed-agents/<agent-id>/channels/<binding-id>`) stops the bot.

!!! note "One listener per bot"
    Telegram allows only one listener per bot token. If you bind the same token to a second agent, the second binding is marked `shared` and takes over when the first one is removed. If `config.toml` already runs a `[channel.telegram]` channel with the same token, the binding is skipped and that channel keeps answering. Use a separate bot for each agent you want to reach directly.

---

## Commands

Commands are answered straight away without calling the model, so they work even when your model is slow or offline.

| Command | What it does | Example |
|---|---|---|
| `/add text` | Add a task | `/add Book dentist` |
| `/add list: text` | Add an item to a list | `/add shopping: oat milk` |
| `/list` | Show open tasks and every list with open items | `/list` |
| `/list name` | Show one list | `/list shopping` |
| `/list tasks` | Show open tasks only | `/list tasks` |
| `/list done` | Show recently completed entries | `/list done` |
| `/due` | Show what is due, soonest first | `/due` |
| `/due number day` | Set or change a due date | `/due 12 friday` |
| `/due number none` | Remove a due date | `/due 12 none` |
| `/done number` | Mark an entry as done | `/done 12` or `/done 12 13` |
| `/reopen number` | Reopen a completed entry | `/reopen 12` |
| `/help` | Show every command | `/help` |

A list name is the text before the first colon when it is one to three words. To keep a colon in a task title, start with `task:`, for example `/add task: Call Bob: invoice`.

Rules that apply to every entry:

- Extra spaces are removed, and blank entries are rejected.
- An entry can be up to 300 characters.
- What is open on the same list already is not added twice, whatever its capitals. A new due date given with it is set on the entry that is there.
- List names ignore capitals, so `Shopping` and `shopping` are the same list.
- Marking something done twice changes nothing and keeps the first completion time. Reopening an open entry also changes nothing.

### Due dates

Write the day at the end of an entry, after "by" or "due":

- `/add hand in the essay by 14 January` adds "hand in the essay", due on 14 January.
- `/add shopping: gifts due friday` works for list items too.

The reply always says the date back. Days are read as in reminders: "friday", "tomorrow", "the 24th", "24/12", "14 January", "in 3 days".

- Any other date stays in the text. "Book a table for 24 December" has no due date.
- A due date is a day. With "by friday at 5pm", the entry is due on Friday and "by 5pm" stays in its text.
- If the day cannot be read ("by the end of January"), the words stay in the text and there is no due date. If it does not exist or has passed, the reply also says so.
- "By 3/4" could be a fraction, so it is left alone. Write "due 3/4" or "by 3 April".

Entries with a due date come first in each list, soonest first. The others follow in their usual order. `/due` or `/list due` shows the dated entries of every list under Overdue, Today, Next 7 days and Later. If you already have a list called `due`, `/list due` shows that list; `/due` still shows the dates.

A due date sends no notification. For that, ask Jarvis to remind you.

On the dashboard, **Tasks and lists** shows each due date. Click it to change or remove it. To add one, point at an entry, or reach it with the Tab key, and use the calendar button.

### Plain language

Messages that are not commands go to the bound agent. An agent with no tools of its own is given the quick-list tools here. For one that has its own tools, open it on the Agents page, choose **Edit** next to Configuration and switch on the list tools under **Reminders and lists**. You can then write "add oat milk to shopping", "what's on my shopping list?", "I bought the bread", "rename 12 to wholemeal bread", "the essay is due on 14 January" or "what's due this week?", and the agent uses the same lists. The tools are `quick_list_add`, `quick_list_show`, `quick_list_complete`, `quick_list_reopen` and `quick_list_rename`. They need the `memory:read` and `memory:write` capabilities if you use a deny-by-default security policy.

---

## Settings

Times are stored in UTC and shown in your time zone, Europe/London unless you change it:

```toml
[tools.quick_lists]
timezone = "Europe/Paris"   # any IANA time zone name
db_path = ""                # empty: quick_lists.db in the OpenJarvis data directory
```

The lists live in one SQLite file, `quick_lists.db` in the OpenJarvis data directory (`~/.openjarvis`, or the folder `OPENJARVIS_HOME` points to). To back it up, copy that file while the server is stopped.

---

## What happens on restart

Bindings are saved, so after the server or the computer restarts every Telegram, Slack and SendBlue binding is started again without you doing anything. iMessage bindings are restored on macOS only.

- Start-up is not held up. Each binding connects in the background.
- If the network is not ready yet, for example when Wi-Fi connects a little after Windows starts, the binding retries after 2, 4, 8 seconds and so on, up to every 5 minutes, until it connects.
- If a connection drops later, it is reconnected the same way.
- A binding with a missing or rejected token is not retried. Fix the token and bind again.
- A problem with one binding never stops the others.
- Your lists are in the SQLite file, so nothing is lost.

You can check each binding's state with `GET /v1/channels/bindings/status`:

```json
{
  "bindings": [
    {
      "binding_id": "3f2a9c1b7e4d",
      "agent_id": "a1b2c3",
      "channel_type": "telegram",
      "state": "reconnecting",
      "last_error": "Telegram is not reachable yet (ConnectError).",
      "warning": "",
      "attempts": 3,
      "next_retry_at": 1795000000.0,
      "shared_with": "",
      "updated_at": 1794999992.0
    }
  ]
}
```

| State | Meaning |
|---|---|
| `connecting` | First attempt in progress |
| `connected` | Listening for messages |
| `reconnecting` | Waiting to retry; see `last_error` and `next_retry_at` |
| `invalid_credentials` | Token missing or rejected; not retried |
| `shared` | Another binding already runs this bot; see `shared_with` |
| `skipped` | The channel in `config.toml` already uses this token |
| `unsupported` | Not available on this platform, such as iMessage on Windows |
| `paused` | The agent is paused; connects again when it is resumed |
| `stopped` | The server is shutting down |

Pausing an agent stops its messaging too: the bot stays silent until you resume the agent on the Agents page or with `jarvis agents resume`. Telegram messages sent in the meantime are not answered afterwards. This includes the list commands, because they arrive through the same bot.

---

## Reminders

Quick lists do not send reminders, also not for due dates. Use `/due`, `/list` or ask your agent to see what is still open.
