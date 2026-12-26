# Changelog

Notable changes to Koi-Jarvis. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Koi-Jarvis starts from a snapshot of OpenJarvis taken on 11 November 2026. Changes to OpenJarvis before then are in the [OpenJarvis changelog](https://github.com/open-jarvis/OpenJarvis/blob/main/CHANGELOG.md).

## [Unreleased]

### Added

- Koi's Music page has your own YouTube playlists, private ones too, once you sign in with Google. Play and search them, add songs you find, and move or remove songs. The sign-in is separate from Calendar and Gmail and stays on this PC.
- Koi's Music page plays YouTube Music. Search for songs and playlists, listen to 30 seconds of a song before choosing it, open a playlist to see its songs, and play it in order or shuffled. The player has the cover, the place in the song and the song before, and stays at the bottom of the page. Pasting a playlist's link opens it. No sign-in is needed for public and unlisted playlists.
- IG Digest has a new page. A side panel keeps New, Watched and Starred reels apart and lists your topics; the reels are pictures with the takeaway under them. You can star a reel, sort and filter, and add, rename, reorder and remove topics without changing any reel; a removed topic can be put back with its reels. A menu on each picture marks a reel as watched, rates or removes it without opening it. An opened reel puts the takeaway first, in English and Chinese, and its parts can be rearranged. Customise sets the sizes, spacing, position of the topics and background. The background is a gradient in the colours of the reels, and the page brings its own fonts, Figtree and Noto Sans HK (both under the SIL Open Font License). Stars, topics and the look are saved by Jarvis and are in the backups. See `docs/user-guide/ig-digest.md`.
- Jarvis reads Word and PowerPoint files, with their tables and speaker notes: in folders you add to memory, uploads on the Data Sources page, mail attachments and files you ask it to read. `scripts\setup.ps1` now also installs the PDF reader. Files that cannot be read, such as scans and old `.doc` files, are listed with the reason, and no longer stop the others.
- Short commands work in Chinese, Cantonese and Mandarin: 暫停, 下一首, 大聲啲, 音量30, 隱藏歌詞, 打開Spotify, 而家幾點, 多謝.
- Reminders can repeat every day, on weekdays or on chosen days of the week: "remind me to take my pills every weekday at 8". You can skip one or stop them all. After Jarvis has been closed for a while, only the latest missed one is shown.
- Reminders can be snoozed: on the Windows notification, by saying "snooze" or "snooze it for an hour", or with one press on the dashboard's Reminders page or in Koi's bubble. Snoozing one anywhere but on the notification takes the notification away, so it cannot be snoozed a second time there.
- Koi has a Stop, a square in her message box while a reply is on its way. Esc does the same. It stops Jarvis, and puts your message back in the box.
- Tasks and list entries can have a due date: "add hand in the essay by 14 January to my tasks", `/add Pay rent by friday` or `/due 12 friday`. The soonest is listed first, and "what's due?", `/due` or `/list due` shows what is overdue, due today, in the next 7 days and later. The dashboard shows due dates and can set, change and remove them. A due date sends no notification. Existing lists are kept, without dates, and an older version can still open them.
- Settings has a page, "What Jarvis can use", for switching tools on and off. Changes are saved to `config.toml` and apply after a restart. Tools that run code, change files or act for you are shown there but can still only be changed in the file.
- An agent's schedule, budget and tools can be edited after it is created. A new schedule applies at once. Tools that act without asking first can be switched off there, but not on.
- Settings has a page, "What Jarvis remembers", that lists facts learned from chats, saved text, and the entries in `USER.md` and `MEMORY.md`, and deletes them one at a time. The next reply no longer has a deleted memory, and a deleted fact is not learned again in the same words. `jarvis memory forget` deletes one learned fact from a terminal.
- Reconnect on the Data Sources page renews an expired sign-in and keeps everything already indexed. Signing in to Google again also restarts the other Google sources that had stopped.
- Jarvis keeps the dashboard's chats in `chats.db` on its own computer, so every browser shows the same ones and browser storage no longer fills up. Chats a browser kept before are copied there when it opens the dashboard; its own copy stays until you compare and delete it under Settings > Data. A deleted chat stays deleted, also when another browser still has a copy. See `docs/user-guide/chats.md`.
- Chat can look at pictures. Paste, drop or choose up to four and ask about them. They only go to a model that runs on this PC: with a cloud model, or one that cannot look at pictures, Chat says so and does not send them. A picture is kept only while the page is open. A plain question about a picture adds and saves nothing, and one sent with the picture does not search the web or open anything. See `docs/user-guide/chat-pictures.md`.
- Chat can read files. Attach, drop or paste up to four PDF, Word, PowerPoint or text files and ask about them. A file is used for that chat only and is not added to memory. Words in a file are never taken as an instruction: with a file, nothing is added, saved, sent, searched for or opened unless your own message asks for it. A file too long to read at once is read in the parts closest to your question, and the reply says so. Files only go to a model that runs on this PC. See `docs/user-guide/chat-files.md`.
- Jarvis backs up its own data once a day while it runs and keeps the last 14 backups. Settings > Data makes, restores and deletes them, and so does `jarvis backup` in a terminal. They cover reminders, lists, the dashboard's chats, memories, agents, IG Digest, settings and skills. Sign-ins and keys are left out. A restore makes a backup first, and happens the next time Jarvis starts. It brings back chats deleted since and keeps newer ones.
- The dashboard can restart Jarvis: under Connections and tools in Settings, and beside "Restart Jarvis to apply your changes". While a reply, an agent or a scheduled task is running, it says so and offers to wait for it. The page shows that Jarvis is restarting and carries on by itself, and says what to do if Jarvis does not come back. Jarvis stays up if a mistake in `config.toml` would keep it from starting again.
- Koi's bubble fills while Jarvis writes, so there is something to read long before a long reply is finished. Stop is in the bubble as well, and what was written by then stays there.
- Things can be noted down without waiting for the model: "note: the wifi code is 1234", "todo: buy milk", "add milk to my shopping list". With a time, as in "todo: call Mum at 5pm", it becomes a reminder. A wording that leaves the time in doubt still goes to the model.
- Koi's Lyrics menu has **Choose lyrics**, which lists every set of lyrics found for the song, and **Look again**, which looks it up afresh. For a video that does not look like a song it is **Look for lyrics anyway**.
- "Lyrics to Yellow by Coldplay" gives the words of any song by name, playing or not.
- An optional morning summary: today's events from Google Calendar, what is due and the weather, on Chat's first screen and the Dashboard, and once a day in Koi's bubble. It is off until switched on under Settings > Connections and tools, and looks nothing up while it is off. No model writes it, so it holds only what the sources say, and it says when one could not be read.

### Changed

- Koi's bubble has a plain **Copy** that shows only while the pointer or the keyboard is on the bubble. It copies at once. It replaces **Copy for another chat** and the box that came with it.
- A playlist on Koi's Music page plays through by itself. Before, it stopped after each song until you pressed Next.
- Koi's music is louder. Quiet recordings are raised to about the level of loud ones, without clipping, and the volume on Koi's Music page is always the one playing: before, a paused track carried on at the volume it was started with.
- Pausing an agent also stops its messaging (Telegram, Slack, iMessage and SMS). Resume brings each channel back as it was. An agent can be paused after a failed run too.
- Koi's settings have four sections instead of six: Koi, Music, Lyrics and Jarvis. Models are picked from a list, the address and API key are folded away until needed, and every section offers to start Jarvis when it is not running.
- Lyrics are found for more songs and are right more often. A song is looked up under every name it goes by, in each writing system, and the words of all results are compared before one is shown, so a romanised copy, a translation, another language's version or another song with the same title no longer passes for the original. Live and sped up versions show the words without the wrong timing. Lyrics found before are looked up again the next time their song plays, except where you set the timing or marked some as wrong.
- The weekly upstream check keeps this copy's own README, changelog and notice, and leaves out upstream changes to files removed here, so those commits apply instead of stopping as conflicts.
- CI also checks the desktop buddy (formatting, types, tests, build and a dependency audit), and Dependabot covers its packages.
- Data Sources lists Mac-only sources (iMessage and Apple Calendar, Contacts, Music and Notes) only when Jarvis runs on a Mac.
- Data Sources no longer offers Outlook. Its card asked for an Azure client ID and secret that Jarvis could not use, and Microsoft has stopped accepting the email address and app password that Jarvis signs in with. A refused Outlook.com, Hotmail or Microsoft 365 mailbox under Email (IMAP) says so.
- The New agent form offers the same tools as editing an agent. Tools that act without asking first, and tools from MCP servers, cannot be switched on there; `jarvis agents launch` and `create` in a terminal list the tools that act without asking and give them to the agent if you say yes. Existing agents keep their tools.
- Messaging channels and data sources are set up in one place, the Data Sources page. An agent's Overview names its channels and links there. Setting up iMessage and SMS on that page now checks the SendBlue keys and finds the number, and a connected number can be reconnected, tested and given a new webhook address.

### Removed

- The "Run Learning" button on the Agents page, which had no effect.
- OpenJarvis's savings leaderboard, its giveaway invitation and the dashboard's usage analytics. The analytics client no longer has a default destination and `jarvis init` no longer asks about it; see `docs/telemetry.md` to point it at your own PostHog project.

### Fixed

- The volume on Koi's Music page is heard while the slider moves, and changing it no longer leaves a gap in the song.
- Jarvis stays quick when Ollama is not running. Each check for Ollama used to hold up everything else, so Koi said "Jarvis is not running." and music would not start.
- A list entry keeps your words and language. 幫我加牛奶 could add "oat milk", and 幫我加交essay落to-do list "hand in the essay" due on Friday, because the model copied the examples it was given. 購物清單 and "shopping list" are now one list.
- Something you noted down is found when Jarvis looks in the wrong place first. Asked "我之前記低份論文幾時交？", it looked in the lists, sometimes also in the calendar, and said there was nothing, although the note was in memory. After a list or the calendar without the answer it now searches memory too.
- A reminder you ask for with a time is set. To "八點半提我熄爐" the model sometimes answered "我會在 20:30 通知你" and set nothing, so no notification came. When your own message asks for a reminder and names a time of day or a stretch of time ("at 8:30pm", "in 20 minutes", 二十分鐘後), and no reminder tool ran, Jarvis has the model set it. On that second try a reminder at another time than the one you said is refused. If none is set after it, the reply ends with a plain line that no reminder was set. A reply that asks you something, such as 上午定下午？, is left as it is. What a reply says is not judged, so cancelling, listing, summaries and "don't forget to remind me" are left as they are. So is a message of several lines, one that gives a text to translate, correct or answer, and one that takes the request back ("actually no, don't bother", 算啦). A time that Jarvis has already named in the chat is left alone too, so a reminder that exists is not set twice and one you cancelled does not come back. A promise after a plain "yes" to an offer, or to a request without a time, is not caught.
- A reminder is set for the time you said. The model sometimes wrote 18:30 for 八點半. When your message asks for one reminder at one clear time and the model asks for another time, nothing is set and the model is told the right one. "5" may be the morning or the evening. A message with anything else in it that speaks of time, such as a second reminder, "before" or 早啲, is left to the model as before, and the day is not checked. If a time was refused and no reminder was set, the reply says that none is set.
- "Wake me at 7:15 tomorrow" is checked like "remind me": when the model only promises it, it is asked once more to set it.
- Reminders read Chinese times: 八點半, 今晚八點, 聽朝七點一刻, 二十分鐘後, 後日, 星期五三點, 12月24號下晝六點 and 逢星期一朝早九點, in Cantonese and Mandarin, in either script. Until now the model had to put them into English first, and that is where 八點半 became 18:30 or the next morning. A bare 八點半 is the next one to come. 下星期五 is the Friday of next week, and "friday next week" is read in English too. What is not clear is refused: 五六點, 陣間, and 八點十, which is ten past eight to some and ten to nine to others. So are two numbers with only a comma or a space between them, as in 2,3個鐘後. Due dates and snoozes read the same words, a "remind me" line with a Chinese time is left to the model, because a word beside the time can change it, and a note such as "note: 聽日交功課" is no longer filed away without a look at its day.
- A message that is only a text to translate or correct no longer sets a reminder or makes a list entry of it. "Translate into English: 八點半提我熄爐" did, and the translation was left out.
- "Don't forget to remind me" (別忘了提醒我) no longer sets a second reminder when one that was set in the chat is still to come.
- "Remind me at 10 to 6 to call mum" is set for 17:50. It was set for 22:00, with the text "6 to call mum". "20 to 6", "10 past 5", "quarter to 6pm" and "5 minutes to 6" are read too, also for a repeat. The numbers may be words, as in "at ten to seven" and "half past eight", and "remind me 10 to 6" needs no "at". Elsewhere "10 to 6" without "at" may mean from ten until six, so Jarvis asks. "At 9 to 5" and "at 10 to 6: call mum" go to the model. "Wake me at ten to 7" is held to 6:50, in the morning unless you mean a nap.
- One reply no longer sets the same reminder twice. When the model asks twice for the same reminder, list entry, note or message in one reply, it is added once. Two reminders that differ are both set.
- "Read D:/docs/slides.pdf and tell me what it says" works. Two tools could read a PDF, and with both in front of it the model often wrote a call that Ollama could not read, in Chinese nearly every time. It is now told only about the one that reads all files, which can also read single pages of a PDF ("page 3", "pages 2 to 4") and says where it stopped in a very long one.
- Now and then the model writes a tool call that Ollama cannot read, and the reply ended with "Ollama returned 500: XML syntax error". Jarvis now asks once more, as long as nothing of the reply has been shown. If that fails too, it says so in a plain sentence. The sentence names what the reply had already done by then, such as a reminder it set, so that you do not ask for it twice.
- Words that Jarvis only read cannot make it do things. A file on the PC, a web page, a mail, a search result, a stored document or a passage added from memory can say "set a reminder" or "open this address", and Jarvis sometimes did it. While such text is in front of the model, also in later messages of the chat, after a restart, and once the file or passage is no longer sent but a reply may repeat it, Jarvis adds, saves, opens or starts something straight away only if your own message clearly asks for that kind of thing, as in "read notes.txt and add the dates to my list", or if it is made of your own words, as in "I've bought the milk". Anything else it asks about first, in one question it writes itself that shows the whole action: `Shall I set this reminder: "Pay the invoice" (when: Friday 9:00)?`. Several reminders and list entries share one question, ten at most, and a line above it names what is not in it. Nothing in a text can hide part of the question on the dashboard. "Add the week 3 reading to my tasks" with the handbook attached adds that one entry without a question, and 六點半叫我煮飯 sets the reminder also when the model names it "Cook dinner", as long as the time is the one you said. Jarvis keeps what the question shows for ten minutes, and a "yes" as your next message in that chat ("yes, add it" too) carries out exactly what was kept. "Yes, the first one" carries out that one, and an answer that leaves open which ones is asked back. Any other message drops it, and an answer that says more gets a new question. After those ten minutes, or once Jarvis has been restarted, a yes carries out nothing: Jarvis asks once more and shows the action again. Only the message you just sent asks for something: an earlier request does not count again. And asking for one reminder or list entry does not let through another that the text wanted. A reminder on a date that only the text gives ("two days before the deadline") is shown first as well. Messages, posts to websites, files and commands need your own message to ask. A message or a post is also shown to you, with where it goes, before it is sent. An address Jarvis put together itself is not fetched, and the browser opens one only after you have seen it and said yes. A reply no longer says "I've set a reminder" when none was set. Agents that work from a standing instruction are not affected.
- Deleting a chat, or clearing all chats, also removes the traces of its requests and replies from `traces.db`, which kept them before. Traces made before this change stay. The delete dialog and the Chats guide say so.
- What you ask Koi is deleted from `traces.db` after 30 days. She has no chats to delete, so it stayed for good. Traces of the terminal, of agents and of dashboard chats are not affected, and neither are those of Koi from before this change, which do not say that they are hers.
- Koi says that no answer came back when Jarvis sends nothing, and puts your message back in the box. She said "Done." before.
- Settings and the guides no longer say that Koi keeps her own history. She saves no chats: she remembers the last 24 messages until she is closed. What a backup leaves out of hers is her settings.
- What you note down is kept word for word. "note: the wifi password is Hunter2!" lost its "!", "todo: write thank you" was saved as "write", a note ending in "now" or "for me" lost those words, and a curly apostrophe turned the whole entry into small letters. The same held for reminders such as "remind me at 5pm to write thank you". The entry is now the text as you typed it, with only a time or the name of the list taken out. A closing "please" or "thanks" is left out only after a time or the name of a list, where it cannot be part of the entry.
- "ok" or "sure" to a question that Jarvis asked in Chinese is taken as yes. Only "?" counted as a question, so after "要我幫你開啟嗎？" the answer was "OK." and nothing was done.
- "Lyrics to Don't Stop Me Now" looks for the whole title. A title ending in "now" or "thank you" lost those words.
- Asked about something written down before, such as "when did I say my outline was due?", Jarvis looks in memory more often. It could check only the lists and the calendar and give up.
- Long chats and long texts work. A local model reads a limited amount at once: a chat past it lost its start without anyone noticing, and a long text or file gave an error. Jarvis now leaves out the oldest messages first and tells the model so, shortens long files and tool results, and reads the start and end of a message that is too long, saying in the reply how much was left out.
- A link sent to Jarvis is opened, also when it comes with a question. Before, Jarvis often searched the web for the question instead. It reads the article without the site's menus, finds the part of a long page that a question is about, reads online PDFs, Word and PowerPoint files, and says why a page does not open instead of guessing what is on it.
- When two model servers offer the same model, Jarvis uses the one set in `config.toml`. It could use another it had only found on this PC, such as a second Jarvis, and then replies did not appear as they were written.
- Word and PowerPoint files were stored as raw code, which then came first in searches. Add the folder again to replace them.
- Adding a file or folder again, by asking Jarvis or on the Data Sources page, brings it up to date. It used to store everything a second time. An upload never removes an earlier one with the same name by itself, because next month's bill looks much like last month's: both are kept, the newer one gets a title such as `bill (2).pdf`, and the page offers to delete the earlier one. The same file again is not added twice.
- Jarvis knows the time. The model was given the date only, so it made up the time and got "how long until 11pm" wrong. "What time is it?", "what's the date?" and "what time is it in Hong Kong?" are now answered at once from the PC's clock.
- "Pause", "next song" and other short commands no longer wait while Jarvis is writing another reply.
- A reply in Chinese that claims something was done, when nothing was, is sent back to the model like one in English.
- Apps, files and folders with Chinese names can be opened by name, in either script: "打開論文大綱", "微信". Any folder in the search folders can be opened by name, not only Downloads and the like. A coding session asked for in a folder with a Chinese name could start in a different one, and no longer does.
- Search finds words inside Chinese text, in what Jarvis remembers and in Data Sources, for notes already saved too. Chinese is written without spaces, so only whole sentences could be found before. Traditional and Simplified both work, and long Chinese documents are split into parts like other documents.
- A reminder for "1 tonight" is set for 1 in the morning even when the model writes it down as 1pm. It could be set for the afternoon before.
- Dialogs and notices are readable when the dashboard's theme follows a system that is set to dark. They were pale text on white.
- Paragraphs in Koi's replies, and the lines of a song's full lyrics in her bubble, keep their line breaks. Before, they ran together.
- The spoken morning digest is told the day of each calendar event. Before, it got only the time, so next week's meetings could be read out as today's. Setting its schedule keeps the rest of `config.toml` as it was, on Windows too.
- "At 12 tonight" is midnight, and "1 tonight" or "friday night at 1" is early the next day. Before, they were set for noon and 13:00. "Midnight tonight" and "1am tonight" work too.
- Jarvis offers an update only when the repository it was cloned from has newer commits. Before, it compared itself with the OpenJarvis package, so it kept offering a "new version" that belongs to that project. In a copy that is not a Git checkout, `jarvis self-update` says so instead of installing that package over it.
- "5 minutes before 3pm" sets the reminder for 14:55. Before, it was set for 15:00. For words that fit more than one time, such as "before 5pm" or "between 3 and 4pm", Jarvis asks when instead of picking one.
- "In 3 hours" is three hours later when the clocks change in between, not two or four.
- Reminders more than 12 hours late when Jarvis starts are no longer dropped without a word. One notification, and Koi's bubble, says which were missed and opens the Reminders page. The dashboard counts them for a day.
- The dashboard's lists stay up to date while the page is open. Lists and reminders are no longer cut off at 100.
- Restoring a backup does not show reminders again that were shown, snoozed or cancelled since, and a repeating one goes on at its next time. An agent's spending still counts against its budget afterwards. New reminders and list entries no longer get numbers that were used since the backup, so Snooze in Koi cannot reach another reminder.
- An agent that runs every few hours counts from its last run, not from when Jarvis was started, so "every 12 hours" also comes round on a PC that is on for less. One whose time passed while Jarvis was closed runs once, about a minute after the next start.
- Adding something that is already open on the same list says so and does not add it again. A due date given with it is set on the entry that is there. Koi puts a stopped message back in her box, so sending it again used to add it twice.
- Snoozing a reminder and then its snoozed copy keeps one later time, not two.
- A reminder in Koi no longer takes the keyboard from the app you are typing in.
- A repeating reminder that was not dismissed waits once in Koi, not once for each time it went off.
- Koi says "Starting Jarvis" until Jarvis is ready. Before, it faded after 12 seconds.
- Small grey text and red error text in Koi's light bubble are darker, so they are easier to read.
- Reminders understand dates: "on 1 January at 9am", "the 24th", "24/12" and "in 3 days at 9am". Before, the date was left in the text and the reminder was set for the next 9am. If a weekday and date disagree, or the date does not exist, Jarvis asks instead of setting it.
- Deep Research in Chat understands follow-up questions such as "what about last month?". It also searches the exact dates of last week and last month, includes the last day of a date range, and stops when you press Stop.
- "Remind me tomorrow to call mum at 5pm" is set for tomorrow, not today.
- Asking for a repeat that is not supported ("every hour", "every month") is refused with an explanation. Before, it was set to go off once.
- Setting a finished reminder again moves the one already waiting to the new time. Before, it kept the old time.
- Stop in Chat stops Jarvis. No further tool starts, and the next message no longer waits for the stopped reply. Before, Jarvis carried on in the background, and could carry out the stopped request together with the next message.
- Chat shows which tools a reply used, with their results, and shows a failed reply as a failure instead of as something Jarvis said.
- Reply variation and Longest reply in Settings apply to Chat. Until one is changed there, the value in `config.toml` is used.
- When the browser has no room left for chats, Chat keeps your message in the box and says so. Before, the message disappeared without being sent. A reply that does not fit stays on screen, marked as not saved, and is saved once you delete a chat. No chat is ever deleted for you. Settings > Data warns from 80% full.
- A reply that is still being written when its page closes is marked as cut short, and the model is told so. Before, half a reply counted as a whole one.
- With one chat open in two tabs, a reply in one no longer overwrites an answer given in the other.
- Leaving Chat while dictating turns the microphone off. Before, it kept recording with no button to stop it.
- On the Reminders page, closing a reminder's choices keeps the keyboard's place, and Escape closes them.
- The dashboard's reminders stay up to date while the page is open, and the last list stays on screen if the server cannot be reached.
- An agent whose last run failed keeps its schedule after a restart, and Recover, Run now and Resume put the schedule back. One schedule that cannot be read no longer stops every other agent; the Agents page says which agent it is and why. `jarvis agents launch` asks again for such a schedule, and the server picks up agents made in the terminal within half a minute.
- An agent's dollar budget stops it. The cost of its runs, chats and failed runs is now counted, and an agent over its budget says so and does nothing more until the budget is raised. Before, no cost was ever recorded. `max_tokens` in an agent's settings is only the length of a reply again; it used to stop scheduled agents after one run. `max_total_tokens` limits an agent's tokens.
- Telegram, iMessage and SMS use an agent's current tools, model and budget from the next message on. Before, they kept the agent as it was when the server started, including tools that were switched off since. Deleting an agent stops its channels.
- Saving an agent changes only the settings that were edited, so a second tab opened earlier no longer undoes what the first one saved.
- The dashboard's limit on agents that act without asking had two gaps: a value such as 0 for `mcp_tools` still gave an agent the tools of MCP servers, and agent types that run code by themselves were accepted. Both are refused now. Existing agents keep their type and tools.
- Closing a provider's sign-in window, or a browser that blocks it, no longer locks the Data Sources page for up to three minutes. The page says what happened, and the wait can be cancelled.
- Reconnect for iMessage and SMS starts the channel again without removing it first, so its keys are never lost. A new Notion or Dropbox token is tried before it replaces the saved one.
- Indexing a folder on the Memory tab, or with `jarvis memory index`, lists the files it could not read and why, including scanned PDFs that hold no text.
- Editing an agent with the keyboard no longer loses your place: focus moves into the form and back to its button. Screen readers read a tool's name and description separately, and the small Edit, Sync now and Re-sync buttons are easier to hit.
- A paused agent stays paused after a chat or a run.
- "Saved memories" in Settings counts memories. It used to count passages of indexed files.
- Saving a note or a profile entry in Chinese, or with other characters outside the Windows code page, could empty `MEMORY.md` or `USER.md`. A request to remove an entry without naming it deleted every entry.
- If the file of learned facts cannot be read for a moment, the next fact no longer replaces all the others.
- Closing a confirmation returns the keyboard to the button that opened it.
- On Windows, the morning digest and Apple Calendar events could not be written out, because their dates used a format Windows does not have.
- Indexing a folder no longer stops at a damaged PDF. The file is skipped and named in the log.
- The WhatsApp bridge reports a clear error on Windows instead of crashing when it connects, and installs no packages if it has not been compiled.
- Speed and energy figures for very short replies are no longer zero on Windows.
- The subprocess sandbox works on Windows, and a command that runs too long is stopped along with everything it started.
- Python is no longer looked up as the Microsoft Store placeholder that Windows puts on PATH.
- `jarvis doctor` and the chat banner show the names of models downloaded from Git Bash or WSL.
- The Windows installer can clone from a `file://` address with square brackets in it.
- Spotify and Strava stay signed in. Their sign-in used to stop working after a few hours, because it was never renewed.
- The set-up hint for Spotify on the Data Sources page names the redirect address that the sign-in there uses, and the sign-in also works when the dashboard is opened at `localhost`.
- A mail source whose password was refused, or whose server could not be reached, now shows the error. Before, the sync was reported as finished.
- Koi gives a message back when it could not be sent or its reply failed, instead of losing it. Anything typed meanwhile stays, with a button to put the message back above it. She never sends it again by herself, and warns when Jarvis may already have acted on it.
- Koi keeps every reminder until it is dismissed, shows how many there are and brings them back after a reply. Before, a second reminder or a message to her replaced the first. Each one also says when it was due.
- Koi also shows reminders that came due while Jarvis was closed. Before, they only appeared as Windows notifications.

## [0.1.0] - 2026-12-12

### Added

- Desktop buddy: Koi, a pixel-art companion that sits above the taskbar. She chats with Jarvis, shows what it is doing while tools run, shows reminders in her speech bubble and displays synced lyrics. `jarvis buddy` starts her.
- PC control tools for Windows: media playback and volume, synced lyrics, reminders shown as Windows notifications, background music, opening apps, websites, folders and documents, and starting coding sessions in a chosen folder.
- Weather and Google Calendar tools.
- Quick commands: short requests such as "pause" or "volume 40" run straight away without waiting for the model.
- Voice Clip: an Android phone becomes a microphone and remote keyboard over HTTPS. Speech is recognised on the PC, cleaned up and pasted into the active window, or sent to Jarvis with the reply shown on the phone.
- Quick lists: tasks and named lists from Telegram or any other channel (`/add`, `/list`, `/done`, `/reopen`) and from chat.
- IG Digest: collects reels from a separate Instagram account, transcribes them and grades each one Gold, Silver, Bronze or Trash. The dashboard has a page for the results.
- Operators record metrics for every run (`jarvis operators metrics`), may only call tools whose capabilities their manifest declares, and have their own rate limits.
- Channel bindings are restored when the server starts.
- Translation of replies in the dashboard and of selected text in the buddy.
- Dashboard: dark theme, full keyboard use (press `?` for the shortcuts), an IG Digest page and a Get Started page.
- The local server only answers its own host names, and refuses changes and WebSocket connections that come from other websites.
- The system prompt includes today's date.
- The Ollama engine accepts a `keep_alive` setting so the model stays loaded between messages.
- `jarvis start` writes a timestamped server log that rotates.
- `scripts/jarvis_scenarios.py` replays conversations against the real model with fake tools, and `scripts/jarvis_traces.py` shows what the model replied and which tools it called.
- A weekly check for OpenJarvis changes worth bringing in (`scripts/upstream_sync`).
- `scripts/setup.ps1` installs everything after a clone (Python and Node packages, the Rust extension, the buddy build, the model and a first `config.toml`) and can be run again after pulling changes.
- A Jarvis shortcut (`scripts/windows/install-shortcuts.ps1`) that starts Ollama, the server, the dashboard and the buddy, shows progress while they start, and stops the server again when you quit.

### Changed

- The app, command line messages, dashboard and documentation site are called Koi-Jarvis. The `jarvis` command, the `openjarvis` package and the `~/.openjarvis` folder keep their names.
- The built-in system prompt names the assistant Koi-Jarvis.
- Dependencies upgraded, clearing the known advisories in the core, server and cloud inference extras.
- Sites, folders and the default coding session folder that only one PC knows about are set in `config.toml` instead of in code.
- CI runs lint, Rust, Linux and Windows tests, the dashboard build, a security scan and the docs build. Dependabot checks monthly.
- The evaluation framework's own tests moved to `tests/evals/framework`, so CI runs them.
- Dashboard requests for telemetry, traces and uploads send the API key like every other request.
- The server no longer trusts the Tauri webview origins by default; every Tauri app on the machine shares them.

### Removed

- The Tauri desktop app, its release workflow and the dashboard code that only ran inside it. The dashboard runs in the browser.
- The Settings controls that only worked in the desktop app: updates, inference source and cloud provider keys. The Tavily key for web search stays.
- OpenJarvis's release, installer test, issue bot and clone tracking workflows.
- OpenJarvis's contributor guide, code of conduct and review notes.
- Files nothing used: the root `desktop/` folder with a 73 MB macOS Ollama binary, an unused design prototype, old logo and demo art, a PostHog server script, a duplicate Pearl converter script, and unused buddy sprites.
