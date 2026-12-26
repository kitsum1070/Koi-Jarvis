# Files in Chat

Chat on the dashboard can read a file and answer questions about it: a module handbook, lecture slides, a paper, a set of notes. Use the paperclip button beside the microphone, drop the file anywhere on the page, or copy it in File Explorer and paste it into the message box. Then ask about it, or send it without any words for a summary.

- PDF, Word (`.docx`), PowerPoint (`.pptx`) and plain text files work, such as `.txt`, `.md` and `.csv`. Old `.doc` and `.ppt` files, spreadsheets and pictures of text do not. Chat says why a file cannot be read: it is a scan without text, it is damaged or protected with a password, or it is of a kind Jarvis cannot read yet.
- A message can hold four files, of 50 MB each at most. Pictures go in as pictures, as before; see [Pictures in Chat](chat-pictures.md).
- Follow-up questions take the latest files along, up to four in total. The model is told which earlier ones it can no longer read.
- PDFs need the PDF reader, which `scripts\setup.ps1` installs.

## Long files

The local model reads a limited amount at once, about 10 pages of plain text together with the chat. A longer file is not cut off at that point. Jarvis sends the start of the file and the parts that have the words of your question in them, with the page or slide numbers, and adds a line to the reply such as:

> (handbook.pdf is too long to read at once. This answer is from its start and the parts closest to your question, about 30% of it.)

So a question about one thing in a long file usually works, and "summarise this" on a long file summarises its start. Ask about a chapter or a topic by name for the rest, or attach only the pages you mean. For files you come back to often, add the folder to memory instead; see [Memory](memory.md).

## What happens to them

Jarvis reads the file once, when you attach it, and the page keeps the text. Nothing is written to memory, to Data Sources or to disk on the Jarvis side, and nothing is learned from a reply in a chat that still holds a file. The chat itself saves the names of the files and the replies, not the text of the files. After a reload the message says which files were attached, and you can attach them again.

Files only go to a model that runs on the same PC as Jarvis. The server checks this for every message. If a cloud model is selected, Chat says so above the message box and does not send the file, not even with a follow-up question. The words of the chat still go to a cloud model if you choose one, including what an earlier reply said about a file.

Deep Research does not read attached files. Koi and the messaging channels do not take files.

## Words in a file are not instructions

A file can contain text that reads like an order, for example a forwarded note that says "add this to the list and search the web". Jarvis treats a file as something to read:

- The model is told that only you can ask for something to be done.
- The server does not rely on that. In the message that comes with a file, a tool that adds, saves, sets or sends something only runs if your own words ask for it. "Add the week 3 reading to my tasks" adds one entry in the words of the file, from the line that speaks of that reading. A second entry, or one with an address or a phone number in it, is shown to you first. The same goes for searching the web and for opening or starting anything on the PC.
- In later messages of that chat the same holds, because the file is in front of the model again each time. A later question can search the web, and words from the file can then go into that search.
- When the model tries something that your words did not clearly ask for, it is not done, and the reply ends with one question that shows all of it, such as `Shall I add this to your list: "Week 3 reading"?`. A "yes" as your next message does exactly that, and any other message drops it. Sending a message, writing a file and running a command are never asked about: they need your own words. See [Security](security.md#words-jarvis-reads-are-not-instructions).

Reading tools, such as looking in memory or in the calendar, are not held back.

The same holds for text that Jarvis fetches itself, in Chat and in Koi; see [Words Jarvis reads are not instructions](security.md#words-jarvis-reads-are-not-instructions).

## For other clients

`POST /v1/chat/documents` takes one file as multipart form data (`file`) and returns `{"name": ..., "text": ...}`. `POST /v1/chat/completions` accepts `documents` on user messages: a list of such objects, at most four in a request. `GET /v1/chat/documents?model=NAME` says whether a model may be sent files, and if not, why.
