# Notifications

What fact tells a person, when it does, how severe each message is, and what makes it go away. The pages that show them are [ui-inbox.md](ui-inbox.md) and [project-problems.md](project-problems.md).

## Notifications

Only what needs a person, or is worth checking, notifies. A factory processes many tasks, so routine progress never does.

Every time a run enters a state that waits on a person, a notification is created. Repeats are grouped: there is one per run and state change, whatever retries or restarts happen.

A failed notification never fails a run.

### What notifies

| Notification type | Sent when | Default severity |
| --- | --- | --- |
| `gate_waiting` | A gate opens | warning |
| `prs_ready` | The PRs are green and the change set needs a person's review | info |
| `run_failed` | A run ended `failed` or `needs_human` | error |
| `run_finished` | A run a person started ended in any other way | info |
| `task_held` | A run's end left its task held with `fact:needs-human`, or a human task is due | warning |
| `task_filed` | A run created a task on its own | info |
| `step_notice` | A step of a workflow tells a person something | info |
| `secret_scrubbed` | A secret was scrubbed from something a step published | warning |
| `error` | The factory refused something a person must fix, such as a project version | error |
| The project problems | Something stops or weakens the project ([project-problems.md](project-problems.md)) | by case |

The sender may give another severity. The Inbox sorts and filters on it.

**`prs_ready`** is sent before the run waits for its PRs, and again each time a review round asks for the review again, as a notification of its own. It carries why the change set needs a review: it was routed to one, auto-merge is off, or GitHub refused the merge. A change set fact merges itself sends none. The wait for a review is not a gate, so it sends no `gate_waiting`. A run that ends `succeeded` with its change set still open sends it at its end.

**`run_finished`** is never sent for a run the scheduler started, nor for one whose change set fact merged itself: such a run notifies no one. A run that ends `nothing_to_do` always sends it, as a warning, so a person who disagrees can reopen the task. A draft's run that ends sends none.

**`task_held`** says why the task is held (needs a person, PR open or closed, the failure cap) and how to release it. A run a person stopped holds its task but sends none: they know. The failure cap's hold is sent by the failed run that reached it. A [human task](planning.md#human-tasks) sends one when it becomes due, not when it is filed.

**`task_filed`** is for a task nobody is in the loop for: one a scheduled `report` filed, or the follow-ups of any run, at most one idea per run. There is one per task created, titled by the task, with its first lines and a link to its page. A task a person filed, or that a chat's commit created, sends none, nor does a human task, which sends its `task_held` when due.

**`secret_scrubbed`** goes to the project's people once per run and step. It says where (the comment, the PR body, the file and line), what matched (a secret's name or a token's shape, never the value), and that a real secret should be rotated. It is an `error` for a secret fact holds and a `warning` for a token's shape.

`secret_scrubbed` is informational because what was posted went out scrubbed. A push that holds a secret fact holds ends its run `needs_human`, whose `task_held` asks for the action ([secrets.md](secrets.md)).

A draft sends nothing: it waits in [Chats](ui-chats.md) with its state.

### What a gate asks

A gate says what it needs from the person, and its notification and the comment on the issue say the same: do this, then answer Done, or answer this question. What the needs mean is in [asking-a-person.md](asking-a-person.md), and their buttons are in [ui-inbox.md](ui-inbox.md).

### Read and resolved

A notification is **read** once the person has seen it, and **resolved** once what it asked for no longer applies. The Inbox is the unresolved ones, with the resolved ones a switch away.

Nothing resolves a notification by hand, in the UI or through the API. It resolves with the event that makes it moot:

| Notification type | Resolves when |
| --- | --- |
| `gate_waiting` | Its gate is answered or its run ends |
| `prs_ready` | A review answers it: approved, changes requested, a PR merged or closed. Also when the change set is merged or closed after its run ended |
| `run_failed` | It is read, its run ends stopped, or a later run of the task starts |
| `task_held` | A later run of the task starts, its `fact:needs-human` is removed, or the task is closed |
| `task_filed` | It is read, the task becomes ready, has a run (a planning run included), or is closed |
| `error` (a refusal) | The check that failed passes: a version of the project becomes current, or the machine's cause is gone |
| The project problems | Their cause passes |
| `run_finished`, `step_notice`, `secret_scrubbed` | They are read |

A failed run asks nothing of a person, since the scheduler retries it. The run that reaches the failure cap, or that ends needing a person, also sends a `task_held`, which carries the actions.

### Who receives them

A notification belongs to a project and everyone on it sees it, or to the factory, when nothing in a project fixes it. A factory's one shows in Home's inbox only.

### Channels

- The Inbox holds every notification, read and unread.
- A desktop notification fires for each one created while the app is open. The browser asks for permission once, at the first click or key press.
- Slack and Discord come later.
- Rules on what is sent, reminders and quiet hours are in the [backlog](backlog.md).
