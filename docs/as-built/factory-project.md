# The factory project

`_factory` is the project for the work fact does for itself: onboarding a project, editing a project's `.fact/` with an agent (AI edit), analysing an experiment, and talking a gate through (a gate's chat). This page covers how it is registered and loaded, and its four workflows. The design is in [onboarding](../spec/onboarding.md), [ui-chats](../spec/ui-chats.md) (AI edit), [experiments](../spec/experiments.md) and [asking a person](../spec/asking-a-person.md) (a gate's chat).

## Registration

The API registers the factory project at every start when it is missing, else points it again at the `factory/` folder of the checkout it runs from. Its home is the repository of the `upgrade.repository` setting, and its organization `_factory`, which makes it internal ([projects](projects.md)).

Every name of fact's own starts with `_`, and no name a person chooses may: `POST /api/v1/projects` answers 422 naming the rule. The factory's name can then never be taken, with no list of reserved names to keep. New project suggests the repository's name without its leading underscores.

Its `.fact/` ships in `factory/.fact/`, so it changes only with an upgrade of fact. Its `project.yaml` holds the name and the `fact` range only: no repository, no tracker, no pool.

That file is parsed as the factory's because of where it is loaded from, never because of the name written in it.

Its runner pool is the factory setting `factory.runner_pool`, put into its config wherever that is read.

`python -m fact.sdk.check factory/.fact` checks it in CI.

The UI shows its settings read-only. Its runners are on Admin's Pools page.

## Loading

A worker loads the factory project from its own checkout of fact, never from a clone of a home. An installed runner, which has no checkout, fetches the factory's commit.

Its config version is the git tree hash of `factory/.fact`, so its build id is `<factory SHA, 12 characters>+<tree hash>`. Its queue is `wf-_factory`.

The worker's config polling skips it: a new version comes only with a new worker generation ([workflow versions](workflow-versions.md)).

Every runner serves it on every pool it serves, because AI edit, analyses and a gate's chat run on the pool of the project they work for. A runner builds fact's stock light image for it when a `docker` pool may run it. Without Docker the image is left out with a warning, and only an edit on that pool fails.

A factory run reads its prompts from the worker's own copy of `factory/.fact/prompts/`, never from the workspace.

A prompt naming `$sdk_api` gets fact's SDK snapshot (`sdk/api-snapshot.json`): the public names and signatures of `fact.sdk`, the schema of `.fact/project.yaml` and the script step protocol.

## Whose run it is

A factory run works for its subject, the project its task names, and access to the run comes from the subject. Writing on it needs `admin` there, while the subject's members and viewers read it. Whoever registered a project can therefore act on its onboarding with no role on `_factory`.

An onboarding's cost is the factory's.

An AI edit's and an analysis' run works for the project (`runs.for_project_id`). It runs on the project's pool, its cost counts in the project's Insights and not the factory's, and a token of that pool reaches it.

An AI edit started while the project's `.fact/project.yaml` does not parse or validate runs on the factory's pool instead. The run keeps that (`runs.factory_pool`), so only the factory's pool tokens reach it, even once the config is fixed while it runs. A failed read, such as GitHub being unreachable, does not move it: the pool is then the last one the project named.

All three use a light workspace: the subject's home alone, no setup command, nothing of the repository executed. Why: [Project code never runs in the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md).

The agents of onboarding and AI edit read, search and edit files and run git. They have no general shell, so they run none of the repository's code; what git itself could run through hooks or config stays in the sandbox. The analysis agent only reads.

The route hook sends a task of work type `onboard` to `onboard` and refuses any other. AI edit's and the analysis' tasks name their workflow, so they never route.

## Onboarding

Creating a project opens the task `fact:_factory/onboard-<name>` and starts its run. The routes around it, and the reasons behind its stages, are in [onboarding](onboarding.md).

New project's two choices are stored on the task and reach every run of it, a restarted one included: the task source (`github` or `internal`) and how the runner runs the pool (`docker` or `local`). How the project merges and which agent it uses are the stock workflows'. A request naming another choice is refused; a retired choice stored on an older task is ignored.

`detect` reads GitHub. A home that is unreachable, archived, read-only for the App or registered already ends the run `needs_human` with the reason. An onboarding PR left open by an earlier run is taken up again, and nothing is written.

`connect` is a gate opened beside the other stages, so the run stays `running` while a person sets up a machine, and waits on it only before `activate`. The first heartbeat of a runner on the project's pool answers it, and so does **Connect later**: activation never depends on a machine.

A pool token can be made for an onboarding project before any config is merged, for the pool its home's `project.yaml` names, else the scaffold's `default`.

An empty home first gets a commit with a README, so the PR has a base.

`scaffold` runs `fact-scaffold` in the sandbox. It writes `.fact/project.yaml` and `.fact/repo.yaml` where they are missing, and nothing else: the project extends `stock`, so its workflows, hooks and prompts are fact's. Why: [Projects extend a base](../adr/2026-12-13-projects-extend-a-base.md).

The scaffolded `project.yaml` names the home as its one repository, its GitHub issues as the tasks or none, one pool `default` with 2 concurrent runs, the stock planner, the default planning paths and an empty `classify:`. It leaves out how a runner runs the pool, which each runner decides.

When the default branch has no `project.yaml`, the scaffold writes it from the choices even if a restarted run's branch holds one, since that one carries an earlier run's choices.

`write` is an agent session that fills in both files from the CI workflows, then the manifests, then the README, and cites where each value came from. It runs where the scaffold wrote into a repository with code, and again on every note the review sends back.

`check` runs `fact-check .fact` in the sandbox, since this `.fact/` is not trusted yet. Its fix session has `write`'s tools and the prompt `repair`. Out of fixes, a person is asked.

`setup` records the setup checklist of the home and its task repository once, after the first check. It is advice and never fails the run.

`review` is a gate carrying the `.fact/` diff as the agents left it, with `write`'s notes. Its buttons are **Open PR** (**Activate project** when the default branch's config needed no change), **Request changes**, which sends the note back to `write`, and Stop. A rejection without a note, possible only through the API, ends the run `needs_human`.

`ship` opens the onboarding PR and waits for a person to merge it on GitHub. It fixes no CI: a red PR ends the run `needs_human`. A PR closed without merging ends it `stopped`.

`activate` makes the project active, creates fact's labels when its tasks are GitHub issues, closes the onboarding task as completed and records the run's `project` output. When the API refuses the activation, the project stays `onboarding` and the run ends `needs_human` saying why.

The sandbox runs `fact-scaffold` and `fact-check` from fact's `main`, through `uvx`.

## AI edit

AI edit is an interactive session in which a project's admin changes the project's `.fact/` with an agent and gets a PR to review. The session works as planning's does ([interactive sessions](interactive-sessions.md), [planning](planning.md)).

Its code and prompts are fact's, and its workspace is the project's registered home, whatever its `.fact/` says. A project whose `.fact/` fact refuses can therefore be edited.

A project's edit is a session task, `fact:_factory/edit-<n>`, and a project has one at a time. `GET /api/v1/projects/{project}/edit` says where it is. `POST` on the same path, for admins, starts or continues it:

| State | What a start does |
| --- | --- |
| `none` | Opens a new task whose body is the person's message. With no message the agent speaks first. |
| `running` | 409. |
| `draft` | Resumes the saved session, the message as its next prompt. |
| `open_pr` | Starts a new session on the same task, branch and PR. Its first context is the conversation, the PR's link and its review comments, read through the App; the message is the run's instruction. |

The message to an edit with an open PR takes the limit of a run's instructions (4,000 characters), not a first message's (16,000). The task's body stays the first message.

`POST .../edit/discard` discards the draft as planning's Discard does, deleting its work branch. Starts and discards are audited.

A project on a `github` pool has no AI edit (409), and neither has the factory project.

A turn may change only `.fact/**`. One that changed another path is restored to where it started and pushes nothing.

After each turn `fact-check .fact` runs in the sandbox, and the session's status says whether it passed. **Open PR** is refused (409) until the last check passed. It then pushes the branch, opens the PR with the agent's title and description, and ends the run `succeeded` with its change set `open`.

fact never merges that PR and sends no `prs_ready` for it: the person who asked for the edit reviews it.

The task stays open after that run. The task sync closes it `completed` once the PR merged, or `dropped` once it was closed unmerged. Discarding the draft also drops it.

## Analysis

Each experiment has one analysis task, `fact:_factory/analyze-<project>.<experiment>`, made at its first analysis, never ready and hidden from the Tasks list.

Its run gives one read-only session the experiment's numbers and sampled transcripts, and records the answer as the run's `report` output. What the agent reads, and what starts an analysis, are in [experiments and benchmarks](experiments-and-benchmarks.md).

## A gate's chat

A gate's chat is an interactive session in which a person talks a gate through with an agent before answering it ([asking a person](../spec/asking-a-person.md), Talking it through). It runs the factory's `chat` workflow (`factory/.fact/workflows/chat.py`).

A gate has one chat, its task `fact:_factory/gate-<run id>.<gate id>`, whose key names the gate. Its subject is the gated run's project, or an onboarding run's task's subject. It is never ready, the scheduler never starts it, `POST /runs` refuses it, and the Tasks list hides it.

| Route | What it does |
| --- | --- |
| `POST /api/v1/runs/{run_id}/gates/{gate_id}/chat` | For those who may answer the gate: creates the task the first time, then resumes its open run as it is, or starts a new one. 409 once the gate is closed. Audited. |
| `GET` on the same path | Reads the chat: its task, project, last run and gate. |

A new run is a person's start with trigger `plan`, working for the subject (`Run.for_project_id`), so its cost counts in that project's Insights, apart from the gated run's. It runs on the subject's runner pool, as an AI edit does, but a chat on a factory run that works for no project (onboarding's gates) runs on the factory's, as its gated run: before onboarding merges, the subject has no `.fact/project.yaml` naming a pool, and its connect gate is open because no runner joined it (`FoundTask.factory_pool`). Its light workspace holds the subject's repositories on the gated run's branch (`FoundTask.branch`: the task's branch, or a scheduled task's own for that run), falling back to the default branch where the run pushed nothing.

The API builds its first context (`fact.api.gate_chat_context`): the task and its whole conversation, the gate's need and question, every step of the run with what it recorded, the run's outputs and PRs, and the chat's own conversation when a new run continues it. The question and each step's outputs are untrusted blocks, cut through their own limit (16 KB and 4 KB), so a CI log excerpt cannot end its block.

The agent has `Read`, `Glob` and `Grep` alone, and the step is `writes=False`: it changes no file, so nothing is pushed, and the workflow posts nothing. Each answer may carry a `ProposedAnswer` (decision and instructions), the session's output, which the chat's panel offers to the person to edit and send through the gate's own route.

Between messages the session takes the long wait, so leaving and coming back continues it, a worker restart too. Its workflow sets `notify_end = False`: its end sends no notification and reports nothing to its task.

The chat ends with its gate. When the gate's step finishes (`PATCH /steps/{id}`), or the gated run ends (`PATCH /runs/{id}`), the API closes the chat's task `completed` and stops its open run with the reason `gate closed`, after the response.
