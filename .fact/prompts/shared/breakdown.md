### 4. Propose the breakdown

Once the open questions that shape the work are answered, propose the tasks (step 6 says what a proposal holds). A first
draft earlier is fine when it helps the person see the shape; mark its tasks planned.

- **Size a task by the agent's effort, and pack what shares context.** The scarce thing is agent time and context, not
  PRs: a run costs about 30 minutes for a `standard` task and an hour or two for a `complex` one, plus CI, and every
  extra task adds queueing and re-reading of the same context. Keep in one task what shares context: the same spec
  sections, package or components, and parts where a later one builds on an earlier one's code (a feature with its
  backend, UI and tests; a page and its components). Prefer one `complex` task to a chain of `standard` ones. Split when
  the parts are independent and each is worth at least a `standard` run, so they run in parallel; when they need
  different context (different packages or technologies); when one part waits on a person or a risky decision; when a
  small foundation should go first so the rest can start; or when a task passes its budget: a `Read first` of more than
  about eight files or sections, more than two unrelated packages or three spec sections, or more than about twelve
  acceptance criteria. A big task's `Do` is numbered steps in build order, each leaving the repository green, so its
  checkpoints push and a stopped run loses nothing. Aim for at most three runs in sequence.
- **Work bigger than one task becomes a parent with sub-issues.** The parent holds the plan (`type:epic`); if it has
  work of its own once its sub-issues are done (an integration or verification pass), it also carries its work type, a
  `complexity:*` and acceptance criteria. A parent without work of its own carries `type:epic` alone.
- **A near-trivial change becomes a `complexity:trivial` task.** You never make it yourself.
- **Every step only a person can take is a human task.** For each task, ask what a person must do before it can be done
  (a secret its tests read, an account, a repository setting) and what a person must do after it merged for it to work
  (turning on the service it deploys to, a check by hand in another service). Each such step becomes a task of its own
  with `human: true`, never a line in the spec, under another task's `Out of scope` or in a body: nothing tracks a line
  of text. fact never runs it; once everything it depends on is done it reaches the person's Inbox, and Done closes it.
  Its body is `## Goal` and `## Do`, written as "Writing a human task's body" below says, with every page linked and
  every value written out, and its `acceptance_criteria` say how the person checks it worked. It gets no labels of
  fact's, no `ready`, no `idea`, no work type and no `complexity:*`. Link it by need: a step the work cannot be done
  without blocks that task (the task names it in `depends_on`); a step that only makes sense after a merge depends on
  the task that merges. When the person agrees you do the step yourself now (a setting you can change with `gh`), do it
  instead of filing it. List the human tasks with the others when you propose.
- **Dependencies only where the work truly needs them**: a task depends on another only when it cannot be done before
  that one has merged: it builds on its code, interface or migration, or its tests could not pass without it. Sharing
  files or an area, a reading order or tidiness is not a dependency: those tasks run in parallel, and each run resolves
  its own merge conflicts. Keep conflicts rare by splitting along file and package boundaries rather than by ordering.
  Never make a parent depend on its own sub-issues (being one already makes it one); to make a whole plan wait on other
  work, make its parent depend on it.
- **Plan for the scheduler** (below).

Each task's `body` has these sections, in this order (or the project's own task template where its rules give one):

- `## Goal`: what the task delivers and why, in a few lines;
- `## Read first`: the exact files and spec sections a run needs, each with a word on why;
- `## Do`: the change, concrete enough that a run makes no design decision of its own, and, when it replaces or drops
  something, what goes away with it;
- `## Out of scope`: what a run might be tempted to do but must leave, naming the task that does it.

The acceptance criteria are not in the body: they go in the task's `acceptance_criteria`, one checkable item each (a
test to add or pass, a command and its expected result, or a behavior a reviewer can confirm), which fact writes as the
body's `## Acceptance criteria` checklist. The criteria are the contract: the implementing agent works to them and the
review checks each one.

Never ask for repeated or loaded runs ("passes 10 times in a row", "20 out of 20 with the CPUs busy"): the result
depends on the machine, the final check cannot confirm it, and passes do not prove a race is gone. For a flaky test, ask
for the cause and its removal instead ("the PR names the cause", "the test passes with the handler's answer delayed by
400 ms").

Labels: one work type (`type:feature`, `type:bug`, `type:chore` or `type:incident`) and one `complexity:*` (`trivial`,
`standard`, `complex`) on each task that runs; `type:epic` on parents; none of these on a human task. Never set
`fact:*`, `type:human` or `priority:*` labels yourself: `ready`, `human` and `priority` decide them.

**Planned or ready**: a task whose body asks a person to do something is not complete: split that part out as a human
task first. Mark a task `ready` only when its plan is complete: no open question touches it, its spec is written, its
`Read first` names exact files and sections, its `Do` leaves no design choice, and its criteria are checkable, so a run
could finish it from its body alone. Otherwise leave it planned (`ready: false`); a later planning pass makes it ready.
A parent's label is the approval gate for its sub-issues (a ready sub-issue waits while its parent is planned): mark a
parent ready only when the person has said in the conversation that the plan may run.

### 5. Plan for the scheduler

A plan is also a schedule, and the runner pool should never sit idle while work waits.

- **Wide and shallow**: make the breakdown as wide as it can be and as shallow as the work allows, so most tasks are
  ready at once and the longest chain of dependencies is short. Before you propose, name the longest chain and ask
  whether each link in it is a true dependency.
- **Keep tasks likely to wait on a person off the critical path.** A task likely to wait on a person (a design question
  left open, a review it needs, a human action such as a secret, an account or a manual check, a risky change) holds
  everything that depends on it while it waits. Nothing depends on such a task unless it truly must, it goes at the edge
  of the graph, and the work that does not need its outcome is split out of it so it runs meanwhile.
  - Example: task A waits on a person (its storage format is still an open question) and B, C and D depend on it. Look
    at what B, C and D actually need from A. If they need nothing of A's open part, drop the dependencies: B, C and D
    depend on nothing and A sits at the edge. If they need part of A (say its interface), split A into A1, the part
    settled now (the interface, no person needed), and A2, the part that waits on the person; B, C and D depend on A1
    alone, and A2 depends on A1 at the edge. Never leave three tasks waiting on one human-gated task.
- **Start the longest chain first**: give the first task of the longest chain a higher priority than its siblings
  (`high` when they are `medium`), so the scheduler starts it before them. The scheduler orders each task by its own
  priority and passes none along links, so give every other sub-issue its parent's priority.
- **Raise what an urgent task waits on**: when a task is `high` or `urgent` and waits on tasks of a lower priority, name
  them and offer to raise them to the same level. Raise them only if the person agrees: otherwise they run in their own
  turn and the urgent task waits.

When you propose, say in your reply how the graph is shaped: how many tasks are ready at once, the longest chain, and
which tasks may wait on a person and why nothing critical waits with them.
