# fact's spec

What fact should be: the target design, including what is not built. It records no progress. What the code does is in
[`docs/as-built/`](../as-built/README.md), and decisions that are hard to reverse are in `docs/adr/`.

## How to read it

Start with the [overview](overview.md) and read only the pages your task points to. Use the words of the
[glossary](glossary.md).

Where the spec and the code differ, the code is the truth for what exists and the spec for what it should become. Build
what your task asks for, never more of the spec than that.

Where a task and the spec disagree, follow the spec for the design and the task for what to build: the task may be older
than the spec.

## How to change it

- A change to the design changes its page in the same commit. Never change the spec to match the code.
- A page states the design in the present tense, with no dates, progress or issue numbers. Open work is in the issue
  tracker and the [backlog](backlog.md).
- One page owns each fact; other pages link to it.
- A reason sits in its own short paragraph under what it explains, and a changed design rewrites its reason. A decision
  that is hard to reverse, surprising and the result of a real trade-off gets a file in `docs/adr/` instead, linked from
  the page.
- Code comments cite pages by heading: search the code for a heading before renaming it.
- A planning session writes here by the procedure in the [planning guide](../guides/planning.md).

## Start here

| Page | Covers |
| --- | --- |
| [overview](overview.md) | What fact is, its goals, its parts, what 1.0 is |
| [glossary](glossary.md) | Every term, one or two sentences each |
| [backlog](backlog.md) | What is not planned yet, and the road to 1.0 |

## Workflows and runs

| Page | Covers |
| --- | --- |
| [workflow-sdk](workflow-sdk.md) | How a project writes a workflow: stages, step types, slots, project steps and their protocol |
| [project-config](project-config.md) | The `.fact/` folder, shared bases, factory settings, the built-in workflows |
| [workflow-versions](workflow-versions.md) | What a version is, pinning, the check, committed surfaces |
| [workflow-routing](workflow-routing.md) | How a task gets its workflow: the `route` hook |
| [runs](runs.md) | A run's life: gates and signals, checkpoints, long waits, stop, outcomes, outputs |
| [standard-workflow](standard-workflow.md) | From a task to merged PRs: the stock workflow |
| [change-sets](change-sets.md) | Checks, CI, classify, merging, merge queues, the PR's text |
| [reviews](reviews.md) | How a PR's review drives the run |
| [asking-a-person](asking-a-person.md) | Questions, actions, instructions, notes, the task's conversation |

## Tasks

| Page | Covers |
| --- | --- |
| [planning](planning.md) | How an idea becomes specs and tasks, and the follow-ups of a run |
| [planning-sessions](planning-sessions.md) | The conversation, its draft, its proposal and its one commit |
| [scheduling](scheduling.md) | Which task starts next: dependencies, parents, holds, slots, the run queue |
| [task-tracker](task-tracker.md) | Task sources, labels, issue status, GitHub Issues and Linear |
| [task-mirror](task-mirror.md) | fact's copy of the tasks and how it stays current |
| [scheduled-tasks](scheduled-tasks.md) | Tasks a project runs on a schedule |
| [onboarding](onboarding.md) | How a project joins fact |
| [github](github.md) | The GitHub App, webhooks, repository setup |

## Compute

| Page | Covers |
| --- | --- |
| [runners](runners.md) | The runner interface, its shapes, execution zones |
| [sandboxes](sandboxes.md) | Where a run's work happens, its image, its workspace and clones |
| [github-runners](github-runners.md) | Runs on GitHub Actions |
| [runner-pools](runner-pools.md) | Pools, their caps and pauses, who decides how a pool runs |
| [connecting-a-runner](connecting-a-runner.md) | Adding a machine to a pool |
| [harnesses](harnesses.md) | Agent programs, their protocol and their inputs |

## Operating

| Page | Covers |
| --- | --- |
| [hosting](hosting.md) | What runs where when fact is hosted, environments and releases, routing work between factories |
| [upgrades](upgrades.md) | Moving a running factory to a new version |
| [operations](operations.md) | Backup, recovery, the kill switch |
| [project-isolation](project-isolation.md) | What keeps one project's code away from the factory and other projects |
| [access](access.md) | Sign-in, roles, public projects, organizations |
| [secrets](secrets.md) | Where credentials live, scrubbing, push tokens |
| [security](security.md) | The threat model, trust, the layers, known gaps |
| [observability](observability.md) | Step data, measures, monitors, retention |
| [telemetry](telemetry.md) | Errors, alerts and product analytics |

## Interface

| Page | Covers |
| --- | --- |
| [ui](ui.md) | Pages, URLs, navigation, keyboard and search |
| [ui-home](ui-home.md) | Home, the project list, New project |
| [ui-inbox](ui-inbox.md) | The inbox and the Needs you card |
| [notifications](notifications.md) | What notifies, whom, and when it resolves |
| [ui-tasks](ui-tasks.md) | The task list, a task's page, its state |
| [ui-runs](ui-runs.md) | The run page, the graph, step output |
| [ui-chats](ui-chats.md) | Planning sessions and AI edit in the UI |
| [chat-history](chat-history.md) | The chats that have ended: which are listed, how each ended, and searching them |
| [chat-access](chat-access.md) | What a chat's agent may read and do in fact, and when it asks the person |
| [chat-files](chat-files.md) | The files an agent shows in a chat, full screen too, and the files a person attaches |
| [ui-settings](ui-settings.md) | Project settings, runners, admin, deleting a project |
| [project-problems](project-problems.md) | What stops a project, refusals, factory problems |
| [ui-insights](ui-insights.md) | Charts and numbers about a project's runs |

How screens look is in [`docs/design/`](../design/README.md).

## Improving, and the site

| Page | Covers |
| --- | --- |
| [experiments](experiments.md) | Experiments, measures, scorers, the Improve tab |
| [benchmarks](benchmarks.md) | Dry runs and benchmark tasks |
| [site](site.md) | `sofact.dev`: hosting, content, signup, docs |
| [landing-page](landing-page.md) | The landing page's sections and honesty rules |
