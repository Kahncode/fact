# Chats

Where a person talks with an agent: the list of chats, the planning view, and AI edit. How planning works behind it is
in [planning.md](planning.md) and [planning-sessions.md](planning-sessions.md).

## Chats

A chat is an interactive session a person talks to, a planning session, an AI edit or a gate's chat, until it is
settled: its plan is committed and its `.fact/` PR, if it has one, is merged or closed, its gate or its held task is
answered, its task is closed, it is ended, or it is discarded. A task's closing settles the chat open at that time; one
a message goes on with afterwards is open until it is settled itself. A settled chat moves from the list to its
[History](chat-history.md), and stays reachable from its task's page and its runs.

A project's **Chats** tab lists that project's chats. Home's **Chats** tab lists those of every project the person can
read, each with its project as a tag.

Why: many sessions run at once, and following and settling them all from one list is what makes an agent UI pleasant.
The Inbox stays for what blocks runs.

**Every chat can end in any way.** Whatever it was opened on, its agent may propose an answer, a plan (spec and tasks),
a change of `.fact/`, or nothing, as the conversation goes. A button that opens a chat gives it its first message and
what it is about, never a limit on how it ends.

Why: an AI edit that found a missing CI check could only say so, and the person had to start again in another chat to
file it. It is one page and one session, so it is one code path too.

**A chat never changes code.** The only PR it opens is of `.fact/`. Any other change, however small, becomes a task, or
is made [with the person's own agent](#in-fact-or-with-your-agent) in their own checkout. This holds in every project.

Why: a chat's workspace is light. It installs nothing and runs no test, so nothing would have checked the code before
its PR.

### The list

Rows are ordered by their latest message, newest first, so a chat moves up whenever either side writes. A row shows its
title, its state, the last message's first lines, its age, and a `plan`, `AI edit`, `gate` or `improve` tag, the last
for a [chat on results](experiments.md#a-chat-on-the-results).

| State | Means |
| --- | --- |
| **Answering** | A turn is running, its preparation and one the agent starts by itself included |
| **Your turn** | The agent replied; the title is bold while the person has not opened the chat since |
| **Ready to commit** | The plan is complete |
| **Committing the plan** | Commit plan is running |
| **Ready for PR** | It may open its `.fact/` PR, and writes nothing else |
| **Opening the PR** | Open PR is running |
| **Saving the draft** | Its run is ending, idle or paused by its person |
| **Paused** | It cannot go on until capacity comes back: its run is [paused](runs.md#a-paused-run). The reason is under it, in the [words of a paused run](ui-runs.md#runs) |
| **In review** | Its `.fact/` PR is open on GitHub, whatever else it wrote |
| **Draft** | Its run ended; a message resumes it |

- The filters are **All** and **Your turn**, with their counts, then **[History](chat-history.md)**, without one:
  nothing in it waits. All is every chat not settled. The tab shows the Your turn count, and the header's chats icon
  every project's ([ui.md](ui.md#navigation)).
- Paused takes the place of Answering and of a commit, a PR or a draft under way, never of a state that waits on the
  person: a chat that is Your turn or Ready to commit stays so while its runner is away. It is not in Your turn, and its
  row is grey with the pause icon.
- The open chat's header says its state in the same words, and its row follows the header at once, with nothing more
  read. The other rows are as fresh as the list of runs ([30 seconds](ui.md#how-fresh-a-page-is)).
- `j` and `k` move in the list, `c` opens a new chat.
- Unread is per person.

### The page

The page takes the whole window. The list is its left sidebar, and the open chat takes the rest, with its plan at the
right edge. Both side panels are resized by hand and remembered. From 1024 to 1280 px the plan sits under the
conversation.

The tab opens on a chat by itself: the last one opened there while it is still listed (remembered in the browser, per
project and for Home), else the newest that is Your turn, else the newest. With no chat to open, an empty state invites
to start one.

### A chat over any page

From 1024 px, the header's chats icon opens a chat as a popup over the page, under the header at the right. A person
talks to an agent about what they are looking at, with it in view.

- **It opens the last chat of the page's project**, at once. With none, or once that one is settled, it opens a [new
  chat](#new-chat) about the page. The icon also closes it, as Close and Escape do. Closing only hides it: the chat goes
  on.
- **What was typed and not sent stays**, for each chat: another chat in its place, the chat's page and a reload lose
  none of it. It lasts as long as the browser tab, until it is sent or the person signs out. Each project has one unsent
  new chat.
- **It follows the person.** They go from page to page and it stays as it is, with its chat, into another project too. A
  page never opens it, closes it or changes its chat. A reload brings it back as it was. Each browser tab has its own.
- **Outside a project** (Home, the Inbox) the icon goes to Home's Chats, the chats of every project, once the chat that
  followed the person there is closed.
- **On the Chats pages it hides**, as they show chats whole, and there the icon opens Home's Chats. It comes back on the
  next page.
- **Its header** has the chat's title, with its project, state and cost under it, then **New chat**, **Open the chat's
  page** and **Close**. The title opens the recent chats, to go to another in place, and **All chats**: those of the
  page's project first, then others, each with its project. Over a page of another project than the chat's, the chat's
  project stands out and New chat says where it goes: "New chat in atlas".
- **It holds the chat of a [narrow window](#on-a-narrow-window)**, whole: its Chat | Plan switch, questions, files,
  Dictate and the commit.
- **It is moved and resized by hand**: dragged by its header, resized from any edge or corner. It always stays whole
  inside the window. Its place and size are remembered in the browser, one for every chat and tab.
- **Every button that opens a chat opens it there**: a task's, a gate's and a result's Chat, Plan, AI edit, and a chat's
  [card](notifications.md#while-fact-is-in-front). New chat on the Chats pages and New task open the page.
- A link in it opens in the page behind.

Below 1024 px nothing floats. The narrow header has the chats icon too, except on the Chats pages: by the same rules it
opens the chat full screen, and Back returns to the page as it was.

**What it is about.** A new chat opened from a page about one thing (a task, a run or a step, a comparison, an
experiment, a benchmark task) is about that thing: its name shows over the conversation, and × removes it before the
first message. The agent is given what the thing is and its state, as data. From any other page a new chat is about
nothing in particular.

- It is set by the first message and never changes, wherever the person goes next. It stays in view as a link.
- New chat takes the page the person is on now. On a phone, that is the page they came from.
- It is context alone. Such a chat is not the task's own, so it never holds the task back from the scheduler. A task's
  **Chat** and a gate's open their own chat, as [below](#a-chat-on-a-task-or-a-gate).

On Home, a new chat about nothing asks which project first, as [New chat](#new-chat) does.

Why it follows the person and is not tied to a page: a person looks things up while they talk, and a chat that changed
or went with each page would leave them at that moment. Why the icon opens the project's own chat all the same: a chat
the person left open is one they want with them, one they closed elsewhere is not. Why a popup: a panel squeezes wide
pages such as the run graph, and a bubble always covers something, the composer of a chat included. Why the narrow
layout inside, at any size: it opens about as wide and never grows past what that layout is made for, so there is no
third layout to keep.

### On a narrow window

Below 1024 px the tab opens on the list, which takes the whole page. A chat opens in its place, with Back to where the
person came from: the list, or [the page it was opened over](#a-chat-over-any-page). Its header has New chat in the
chats icon's place.

- The open chat fills the window: its conversation scrolls and the composer stays at the bottom.
- The bottom bar is hidden, so the composer has the bottom edge to itself. Back shows it again.
- A **Chat | Plan** switch at the top shows the conversation or the panel, never one under the other. Plan carries the
  number of tasks the plan writes, and no count when it writes none. When it changes only `.fact/` it reads **Chat |
  Changes**.

Why: stacked, the conversation starts a screen down and the plan is below all of it, so the two things a person goes
between are the furthest apart.

### New chat

**New chat**, the list's primary button, opens an empty chat in the project, at once and ready to type in. No task or
run exists before its first message; the first keystroke only [prepares a workspace](planning-sessions.md#starting). On
Home it first asks which project, among those the person may write. **New task** on the Tasks tab opens the same page.

### A chat on a task or a gate

**Plan** and **Chat** open the chat, [over the page](#a-chat-over-any-page) from 1024 px, and send their [default
message](planning-sessions.md#starting) with the same click. While the agent gets ready, the composer is focused and its
field says "Add anything it should know…": what the person sends before the first reply goes into the agent's first
turn.

What the chat is about shows once, as the first row of the conversation: why the task is held, or what the run asks,
formatted. The title is the task's.

Opened by its link before anyone started it, or after a discard, the page starts nothing: the default message is in the
field, editable, for the person to send.

## In fact or with your agent

Every button that starts a chat is one split button: New chat, a task's or a gate's Chat, AI edit and its entry points
(Settings' header, Fix, New experiment, Ship, Try on live runs, Drop, updating deprecated uses), an experiment's, a
comparison's or a benchmark task's [Chat](experiments.md#a-chat-on-the-results), and Analyze. Its main part does the
person's choice; its arrow opens a menu of two rows, **In fact** and **With your agent**, the choice ticked. Picking a
row does it and remembers it, in the browser, for every chat, as the app's other remembered choices are. A browser that
remembers nothing starts In fact.

- **In fact** starts the chat as a run of the project, with the `ai` icon. The label is the button's own: "New chat",
  "Fix".
- **With your agent**, with the clipboard icon (Lucide `ClipboardCopy`, `yourAgent`), opens a dialog in place with a
  prompt to copy, for [your agent](glossary.md) in the person's own checkout. The label stays the button's own and only
  the icon tells the choice, because "New task with your agent" is too long for a button. fact runs nothing and records
  nothing for it: no run, no transcript, no cost, only what it produced, a PR, a gate's answer or tasks. The dialog says
  so in one line.
- **While fact cannot run the chat**, as when no runner of the project's pool is connected, there is nothing to choose,
  so the button is one plain button without an arrow, with the clipboard icon. It opens the prompt, in a dialog that
  says why fact cannot run the chat. The remembered choice does not change, so the split button comes back once fact can
  run it. Home's New chat, which asks for the project first, says so in the dialog alone.

Each prompt holds what the chat would have started from, written out, and the exact links the agent needs, since it
works in another repository and knows nothing of fact:

- the pages of fact's [docs for agents](site.md#docs) its chat needs, each by its full URL, for the factory's own fact
  version;
- the page on API tokens, when the chat calls the API.

The table says what each prompt holds besides:

| Chat | The prompt also holds | What comes back to fact |
| --- | --- | --- |
| New chat (planning) | The project, its spec's place, its tasks' source, and fact's planning rules | The spec commit and the tasks, filed by the agent |
| AI edit and its entry points | The whole error with its file and line, the commit with its link, the check to pass, and what fixed means | The PR, which the person reviews |
| A gate's Chat | The gate, its run and its question, and how to send the answer through the API as the person | The gate's answer, recorded as the person's |
| Analyze | The experiment and how to read its runs and scores through the API | Nothing: the report stays in the agent's session |

**No prompt holds a token.** Where the agent must call fact's API, the docs for agents tell it to ask the person for an
[API token](access.md#api-tokens) in `FACT_API_TOKEN` and walk them through making one: Read to read, Read and write to
answer a gate.

Why one split button: two buttons for each chat doubled the actions on every card, and a person mostly works one way.
Why remembered in the browser: the app keeps no setting of a person's, and remembers its other choices there. Why no
machinery for it: it is a prompt the person copies; fact's part is the prompt and the docs.

## What goes where

Every chat (planning, AI edit, a gate's chat) has four parts, and each thing shows in one of them only.

| Part | Shows |
| --- | --- |
| **Header** | The title, the session's state and its cost |
| **Conversation** | Everything that happens: messages, the agent's turns, and the actions a person asked for, with their progress, result and error |
| **Panel** | What the session changed or proposes; there only once it holds something |
| **Composer** | What the person can do now: the message field and the actions |

Nothing sits between the conversation and the composer: no banner, no callout, no hint on how fact works. The agent's
[questions](#questions) are the composer's own, as they are what the person can do now. An error that stops a message
from being sent shows on the composer itself.

Why: the same status used to show in the header, in a banner and in the conversation, and nobody could tell which part
said what.

**Copy is lean.** A line that explains how fact works, says what a button already says, or says that all is well is left
out. What stays: errors, conflicts, why a button is off (its tooltip), and what Discard deletes. A line is added back
only once someone missed it.

### Actions in the conversation

Commit plan, Open PR and an answer show as a row of the conversation the moment they are clicked. The row lists their
steps as they happen, each with its result and a link where there is one. A step still running counts its seconds, and
the steps to come show in grey.

While an action runs, the composer stays in place with its field and buttons off. They come back when it ends or fails.

| Action | Its steps |
| --- | --- |
| **Commit plan** | Saved 4 spec files · Opened PR #12 · Waiting for checks · Merged · Created 3 tasks, each linked |
| **Open PR** | Saved the changes · Opened the PR, which becomes the [PR's card](#once-the-pr-is-open) |
| An answer to a gate | Sent your answer · The run goes on, linked |

A step that fails says why in the row, in plain words, with **Try again**. After a failed commit the chat is Your turn
again, and Commit plan stays off until the planner says the plan is complete once more: Try again is the one way to
commit the same plan. A conflict with the default branch says that the agent resolves it on its next turn.

Why steps: one line saying "Committing" for a minute looks like nothing is happening.

## Planning view

A chat's page is `/projects/<project>/chats/<key>`: a full-page conversation with the plan in a panel that changes live
while the planner works.

Plan or Chat on a task opens the same page. The panel shows once the chat has a plan or an answer to propose, never
before, as in every chat. On a narrow window the switch to it appears with it.

**The header** holds the title (a gate's chat has the title of the run's task) and key, the chat's [state](#the-list),
or how it ended once settled (committed, answered, ended, discarded), its cost and its turns. It has no action. The
title is one line at every width, whole in its tooltip: a long one took the conversation's room.

**The conversation** shows the planner's replies, a note of what it edited, and the person's messages, with the
[files](chat-files.md) either side shows. Answered questions show as the person's message, each question with its
answer.

A chat opens at its end, on the latest message, at every width. While the person is at the end it stays there as the
conversation grows; once they scroll up, nothing moves what they read. Sending a message goes back to the end.

Why: what a person opens a chat for is the last reply, and in a long one it was many screens away.

A message is headed **You** for the person reading, from the moment it is sent, and by the GitHub username of whoever
wrote it for anyone else. Why not the username for everyone: one's own name read as somebody else's, and it changed once
the message was recorded.

**The panel** has two tabs, and a third once the chat changed `.fact/`:

- **Spec**: the commit's subject, then the files the session changed against the default branch, each with its diff.
- **Tasks**: the proposed tasks as cards, with their dependencies, labels and priority. Each is marked new or edited
  (its old title struck through) and has a planned or ready toggle. A card's Details row opens its body and acceptance
  criteria (an edit's changed body as a diff, its added and removed lines counted on the row), with Edit, Ask the agent
  about this and Remove.

  A task the plan [closes](planning-sessions.md#closing-tasks) is a card too, after the others: marked **drop** or
  **done**, with its title and the reason, and no planned or ready toggle. Its Details row opens the task's text, with
  Ask the agent about this and Remove, which keeps the task open.

- **.fact/**: the files of `.fact/` it changed, each with its diff.

The person's edits to a proposed task are stored in the proposal and reach the agent on its next turn.

### The composer

The composer is docked at the bottom of the conversation, with every action in it. Discard, Pause and End chat are
behind `⋯`. Its message field is resized from its top edge. [Files](chat-files.md) can be attached to a message.

Enter sends, and Shift+Enter starts a new line; no hint on the page says so. On a touch screen Enter starts a new line
and only Send sends: a phone's keyboard has no Shift+Enter. The same holds in every field where Enter submits a text of
several lines, such as a drop's reason.

| Action | Does |
| --- | --- |
| **Discard** | Asks to confirm, then drops the session's work |
| **End chat** | [Ends a chat](planning-sessions.md#end-chat) that has nothing to write or send. In `⋯` whenever that is so, and the main button when the agent offers it |
| **Pause** | Ends the run and keeps the draft |
| **Send** | Sends the message |
| **Commit plan** | Writes the plan, once the planner says it is complete. The button names [what it writes](#what-the-commit-button-says) |
| **Reschedule**, **Done**, **Drop**, or a gate's [own button](#an-answer) | [Answers the task](planning-sessions.md#an-answer), once the agent proposes it |

#### What the commit button says

| The plan holds | The button |
| --- | --- |
| Tasks, with or without spec changes | **Commit 3 tasks** |
| Spec changes alone | **Commit spec** |
| Only the chat's own task | **Update task** |
| Any of these and a `.fact/` change | The same with the PR: **Commit 3 tasks + PR** |
| A `.fact/` change alone | **Open PR** |
| Nothing yet | **Commit plan**, off |
| Nothing, and the agent offers to end the chat | **[End chat](planning-sessions.md#end-chat)** |

The tasks counted are those it creates, edits or closes. The spec changes that come with them are on the panel's Spec
tab.

Why: a count that added spec files to tasks (`1 + 3`) said nothing a person could check, and the tasks are what they
look for.

Commit plan is disabled, with a tooltip, until the planner says the plan is complete, and any new message disables it
again. Once it is on, it is the main action instead of Send.

**Commit plan** commits on one click, with no dialog. What it will write is in the panel: the commit's subject and the
spec files on Spec, the tasks to create or edit on Tasks, with [what becomes of the chat's own
task](planning-sessions.md#a-plan), its run and its PRs.

Why no dialog: it covered the plan being committed and repeated what the page already shows, and the button is off until
the planner says the plan is complete.

### Questions

What the agent [asks](planning-sessions.md#what-the-agent-asks) shows on top of the message field, the same in every
chat.

- One question at a time, with its place ("1 of 2") and arrows to the previous and the next when there are several. An
  arrow only looks: it answers nothing and changes no answer.
- The card folds to one line, the question and how many are answered, and unfolds again from it. It starts open.
- Its options are numbered rows, the recommended one marked. A click, or its number while the message field is not
  focused, chooses it and shows the next question without an answer. Once every question has one, or was skipped, they
  are all sent: no button sends them. A question that takes several options has **Next**, or **Send** on the last.
- **Skip** leaves a question open, and the agent is told so. It shows when there are several.
- The message field stays under it, saying "Or answer in your own words…". Send answers the question shown with what the
  field holds. With an empty field, it shows the next question that is neither answered nor skipped, unfolding the card,
  and sends nothing; but with [files attached](chat-files.md#what-a-person-attaches) and no other question left open, it
  answers the question shown with them.
- **Take every recommendation** answers them all in one click, when there are several and each has one.

The main button stays apart: a question is answered to the agent and the chat goes on, while Commit plan, Open PR or an
answer act outside the chat. While a question is open, the main button is off, or absent when there is no answer to
send.

Why: clicking through questions is much faster than typing answers to a numbered list, and an agent that plans well asks
many. Why it folds: on a phone the open card hides half of the reply it asks about.

### A request to act

What the agent needs [allowed](chat-access.md#how-it-asks) shows on top of the message field too, before any question:
what will happen, with **Allow** and **Deny**. **Allow all actions** is a switch in `⋯`. While it is on, the composer's
bar says so, with a click to turn it off.

### An answer

When the chat ends with an answer, the panel shows it as text, as the run will get it, with **Edit**, which turns it
into a field. **Use the agent's version** goes back.

The composer's main button sends it, with the word the [card](ui-inbox.md#needs-you-card) has for it:

| The chat is on | Its main button |
| --- | --- |
| A question | **Answer** |
| An action | **Done** |
| Checks out of fixes | **Try again** |
| A choice | Its two buttons, by the names the workflow gave them; the one the agent recommends is the main one |
| A held task | **Reschedule**, **Done** or **Drop** |

When the person and the agent agree to give up a run, the button is **Stop the run** and the panel holds the reason. A
"yes" in the conversation never sends an answer: only the button does.

On a narrow window the Answer tab has the button too, so the answer is read and sent in one place.

Why one word for the card and the chat: a person who saw Go on, Decline and Send answer side by side could not tell
which of them used the text.

### Dictation

A **Dictate** button beside Attach files turns speech into text in the message field, in every chat. The words show in
the field as the person speaks, after what it already holds, and are edited there before they are sent.

While it listens, **Stop** takes Send's place, and the time counts beside Attach files. Nothing else moves, and the
composer gets no taller. Stop keeps the words and sends nothing.

It uses the browser's own speech recognition, and the button is absent in a browser without it. fact neither receives
nor keeps the audio; the browser may send it to its maker's service.

Why the browser's: it needs no key, no cost and no model to install, and it is expected to get better by itself.

### More of the composer

**The model picker.** Beside `⋯`, a button shows the chat's model with its harness's icon, when the step offers
[choices](harnesses.md#a-person-picks-among-the-choices-a-chat-offers). It opens a menu of them, grouped by harness,
each row with its icon, the default marked and the chosen one ticked.

- On a narrow window it is in `⋯`, and the bar does not show the model. Why: it is rarely changed, and the bar needs the
  room.
- In a new chat every choice is open. Once the chat has started, those of another harness are disabled: "New chat only:
  this one runs on Claude Code".
- A choice the runner lacks a secret for is disabled, naming it.
- A change applies to the next message, a queued one included, and never to the turn that is running.

**Commands.** Typing `/` at the start of the message opens a menu above the field with the chat's
[commands](harnesses.md#commands): the repository's skills, then `/compact`, each with its description and argument
hint.

- Typing filters by name. The arrows move, Enter or Tab puts the command in the field, and Escape closes the menu. Enter
  sends only once the menu is closed.
- The list is the last one the harness reported for that repository, kept per repository and harness. It shows before
  the first message, when no agent is running yet.
- The first chat of a repository on a harness has no menu until its agent has started. `/<name>` still works when typed.

Why the last list and not a fresh one: asking needs an agent running on a runner, which a person opening an empty chat
would wait for. A skill added since appears once the next chat has started.

A command that the agent runs by itself shows as a notice and never as a failed turn: "Context compacted · 182K → 2.7K
tokens".

**Once the run ended**, what shows depends on how:

- A draft keeps the composer. Send resumes it, and **Discard draft** is behind `⋯`, with **End chat** when the draft has
  nothing to write or send.
- After a commit or End chat, the composer stays, its field saying "Ask for a follow-up…", with **New chat** beside it.
  Send starts [a new session from this one](planning-sessions.md#after-a-commit).
- After a discard, a tracker task's page is its chat [not started](#a-chat-on-a-task-or-a-gate) again.

### Opening a chat again

The browser saves the last 20 chats the person opened, on the device. Opening one shows its saved conversation at once,
also after the page was reloaded or the phone closed the app, and reads only the messages since. Signing out deletes
them.

Why: a person goes between three or four chats while their agents work, and each return loaded the whole conversation
again.

### What a person always knows

A person is never left wondering whether the session heard them.

- A chat's first message never gives way to a loader: from Send, or from the button that sent it, the conversation shows
  with that message in it, and stays while the page moves to the chat's own address and reads the rest.
- A sent message shows at once, marked Sending, until the session takes it. A refused one goes back into the composer
  with the reason.
- While a turn runs, Send stays on. The message is queued, marked Queued with **Cancel**, and runs as the next turn. A
  second one replaces it, which the composer says.
- The turn shows at once, as "Thinking…" with the seconds counting, and its calls as they happen. Only a real wait is
  named instead: Waiting for a free runner slot, Preparing the workspace, Restoring the draft. A paused chat says
  "Paused" there with the reason, without counting. How the agent is started is never said.
- The turn is the person's again as soon as the reply ends. Saving the changes goes on in the background and shows
  nowhere unless it fails; only Commit plan and Open PR wait for it, their tooltip saying so.
- A turn that ended without a reply is a red row saying how, with **Open the step**.

**What the planner did** is one folded line above each reply: "Worked 41s · ran 3 commands · ● 1 failed". It opens to
the calls, with the step transcript's own rows, its words between them and the session's routine notices.

- While the turn runs, the line counts up, with the call it waits on under it.
- A failed call only counts in red on the line, which stays folded.
- A warning of the session, such as a rate limit or a retry, shows under the line and is never folded.

Search, the error stepper, usage and a subagent's own transcript stay on the step's panel, one link away
([ui-runs.md](ui-runs.md)).

**Background work** is an agent, a command or a monitor the planner started without waiting for it.

- While the turn runs it is a list of its own, a row each with its real status and running time, opening in place to the
  agent's work so far or to the command.
- With only that left, the turn's heading says what it waits for: "Waiting for 1 agent and 1 command…".
- Once the turn ended, the list joins the fold, except what failed. Work whose end nobody reported says so.

## AI edit

Any chat can change the project's `.fact/` (workflows, prompts, config): the agent opens a PR that a person reviews and
merges on GitHub. **AI edit** is the button that opens a chat for it.

Why: editing a workflow by hand needs the SDK in your head; an agent that has its reference does not.

**Every member can do it**, as every chat. Why not admins alone: whoever is a member can push to the repository, so they
can change `.fact/` there already, and the PR still follows its rules for merging.

It runs on the project's runner, at the project's cost, like any of its runs. As any chat, it needs a version of the
project that fact can run and a connected runner of its pool.

It opens as every chat does, In fact or [with your agent](#in-fact-or-with-your-agent). While fact cannot run it, the
button gives its prompt. Why: fact never computes for a project on compute of its own ([fact never computes for a
project](../adr/2026-12-23-fact-never-computes-for-a-project.md)), and without a version it can run or a runner the
project has none for it.

It is a chat like any other, on the same page. What a `.fact/` change adds to it:

- The panel shows the `.fact/` diff of the session's work branch.
- With nothing else to write, the main action is **Open PR**, disabled with its reason until the change is valid. With a
  plan too, [one click commits both](planning-sessions.md#a-plan-with-a-fact-change).
- Open PR pushes, opens the PR with the agent's title and summary, and ends the run `succeeded`. It holds no task and
  sends no notification: the chat itself waits for the person, In review.

Discard, Pause, the idle stop and resuming a draft work as planning's, and a draft waits in Chats.

**Checking `.fact/` is the agent's work, not the person's.** After a turn that changed `.fact/`, `fact-check` runs at
the factory's version, in the background with the turn's other saving, and joins the turn's folded calls. A failure
starts the agent on a fix by itself, shown as a turn like any other, twice at most. If it still fails, the agent's last
reply says in plain words what is wrong and what it needs from the person. No text names `fact-check` outside the folded
calls.

Why: a person can do nothing with the result of a check, and a new one does not know what it checks.

### Once the PR is open

The conversation ends with the PR's card: its title, its number and repository, its state (open, merged, closed), and
**Review PR**, which opens it on GitHub in a new tab and is the page's main action. Once it is merged or closed the
button is **View PR**, secondary.

The composer stays, its field saying "Ask for a change to this PR…". Send starts a new session on the PR's branch. The
agent reads the PR's review comments whatever the message says.

Why no button to address the review: it would do what Send does.

Once the PR is merged or closed, the composer stays as [after a commit](#more-of-the-composer).

fact opens no tab by itself. Why: opening the PR takes several seconds after the click, and browsers block a tab opened
that late.

There is no Continue button. Why: it looked like the next step, when the next step is to merge the PR, and it did not
say what it did.

**Where it starts.** Settings' header has **AI edit**. Asking for the change in any other chat does the same.

- From the header, its [default message](planning-sessions.md#starting) asks what is out of date, and the agent's reply
  also asks what the person would like to change.
- **Fix** on a refusal sends the error, and updating deprecated uses sends their list.

**A project may have several at once.** AI edit always starts a new chat, on a branch and with a PR of its own; a draft
or one in review is continued from Chats. Two that change the same lines conflict on GitHub, as any two PRs do.

Why: any chat may change `.fact/`, and a limit would make one chat wait for another.

A new project's first `.fact/` is written by the person's own agent, from the prompt of its [onboarding](onboarding.md)
page.

fact never merges that PR, and does not answer its reviews itself. Why: a project's `.fact/` decides what fact runs, so
a person reviews every change to it.

The session's task closes as completed once its PR merges, and as dropped once the PR is closed unmerged or the draft is
discarded.

