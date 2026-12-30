# Files in chats

What the agent can show in a chat beside its text, and what a person can attach to a message. The rest of a chat is in [ui-chats.md](ui-chats.md).

It is the same in every chat: planning, AI edit, a gate's chat and a chat on results.

Why: a chat is where designs are discussed, and a layout described in words, or drawn with characters, cannot be judged.

## What the agent shows

- **A picture**: an image file.
- **A page**: one self-contained HTML file, drawn by the person's browser. A mockup is a page.

Why pages and not only pictures: a planning session has no browser and never runs the project's code, so it cannot take a screenshot. A page also shows both themes and both widths, and can be tried.

A file shows in the conversation, where the reply speaks of it, with its caption. Pressing it opens it full screen, on a phone too.

The agent makes these files outside the repositories' clones, so they are never committed. A design the person approved reaches the run that builds it as the HTML in the task's text, as every [approved mockup](../guides/issues.md#approved-mockups) does.

### A page is untrusted

An agent wrote it, so it runs shut in: its scripts run, but it reaches neither the person's fact session, nor the page around it, nor the network. Everything it needs is in its file.

## What a person attaches

A person attaches files to a message by picking, pasting or dropping them on the composer; on a phone, from its photos, camera or files. They show above the message field until it is sent, each with Remove, then in the message. The agent gets them with the message, as data.

## Still open

- Which files a person may attach, and how large.
- How long a chat's files are kept.
- Who sees them on a public project: a secret in a picture cannot be scrubbed as text is.
