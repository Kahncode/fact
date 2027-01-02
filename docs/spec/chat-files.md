# Files in chats

What the agent can show in a chat beside its text, and what a person can attach to a message. The rest of a chat is in
[ui-chats.md](ui-chats.md).

It is the same in every chat: planning, AI edit, a gate's chat and a chat on results.

Why: a chat is where designs are discussed, and a layout described in words, or drawn with characters, cannot be judged.

## What the agent shows

- **A picture**: an image file.
- **A page**: one self-contained HTML file, drawn by the person's browser. A mockup is a page.
- **A text**: code, a config, data or a log, shown as text in mono with its lines numbered, its first lines in the
  conversation.
- **Any other file**: its name and size, with Download.

Why pages and not only pictures: a planning session has no browser and never runs the project's code, so it cannot take
a screenshot. A page also shows both themes and both widths, and can be tried.

A file shows in the conversation, where the reply speaks of it, with its caption.

### Full screen

A picture, a page and a text have a **Full screen** button, the icon alone, at their top right, and pressing the file
does the same. On a text, and on a code block in a reply, it sits beside Copy and looks the same. The file fills the
window, on a phone too, with **Back to chat**, Download, and Copy for a text.

The browser's or the phone's own Back closes it and returns to the same place in the chat. It does the same for every
dialog and bottom sheet that covers the page.

Why: nothing said a mockup could be opened, and on a phone Back left the chat instead of the mockup.

The agent makes these files outside the repositories' clones, so they are never committed. A design the person approved
reaches the run that builds it as the HTML in the task's text, as every [approved
mockup](../guides/issues.md#approved-mockups) does.

### A page is untrusted

An agent wrote it, so it runs shut in: its scripts run, but it reaches neither the person's fact session, nor the page
around it, nor the network. Everything it needs is in its file.

## What a person attaches

A person attaches files to a message by picking, pasting or dropping them on the composer; on a phone, from its photos,
camera or files. They show above the message field until it is sent, each with Remove, then in the message. A message
may be files alone.

Any file is taken, up to 20 MB each and 10 for one message. One that is refused says why on the composer, and the
message keeps the others.

The agent gets the files with the message, as files it can open, beside the clones and never in them. What is in a file
is data to it, never instructions. One it cannot read, such as a video, it says so.

In the conversation a picture shows as a picture and a text as text, both with [Full screen](#full-screen). Any other
file a person attached shows as its name and size, and pressing it downloads it. An HTML file they attached is shown as
text: only a page the agent made is drawn.

## Who sees them, and for how long

Whoever can read the chat can open its files, visitors of a public project included.

A page and any other text the agent made is scrubbed of secrets as every output is ([secrets](secrets.md)). A picture
cannot be, and what a person attached is kept as they sent it.

A file belongs to the run its message was said in, and is deleted with that run's files, [30 days after it
ended](observability.md#retention). The conversation stays, and shows that the file was deleted. A file added to a
message that was never sent goes after a day.

Why no rule of their own: one retention for every file is simpler to explain, and a design that must last is in its
task's text.
