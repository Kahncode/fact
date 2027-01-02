# Chat and planning components

The look of the components of chats and planning. Paths are under `web/src/components/`. The other components that show
one thing of fact's are in [product components](components-product.md), the generic ones in [components](components.md).

## ChatRow and ChatList

`chats/`. The list has a heading with New chat (`ai`, primary, `sm`: the list's main action, beside the open chat's own;
on Home a `Menu` asking **Which project?** among those the person may write), then a `Segmented` All / Your turn with
mono counts and History without one, in History a search field, the rows with the newest message first, and a `Kbd`
footer (`j` `k` move, `c` new chat).

A row is a button. From the left: its state's `StatusDot`; the title, semibold while unread; the state's word in its
tone, with what paused the chat under it (`text-xs`, muted); the last message's first two lines, muted. At its right:
its age and a muted `Tag` (`plan`, `AI edit`, `gate` or `improve`), with the project's `Tag` beside it on Home.

| State | Tone |
| --- | --- |
| Answering, Committing the plan, Opening the PR, Saving the draft | `running`, pulsing |
| Your turn | `waiting` |
| Ready to commit, Ready for PR | `passed` |
| In review | `waiting` |
| Draft | `queued` |
| Paused | `paused`: the pause icon, its word muted |
| History: a plan committed, answered, PR merged, Runs started | `passed` |
| History: PR closed, Closed | `queued` |

Hover is a light sunken fill; the opened row is `sage-soft`. On a narrow window the rows are one card: the title whole,
the last message, then one line with the state, what paused it, the tags and the age; no `Kbd` footer. What a chat does
is in [chats](../spec/ui-chats.md).

## Composer

`plan/composer`. The session page's docked composer: what the person can do now. Every chat is the one page: its panel
and its commit follow what it holds, never what it was opened on. Nothing sits between it and the conversation: no
callout, no hint. From the top:

1. A top rule.
2. While the agent needs something [allowed](../spec/chat-access.md#how-it-asks), its request (`plan/request-card`,
   `fx-ask` with `fx-allow-why` and `fx-allow-acts` in the mockup), before any question, on the question's `Surface`:
   the `approve` icon, what will happen in medium weight with its object linked, "1 of 2" in mono 12 when several are
   open, the line under it in muted ink, then at the right **Deny** (tertiary, `sm`) and **Allow** (primary, `sm`,
   `approve`), which reads **Allow in this chat** for an action easy to undo. On a narrow window both are 44 px high.
   Anyone but its person reads "This chat waits for Ada" in the buttons' place. The field stays, and takes a message.
   Else, while the agent asks, its question (`plan/question-card`, its rows `plan/question-options`, `fx-ask` in the
   mockup), the same in every chat: a `Surface` on `card`, the question in medium weight with its place in mono 12 and
   ghost `back` and `forward` when there are several, then a ghost `fold`, then a row per option: its number as a `Kbd`,
   its label in medium weight, "recommended" in `sage-ink`, its line in Small muted. Hover is a light sunken fill; the
   option chosen before, on a question looked back at, is `sage-soft`. A question that takes several options has a
   `Checkbox` in each row, and one without options shows its text alone. The card closes with its buttons (`sm`, at the
   right): **Skip** (tertiary) when there are several questions, off while the field has text or a question that takes
   several options has one checked; **Take every recommendation** (tertiary) when there are several and each has one;
   **Next**, or **Send** on the last (secondary), when several options can be chosen. Folded, it is one line: the
   `question` icon, the question cut with an ellipsis, "1 of 3 answered" in mono 12 when there are several, and
   `unfold`; a press anywhere on it unfolds it. Past 45% of the window's height it scrolls. The field then says "Or
   answer in your own words…", its Send answers the question shown or, with an empty field, shows the next open one
   ([Questions](../spec/ui-chats.md#questions)), and the main button is off, with "The agent asked a question: answer it
   first".
3. The files attached to the message, while there are any (`plan/attached-files`, `fx-attached` in the mockup): a
   wrapping row, 8 px apart, that scrolls past 160 px. Each is on `card` with a border and 4 px padding: a picture as a
   40 px square thumbnail, any other file as its name (`text-xs`, cut with an ellipsis) over its size in muted ink;
   while it uploads, its percentage in mono over a `Meter`; then Remove, a ghost `close` icon button named "Remove" and
   the file. Send is off until every upload ends.
4. A `Textarea` of 2 rows. It grows with its text up to 40% of the window, then scrolls, and a `HeightHandle` resizes it
   up to 45%, so Send stays in view. Enter sends, Shift+Enter starts a new line; on a touch screen (`pointer: coarse`,
   whatever the width) Enter starts a new line and only Send sends. No hint says so. The one rule for every such field
   is `lib/enter-submits`.
5. One bar: `⋯` at its left, whose menu opens above it with **Allow all actions** (`approve`, a `Switch` at its right:
   `plan/allow-all`), Pause (`held`), End chat (`done`, only while the chat holds nothing to write or send and its agent
   does not work) and Discard (`delete`), then the model picker when the chat's step offers choices, then Attach
   (secondary, the `attach` icon alone, "Attach files") and Dictate (the same with `dictate`; absent where the browser
   cannot), then at its right Send (`send`) and Commit plan (`done`), which wrap together and stay at the right. While
   it listens, a pulsing 8 px red dot and the time in mono 12 take Dictate's place, and **Stop** (primary, `stop`; on a
   narrow window its icon alone, "Stop dictating") takes Send's; the row keeps its height (`plan/dictation-buttons`).
   The words are written after what the field held, and the field is read-only until Stop (`plan/use-dictation`).
6. While Allow all actions is on, a line under the bar (`fx-allow-on` in the mockup): `approve`, "Allow all actions is
   on in this chat" in Small muted, and **Turn off** (`link`, `sm`) at its right.
7. Under it, only an error that stopped a message or refused a file (Small, `status-failed`: "video.mov was not
   attached: it is larger than 20 MB", the other files staying), that the message sent replaced the one queued, or why
   dictation stopped ("The microphone was refused: …").

There is one primary on the page: Send, until Commit plan is on, which then takes it and names what it writes (**Commit
3 tasks**, **Commit spec**, **Commit 3 tasks + PR**: [what the commit button
says](../spec/ui-chats.md#what-the-commit-button-says)); with a `.fact/` PR open, the PR card's Review PR, Send then
secondary. While the agent offers **End chat** (`done`) in a chat that holds nothing, it takes Commit plan's place as
the primary, Send secondary, and ends the chat with no dialog. Commit plan reads **Update task** when the plan only
updates the chat's own task. When a chat ends with an answer and no plan, the answer's button takes Commit plan's place,
as below, and Send turns secondary. An action that is off for a reason says why in its tooltip. While an action runs,
the field and every button are off and the model picker is hidden. After a failed commit, Commit plan stays off until
the agent says the plan is complete again: the row's Try again commits the same plan.

On a [narrow window](patterns.md#the-narrow-layout) it is on `paper-raised` at the window's bottom edge
(`plan/composer-bar`). Its field starts at one row, in 16 px so that iOS does not zoom, with no `HeightHandle`. The bar
keeps `⋯`, Attach, Dictate, the commit and Send (its icon alone), each 44 px high and 4 px apart. The model is in `⋯`
alone. The commit with a PR drops its icon; a choice's two buttons have a row of their own under it. An attached file's
Remove is 44 px too. `⋯` opens a sheet with Allow all actions, Pause, Change model (the choices in a sheet of their
own), End chat while the chat may end, and Discard, last and apart. A row that is off says why under it, and a tap on
the commit while it is off opens its tooltip. A viewer reads why everything is off in one line under the bar.

The field says where the session stands: "Message the agent…", then, once the commit is on, "Ask for a change to the
plan…", or "Ask for another change…" when it only opens a PR. From the commit on it is "Ask for a change to this PR…"
when the chat opened one, else "Ask for a follow-up…".

The commit of a `.fact/` change alone is **Open PR** (`pr`), off until `.fact/` passes its checks, and the panel shows
the `.fact/` changes with no Tasks. With a plan too, they are the panel's third tab, `.fact/`. No text names
`fact-check` outside a turn's folded calls.

In a planning chat, `/` at the start of the message opens the **command menu** (`plan/command-menu`): the repository's
commands the harness last reported ([chats](../spec/ui-chats.md), The composer).

- It sits above the field and as wide as it, on the popover's surface and the dropdown layer, a combobox's list whose
  focus stays in the field.
- Its groups are Label-style titles: **Skills of the repository**, then **Session**.
- A row is the popover's row: the name in mono 14 (`/fact-diagnose`), the argument hint in mono 12 muted, the
  description in Small muted, cut with an ellipsis. The active row is `accent`.
- Typing filters by name; the arrows move, Enter or Tab puts the command in the field, Escape closes it
  (`plan/use-command-menu`).

A chat opened on something shows it as its conversation's first row: a held task's reason as an `attention` `Callout`,
what a run asks as a `Surface` headed "The run asks" (Small, medium, muted) with its text as `Markdown`. Until the
agent's first reply the field says "Add anything it should know…".

A chat that ends with an answer has a panel only once the agent proposes one: the answer as `Markdown` under its heading
(**Your answer**, **Your note** for a choice, **Reason** for a stop, **Answer: Reschedule** on a held task), with
**Edit** (secondary, `edit`), which turns it into a `Textarea` with its limit and **Use the agent's version**
(secondary, `ai`). The button that sends it takes Commit plan's place, named as on the
[card](components-product.md#needsyoucard): **Answer**
(`done`, as Send beside it has `send`), **Done**, **Try again**, a choice's two buttons, the recommended one primary, or
**Stop the run** (destructive, `stop`). On a narrow window the Answer tab has it at its bottom edge too. A gate's chat
has no Discard while it only has an answer. Once it has a plan or a `.fact/` change, its panel and its actions are those
of any chat that does, the answer above the tabs when the commit gives it.

A chat on results has a panel only once the agent proposes an ending (`plan/answer-part`, its button
`results-chat/ending-button`): the ending's name as its heading over its text as `Markdown`, with no Edit. The button
that takes it is in Commit plan's place, with the ending's icon and the runs it starts (**Run more: 12 runs**), primary,
Drop's destructive. Once the chat holds a plan or a `.fact/` change, its panel and its commit are those of any chat that
does, and the ending waits. Ship, Try on live runs, Drop, New experiment and New scorer are for whoever can write to the
project, as every chat.

Once a session ended, what takes the composer's place depends on how:

- a draft keeps the composer, with Discard draft behind `⋯`, and End chat while it holds nothing; Send resumes it with
  the message;
- after a commit or End chat, the composer stays, "Ask for a follow-up…", with **New chat** (secondary, `ai`) before
  Send, which starts a new session from this one;
- with the PR of its commit open, the composer with Send alone, secondary, which starts a new session on the PR's
  branch;
- once that PR merged or closed, as after a commit;
- after a discard, the composer stays; a tracker task's and a gate's hold the default message in the field.

No Continue anywhere: it did not say what it did.

What the agent did in fact, or was allowed or denied, is a `NoticeRow` of the conversation at its time
(`plan/request-rows`), its object linked: "Stopped the run of #228 · allowed by Allow all actions", "Start a run of #252
· denied by you".

## ActionRow

`plan/action-row`. An action the person asked for (Commit plan, Open PR, a chat's answer to its gate or its task) as a
row of the conversation, from the click, at the time it started (`plan/use-action-rows`, from `SessionStatus.action` or,
after a reload or once the run ended, the run's `action` output). A `card`-coloured, bordered block, as wide as a
message (72ch), 12 px padding:

- Its heading, semibold, in the commit's words (`lib/chat-commit`): running "Committing the plan" (a pulsing `running`
  dot), failed "The plan was not committed" (`failed`, `status-failed`) with **Try again** (secondary, `sm`, `retry`) at
  its right while the session holds the failure, done "Plan committed" (`done`, `status-passed`). Open PR says "Opening
  the PR", "The PR was not opened", and so does a plan whose PR step alone failed.
- Its steps, one line each: passed with `passed` (a tick, `status-passed`) and what it did ("Opened #12"), linked where
  it has a link, and what it made under it (Commit plan's created tasks, each a `TaskLink` with its title); the running
  one in medium weight with its seconds in mono 12 muted and what it waits on; those to come in muted ink with an empty
  ring; a failed one with `failed` and why, in plain words.

A failure no step recorded (the API refused the click) is a failed row at the conversation's end. Once done, an Open PR
that wrote nothing else has no row: the `PrCard` takes its place. A plan's commit keeps its row, the card after it.

## PrCard

`plan/pr-card`. The PR of a chat's `.fact/` change, ending the conversation once a run opened it: the `pr` icon at 20 px
in the PR's state colour (`pr-open`, `pr-merged`, `pr-closed`), its title (semibold, the agent's), then its repository's
name and number in mono and its state in its colour, and at its right **Review PR** (primary, `external`), which opens
it on GitHub in a new tab and is the page's main action; **View PR** (secondary) once it merged or closed. The same
block as `ActionRow`.

## Live turn

`plan/live-turn`. The agent's turn while it runs, shown at once on Send, before the API answers: the agent's name, then
a pulsing `running` dot, "Thinking…" in medium weight and its seconds in mono 12 muted. Only a real wait is named
instead: "Waiting for a free runner slot", "Preparing the workspace", "Restoring the draft". A chat just started reads
"Getting ready…" in place of "Thinking…" and "Preparing the workspace" until the agent has its request. How the agent is
started is never said. A paused chat reads "Paused" there, with the pause icon and what paused it in `text-xs` muted, no
pulse and no seconds; with no turn, as while a commit runs, that line ends the conversation. Its calls follow under it
as they happen (`Turn work`).

## Chat file

`plan/chat-file`. A picture, a page, a text or another file an agent's reply shows ([files in
chats](../spec/chat-files.md)), where the reply places it, with its caption under it in `text-xs` muted. It is in a
`rounded-md` 1 px border on `paper`, and one press anywhere on it opens it full screen. At its top right, on `card`, are
its own ghost icon buttons (28 px, 36 px on a narrow window): Copy on a text, then Full screen (`fullScreen`).

- **A picture** keeps its own size, at most the column's width.
- **A page** is a still preview of its top, the column's width at 16:10. It takes no pointer, key or focus, so a drag or
  the wheel over it scrolls the conversation.
- **A text** is its first lines in mono 12 on `paper-sunken`, each with its number in muted ink. Its caption is what the
  reply says of it, its name and its number of lines, or its size when it is over 256 KB.
- **Another file** is a bordered row: the `file` icon, its name over its size in Small muted, and Download (ghost,
  `download`). What the reply says of it, when more than its name, is its caption.
- **Full screen** (`plan/file-view`, the one full-screen view, of a reply's code block too) is a
  [Dialog](components.md#dialog) with `size="full"`, on `paper`: a bar on `card` with **Back to chat** (ghost, `back`),
  the caption as its title, then Copy for a text and Download, always in view, then the picture fitted to the window, or
  the page, which can be used. Escape and the browser's or the phone's Back close it; Escape does until the page itself
  has the focus: the browser then gives the page every key.
- **Uploading**, while the reply is written: a dashed box keeping the place at 16:10 on `paper-sunken`, the caption and
  "Uploading…" under it.
- **Not drawn**: a dashed box with an icon, the caption and why in muted ink: "File deleted" (`delete`) once its run's
  files are, "Not shown: larger than 20 MB" (`error`) with the reason.

Any other image of a reply is a link, never loaded.

**In a person's message** (`plan/person-files`) the files they attached follow its text, 8 px apart. A picture and a
text show as in a reply, the name as the caption. An HTML or SVG file is a text, never drawn. Any other file is the
`download` icon and its name in `sage-ink`, then its size in `text-xs` muted (`fx-msgfile` in the mockup), a link that
downloads it, 44 px high on a narrow window. Once the run's files are deleted, each is the "File deleted" box.

## ChatPopup

`chats/chat-popup` (`fx-chatpop` in the mockup). A chat over the page, from 1024 px
([spec](../spec/ui-chats.md#a-chat-over-any-page)). It opens 400 px wide and 600 px high, less when the window is
shorter, 20 px from the right edge under the tab row, on `card` with a border and the popover's shadow. It sits under
dialogs, menus and [ReadyCards](#readycards). It is a dialog that is not modal: the page behind stays in use, and the
focus moves to the message field when it opens and back to the icon when it closes.

- **Its header**: the chat's title in medium weight with the `picker` icon, a button that opens the recent chats (a
  menu, each with its `StatusDot` and state, and its project in medium weight when it is not the page's, then All
  chats); project, state and cost under it in Small muted, the project in `ink` and medium weight over another project's
  page; then New chat (secondary, `sm`, `add`; "New chat in" that page's project there, 176 px at most, cut with an
  ellipsis), Open the chat's page (`fullScreen`) and Close, both ghost icon buttons.
- **Its body** is the narrow layout's chat, with 36 px controls in place of 44.
- **Moved and resized** (`chats/popup-window`): dragged by its header, the title included (a press that moves less than
  4 px is a click), and resized from its edges and corners, a 6 px grip just outside the border that shows only as the
  pointer's cursor. From 360 × 400 px to 960 px wide and the window's height, always 8 px inside the window. The left
  and bottom edges take the keyboard's focus, `sage` then, and move 32 px by the arrow keys, as a
  [PanelHandle](components.md#panelhandle).

**What a chat is about** (`fx-about`), in the popup and in a chat's page alike: a 36 px row over the conversation with
the thing's icon and "About" with its name, a link. Before the first message it has × instead of the link.

## ReadyCards

`chats/ready-cards` (`fx-readies` in the mockup). While fact is in front, a card for each other chat whose turn it is
now ([notifications](../spec/notifications.md#while-fact-is-in-front)). They stack 8 px apart over the page, on the
popover's surface and shadow: under the header at the right, 360 px wide, or across the top on a narrow window. A card
has the `ai` icon, the chat's title in medium weight with its project in Small muted at the right, its state under it in
`ink-muted` with its `StatusDot`, and Close; a long title is cut with an ellipsis. A press opens the chat, a swipe to
either side dismisses it, and it leaves after 4 seconds unless it is touched, hovered or holds the keyboard focus. They
are a polite live region and never take the focus by themselves.

It is the one thing that shows over the content on a narrow window: it is gone in seconds, and asks for nothing.

## ModelPicker

`plan/model-picker`. The composer's model picker, after `⋯`, for a chat whose step offers choices; with none it shows
nothing. A secondary `Button` with the choice's harness mark, its name and the `picker` chevron opens, above it
(`Popover` with `side="top"`), a [menu](components.md#menu) of the choices, 384 px wide, grouped by harness under a
`MenuGroupTitle` (its label, such as Claude Code). Each row (`menuitemradio`) has its mark and name, `default` in Small
muted after the default (the first a runner pool can run), and the chosen one is ticked. A choice that cannot be picked
now is off (muted, disabled), its reason where the mark would be: "No runner pool has Codex", "New chat only: this one
runs on Claude Code". The pick goes with the next message. On a narrow window it is the row **Change model** of the
composer's `⋯` sheet, the chosen model's name at its right, and the menu opens in a sheet of its own, each reason on as
many lines as it needs.

A harness's mark is `HarnessMark` (`components/icons`), by the icon name its harness value gives: Claude's in its own
orange (`mark-claude`, both themes), OpenAI's in the text's colour, the `agent` icon for any other.

## Turn work

`plan/turn-work`. A chat's turn folds all it did in one [Disclosure](components.md#disclosure) line above the reply, its
failed calls counted in semibold `status-failed`.

## BackgroundList

`plan/background-list`. The work a chat's turn started in the background, in a card with a row per task: an 8 px
`StatusDot`, pulsing while it runs; a muted `Tag` (`agent`, `command` or `monitor`); its title; its status word once
ended, and its time in mono 12.

A row opens in place on `paper-sunken`. A failed one is on the `status-failed` tint (10%).

## ProposalCard

`plan/proposal-cards`, `plan/edit-card`, `plan/close-card`. A proposed task in the plan's Tasks: a `compact` card,
indented 1.5rem per level under its parent.

- Its top row is a small `StatusChip` (new `passed`, edited `waiting`, created `passed`), the task's key as a link when
  it has one, and the planned/ready `Segmented` at the right.
- The title sits under that row, at the card's full width (an edit's old title struck through in `status-failed`, its
  new one in `status-passed`, the colours of its body's diff). Beside the key, a narrow panel broke a long title into
  many short lines.
- Its labels, priority and dependencies are muted `Tag`s.
- Its foot is a full-width **Details** row under a rule, muted, with a chevron that turns, never a button's frame: it
  opens and closes, it does not act. It opens the body and criteria, with Edit and Ask the agent about this (secondary,
  small), and Remove behind `⋯`.
- An edit that changes the body counts the lines added and removed at the row's right (`+2 −1`, mono 12). Opened, the
  body's source shows whole, its added lines on a `status-passed` tint, its removed ones struck through on a
  `status-failed` tint.
- A task to close comes after the others: its chip is `drop` (`queued`, `dropped` once committed) or `done` (`passed`),
  then its key, its title and the reason in muted ink. It has no toggle, and its Details open the task's own text, with
  Ask the agent about this and Remove behind `⋯`, never Edit.
