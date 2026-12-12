# Workflow authoring

Workflows are Python code built from a small library of reusable steps. Prompts and settings are data, so many changes need no code change at all.

**Three layers, changed at three speeds**

| Layer | Lives in | Example change | Takes effect |
| --- | --- | --- | --- |
| Config and prompts | `.fact/project.yaml` and `.fact/prompts/` in the project's home repository; `.fact/repo.yaml` in each repository | Better implement prompt, new test command, cheaper model | Next step that reads it, even in a running run |
| Step library | The factory's step types: activities in `fact.worker`, declared in `fact.core.activity_contract` and called through `fact.sdk` | New `run_e2e` step type, better default PR template | New activity attempts once the worker restarts |
| Project step types | `Script` steps declared in `.fact/workflows/`, their code in `.fact/steps/` (or anywhere in the repository), run in the run's runner | A deploy-preview step, the project's own PR description | New runs of the next config version |
| Workflow code and project hooks | `.fact/workflows/` and `.fact/hooks/` in the project's home repository | Add a review stage, change a loop | New runs only; runs in flight finish on their pinned version |

**Step library for v0**: `agent_step`, `shell_step`, `prepare_workspace`, `open_change_set`, `wait_for_ci`, `wait_for_review` (its step is recorded by the workflow as a gate-like step), `converse`, `human_gate`, `notify`, `issue_update`. Bookkeeping activities that are not reported as steps: `post_cost_comment`, `record_run_started`, `record_run_finished`, `teardown_workspace`. The framework's lifecycle (`fact.sdk.lifecycle`) tears the workspace down when the run ends `succeeded` or `nothing_to_do` and every output is pushed. Any other end leaves it on disk for a person, still holding its branch and anything never committed (its commits are on the remote branch: Checkpoints, below); nothing removes it automatically. `prepare` runs once per run: called again it returns the same workspace, so a run's branches and PR never change.

**Stage manifest**: each workflow class declares its stages as a static list (id, label, executor, and loop-back edges). The UI draws the expected graph from it and lays the run's real steps over it. Temporal itself has no static graph of a code workflow, so this is how R12 is met. In code: stage declarations as class attributes (`Stage(label, executor)`, `Agent`, `Checks`), each one's id its attribute name; see Shape of a workflow.

**Workflow design principles**

- **No unnecessary work.** A step runs only when the current state calls for it, not in case it might be needed.
- **No artificial waiting.** Prefer events to polling: signals, and webhooks once fact is hosted (locally fact polls GitHub; hosted, a GitHub delivery sends the waiting run the `github_event` signal, which wakes `wait_for_ci`, `wait_for_review` and `wait_for_answer` to read GitHub at once; their polls keep the same interval whatever the webhooks: `19-cloud.md`, Webhooks). Where a run must poll, the interval is short, so a change is seen soon after it happens, and every poll is a conditional request (the last `ETag` in `If-None-Match`): GitHub answers an unchanged resource `304`, which costs no rate limit (decided 28 Nov 2026).
- **One source of truth.** Read state from the system that owns it (for a PR, GitHub: mergeability, checks, review), rather than keeping a copy in the workflow or predicting it.
- **A simple graph.** A workflow is a small graph of states that loop back over the same steps, with few edge cases and few side effects outside its steps. A new situation reuses an existing loop where it can.
- **Survives a restart.** A run and its activities stay correct when a worker or process restarts and a retry lands elsewhere. State lives in Temporal, the database, the artifact store or on disk (git's own state in the worktree), never in process memory such as per-run lock dicts; coordination uses heartbeats with heartbeat timeouts, `WAIT_CANCELLED` cancellation, idempotent activities that resume partial work, and the external system's own locks (git `index.lock`).

Example: a PR that conflicts with its base. The run merges the base into its branch only when GitHub reports the PR `dirty` (read by `wait_for_ci`) or refuses the merge as out of date. It then goes through the existing CI loop (sync, push, wait again). It never merges `main` because `main` moved, and it has no separate pre-PR sync path.

### The workflow SDK: what the framework owns, what the project owns

The framework (`fact.sdk` and the worker) runs every workflow the same way. The project writes only its software development process: which steps run, in what order, and how they loop. Agents write most workflow code, so the SDK makes the correct path the short one, and leaves out whatever a project should never touch.

**Who owns what**

| Framework | Project |
| --- | --- |
| The run lifecycle (lifecycle steps): recording the run's start and end, task reporting, stop and handoff, workspace teardown, the cost comment, run-end notifications, filing the follow-ups agents left (`08-planning.md`, Follow-ups) | The graph: which steps run, their order, branches, loops and the conditions between them |
| Activity mechanics: queues and routing, timeouts, heartbeats, retries, cancellation | Prompts, check commands, the schemas of agent answers |
| Step records: stage ids, attempt numbers, logs and transcripts in the artifact store, tokens, cost, wall and wait time | Fix and retry counts, `max_duration` per step |
| Payload size limits and trimming text | Where gates go and what they ask |
| Gate mechanics: gate ids, gate notifications, task-source labels, delivering steering | Extra notifications a step sends, through the framework's notification step |
| Workspace mechanics: prepare, branches, the teardown policy | Which repositories and which runner a step needs |
| Push and merge mechanics, the head-SHA guard, the PR footer (run link, markers) | Merge policy and classify rules (the `ChangeSet` step's arguments in the workflow's code), the PR description (template and any logic, by replacing the `describe` slot) |
| Usage pauses, budgets and caps, turning failures into outcomes, outputs, versions | The harness and model for each stage |

**Shape of a workflow.**
- **Lifecycle:** the framework owns `@workflow.run`, and runs the lifecycle steps around the project's `steps()` method. Built: `@fact.sdk.workflow(name)` applies `workflow.defn` and the framework's run method, so `Standard` writes only `async def steps(self)`.
- **Stages:** a workflow declares its stages as class attributes, and the stage manifest is derived from them, so stage ids are never written twice.
- **State:** the run holds the framework's state, which steps find themselves:
  - its default workspace, prepared the first time a step needs it;
  - its change set.

  The data the project decides with flows through the steps' return values.
- **What a project never does:** pass a workspace or the PRs around, set Temporal options, or catch Temporal exceptions.
- **A step that does not pass** ends the run with the matching outcome, unless the step is `required=False` or the project handles its result.

```python
from fact.sdk import Agent, ChangeSet, Checks, Script, Workflow, workflow


@workflow("standard")
class Standard(Workflow):
    implement = Agent("Implement", prompt="implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement, max_fixes=3)
    review = Agent("Review", prompt="review", answer=Review, needs_change=True)
    address = Agent("Address review", prompt="address_review", then=checks, needs_change=True)
    learn = Agent(
        "Learn", prompt="learn", required=False, pr_text=False, paths=["docs/**", "**/*.md"], needs_change=True
    )
    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), max_ci_fixes=2, on_green="merge")

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
        review = await self.review()
        if review.answer.needs_changes:
            await self.address(context=review)
        await self.learn()
        await self.ship(criteria=review.answer.criteria)
```

**Step types.** A step type comes from the factory's step library (`Agent`, `Interactive`, `Checks`, `ChangeSet`, gates, notifications) or is one of the project's own (`Script`). Composite library steps (`Checks`, `ChangeSet`) carry the framework's opinions, such as merging the base into a PR only when GitHub says it cannot merge. They are built from named slots, and the project can replace any slot with a step type of its own:
- `ChangeSet`: `describe` (PR title and body), `open`, `ci_fix`, `merge`. How it merges and classifies are its arguments, in the workflow's code (decided 29 Nov 2026: arguments in code, not YAML), so each workflow of a project decides its own: `merge_method` (`squash`, `merge` or `rebase`, default `squash`; the default `merge` slot merges with it), `auto_merge` (default `True`: fact merges a change set routed `auto_merge` itself; off, it waits for review) and `classify` (`ClassifyRules`: `schema_paths`, `api_paths`, `always_review_paths`, `review_spec_ambiguous`, default `True`, and `review_before_merge_paths`, whose change waits for a person even under `merge_all`). The Settings page shows them under the workflow, read from the declaration's syntax tree. Its `on_green` says what happens once CI is green: `merge` (classify, merge an `auto_merge` change set, wait for review otherwise), `merge_all` (classify, merge every change set but one touching a `review_before_merge_paths` glob, which waits for review as under `merge`, and mention the repository owner on a PR classify sent to review, to review it after the merge) or `wait` (wait for review, no classify).
- `Checks`: `run`, `fix`, `on_exhausted`.

Built: `Checks`, `ChangeSet` (`fact.sdk.change_set_step`), `Script` (`fact.sdk.script`) and `Interactive` (`fact.sdk.interactive`, M6: a person and an agent converse turn by turn until the person finishes; `16-decisions.md`, The interactive step). The slots are callables of the same shape as their defaults; `Checks`'s `run` also takes a `Script` (`script=`), run in the sandbox as the whole check (the factory's `onboard` checks an untrusted `.fact/` this way); `ChangeSet`'s `describe` also takes a `Script`, whose input is the run's `ChangeSetFacts` and whose result is the `PRDescription`. `ChangeSet`'s default `describe` fills the project's `.fact/templates/pr_body.md` (or the default template) from the run's data and its agents' answers; the framework adds the `## Review` section once classified and its footer, whatever the body. A review whose `review_reply` decides `implement` calls the workflow's `rework(context)`, which reruns the project's chain.

**Project step types run outside the factory.** A `Script` step is declared with a label, a command, typed input and output (Pydantic models), and optionally `max_duration` and `workspace=False`:

```python
deploy = Script(
    "Deploy preview", run=["uv", "run", ".fact/steps/deploy.py"], input=DeployIn, output=DeployOut, max_duration="40m"
)
result = await self.deploy(DeployIn(env="dev"))  # a DeployOut
```

A Script step runs in the run's runner, through one generic framework activity, never inside a factory process. It uses the project's own environment, can be in any language and gets only the runner's secrets. The step protocol (`09-runners-and-harnesses.md`) is how it talks to fact. Its typed input is in the file `FACT_INPUT` names; the run context, given by the framework whatever the workflow passes, is in the file `FACT_CONTEXT` names: the run id, the stage, the attempt, the project, and the task's key, title, labels, body and acceptance criteria (the same task fields every agent session's task block shows). The rule for every step type: the run context comes from the framework, and a step's input holds only its own parameters, never the run or the task copied in by the workflow.

**Checkpoints (decided 29 Nov 2026).** A run's commits live on the remote task branch, never only in its workspace.
- **A step declares whether it writes.** `Agent` and `Script` take `writes` (default `True`); a `Script` with `workspace=False` never writes. A step that is not meant to change the workspace declares `writes=False` (`Standard`'s `review`); the framework's read-only sessions (`classify`, `answer`, `review_reply`) never checkpoint. A `writes=False` step that moved a branch gets a warning on its step and no checkpoint.
- **An agent step may list its tools.** Its harness value does (`Agent(..., harness=claude_code(tools=[...]))`, `09-runners-and-harnesses.md`, Harnesses): the only tools its sessions get, in the harness's own names and rules (Claude Code's `Read`, `Edit`, `Bash(git:*)`); nothing else runs, whatever the permission mode. Without it a session has every tool. Onboarding's agents read, search and edit files and run git, and nothing of the repository (`12-integrations.md`).
- **An agent step may limit the paths it changes.** `Agent(..., paths=["docs/**", "**/*.md"])` (globs matched whole: `*` within one folder, `**` across any) names the only paths its sessions may change, enforced by the framework before the step's checkpoint pushes: if the commits the session made since the step's start, or the files it left uncommitted or untracked, touch any other path, every clone is restored to the head the step started from (its local commits only; nothing pushed is rewritten), nothing is pushed and the step ends `failed_error` with those paths in its outputs (`outside_paths`). A step touching only allowed paths checkpoints as usual. `Standard`'s `learn` uses it.
- **A step may need a change (decided 2 Dec 2026).** A run has a change when a repository of its workspace holds a commit ahead of the base branch its PR would use (a resumed branch's commits count) or an uncommitted or untracked file; the framework reads it with the `workspace_changed` workspace activity, never workflow code. Without one, `Checks` (unless declared `needs_change=False`: onboarding checks a home's existing `.fact/` whatever changed) and `ChangeSet` do nothing (no check, push, remote branch, PR, CI, classify, merge or review wait; `ChangeSet` returns None), and an agent step declared `Agent(..., needs_change=True)` (one that reads the change: `Standard`'s `review`, `address` and `learn`) is skipped, not run, returning a `skipped` result with no answer. A skipped step is not recorded, so the run page shows its stage as skipped. A project writes no condition for it. The lifecycle files the run's follow-ups on every end but a stop (a `failed` or `needs_human` end and a Temporal failure escaping `steps()` included), so a design run that only left a follow-up ends `succeeded`.
- **A writing step checkpoints at its end, whatever its outcome**: passed, failed, blocked or stopped (the checkpoint runs shielded from the run's cancellation, so a stop pushes the interrupted step's commits before the handoff note and teardown). It is the lifecycle stage `checkpoint`, a shell step with the push log, recorded only when some repository's branch has commits the run has not pushed yet; a step that committed nothing shows no checkpoint.
- **A checkpoint is only a push**: a plain fast-forward push of each repository's task branch, never a force. Every commit it pushes joins the run's pushed heads, so it is one of the run's own commits (`07-reference-workflow.md`, A head fact did not push). It records no output (a run that finds nothing to do still ends `nothing_to_do`, and teardown is unchanged), and never opens or updates a PR, its text or its labels: that stays in `ChangeSet`, so reviewers and classify see finished work.
- **Before and after the PR exists.** Once the PR is open, each checkpoint starts its CI; a project's CI should cancel the PR's earlier runs when a new push lands (`concurrency` with `cancel-in-progress` on GitHub Actions; fact's own `ci.yaml` does), so only the newest head's CI costs anything.
- **Best effort**: a failed push is retried, then logged on the checkpoint step, and the run goes on. A non-fast-forward rejection is not a failure but a foreign push (the remote branch holds commits this run did not push, since fact never force-pushes): it ends the run `needs_human`, like any task branch holding a commit the run did not push (`07-reference-workflow.md`, A head fact did not push).
- **Commits, and a failed step's uncommitted work (revised 12 Dec 2026, #931).** A checkpoint pushes commits; it commits for the agent only when its step did not pass (`failed_error`, a stop, an interruption): then it first commits what each clone holds uncommitted (tracked changes and untracked files `.gitignore` does not exclude) as one commit, `wip: <stage> #<attempt> ended <outcome>, uncommitted work`, authored like fact's other commits, and pushes it as above (fast-forward only, secret check included: a refused one ends the run as any refused checkpoint does). A session a usage limit, a crash or a timeout ends mid-work so loses none of its edits. A step that passed commits nothing extra, and one under a path limit (`Agent(paths=...)`, a read-only `converse`) never does: its refusal and reset win. The handoff note names the WIP commit per repository, so the next run's agent treats it as unfinished work to check and build on, not a finished step.
- **Unfinished work on the branch.** The task's next run resumes from the remote branch, which may hold an earlier run's unfinished, possibly broken commits; the prompts that write code say to build on them rather than rewrite them.

**Outputs.**
- **Outcomes are generic:** a run ends `succeeded`, `nothing_to_do`, `failed`, `needs_human` or `stopped`.
- **What the run produced** is a list of typed outputs, which its steps record: a change set (with its own state: open, merged, closed), tasks created in the tracker, a deployment and its URL. A run that found nothing to do has none, or only the tasks its follow-ups filed.
- **What an agent answers (decided 10 Dec 2026, #908):** every agent session ends with the shared answer (`BASE_OUTPUT_SCHEMA`), its `status` one of three:
  - `done`: the work is finished and committed.
  - `nothing_to_do`, with a required `reason`: nothing in the repositories needs changing (the work is already there). The step passes with no change, so `Checks`, `ChangeSet` and every `Agent(needs_change=True)` skip, and the run ends `nothing_to_do` with the reason as its summary, even when its follow-ups were filed. That end closes the task as completed (an issue through the App, an internal task's row; never a scheduled task, which keeps its schedule), comments the run and its reason, removes `fact:needs-human`, and still sends the warning `run_finished`: a person who disagrees reopens the issue, which keeps `fact:ready`, and the next run gets the handoff note.
  - `blocked`, saying what it needs from a person (`human_need`, `HumanNeed`): `action` with the steps only a person can take (`action`: accounts, secrets, their own machine), or `instruction` with a `question` (a decision or information). Either opens the `needs_human` gate, its details carrying `human_need`, and asks on the issue (`fact.sdk.asking`): do this, then answer; or answer this question. An action's answer (Done, with optional instructions) resumes the session told the person did it, to check what it can and carry on; a run that then ends with no change ends `nothing_to_do` and closes its task the same way. A `blocker` with neither is an instruction gate asking the blocker as it stands; `blocked` with nothing ends the run `needs_human` with no gate.
- **A workspace is a resource** a step asks for and the framework releases, so a workflow without one (triage, tracker updates) is valid.
- **External tools:** fact triggers them and watches them; it never reimplements them.

**What a project workflow may use.** Only `fact.sdk`, one public module that also provides the `workflow` decorator. A project workflow never imports `temporalio`, `fact.core` or `fact.sdk` internals, and never calls `execute_activity`.

**Versions.**
- fact and the SDK share one semver version, starting at 0.1.0. Before 1.0, a breaking change moves the minor version and a compatible one moves the patch.
- A change that affects projects moves the version: the public `fact.sdk` API, the step protocol, the `.fact/project.yaml` schema, prompt variables. A committed SDK API snapshot, checked by a test like `api/openapi.json`, makes a forgotten bump fail.
- A project declares the fact range it works with in `.fact/project.yaml` (`fact: "~0.1"`).
- The project config version is the git tree hash of `.fact/`: workflows, prompts and config, nothing else.
- A run's version is `<fact version>+<.fact tree hash>`, and the run also records the home SHA it loaded from. Benchmarks compare config versions with this id.
- A run's activities run on workers of the same factory build as its workflow.
- When `.fact/` changes on a project's default branch, the running worker loads the new config version alongside the old one and sends new runs to it; the old one serves its runs until they end. A new fact version still needs a restart.
- No git tags before 1.0.
- From 1.0, a committed surface (the SDK, the protocols, the `.fact/` files, prompt variables, the answer schema, the `pr_body.md` variables, the routes other machines call) is removed only after 30 days deprecated, and the removal is a major (`16-decisions.md`, Committed surfaces and deprecation). Not built before 1.0.
- **What exists today:** the version is in the root `pyproject.toml` (`fact.core.version.VERSION`), and `sdk/api-snapshot.json` (`scripts/sdk_snapshot.py`) holds the public `fact.sdk` names and signatures and the `.fact/project.yaml` schema and the step protocol of project `Script` steps (`fact.core.step_protocol`). `fact` is required in `.fact/project.yaml`. With no tags to route on, the build id is `<factory SHA, 12 chars>+<.fact tree hash>`, and the run records `fact_version`, `config_version` and `home_sha` beside it. A new config version loads in the running worker, alongside the old one, which drains (`fact.worker.config_versions`; the worker asks the home every 30 s); a new fact version needs `fact use` and a new worker generation (`14-dogfooding-and-safety.md`).

**Checking a project's workflows.** `python -m fact.sdk.check .fact` checks that:
- the workflows import, and import only what they may;
- the declared range includes this fact version;
- the stage manifest can be derived;
- every prompt and script they name exists;
- the step declarations are valid.

It runs in three places:
- In the project's CI, through a reusable GitHub Action or the same `uvx` command, against fact `main` until 1.0.
- Inside a run whose change touches `.fact/`, as one of its checks, in the workspace and against the fact version that change targets. In fact's own repository that is the workspace's own SDK, so a run can make a breaking change to the SDK and the workflows that use it together.
- When the worker loads a config version. A version that fails is refused:
  - its runs do not start (`POST /runs` answers 409), and the scheduler holds its tasks (`incompatible`);
  - an `error` notification says why;
  - every other project and version keeps running.

**Several machines.** Steps reach a workspace through its handle, which names the task queue its runner polls, so no workflow code assumes one machine. Moving a run to other compute is therefore a change in which queue its steps go to. Running across several runners, rebuilding a lost workspace and several workspaces per run come in M7 (`tasks/backlog.md`, Distributed runs).

**Changing a workflow**

1. Open an issue against the factory project; the factory itself can do the work.
2. The PR's CI runs unit tests plus Temporal replay tests against recorded histories of recent runs.
3. You merge. `fact use main` pins the new version and `fact dev` starts a worker generation on it next to the old ones; `fact dev --follow main` does both by itself when `main` moves, without waiting for runs to end (`14-dogfooding-and-safety.md`, Upgrading while it runs).
4. New runs use the new version. Runs in flight stay pinned to the old generation until they finish, then its worker stops.

### Per-project workflows and triage

Each project has its own catalog of workflows, and a triage step picks one for every incoming issue. An incident fix and a feature in the same project can follow different paths.

**Workflows are Python, one or more per project.** A project's workflows live in `.fact/workflows/*.py` in the project's home repository, never in the factory repo, and are built from the factory's step library. A decorator records each workflow's stages so the UI can draw it.

**Where projects live.** Each project has a home repository with a `.fact/` folder: `project.yaml` (its repositories and merge order, task source, runner pool, budgets, its concurrency cap, step limits (with the default harness, `step_defaults`), merge policy, triage rules, the planning workflow (`workflows.plan`), the paths a planning session's commit may change), `schedules/<name>.yaml` (its scheduled tasks, `12-integrations.md`), `workflows/*.py` with each workflow's settings beside it in `workflows/<name>.yaml` (prompt and fix limit per stage; harnesses are set in the workflow's code, `09-runners-and-harnesses.md`), `hooks/<hook>.py` (its project hooks, `route` first: which workflow a task runs, `09-runners-and-harnesses.md`, Choosing a workflow) and `prompts/`. The factory repo holds only the factory, its step library (`fact.sdk`) and its factory settings in `fact.yaml` (`05-domain-model.md`); the registry mapping each project to its home repository is data in the factory database. Step limits (timeout, turns, permission mode per step executor) have defaults in the SDK's code; a project's `step_defaults` overrides any of them.

- **Single-repository project**: the home is that repository.
- **Multi-repository project**: the home is a small dedicated config repository (for example `<product>-fact`) by default, so changing a workflow never needs a PR on product code. Pointing the home at one of its repositories, such as the backend, is also allowed.
- **Per-repository commands** (setup, lint, test, build) live in each repository's own `.fact/repo.yaml`, so they change together with that repository's code. `setup` runs once per run, right after the workspace is prepared; fact's own setup runs `uv sync` and `pre-commit install --install-hooks`, so commits in a workspace run the repository's hooks.
- **Loading and pinning**: each project gets its own Temporal namespace and task queue (`wf-<project>`), served by its own runners, which load its workflows from a checkout of the home repository at a fixed SHA. A run is pinned to that SHA plus the factory version. Its control and workspace activities run on those runners too, its workspace steps in the sandbox (`19-cloud.md`, Control and runners).
- **Changing a project's workflows** is a PR on its home repository, which the factory can make itself like any other change.
- **Trust**: project workflow code runs on the project's own runner, never in a factory process, with Temporal access to its own namespace and GitHub tokens for its confirmed repositories only (revised 4 Dec 2026, `16-decisions.md`, Project isolation), so any project may bring workflow code. A project's workflows are loaded only once it is active, its config merged on its home; a `.fact/` not merged yet is only ever checked in a sandbox (`14-dogfooding-and-safety.md`, Repository code runs in a sandbox).

**The factory project (decided 30 Nov 2026).** The work the factory does for itself rather than for a product is a project too: `_factory`, a system name (it starts with `_`, which no name a person chooses may; `16-decisions.md`). Onboarding a project (`12-integrations.md`) is its first workflow; AI edit (`edit`: an interactive session that changes a project's `.fact/` and opens a PR a person merges, `16-decisions.md`, AI edit) its second; creating a repository from scratch comes later. AI edit is the exception to the factory paying and running on its own pool: it runs on its subject project's runner pool, and its cost counts toward that project. Its `.fact/` ships with fact (`factory/.fact/` in the factory repository) and is loaded from the factory's pin, never from a home clone, so it changes only with an upgrade; it is versioned like any project's (its config version the tree hash of that folder) and served on `wf-_factory`. It has no `project.yaml` a person edits, so its runner pool is a factory setting (`factory.runner_pool`; the organization's config from M8). Its tasks are internal tasks with a subject, the project each works on, whose repositories make the run's workspace; the factory project pays for its runs. Being a project rather than an exception keeps one path: its runs have tasks, stages, gates, costs and a run page like any, and Temporal makes them durable.

**Versions are pinned, with no upgrades.** A run always finishes on the workflow version it started on. To move a run to newer code, you stop it in the UI and restart it on the latest version. Stopping keeps the run's branches and PRs in every repository, so the new run picks up where the old one left off: it starts from those branches, reuses the open PRs, and gets a handoff note with how the old run ended and why, the last step reached and a summary of its agent steps. Every run end leaves that note, not only a stop, so the run after a `failed` or `needs_human` end starts knowing what the last run did too. Each worker version keeps running until its last run finishes or is stopped, and the UI lists versions with their run counts.

**What exists today (M2-06).** Stop on the run page, which asks for a reason (`POST /api/v1/runs/{id}/stop`; `fact stop` until #37), cancels the workflow with the reason. `FactWorkflow` handles the cancellation itself (the `StopSteps` component of the run, `fact.sdk.stop`): no new step starts, a running agent or shell step is stopped, then it writes a handoff note to the artifact store (`runs/<run>/handoff.md`: the reason, the last stage reached, the last commit pushed in each repository, the PR links and each agent step's summary), tears the workspace down, and records outcome `stopped` last; the workflow completes normally with that outcome. The remote branch and the PR stay. Run now then starts the task on the newest version: the workspace resumes the task branch from `origin`, `open_change_set` reuses its open PR, and `POST /api/v1/runs` passes the latest finished run's note as `RunInput.handoff_ref`, rendered at the end of each agent session's task block. A stop is not the only end that writes one: every end the lifecycle records (`succeeded`, `nothing_to_do`, `failed`, `needs_human`, `stopped`) writes the note before it records the outcome (`StopSteps.write_note`, best effort: a note that fails to write never changes the outcome), worded by how the run ended (`ended needs_human: <summary>`, `failed: <summary>`, `was stopped: <reason>`). The next run gets the latest finished run's note whatever its outcome, and none when that run left none (a forced stop or a run recorded from Temporal runs no workflow code) or was a planning run whose draft was discarded. The stopped run lost no commit: the step it interrupted checkpointed before the handoff note and the teardown (Checkpoints), and the note names the last commit pushed in each repository; what the interrupted session left uncommitted is pushed as one `wip:` commit, which the note names as unfinished work (a step under a path limit excepted). The cancellation is processed by the run's own pinned worker version: a run pinned to a version no worker runs (or started before M2-06) never ends `stopped`; stop it, then delete its `<data_dir>/workspaces/<run_id>` by hand.

**How pinning is built (M1-13): Worker Deployment Versioning.** temporalio 1.36 and the Temporal server (the 1.32 dev server included) support Worker Deployment Versioning with a pinned behavior, so fact uses it rather than only recording versions:

- `python -m fact.worker` loads each registered project: it resolves the home repository's default branch SHA (`git ls-remote`), clones the repository detached at that SHA into `pinned_dir/projects/<project>/<sha>` (reused when present) and imports `.fact/workflows/*.py` (files starting with `_` are skipped) under module names unique to the project and SHA. A project that fails to load is logged with the failing file and skipped; the others still start.
- Each project is one worker deployment named `wf-<project>`, polled on task queue `wf-<project>`. The build id is the version id `<factory SHA, 12 chars>+<config version>`, the config version being the git tree hash of `.fact/` at the loaded SHA, so a home commit outside `.fact/` keeps it (it fits the 64-character `worker_version` column; a factory that is not a git checkout is `unknown`). A generation recorded by a pin from before config versions keeps its `<factory SHA, 12 chars>+<home SHA>` build ids. The default behavior is `PINNED`, and on start the worker makes its version the deployment's current one, so new runs go to it; startup fails if it cannot.
- Every run records its version: `FactWorkflow.execute` reads the build id from `workflow.info().get_current_deployment_version()` and passes it to `record_run_started`, which stores `worker_version`, `home_sha`, `config_version` and `fact_version`.
- Several versions run side by side: one control worker and one runner per worker generation, kept while Temporal reports any of its versions `DRAINING`, so a run pinned to an older version always has its worker, across restarts and reboots too (`14-dogfooding-and-safety.md`, Upgrading while it runs). Built for `fact dev --pinned` (#135); `fact dev` from the source tree still runs one generation at the projects' heads. Within one worker process, a project's config versions also run side by side: a new `.fact/` version gets its own set of Temporal workers next to the old one's, which stop once Temporal reports it `DRAINED` (#84, `fact.worker.config_versions`).
- `fact dev --follow <ref>` upgrades by itself: once `<ref>` moves (a project's home moving needs nothing: the running worker loads its new config version), it pins `<ref>`, restarts the API and starts the new generation next to the old ones, whatever runs are active. `--on commit` (the default) upgrades on every new commit; `--on version` upgrades only when the fact version (semver) at `<ref>` differs from the pinned one.

**Long human waits are fine.** A gate is a Temporal wait on a signal or update. It can last weeks, costs nothing while waiting, and survives restarts. The only cost is that its worker version has to keep running until the run ends.

**Planning comes first.** Refresh, grilling, triage, the plan and the subtask breakdown all happen in the Planning phase (below). An execution workflow starts only once its issue holds an approved, or auto-approved, plan.

**Example: two workflows in one project**

| Stage | `feature` | `incident-fix` |
| --- | --- | --- |
| Implement → tests | Yes | Yes |
| Deploy preview | No | Yes: the project's preview command (for example a staging deploy or a preview build) |
| Gate | Approve spec | "Verified on preview", with the preview link |
| PRs → CI → review → merge | Yes | Yes, with a higher notification priority |

Preview deploys are never left to an agent: each project configures them as steps with its own conditions (some projects get previews from external tools when a dev branch is pushed). They will be designed when the first project needs them.

### Experiments

An experiment tries an alternative path on a share of a project's runs, so its effect shows in the runs' own metrics (cost, tokens, turns, wall time, outcome, usage windows) next to the runs that kept the default (`05-domain-model.md`, Terms).

- **Declared in project config**, any number at once, under `experiments` in `.fact/project.yaml`: each experiment lists its variants, each with the probability a run gets it and an optional `payload` (any YAML mapping, handed to the code as is). The probabilities add up to at most 1, and the rest of the runs get the default. One variant at 0.1 means a tenth of the runs try it and the others run as they always did. `default` is reserved: no variant takes that name. Like any project config, a change takes effect with the next worker generation; deleting an experiment ends it.

  ```yaml
  experiments:
    shorter_prompt:
      variants:
        trimmed:
          probability: 0.1
          payload: {max_words: 400}
  ```

- **Assigned once per run, when it starts**, by hashing the experiment's name with the run's id into a number between 0 and 1 and taking the variant whose share of that range it falls in (as GrowthBook does): random across runs, independent between experiments running at the same time, and the same answer if the start is retried. Every run of the project takes part, scheduled or manual; a variant cannot be forced. The assignments are fixed for the run's whole life, restarts and resumes included. A later run of the same task is assigned afresh.
- **Only enabled variants are passed.** A run's *experiments* are a mapping from each experiment that gave it a variant to that variant's name and payload; an experiment that gave it the default is absent, so code only ever checks whether its experiment's key is there. The mapping is recorded on the run in the factory database and is the same everywhere in the run. Which experiments were active for a run that got only defaults follows from its pinned project config (`home_sha`). Results are queries joining runs to their steps' metrics; there is no CLI or UI for experiments for now. Renaming an experiment or a variant is not supported: its later runs read as a new one.
- **Readable everywhere in the run.** The workflow (the framework's code and a project's own) reads the run's experiments from its input, and every activity the run calls receives them without any step passing them along: the step library, a harness adapter and a project's own steps read them the same way.
- **A variant does nothing by itself.** Code branches on the run's experiments. A variant that no code reads changes nothing, which is how a project can declare an experiment before the code that acts on it ships.

### Steps and acceptance

Checks are run by the factory with the project's own frameworks, never reported by an agent, and each failure is fed to a new agent session in the same sandbox. Everything up to a clean, reviewed change happens before any PR is opened.

```python
@workflow.defn
class Standard(FactWorkflow):
    stages = ["implement", "checks", "review", "learn", "classify", "open_prs", "ci", "merge"]

    @workflow.run
    async def run(self, issue: Issue) -> RunResult:
        await self.agent("implement", prompt="implement.md")
        await self.until_green(["lint", "test"], fix_prompt="fix_checks.md", max_attempts=3)

        review = await self.agent("review", prompt="review.md")
        if review.findings:
            await self.agent("address_review", prompt="address_review.md", context=review)
            await self.until_green(["lint", "test"], fix_prompt="fix_checks.md", max_attempts=3)

        await self.agent("learn", prompt="learn.md")
        route = await self.classify()  # "auto_merge" or "human_review"
        prs = await self.open_change_set(label=route)
        await self.until_ci_green(prs, fix_prompt="fix_ci.md", max_attempts=2)

        # Open until merged or closed; each @sofact-dev comment starts a new session
        async for comment in self.comments_until_merged(prs, auto_merge=(route == "auto_merge")):
            await self.agent("address_comment", prompt="address_comment.md", context=comment)
            await self.until_green(["lint", "test"], fix_prompt="fix_checks.md", max_attempts=3)
            await self.push(prs)
            await self.until_ci_green(prs, fix_prompt="fix_ci.md", max_attempts=2)
```

The example is the target shape. What exists today (M1, plus M2-01 gates) is the shorter `Standard` in `.fact/workflows/standard.py`: prepare and setup (each repository's `setup` commands, such as installing dependencies and git hooks; a failure ends the run `needs_human`, as the branch as it is needs a person), run by the framework before the first step that needs the workspace and before anything else touches it; then a resumed task branch the base moved past takes the base (`sync_with_base`, its conflicts resolved in the set up workspace), and setup runs once more only when that merge changed a file setup reads, read from the merge itself, so every later step runs on the current base (`16-decisions.md`, A resumed branch takes the base once set up), implement, `checks` (the `Checks` step), review (`writes=False`, so it never checkpoints) and address review, each writing step followed by its checkpoint (Checkpoints, above), learn, then `ship`, the `ChangeSet` step: open the PR, the CI loop (at most 2 `fix_ci` sessions; a PR GitHub reports as conflicting with its base gets the base merged instead, `sync_with_base`: a merge commit, conflicts resolved by a `resolve_conflicts` session, then the checks and a push), then (since M2-05) notify `prs_ready` and wait for review (stage `wait_for_review`; GitHub's review flow since #94, below) until every PR is merged or closed, ending `succeeded` with its change set output in state `merged` (all merged) or `closed`; its stages are declared once, as class attributes (`implement = Agent(...)`, `checks = Checks(...)`, each id the attribute's name), and the manifest is derived from them plus the lifecycle stages; the framework's run method runs `steps()` inside the lifecycle, which posts the cost comment once at the end (see the table below). Since #13, once CI is green, `ChangeSet` classifies the change set (`fact.sdk.classify`: stages `classify`, the read-only session, and `label_prs`, which labels the PRs, adds the `## Review` section and records the classification in its step outputs). There is no comment stage yet. Since #14 the merge follows the classification: a change set routed `auto_merge` by a `ChangeSet` whose `auto_merge` is on is merged by fact through the `merge_change_set` control activity, which checks that each PR's head is still the commit CI passed on and that CI there is green, then merges with the step's `merge_method` in the recorded repository order; the run ends `succeeded` (change set `merged`) and sends no notification at all (no `prs_ready`, no `run_finished`). If GitHub refuses the merge because the base moved on (the PR is `dirty` or `behind`), it merges the base, pushes, waits for CI and classifies again, at most twice; a change set routed `human_review`, auto-merge off, any other refusal or the cap relabels the PRs `fact:needs-review` with why, sends `prs_ready` with the classification's reasons and waits for review.

- **Checks**: the `Checks` step runs the project's lint and test commands (for example `ruff`, `pytest`) as shell steps in the run sandbox. On failure, the output goes to a fresh fix session (a new attempt of the `implement` stage); `max_fixes` caps the fix sessions, then its `on_exhausted` slot asks at the `needs_human` gate: approve loops again, reject ends the run `needs_human`, with no PR. A fix session that does not pass asks there too, but one whose question a person stopped ends the run `needs_human`, and one whose activity failed ends it `failed`. Since M2-03 a gate notifies you (`gate_waiting`, once per gate), and the framework notifies when the run ends: `run_failed` when it ends `failed` or `needs_human`, `run_finished` for `succeeded` (change set `merged` or `closed`), `nothing_to_do` or `stopped`. Since M2-05 `prs_ready` comes once CI is green, before the wait for review (see `11-ui-and-notifications.md`).
- **CI**: `ChangeSet`'s CI loop runs `wait_for_ci` on each PR's head commit: a control step (stage `wait_for_ci`, executor `github`) that polls check runs and commit statuses every 30 s until every check is complete on two polls in a row, or 60 minutes pass. Each poll is a short activity with a workflow timer between polls, so no activity is held for the wait. While no check has appeared, each poll reads the PR's mergeability: GitHub runs no CI on a PR that conflicts with its base, so a conflict ends the wait at once (the loop sees `conflict`) and the workflow merges the base (`sync_with_base`), pushes and waits again. The base is never merged just because it moved on: only GitHub's answer decides. A repository with no checks at all after 5 minutes on a PR that does not conflict passes. Failed GitHub Actions job logs go to the artifact store; a fresh `fix_ci` session gets an excerpt of each that shows where it failed (4 KB) and the whole log in its workspace, outside every repository (a new attempt of stage `fix_ci`, which loops to `open_pr`); its commit is pushed as the next `open_pr` attempt, and CI is awaited again. `max_ci_fixes` caps the fix sessions. CI is always read again after a fix: one that commits nothing reads it again on the same head (a person may have re-run a flaky job; green goes on to classify and merge), counted as a fix used. A `fix_ci` question answered after the run's fresh workspace took the base (`BaseSyncSteps.catch_up`, counted in `base_merges`) is not resumed on the stale failure: the session ends `superseded` (`AgentSteps.session(..., supersede_on_base_merge=True)`, the person's note queued for the next session as an instruction), and the loop pushes the merge and reads CI on the new head, a fix not counted; a fresh `fix_ci` follows if it is red. No agent is told the branch moved: the workflow reads the branch and CI again. The loop gives up (`needs_human`; `ChangeSet` then ends the run `needs_human` with the PR left open, no gate) when the fixes are exhausted, a fix session does not pass, or CI never finishes.
- **Sessions**: each agent role (implement, fix, review, address review, learn, address comment) is its own session, in the same sandbox and on the same branches.

  **Learn**: after the review and before classifying, an agent session runs the `learn` skill to update the repository's context files (`CLAUDE.md` or `AGENTS.md`, `docs/`) to match what the change did, as part of the same branch. Context lives entirely in the repositories for now. It writes no PR text (`pr_text=False`) and may change only `docs/**` and `**/*.md` (`paths`, below); the PR title and summary come from the implement session, and from an address session whose change alters what the PR does (`07-reference-workflow.md`).
- **Classify**: rules first (project policy, paths touched, diff size), then an LLM classifier for what the rules leave open. The result is a label on every PR of the change set.

  **Classify, first version (decided 26 Nov 2026, M3; built in #13, merging by the route in #14, checked end to end in #7).** Once classify exists, a human review is no longer the default: a change set needs one only when a signal says so. The signals:
  - **Ambiguous spec and assumptions**: the implementation session says whether it found the spec ambiguous and lists the assumptions it made; both go in the PR description so a person can review them.
  - **Security**: a security check of the change.
  - **Database schema changes.**
  - **API surface changes.** A published API never changes: a deterministic test fails the build when a previously published route is changed or removed.
  - **Risk and reversibility**: an LLM classifier rates the change high or low risk, and says whether it is a one-way door (hard to undo, so more committing and more important to review) or a two-way door.

  How it works:
  - **When**: once the change set is ready to go, after CI is green, so the whole change can be judged. Order: open PRs, CI green, classify, then merge or wait for review.
  - **Per project**: classify is a project step with its own prompt (`.fact/prompts/classify.md`) and its own deterministic checks. Path globs in the `ChangeSet` step's `classify` (`ClassifyRules(schema_paths=..., api_paths=..., always_review_paths=...)`, such as `.fact/**`, `.github/**`) raise signals with no LLM. Built: the `classify_signals` control activity raises `schema_change`, `api_change`, `always_review` and `review_before_merge` from the paths each PR changes as GitHub lists them (never the workspace's git), `api_breaking` when a JSON file under `api_paths` (the OpenAPI snapshot) loses or changes anything (additions are `api_change` only), and `task_closed` when the task source says the task was closed during the run. It takes the globs from its input, which the step fills from the workflow code the run runs (its loaded version, never the run's branch), and reads the task source from the project's registered checkout. Built (#13, #14): the session, the decision (`fact.sdk.classification.decide`, which also routes to `human_review` when the session or the signals give no valid answer) and the output below.
  - **The LLM part**: one read-only agent session gets the diff, the task and its acceptance criteria, the review result and the project's prompt, and answers `risk` (high, low), `door` (one-way, two-way) and `security_findings`, each with a reason.
  - **Decision**: `human_review` if any signal holds: the implementation found the spec ambiguous (unless the step's `classify` sets `review_spec_ambiguous=False`; the session still sees it), a security finding, a schema change, an API surface change, high risk, a one-way door; else `auto_merge`. Assumptions alone do not force a review.
  - **A deployment approval (decided 12 Dec 2026, #929)**: a CI job waiting for a person to approve its deployment (a GitHub environment's required reviewers) is not a running check: CI settles without it, and a change set whose CI waits on one goes to `human_review` whatever the classification and `on_green` (`merge_all` too, like a `review_before_merge` path), its reasons naming the environment with the Actions run's link to approve it. fact never approves a deployment. The PR merges once approved and CI is green on its head, the approved job included; the review wait reads CI again once that job finished, and a red one, a rejected deployment included, takes the CI fix path.
  - **Assumptions**: the implementation session answers `spec_ambiguous` and `assumptions`; the assumptions are listed in the PR description, which becomes the squash commit's body, so they stay in git history for later review. Asking a person mid-run when the spec is ambiguous (a gate) waits for the planner (M6).
  - **API compatibility** (fact's own repository): a committed `api/openapi.json` snapshot and a test comparing the live schema with it. A removed or changed route or field fails; an added one fails until the snapshot is regenerated, so every API change shows as a diff of `api/openapi.json`. The same file feeds the UI's TypeScript types. Breaking compatibility is allowed only when the task explicitly asks for it, and such a change always needs a human review, whatever the project config says.
  - **Output**: a `fact:auto-merge` or `fact:needs-review` label on each PR, and a Review section in the PR description: the signals that fired, risk and door with their reasons, assumptions, security findings. `prs_ready` notifies only for `needs-review` and shows the reasons.
- **Wait for review, target (decided 27 Nov 2026)**: the wait also reads each PR's reviews: an approval merges it once CI is green (it holds through fact's own pushes), and a review requesting changes starts a `review_reply` round (`converse`), as in `07-reference-workflow.md`; each PR ends on its own and the run waits for all.
- **Wait for review (M2-05, review flow since #94)**: `ChangeSet`'s review wait (`ReviewWaitSteps.until_reviewed(prs, on_review)`, `fact.sdk.review_wait`) keeps the run open until every PR is merged or closed. Each wait is a gate-like step (stage `wait_for_review`, executor `gate`): the run shows `waiting` and the wait is human wait time, but GitHub answers it, not `answer_gate`, so the Inbox cannot. The `wait_for_review` control activity reads each open PR and its reviews every 60 s, each round one attempt of the activity (one that finds nothing fails `NOTHING_YET` and Temporal retries it 60 s later, so no activity is held and the run's history does not grow per round), and returns the first event per PR: `merged`, `closed`, `approved` (an `APPROVED` review on any commit, by a person with `write`, `maintain` or `admin` permission on the repository, newer than every `CHANGES_REQUESTED` review, with the commit it approved), `changes_requested` (a `CHANGES_REQUESTED` review by such a person that the run has not handled: the workflow passes the handled review ids and keeps them in its state) or `commented` (an unhandled `COMMENTED` review by such a person, newer than every `CHANGES_REQUESTED` review, with a body or inline comments; an approval returned with it overtakes it, so it starts no round). All of a run's waits share 30 days (`POLL_RETRY` within that, unlimited attempts of at most 10 min each). `ChangeSet` merges an approved PR alone once CI is green on its head (the CI loop), with the step's `merge_method`, whatever its `auto_merge` says; the approval holds through fact's pushes: a merge refused as out of date takes the base and loops CI and the merge again, at most `max_approved_syncs` (5) times, then ends the run `needs_human`; any other refusal waits for a person. A merge at a commit other than the approved one gets one comment linking what fact pushed after the approval (`post_comment`). Each round reads each open PR's head first: one that is not one of the run's own commits (`fact.sdk.heads`: its pushes and the task branch's head at its first workspace) is the round's `taken_over` event, which ends the run `needs_human` before any review is acted on (`07-reference-workflow.md`, A head fact did not push). A review requesting changes runs `converse` with the `review_reply` prompt over the review and every comment since fact last pushed (or last replied); `implement` calls the workflow's `rework(context)` (`Standard`'s: implement, checks, agent review, learn), then `ChangeSet` pushes to the same PR and runs CI again (no `classify`), `reply` changes nothing; then review is re-requested from the reviewer. A Comment review gets a reply-only round: the same session with `reply` as its only decision, its replies posted, no rework, no review re-requested and no `prs_ready`; its `wait_for_review` step ends passed and the PR waits again. A `review_reply` session that does not pass ends the run (`needs_human` when blocked). Single repository only: a session must not change a repository whose PR is already merged and answers `blocked` instead (prompt rule). The run ends `merged` when all merged, else `closed`; a failed wait (30 days, or GitHub refusing) ends the step `needs_human` and fails the run, keeping the workspace. Because the run is pinned to its worker build, a worker restarted on new code while a run waits leaves it stalled (see "Versions are pinned" above).
- **Merge**: auto-merge is a setting of the `ChangeSet` step, on by default (decided 26 Nov 2026, built in #14; moved from the project to the step 29 Nov 2026): a change set classified `auto_merge` is merged by fact through the GitHub App, with no agent, once CI is green on the exact head commit; the merge method is the step's `merge_method` (`squash`, `merge` or `rebase`, default `squash`). The run ends `merged` and notifies no one. If branch protection refuses the merge, the change set falls back to `needs-review` and notifies. Built (#14, M3): `ChangeSet`'s default `merge` slot merges through `merge_change_set` (the head-SHA guard, then the step's `merge_method`, in the recorded repository order); fact's own repository is classified and merged like any other (`.fact/workflows/standard.py`: `merge_method="squash"`, `auto_merge=True`, and until 1.0 no path forcing a review).
- **Merge queue (decided 27 Nov 2026)**: a project whose base branch uses a GitHub merge queue replaces `ChangeSet`'s `merge` slot with the library step `QueueMerge`. Once CI is green on the head, it enqueues each PR at that head (GraphQL `enqueuePullRequest` with `expectedHeadOid`, the head-SHA guard) instead of merging it, then waits, holding no compute, until GitHub merges it or drops it from the queue. The queue tests each PR on top of the base and every PR ahead of it (the `merge_group` CI event), so no run merges the base just because the base moved on. A PR dropped for a conflict or for checks failing on its merge group goes back through the base-sync and CI loop like a `dirty` PR (counted in the same cap), then is enqueued again. Several PRs are enqueued one at a time in the recorded repository order. `Standard` keeps the direct merge; fact's own workflow uses `QueueMerge` once its repository has a queue.
- **Comments**: a PR comment that mentions the factory sends a signal to the run, which stays open until its PRs merge or close. The fact GitHub App sees every comment; v0 finds them by polling with the App's token (no public URL needed), webhooks come once fact is hosted. Comments may use `/fact` or `@sofact-dev`, the App's handle.

### Review evidence and extra gates

Every PR carries the evidence a reviewer needs, built by the factory from run data rather than written by an agent, and extra gates plug in as more checks with capped fix loops.

| Item | What it is | Phase |
| --- | --- | --- |
| Scripted PR description | Title and summary written by the agent as a step output; the rest (issue, refreshed context, check results, run link, sibling PRs) filled in from run data by the project's template (`.fact/templates/pr_body.md`, else the default; built: `ChangeSet`'s `describe` slot), the framework adding only `## Review` and its footer | v0 |
| Cost comment | A PR comment with time, turns, peak context, tokens (uncached input, cache read, cache write, output: each summed over every turn of the session, each billed at its own rate) and cost per step attempt with usage (an agent step, or one that reported tokens or a cost; the run page's Usage section shows the same) and per harness and model (marker `<!-- fact:cost -->`); `FactWorkflow.execute` posts it once, as the run's last step, on every ending that opened a PR (`merged`, `closed`, `failed`, `needs_human`, `stopped`). Only usage the harness reported is shown: an unreported cost reads `unknown` and the totals say how many are missing | v0 |
| Review checklist per project | `.fact/prompts/review.md` with the project's rules; always includes "does the change meet the issue's acceptance criteria" | v0 |
| Head-SHA guard | Before an automatic merge, confirm CI passed on exactly the commit being merged | v0 |
| Screenshots | For UI projects, a Playwright screenshot of every screen the change touches, attached to the PR and stored in object storage | Later |
| Preview link | A running preview of the change linked from the PR, using the project's preview deploy command | Later (v0 only for `incident-fix`) |
| Architecture diff | A generated before-and-after diagram of the components the change touches | Later |
| Static analysis | SonarCloud (or similar) findings read from the PR's checks, fed to a fix session, at most 3 passes | Later |

All evidence files go to object storage; the PR and the run graph link to them.
