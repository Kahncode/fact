# Specs and tasks

Planning turns an idea into two things: the design, written into the project's spec, and the tasks that build it, each
of which one run can finish from its text alone. The prompt that sent you here names the project, where its spec is and
where its tasks are filed. The project's own rules (`AGENTS.md`, `CLAUDE.md`, its docs) win over this page.

## How to plan

1. **Refresh.** Read the task and what changed in the code since it was written, then the project's docs.
2. **Ask.** List the open design questions. Ask the person those that the task, the code and the conventions do not
   answer, in rounds, each with the answer you recommend.
3. **Write the spec.** Write each decision, with its reason, into the page it changes. The spec describes the target,
   not the progress. A planning session changes the spec and never code: a change to the code is a task.
4. **Break the work down** and show the person the tasks before you file any.
5. **Land the spec first**, then file the tasks, so that what a task points to exists when it starts.

In the project's `.fact/project.yaml`, `planning.direct_paths` lists the paths that hold the spec: stay within them.

## What a task holds

The body has these sections, in this order:

- `## Goal`: what the task delivers and why, in a few lines;
- `## Read first`: the exact files and spec sections a run needs;
- `## Do`: the change, concrete enough that the run makes no design decision of its own;
- `## Out of scope`: what a run might be tempted to do and must leave;
- `## Acceptance criteria`: a `- [ ]` checklist. fact reads it, the implementing agent works to it and the review
  checks each item, so each one is a test, a command with its result, or a behavior a reviewer can confirm.
  Never ask for repeated runs ("passes 10 times in a row"): the result depends on the machine and does not prove a
  flaky test is fixed. Ask for the cause and its removal.

## Size and dependencies

- Keep in one task what shares context, such as a feature with its backend, its UI and its tests. Split what is
  independent, so that it runs in parallel.
- A task depends on another only when it cannot be done before that one has merged. Sharing files is not a dependency.
- Keep the graph wide and shallow: most tasks ready at once, and at most three runs in the longest chain.
- Work bigger than one task is a parent issue with sub-issues. The sub-issues are the parent's dependencies already.
- Nothing depends on a task likely to wait for a person, unless it truly must.

On GitHub, a dependency is a *blocked by* link, or a line `Depends on #3, owner/other#4` in the body. It is done once
its issue is closed as completed.

## Labels

The project's Settings creates these labels on its repository (**Sync labels**). Never invent another `fact:*`,
`type:*`, `complexity:*` or `priority:*` label.

| Label | Meaning |
| --- | --- |
| `fact:ready` | fact may start the task, at any moment. A sub-issue also needs every parent above it ready |
| `fact:planned` | Planned, not approved yet |
| `fact:idea` | Not planned yet. fact never runs it until it is planned or marked ready |
| `fact:needs-human` | Waits for a person. Set it only on a human task |
| `type:feature`, `type:bug`, `type:chore`, `type:incident` | The work, exactly one on a task that runs |
| `type:epic` | A parent that holds a plan, for people |
| `type:human` | Only a person can do it |
| `complexity:trivial`, `complexity:standard`, `complexity:complex` | The size: minutes, about 30 minutes, an hour or two. The default is standard |
| `priority:urgent`, `priority:high`, `priority:medium`, `priority:low` | The order of ready tasks. The default is medium |

File a task `fact:ready` only when its text is final, as a run may start at once. To add a dependency, file it
`fact:planned`, link it, then set it `fact:ready`. File a parent `fact:planned`: the person approves the plan by
setting it `fact:ready`.

**Never edit a task a run has started.** Its agent works from the text it was given. File a new task instead.

## Human tasks

Each step only a person can take, such as adding a secret or creating an account, is a task of its own, never a line
in another one. It carries `type:human` and `fact:needs-human`, and no `fact:ready`, work type or complexity.

Its body says what to do, where, and how to check that it worked. Each step links the exact page and writes out every
value to enter, but never a secret's value. Make it block the tasks that cannot be done without it. When it only makes
sense after a task has merged, make that task block it.
