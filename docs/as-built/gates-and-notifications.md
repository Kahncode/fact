# Gates and notifications

How a run stops to ask a person, how the API reaches a running workflow, and how the inbox's notifications are sent and
resolved. How an agent's question is asked on the task, and how an instruction reaches a session, is in [Agent
sessions](agent-sessions.md). How notifications show in the UI is in [Web pages](web-pages.md).

## Handlers

`fact.core.gates` holds the names and models of every handler of a running workflow, so the API calls them by name and
never imports `fact.sdk`. Why: [The activity contract is by name](../adr/2026-11-25-activity-contract-by-name.md).

| Handler | Temporal primitive | What it does |
| --- | --- | --- |
| `answer_gate` | update | answers an open gate (`GateAnswer`) |
| `send_message` | update | a person's action in an [interactive session](interactive-sessions.md) |
| `status` | query | the workflow's own view (`WorkflowStatus`) |
| `instruct` | signal | an instruction with its author and time |
| `slot_granted` | signal | the scheduler gave the run the slot it asked for, in the pool it names |
| `github_event` | signal | a webhook delivery about a PR or issue: a wait on it polls at once |

The `status` query returns the latest stage and attempt, the open gate, why the run waits without a gate (`waiting`),
the outcome of every step that ended, and every instruction with whether it is queued or delivered, how and to which
step. With several open gates it shows the latest.

## Gates

A workflow opens a gate with `self.gate(stage, details)` and gets the person's `GateAnswer` back: `approve` or `reject`,
a note of at most 4,000 characters, and optional `data`. A gate's step has executor `gate` in the stage it names, and
its id is `<stage>-<attempt>`, so it is unique in the run however many gates share a stage.

A gate waits on workflow state alone, with no timer and no activity. It costs nothing while open and survives worker
restarts. A deadline belongs to whoever opens the gate.

A gate is a long wait: the run gives back its slot and its workspace first ([Run lifecycle](run-lifecycle.md)).

The validator of `answer_gate` refuses a gate that is unknown or already closed, naming the open gates or the answer
given. A refusal never enters the workflow's history, so a wrong or late answer comes back to its caller as an error
instead of doing nothing silently.

In a dry run no gate opens: needing a person ends the run `needs_human`.

### Recording a gate

`record_gate_opened` creates the gate's step, marks it `waiting` and moves the run to `waiting`. `record_gate_answered`
finishes the step, `passed` for approve and `needs_human` for reject, and moves the run back to `running`. A finished
gate step, or the end of its run other than `failed`, closes the gate's chat, stops its run and discards a plan it did
not commit ([a gate's chat](gate-and-results-chats.md#how-a-gates-chat-ends)). Both activities are idempotent, and the
second creates the step if the first was not recorded.

Recording is best effort: a failure logs a warning and the gate still holds the run. The answer lives in workflow state,
so an API outage costs the UI a step row and neither holds nor fails the run.

A gate step's whole wall time counts as human wait (`wait_seconds`), so its machine time is zero. Opened and answered
times are workflow time, which replay reproduces, so a slow or retried recording does not change the recorded wait.

Opening a gate reports `gate_opened` to the task's source, and answering the last open one reports `gate_answered`
([Task sources](task-sources.md)).

### What a gate asks

The gate's `details` say what it needs, and the API reads it back from the gate's step. It is never stored on the
notification.

Their known keys are the fields of `GateDetails` (`core/src/fact/core/gate_details.py`), which the SDK writes and the
API reads with `gate_details(step.outputs)`. A project's gate may add its own keys. A known key given in another shape
is stored as given and read as absent, so a gate with a malformed `human_need` is a choice.

- `human_need: action`: work only a person can do, then Done.
- `human_need: instruction`: a decision or information, as the answer to a question. The question may offer `options`, 2
  to 4 of the chats' own (`fact.core.chat_questions.ChatQuestionOption`). The API returns them beside the `human_need`,
  the card lists them, and the issue's comment and the gate's chat number them. Options the card could not show (a
  single one, two with one label, two recommended) are written into the question's text instead, so what the agent wrote
  is never lost.
- `human_need: retry`: checks out of fixes. The buttons are Try again, with optional instructions, and Stop, which is
  the run page's Stop, so the run ends `stopped`.
- No `human_need`: a choice. The buttons are Approve and Decline, or the names the workflow gives with `self.gate(...,
  approve="Deploy", decline="Don't deploy")`.

`retry` exists because Approve and Reject say nothing true where nothing is approved, and because an instruction gate
requires an answer, while a person who only wants another try has nothing to say. It is fact's own need: an agent's
answer schema offers only `action` and `instruction`.

### A run that fails with a gate open

The question outlives the run ([spec](../spec/asking-a-person.md#a-run-that-fails-while-it-asks)). The unresolved
`gate_waiting` is the open question; no other row keeps it (`fact.api.failed_questions`). The gate's step stays
`waiting`, even once answered, as the run never took an answer: a failed run with such a step is known to have failed
asking.

In the workflow (`fact.sdk.lifecycle`), once `steps()` ended, `answer_gate` refuses every answer, which would be taken
and lost. A failed end with a gate not recorded as answered reports `failed_asking` to the task, before the end is
recorded, and sends no `run_failed`. A gate answered in the seconds the run was failing counts as open: nothing recorded
the answer, so it is asked again.

`POST gates/{gate_id}` on such a run sends nothing to Temporal (`fact.api.routers.failed_gates`). It settles the task's
open chat as a release does, then, in one transaction:

1. resolves the `gate_waiting`: the answer that resolved it is the one that counts, and any other gets a 409, as does
   one after the task was released;
2. stores the question, whole, with the answer as a [pending instruction](task-holds.md#instructions-for-the-next-run),
   and the decision and note on the gate's step, for the run's page. The question is wrapped as data
   (`untrusted_block`), since the failed run wrote it and an instruction reads as the person's own words;
3. removes `fact:needs-human`. A tracker that refuses rolls the rest back, and the question stays open.

The note's limit is checked alone, before the question is added, so a long question never makes a permitted answer too
long.

The card is the same one, without Stop, since its run is finished.

## Routes

All are under `/api/v1/runs/{id}`.

| Route | What it does |
| --- | --- |
| `POST gates/{gate_id}` | `decision`, `note`, optional `data`: runs `answer_gate`, or answers [a failed run's question](#a-run-that-fails-with-a-gate-open) |
| `POST instructions` | `text`, at most 8,000 characters and not blank: signals `instruct` with the signed-in person as author |
| `GET status` | the `status` query |
| `POST stop` | `reason`, at most 4,000 characters; `force` |

Answering a gate, giving an instruction, acting in a session and stopping each add one to the run's `human_touches`,
with one SQL `UPDATE` after the call succeeded. A refusal is not a touch, since nothing reached the run, and two people
acting at once both count.

`POST stop` cancels the workflow with the reason and answers 202: accepted, not done. The run's own worker version
handles the cancellation ([Run lifecycle](run-lifecycle.md)). It answers 409 when the run has ended.

With `force` the API terminates the workflow instead, which needs no worker. It holds the task (not a planning run's or
a dry run's) and records the run `stopped` itself, at once. There is no handoff note, and the workspace stays on disk.

An update or a query needs a worker of the workflow, so each call gives up after 8 s rather than wait for Temporal's own
deadline.

- 404: the run is unknown.
- 409: the validator refused (its message is the detail), or the workflow is no longer running in Temporal. A finished
  workflow is a state conflict, not a failure of Temporal.
- 503: no worker answered within 8 s.
- 502: any other Temporal error, or a query that failed.

## Sending notifications

A run notifies through the `notify` control activity (`fact.sdk.notifications`): the framework for its own types, and a
workflow with `self.notify(title, body, ...)`, always a `step_notice` ([Workflows](workflows.md#notifications)). It is
best effort: a failed notification logs a warning and never fails or holds a run. It is not recorded as a step, since it
is bookkeeping no reviewer inspects.

`POST /api/v1/notifications` is idempotent on `dedupe_key`: 201 for a new key, 200 with the existing notification
unchanged for a known one, also when another request wins the race. A run's key is `<run id>:<state>`, such as `<run
id>:gate:<gate id>`, or the notification type when no key is given.

The key carries the run's state, so an activity retry, a replay or a second call in the same state cannot repeat a
notification. Returning the existing row rather than a 409 makes a repeat a success that no caller handles specially.

A notification belongs to its run's project, else to the `project` named, else to none. Its severity is its notification
type's default unless the sender gives one. Title and key hold at most 300 characters.

The titles of the framework's own notifications are written in one place, `fact.core.notification_titles`: the task's
title (its key when it has none), then what happened or what is needed. A gate's follows its `human_need`. Why a task is
held and why PRs need a review are also recorded apart, by the sender, in `held_reason` and `review_reasons`, for the
web to show, and the step a `secret_scrubbed` came from in `step_id`, for its run link to open. The API derives
`gate_id` (from the key) and `informs` (from the type). The web parses none of these five out of a sentence or a key, so
a title or a body can be reworded freely.

### Notification types

| Notification type | Default severity | Sent when |
| --- | --- | --- |
| `gate_waiting` | warning | a gate opens, once per gate; its body is the gate's summary alone |
| `prs_ready` | info | a change set needs a review, once per review round; also when a run ends `succeeded` with its change set open |
| `deployment_approval` | warning | an approval is held until a person approves a deployment ([change sets](change-sets.md#deployment-approvals)) |
| `run_failed` | error | a run ends `failed` or `needs_human`, but not `failed` with a gate open |
| `task_held` | warning | a task is held for a person (below) |
| `chat_open` | warning | a chat nobody wrote in for 24 hours keeps a ready task from starting |
| `task_filed` | info | a run filed its [follow-ups](planning.md#follow-ups) as an idea |
| `step_notice` | info | a workflow tells a person something: `self.notify`, or a `Script` step's `notify` event |
| `secret_scrubbed` | warning | a secret was scrubbed from a post, or betterleaks found one in pushed commits; `error` when fact holds the secret |
| `error` | error | a project version or the factory's setup was refused, or a project's config cannot be read |
| `no_runner`, `runner_problem`, `pool_paused`, `budget_reached`, `project_paused`, `sign_ins_differ`, `default_branch_red` | by case | [project problems](project-problems.md), kept from state and in no Inbox |
| `budget_warning` | warning | a project's spend of the day reaches 80% of its daily budget, once a day ([runner pools](runner-pools.md#daily-budget)) |

The framework's lifecycle sends `run_failed` and the `prs_ready` of a change set left open ([Run
lifecycle](run-lifecycle.md#the-run-end-notification)). A good end sends nothing unless its workflow does.

A `step_notice` alone may carry an `icon` and a `chat` (`fact.core.notices`), stored beside its severity; the API
refuses them on any other type (422).

The wait for a review is not a gate, so it sends `prs_ready` and no `gate_waiting`.

### `task_held`

A run end that holds its task sends one `task_held`, keyed `<run id>:held`. A stopped run holds the task and sends
nothing: the person who stopped it knows. A task held with no run gets one too ([Task holds](task-holds.md)).

Its `human_need` is `instruction` when a run's end or the failure cap held the task, and `action` when it has no run.

### `chat_open`

A ready task whose chat is open waits for it ([Task holds](task-holds.md#a-chat-open-on-a-ready-task)). Each sync
pass's sweep sends one `chat_open` for such a chat once the chat's last message is 24 hours old
(`fact.api.chat_open_notifications.notify_open_chats`), keyed
`chat_open:<task key>:<message id>[:<run id>]`, the run being the task's last work run, if any: once per message and
work run. So it is sent again 24 hours after a later message, and by the next sweep when the chat holds the task once
more after a run that did not finish it, as that run's start resolved the earlier one. It reads only the
open chats on open tasks: the last planning run of each task no work run goes on, joined to the task's
mirror row, never every run or message.

Its card (`web/src/components/needs-you/chat-open.tsx`) has Open chat and Discard chat, which asks to confirm, then
discards the draft (`POST .../draft/discard`), so the task can start.

## The inbox

`GET /api/v1/notifications` lists the unresolved notifications, newest first. `resolved=true` lists the resolved ones
and `resolved=all` every one. `project`, `notification_type`, `severity` and `unread=true` narrow the list. A [project's
problem](project-problems.md#stored-as-notifications) is stored as a notification but is in no list, count or single
read here, resolved ones included.

A page holds 100 items by default and at most 500 (`limit`, `offset`). The Inbox page and Home read
[rows](#the-inboxs-rows) instead. The answer's `count` is how many match the same filters over every page; `limit=0`
returns the count alone, for the badge.

`GET /api/v1/needs-you-counts` counts the tasks that need the person in each project their pages list, for the open
project switcher's rows, the project's Inbox tab, the bottom bar, Home and the Projects page. A task counts once however
many unresolved notifications ask about it, and those that only inform do not count. A project where nothing does is
left out.

A person sees the notifications of their own projects, and a factory admin also those about no project. One project's
[rows](#the-inboxs-rows) and one item of it (`GET /projects/{project}/notifications/{id}`) are project reads, so a
viewer, and anyone on a public project, reads them too.

`GET /notifications/{id}` returns one whatever the filters, which is what an inbox link opens.

`POST /notifications/{id}/read` stamps `read_at` once. Read belongs to the item, not to the person, so marking is a
write: a viewer gets 403.

### The Inbox's rows

`GET /api/v1/projects/{project}/inbox`, and `GET /api/v1/inbox` across the viewer's projects, give what the Inbox page
and Home list: a page of rows (30 by default, `limit`, `offset`), how many the list has, and how many open rows each
filter has. Who sees what is the lists' above. The query is `fact.api.inbox_rows`; the database groups, filters,
searches, orders, counts and pages, so the API reads one page's rows whatever the list holds. The database goes through
the open notifications the viewer sees, and through the resolved ones only with `resolved=true`.

- **A row** is a task's open notifications; a notification without a task goes with its run's, else alone. Its newest
  item is the one it shows and the one its filter follows. `resolved=true` adds the rows of tasks with nothing open.
- **The order** is the items about no project, then the open rows by priority (or `sort=newest`), then the resolved
  ones, newest first. A row whose task the mirror does not hold comes after every priority.
- **The search** (`q`) looks for each word in the row's task key and title and in its newest item's title. The counts
  follow it, whatever `filter` is chosen.
- **`asks=true`** keeps only the notifications that ask something of a person, every type but the informational ones,
  before the grouping: a task whose question is followed by news is still a row, showing the question. The total and the
  counts are of those rows. The items about no project then take their place in the order like any other. Home reads its
  first 5 rows this way. Why no Factory group there: Home's short list has no such section, and an urgent task comes
  first.
- **`item`** leaves only the row that holds that notification, so the page knows whether the list has an item it has not
  loaded.

A gate's need is read from its gate step's JSON (`outputs.details.human_need`), found by the run and the gate id its
notification's key holds. Why not a column on the notification: the step is where the need is recorded and where the
card reads it (`fact.api.human_needs`), so the filter and the card cannot disagree, and the items sent before need
nothing. Only a row's newest item is looked up, through the index on the steps' run.

## On a device

A person's browser that turned on [Notify this device](web-app.md#notify-this-device) holds two notifications at most of
what waits on them: one for the chats, one for everything else. The code is `fact.api.push`; the rules are the spec's
([On a device](../spec/notifications.md#on-a-device)).

**What waits** is one function over the state, `waiting.waiting_on`. It reads the unresolved notifications of the types
in `push_checks.ASKING_TYPES`, the projects with a [problem to fix](project-problems.md#homes-row), and the open chats
the person wrote in where the agent spoke last (`waiting_chats`). All only in the projects listed for the person where
they are at least a member; a factory admin also has the [internal projects](auth.md) and the notifications about no
project.

A project's problems are one thing, as on Home: the most severe one's headline, opening the project. The device
remembers each of them, so a new one alerts again and one that passes does not.

**What a chat asks** (your turn, ready to commit, ready for PR) only its workflow knows, so a delivery asks it before it
decides (`chat_states.reply_state`). A reply is recorded before its turn ends, so a plan its agent called complete
already reads ready to commit. A chat with a `.fact/` change reads your turn until its check passed, as nothing knows
sooner. A chat that goes on by itself after its reply, such as while it commits, waits on no one.

No reply, question or error is read for a notification: a title says which thing waits, and for what.

No pause is sent, whoever or whatever set it, nor `budget_warning` and `chat_open`.

**When to look** is a `push_checks` row, written by a session hook in the transaction of what happened
(`push_checks.listen`): a minute after a notification is created, at once when it is resolved or when a chat gets a
message. A bulk `UPDATE` bypasses the hook, so its caller names the projects with `push_checks.check_now`. Two things do
the checks due (`delivery.deliver`):

- a background task of the request that recorded a chat's message;
- the foreman, which looks every 5 seconds and calls `POST /push/deliveries` when one is due.

Why the foreman: the API has no timers, and a row outlives a restart of either. Each project's pass also asks for a
check of the project's people, for what no event told, such as a role lost.

**What a device is sent** compares what waits with the device's row (`decision.decide`), for each group alone. The group
of a thing is told by its key: a chat's starts with `chat:`.

- `known` is what it needs no alert for any more, and `shown` what its notifications count.
- Something new alerts, with everything of its group that waits. An item counts as new only once it waited a minute.
- Something new the person has before them (fact in use, or the chat in view) becomes `known` without a send. So it does
  not alert later either, and the next notification counts it.
- What waits already when a browser is turned on is `known` from the start: the person is looking at fact.
- When something shown is dealt with, its group's notification is updated without an alert, or closed at zero.

**Which device first.** `last_uses` holds the browser each person last used fact in, by an id the browser makes and
keeps, and a device's row holds its browser's. That device is decided as above, and the person's others 5 minutes later
(`decision.OTHERS_WAIT`). That moment is a `push_checks` row of the person (`delivery._look_again`), so a restart of the
API loses none. When no device of theirs has that browser, all are decided at once.

**The cards** are `GET /account/ready-chats`: the same chats, each with whether it shows a card in the browser that
asks. It does while the person uses fact, with the chat in view nowhere: exactly when no device is notified of it. The
browser is that of the view last used among those in use now (`delivery.in_view`), never the one of `last_uses`: that
one may have left fact while another is still in use, and the reply would then be neither a card nor a notification. A
reply publishes a `chat` hint on `/stream`, which the `notifications` topic carries to every page. The page's side is in
[web-app.md](web-app.md#the-cards-of-chats-that-are-ready).

**What is in view** is what each tab last said (`open_views`, `web/src/lib/in-view.ts`). A tab sends one word at a time,
only its latest, because two requests at once could be stored in either order and an opened chat be taken as not in
view.

**Sent once.** The new state is written before the send, and only over the state it was decided from (`version`), so of
two deliveries at once one sends. The other asks for a check again. A send that fails puts its group's state back. When
the push service was out of reach or busy (429, 5xx), it also asks for a check later, 1 minute after the first failure
and up to an hour apart; any other refusal waits for the person's next check. A subscription the push service says is
gone (404, 410) is deleted, and the person's other devices are looked at again at once. No failure reaches the request
that caused it.

**Web Push** (`web_push.py`) is the standard one: the message encrypted for the browser (RFC 8291), the request signed
with the factory's key pair (VAPID). The pair is derived from the secret that signs sessions, with a label of its own,
and is never stored or logged. A factory with no such secret notifies no device. Only the push services of the known
browsers are accepted as an endpoint (Google, Mozilla, Apple, Microsoft). Why: the API posts to that address, so a free
choice would let a person make it call anything.

**Someone else's device** cannot be read or changed: every route is under `/account` and filters on the signed-in person
(`routers/push.py`). A browser belongs to whoever last turned it on there.

## Automatic resolution

The API resolves a notification in the transaction that records the event which makes it moot
(`fact.api.notification_resolve`). A gate is answered, or a PR merged, in more than one place; the API's record is the
one place that sees every cause.

Nobody resolves a notification by hand, and no route does it: what asks a person for something leaves the inbox only
once it is done.

Each rule fires on the change of state, not on a state recorded again, and stamps only unresolved rows.

| Notification type | Resolved when |
| --- | --- |
| `gate_waiting` | its gate step finishes, or its run ends other than `failed`. A failed run's: it is answered, or what resolves a `task_held` happens |
| `prs_ready` | its review round ends on an approval, a change request, a merge or a close (a Comment review leaves it open), or the change set is recorded `merged` or `closed` |
| `deployment_approval` | its job finishes, its PR merges or closes or its head moves, a newer one for the PR arrives, its run ends, or the change set is recorded `merged` or `closed` |
| `run_failed` | read, its run ends `stopped`, or a later run of the task is created (not a planning run) |
| `task_held` | the task loses `fact:needs-human` or closes, or a later run of it is created (a planning run's start resolves none); one without a run also once a run of the task sends its own |
| `chat_open` | a message is recorded in a run of the task, a run of it is created, its planning run succeeds, its draft is discarded, ended or settled by an answer on the task, or the sweep finds the chat settled or the task no longer ready |
| `task_filed` | read, its task turns `fact:ready` or closes, or a run of it is created |
| `step_notice`, `secret_scrubbed`, `budget_warning` | read |
| `error` | the worker that sent it sees its cause pass, or a newer refusal of the same project arrives |
| project problems | their cause passes |

Reading resolves the types that only inform (`INFORMATIONAL_NOTIFICATION_TYPES`). A failed run is one of them because it
asks for nothing: the scheduler retries it, and the run that reaches the failure cap or needs a person also sends a
`task_held`, whose card holds the actions.

A run that ended with its change set open records nothing more. A `pull_request` `closed` webhook for one of its PRs
records the end at once, and the task sync's pass is the backstop; both read its PRs through the same code and record
the end once none is open, which resolves its `prs_ready` ([Change sets](change-sets.md)).

Each task sync pass also sweeps its project from state alone, for what an event missed: held tasks released (their
failed run's question with them), failures of closed tasks, answered or ended reviews, triaged tasks, and chats settled
or whose task is no longer ready. It never touches the `gate_waiting` of a run going.

### Refusals

Only a worker resolves the refusals it sent, through routes as narrow as that: the service's for `error` refusals alone,
a runner's for its own ([Project problems](project-problems.md)).

A factory problem or an access refusal sent again after it was resolved reopens the same notification, since its key
names where and why.
