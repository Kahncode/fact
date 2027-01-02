# Onboarding

How a repository becomes a live project: what the person is asked, how fact's config gets into the repository, and when
a runner is connected.

It is the first thing anyone sees of fact, so it asks for one thing at a time and names nothing of fact's own insides:
no run, stage, log or cost.

1. **New project** picks the repository.
2. **Set up**: the person's own coding agent writes fact's config, from a prompt the page gives, and the person merges
   it on GitHub. The project is live. A home whose config already reads skips this step.
3. **Connect a runner**, or later.

fact runs nothing for a project before it has a runner of its own, its setup included: [fact never computes for a
project](../adr/2026-12-23-fact-never-computes-for-a-project.md).

## A project is live when its config can be read

A project is `onboarding` until its home's default branch holds a valid `.fact/project.yaml`, then it is `active`: live.

That file is the whole rule. fact does not look at which PR brought it, who merged it or whether a setup is open.

| What happens | Result |
| --- | --- |
| The agent's PR is merged, or its commit pushed | Live |
| The home already had a valid `.fact/` | Live as soon as it is created, with no prompt |
| What reached the default branch is not valid | Still onboarding: the page says what is wrong, with a prompt to fix it |

Why: the project needs a config fact can read and nothing else, so one rule covers every way to get there.

Valid means that the file parses and its `fact` range includes this version. Workflows of its own that do not load are
then a refused version, as in any project.

While onboarding, a project is a name and a home. Nothing of its config is loaded, the scheduler and the foreman skip
it, and every page under `/projects/<project>` opens its setup.

fact reads the file again at each push to the home's default branch, so the page moves on at once, and at each sync
pass. Without webhooks, as on a local factory, the page has **Check again**.

Going live reads the project's schedule files. When its tasks are GitHub issues, it also asks for its [first
sync](task-mirror.md#the-first-sync), which starts reading them within seconds and not at the next pass.

## New project

New project asks for:

- **The home repository**, from those the GitHub App reaches, with a link to install it on another.
- **The project's name.** The suggested one is the repository's, without leading underscores. A name starting with `_`
  is a system name and never available.
- **Tasks**, when the home's default branch has no `.fact/project.yaml`: the home's GitHub issues (the default) or
  fact's own tasks.

A project starts with one repository.

The form offers no model, harness, merge policy or other knob, as a newcomer has no basis to choose them. They are the
stock's, which the project extends, and AI edit or the person's agent changes them later. It does not mention runners,
which come last.

Creating it is refused, before anything exists, when:

- the person is not `admin` on the home;
- the GitHub App does not reach the home, or may not push to it and open PRs there;
- the home is archived;
- a project has this name, or this home.

Why: each of these needs the person on GitHub, so the form says it while they are there, not a run some minutes later.

Creating the project makes the person its admin, and the name is taken from then on.

## The setup is the person's agent

fact gives the prompt; the person's coding agent, in its own checkout of the home, does the work. fact runs nothing for
it.

Why: a run of fact needs a runner of the project, and a new project has none. The person's agent already reads their
repository, runs its commands and is paid for, so fact neither hosts a session on an unknown repository nor pays for
one.

### The prompt

The page shows one prompt, with **Copy**. It holds, written out so the agent needs nothing else to start:

- what fact is and what the agent is to do: write the home's `.fact/` so that fact can run its tasks;
- the link to fact's [docs for agents](site.md#docs), at this factory's fact version;
- the starter `project.yaml`, with `extends: stock`, the project's runner pool and the person's choice of tasks, and its
  `repo.yaml`;
- what to fill in: the setup, lint, test and build commands, from the CI workflows first, as those are known to pass
  there, then the package manifests and the README; a [sandbox of the project's own](sandboxes.md#a-projects-own-image)
  built on the [stock image](sandboxes.md#the-stock-image) when a command needs what the stock lacks;
- the check to pass before pushing, with the one command that runs it at the factory's version, with no fact installed
  (`fact-check`, [workflow versions](workflow-versions.md));
- to change only `.fact/`, to open a PR, and to tell the person in plain words what it chose and why.

The prompt is product copy, written by the voice rules and kept beside the page's code.

Why a prompt and not a hosted chat: everything a setup decides is in the files it writes, which the person reviews in
the PR as before.

### What the page shows

`/projects/<project>/onboarding` is a checklist that ticks itself, one step open at a time.

| Step | Done when | While open, the page shows |
| --- | --- | --- |
| The GitHub App reaches the home | At creation | Nothing: creating the project checked it |
| `.fact/project.yaml` reads on the default branch | The rule above | The prompt, "Waiting for `.fact/` on `<branch>`", and what is wrong with the last one pushed, with a prompt to fix it |
| A runner is connected | Its first heartbeat | **Connect a runner** |

A home that already reads opens on the runner step.

**Abandon** is there until the project is live. It deletes the project as [Delete project](ui-settings.md) does; nothing
ran, so nothing is left. Then the page opens the user's Home.

## The runner comes last

Once the project is live, the page shows **Connect a runner**: the panel of [Settings](ui-settings.md#connect-a-runner),
unchanged, for the pool the project's config names. The page shows no problem banner: its "No runner connected" would
repeat, in red, what the page is already for.

Beside **Connect later**: "fact starts no task until a runner connects. You can connect one later in Settings."

**Connect later** opens the project's Home, whose "No runner connected" banner offers the same panel until one connects.
Once a runner is connected, the same place opens the project.

Why last: the runner's token is for the pool the config names, so there is no pool to connect to before the config
reads.
