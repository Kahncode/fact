# The web app's pages

What each page reads and does, where the code alone does not make it plain. What every page shares (shell, shortcuts,
live updates, access) is in [web app](web-app.md), and what the pages should become is in [ui](../spec/ui.md) and its
sibling pages.

## Home

`/` is Home's Overview: your projects, those needing you first, then what needs you across them. With no project, it
sends you to New project.

Needs you there is 5 rows: the projects with a [problem to fix](project-problems.md#homes-row), then the first rows of
Home's Inbox that ask something of the person, by priority, then the chats that are your turn while there is room. It
says how many more of each there are. The API picks, orders and counts the Inbox's rows (`needsYouQuery`,
[`asks`](gates-and-notifications.md#the-inboxs-rows)), so Home reads 5 at most. A row has no action button: it opens the
project, the item in Home's Inbox, or the chat in Home's Chats (`home/overview-needs-you.tsx`).

Your projects are cards, and below 1024 px the rows of one list (`home/your-projects.tsx`), the same list Projects shows
there (`ProjectRows`). A card and a row have the same three lines ([what a project
shows](../spec/ui-home.md#what-a-project-shows), `projects/project-summary.tsx`); the project switcher's rows are
compact ones of their own. The heading opens Projects.

Deleting a project lands here with a notice.

A project's Home shows its Inbox, its queue, its last 7 days and the tasks finished last. Each list shows its first few
rows, and its heading opens the page that has them all. What needs nobody, such as a failed run's notice, is left out:
its Inbox reads its rows as Needs you does.

The queue reads the Queue view's Running, Paused and Next up groups, 5 rows of each ([task lists](task-lists.md)); each
heading's count is the API's `total`, whatever the rows shown. Running and Paused leave out the tasks that wait on the
person (`needs_you=false`), so a notification's hint makes them stale, as an answer moves a task in or out. No hint
tells that a machine went silent, which moves a task from Running to Paused: both are read again every 30 seconds while
either has a task (`home/home-data.ts`). The queue names no pool, cap or slot: a run asking for its slot back is shown
running unless it is [paused](runner-pools.md#a-paused-run), when it is under Paused with why, and a task waiting for a
slot is simply next.

## Inbox

A project's Inbox (`/projects/<project>/inbox`) and Home's (`/inbox`, every project's items) are one component, `Inbox`,
with and without a project. Its state is `useInbox` (`inbox/use-inbox.ts`). Across projects each row names its project.
The header's inbox icon opens Home's from every page, inside a project too. A device's notification of one item opens it
in its project's Inbox, or in Home's when it has no project. The command box's Inbox is the project's inside a project,
and Home's elsewhere.

The API groups the open items in one row per task, sorts them by the task's priority or newest first, and gives 30 rows
at a time ([the Inbox's rows](gates-and-notifications.md#the-inboxs-rows)); the next ones load as the list's end comes
into view. On the last row loaded, `j` and an answer read the next page first (`inbox/use-next-row.ts`). An item about
no project is the factory's; it leads Home's Inbox, under Factory, and never shows in a project's.

The controls are in the left sidebar. The filters are the two needs (human action, instruction), reviews, then errors,
warnings and info by the item's `severity`; the API puts each row under exactly one. Resolved adds the resolved rows
below the open ones, so nothing open moves. An inbox with nothing open shows only its sketch, unless Resolved has rows
to list.

The search, the filter, the sort and Resolved are in the address beside `?item=` (`lib/inbox-search.ts`), and changing
one adds no history entry. The search is sent once its typing pauses, and the rows shown stay until the answer comes.
Typed with nothing open, it opens nothing, until the person chooses an item or a control.

In Home's Inbox a project with a [problem to fix](project-problems.md#homes-row) has a row above every item
(`inbox/problem-rows.tsx`), linking to the project. It is counted and shown under All and its severity's filter. The API
decides which projects do. A search keeps the rows whose problem's title holds its words, which the page filters and
counts itself (`holdsWords`). Until that read answers the page never says the inbox is empty: it shows Loading when
nothing else is listed, and an error with Try again above the list when the read fails (`inbox/use-problems-to-fix.ts`).

An item is opened by its id in the address (`?item=`). One no loaded row shows, such as an older one a device's
notification names, is read by its id, and the API says whether the list has its row, the search aside (`useSelected`,
`inbox/use-opened.ts`). So a search never closes the open item. One that a filter hides is not opened: from 1024 px the
Inbox selects another. An item with no project opens in Home's Inbox, since there is no project's Inbox to open it in.

Opening an item marks it read for everyone, when the viewer may write the project. Nothing dismisses an item: it leaves
once what it asks for is done, or once read when it only informs.

Across projects, each item offers what its own project's role allows.

### On a narrow window

Below 1024 px the list has the whole width and nothing opens by itself. An item opens in the list's place (`ItemPage`),
with Back to the list where it was scrolled. Answering opens the next row's item, and after the last one the list shows
(`inbox/use-next-row.ts`; `inbox/use-kept-open.ts` when the item was answered elsewhere).

The search is a button beside the views' button (`inbox/search-field.tsx`). It opens the field under both, and closing
it clears the search. A search in the address shows the field.

Opening an item from the list adds a history entry marked `listBehind`, and going from one item to the next replaces it.
Back then takes the previous entry when it is the list, and otherwise, as from a device's notification, puts the list in
the item's place.

The item's heading is the task's title, with the task's key, its run and its PRs on one wrapping line under it. A
message the card does not write itself, such as what a workflow tells, shows under the item's own title. After the card
come the description, then Runs and Details, each a folded card.

### What an item offers

The same card shows in the Inbox, on the task's page, on the run's page and in the step's panel. It keeps its first
action and Chat in view, and its other actions are behind `⋯`; without Chat they are in view too, but on a narrow
window; a choice keeps both its buttons.

A gate's card follows what it needs: Done for an action, Answer for a question, Try again for checks out of fixes, each
with Stop, unless its run already failed. What the gate asks is rendered as markdown (`Asked`,
`needs-you/gate-fields.tsx`). A question with options lists them in the rows the chats use (`QuestionOptions`,
`plan/question-options`), and a click sends the option's label and line, then what the field holds, as the answer. A
choice shows the names its workflow gave its two buttons, else Approve and Decline. Every gate's card ends with Chat,
which starts the gate's chat, or opens the one it has, in its project's Chats. While that chat holds a plan, an answer
asks to confirm first, as it discards the plan (`usePlanConfirm`; the inbox's keys too).

The gate to answer (`gate_id`), why a task is held (`held_reason`), why a review is asked (`review_reasons`), the step a
scrubbed secret came from (`step_id`), the icon and the chat a workflow's own notification carries (`icon`, `chat`) and
whether an item only informs (`informs`) are fields of the notification, never parsed from its title, body or key. A
review sent without reasons lists none, and a hold without one shows its body or a general line.

A held task offers Reschedule after a run's end, or Done when a person had to act, each with optional instructions for
the next run. It has no Stop, since no run is open, and Chat for someone who would rather discuss the task. While the
task's chat holds a proposed task, edit or close, or a commit title for its spec changes, Done and Reschedule (Done and
Drop on a human task's card) ask to confirm first, since answering settles the chat and discards its plan
(`chatHoldsPlan`, `lib/planning-draft.ts`).

A filed task offers Plan and Drop while it is an idea or planned, so a person turns it into work or clears it without
opening it.

What a workflow tells (`step_notice`) shows as its body in markdown and, when it carries a `chat`, a button that starts
a planning chat with that message, or opens the one already open on the same message (`inbox/notice-message.tsx`). The
button stays once the item is read.

Plan and Chat, on every card, start the chat with the click ([Starting a chat](web-chats.md#starting-a-chat)), or give
its prompt ([In fact or with your agent](web-chats.md#in-fact-or-with-your-agent)).

### Refusals

The card of a refusal says whose problem it is, by the refusal's class. A `project` or an `access` refusal has none: it
is in the [project's banner](project-problems.md#the-banner). The cause and its subject are read from the notification's
key, so the error's text is never parsed.

- `factory` says that no change in a project fixes it and what whoever runs the factory must do. A missing harness also
  links the project's config, which could name another.
- `machine` names the runner and its pool, says that no change in `.fact/` fixes it and what to do on that machine, and
  an admin's **Open Runners** leads to the project's Runners.

## Tasks

The Tasks tab reads fact's copy of the tasks, the task mirror ([task mirror](task-mirror.md)), so it shows at once and
does not wait for GitHub.

**Queue** shows what runs, what is paused, what is next in the scheduler's own order, and what is held, by reason. A
group with no task is not drawn, here and on a project's Home; with none, the queue is empty and says so. An idea, a
planned task and a scheduled task between fires are in no group. What holds the whole project is said once, not on each
row.

Every group of the Queue, **All tasks** and **Finished** load 30 rows at a time as you scroll, searched, filtered,
ordered and counted by the API ([task lists](task-lists.md)), so their tables do not sort by a header. A closed planning
session's task shows only under Done or Dropped. **Scheduled** lists the scheduled tasks; running ones come first, then
due ones, then by next fire. The next fire is Temporal's own, else computed from the cron.

Rows have no actions, so a run starts only where the task is in view.

Below 1024 px each view is a list (`DataList`, from the same columns): a task's title, then its status with its detail,
its key, its priority, what the view adds (when it closed; its next fire, cron and last run) and its runs' totals. Its
type is left out. All tasks and Finished put their filters in the Filters sheet (`components/filters.tsx`), over the
same address (`lib/filters-on.ts` names those that are on). The Queue and Scheduled have none and keep their own order.
The notice linking the same search in the tracker shows only once a search is typed. Home's finished tasks and a task's
runs, wherever they show, are the same lists.

A task shows one state everywhere, written by the UI from the API's fields: Idea, Planning (a planning run is open on a
task not held and no work run goes; a held one stays Needs you), Planned, Ready, Running, Paused, Needs you, In review,
Done or Dropped ([ui-tasks](../spec/ui-tasks.md)). Closed shows only for a task its tracker deleted or moved.

What holds a ready task (a dependency, a parent, a paused project, a full pool) is its detail line, never a state. A run
waiting at a gate or for a deployment approval, and a task held for a person, the failure cap included, show as Needs
you; a run waiting for its PR's review shows as In review.

A task's page shows fact's copy first, then the tracker's live text, and says which parts are still being read. The
description is shown whole and never parsed. Everything fact does not control is edited in the tracker. The page of a
session task (`plan-<n>`, or an old AI edit's `edit-<n>`; `isSessionTaskKey`, `lib/task-key.ts`) is its chat, open or
settled: its address redirects there.

On a narrow window the sidebar's fields come last, in one Details card, editable as on a wide one.

Run now is off with its reason while the task cannot start: the API's `run_now_refusal`, in its words ([Run
now](task-holds.md#run-now)). It opens a form for optional instructions, then the run's page. A scheduled task can be
run whether due or not. An idea or a planned task offers Plan instead, with Mark ready among its other actions.

Plan becomes Chat once the task is past planned, and Open chat once its chat started: its planning run is open or it
holds a draft (`planLabel`, `lib/planning-draft.ts`). Plan and Chat start the task's chat, Open chat opens it. While a
work run goes, Open the run is the only one of these in view: the header's chats icon opens a chat about the task.
While only a chat goes, Open chat is the main action, with Open the run beside it (`use-task-page-actions.tsx`).
Drop takes an optional note and asks no confirmation, because nothing is deleted.

A task's run time is its runs' stored machine time (`totals.machine_seconds`), the same on its row, its page's header
and its sidebar. It moves when a step ends and does not tick. A cost fact does not know is marked, never counted as 0.
Why: [a cost no harness reports is
estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

## Runs

The Runs tab lists a project's runs, 50 a page, in progress first. It asks for one row more than it shows, to know
whether another page follows. A column header sorts the page shown.

Below 1024 px each run is an item: its task's title, then its status and stage, its task's key, its time and its cost.
The Filters sheet also orders every run by cost or time, with the address's `sort`, which Insights links set too: alone
it shows as the order, never as a From Insights chip.

Its own date filter is in local days on the run's creation. A link from Insights counts UTC days, as Insights does, on
the time that number is about: the creation, the merge, the run's end, or the days its steps cost something. What the
link set shows as removable chips.

A [paused](runner-pools.md#a-paused-run) run reads Paused in place of its stage, with what paused it and until when.
`pauseText` (`lib/run-wait.ts`) writes those words from the pause's cause, for every place that shows them: the list,
the run's page, a task's row and page, and Home. No hint tells that a machine went silent, so what shows an open run is
read again every 30 seconds.

## A run's page

Its graph, steps and step output are in [a run's page](web-run-page.md).

## Chats

The Chats pages, a chat over the page and a chat's page are in [the web app's chats](web-chats.md).

## Insights

Insights picks its dashboard in a sidebar: the project's overview, or one workflow's, over 7, 30 or 90 whole UTC days. A
workflow named in the address stays listed once it is no longer defined. What each number counts is in
[insights](insights.md).

Every count with runs behind it links to exactly those runs, through one link component, so a number and its list use
the same filters.

Picking a workflow version limits the numbers, the graph, the stages and the versions table to it. The charts keep the
whole window and highlight its days. Changes compare with the previous window, or with the previous version when one is
picked; where there is nothing to compare with, the page says why.

A day's cost band leaves out the runs whose cost is unknown and marks the day.

Picking a stage opens its time and cost day by day, its attempts and its 5 newest failures. The open stage is in the
address (`?stage=`), so a link or the browser's Back opens it again.

On a narrow window the views are behind one button, and a stage opens full screen in the dashboard's place, with Back in
the header. The dashboard stays mounted behind it, hidden, and opening a stage adds a history entry marked `listBehind`,
as a run's step does. Opened from a link, Back goes to the dashboard with its workflow, version and range
(`BackTo.search`). Tables and the stage graph scroll or pan in their own box.

## Improve

Improve holds Benchmarks, Comparisons, Experiments and Scorers ([experiments and
benchmarks](experiments-and-benchmarks.md)). Every reader sees it, with the actions off.

A benchmark's history (`lib/benchmark-history.ts`) names everything that changed before each version: the config, fact,
the harness's version and the served model. Its runs show their pool when the project has several, or when the runs
shown name several: a reader is not given the project's pools.

An experiment compares every variant with its default arm (`lib/arm-change.ts`). It shows "too few runs" while either
arm has fewer than 5 exposed runs, and "no clear change" while their 90% intervals overlap, because the difference may
be chance. The share of runs that succeeded has a Wilson interval, worked out in the browser.

**New comparison** is a page of its own, `improve/new-comparison`, not under `improve/comparisons/`, whose next level is
an id. `?experiment=` opens it with that experiment chosen (Compare on its page), and `?from=<id>` filled in as a
comparison was (Compare again), less the setups whose variant or pool is no longer declared and the tasks deleted since.
Its setups (`lib/comparison-setups.ts`) are rows of a variant and a pool, one marked as the reference. They open as the
experiment's default and variants, all on the pool of the highest priority, or with no experiment as the default on each
pool. A project with one pool shows no pool in Improve (but to a reader, on a comparison's page), nor in Run on a task's
form, whose pool is otherwise By priority until one is picked. A comparison with no experiment is called Runner pools.
No task is ticked for the person. Its total and the number on Start are `comparison-preview`'s, asked again 300 ms after
the last change, and Start is off until they answer what the form says. A past task picked in its search is added to the
benchmarks at once, and stays there if the comparison is never started. One that is a benchmark already is only ticked.

**A comparison's page** (`improve/comparison-*.tsx`) shows a change over every task only once the API says the runs tell
it from chance (`clear`), and "too few runs" while the setup or the reference has fewer than 5 ended runs. A pool all
its setups share is named once in the header, always for a reader, who cannot tell whether the project has others. It
says when two setups of one pool ran mostly on different machines. Its report's section says how many runs are left to
score before the report, or that it is being written. One stopped or ended early has Analyze. Per task it marks no
change as unclear, as the few runs of one task could never tell it from chance; "too few runs" still takes the place of
all of them. Compare again is off once the experiment, a variant, a pool or one of its tasks is gone, and says why. The
note on a finished comparison that is not declared any more names the pool that is gone, else the experiment; a reader's
names no single cause, as they are not given the pools.

**Add to benchmarks**, behind `⋯` on a task's and a run's page, copies the task as Add task does and opens the benchmark
task. It shows only when the task's or the run's read says `can_benchmark` ([which
tasks](benchmarks.md#benchmarks)): never disabled, and the web holds no rule of its own.

**Chat**, on a comparison's, an experiment's and a benchmark task's page, opens the subject's open [chat on
results](gate-and-results-chats.md#a-chat-on-results), or starts it. A comparison's report has its next steps as
buttons, the recommended one first and primary; they and an experiment's Ship and Drop open that chat with their request
sent. A comparison of pools alone offers only Run more, when its report recommends it. Whoever may write to the project
takes any of them. Ship on an experiment asks which variant to keep first, when there are several, wherever it then
runs. The chat's page (`web/src/components/results-chat/`) shows no panel until the agent proposes an ending. Then the
panel holds its text and the composer's main button takes it, named with the runs it starts. Once the chat holds a plan
or a `.fact/` change, after an ending or not, the panel and the button are those of any chat that does ([a chat's
page](web-chats.md#a-chats-page)), and an ending waits until that is committed. A chat whose ending started runs is over
and has no composer; after any other end, a message goes on as in any chat, or starts the subject's next one.

New experiment and New scorer start a new chat with their request sent ([Starting a
chat](web-chats.md#starting-a-chat)), for
whoever may write to the project. It ends in a `.fact/` PR. With the person's agent, the prompt is the one for changing
`.fact/`.

A scorer's page keeps the score shown and the order of its runs in the URL (`lib/scorer-search.ts`), each left out at
its default: the score named as the scorer, else the first by name, and the latest runs first. While the scorer is
`held` it shows its task's own Needs you card, read from the task, since that task is in no list.

A benchmark task, a comparison, New comparison, an experiment and a scorer give `Page` a `header` of their own instead
of a title. On a narrow window they are detail pages, without the sidebar, with Back to their list in the header.

## Settings

Settings starts with what an admin operates, runners and repositories, then shows a little of the project's config,
read-only, because it is code in the home's `.fact/`. The header says so, and edits `.fact/project.yaml` on GitHub or
starts AI edit. A config fact cannot read shows its error.

AI edit starts a new chat, whatever chats are open ([Starting a chat](web-chats.md#starting-a-chat)). The header shows
it alone, beside Edit on GitHub: a draft or a PR in review is in Chats.

Each repository is a row (`settings/repositories-section`), joined by name from the project, its setup checks and the
confirmations waiting. One that needs something starts open. Confirm is on only for someone GitHub says is an admin of
that repository.

The repository setup checklist is advice, read from GitHub, with a sync of the task repository's labels.

### Runners

The Runners section lists the project's pools, the highest priority first, each with its priority and its cap when set,
its runners and the tokens waiting for one. How a pool and its tokens work is in [runner pools](runner-pools.md) and
[runner credentials](runner-access.md). A person's pause has no timer: it lasts until someone resumes. fact's own, for a
[machine not set up for its work](runner-pools.md#runner-configuration-errors), shows what the machine lacks and how to
fix it.

While the project is [quiet](scheduler.md#a-quiet-project), its runners show as Idle whatever their last heartbeat said,
with a line saying why, and their rows offer no reconnecting.

Opening any page of a quiet project catches it up from GitHub, for a person who may write to it
(`web/src/api/catch-up.ts`, from the project's layout).

Connect a runner (`components/runners/connect-runner.tsx`) shows the steps of the factory it is on, as `GET
/api/v1/version` says in `local_factory`. On a hosted one (`hosted-steps.tsx`) it asks where the runner will run and
gives the steps for it, a Linux server's setup with `sudo` included. On a local one (`local-steps.tsx`) there are two:
the `uv run fact runner join --dev` command and the wait. A disconnected runner's row names `uv run fact dev` there, in
place of `fact runner start`.

It makes a pool token when it opens and shows it once, inside the command to join. The rest is asked in the terminal
([setting up a runner](runner-setup.md#joining-and-leaving-a-pool)). It turns to Connected when the first heartbeat
arrives, then says whether the project is loading on the runner, or why it does not run there
(`components/runners/runner-waiting.tsx`).

The server's block is one `&&` list with `sudo` on each command. Why: the shell reads the list whole before running it,
so a password prompt cannot swallow the pasted lines after it, and a failure stops the rest. The account's name is
checked before it enters a command.

### Danger zone

Pause or resume the project, make it public or private, delete it. Making it public and deleting it each explain what
happens and need the project's name typed. Deleting is off while runs are open, with Pause offered instead.

## Projects and New project

The projects page is one table sorted by what needs you, with a search and filters by state. What needs you is counted
by the API (`GET /needs-you-counts`), one per task as the Inbox groups them; the rest comes from one read of every
project's activity. The state filter and the order are in the address (`?state=paused&sort=cost`,
`lib/projects-search.ts`). The order is picked in the Filters sheet below 1024 px, where the projects are the list Home
shows, not the table; on a wide window a column header sorts instead. An onboarding project's cells after State are
empty, and sort last.

New project offers the repositories fact's GitHub App reaches. It asks where the tasks come from only when the
repository has no `.fact/project.yaml`, and never where they run, which Connect a runner settles.

The list of reachable repositories is read again whenever the page gets the focus, so a repository the App was just
installed on shows up on coming back from GitHub. Every link to the App's `install_url` carries the page it is on, path
and search, in GitHub's `state` (`lib/github-install.ts`). GitHub returns to the App's Setup URL, `/github/installed`
(`routes/github-installed.tsx`), which renders nothing: it marks the reachable repositories stale and replaces itself
with `state` when that is a path of the app (it starts with `/`, not `//` or `/\`, and keeps the page's origin), or with
`/` otherwise, such as after a change made on GitHub. It ignores the `installation_id` and `setup_action` GitHub adds:
anyone can write them, and the API reads the App's real access itself. The picker tells an empty list (the App reaches
no repository the person is an admin of, with the App's install link) from a filter that matches nothing. A repository
that is already a project's home cannot be picked and links to that project. Before a project of one's own, an empty
list gives way to the four steps to a first project (`components/projects/first-steps.tsx`), the first with **Install
the GitHub App**.

An onboarding project opens on its setup (`routes/onboarding.tsx`) until it is live: a checklist
(`components/onboarding/onboarding-steps.tsx`) whose config step gives the prompt for the person's own agent
(`agent-prompt/agent-prompt.tsx`, its text in `onboarding/setup-prompt.ts`) and Check again, without webhooks or when
fact could not read the home. A push's project hint refetches it, and once live it opens on Connect a runner
(`runner-step.tsx`) and stays open on it. Until it is live, an admin can **Abandon** it, which deletes the project as
Delete project does and opens the user's Home.

## API tokens

`/account/api-tokens` (`routes/api-tokens.tsx`) is a person's own [API tokens](auth.md#api-tokens): a `DataTable` of
name, access (Read, or Read and write, with an Admin tag), expiry and last use, or an `Empty` before the first. Revoke
asks to confirm (`ConfirmDialog`); an expired token shows Expired and Remove, which revokes it without asking. Create
token (`components/account/create-api-token.tsx`) asks a name, Read or Read and write, Admin only when the API offers it
(`admin_offered`), and 30 days, 90 days or 1 year; the same dialog then shows the token once, in a `CopyBox`.

## Admin

Admin is for factory admins: Invite beta-tester, where the factory can invite, and the Danger zone, which `/admin`
opens, framed as a project's: a row halts or releases the factory, another stops all open runs. Halting and releasing
each ask for a reason, as does stopping all open runs. Nothing there is deleted, so nothing asks for a confirmation.
