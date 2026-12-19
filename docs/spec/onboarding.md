# Onboarding

How a repository becomes a live project: what the person is asked, how fact's config gets into the repository, and when a runner is connected.

It is the first thing anyone sees of fact, so it asks for one thing at a time and names nothing of fact's own insides: no run, stage, log or cost.

1. **New project** picks the repository.
2. **Set up**: an agent writes fact's config in a chat, and the person opens its PR.
3. **Merge** that PR on GitHub. The project is live.
4. **Connect a runner**, or later.

## A project is live when its config can be read

A project is `onboarding` until its home's default branch holds a valid `.fact/project.yaml`, then it is `active`: live.

That file is the whole rule. fact does not look at which PR brought it, who merged it or whether a setup is open.

| What happens | Result |
| --- | --- |
| The setup's PR is merged | Live |
| The home already had a valid `.fact/` | Live as soon as it is created, with no chat and no PR |
| A person pushes a valid `.fact/` by hand | Live; a setup still open stays in Chats as an AI edit |
| What was merged is not valid | Still onboarding: the page says what is wrong and offers a new setup |
| The PR is closed without merging | Still onboarding: the page offers to set it up again |

Why: the project needs a config fact can read and nothing else, so one rule covers every way to get there, and a project can never be stuck behind a run that ended.

Valid means that the file parses and its `fact` range includes this version. Workflows of its own that do not load are then a refused version, as in any project.

While onboarding, a project is a name and a home. Nothing of its config is loaded, the scheduler and the task sync skip it, and every page under `/projects/<project>` opens its setup.

fact asks at each push to the home's default branch, so the page moves on at once, and at each sync pass.

Going live reads the project's schedule files. When its tasks are GitHub issues, it also asks for its [first sync](task-mirror.md#the-first-sync), which starts reading them within seconds and not at the next pass.

## New project

New project asks for:

- **The home repository**, from those the GitHub App reaches, with a link to install it on another.
- **The project's name.** The suggested one is the repository's, without leading underscores. A name starting with `_` is a system name and never available.
- **Tasks**, when the home's default branch has no `.fact/project.yaml`: the home's GitHub issues (the default) or fact's own tasks.

A project starts with one repository.

The form offers no model, harness, merge policy or other knob, as a newcomer has no basis to choose them. They are the stock's, which the project extends, and AI edit changes them later. It does not mention runners, which come last.

Creating it is refused, before anything exists, when:

- the person is not `admin` on the home;
- the GitHub App does not reach the home, or may not push to it and open PRs there;
- the home is archived;
- a project has this name, or this home.

Why: each of these needs the person on GitHub, so the form says it while they are there, not a run some minutes later.

Creating the project makes the person its admin, and the name is taken from then on.

## The setup is an AI edit

The setup is the project's [AI edit](ui-chats.md#ai-edit), on a repository that has no usable `.fact/` yet. The same session, draft, checks, PR and continuation, with its own workflow, `onboard`, and its own page.

Why: what a new project needs is a change to `.fact/`, made by talking to an agent and reviewed as a PR. AI edit does exactly that, so onboarding has no machinery of its own.

### The workflow

The run works in a light workspace of the home alone. Nothing of the repository is executed.

1. An empty home gets a first commit, so the PR has a base.
2. A script writes fact's starter where `.fact/` lacks it: a `project.yaml` with `extends: stock` and the person's choice, and a `repo.yaml`. It writes no workflow, hook or prompt file, which the stock gives.
3. The agent speaks first. It fills in the setup, lint, test and build commands, from the CI workflows first, as those are known to pass there, then the package manifests and the README. It shows the commands and where each came from, and asks at most two questions. When a command needs something the [stock image](sandboxes.md#the-stock-image) lacks, such as a database the CI starts, it adds a [sandbox of the project's own](sandboxes.md#a-projects-own-image) built on it, and says so in plain words: "Your tests need PostgreSQL, so I added it".
4. The person asks for changes, or not. fact's check runs after each turn.
5. **Open PR**, off until the check passed, opens the PR and ends the run.

The setup does as much of the project's configuration as it can, so that the first task runs. It cannot build an image, so a mistake in a Dockerfile shows when a runner loads the project, as a refused version that an AI edit fixes.

Nothing waits for the merge, and fact never merges the PR. Why: a project's `.fact/` decides what fact runs, so a person reviews every change to it, the first one included.

The agent's tools read, search and edit files and run git, never the repository's own commands. It changes only `.fact/`.

It reads a repository nobody has vouched for, so its sandbox holds no harness credential and reaches only the [inference proxy](sandboxes.md#the-inference-proxy), and no other project's session shares it. A run that reaches its [token limit](sandboxes.md#the-run-token-limit) is stopped.

### Who pays and who acts

The task and its runs belong to the [factory project](project-config.md), on the factory's runner pool and at its cost, since the new project has no runner and no budget yet.

Access comes from the new project: its admins talk to the setup, open its PR and abandon it. Its members and viewers read.

The start goes past the pool's cap, since a person is waiting.

## The page

`/projects/<project>/onboarding` shows one thing at a time.

| Where it stands | What the page shows |
| --- | --- |
| The agent works or waits | The chat, the message field and **Open PR**. The files it writes are folded under the chat. |
| The check fails | That the PR cannot be opened yet, and **Ask the agent to fix it** |
| The PR is open | The PR, **Review on GitHub**, "Waiting for the PR to be merged", and the message field, which changes the PR |
| No setup is open | Why, and **Set it up** |
| The project is live | **Connect a runner** |

**Abandon** is there until the project is live. It stops the session, deletes the project as [Delete project](ui-settings.md) does, and offers to close the PR. Then the page opens the user's Home. The task and its runs stay, as the factory project's history.

Leaving and coming back finds the chat where it was: an idle session keeps its draft, and a message resumes it.

## The runner comes last

Once the project is live, the page shows **Connect a runner**: the panel of [Settings](ui-settings.md#connect-a-runner), unchanged, for the pool the project's config names. The page shows no problem banner: its "No runner connected" would repeat, in red, what the page is already for.

Beside **Connect later**: "fact starts no task until a runner connects. You can connect one later in Settings."

**Connect later** opens the project's Home, whose "No runner connected" banner offers the same panel until one connects. Once a runner is connected, the same place opens the project.

Why last: a runner is needed to run tasks, and no task can run before the config is merged. Asking for both at once made the first page two unrelated jobs.
