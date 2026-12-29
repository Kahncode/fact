# The web app's pages

What each page reads and does, where the code alone does not make it plain. What every page shares (shell, shortcuts, live updates, access) is in [web app](web-app.md), and what the pages should become is in [ui](../spec/ui.md) and its sibling pages.

## Home

`/` is Home's Overview: your projects, those needing you first, then what needs you across them. With no project, it sends you to New project.

Needs you there is the first 5 rows of Home's Inbox, the projects with a [problem to fix](project-problems.md#homes-row) before the items by priority, then the chats that are your turn while there is room, and says how many more of each there are. A row has no action button: it opens the project, the item in Home's Inbox, or the chat in Home's Chats (`home/overview-needs-you.tsx`).

Your projects are cards, and below 1024 px the rows of one list (`home/your-projects.tsx`). The heading opens Projects.

Deleting a project lands here with a notice.

A project's Home shows its Inbox, its queue, its last 7 days and the tasks finished last. Each list shows its first few rows, and its heading opens the page that has them all. What needs nobody, such as a failed run's notice, is left out.

The queue names no pool, cap or slot: a run asking for its slot back is shown running unless it is [paused](runner-pools.md#a-paused-run), when it is under Paused with why, and a task waiting for a slot is simply next.

## Inbox

A project's Inbox (`/projects/<project>/inbox`) and Home's (`/inbox`, every project's items) are one component, `Inbox`, with and without a project. Its state is `useInbox` (`inbox/use-inbox.ts`). Across projects each row names its project. The header's inbox icon opens Home's from every page, inside a project too. A device's notification of one item opens it in its project's Inbox, or in Home's when it has no project. The command box's Inbox is the project's inside a project, and Home's elsewhere.

Open items are grouped in one row per task, sorted by the task's priority as the scheduler ranks it, or newest first. An item about no project is the factory's; it leads Home's Inbox, under Factory, and never shows in a project's.

The controls are in the left sidebar. The filters are the two needs (human action, instruction), reviews, then errors, warnings and info by the item's `severity`; `filterOf` (`inbox/model.ts`) puts each item under exactly one. Resolved adds the resolved rows below the open ones, so nothing open moves. The list reads the newest 100 and says when there are more.

In Home's Inbox a project with a [problem to fix](project-problems.md#homes-row) has a row above every item (`inbox/problem-rows.tsx`), linking to the project. It is counted and shown under All and its severity's filter. The API decides which projects do. Until that read answers the page never says the inbox is empty: it shows Loading when nothing else is listed, and an error with Try again above the list when the read fails (`inbox/use-problems-to-fix.ts`).

A [starved](projects.md#a-starved-project) project the viewer may write to also has a row, **Nothing is running**, linking to its queue. It is counted and shown under All and Warnings, after the open rows. The page only filters the list of projects on `starved`. The row follows a run's or a notification's change within about 10 seconds ([live updates](web-app.md#live-updates)).

An item is opened by its id in the address (`?item=`). One the list does not hold, such as an older one a device's notification names, is read by its id. One that a filter hides is not opened: from 1024 px the Inbox selects another. An item with no project opens in Home's Inbox, since there is no project's Inbox to open it in.

Opening an item marks it read for everyone, when the viewer may write the project. Nothing dismisses an item: it leaves once what it asks for is done, or once read when it only informs.

Across projects, each item offers what its own project's role allows.

### On a narrow window

Below 1024 px the list has the whole width and nothing opens by itself. An item opens in the list's place (`ItemPage`), with Back to the list where it was scrolled. Answering opens the next row's item, and after the last one the list shows (`use-kept-open.ts`).

Opening an item from the list adds a history entry marked `listBehind`, and going from one item to the next replaces it. Back then takes the previous entry when it is the list, and otherwise, as from a device's notification, puts the list in the item's place.

The item's heading is the task's title, with the task's key, its run and its PRs on one wrapping line under it. A message the card does not write itself, such as a step's notice, shows under the item's own title. After the card come the description, then Runs and Details, each a folded card.

### What an item offers

The same card shows in the Inbox, on the task's page, on the run's page and in the step's panel. It keeps its first action and Chat in view, and its other actions are behind `⋯`; without Chat they are in view too, but on a narrow window; a choice keeps both its buttons.

A gate's card follows what it needs: Done for an action, Answer for a question, Try again for checks out of fixes, each with Stop. What the gate asks is rendered as markdown (`Asked`, `needs-you/gate-fields.tsx`). A question with options lists them in the rows the chats use (`QuestionOptions`, `plan/question-options`), and a click sends the option's label and line, then what the field holds, as the answer. A choice shows the names its workflow gave its two buttons, else Approve and Decline. Every gate's card ends with Chat, which starts the gate's chat, or opens the one it has, in its project's Chats. While that chat holds a plan, an answer asks to confirm first, as it discards the plan (`usePlanConfirm`; the inbox's keys too).

The gate to answer (`gate_id`), why a task is held (`held_reason`), why a review is asked (`review_reasons`), the step a scrubbed secret came from (`step_id`) and whether an item only informs (`informs`) are fields of the notification, never parsed from its title, body or key. A review sent without reasons lists none, and a hold without one shows its body or a general line.

A held task offers Reschedule after a run's end, or Done when a person had to act, each with optional instructions for the next run. It has no Stop, since no run is open, and Chat for someone who would rather discuss the task. While the task's chat holds a proposed task or edit, or a commit title for its spec changes, Done and Reschedule (Done and Drop on a human task's card) ask to confirm first, since answering settles the chat and discards its plan (`chatHoldsPlan`, `lib/planning-draft.ts`).

A filed task offers Plan and Drop while it is an idea or planned, so a person turns it into work or clears it without opening it.

Plan and Chat, on every card, start the chat with the click ([Starting a chat](#starting-a-chat)), or give its prompt ([In fact or with your agent](#in-fact-or-with-your-agent)).

### Refusals

The card of a refusal says whose problem it is, by the refusal's class. A `project` or an `access` refusal has none: it is in the [project's banner](project-problems.md#the-banner). The cause and its subject are read from the notification's key, so the error's text is never parsed.

- `factory` says that no change in a project fixes it and what whoever runs the factory must do. A missing harness also links the project's config, which could name another.
- `machine` names the runner and its pool, says that no change in `.fact/` fixes it and what to do on that machine, and an admin's **Open Runners** leads to the project's Runners.

## Tasks

The Tasks tab reads fact's copy of the tasks, the task mirror ([task mirror](task-mirror.md)), so it shows at once and does not wait for GitHub.

**Queue** shows what runs, what is paused, what is next in the scheduler's own order, and what is held, by reason. A group with no task is not drawn, here and on a project's Home; with none, the queue is empty and says so. An idea, a planned task and a scheduled task between fires are in no group. What holds the whole project is said once, not on each row.

Every group of the Queue, **All tasks** and **Finished** load 30 rows at a time as you scroll, searched, filtered, ordered and counted by the API ([task lists](task-lists.md)), so their tables do not sort by a header. A closed planning session's task shows only under Done or Dropped. **Scheduled** lists the scheduled tasks; running ones come first, then due ones, then by next fire. The next fire is Temporal's own, else computed from the cron.

Rows have no actions, so a run starts only where the task is in view.

Below 1024 px each view is a list (`DataList`, from the same columns): a task's title, then its status with its detail, its key, its priority, what the view adds (when it closed; its next fire, cron and last run) and its runs' totals. Its type is left out. All tasks and Finished put their filters in the Filters sheet (`components/filters.tsx`), over the same address (`lib/filters-on.ts` names those that are on). The Queue and Scheduled have none and keep their own order. The notice linking the same search in the tracker shows only once a search is typed. Home's finished tasks and a task's runs, wherever they show, are the same lists.

A task shows one state everywhere, written by the UI from the API's fields: Idea, Planning (a planning run is open on a task not held; a held one stays Needs you), Planned, Ready, Running, Paused, Needs you, In review, Done or Dropped ([ui-tasks](../spec/ui-tasks.md)). Closed shows only for a task its tracker deleted or moved.

What holds a ready task (a dependency, a parent, a paused project, a full pool) is its detail line, never a state. A run waiting at a gate or for a deployment approval, and a task held for a person, the failure cap included, show as Needs you; a run waiting for its PR's review shows as In review.

A task's page shows fact's copy first, then the tracker's live text, and says which parts are still being read. The description is shown whole and never parsed. Everything fact does not control is edited in the tracker. The page of a session task (`plan-<n>`, or `edit-<n>` for an AI edit; `isSessionTaskKey`, `lib/task-key.ts`) is its chat, open or settled: its address redirects there.

On a narrow window the sidebar's fields come last, in one Details card, editable as on a wide one.

Run now is off with its reason while the task cannot start: the API's `run_now_refusal`, in its words ([Run now](task-holds.md#run-now)). It opens a form for optional instructions, then the run's page. A scheduled task can be run whether due or not. An idea or a planned task offers Plan instead, with Mark ready among its other actions.

Plan becomes Chat once the task is past planned, and Open chat once its chat started: its planning run is open or it holds a draft (`planLabel`, `lib/planning-draft.ts`). Plan and Chat start the task's chat, Open chat opens it. Drop takes an optional note and asks no confirmation, because nothing is deleted.

A task's run time is machine time, never wall time, and a cost fact does not know is marked, never counted as 0. Why: [a cost no harness reports is estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

## Runs

The Runs tab lists a project's runs, 50 a page, in progress first. It asks for one row more than it shows, to know whether another page follows. A column header sorts the page shown.

Below 1024 px each run is an item: its task's title, then its status and stage, its task's key, its time and its cost. The Filters sheet also orders every run by cost or time, with the address's `sort`, which Insights links set too: alone it shows as the order, never as a From Insights chip.

Its own date filter is in local days on the run's creation. A link from Insights counts UTC days, as Insights does, on the time that number is about: the creation, the merge, the run's end, or the days its steps cost something. What the link set shows as removable chips.

A [paused](runner-pools.md#a-paused-run) run reads Paused in place of its stage, with what paused it and until when. `pauseText` (`lib/run-wait.ts`) writes those words from the pause's cause, for every place that shows them: the list, the run's page, a task's row and page, and Home. No hint tells that a machine went silent, so what shows an open run is read again every 30 seconds.

## A run's page

The page reads the run and, while it goes, its live status from the workflow. It answers what the run needs, then shows its graph and steps, what it left (the handoff note, then the agents' assumptions, folded), what it used (usage, scores), its details and the task's earlier runs (`run/run-column.tsx`). On a narrow window the details come last.

Run now appears on the task's newest failed run, under the same rules as on the task's page.

An instruction added to a run shows as queued until a session takes it, then in that step's Instructions tab. Open in Temporal shows to factory admins only: the API gives the link to no one else.

Usage has a row per step attempt that used tokens, then totals per harness and model. The browser computes them from the run it already read, with a copy of the Python code Insights uses (`fact.core.step_usage`). Both are tested on one shared case, so the two pages count a step's tokens and cost alike; the alternative was another endpoint.

Insights counts finished steps only, so a running step's tokens show here first.

The model shown, in a step's details and both tables, is the main one that answered, else the one the code asked for, after its provider when the code names one (`openrouter · z-ai/glm-5.4`). The totals group by harness, provider and model; [Insights](insights.md#cost-and-time) groups by harness and model alone. The row says under it how many other models answered, and which one was asked for where it differs. A step's details list each model that answered, when several did, with its calls, tokens and cost.

### A run on a narrow window

Below 1024 px a **Steps | Graph** switch shows the steps first (`run/steps-list.tsx`): a row per attempt with its state, time, cost, attempt number and how much failed. The last comes from what Wait for CI records (`outputs.failures` of `outputs.checks`); another step's row has its state alone, since no other step records a count.

Under them the handoff note is an open card, and Usage, Scores, Previous runs and Details are folded cards, each with its one figure. Usage is an item per session (`run/usage-list.tsx`), which opens on its token counts.

A step opens in the run's place (`run/step-page.tsx`), full screen with no bottom bar. It says first what the step does, when the run's manifest has a [description](workflows.md#stages-and-the-manifest) for it. Its state, time and cost open its details, and its attempt opens the others and the checkpoints that went wrong. The run's page stays mounted behind it, hidden, so Back finds it as it was. Opening a step adds a history entry marked `listBehind`, as an Inbox item does, and going to another attempt replaces it, so one Back leaves the step.

The step's tabs are one button opening a sheet (`output/narrow-output.tsx`). The open tab puts its search and download beside that button through a context (`output/output-bar.ts`), since the tab owns them and the page has one row for both. The error stepper is docked at the bottom, and a subagent takes its parent's place. A log, a diff and a call's text scroll sideways in their own box, never the page.

### Run graph

The graph draws the stages of the version that ran, from the run's own manifest, plus any stage a step ran that the manifest does not list, on rows of their own under the rest. An old run therefore keeps its shape.

Its shape is what the manifest declares (`lib/graph-shape.ts`, from each stage's [place](workflows.md#stages-and-the-manifest)): the main path, the alternative paths, the failure loops, the stages any agent step can lead to. Each alternative path is a chip under the main-path stage it leaves from. In a run (`lib/graph-places.ts`), an attempt belongs to a chip under the last main-path stage begun before it: the declared chip when that is the declared stage, else one of its own, `<stage>@<under>`, so nothing in `web/` knows which steps run at two places. Insights keeps the declared chip alone: the version's moves do not say which stage a step reached through another came from.

The edges (`lib/graph-moves.ts`) are the main path, a stem to each chip, and the moves back. A run's graph has the moves back that run made, each once with its count and the stages that ran again because of it. In Insights they are those the version's runs made ([edge shares and moves](insights.md#edge-shares-and-moves)), or the declared ones before any run. A move to the next main-path stage counts on that edge; one over other stages is a `jump`, an edge of its own over the row, and leaves those between untaken. A step that goes back to the stage it hangs under puts an arrowhead on its stem (`returned`). Insights draws no jump, and a chip's way back only while brought out; a failed stage's (`loop`) always, beside its label.

A stage that asked a person has a chip of its own for it, by the id `needs_human@<stage>`, since several stages of one run may ask.

The page reads the version's moves once per load, before it draws the graph (`lib/use-first.ts`); if that read fails, the graph is drawn without them. On a run's page they only give a node, from the start, to a stage the manifest does not list, so the run reaching it moves no other.

Where the nodes go comes from that shape and the canvas's width (`lib/graph-grid.ts`), so a run following it moves no main-path node. The chips a run adds (a person asked, a stage `hidden_until_started` it ran) make their row taller. Edges run where no node stands: under a row, over it, or in the gap left of a column (`lib/graph-routes.ts`). A general layout library was dropped for this: it placed nodes from the edges, so each edge a run added could move them.

A folded stage is no node and no row of the steps table (`lib/folded-steps.ts`), nor a stage of Insights. Its step belongs to the last step begun before it that is not folded: its warning (`outputs.warning`) shows on that step's node, row and panel, and it is a tab of that panel, after the attempt it follows, only when it warned or did not pass. The panel's title and description stay those of the step it belongs to.

The folded step that ended the run is shown as a step of its own, on a row of the graph under the rest. The run's `end` names it, by stage and attempt ([how a run ends](run-lifecycle.md)). The page never infers it from the steps: a checkpoint that failed only warns, and the run goes on past it.

A stage `hidden_until_started` is a chip only where the run, or in Insights a run of the version, ran it.

A stage has the status of its latest attempt, since that is what the stage is now; earlier failures of a loop show in its count and the step panel's tabs. Its time adds up every attempt. A stage going on a machine that is gone is paused, in the graph and in the steps.

A main-path stage that never ran is skipped once a later one ran or the run ended. An alternative path is not needed once the run ended, once the stage it leaves from passed and the run went on along the main path, or once that stage was itself passed over. Until that next step begins, the alternative may still be what comes next.

A stage stopped at a limit shows the limit's note under its status (`outputs.limit`, [agent sessions](agent-sessions.md#a-limit-pauses-the-session)): the latest attempt's, or the previous one's while the latest runs.

The canvas pans and zooms. It opens on the stage running, waiting or paused and follows the run until you move it by hand.

In Insights the same graph carries numbers and no status.

### Step output

A step's panel has a tab per attempt of its stage, one per checkpoint after it that went wrong ([run graph](#run-graph)), and tabs from what the step received to what it gave: prompt, inputs, instructions, transcript, log, files edited, output. A tab with nothing to show is left out. Once the run's files were deleted (`files_deleted_at`), the transcript or the log is an empty state saying so, the tabs the step's row fills stay, and no file is asked for (`DeletedOutput`). The prompt shows as plain text, since rendering it would hide the tags the agent read.

The log and the transcript follow the step's output stream from the start, finished steps included. A dropped stream resumes where it was. Rows are rendered only while in view, so a large log stays smooth.

The transcript is built in the browser from fact's transcript events, the same for every harness ([harnesses](harnesses.md)), so it needs no API of its own. The harness's own output is a download, for debugging.

Messages show in full, and the tool calls between two of them fold into one line. A subagent is one line that opens its own transcript beside its parent's, at any depth. The bar searches, and steps through the errors.

Files edited comes from git, not from the agent's calls: what the step's commits changed, so a change made by a shell command counts, and the same change shows the same under every harness. A file links to the call that edited it when one did.

Each log line starts unstyled: colours do not carry over from the line before.

## Chats

A project's Chats tab lists its planning sessions, its AI edit and the chats of its open gates, the newest message first, beside the open one. Home's lists every project's. The tab reopens the last chat opened there, kept in the browser, else the newest that is your turn.

Opening a chat marks it read for that person, and so does a message arriving while it is open.

New chat and New task open an empty chat, or give its prompt. Nothing exists before the first Send, which creates the session's task and opens its chat. The older planning addresses redirect here.

### Chats on a narrow window

Below 1024 px `ChatsView` renders the list or the open chat, never both, and opens none by itself. The list scrolls with the page. An open chat takes the window's height (`FillMain`'s `fillsNarrow`), so the page does not scroll.

- **The height** (`lib/use-fill-height.ts`) ends where the visual viewport does, above an open keyboard. Why not CSS alone: iOS opens its keyboard over the page and resizes no viewport unit. It follows what stands above the pane (a banner that loads late), which the page's own size does not show while the keyboard is open. What appears or goes there resizes the pane before the next paint (`flushSync`), at every width: a paint at the old height would show the docked composer lower than it is about to be, and a press on its field or its `HeightHandle` would miss.
- **The header** is the shell's. `PlanHeader` gives it the title, state and cost through `useChatHead` (`lib/chat-head.ts`), and `ChatsView` declares the frame, with no bottom bar. Where the chat is, its turns and its run's link are the conversation's first line.
- **Chat | Plan** (`plan/narrow-session.tsx`) keeps both panes mounted and laid out, the other one `invisible`, so the conversation's place and the typed message stay. The switch names the panel by the variant (Plan, Changes, Answer) with its count, none for Answer. Ask the planner about this, on a task's card, goes back to Chat with the field focused.
- **The plan** has no tabs there: the tasks, then the spec files, each folded to its path and count of lines.

### In fact or with your agent

Every button that starts a chat is an `AgentSplitButton` (`components/agent-prompt/`). Open chat, which returns to a chat already started, stays a plain button. The choice is kept in the browser (`lib/chat-place.ts`) and every split button on the page follows a change at once.

- `useAgentStart` decides what the main part does. While fact cannot run the chat it gives the prompt, and the remembered choice stays as it was. That is while the project has a `no_runner` problem (`GET /projects/{project}/problems`), and for AI edit also while its `settings_error` is set. Why the problem rather than the pools: every member can read it, and the pools are an admin's.
- `chatPrompt` (`chat-prompts.ts`) writes every prompt, from what the dialog reads as it opens. Text from a tracker, a run or a check goes in through `untrustedBlock` (`lib/untrusted.ts`), the same block as the server's. No prompt holds a token: it names the environment variable the agent reads and links the page on making one.
- A gate's prompt holds the request that answers it, sent as the person with their own token.
- On Home, New chat asks for the project first. When that project has no runner, the dialog opens and says so.
- In a phone's sheet of actions, where a menu has no room, the button is two rows, one per choice.

### Starting a chat

In fact, every button starts its chat through one hook, `useChatStart` (`components/agent-prompt/use-chat-start.ts`): the click sends the default message as the person's own and opens the chat's page. What is typed in a card's answer field goes in place of the default. The defaults are all in `components/agent-prompt/default-messages.ts`, those with a context (failed checks, an error, a report) included, which goes in as an untrusted block.

- It first reads whether a chat on the same thing is open: then it opens that one and sends nothing. A task's is its open planning run or draft, a gate's its run or draft, and a red branch's an open chat with the same first message. A project has one AI edit: a button about something else opens it with its message in the field. That holds for a running edit, a draft and an open PR, and on the edit's own page, where it goes after what is typed (`plan/use-composing.ts`); once something is sent, the history entry forgets it.
- A [chat on results](builtin-workflows.md#a-chat-on-results) already open is only opened by Chat; a next step (Run more, Ship) sends it its request, whether its run goes, waits as a draft or opened its PR.
- A click while it starts does nothing. When the API refuses because another click was first, it opens that chat.
- Chat on a task neither held nor to plan has no default: with nothing typed, it opens the page, which waits.

Until the agent's first reply (`starting`, `plan/use-session.ts`), the field is focused and says "Add anything it should know…", and the turn reads "Getting ready…" until the agent has its request, unless it waits for a runner slot, which it says.

### A chat's page

A chat opened by its link before anyone started it, or after a discard, starts nothing: its default message is in the field, editable, and Send starts it (`TaskFirstMessage` for a task, `GateFirstMessage` and `GateEnded` for a gate, `EditEnded` for AI edit). A held task's has no plan panel and no Commit plan. The first row says why the task is held (`plan/held-row.tsx`), or what the run asks. It asks to prepare its session at the first keystroke, as a new chat and a draft do.

A session's page is the conversation beside what the session changes, with every action next to Send and nothing between the conversation and the composer: an error that stopped a message shows under the composer's bar. Planning shows the commit's subject, the spec's changes and the proposed tasks; AI edit shows the `.fact/` diff. The server side is in [interactive sessions](interactive-sessions.md) and [planning](planning.md).

A message sent shows at once, with the turn as "Thinking…" and its seconds, before the API answers. The turn names only a real wait (a runner slot, the workspace, the draft: `lib/session-phase.ts`) and streams live in the place its recorded reply then takes. What the agent asks shows as a card in the composer every chat uses (`plan/question-card`, its state in `plan/use-questions`): the open questions come with the session, or with the conversation's last message when no run is open, and the answers picked so far live in the page until the last one sends them all. The conversation shows an answer message from its stored `answers`, each under its question.

In a planning chat, a message starting with `/` opens the command menu above the field: the project's home repository's commands (`GET /projects/{project}/commands`), which a chat of that repository and harness last reported, so it shows before a new chat's first message too. AI edit, a gate's chat and a chat on results have none. A turn that ran a command (`/compact`, or one a chat does not offer) shows its text as a notice row, not a reply ([interactive sessions](interactive-sessions.md), Commands).

Every change to a proposed task stores the whole proposal at once, and the planner hears of it on its next turn. Commit plan is on only while the session may commit, no message was sent since it was read and its last commit did not fail. It commits at once, and reads Update task when the plan only updates the chat's own task (`onlyUpdates`, `lib/proposal.ts`). A proposal holding an `answer` and no plan shows the answer as the panel (`TaskAnswerPanel`), its instructions as formatted text with Edit (`plan/answer-text.tsx`), and the composer's Reschedule, Done or Drop in Commit plan's place sends it through the card's routes (`plan/task-answer.tsx`, `plan/use-answer.ts`), as a row of the conversation; with a plan, its edited instructions are stored in the proposal and Commit plan gives it. An edit the person made outlives the agent's next proposal, until Use the agent's version (`plan/use-stored-answer.ts`); a held task's chat with nothing proposed has no panel and no Commit plan. Commit plan, Open PR and a gate's answer are a row of the conversation (`ActionRow`, `plan/use-action-rows.tsx`) at the time they started, with their steps from `SessionStatus.action` or, after a reload or once the run ended, the run's `action` output (`lib/session-action.ts`); fact's own message saying how the commit ended is left out of the conversation, as the row says it. While one runs, the composer's field and buttons are off. A failed one says why in the row, with Try again while the session holds the failure (`commit_error`), which retries the same commit; a refused click is a failed row at the end.

The model picker (`ModelPicker`) sits after Discard and Pause when the planning step offers choices, read from `GET /runs/{id}/chat/choices` (a new chat's from `GET /projects/{project}/chat-choices`). A pick is kept on the page and sent with each message from the next on, the first one included; a new chat starts on the default, the first choice a runner pool can run. When no pool can run any, Send is off and the composer says what is missing (`blocked`). AI edit, a gate's chat and a chat on results read no choices and show no picker.

After the run ended, a draft keeps its composer, where Send resumes the session. A committed session keeps it too, "Ask for a follow-up…", with New chat: Send starts a new session from it and opens it. A discarded session task keeps it as well, and Send continues it. No ended chat starts without a message. A task created by a plan links the session that planned it.

An AI edit opens at `chats/edit`, which goes to the edit's own key once it has one: every link to it works before an edit exists. At its key the page reads that task's edit (`GET /projects/{project}/edit?key=`), so it still shows once its PR merged or closed. The hints of its run refresh the page ([live updates](web-app.md#live-updates)). Once its PR is open the conversation ends with the PR's card (`PrCard`), Review PR its main action, and the composer offers Send alone, which starts a new session on the PR's branch; once the PR merged or closed, New AI edit alone. Chats keeps it listed, In review, until then.

A gate's chat starts with what the run asks (`gate-chat/asked-row.tsx`). Once the agent proposes an answer, the panel shows it (`gate-chat/answer-panel.tsx`) and the composer's buttons send it (`gate-chat/gate-buttons.tsx`, `gate-send.ts`), named as on the gate's card (`lib/answer-words.ts`): the card's one button, a choice's two with the recommended one primary, or Stop the run, which is the run's Stop with the panel's text as its reason. They are off while the agent's question is open. On a narrow window the Answer tab has them too. The person's edit is kept above the session (`AnswerDraft`), so it outlives a pause and the new run that follows. With no proposal there is no panel and no switch. The chat has no Discard and no commit until the agent drafts a plan. The hints of its run refresh the page too. Once its session ended while the gate waits, its composer stays, and Send starts a new run with the message; Discard draft is beside it when the session left a plan.

Once its proposal has a task or its work branch a spec change, the page is planning's (`gate-plan.tsx`, the `gate_plan` variant): the Spec and Tasks panel, Discard, and Commit plan. What the commit does names the gated run's task. When the task goes on, the gate's answer is above the tabs; when it waits, its next run's instructions are. An edit of either is stored in the proposal, and Commit plan waits for it (`use-stored-answer.ts`, which planning's answer uses too).

## Insights

Insights picks its dashboard in a sidebar: the project's overview, or one workflow's, over 7, 30 or 90 whole UTC days. A workflow named in the address stays listed once it is no longer defined. What each number counts is in [insights](insights.md).

Every count with runs behind it links to exactly those runs, through one link component, so a number and its list use the same filters.

Picking a workflow version limits the numbers, the graph, the stages and the versions table to it. The charts keep the whole window and highlight its days. Changes compare with the previous window, or with the previous version when one is picked; where there is nothing to compare with, the page says why.

A day's cost band leaves out the runs whose cost is unknown and marks the day.

Picking a stage opens its time and cost day by day, its attempts and its 5 newest failures. The open stage is in the address (`?stage=`), so a link or the browser's Back opens it again.

On a narrow window the views are behind one button, and a stage opens full screen in the dashboard's place, with Back in the header. The dashboard stays mounted behind it, hidden, and opening a stage adds a history entry marked `listBehind`, as a run's step does. Opened from a link, Back goes to the dashboard with its workflow, version and range (`BackTo.search`). Tables and the stage graph scroll or pan in their own box.

## Improve

Improve holds Benchmarks, Comparisons, Experiments and Scorers ([experiments and benchmarks](experiments-and-benchmarks.md)). Every reader sees it, with the actions off.

A benchmark's history (`lib/benchmark-history.ts`) names everything that changed before each version: the config, fact, the harness's version and the served model. Its runs show their pool when the project has several.

An experiment compares every variant with its default arm (`lib/arm-change.ts`). It shows "too few runs" while either arm has fewer than 5 exposed runs, and "no clear change" while their 90% intervals overlap, because the difference may be chance. The share of runs that succeeded has a Wilson interval, worked out in the browser.

**New comparison** is a page of its own, `improve/new-comparison`, not under `improve/comparisons/`, whose next level is an id. `?experiment=` opens it with that experiment chosen (Compare on its page), and `?from=<id>` filled in as a comparison was (Compare again), less the setups whose variant or pool is no longer declared and the tasks deleted since. Its setups (`lib/comparison-setups.ts`) are rows of a variant and a pool, one marked as the reference. They open as the experiment's default and variants, all on the pool of the highest priority, or with no experiment as the default on each pool. A project with one pool shows no pool in Improve, nor in Run on a task's form, whose pool is otherwise By priority until one is picked. A comparison with no experiment is called Runner pools. No task is ticked for the person. Its total and the number on Start are `comparison-preview`'s, asked again 300 ms after the last change, and Start is off until they answer what the form says. A past task picked in its search is added to the benchmarks at once, and stays there if the comparison is never started. One that is a benchmark already is only ticked.

**A comparison's page** (`improve/comparison-*.tsx`) shows a change over every task only once the API says the runs tell it from chance (`clear`), and "too few runs" while the setup or the reference has fewer than 5 ended runs. A pool all its setups share is named once in the header. It says when two setups of one pool ran mostly on different machines. Its report's section says how many runs are left to score before the report, or that it is being written. One stopped or ended early has Analyze. Per task it marks no change as unclear, as the few runs of one task could never tell it from chance; "too few runs" still takes the place of all of them. Compare again is off once the experiment, a variant, a pool or one of its tasks is gone, and says which.

**Add to benchmarks**, behind `⋯` on a task's and a run's page, copies the task as Add task does and opens the benchmark task. It shows only when the task's or the run's read says `can_benchmark` ([which tasks](experiments-and-benchmarks.md#benchmarks)): never disabled, and the web holds no rule of its own.

**Chat**, on a comparison's, an experiment's and a benchmark task's page, opens the subject's open [chat on results](builtin-workflows.md#a-chat-on-results), or starts it. A comparison's report has its next steps as buttons, the recommended one first and primary; they and an experiment's Ship and Drop open that chat with their request sent. A comparison of pools alone offers only Run more, when its report recommends it. Ship, Try on live runs and Drop are off for who is no admin, with the reason. Ship on an experiment asks which variant to keep first, when there are several, wherever it then runs. The chat's page (`web/src/components/results-chat/`) shows no panel until the agent proposes an ending. Then the panel holds its text and the composer's main button takes it, named with the runs it starts. Once an ending changes `.fact/`, the panel and the button are AI edit's. A chat whose ending started runs is over and has no composer.

New experiment and New scorer end in AI edit, so they are an admin's. In fact, the click starts the edit ([Starting a chat](#starting-a-chat)).

A scorer's page keeps the score shown and the order of its runs in the URL (`lib/scorer-search.ts`), each left out at its default: the score named as the scorer, else the first by name, and the latest runs first. While the scorer is `held` it shows its task's own Needs you card, read from the task, since that task is in no list.

A benchmark task, a comparison, New comparison, an experiment and a scorer give `Page` a `header` of their own instead of a title. On a narrow window they are detail pages, without the sidebar, with Back to their list in the header.

## Settings

Settings starts with what an admin operates, runners and repositories, then shows a little of the project's config, read-only, because it is code in the home's `.fact/`. The header says so, and edits `.fact/project.yaml` on GitHub or starts AI edit. A config fact cannot read shows its error.

In fact, AI edit's button starts the project's edit, or opens the one it has, going, a draft or in review. With the person's agent it gives a prompt and touches no edit.

Each repository is a row (`settings/repositories-section`), joined by name from the project, its setup checks and the confirmations waiting. One that needs something starts open. Confirm is on only for someone GitHub says is an admin of that repository.

The repository setup checklist is advice, read from GitHub, with a sync of the task repository's labels.

### Runners

The Runners section lists the project's pools, the highest priority first, each with its priority and its cap when set, its runners and the tokens waiting for one. How a pool and its tokens work is in [runner pools](runner-pools.md) and [runner credentials](runner-access.md). A person's pause has no timer: it lasts until someone resumes. fact's own, for a [machine not set up for its work](runner-pools.md#runner-configuration-errors), shows what the machine lacks and how to fix it.

While the project is [quiet](scheduler.md#a-quiet-project), its runners show as Idle whatever their last heartbeat said, with a line saying why, and their rows offer no reconnecting.

Opening any page of a quiet project catches it up from GitHub, for a person who may write to it (`web/src/api/catch-up.ts`, from the project's layout).

Connect a runner (`components/runners/connect-runner.tsx`) shows the steps of the factory it is on, as `GET /api/v1/version` says in `local_factory`. On a hosted one (`hosted-steps.tsx`) it asks where the runner will run and gives the steps for it, a Linux server's setup with `sudo` included. On a local one (`local-steps.tsx`) there are two: the `uv run fact runner join --dev` command and the wait. A disconnected runner's row names `uv run fact dev` there, in place of `fact runner start`.

It makes a pool token when it opens and shows it once, inside the command to join. The rest is asked in the terminal ([setting up a runner](runner-setup.md#joining-and-leaving-a-pool)). It turns to Connected when the first heartbeat arrives, then says whether the project is loading on the runner, or why it does not run there (`components/runners/runner-waiting.tsx`).

The server's block is one `&&` list with `sudo` on each command. Why: the shell reads the list whole before running it, so a password prompt cannot swallow the pasted lines after it, and a failure stops the rest. The account's name is checked before it enters a command.

### Danger zone

Pause or resume the project, make it public or private, delete it. Making it public and deleting it each explain what happens and need the project's name typed. Deleting is off while runs are open, with Pause offered instead.

## Projects and New project

The projects page is one table sorted by what needs you, with a search and filters by state. What needs you is counted by the API (`GET /needs-you-counts`), one per task as the Inbox groups them; the rest comes from one read of every project's activity. The state filter and the order are in the address (`?state=paused&sort=cost`, `lib/projects-search.ts`). The order is picked in the Filters sheet below 1024 px, where the projects are a list; on a wide window a column header sorts instead.

New project offers the repositories fact's GitHub App reaches. It asks where the tasks come from only when the repository has no `.fact/project.yaml`, and never where they run, which Connect a runner settles.

The list of reachable repositories is read again whenever the page gets the focus, so a repository the App was just installed on shows up on coming back from GitHub. Every link to the App's `install_url` carries the page it is on, path and search, in GitHub's `state` (`lib/github-install.ts`). GitHub returns to the App's Setup URL, `/github/installed` (`routes/github-installed.tsx`), which renders nothing: it marks the reachable repositories stale and replaces itself with `state` when that is a path of the app (it starts with `/`, not `//` or `/\`, and keeps the page's origin), or with `/` otherwise, such as after a change made on GitHub. It ignores the `installation_id` and `setup_action` GitHub adds: anyone can write them, and the API reads the App's real access itself. The picker tells an empty list (the App reaches no repository the person is an admin of, with the App's install link) from a filter that matches nothing. A repository that is already a project's home cannot be picked and links to that project. Before a project of one's own, an empty list gives way to the four steps to a first project (`components/projects/first-steps.tsx`), the first with **Install the GitHub App**.

An onboarding project opens on its setup (`routes/onboarding.tsx`) until it is live: a checklist (`components/onboarding/onboarding-steps.tsx`) whose config step gives the prompt for the person's own agent (`agent-prompt/agent-prompt.tsx`, its text in `onboarding/setup-prompt.ts`) and Check again, without webhooks or when fact could not read the home. A push's project hint refetches it, and once live it opens on Connect a runner (`runner-step.tsx`) and stays open on it. Until it is live, an admin can **Abandon** it, which deletes the project as Delete project does and opens the user's Home.

## API tokens

`/account/api-tokens` (`routes/api-tokens.tsx`) is a person's own [API tokens](auth.md#api-tokens): a `DataTable` of name, access (Read, or Read and write, with an Admin tag), expiry and last use, or an `Empty` before the first. Revoke asks to confirm (`ConfirmDialog`); an expired token shows Expired and Remove, which revokes it without asking. Create token (`components/account/create-api-token.tsx`) asks a name, Read or Read and write, Admin only when the API offers it (`admin_offered`), and 30 days, 90 days or 1 year; the same dialog then shows the token once, in a `CopyBox`.

## Admin

Admin is for factory admins: Invite beta-tester, where the factory can invite, and the Danger zone, which `/admin` opens, framed as a project's: a row halts or releases the factory, another stops all open runs. Halting and releasing each ask for a reason, as does stopping all open runs. Nothing there is deleted, so nothing asks for a confirmation.
