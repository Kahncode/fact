# Built-in workflows

fact's built-in workflows are the ones every project has, whatever its `.fact/` says: `edit` (AI edit), `analyze` (an experiment's analysis, a comparison's report), `gate_chat` (a gate's chat) and `results` (a chat on a comparison, an experiment or a benchmark task). Their code and prompts ship in `builtin/.fact/`, so they change only with a new fact version. The design is in [ui-chats](../spec/ui-chats.md) (AI edit), [experiments](../spec/experiments.md) and [asking a person](../spec/asking-a-person.md) (a gate's chat). Onboarding is not one: fact runs nothing for a project before it has a runner ([onboarding](onboarding.md)).

## Serving

`builtin/.fact/` is loaded once per worker generation, from the worker's checkout or the factory's commit (`fact.worker.builtin_loader.load_builtin`): its config version is the git tree hash of `builtin/.fact`, its build id `<factory SHA, 12 characters>+<tree hash>`. `python -m fact.sdk.check builtin/.fact` checks it in CI; it has no route hook, since every task it runs names its workflow.

Every runner serves it for each project it serves whose `.fact/project.yaml` reads (`fact.worker.builtin_versions.BuiltinVersions`), in that project's namespace (`fact-<project>`), as a worker deployment of its own: queue and deployment `builtin-<project>`. Once served they stay served until the project leaves the runner, whether a later version of its `.fact/` is refused or its `project.yaml` stops reading. A `.fact/` change never moves them: their version moves only with the worker's.

Their workspace activities run on every pool of the project's that the runner serves, each pool's workers apart. Why: a run may be given a slot on any of them, and one a changed `pools` list no longer names keeps its workers while open runs are on it.

Their workflow worker also serves `fire_schedule`, which a scheduled task's Temporal Schedule starts and which has no run ([internal tasks](internal-tasks.md#firing)).

A worker generation records each project it serves them for (`Generation.builtins`), and `Generation.versions()` lists their versions beside the projects' own. An older generation therefore keeps running while an AI edit, a gate's chat or a chat on results is open on it, and a restart serves them again whatever became of the project's `.fact/` ([upgrades](upgrades.md#when-a-generation-stops)).

Why their own deployment: a project's workflows and the built-ins change at different times, a pinned run of each finishes on its own build, and a refused `.fact/` must never stop AI edit, which is how a person fixes it.

## Whose run it is

A built-in run is a run of the project it works on, like any other: in its namespace, on its pools, at its cost, in its Runs and Insights, reached by its people and its pools' tokens alone. `runs.built_in` records that its workflow is built in, and the run reads its prompts from the worker's copy of `builtin/.fact/prompts/` (`factory_prompts`), never from the workspace. Writing on an AI edit's run needs `admin` on the project, since it changes `.fact/`; so does writing on a results chat's once it changes it (`fact.api.auth.resolvers`).

All of them use a light workspace: the project's home alone for an edit, an analysis and a results chat (from its registered row, as its `.fact/` may be refused), its repositories on the gated branch for a gate's chat; no setup command, nothing of the repository executed. Why: [Project code never runs in the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md). The agents of the chats read, search and edit files and run git, with no general shell on Claude Code; the analysis agents only read.

The three chats run on Claude Code with Opus, else on Codex with Astra ([one of several harnesses](interactive-sessions.md#one-of-several-harnesses)); the analysis runs on Claude Code alone. Codex takes no list of tools and always has its shell. Its value lists none, with web search off: listing some would start each command in a sandbox of Codex's own, which needs user namespaces and so fails in the hardened container (`bwrap: No permissions to create a new namespace`, seen with codex-cli 0.180.0). There the container confines it, and on a runner's own machine `workspace-write` does ([the sandbox mode](harness-adapters.md#the-sandbox-mode)).

A built-in run is never scored, in an experiment or benchmarked: a scorer's waiting runs leave it out (`fact.api.scorer_waits`), it is assigned no experiment and records no exposure (409), and its task cannot be copied as a benchmark task (422).

## AI edit

AI edit is an interactive session in which a project's admin changes the project's `.fact/` with an agent and gets a PR to review. The session works as planning's does ([interactive sessions](interactive-sessions.md), [planning](planning.md)).

Its code and prompts are fact's, and its workspace is the project's registered home, whatever its `.fact/` says. A project whose `.fact/` fact refuses can therefore be edited, as its runner keeps serving the built-ins (above) and the API reads nothing of its `.fact/` but `project.yaml` to start one (`fact.api.run_start_internal`).

A project's edit is a session task of the project, `fact:<project>/edit-<n>` on the `edit` workflow, and a project has one at a time. `GET /api/v1/projects/{project}/edit` says where it is. `POST` on the same path, for admins, starts or continues it:

| State | What a start does |
| --- | --- |
| `none` | Opens a new task whose body is the person's message; 422 when it is blank and has no files. With [files](interactive-sessions.md#files-a-person-attaches), it is also the run's first message, since a task's body holds none. |
| `running` | 409. |
| `draft` | Resumes the saved session, the message as its next prompt. |
| `open_pr` | Starts a new session on the same task, branch and PR. Its first context is the conversation, the PR's link and its review comments, read through the App; the message is the run's instruction, or its first message when it has files, which an instruction does not carry. |

`GET .../edit?key=<task>` reads that task's edit instead, for a chat's own page: the current one, or one that ended (`ended`), with the PR it opened and that PR's `state`, `open`, `merged` or `closed` ([Interactive sessions](interactive-sessions.md#chats)).

A message without files to an edit with an open PR takes the limit of a run's instructions (4,000 characters), not a first message's (16,000). The task's body stays the first message.

`POST .../edit/discard` discards the draft as planning's Discard does, deleting its work branch. Starts and discards are audited.

A start is refused (409) with its reason while AI edit is not offered (`fact.api.ai_edit_offer.offered`): the project's `.fact/project.yaml` does not read, its pools cannot be read now, no runner of any of them is connected, or none of them [has the harness it runs on](scheduler.md#which-harnesses-a-run-needs). A built-in run never takes a `github` pool, so a project with no other pool has no AI edit (409), and neither has one still [onboarding](onboarding.md), whose first `.fact/` the person's own agent writes.

A turn may change only `.fact/**`. One that changed another path is restored to where it started and pushes nothing.

After each turn that changed a file, `fact-check .fact` runs in the sandbox, after the turn's checkpoint, both in the background once the reply is in ([Interactive sessions](interactive-sessions.md#the-save-after-a-turn)), and the session's status says whether it passed. A turn that changed nothing keeps the last result. **Open PR** is refused (409) while they run, saying so, and until the last check passed. It then pushes the branch, opens the PR with the agent's title and description, and ends the run `succeeded` with its change set `open`.

A failed check is the agent's to fix, never the person's: its output goes to the agent alone, as data (`untrusted_block`), and starts the agent's own turn on it, with no message of the person and no `fact` message in the conversation. It does so twice at most per message of the person; the second asks the agent's reply to say in plain words what is wrong and what it needs, since it is the last before the session waits for the person. A message the person sent before such a fix started goes first, the failure with it, and their fixes start over. The prompt (`builtin/.fact/prompts/edit.md`) tells the agent so.

fact never merges that PR and sends no `prs_ready` for it: the person who asked for the edit reviews it. The run's end holds nothing either: no `fact:needs-human`, no `task_held` (`LifecycleSteps._end_event` reports no event for a `planning` workflow's open change set).

The task stays open after that run. It closes `completed` once the PR merged, or `dropped` once it was closed unmerged: at once on GitHub's `pull_request` `closed` webhook, else at the task sync's next pass (`fact.api.sync.pull_requests.record_if_ended`, which both call). Discarding the draft also drops it.

### fact's tools in the sandbox

AI edit's sandbox runs `fact-check` of the worker's own fact version, which the runner installed ahead. Its `Script` steps name the command alone (`run=["fact-check", ".fact"]`). The `script_step` activity resolves a command of `fact.core.fact_check.FACT_TOOLS` to the copy the runner installed (`fact.worker.fact_tools`, `Runner.fact_tool`):

- A `docker` runner keeps it beside `fact-harness` in the read-only harness volume of the factory SHA (`fact.worker.runners.sandbox_harness`), which installs `fact-sdk` there too.
- A `local` runner takes it from the worker's own environment: the runner's version venv, or a checkout's.

Nothing is fetched during a turn, and the check reports the worker's version, the one `$sdk_api` names. When the runner has no copy, the step fails at once and names how to install it.

Why not `uvx` from fact's `main`: every turn would fetch `main` and the first would build it, measured at 7 to 20 s a turn, and the check would run against `main` rather than the factory's version.

A prompt naming `$sdk_api` gets fact's SDK snapshot (`sdk/api-snapshot.json`): the public names and signatures of `fact.sdk`, the schemas of `.fact/project.yaml` and of a schedule file, the step and harness protocols, and the sandbox contract.

The authoring rules, what fact requires of a `.fact/`, are one text per domain, `builtin/.fact/prompts/shared/authoring_config.md`, `authoring_sandboxes.md` and `authoring_workflows.md`. AI edit's prompt places all three (`$shared_authoring_config`, ...), and the docs for agents publish the same files ([`core/README.md`](../../core/README.md)), so after changing one run `uv run python scripts/agent_docs.py`.

## Analysis

Each experiment has one analysis task of its project, `fact:<project>/analyze-<experiment>`, made at its first analysis, never ready and hidden from the Tasks list. Each comparison has one too, `fact:<project>/analyze-comparison.<id>`: no experiment's name holds a `.`, so the two never meet (`fact.core.tasks.analysis_keys`).

Its run gives one read-only session the experiment's numbers and sampled transcripts, and records the answer as the run's `report` output. The task's key says which it is: an experiment is read by `read_experiment` and analysed on the prompt `analyze`, a comparison by `read_comparison` on `analyze_comparison`. Once the report is recorded, the workflow sends one [`step_notice`](workflows.md#notifications), whoever started it: what the report recommends in its title, the report's summary as its body. What the agent reads, and what starts an analysis, are in [experiments and benchmarks](experiments-and-benchmarks.md).

## A gate's chat

A gate's chat is an interactive session in which a person talks a gate through with an agent before answering it ([asking a person](../spec/asking-a-person.md), Talking it through). It runs the built-in `gate_chat` workflow (`builtin/.fact/workflows/gate_chat.py`), whose name no project's `chat` can be taken for.

A gate has one chat, a task of the gated run's project, `fact:<project>/gate-<run id>.<gate id>`, whose key names the gate. It is never ready, the scheduler never starts it, `POST /runs` refuses it, and the Tasks list hides it.

| Route | What it does |
| --- | --- |
| `POST /api/v1/runs/{run_id}/gates/{gate_id}/chat` | The person's message, `{message, files, choice}`, or `answers` in place of `message` to what the chat's last run [asked](interactive-sessions.md#questions), for those who may answer the gate: creates the task the first time and starts a new run, the message its first turn's prompt (`RunInput.resume_message`). 409 once the gate is closed, and while the chat's run is open (a message to it goes to its session). Audited. |
| `GET` on the same path | Reads the chat: its task, project, last run (none before it started) and gate, with its question, its `human_need` and the names a choice's workflow gave its two buttons (`approve_label`, `decline_label`). |
| `POST .../chat/prepare` | Prepares the chat's session as the person types in a chat not started, or its draft ([Interactive sessions](interactive-sessions.md#prepared-sessions)), creating its task (listed nowhere before a run) when it has none. |

A new run is a person's start with trigger `plan`, the project's own run, so its cost counts in the project's Insights beside the gated run's. It runs on one of the project's pools, as an AI edit does. Its light workspace holds the project's repositories, each on the chat's own work branch, `fact/plan/gate-<...>` (`planning_branch`), started from the default branch.

It is a planning session ([planning](planning.md)) about another task than its own. The start (`fact.api.run_start_internal.gated_run`, `FoundTask.gated`) gives it two facts of the gated run:

- `RunInput.task_branch`, that run's branch (the task's, or a scheduled task's own for that run). Every clone has it as `origin/<branch>`; the prompt names it, and the chat only reads it.
- `RunInput.plan_task`, that run's task: what a plan says in `subject` is about it, never about the chat's own task.

The API builds its first context (`fact.api.gate_chat_context`): the task and its whole conversation, the gate's need, a choice's two button names and the question, every step of the run with what it recorded, the run's outputs and PRs, and the chat's own conversation when a new run continues it. The question and each step's outputs are untrusted blocks, cut through their own limit (16 KB and 4 KB), so a CI log excerpt cannot end its block.

The agent reads, searches, edits files and runs git. Its prompt has it change files only once the person asks for a plan, and a checkpoint pushes nothing while none changed.

An idle stop or Pause keeps the draft (the proposal, the saved session, the work branch), and the next message resumes it in a new run. Discard deletes it as [planning's](interactive-sessions.md#discard) does and leaves the chat's task open: the gate still waits, and the next message starts afresh. Its workflow sets `notify_end = False`: its end sends no notification and reports nothing to its task.

### How it ends

Its output is a `Proposal`, which ends the chat in one of two ways:

- **The gate's answer alone**: `gate_answer` (`ProposedAnswer`: decision and instructions) and nothing else. The chat's panel shows it to the person, who may edit it, and the composer's button sends it through the gate's own route. A `reject` on a gate that is not a choice is Stop the run: the run's stop route, with the instructions as its reason. No message in the chat sends it. There is nothing to commit, and Commit plan is refused.
- **A plan**: tasks and spec changes, once the person asks for them. Commit plan lands the spec from the chat's work branch and writes the tasks as any [planning session](planning.md#commit-plan) does, then does what `subject` says of the gated run's task ([planning](planning.md#what-becomes-of-the-sessions-task)). After `stays` the gate is still open, and the next message starts the chat afresh.

`GET .../chat` says `holds_plan` while the chat holds a plan nobody committed. A gate's card reads it as the person answers, and asks them to confirm first, since the answer discards the plan.

The chat ends with its gate (`fact.api.gate_chat_ends`). When the gate's step finishes (`PATCH /steps/{id}`), or the gated run ends other than `failed` (`PATCH /runs/{id}`), the API closes the chat's task `completed`. After the response it settles what the chat did not commit, as an answer on a task does: its `proposal` output is marked `answered`, its open run stopped with that reason, and its work branch deleted, which closes a PR a failed commit left open.

A chat whose Commit plan is running is left alone. That commit answers the gate or stops the gated run, so it closes the very gate its chat ends with, and stopping the run there would cut its own commit short. If the commit fails after all, the chat is settled when its run ends.

A run that failed leaves its [question open](gates-and-notifications.md#a-run-that-fails-with-a-gate-open), so the chat goes on, its context saying that the run failed. The answer ends it, as above. When the question resolves with no answer (the label removed, the task closed or started again), the foreman's next pass over the project ends the chat (`end_closed_gates`).

## A chat on results

A person talks a comparison, an experiment or a benchmark task through with an agent that has read its results, and decides there ([experiments](../spec/experiments.md), A chat on the results). It runs the built-in `results` workflow (`builtin/.fact/workflows/results.py`): one interactive step that [discusses first](interactive-sessions.md#a-discussion-first).

Its task is an internal task of the subject's project, `fact:<project>/results-<subject>.<name>.<n>` (`fact.core.tasks.results_keys`): `comparison.12`, `experiment.short_plan` or `benchmark.bench-3`, then which of the subject's chats it is. The key names the subject, so nothing else stores it, and each chat has a work branch of its own. A subject has one open chat, the newest open task of its keys: Chat opens it. As a gate's chat's, the task is in no list of tasks and nothing but its chat starts it.

| Route, under `/api/v1` | What it does |
| --- | --- |
| `GET /projects/{project}/results-chat?subject=&name=` | The subject's open chat, `none` when it has none. With `?key=` instead, that chat, ended or not. |
| `POST /projects/{project}/results-chat` | The person's message, `{subject, name, message, answers, files, choice}`: starts the chat, resumes its draft, or goes on with its open PR. 409 while its run is open: the message goes to its session. |
| `POST /projects/{project}/results-chat/discard?key=` | Discards it, as an AI edit's. |
| `POST /runs/{run_id}/ending/start` | Takes the proposed Run more, Compare or Run, `{name, runs}`. |
| `POST /runs/{run_id}/ending/change` | Takes the proposed Ship, Try on live runs or Drop, `{name}`. An admin's. |

The API builds the first context (`fact.api.results_chat_context`): the results as the analysis reads them, the latest reports, the endings this chat may propose, and the experiments, variants and benchmark tasks they may name. `write_results` then writes the subject's newest runs (60 at most) and the transcripts of their agent steps (100 at most, the last 100 KB of each) in the workspace, `results/runs.md` and `results/<run id>/<stage>-<attempt>.md`, outside the clone. The worker fetches them over HTTP from the API's runner routes, so nothing of them is in a Temporal payload. One that cannot be read is named in the index, and the chat goes on without them all when the write fails.

### Its endings

The agent's answer is a `ResultsAnswer` (`fact.core.results_endings`): the ending it proposes while they discuss, then the PR's title and description. A proposal does nothing. The chat's `offer` is that proposal worked out against the project as it is now: its button's name, the runs it would start, and why it cannot be taken, if it cannot.

- **Run more, Compare and Run** start runs (Run more, as Compare, a new comparison that takes the runs already done) through the code the pages use (`fact.api.comparison_asks`, `fact.api.benchmark_fills`), so a run already done is never repeated. Compare sets the variants named beside the default, on the project's pool of the highest priority. A chat on a comparison of pools alone may propose Run more only. The count is worked out again at the click. When it is no longer the number the button said, the answer is a 409 and nothing starts. Then the chat is over: its task closes `completed` and its run is stopped, as a gate's chat's.
- **Ship, Try on live runs and Drop** go on in the same chat. The session gets the instruction as its `change` action (a draft goes on in a new run, the instruction its first message), and from that turn on the chat works as an [AI edit](#ai-edit): changes to `.fact/` alone, `fact-check` after each turn, Open PR, and its PR's review in the same chat. They are refused (409) while the project's AI edit is going, and whenever AI edit is not offered.

The ending taken is recorded on the run (`ending` output, `TakenEnding`) and in the conversation. A change is recorded before it is sent to the session, so from the first moment files may change, only an admin may write to the chat. It is removed only when the session refuses it. When no answer comes in time (no worker, Temporal failing), the session may still take it: the record stays, `unconfirmed`, and the chat keeps offering that ending until an admin's click is confirmed. A session that already took it says so, which confirms it. A member who opened it can still read it.

Why the rights are in the API and not in the chat: the agent never takes an ending, whoever asks it to. A click does, through a route with its own policy.
