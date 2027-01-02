# Product components

The look of the components that show one thing of fact's. Paths are under `web/src/components/`. What each screen does
is in the spec, starting at [ui.md](../spec/ui.md); the generic parts these are built from are in
[components](components.md), and the components of chats and planning in [theirs](components-chats.md).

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
| `ProblemBanner`, for whoever may write the project: its most severe problem, a paused project included | By severity, the most severe one's for the whole banner: error `error`, warning `attention`, info `neutral` | The problem's own (Connect a runner, Open Runners, Resume, Lift for today), for an admin only, and Fix for whoever may write. |
| `HaltBanner`: the factory is halted; who, since when, why | `error`, icon `held` | **Release** (secondary, small, `start`) for a factory admin, its reason form opening under it |
| `UpgradeBanner`, under the halt's: "fact is upgrading to a new version. Work resumes by itself once it is in place.", while a breaking upgrade holds the factory | `attention`, icon `sync` | None: nobody needs to act |
| `NewVersionBanner`: "A new version of fact is available. Reload to use it.", once the API's commit differs from the first one the page load saw (built UI only) | `neutral` | **Reload** (secondary, small, icon `sync`), which reloads the page; never automatic |
| Public view: "Public view, read only. Sign in to interact." | `neutral` | Sign in |
| A signed-in viewer: "Read only. You can view this project. Your access comes from GitHub: write access to the repository lets you act here." | `neutral`, icon `user` | None |

In `ProblemBanner`:

- "+2 more" (ghost, small, icon `picker`, "+2" on a phone) at the far right opens the others under it, a line each with
  its own icon and action, a rule between them.
- On a phone, a second action shows only with the whole line.
- A refused Resume or Lift for today says why beside its button, in an [`ActionError`](components.md#actionerror) that
  wraps in a narrow column.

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
turn, and in a chat's conversation for [what its agent did in fact](components-chats.md#composer).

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
