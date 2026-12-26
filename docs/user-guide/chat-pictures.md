# Pictures in Chat

Chat on the dashboard can look at pictures: a slide, an error message, a photo of a note. Paste one into the message box, drop it anywhere on the page, or use the picture button beside the microphone. Then ask about it, or send it without any words.

- A message can hold four pictures. PNG, JPEG, WebP and GIF work (a GIF by its first frame). HEIC photos from an iPhone usually have to be saved as JPEG first.
- Large pictures are shrunk before they are sent, so very small text can become hard to read. Cut out the part you mean if the answer gets it wrong, and check anything important against the picture.
- Follow-up questions take the latest pictures along, up to four in total. The model no longer sees older ones and is told so.
- Text copied from Word or Excel is pasted as text.

## What happens to them

Pictures only go to a model that runs in Ollama on the same PC as Jarvis. The server checks this for every message. If a cloud model is selected, or a model that cannot look at pictures, Chat says so above the message box and does not send them, not even with a follow-up question. The words of a chat still go to a cloud model if you choose one, including what an earlier reply said about a picture.

Chat keeps a picture only while its page is open. After a reload the message says that a picture was there. The picture is not saved with the chat, in the browser, in chat exports, in Jarvis's traces or in its memory, and Jarvis learns no facts from replies in a chat while it can still see a picture. The replies themselves are saved like any others.

Details hidden in a photo, such as where it was taken, are removed before it is sent.

Jarvis can use its tools on what it reads in a picture, for example to add an item to a list. If you only ask a question about a picture, Jarvis cannot add an entry, set a reminder or save anything from it. When the picture comes with the question, it also cannot search the web or open anything on the PC, unless the question asks for that, such as "look this up". For a later question in the same chat it can search the web, and words it read in the picture can go into that search.

Deep Research works with text only. Koi and the messaging channels do not take pictures.

PDF, Word, PowerPoint and text files can be attached in the same way. See [Files in Chat](chat-files.md).

## For other clients

`POST /v1/chat/completions` accepts `images` on user messages: a list of PNG, JPEG or WebP files in base64, at most four in a request and 5 MB each. `GET /v1/chat/pictures?model=NAME` says whether a model accepts them, and if not, why.
