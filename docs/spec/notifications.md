# Notifications

What fact tells a person, when it does, how severe each message is, and what makes it go away. The pages that show them
are [ui-inbox.md](ui-inbox.md) and [project-problems.md](project-problems.md).

## Notifications

Only what needs a person, or is worth checking, notifies. A factory processes many tasks, so routine progress never
does.

Every time a run enters a state that waits on a person, a notification is created. Repeats are grouped: there is one per
run and state change, whatever retries or restarts happen.

A failed notification never fails a run.

### What notifies

| Notification type | Sent when | Default severity |
| --- | --- | --- |
| `gate_waiting` | A gate opens | warning |
| `prs_ready` | The PRs are green and the change set needs a person's review | info |
| `deployment_approval` | An approved PR's merge waits for a person to approve a deployment | warning |
| `run_failed` | A run ended `failed` or `needs_human` | error |
| `task_held` | A run's end left its task held with `fact:needs-human`, or a human task is due | warning |
| `chat_open` | A chat nobody wrote in for 24 hours keeps a ready task from starting | warning |
| `task_filed` | A run created a task on its own | info |
| `step_notice` | A workflow, or a script of it, tells a person something | info |
| `secret_scrubbed` | A secret was scrubbed from something a step published | warning |
| `error` | The factory refused something a person must fix, such as a project version | error |
| The project problems | Something stops or weakens the project ([project-problems.md](project-problems.md)) | by case |

A title names the task by its title, then says what happened or what it needs from the person: "Export runs needs your
answer", "Export runs: PR #7 is ready for your review". It never shows a gate's id, a stage or an outcome's value. Why:
on a device the title is most of what the person reads, and it must be enough to decide whether to open fact.

The sender may give another severity. The Inbox sorts and filters on it.

**`prs_ready`** is sent before the run waits for its PRs, and again each time a review round asks for the review again,
as a notification of its own. It carries why the change set needs a review: it was routed to one, auto-merge is off, or
the merge did not happen, with its reason: the check that is not green, the head that moved, or what GitHub answered. It
says GitHub refused only when GitHub was asked. A change set fact merges itself sends none. The wait for a review is not
a gate, so it sends no `gate_waiting`. A run that ends `succeeded` with its change set still open sends it at its end.

**A run that ends well sends nothing by itself**, whoever started it and whatever it is: a task's run, a chat, a run a
person stopped. Its workflow tells a person what is worth telling, with a [notification of its
own](workflow-sdk.md#a-workflow-tells-a-person) (`step_notice`). What fact's own workflow sends is in [standard
workflow](standard-workflow.md#what-it-tells-a-person). fact itself sends only what no workflow may forget: a run that
failed or needs a person, a gate, PRs to review.

Why: whether a good end is news depends on the work. fact deciding it for every workflow needed a rule for who started
the run, one for who merged it and one per chat, and still told a person that the plan they had just committed was
finished. A workflow whose code failed cannot say so, which is why bad ends stay fact's.

**`task_held`** says why the task is held (needs a person, PR open or closed, the failure cap) and how to release it. A
run a person stopped holds its task but sends none: they know. The failure cap's hold is sent by the failed run that
reached it. A [human task](planning.md#human-tasks) sends one when it becomes due, not when it is filed.

**`task_filed`** is for a task nobody is in the loop for: the follow-ups of any run, at most one idea per run. What a
[report](scheduled-tasks.md#report-tasks) files is told by the report's one notification. There is one per task created,
titled by the task, with its first lines and a link to its page. A task a person filed, or that a chat's commit created,
sends none, nor does a human task, which sends its `task_held` when due.

**`secret_scrubbed`** goes to the project's people once per run and step. It says where (the comment, the PR body, the
file and line), what matched (a secret's name or a token's shape, never the value), that an example or a test value
needs nothing, and that a real secret must be rotated. For a post to GitHub it also shows the lines as they were posted,
under where each went, with `[scrubbed]` in place of the secret: the first three, then how many more there are, a long
line shortened around `[scrubbed]`. A pushed commit is not scrubbed, so its line is never quoted. It opens its run at
the step that posted or pushed. It is an `error` for a secret fact holds and a `warning` for a token's shape.

`secret_scrubbed` is informational because what was posted went out scrubbed. A push that holds a secret fact holds ends
its run `needs_human`, whose `task_held` asks for the action ([secrets.md](secrets.md)).

**`chat_open`** is sent once for a chat that
[keeps a ready task from starting](planning-sessions.md#the-scheduler-leaves-the-task-alone),
24 hours after its last message, and again 24 hours after a later one, or when the chat keeps the task from starting
again after a run that failed. Every other draft sends nothing: it waits in [Chats](ui-chats.md) with its state.

### What a gate asks

A gate says what it needs from the person, and its notification and the comment on the issue say the same: do this, then
answer Done, or answer this question. What the needs mean is in [asking-a-person.md](asking-a-person.md), and their
buttons are in [ui-inbox.md](ui-inbox.md).

### Read and resolved

A notification is **read** once the person has seen it, and **resolved** once what it asked for no longer applies. The
Inbox is the unresolved ones, with the resolved ones a switch away.

Nothing resolves a notification by hand, in the UI or through the API. It resolves with the event that makes it moot:

| Notification type | Resolves when |
| --- | --- |
| `gate_waiting` | Its gate is answered, or its run ends other than `failed`. After a failed run, also when a later run of the task starts, a chat's aside, its `fact:needs-human` is removed, or the task is closed |
| `prs_ready` | A review answers it: approved, changes requested, a PR merged or closed. Also when the change set is merged or closed after its run ended |
| `deployment_approval` | The job finishes, the PR is merged or closed, or the run ends |
| `run_failed` | It is read, its run ends stopped, or a later run of the task starts |
| `chat_open` | Someone writes in the chat, the chat is settled, or the task starts or is no longer ready |
| `task_held` | A later run of the task starts, a chat's aside, its `fact:needs-human` is removed, or the task is closed |
| `task_filed` | It is read, the task becomes ready, has a run (a planning run included), or is closed |
| `error` (a refusal) | The check that failed passes: a version of the project becomes current, or the machine's cause is gone |
| The project problems | Their cause passes |
| `step_notice`, `secret_scrubbed` | They are read |

A failed run asks nothing of a person, since the scheduler retries it. The run that reaches the failure cap, or that
ends needing a person, also sends a `task_held`, which carries the actions.

A run that fails with a gate open sends neither: its `gate_waiting` [still waits for the
answer](asking-a-person.md#a-run-that-fails-while-it-asks) and is the task's one item. Why: a newer item about the same
task would take its row in the Inbox and hide the question.

### Who receives them

A notification belongs to a project and everyone on it sees it, or to the factory, when nothing in a project fixes it. A
factory's one shows in Home's Inbox only.

### Channels

- The Inbox holds every notification, read and unread, but a project problem's: the project's banner shows it, and Home
  has a row for one to fix ([project-problems.md](project-problems.md#project-problems)).
- **The device** shows a system notification, on a computer and on a phone alike, whether fact is open or not. What it
  says and when is [below](#on-a-device).
- Slack and Discord come later.
- Rules on what is sent, reminders and quiet hours are in the [backlog](backlog.md).

### On a device

One rule holds on every device, computer or phone: a device is notified only of what waits on the person.

- **In**: a gate, PRs to review, a held task or a due human task, a project's problem that has a row on Home, a factory
  problem for the factory's admins, and a chat whose turn it is for the person who wrote in it.
- **Out**: a pause, whoever or whatever set it, an idea, a workflow's own notification whatever its severity, a failed
  run the scheduler retries, and whatever else only informs. A pause shows in its project's banner; the others wait in
  the Inbox.

Why one rule: a setting per device or per notification type is a thing to keep in mind, and what differs between devices
is never understood when it surprises.

**Notify this device**, in the user menu, turns it on for that browser, all or nothing. It is off until the person turns
it on, and the browser's permission is asked then. On an iPhone, which allows it only for an app on the Home Screen, the
switch first says how to add fact there.

**They never pile up.** A device holds two notifications at most: one for the chats whose turn it is, one for everything
else that waits on the person.

| Waiting | It says | It opens |
| --- | --- | --- |
| One chat | The chat's title and its state: "Rename the queue states: your turn", "… : ready to commit" | The chat |
| Several chats | "3 chats need you", with their titles under it | Home's [Chats](ui-chats.md) |
| One other item | Its title, which names the task and what happened: "Export runs needs your answer" | The item |
| Several other items | "3 tasks need you", with their titles under it | [Home's Inbox](ui-home.md#homes-inbox) |

- What arrives next updates its notification in place, and what is dealt with elsewhere lowers its number. It goes once
  nothing waits.
- The browser replaces a notification of the same tag. On an iPhone this is [reported not to
  work](https://bugs.webkit.org/show_bug.cgi?id=258922), so there they may pile up; fact does nothing special about it
  yet.

The project's name is the line under a single item. No notification quotes a reply, a gate's question or an error. Why:
an agent's messages are long, and their first words say nothing; what a person needs is which thing waits and for what.

Why two and not one: with one, a chat and a gate waiting together opened neither. Each now has a page that lists all it
counts. Why not one per chat: a phone full of them is noise.

**When it is sent:**

- A chat's reply at once, unless the person is using fact on any device or has that chat in view: they get [the
  card](#while-fact-is-in-front). Why: a person goes back and forth with an agent, and a minute's wait each time is
  felt.
- **First on the device where the person last used fact**, then on their others 5 minutes later, for what still waits.
  When that device is not notified, the others are at once. Why: fact cannot see that they are at their desk in another
  program, and a phone that buzzes beside a computer that just did is noise. The cost is a phone up to 5 minutes late
  for someone who just left the desk.
- Anything but a chat's reply after one minute, and not while the person is using fact on any device. Why: what arrives
  together makes one notification, and the phone stays quiet while its owner works at a desk.

The key pair that signs what is sent to a browser is derived from the API's session secret. Why: a secret of its own
would be one more to create and set, and losing this one costs only that each device subscribes again at its next visit.

fact can be installed as an app (its icon, its own window) from the browser on every device. It is the same web app and
does not work offline, as a factory's state from an hour ago misleads.

**Install fact**, in the user menu directly above Notify this device, opens the browser's own install prompt. Why:
browsers do not reliably offer it themselves.

- It shows only where the browser offers to install fact. The browser's offer works once: the row goes after use, and
  comes back if the browser offers again.
- On an iPhone or iPad, which has no install prompt, pressing it does nothing, and a line under it says how to add fact
  to the Home Screen.
- It is absent in the installed app and once fact is installed.
- fact draws no install banner, dialog or reminder, and does not hold back the browser's own offer.

### While fact is in front

A chat's reply shows as a card in fact, on a computer and on a phone, when fact is what the person is using and that
chat is not in view. None of their devices is notified of it.

- A card has the chat's title, its project and its [state](ui-chats.md#the-list): Your turn, Ready to commit or Ready
  for PR. Pressing it opens the chat, [over the page](ui-chats.md#a-chat-over-any-page) on a computer.
- There is one per chat, a newer reply taking its place, and several stack, at the top right, or across the top on a
  phone.
- It leaves after 4 seconds, or when it is swiped away or closed. It stays while it is touched or hovered.
- It needs no permission, so it shows whether Notify this device is on or off.

Why: a person working in several chats goes to the one that is ready with one press, as in a messaging app. Why a card
on a phone too: Android may show a notification of the app in front only in its shade.
