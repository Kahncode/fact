# Onboarding

How a repository in any state becomes an active project: what the person is asked, what the onboarding run does, and how a runner is connected meanwhile.

## Onboarding a project

Adding a project is one form, New project, and then a run of the [factory project](project-config.md).

Why a run: the repository can be in any state, the work takes minutes and a person's answers, and the person may leave and come back. Temporal already gives durable, resumable stages with gates.

That is also why there is no wizard with tables of its own. Nor is there a review or a merge inside fact: the PR is code, reviewed on GitHub.

While onboarding, a project is a name and a home. Nothing of its config is loaded, the scheduler and the task sync skip it, and every page under `/projects/<project>` opens its onboarding view.

The run, its task and its cost belong to the factory project, which pays for it. The onboarding view shows the cost as the factory's.

## New project

New project asks for:

- **The home repository**, from those the GitHub App reaches, with a link to install it on another.
- **The project's name.** The suggested one is the repository's, without leading underscores. A name starting with `_` is a system name and never available.
- **Tasks**, when the home's default branch has no `.fact/project.yaml`: the home's GitHub issues (the default) or fact's own tasks.

A project starts with one repository. A home that already has `.fact/project.yaml` is used as it is, and the form says so instead of asking for Tasks.

The form offers no model, harness, merge policy or other knob, as a newcomer has no basis to choose them. They are the stock's, which the project extends, and AI edit changes them later.

It does not ask where tasks run: the person connects a runner while the project is set up, with the same panel as in Settings. Why: the machine may be their computer or a cloud server, or come later, and its terminal already asks how it runs the pool. The form only says that a runner is needed.

The choice is asked before the run because it needs no run.

Only a person with `admin` on the home registers a project, and becomes its admin.

Submitting creates the project as `onboarding`, creates the internal task `fact:_factory/onboard-<name>` in the factory project with the choices stored on it, and starts it at once, as Run now does. The task's subject is the new project.

The start goes past the pool's cap, since a person is waiting. No lane or slot is reserved for such runs. Without capacity the start fails and says so. The hosted factory's own pool is meant always to have room.

The name is taken from then on.

## The onboarding run

The `onboard` workflow runs on the factory's runner pool in a light workspace: the home checked out from the runner's repository cache, no setup command, nothing of the repository executed.

Its agent reads a repository nobody has vouched for, so its sandbox holds no harness credential and reaches only the [inference proxy](sandboxes.md#the-inference-proxy). A run that reaches its [token limit](sandboxes.md#the-run-token-limit) is stopped.

Every stage starts from what `detect` read, so a new run after a failure or a stop picks up whatever an earlier one left on GitHub.

### 1. `detect`

It reads GitHub and finds one of these:

| Found | What follows |
| --- | --- |
| The App does not reach the repository with the permissions fact needs, or the repository is archived or without push access | The run ends, saying why |
| A project is already registered with this home | The run ends, linking it |
| Empty, with no commit | The scaffold alone, with no `write` |
| No `.fact/` | Every stage |
| A `.fact/` that fails the check, or whose `fact` range excludes this version | Every stage |
| An onboarding PR left open by an earlier run | It is taken up again |
| A valid `.fact/` on the default branch | Straight to `review`, whose approval activates the project |

### 2. `scaffold`

It writes fact's template in the sandbox, only where `.fact/` lacks it: a `project.yaml` with `extends: stock` and the person's choices, and a `repo.yaml` per repository. It writes no workflow, hook or prompt file, which the stock gives.

The `project.yaml` names the planning workflow `plan`, the planning paths `docs/**` and `*.md`, an empty `classify:`, and one pool `default` with `max_concurrent_runs: 2`, named as the project's `runner_pool`.

### 3. `write`

An agent reads the repositories and fills the config from what it finds. Each `repo.yaml`'s setup, lint, test and build commands come from the CI workflows first, as those are known to pass there, then the package manifests and the README. It cites where each came from.

Its tools read, search and edit files and run git, never the repository's own commands.

### 4. `check`

It runs `python -m fact.sdk.check .fact` in the sandbox, as this `.fact/` is not trusted yet.

Its fix is an agent with the same tools that repairs the whole `.fact/`. It ports workflows written for an older SDK, moves the `fact` range and completes what the check names.

### 5. `setup`

It runs the [repository setup checklist](github.md#repository-setup) for each repository and shows it as advice. It never fails the run and never waits for a person.

### 6. `review`

A gate. The onboarding view shows what the run wrote: the `.fact/` diff, workflow code included, and the agent's notes.

Its card has:

- **Open PR**, which approves it, or **Activate project** when nothing changed;
- **Request changes**, which needs a note and goes back to `write`, `check` and `review`;
- **Stop**, after which the onboarding view offers Restart and Abandon.

A rejection without a note, which only the API can send, ends the run `needs_human`.

### 7. The PR

The run opens the onboarding PR on the home repository, and the onboarding view sends the person to it. fact never merges it.

Review and merge happen on GitHub. A review requesting changes reworks from `write`, as in any run.

### 8. `activate`

Once the PR is merged, the project becomes `active` with the repositories its merged `project.yaml` names, and the task closes as completed. fact creates its labels on the task repository when the tasks are GitHub issues, and the runners load the project at their next config round.

Merging is where the repository's `.fact/` becomes the organization's, and so trusted.

The home was confirmed by its registration. Any other repository the config names waits until a project admin who is `admin` on it [confirms it](project-isolation.md), as one a later config change adds does.

## A runner is connected during onboarding

A project brings its own compute, so onboarding connects it ([Connecting a runner](connecting-a-runner.md)).

The run has a `connect` stage that opens when the run starts and goes on beside the others. It is awaited only before `activate`, so the person sets the machine up while the agents work.

The onboarding view shows **Connect a runner** as one of its steps, with a command to run on the machine and a token made when the step opens. It is the panel of Settings, and the command asks in the terminal whether the machine runs the pool in Docker or without a sandbox. That is not written to the project's config: how a machine runs a pool is the runner's choice.

The pool it joins is `default`, or the one a home with its own `.fact/project.yaml` declares. The token is accepted before any config of the project is merged.

The pool's first heartbeat answers the stage. **Connect later** answers it too, so activation never waits on a machine. The active project then shows "No runner connected" until one connects.

The stage's card has **Connect a runner**, a link to the onboarding view, and **Connect later**: no note and no rejection.

## Who acts on it

The run belongs to the factory project but takes its access from its subject, the new project.

The project's admins and the factory's admins answer `review` and `connect`, and use Stop, Restart and Abandon. The project's members and viewers see the onboarding view read only.

## Recovery

Where the run stands, its answers and its PR are in its Temporal history and on GitHub, so no table holds wizard state.

A closed onboarding PR, a stop or a failure ends the run. The onboarding view then offers:

- **Restart**: a new run of the same task with its stored choices, which `detect` resumes from what is on GitHub. Changing the choices later is an AI edit of the active project.
- **Abandon**: it stops the run if one is going, closes the task as not planned, deletes the project as [Delete project](ui-settings.md) does, and offers to close the onboarding PR.

The onboarding task and its runs belong to the factory project, so the deletion leaves them.
