# Inbox and the Needs you card

The Inbox lists every unresolved notification but a [project problem](project-problems.md)'s, which the project's banner shows, and the Needs you card is where a person acts on one. What sends a notification and what resolves it is in [notifications.md](notifications.md).

## Inbox

The Inbox is one view filtered by scope: a project's Inbox tab, and Home's Inbox across projects ([ui-home.md](ui-home.md#homes-inbox)), later an organization's. It keeps what a task or a run asks or tells; a project's problems are in its banner, and those to fix are a row in Home's Inbox; drafts of chats wait in [Chats](ui-chats.md).

It is a quiet list beside a framed pane, side by side from 1024 px.

Its tab shows how many tasks need you: a project's Inbox tab the project's, and Home's Inbox tab every project's, the same as the inbox icon in the header.

### The list

There is one list of everything unresolved, one row per task. A row shows:

- its icon on a tinted square: what the item needs from a person, else its notification type's icon;
- the task's title, over the need's or notification type's name and what it asks, muted;
- its priority and its age;
- in Home's Inbox, its project.

What waits on a person shows one of two needs:

- **Needs human action**, a raised hand (never the pause icon, which is for pauses);
- **Needs instruction**, a question mark.

A failed run's icon is muted, as it only informs.

Filters, each with its count:

| Filter | Holds |
| --- | --- |
| All | Everything open |
| Needs human action | An agent's action gate, a deployment to approve, and a hold no run made |
| Needs instruction | An agent's question, a hold after a run's end, checks out of fixes, and a gate that names no need |
| Reviews | PRs to review |
| Errors | Every other error: a failed run, a refused project version, a factory problem |
| Warnings | Every other warning: a scrubbed secret, a chat that keeps a task from starting |
| Info | Everything else: a task a run filed (an idea), what a workflow tells |

Each row is under exactly one filter besides All, so their counts add up to All's. The last three go by the notification's [severity](notifications.md).

Why severity only sorts what waits on no answer: a gate is a warning and a review is info, so by severity alone what a person must do would be mixed with news.

The list is sorted by priority or by newest. The **Resolved** switch adds the resolved items, dimmed, below the open ones.

The filters, the sort and the switch are in the left sidebar, under Show, Sort by and Include, in a project's Inbox and in Home's.

The search, the filter, the sort and the switch are in the URL.

The list loads its next rows as you scroll to the end, the resolved rows included. No row is ever left out: the server groups, filters, sorts, counts and pages, 30 rows at a time, as for [Tasks](ui-tasks.md).

Why: a list cut at its newest notifications hides an old urgent task from the sort by priority, and its counts miss it. Counted by the server, a count is exact, so none reads "100+".

### Search

A search field finds a task's row in the Inbox. It keeps the rows whose task's key, issue number or title, or whose notification's title, hold every word typed, in any case and order.

- In Home's Inbox it keeps a problem's row, a project's or the factory's, by the problem's title.
- It searches what the list shows: the chosen filter's rows, and resolved ones only while Resolved is on.
- The filters' counts follow it. Why: they are the only sign that a task's row is under another filter.
- Typing never opens an item: the pane keeps the one it has until the person chooses another. Why: opening news resolves it, so typing would clear items nobody read.
- It has no shortcut of its own: `/` and Ctrl+K stay the header's search box.

Why, when the header's search box finds the task too: that box leaves the Inbox for the task's page, and a person clearing the Inbox wants the task's card where they are.

Why not a notification's body: it can be an agent's long text, and a row would match on words it does not show.

The field is on the page title's row, at its right end, above the pane. On a narrow window it is a search button beside the filters' button: it opens the field under them, and closing it clears the search. A link that carries a search opens with the field shown.

Why a button there: the search is rarely used, and on a phone a field always in view takes a row from the list.

### The pane

Opening an item shows it in the pane and marks it read. The pane is one card that scrolls inside itself, the action on top and the task below.

Under its title, an item with a run links the run, says where it stands, opens it at the step the item is about, and links each of its PRs.

The pane shows only what the list shows:

- An item that is resolved (unless Resolved is on), or outside the chosen filter, is never opened; the first item opens instead, or none when the list is empty. A [search](#search) alone never closes the open item. An empty inbox shows empty.
- `?item=<id>` opens an item the list does not hold only while the item is unresolved.
- Answering an item opens the next one, or the one before when it was the last.
- An informational item, which resolves as it is opened, stays in the pane until another is opened, so it can be read.

### On a narrow window

Below 1024 px the list takes the whole width and an item opens in its place, full screen, with Back to the list where it was.

- Nothing opens by itself: the page opens on the list, and an item its filter no longer holds leads back to it.
- Answering an item opens the next one, as on a wide window, so several are cleared in a row. After the last one the list shows.
- The links under the title are the same as on a wide window, small and on one line that wraps: the task's key, the run and where it stands, each PR with its state's colour. They are never rows with a heading of their own.

Why: beside a pane on a phone, a title is cut to its first letters, and the item is too narrow to read.

### Filed ideas

A task a run filed on its own (`task_filed`) is news, not a request, so it is not a Needs you card. It shows as a green card that opens with "Idea.", with the task's text and two actions:

- **Plan** (secondary) opens the task's [chat](ui-chats.md#a-chat-on-a-task-or-a-gate) and starts planning. It reads **Open chat** once the chat has started.
- **Drop** (destructive) opens its form under the buttons ([ui-tasks.md](ui-tasks.md)).

Why: a filed task is mostly an idea nobody asked for, so the person turns it into work or clears it where it arrives, without opening the task.

Both show while the task is an idea or planned, and neither once it is ready, running, held or closed. Drop resolves the item, and so does Plan.

### What a workflow tells

A [notification of a workflow](workflow-sdk.md#a-workflow-tells-a-person) shows its severity's icon, or the one its workflow chose, tinted by its severity, its title, and its body as formatted text. When it offers a chat, its button is under the body (secondary), named as the workflow named it.

It resolves once read, like all news: it stays in the pane until another item is opened, and under Resolved after that, its button still there.

## Needs you card

What a task or run needs from a person is one card, with one set of actions per situation, the same wherever it shows:

- the opened item in the Inbox;
- the task's page, at the top;
- the run's page, at the top;
- the panel of the step that waits on it.

The card opens with its need's name and icon, or "Needs you.", and says why in full sentences. A link to the page the card is on is left out.

Every button says what it does. The actions by situation:

| Situation | Need shown | Actions, primary first |
| --- | --- | --- |
| An agent asks for an action | Needs human action | **Done**, with instructions (optional); **Stop** |
| An agent asks a question | Needs instruction | **Answer**, its text required; **Stop** |
| Checks out of fixes | Needs instruction | **Try again**, with instructions (optional); **Stop** |
| A project's own gate, a choice | Needs instruction | **Approve** and **Decline**, or the names its workflow gave them, with a note (optional) |
| PRs wait for a review | none | **Review PR #n**: the review happens on GitHub |
| An approved PR waits for a [deployment approval](change-sets.md#a-deployment-approval) | Needs human action | **Approve `<environment>`**, one per Actions run to approve: the approval happens on GitHub; **Open the run** |
| A held task no run held | Needs human action | **Done**; **Chat** |
| A task held by a run's end | Needs instruction | **Reschedule**; **Open the last run**; **Open the step**; **Chat** |
| A forgotten chat keeps a ready task from starting | none | **Open chat**; **Discard chat**, which lets the task start |
| A factory problem | none | See [project-problems.md](project-problems.md#factory-problems) |

- Done, Answer, Try again and Approve resume the run, their text reaching it as the gate's note. When the run failed meanwhile, they release the task and their text goes to its next run.
- Stop opens the run page's Stop form (a reason, or terminate at once). It shows only while a run is open, so never on a held card.

Checks out of fixes offer Try again, not Answer, because an answer is required text and a person who only wants another try has nothing to say.

### Answering a gate

A question that comes with options lists them as a [chat does](ui-chats.md#questions), one click answering, with the free-text answer under them. The formats a question can take are in [asking-a-person.md](asking-a-person.md).

Every gate's card also has **Chat** (secondary): it opens a chat about the task and the run beside the card, resuming the one that exists. Its outcome answers the gate ([asking-a-person.md](asking-a-person.md#talking-it-through)).

In the Inbox, `a` takes the card's primary action and `x` its Stop, each shown on its button. On a choice they are its first and second button.

### A held task

A task held by `fact:needs-human` with no run going shows one of two cards:

- **Needs human action**, when no run held it: a [human task](#a-human-task), a hold set by hand, or untrusted text. The person does what the task says, then chooses Done.
- **Needs instruction**, when a run's end held it: it failed up to the failure cap, needed a person, was stopped, ran out of fixes, or ended with its PR open or closed. A stopped run's card shows its handoff note.

When the run that held the task ended `failed`, the card shows the error of its last failed step (the step's `outputs.error`) as plain text, with **Open the step** beside **Open the last run**. The error takes the place of the handoff note, which is written for the next run's agent and hides the one line a person needs; the run's page still shows it. A failed run with no such error shows its note when it has one. A scoring run writes no note, so the error is all its card says about why.

A task whose run failed while it asked something shows that question's own card instead, without Stop ([asking-a-person.md](asking-a-person.md#a-run-that-fails-while-it-asks)).

**Done** and **Reschedule** release the hold: the label is removed, the item resolves, and the scheduler may start the task again. Their optional instructions go to the task's next run ([asking-a-person.md](asking-a-person.md)).

**Chat** is for a person who would rather discuss the task than do what it asks. It opens the task's [chat](ui-chats.md#a-chat-on-a-task-or-a-gate) and [never releases the hold](planning-sessions.md#starting): the item stays in the Inbox, its button reading **Open chat** once the chat has started, until the person answers it or the chat's outcome settles the task.

When one of the framework's loops ended the run, the card writes the reason from recorded data, naming the stage by its label:

- "**Wait for CI** still not passing after 2 attempts."
- "**Wait for CI** timed out."
- "**Checks** did not pass."

**Open the step** then opens that step on the run page. These loops are CI out of fixes or never finished, a PR that still conflicts or is still out of date after its base merges, conflicts left after the resolve sessions, and checks out of fixes that a person did not send round again. A project's own workflow may give the same data; without it, the card reads as the notification says.

Held cards show only while no run but a chat's is going. During a run, a request for a person is the agent's question, whose answer goes to that run.

**Run now** is off while a task is held, and no card points to it: starting by hand is not how a person answers a hold.

### A human task

A [human task](planning.md#human-tasks) is in the Inbox once everything it depends on is done and every ancestor is ready, never before. One whose blocker closed without completing is there too, saying so: the person decides whether it still makes sense.

Its card is **Needs human action** and shows the task's text. **Done** closes the task as completed, where on any other held task it releases the hold, and takes no instructions, since no run follows. **Drop** closes it as not planned. There is no Reschedule, and Chat stays.

### Nothing that needs a person is dismissed

An item that asks for an action has no dismiss and no resolve. It leaves the Inbox only once what it asked for is done, and its card leads with that action's button.

A notification that asks nothing goes away once read. A failed run's item links to its failed step.

Nothing on a page sends the person elsewhere to act, the Inbox included.
