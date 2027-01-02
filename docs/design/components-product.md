# Product components

The look of the components that show one thing of fact's. Paths are under `web/src/components/`. What each screen does
is in the spec, starting at [ui.md](../spec/ui.md); the generic parts these are built from are in
[components](components.md).

Every action named here is a `Button` with its icon and, when it changes the project, `writes`.

## Navigation and banners

### ProjectTabs and HandCircle

`shell/project-tabs`, `hand-drawn`. The active tab is circled by hand, the one place the pencil touches navigation, and
its icon is `sage-ink`. Settings sits apart, on the right.

The Chats tab, after Inbox, carries the `ai` icon, as does Chats in Home's own three tabs (Overview, Inbox, Chats). The
Your turn count is a [CountBadge](components.md#countbadge) beside its label, as is the Inbox tabs' count of tasks that
need you, on every tab that counts what waits on the person. Why one badge: both numbers say how many things wait on
you, and two styles read as two meanings.

A project's tabs and Home's are one list each, `PROJECT_TABS` and `HOME_TABS` (`shell/tabs.ts`), which the tab rows from
`lg` and the narrow layout's bottom bar and More below it read alike.

Home has no tabs before there is a project of your own.

What a viewer gets comes from `useAllowed()` (`web/src/lib/access.ts`). Settings shows only to an admin. The other tabs
are every reader's, their actions disabled without write access. An anonymous visitor gets no project switcher, no inbox
or chats icon, and no count on a tab. The roles are in [access](../spec/access.md).

### User menu

`shell/user-menu`. An action [menu](components.md#menu): who is signed in; a group of one's own: **API tokens** (icon
`apiTokens`) for every signed-in person, then **Admin** (icon `admin`) for a factory admin only; a Theme group (Light,
Dark, System, the current one ticked); Install fact; Notify this device; Keyboard shortcuts; Sign out. Below `lg` it
opens in a [Sheet](components.md#sheet), without Keyboard shortcuts and with fact's version (`VersionLabel`) at its
foot, in place of the version line that floats in the page's bottom-right corner from `lg`.

**Install fact** (`shell/install-app`, icon `install`) is a plain row that opens the browser's install prompt. On an
iPhone or iPad outside the installed app it does nothing when pressed, and a muted line under it says how to add fact to
the Home Screen. It is absent in the installed app and where the browser offers no install.

**Notify this device** (`shell/notify-device`, icon `notify`) is a row with a [Switch](components.md#switch)'s track at
its right, and pressing the row turns it. Where the browser cannot notify, the row has no track, and a muted line under
it says why: blocked in the browser's settings, an iPhone or iPad outside an app on the Home Screen (with how to add
fact there), or a browser without push. A refusal shows on the same line. It is absent for a visitor.

### Page banners

`home/banners`, `shell/halt-banner`, `shell/upgrade-banner`, `shell/new-version-banner`. A page-level banner is a
`Callout` with `banner`: full width, no radius.

**Every banner is one line, at every width.** Its text is cut with an ellipsis where it does not fit, its action stays
whole at the right, and pressing the text shows all of it in place (`aria-expanded`), pressing it again cuts it back. A
text that fits is not a button. Write the text with what matters first, as a phone shows about 20 characters beside an
action. Why: a banner is on every page, so it must take no more room than a line until somebody asks for more.

| Banner | Tone | Action |
| --- | --- | --- |
| `ProblemBanner`, for whoever may write the project: its most severe problem, a paused project included; "+2 more" (ghost, small, icon `picker`, "+2" on a phone) at the far right opens the others under it, a line each with its own icon and action, a rule between them | By severity, the most severe one's for the whole banner: error `error`, warning `attention`, info `neutral` | The problem's own (Connect a runner, Open Runners, Resume, Lift for today), for an admin only, and Fix for whoever may write. On a phone, a second action shows only with the whole line. A refused Resume or Lift for today says why beside its button, in an [`ActionError`](components.md#actionerror) that wraps in a narrow column |
| `HaltBanner`: the factory is halted; who, since when, why | `error`, icon `held` | **Release** (secondary, small, `start`) for a factory admin, its reason form opening under it |
| `UpgradeBanner`, under the halt's: "fact is upgrading to a new version. Work resumes by itself once it is in place.", while a breaking upgrade holds the factory | `attention`, icon `sync` | None: nobody needs to act |
| `NewVersionBanner`: "A new version of fact is available. Reload to use it.", once the API's commit differs from the first one the page load saw (built UI only) | `neutral` | **Reload** (secondary, small, icon `sync`), which reloads the page; never automatic |
| Public view: "Public view, read only. Sign in to interact." | `neutral` | Sign in |
| A signed-in viewer: "Read only. You can view this project. Your access comes from GitHub: write access to the repository lets you act here." | `neutral`, icon `user` | None |

## What needs a person

### NeedsYouCard

`needs-you/`. One card for what a task or run needs from a person, the same wherever it shows. Its frame is the
`Callout`'s `attention` tone, with the icon of its need or notification type.

Its line opens with the need in words, "Needs human action." or "Needs instruction.", or with "Needs you." for anything
else. What was sent about it (an error) is inside the card.

Its buttons are always on a line of their own, at its left, and the action it asks for leads. The Inbox shows their keys
on them (`a`, `x`).

The leading action and Chat stay in view, and the others (Stop, Drop, Open the step) are behind `⋯`, last. A card
without Chat keeps its two buttons in view, but in the [narrow layout](patterns.md#the-narrow-layout). A choice keeps
both its buttons, since either is an answer.

A card never links to its run: the opened item's links, the task's page and the run's page already do. Open the step
stays, as it opens the very step that failed.

| Card | Buttons |
| --- | --- |
| An action gate | **Done** (primary, `done`), **Stop** (destructive, `stop`), **Chat** (secondary, `ai`) |
| A question gate | **Answer** (primary, `send`, off until the answer has text), **Stop**, **Chat**; with options, their rows above the field |
| Checks out of fixes | **Try again** (primary, `retry`), **Stop**, **Chat** |
| A gate that is a choice | **Approve** (primary, `approve`), **Decline** (secondary, `decline`), or the names its workflow gave them, **Chat** |
| An approved PR waiting for a deployment approval | **Approve `<environment>`** (primary, `external`), one per Actions run, or **Review deployments** when the run's jobs are not read |
| A task held with no run | **Done** (primary, `done`), **Chat** (secondary, `ai`) |
| A task held by a run's end | **Reschedule** (primary, `retry`), **Open the step** (secondary, when there is one), **Chat** (secondary, `ai`) |
| A red default branch | **Fix**, an `AgentSplitButton` (destructive) |
| A refused project version | **Fix**, an `AgentSplitButton` (destructive); **Open** the file (secondary, `external`) |

Chat and Plan are `AgentSplitButton`s ([AgentPrompt](#agentprompt)); **Open chat**, in Chat's place once a held task's
chat started, is a plain `Button`.

A question's options are the chats' own rows (`plan/question-options`, `fx-ask` in the mockup) in their `Surface`,
between the question and its field. One click, or the option's number, answers with it and with what the field holds.
The field then says "Or answer in your own words…". An option that would take the answer past its limit is off, and a
help line under the rows says to shorten the answer.

Stop opens the run's Stop form inside the card. The question of a run that failed has no Stop, as no run is left to
stop. Chat, last on every gate's card, starts the gate's chat with the click and opens it in Chats, or gives its prompt.

When each card shows and what its buttons do is in [the inbox](../spec/ui-inbox.md) and [asking a
person](../spec/asking-a-person.md).

### FiledCard

`inbox/filed-card`. A filed idea's card: the same layout in a `Callout` `success`, opening with "Idea.", with **Plan**
(secondary, `ai`) and **Drop** (`drop`). The tone differs because it is news and no request. Any other news item's
message is in a `neutral` `Callout`.

### NoticeMessage

`inbox/notice-message`. What a workflow tells (`step_notice`), in a `neutral` `Callout`: its body as `Markdown` and,
when it offers a chat, an `AgentSplitButton` (secondary, `sm`) under it, named as the workflow named it. It stays on a
read item.

Its tile shows the icon the workflow named, else its severity's: `info`, `error` for a warning, `failed` for an error,
as the Inbox's filters. The tint is always the severity's: muted, waiting or failed.

## Tasks and runs

### TaskLink and PullRequestLink

`links`. A task always links to fact's page, with a small tracker badge that opens it in the tracker. A PR is a small
state-coloured icon (`pr-open`, `pr-merged`, `pr-closed`) and its number.

### Long lists of tasks

`tasks/more-keys` and `foldKeys` (`web/src/lib/task-waits.ts`). A task can wait on dozens of others, and what names them
stays small:

- **On a line** (a Tasks row's detail, a queue place, a proposed task's card): the first three, then "+9 more", whose
  tooltip lists the rest, each with its status dot where the line shows one. In a table they stay on one line, so the
  row's height never depends on them.
- **In the task page's sidebar**: the first five, one per line, then **Show all 14**, which opens the list in place, and
  **Show fewer**.

One task alone is never folded: "+1 more" would be as wide as its key.

### StepTasks

`run/step-tasks`. The tasks a step wrote, the **Tasks** tab of its output (icon `tasks`), after Files edited: a group
each for Created, Edited and Closed (a Label-style title over a card of rows).

A row is the task's title linking to its page, its short key (mono, muted) and the tracker badge, or a `TaskLink` when
the mirror has no title.

### Run graph

`run/graph-*`. Nodes and edges on `paper-raised` with soft `graph-dot` dots. It follows the theme and takes no
hand-drawn touch.

- **Every box looks by the same rules** (`run/node-look`), on the main path or a chip, in a run or on Insights:

  | Look | Means |
  | --- | --- |
  | 2 px solid border in its status's colour | The step began; on Insights `border`, with no status |
  | 2 px dashed `status-queued` border, muted text | Not taken: not started, skipped, not needed, or on Insights an alternative step no run took |
  | `sage-soft` fill and a `sage` ring | Selected |

  A box is filled only while selected (or hovered, `accent`), so a fill never says what happened.
- A stage a limit stopped says so under its status, on two lines at most, whole in its title: that its session was
  resumed, or why it ended. That node grows down for it.
- A step whose checkpoint, or another step folded into it, warned has a small `error` icon in `status-waiting` by its
  name, the warning in its title.
- Hovering or focusing a node or a chip shows what the step does in the one [Tooltip](components.md#tooltip). A box that
  opens nothing still takes focus for it, with the focus ring; without a description it has no tooltip and takes no
  focus.
- The step's and the stage's panel say it under their title, in muted 14 px. The narrow layout's step page says it
  first.
- **A box or a chip is a step, an arrow is a move.** Nothing that is not a step looks like one.
- The main path is the line through the rows, solid before the run gets there: `graph-taken` as far as the run went,
  `graph-untaken` after.
- An alternative step is a **chip** under the stage it leaves from: 28 px high, 44 px with its "↺ back to Implement"
  line. It has no status word; once taken its name is `ink`, with its count, "×2". Asking a person is a chip under the
  stage that asked, only once one asked.
- A chip is entered at its left and left at its right. The line into it is an arrow once the run took it, and dashed
  `graph-untaken` with no head until then.
- A move off the main path that the run made is an arrow, `graph-taken`: one for each place it leaves from, however
  often it happened. A move the run did not make has none. A step that goes back to the stage it hangs under has its
  arrow up to that stage's right side.
- Every line is 2 px, 3.2 px when brought out.
- A check that failed sends its arrow from its bottom middle, under the row, with "Failed ×2" beside it in 12 px medium
  `ink`. A step's way back goes over the row.
- Hovering or focusing a node, a chip or a "Failed" label brings out its direct links: they thicken, and all but them
  and their two ends fades to 30%, with no ring. A chip not taken fades too, unless it is the one pointed at. A selected
  node's links stay thick, and nothing fades. Its tooltip waits a second, so it covers no link at first.
- On Insights a chip and a "Failed" label carry their share in place of the count, and no line or chip is green at rest:
  green is a run's route there, and what is pointed at here. A failed check's arrow always shows, `graph-untaken`; a
  chip's shows only on hover, focus or selection.
- No edge crosses a node, and two arrows never share a line.
- Every graph canvas, the stage graph's included, uses the same dots.
- The zoom and follow controls float over the canvas, so they take a border and a shadow.

### StepsList and UsageList

`run/steps-list`, `run/usage-list`. The run's steps and usage tables in the [narrow
layout](patterns.md#the-narrow-layout), as lists of rows at least 52 px high.

- A step's row is its executor's icon, its name, then on a muted 12 px line its state with a `StatusDot`, its time and
  cost in mono, its attempt after the first and `1 of 3 failed` in `status-failed`. The whole row opens the step.
- A usage item is the step's name, its harness and model, turns and peak context, with its cost over its time at the
  right. It opens on its token counts. The total is the last item.

### StepPage

`run/step-page`. A step full screen in the narrow layout. Its first row is its state, time and cost, a button that opens
its details under it, and at the right `Attempt 1 of 2`, which opens the attempts in a [Sheet](components.md#sheet).
Under it, one row holds the tabs' button (`Transcript ▾`, 44 px, opening a Sheet with every tab that has something),
then Search and Download, or `⋯` when there are several downloads.

### InstructionCard

`run/instruction-card`. One instruction a person gave a run: a `card` with a border, 6 px, `px-3 py-2`. First a muted 12
px line: the author in `ink` (medium), the time, and what the place adds, such as a step's source and delivery. Then the
text as written.

The text wraps only at its own line breaks, and a longer line scrolls sideways inside the card (`whitespace-pre`,
`overflow-x-auto`). Never `break-all` or `wrap-anywhere`, so paths, logs and stack traces read as written.

Its border is dashed while queued, in the run page's main column: one card each, full width, no `reading` cap. It is
solid in a step's Instructions tab.

## Step output

### Log and transcript

`output/log-view`, `output/transcript-*`. Both are mono 12 px, with the ANSI tokens. A log sits on the sunken paper at
60%, a transcript on `card`. Each numbers its rows in a gutter.

- The log's gutter is 56 px, at 12 px.
- A transcript pane's gutter is 28 px, mono 11, muted, right-aligned. Each pane numbers its own rows from 1, with no
  number for what a subagent returned or for the step's end.

A subagent's pane sits beside its parent's when the step panel is at least 56rem wide. Below that it takes the parent's
place.

**Errors are never hidden.**

- A failed call's line is on the `status-failed` tint (12%) in `status-failed`: `Bash: uv run pytest · failed`.
- A folded line adds `· ● N failed`, semibold, in `status-failed`.
- A subagent's line adds `● N errors`.
- A failed step ends its transcript with a `Step failed · <outcome>` row, as an error notice.

### VirtualList

`output/virtual-list`. The scrolling rows of a log or a transcript pane. It follows while the view is at the bottom.
Scrolling up or a jump (a search match, an error, a file's call) stops it, and reaching the bottom follows again. There
is no Follow toggle.

While it does not follow and there is more below, a `default` `Button` floats centred 12 px above the list's bottom: 28
px high, 6 px radius, 12 px text, the `latest` icon, `shadow-popover`. It reads `N new` (the rows arrived since
following stopped), or `Latest` once the step ended or before any arrived. A click goes to the last row and follows
again.

### SearchBox

`output/search-box`. The one search of a step's output, in the output's bar: a small `Input` with the search icon, then
the position in mono 12 muted (`2 of 7`, `No match`). Enter and Shift+Enter go to the next and previous match, wrapping.

In the [narrow layout](patterns.md#the-narrow-layout) it is an icon button in the step's bar, and opens as a row of its
own with 44 px Previous and Next buttons.

A match is marked on `status-waiting` at 40%. The transcript also opens the folded line or subagent holding the current
match, and rings it in `status-waiting`.

### ErrorStepper

`output/error-stepper`. `N errors ‹ ›` in the transcript's bar, only when it holds errors: failed tool calls, `error`
notices, the step's own failure, its subagents' included.

It is 28 px high with a 6 px radius, a `status-failed`/40 border and 12 px semibold `status-failed` text, the arrows
after a `status-failed`/30 rule.

‹ and › move to the previous and next error, wrapping. A move opens the subagent and the folded line, opens the call,
brings it to the middle, rings it in `status-failed` on its 10% tint for 2.5 s, and stops following.

In the narrow layout it is docked at the bottom of the window, under the thumb: a full-width bar on `card` under a rule,
its two buttons 44 px.

### NoticeRow

`output/notice-row`. Something that happened to an agent session rather than in its conversation: a compaction, a rate
limit, a retry, a background task. It is the one notice row, in the transcript (in its agent's pane) in planning's live
turn, and in a chat's conversation for [what its agent did in fact](#composer).

It is one mono 12 px line with its glyph:

| Notice | Look |
| --- | --- |
| Information | `paper-sunken`, muted |
| Warning | `status-waiting` tint (15%), in `ink` |
| Error | `status-failed` tint (10%), in `status-failed` |
| `unknown`: a native line the harness does not translate | No fill, dashed border, naming its native type |

A command the agent ran by itself (`/compact`), or one a chat does not offer, is a notice row in the conversation,
without its glyph (`glyph={null}`): `Context compacted · 182K → 2.7K tokens`.

### DiffBlock

`plan/file-changes`. A file's diff in a `Surface` with no padding. A sunken header row holds the path in mono and a
muted `Tag` (`+14 −2`). The lines follow in mono 12/18, without git's headers.

- An added line is on `status-passed` at 14%.
- A removed line is struck through, muted, on `status-failed` at 12%.
- A hunk header is muted.
- With `code`, for a step's changes, its lines keep their breaks and scroll sideways in the narrow layout; a spec's diff
  wraps, since it is prose.

A transcript's opened edit call shows its diff in it too, whole, on `paper-sunken` under the call's label, which ends in
`+N −M` (`status-passed`, `status-failed`). A `⋯` hunk row parts two replacements of one call.

## Chats and planning

### ChatRow and ChatList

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

### Composer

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
(secondary, `ai`). The button that sends it takes Commit plan's place, named as on the [card](#needsyoucard): **Answer**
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

### ActionRow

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

### PrCard

`plan/pr-card`. The PR of a chat's `.fact/` change, ending the conversation once a run opened it: the `pr` icon at 20 px
in the PR's state colour (`pr-open`, `pr-merged`, `pr-closed`), its title (semibold, the agent's), then its repository's
name and number in mono and its state in its colour, and at its right **Review PR** (primary, `external`), which opens
it on GitHub in a new tab and is the page's main action; **View PR** (secondary) once it merged or closed. The same
block as `ActionRow`.

### Live turn

`plan/live-turn`. The agent's turn while it runs, shown at once on Send, before the API answers: the agent's name, then
a pulsing `running` dot, "Thinking…" in medium weight and its seconds in mono 12 muted. Only a real wait is named
instead: "Waiting for a free runner slot", "Preparing the workspace", "Restoring the draft". A chat just started reads
"Getting ready…" in place of "Thinking…" and "Preparing the workspace" until the agent has its request. How the agent is
started is never said. A paused chat reads "Paused" there, with the pause icon and what paused it in `text-xs` muted, no
pulse and no seconds; with no turn, as while a commit runs, that line ends the conversation. Its calls follow under it
as they happen (`Turn work`).

### Chat file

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

### ChatPopup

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

### ReadyCards

`chats/ready-cards` (`fx-readies` in the mockup). While fact is in front, a card for each other chat whose turn it is
now ([notifications](../spec/notifications.md#while-fact-is-in-front)). They stack 8 px apart over the page, on the
popover's surface and shadow: under the header at the right, 360 px wide, or across the top on a narrow window. A card
has the `ai` icon, the chat's title in medium weight with its project in Small muted at the right, its state under it in
`ink-muted` with its `StatusDot`, and Close; a long title is cut with an ellipsis. A press opens the chat, a swipe to
either side dismisses it, and it leaves after 4 seconds unless it is touched, hovered or holds the keyboard focus. They
are a polite live region and never take the focus by themselves.

It is the one thing that shows over the content on a narrow window: it is gone in seconds, and asks for nothing.

### ModelPicker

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

### Turn work

`plan/turn-work`. A chat's turn folds all it did in one [Disclosure](components.md#disclosure) line above the reply, its
failed calls counted in semibold `status-failed`.

### BackgroundList

`plan/background-list`. The work a chat's turn started in the background, in a card with a row per task: an 8 px
`StatusDot`, pulsing while it runs; a muted `Tag` (`agent`, `command` or `monitor`); its title; its status word once
ended, and its time in mono 12.

A row opens in place on `paper-sunken`. A failed one is on the `status-failed` tint (10%).

### ProposalCard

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

## Settings and Admin

### SetupChecklist

`repository-setup/setup-checklist`. One repository's setup checks, advice only, in its row of Settings' Repositories. A
row per check that did not pass holds its title (with a small `StatusChip` Unknown `queued` when fact could not read it;
never failed), its message and the GitHub page to change it on. The passed checks are one muted line of names.

The only action a row carries is fact's own **Sync labels** (secondary, small), on the labels row.

### RepositoriesSection

`settings/repositories-section`. Settings' **Repositories**: a card with one row per repository, its name in mono over
its facts (small, muted), a small `StatusChip` (To confirm or `3 suggestions` `waiting`, unknown `queued`, All set
`passed`) and a chevron. What it opens to sits under a rule at the left. A row that needs something starts open.

A repository to confirm says whom it waits for, with **Confirm** (secondary, small, `confirm`). For a viewer who is not
an admin of that repository on GitHub, Confirm is disabled, with the API's reason both under the words and in its
tooltip.

### PoolCard

`runners/pool-card`, `runners/runner-rows`, `runners/runners-section`. Settings' **Runners** is a `Section` with one
card per pool, the highest priority first. With several pools, a line says which one a run goes to.

A card holds:

- its name, a mono subsection, then its priority and its cap when set (small, muted: `Priority 10 · 3 runs at most`);
- its status line in small `StatusChip`s: slots free, or No runner connected `failed`; a pause `waiting`, with who set
  it;
- **Pause** (secondary, `held`, opening an inline reason whose own Pause is destructive) or **Resume** (secondary,
  `start`), small; **Connect a runner** (primary, small, `add`). A refused Resume says why in an
  [`ActionError`](components.md#actionerror) on a row of its own under them;
- a row per runner, or the `factory` sketch's empty state with Connect a runner when there is none at all.

A runner's row has its machine id over its free slots (small, muted: `1 of 2 slots free`) and the runs it holds as
links, a small `waiting` chip for a harness that cannot sign in (`Codex: missing`), its state chip (Connected, On hold,
Failed to load…), **Remove** (`ghost`, `icon-sm`, `delete`, named "Remove <machine id>", with a `Tooltip`) and a
chevron. The chevron opens its name, Runs as (Docker or Local), its sign-ins, version and last seen, under a rule at the
left. Why a runner is on hold, failed to load or stopped is a `Callout` under its row, `attention` or `error`, the
reason whole: a chip holds a few words. A token still waiting has its own row, with **Cancel** (`ghost`, `icon-sm`,
`close`, the same way).

### OnboardingSteps

`onboarding/onboarding-steps`. A new project's setup page, at the narrow page width: its steps in order, each a row with
a `StatusDot` (done `passed`, open `running`, to come `queued`) and its title, the open one unfolded under it. What each
step shows is in [onboarding](../spec/onboarding.md#what-the-page-shows).

- The config step unfolds to the `AgentPrompt`, then a pulsing `running` dot with "Waiting for `.fact/` on `<branch>`",
  with **Check again** (secondary, small, `sync`) where the factory has no webhooks or fact could not read the home.
  What is wrong with the last config pushed is an `error` `Callout` above the prompt, which then holds it. A home fact
  could not read is an `error` `Callout` too, and the prompt stays the setup's.
- The runner step unfolds to the `ConnectRunner` card.
- **Abandon** (secondary, `delete`, with its `ConfirmDialog`) sits under the steps until the project is live.

### AgentPrompt

`agent-prompt/`. A prompt for the person's own coding agent: one line saying where to paste it ("Paste this into your
coding agent, in your checkout of `<repository>`."), then the prompt in a sunken `CopyBox` of at most 12 lines,
scrolling past them, with **Copy prompt** (primary, small). It is the onboarding page's config step, and the dialog an
`AgentSplitButton`'s With your agent opens.

`agent-split-button`. Every button that starts a chat ([in fact or with your
agent](../spec/ui-chats.md#in-fact-or-with-your-agent)): a `Button` of the caller's variant whose main part does the
remembered choice and whose `picker` arrow, joined to it, opens an action menu of two rows, **In fact** (`ai`) and
**With your agent** (`yourAgent`), each with a one-line description, the choice ticked. While fact cannot run the chat
it is one plain `Button` with the `yourAgent` icon and the caller's label, no arrow, in a sheet of actions too. The main
part's label is always the caller's, and its icon alone (`ai` or `yourAgent`) tells the choice; where it does not fit it
is cut, never the arrow. The narrow layout opens the menu as a `Sheet`; inside a sheet of actions the button is a row
per choice, the second **Copy prompt**, as both show at once. The dialog is titled with the caller's label, opens with
an attention `Callout` saying why when fact cannot run the chat, and ends with "fact runs nothing for this chat and
records nothing of it.".

### ConnectRunner

`runners/connect-runner`. One card, the same in Settings (with its `CloseButton`) and at onboarding's last step
(without). It has numbered steps, each a mono number in a bordered square and a subsection title. On a hosted factory
the first decides the others:

1. Where will it run?: `RadioCards`.
2. What the machine needs: on a computer, `ContentTabs` for Windows, macOS and Linux; on a server, the account's `Field`
   and the block of `sudo` commands. No such step for a machine that already runs a runner.
3. The command, with the runner's name.
4. The wait: a spinner line, with a **Troubleshooting** disclosure under it, which turns into a `success` `Callout` once
   the runner connects.

On a local factory only the last two are there, as steps 1 and 2.

Each command is in a sunken `CopyBox`, under the line saying where and as whom to run it. What each step asks is in
[Connect a runner](../spec/ui-settings.md#connect-a-runner).

### DangerSection

`settings/danger-section`. A Danger zone's frame, for a project's Settings and for Admin: a red heading over one card
with a red border, holding rows a light red line parts. A row (`settings/danger-row`) has its words at the left and one
outlined red button at the right, under them on a phone.

### AdminInvite

`admin/admin-invite`. Admin's **Invite beta-tester** (icon `mail`), in its sidebar when the factory can invite
(`can_invite`): a `Section` holding a form, not a dialog. An Email field with the hint that it is the primary email of
their GitHub account, then **Send invitation** (icon `mail`). A success empties the field, ready for another, and a
success `Callout` names who was invited; a failure is an [`ActionError`](components.md#actionerror) with the API's
reason.

### AdminDangerZone

`admin/admin-danger-zone`. A `DangerSection` of two rows.

- **Halt the factory**, with **Halt factory** (`held`). While halted the row says who halted it, since when and why,
  with **Release factory** (`start`).
- **Stop all open runs** (`stop`), its answer a `success` `Callout` naming how many runs were asked.

Each button gives way to its reason form, under its row, as Stop run's: a required reason with its limit, the action and
a secondary Cancel. There is no `ConfirmDialog`, as nothing is deleted.

## Improve

`improve/`. What the views show is in [benchmarks](../spec/benchmarks.md) and [experiments](../spec/experiments.md).

### ImproveNav

The tab's `SideNav`: Benchmarks, Comparisons, Experiments and Scorers with their counts. On a task's, a comparison's, an
experiment's or a scorer's page, its view's item holds it as the current sub-item.

Each view is one `DataTable` with its own [empty state](patterns.md#empty), at the `page` size: `boat` for benchmarks,
`cups` for comparisons, `seedling` for experiments, `folder` for scorers, `clock` for a benchmark task that never ran,
and `signpost` for a scorer that is not there.

An experiment not analysed yet is `coffee` at the `section` size, as its page shows its numbers and arms too.

A comparison without a run is `clock`, and one stopped or ended early with no report `coffee`, both at the `section`
size. A finished one with no report has no Report section.

### Comparison

A comparison's `StatusChip` (`ComparisonChip`): Waiting `queued`, Running `running`, Finished `passed`, Stopped and
Ended early `failed`. Its setups are muted tags, the reference first. One that compares pools alone is called Runner
pools; an experiment's name is in mono.

Its page is a `DetailHeader`, then the Result, Report, By task and Runs sections. Result has a row per setup, the
reference first, with the runs that succeeded in bold before every other figure. By task is one table with a heading per
benchmark task (`DataTable`'s `groupHeading`), which stays when the task was left out, with why.

**Stop comparison** is `destructive` on the page and a small `secondary` in the list. It always asks first, with the
stop icon on the dialog's button.

A benchmark task a comparison uses says "In a comparison" with the `compare` icon: a muted 12 px link under its state in
the list, a neutral callout under its page's header.

### Change

A change since the version before, of a variant against the default, or of a comparison's setup against its reference:
mono 12 px, with a true minus. For cost and time, lower is better: `status-passed` when lower, `status-failed` when
higher. For the runs that succeeded, the colours swap. A score's change is muted, because only its scorer knows which
way is better, and so is a change of 0%. A score's change in a comparison is a difference ("−0.14"), as a score may be
zero.

A variant's or a setup's change shows only once the runs tell the arms apart. Until then it reads "too few runs" or "no
clear change", muted. In a comparison's By task table only "too few runs" does.

### RunDots

A version's runs, one status dot each, linking to its run and named in its `aria-label`.

### Sparkline

A row's line for one measure, under its latest value: 96 × 24 px, one `sage-ink` 1.5 px stroke, no axis, its values in
its `aria-label`.

### MeasureChart

One measure of a benchmark task over its history, on a `Surface`: its name, its newest value with its `Change`, then the
chart. The runs that succeeded, cost, machine time and each score get the same card, in a grid of two, so none reads as
the main one.

The chart is a `sage-ink` median line with dots over a `sage/40` band from the lowest to the highest run, as Insights'
spread charts draw theirs. A dashed `line` mark with a number above shows where something changed, and the History table
under the charts has the same numbers. Each version has the `ChartTooltip`. A narrow window has no marks and no tooltip.

### ScoreChart

One of a scorer's scores on its page, week by week: `MeasureChart`'s card and plot (`SpreadPlot`) at the page's width,
with the newest week's median above and no `Change`. A score is never coloured, here or in the scored runs, because only
its scorer knows which way is better. With no live run scored in 90 days it is `clock` at the `small` size.

### Scorer page

The scorer's name as written, in mono, over Score past runs, the page's primary button. Under it: what uses the scorer,
its Needs you card while it is held, the score picker when it writes several, the `ScoreChart`, then the scored runs
with a `Segmented` for Latest, Lowest and Highest. Why shows only when a run has a note, whole. A score's name reads as
words (`scoreLabel`).

In the Scorers list a held scorer has the Needs you `StatusChip` beside its name, or under it on a narrow window.

### TaskPicker

`tasks/task-picker`. The one field that takes a task: Add task, Run on a task, New comparison's search. A number, words
of a title or a whole key lists up to 8 tasks under it, on the menu's surface, each with its number, title and state.
The arrows, Enter or a click pick one. A whole key typed or pasted stands as it is. Add task's suggests only the tasks
that can be added to the benchmarks (`benchmarkable`), and so does New comparison's, which acts on the pick (`onPick`)
instead of keeping its key.

### ChoiceButton

A `Button` opening a `Menu` of choices, `secondary` unless it is its page's primary button: Score past runs' ranges, or
a scorer's score (`current`), where the button names the current choice and the menu marks it. A viewer may pick what is
shown, as that writes nothing. Ship, an `AgentSplitButton`, asks its variant in the same way (`agent-prompt/pick-first`)
when there are several.

### Recommendation

A report's `StatusChip` (Continue `running`, Ship `passed`, Drop `failed`) with its confidence.
