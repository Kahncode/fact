# The factory project

`_factory` is the project for the work fact does for itself: editing a project's `.fact/` with an agent (AI edit), analysing an experiment, and talking a gate through (a gate's chat). This page covers how it is registered and loaded, and its three workflows. A new project's first `.fact/` is no work of the factory's: the person's own agent writes it ([onboarding](onboarding.md)). The design is in [ui-chats](../spec/ui-chats.md) (AI edit), [experiments](../spec/experiments.md) and [asking a person](../spec/asking-a-person.md) (a gate's chat).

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

Every runner serves it on every pool it serves, because AI edit, analyses and a gate's chat run on the pool of the project they work for. A runner builds fact's stock image for it when a `docker` pool may run it. Without Docker the image is left out with a warning, and only an edit on that pool fails.

A factory run reads its prompts from the worker's own copy of `factory/.fact/prompts/`, never from the workspace.

A prompt naming `$sdk_api` gets fact's SDK snapshot (`sdk/api-snapshot.json`): the public names and signatures of `fact.sdk`, the schemas of `.fact/project.yaml` and of a schedule file, the step and harness protocols, and the sandbox contract.

The authoring rules, what fact requires of a `.fact/`, are one text per domain, `factory/.fact/prompts/shared/authoring_config.md`, `authoring_sandboxes.md` and `authoring_workflows.md`. AI edit's prompt places all three (`$shared_authoring_config`, ...), and the docs for agents publish the same files ([`core/README.md`](../../core/README.md)), so after changing one run `uv run python scripts/agent_docs.py`.

## Whose run it is

A factory run works for its subject, the project its task names, and access to the run comes from the subject. Writing on it needs `admin` there, while the subject's members and viewers read it.

An AI edit's and an analysis' run works for the project (`runs.for_project_id`). It runs on the project's pool, its cost counts in the project's Insights and not the factory's, and a token of that pool reaches it.

An AI edit started while the project's `.fact/project.yaml` does not parse or validate runs on the factory's pool instead. The run keeps that (`runs.factory_pool`), so only the factory's pool tokens reach it, even once the config is fixed while it runs. A failed read, such as GitHub being unreachable, does not move it: the pool is then the last one the project named.

All three use a light workspace: the subject's home alone, no setup command, nothing of the repository executed. Why: [Project code never runs in the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md).

The agents of AI edit read, search and edit files and run git. They have no general shell, so they run none of the repository's code; what git itself could run through hooks or config stays in the sandbox. The analysis agent only reads.

Every task of the factory names its workflow, so none routes. The route hook, which every project must have, answers `edit` for the check's sample tasks.

## fact's tools in the sandbox

AI edit's sandbox runs `fact-check` (and `fact-scaffold`) of the worker's own fact version, which the runner installed ahead. Its `Script` steps name the command alone (`run=["fact-check", ".fact"]`). The `script_step` activity resolves a command of `fact.core.fact_check.FACT_TOOLS` to the copy the runner installed (`fact.worker.fact_tools`, `Runner.fact_tool`):

- A `docker` runner keeps it beside `fact-harness` in the read-only harness volume of the factory SHA (`fact.worker.runners.sandbox_harness`), which installs `fact-sdk` there too.
- A `local` runner takes it from the worker's own environment: the runner's version venv, or a checkout's.

Nothing is fetched during a turn, and the check reports the worker's version, the one `$sdk_api` names. When the runner has no copy, the step fails at once and names how to install it.

Why not `uvx` from fact's `main`: every turn would fetch `main` and the first would build it, measured at 7 to 20 s a turn, and the check would run against `main` rather than the factory's version.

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

`GET .../edit?key=<task>` reads that task's edit instead, for a chat's own page: the current one, or one that ended (`ended`), with the PR it opened and that PR's `state`, `open`, `merged` or `closed` ([Interactive sessions](interactive-sessions.md#chats)).

The message to an edit with an open PR takes the limit of a run's instructions (4,000 characters), not a first message's (16,000). The task's body stays the first message.

`POST .../edit/discard` discards the draft as planning's Discard does, deleting its work branch. Starts and discards are audited.

A project on a `github` pool has no AI edit (409), and neither has the factory project, nor one still [onboarding](onboarding.md), whose first `.fact/` the person's own agent writes.

A turn may change only `.fact/**`. One that changed another path is restored to where it started and pushes nothing.

After each turn that changed a file, `fact-check .fact` runs in the sandbox, after the turn's checkpoint, both in the background once the reply is in ([Interactive sessions](interactive-sessions.md#the-save-after-a-turn)), and the session's status says whether it passed. A turn that changed nothing keeps the last result. **Open PR** is refused (409) while they run, saying so, and until the last check passed. It then pushes the branch, opens the PR with the agent's title and description, and ends the run `succeeded` with its change set `open`.

A failed check is the agent's to fix, never the person's: its output goes to the agent alone, as data (`untrusted_block`), and starts the agent's own turn on it, with no message of the person and no `fact` message in the conversation. It does so twice at most per message of the person; the second asks the agent's reply to say in plain words what is wrong and what it needs, since it is the last before the session waits for the person. A message the person sent before such a fix started goes first, the failure with it, and their fixes start over. The prompt (`factory/.fact/prompts/edit.md`) tells the agent so.

fact never merges that PR and sends no `prs_ready` for it: the person who asked for the edit reviews it. The run's end holds nothing either: no `fact:needs-human`, no `task_held` (`LifecycleSteps._end_event` reports no event for a `planning` workflow's open change set).

The task stays open after that run. It closes `completed` once the PR merged, or `dropped` once it was closed unmerged: at once on GitHub's `pull_request` `closed` webhook, else at the task sync's next pass (`fact.api.sync.pull_requests.record_if_ended`, which both call). Discarding the draft also drops it.

## Analysis

Each experiment has one analysis task, `fact:_factory/analyze-<project>.<experiment>`, made at its first analysis, never ready and hidden from the Tasks list.

Its run gives one read-only session the experiment's numbers and sampled transcripts, and records the answer as the run's `report` output. What the agent reads, and what starts an analysis, are in [experiments and benchmarks](experiments-and-benchmarks.md).

## A gate's chat

A gate's chat is an interactive session in which a person talks a gate through with an agent before answering it ([asking a person](../spec/asking-a-person.md), Talking it through). It runs the factory's `chat` workflow (`factory/.fact/workflows/chat.py`).

A gate has one chat, its task `fact:_factory/gate-<run id>.<gate id>`, whose key names the gate. Its subject is the gated run's project. It is never ready, the scheduler never starts it, `POST /runs` refuses it, and the Tasks list hides it.

| Route | What it does |
| --- | --- |
| `POST /api/v1/runs/{run_id}/gates/{gate_id}/chat` | The person's first message, `{message, choice}`, for those who may answer the gate: creates the task the first time and starts a new run, the message its first turn's prompt (`RunInput.resume_message`). 409 once the gate is closed, and while the chat's run is open (a message to it goes to its session). Audited. |
| `GET` on the same path | Reads the chat: its task, project, last run (none before its first message) and gate. Chat opens the page on it. |
| `POST .../chat/prepare` | Prepares the chat's session as its page opens ([Interactive sessions](interactive-sessions.md#prepared-sessions)), creating its task (listed nowhere before a run) when it has none. |

A new run is a person's start with trigger `plan`, working for the subject (`Run.for_project_id`), so its cost counts in that project's Insights, apart from the gated run's. It runs on the subject's runner pool, as an AI edit does, but a chat on a run that started on the factory's pool (`Run.factory_pool`) runs there too, as its gated run (`FoundTask.factory_pool`). Its light workspace holds the subject's repositories on the gated run's branch (`FoundTask.branch`: the task's branch, or a scheduled task's own for that run), falling back to the default branch where the run pushed nothing.

The API builds its first context (`fact.api.gate_chat_context`): the task and its whole conversation, the gate's need and question, every step of the run with what it recorded, the run's outputs and PRs, and the chat's own conversation when a new run continues it. The question and each step's outputs are untrusted blocks, cut through their own limit (16 KB and 4 KB), so a CI log excerpt cannot end its block.

The agent has `Read`, `Glob` and `Grep` alone, and the step is `writes=False`: it changes no file, so nothing is pushed, and the workflow posts nothing. Each answer may carry a `ProposedAnswer` (decision and instructions), the session's output, which the chat's panel offers to the person to edit and send through the gate's own route.

Between messages the session takes the long wait, so leaving and coming back continues it, a worker restart too. Its workflow sets `notify_end = False`: its end sends no notification and reports nothing to its task.

The chat ends with its gate. When the gate's step finishes (`PATCH /steps/{id}`), or the gated run ends (`PATCH /runs/{id}`), the API closes the chat's task `completed` and stops its open run with the reason `gate closed`, after the response.
