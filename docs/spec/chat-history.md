# Chat history

The chats that have ended, and how to find one. The list they leave, and the page one opens on, are in [Chats](ui-chats.md).

## The list

**History**, the last filter of the [Chats list](ui-chats.md#the-list), lists the settled chats, whatever each was about: a plan, an AI edit, a gate, a held task, results. It has the list's scope, a project's or every project's on Home, and its readers. A discarded chat is not in it: the person threw it away.

Why "History" and not "Settled": nobody settles a chat by hand, and no button says so, so the word would name nothing the person did.

A task's conversation is one row, however many sessions it took, and has none while a chat is open on the task. Rows are ordered by when the last session ended, newest first, and load a page at a time as the person scrolls. A row is the list's own, never bold, with how the chat ended in place of its state:

| It says | When |
| --- | --- |
| **Planned 3 tasks** | Its plan was committed and created tasks |
| **Updated 2 tasks** | Its plan was committed and only edited tasks |
| **Plan committed** | Its plan was committed and only changed the spec |
| **Answered** | Its task or its gate was answered |
| **PR merged**, **PR closed** | The PR it opened ended so |
| **Ended** | The person pressed [End chat](planning-sessions.md#end-chat): it had nothing to write |
| **Runs started** | It was about results and started the runs it proposed |
| **Closed** | Anything else: its task closed or went on without it |

## Search

A search field above the rows finds the chats whose title or messages, the person's or the agent's, hold every word typed, in any case and order. A word of one or two letters is looked for in titles only. A row found by a message shows the passage that matches in place of its last message. The filter and the search are in the URL.

Why messages too: what a person remembers of an old chat is often something said in it, not its title.

## Opening one

A chat opens beside History as beside the list: its whole conversation, and its composer where [a follow-up](planning-sessions.md#after-a-commit) is possible. History opens none by itself.
