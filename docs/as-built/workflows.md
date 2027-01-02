# Workflows

How a project's workflow is declared and run: stages and the manifest, step types, retries, the activity contract,
project hooks, the check of a `.fact/` folder and the SDK snapshot. What the framework does around it is in
[run-lifecycle.md](run-lifecycle.md); how versions are loaded and pinned is in
[workflow-versions.md](workflow-versions.md).

## The workflow class

A project's workflow subclasses `fact.sdk.Workflow`, is decorated with `@fact.sdk.workflow(name)`, and writes `async def
steps(self)`. It imports only `fact.sdk` and the project's own `.fact` modules.

```python
@workflow("standard")
class Standard(Workflow):
    harness = claude_code(model="opus")
    implement = Agent("Implement")
    checks = Checks(["lint", "test"], fix=implement)
    ship = ChangeSet(ci_fix=Agent("Fix CI"), rework=implement)

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
        await self.ship()
```

Class attributes set how the run works:

- `harness`: the harness of every agent step that names none ([agent-sessions.md](agent-sessions.md)).
- `sandbox`: a folder of the home's `.fact/sandboxes/`, or `stock`, fact's stock image. None means the project's
  `default_sandbox`, else the stock image.
- `sandbox_args`: extra `docker run` arguments. They come last, after fact's hardening and the runner's own; a runner
  refuses those that weaken the isolation unless its pool's owner allows them, and `fact.sdk.check` reports them
  ([sandboxes.md](sandboxes.md)).
- `light_workspace`: no `setup`, nothing of the repositories executed, started and resumed past the pool's cap (the
  project's chats).
- `fact_docs`: fact's [docs for agents](../spec/site.md#docs) as files in the workspace's `fact-docs/`, beside the
  clones, each time one is prepared (`write_fact_docs`). The stock `chat` has it: its agent reads the SDK reference and
  the authoring rules only when it changes `.fact/`.
- `planning`: the run's branch lands only through its commit ([planning.md](planning.md)).

The workflow file `.fact/workflows/<name>.yaml` may replace a stage's `prompt` and `max_fixes`, and nothing else
([configuration.md](configuration.md)).

## Stages and the manifest

A stage is declared once, as a class attribute, and its id is the attribute's name. Assigning one declaration twice is
refused.

A declaration is a plain `Stage(label, executor)`, a step type, or a `StageGroup` of library stages with ids of their
own. A subclass's declaration replaces its base's.

The stage manifest is derived when the class is created (`sdk/src/fact/sdk/stages.py`). It is the graph a run expects to
follow: each stage's id, label, description, executor, the stage a failure loops back to, and its place. Duplicate ids
and unknown loop targets are refused.

The framework adds its own stages:

- `prepare` before the first stage that needs the runner.
- `setup` and `checkpoint` before the first that needs the workspace; a light workspace gets no `setup`.
- The planning commit's stages (`land`, `plan_pr`, `merge_plan`) after the declared stages in a planning workflow, since
  the commit follows the session.
- `needs_human`, `answer` and `follow_ups` last, when a step may ask a person.

Loops come from the declarations: an `Agent` loops to its `then`, a check to its `fix`, a change set's `review_reply` to
its `rework`. A loop to a `Checks` step goes to its first check.

A stage's `description` is None when its declaration gives none. The framework's texts sit with its stages:
`library_stages.py`, `check_stages.py` for `Checks` and `change_set_stages.py` for `ChangeSet`. `described`
(`stages.py`) picks a library step's: the declaration's `descriptions` by stage id, else the text of the `Agent` or
`Script` filling a slot, else the framework's. An id that is none of the step's stages is refused. A test holds every
stage of fact's own and the built-in workflows to having one (`worker/tests/test_stage_descriptions.py`).

Each stage also has a place in the graph (`place`, `StagePlace`):

| Place | Which stages |
| --- | --- |
| `main_path` | every stage not below, in the manifest's order |
| `alternative_path` | an `Agent` with `then`, and the change set's `fix_ci`, `rerun_ci`, `review_reply`, `sync_base` and `resolve_conflicts`; and a stage `hidden_until_started` |
| `any_agent_step` | `needs_human` and `answer` |
| `folded` | a stage declared `folded=True`, which belongs to the step it follows: `checkpoint`, the change set's `push`, and any of a project's |

An alternative path names the main-path stage it leaves from (`leaves_from`) and the one it returns to (`returns_to`).
An `Agent` with `then` leaves from the last main-path stage declared before it and returns to its `then`; with none
declared before it, it is where the workflow starts, so it is on the main path. `review_reply` has no `returns_to`: it
goes back past the change set, to its `loops_to`. `sync_base` and `resolve_conflicts` leave from `merge` and return to
`wait_for_ci`; a base taken for a conflict seen while CI is awaited, or by a fresh workspace, runs the same stages. On
the main path, `loops_to` is a failure loop. An agent the workflow declares itself and gives to a `fix` or `ci_fix` slot
stays on the main path, since it may be a stage of its own there, as `implement` is.

`folded` and `hidden_until_started` are arguments of `Stage`, `Agent`, `Script`, `Interactive` and `Checks` (there, of
every check), never both. An `Agent` with `then` that is folded is folded. `ChangeSet` takes neither, since its stages
have places of their own, but the `Agent` or `Script` filling one of its slots may.

A stage `hidden_until_started` is an alternative path that shows only once it ran. It leaves from the last main-path
stage declared before it, else from the framework's stage before it (`prepare`, `setup`); with none at all it is on the
main path, always shown. It has a way back only when `returns_to` says so (an `Agent` with `then`): its `loops_to` is a
failure loop. `fact_check` is one, under the last check (`check_stages.py`).

A [workflow version](../spec/workflow-versions.md#workflow-versions) is computed from ids, executors and `loops_to`
alone, so the places and descriptions never make a new one. The run page and Insights draw the graph from the places
([web-run-page.md](web-run-page.md#run-graph)).

Each run stores its manifest at its start. The UI draws a run's graph from it, so an old run keeps the graph of the
version that ran it.

## Step types

A step type read on a workflow instance is its call, bound to the run: `await self.review(context)`.

That call is typed: `Step.__get__` gives it the parameters and the return of the step's own `run_on`, less the run, so
ty and an editor know each step's options with nothing declared twice. A `Script`'s call returns its `output` model, or
`None` when it declares none.

| Step type | What a call does |
| --- | --- |
| `Agent` | one agent session, its answer parsed |
| `Checks` | checks in every repository, looped with fix sessions |
| `Script` | a command of the project, run in the sandbox |
| `ChangeSet` | from the push to the merged or closed PRs ([change-sets.md](change-sets.md)) |
| `Interactive` | a conversation with a person ([interactive-sessions.md](interactive-sessions.md)) |

A gate is a method, `self.gate(stage, details)` ([gates-and-notifications.md](gates-and-notifications.md)).

A required step that does not pass ends the run: `needs_human` when it needs a person, else `failed`. With
`required=False` it is logged and the run goes on, even past an activity that failed.

## Agent

`Agent(label, ...)` runs one session and returns an `AgentResult`: the step's result, and its `answer` validated as the
step's model.

| Option | Default | Effect |
| --- | --- | --- |
| `prompt` | the stage id | the prompt's name |
| `answer` | none | the model the answer is parsed as; one that does not parse fails the step |
| `required` | on | whether a failure ends the run |
| `then` | none | the step that runs after a passed one |
| `pr_text` | on | a passed session may write the PR's title and summary |
| `ask` | on | a blocked session asks a person |
| `writes` | on | each session ends with a checkpoint |
| `paths` | any | the only paths its sessions may change |
| `needs_change` | off | skipped in a run without a change |
| `harness` | the workflow's | its sessions' harness |
| `description` | none | what the step does, in one sentence, for the graph and the step's panel |

A call may name another harness, keyword only: `await self.implement(harness=codex())`. It holds for every session that
call starts (its resumes after a question, and the step it runs as `then`), and the next call starts from the declared
one again. `Checks` and `ChangeSet` take it too: a `Checks` call's fix sessions, and a `ChangeSet` call's CI fix,
`redescribe`, classify, review reply and conflict resolve sessions with the checks a base merge runs again, run on it.
The `rework` a `ChangeSet` calls is workflow code and passes its own, as a slot of the project's own does; only the
default slots get the call's harness. A chooser passed there is called before each of those sessions
([agent-sessions.md](agent-sessions.md#chosen-from-what-the-machine-has)). Any other value is a `TypeError` naming the
step.

Nothing of it is kept on the declaration, which every run of the workflow shares: the harness travels with the call
(`ChangeSetFlow` holds a `ChangeSet` call's).

No harness's secret is required for a version to load. A session whose secret the runner lacks pauses the pool when it
starts ([runner pools](runner-pools.md#runner-configuration-errors)), whether its harness is declared or named by the
call.

A writing step checkpoints at its end, whatever its outcome, a stop included ([pushes.md](pushes.md)). Path limits are
in [agent-sessions.md](agent-sessions.md).

A session writes the PR text only when it passed and answered a non-empty `title`; its summary then comes with it. Until
one does, the first passed session's summary is the fallback. Fix sessions never write it, since they describe a delta
and not the change.

Every passed session's `assumptions` and its verdict that the spec is ambiguous are kept for the PR, whatever `pr_text`
says.

The title rule exists because every answer has a `summary`: without it, each later session would replace the PR's
summary with its own notes.

## Checks

`Checks(["lint", "test"], fix=implement)` runs commands of each repository's `.fact/repo.yaml`. Each check is a stage of
its own, with its own attempts and status. The step's own name keys only its settings in the workflow file.

A stage's status is its latest attempt's, so with one shared stage a clean run would read as a retry, and a passing test
would hide a failed lint.

Every check runs each round, one after the other across the repositories, and a failure stops none. One fresh fix
session then gets every failure, at the `fix` agent's stage, with the prompt `fix_checks`.

The checks stay one step with one fix limit: as separate steps, a test fix could break lint unseen until CI.

`max_fixes` (3) counts fix sessions, not check runs, because sessions are what costs money.

The failures go to the session as untrusted data, at most 32 KiB in all and 20 failures shown, each with its share. The
rest are counted. Each names the file holding its [whole log](change-sets.md#a-failed-checks-whole-log).

`lint` may fix files itself. `shell_step` commits what it changed (`style: lint fixes`), passed or not, and the run
pushes it before the next check, so only what it could not fix reaches a session. The commit is made there, not by the
checkpoint, so a dry run keeps the fixes too.

When the run's change touches the home's `.fact/`, the framework adds the check `fact_check`, which runs
`fact.sdk.check` on it. A separate activity, `fact_dir_changed`, answers whether it does, so a run that leaves `.fact/`
alone records no extra step.

Once out of fixes, or after a fix that did not pass, the step asks at the `needs_human` gate. Try again loops again with
a new set of fixes, and its note goes to each fix session. Stop stops the run. A gate rejected through the API ends it
`needs_human`.

Another round after a failed fix session would only spend more, so it goes straight to the person.

A fix session a person stopped ends the run `needs_human`, and one whose activity failed ends it `failed`. Neither opens
a second gate.

The three slots `run`, `fix` and `on_exhausted` can each be replaced by a callable of the same shape. With
`script=Script(...)`, that script is the whole check, at the step's own stage: code a repository brings is then checked
in the sandbox, never in a factory process.

## Script

`Script(label, run=[argv], input=Model, output=Model)` runs a project's own command through the `script_step` activity,
in the run's runner. The script imports nothing of fact. The contract for script authors is
[script-steps.md](../guides/script-steps.md).

`await self.deploy(value)` validates the input, runs the command, and returns its result validated as `output`. The
result is validated in the workflow, which alone knows the project's model: the worker does not import it.

A result that does not match makes the step `failed_error` on its row too, and ends the run `failed`. Exit code 2 ends
it `needs_human`, any other failure `failed`.

`max_duration` defaults to 15 minutes; the activity gets 60 seconds more to report. Only a runner error is retried.

The script's output and notify events are read after it exits, and are recorded and sent whatever the outcome. Reading
them at the end keeps the protocol to plain files on every runner.

Its `usage` events, one per model call (`fact.core.step_protocol.ModelCall`), are added up on the step whatever its
outcome, a stop included: the tokens, the cost (NULL once one call has none) and, in `steps.served_model`, the model of
the most calls, the latest on a tie. Such a step has a model and no harness. Without a cost it counts as an unknown one,
by the one rule of `fact.api.unknown_costs`; a script that reported no usage counts nowhere.

`workspace=False` runs it in the step's own folder, with no clone as its working directory.

A script writes by default, so it checkpoints like an agent step. One with an effect outside its sandbox declares
`external=True` and how it runs in a dry run: `dry="self"` runs it with `dry: true` in its context, `dry=<output>` skips
it and returns that value. `fact.sdk.check` requires the choice.

`env` holds strings and `secret(name)` references. The activity's input and the step's recorded inputs carry the names;
`script_step` fills the values from what the pool supplies (`fact.worker.secrets.fill_script`), for that command alone,
before it starts it. A missing one ends the activity with its names in `outputs.missing_secrets`, and the step raises
`MissingSecretError` in the workflow ([runner configuration errors](runner-pools.md#runner-configuration-errors)). When
the script is an interactive step's `check`, the person is told and the check counts as not run, since the agent cannot
fix the machine. A `ChangeSet`'s [classifier](change-sets.md#the-classifier) catches it too: the run goes on without its
answer.

## Notifications

`self.notify(title, body, link=, severity=, icon=, chat=)` (`fact.sdk.workflow_notices`) tells a person something ([the
feature](../spec/workflow-sdk.md#a-workflow-tells-a-person)). Each call is one `step_notice`, keyed `<run
id>:notice:<n>` by a counter in workflow state, so a replay or a retried activity repeats none. A dry run sends none,
and one that cannot be sent is logged.

A title over 300 characters, a chat label over 40 or an unknown icon raises, which is a [workflow code
error](run-lifecycle.md#workflow-code-errors). `self.task_name`, the task's title shortened to 200 characters, is what
to start a title with: an internal task's title has no limit.

To decide, a workflow reads `self.started_by_person`, `self.merged_by_fact` (every PR of the change set merged by fact,
none by a person) and `self.nothing_to_change` (the agent's reason, None once the run has a change set).

## A run without a change

A run has no change when no repository has a commit ahead of its base, nor an uncommitted or untracked file. The answer
is asked of the workspace, and kept once true.

Steps that handle a change are then skipped: `Checks` runs nothing, `ChangeSet` opens no PR, and an
`Agent(needs_change=True)` returns a passed result marked `skipped`, with no answer and no `then`. A skipped step
records no row, so the run graph shows its stage skipped.

`Checks(needs_change=False)` runs whatever changed. Sessions called directly, as fixes are, are never skipped.

## Retries

Each activity has its own policy in its spec.

| Policy | Used by | Attempts |
| --- | --- | --- |
| no retry | agent steps, resumed only by `AgentSteps.session` | 1 |
| infrastructure | shell, script, git and control steps, each CI poll | 5 |
| poll | `wait_for_review`: an attempt that finds nothing fails, retried after 60 s | unlimited, 30 days in all |
| long wait | `wait_for_answer` | unlimited, 30 days in all |

A check that fails is a result, not an error: only infrastructure errors raise, so only they are retried.

## Activity contract

Workflow code calls activities by name, and `fact.sdk` never imports `fact.worker`. The names, queues and input models
are in `fact.core`. Why: [Activity contract by name](../adr/2026-11-25-activity-contract-by-name.md).

Every activity has an `ActivitySpec` (`core/src/fact/core/activity_specs.py`): its zone, maximum duration, retries,
cancellation, and whether it is `external`. `call_activity` applies it, so no workflow or step sets a queue or a timeout
by hand. The worker refuses to register an activity with no spec.

- **Zone**: `control` activities go to the control queue. `workspace` ones go to the queue of the machine that holds the
  run's workspace, named by its handle; only `prepare_workspace` goes to the pool's queue ([workers.md](workers.md)).
- **Duration**: 10 minutes by default, 60 for an agent step, 30 for git steps that push or merge. A step may ask for its
  own.
- **Heartbeats**: the worker heartbeats every activity each 30 s, with a 2 minute timeout. An activity never does it
  itself.
- **Cancellation**: `wait` on the steps that change a workspace, so a stop tears it down only once they have ended;
  `try` elsewhere.
- **External**: an effect outside the run. A dry run never calls such an activity and gets a stub result.

Payloads hold artifact references, never logs, transcripts or diffs. A step's summary is at most 2048 bytes and its
outputs 64 KiB.

A step that ends `failed_error` with a summary has it on its row as `outputs.error`, unless its outputs already name one
(`recorded_outputs`, `worker/src/fact/worker/step_row.py`). This covers a step whose activity raised, which has no other
outputs. It is added to what the API is sent alone, not to the result the workflow gets. So when the workflow writes the
row's outputs again (what a checkpoint changed, a refused path), the API keeps the `error` already there (`keep_error`,
`api/src/fact/api/step_writes.py`). An agent step's outputs that hold that `error` alone are not its answer: its Output
tab shows the session's last message with the error, and a scorer gets no answer.

`untrusted_block` wraps text from a source fact does not trust, with every delimiter inside it escaped, and cuts the
text to fit.

## Project hooks

A project hook is project code the factory calls outside a run: one pure function in `.fact/hooks/<hook>.py`, marked
with its `fact.sdk` decorator and checked like workflow code. `route` is the only one.

`route(task)` returns the workflow class a task runs on. Every project needs exactly one, in `hooks/route.py`; a project
that extends a base gets the base's. fact's own sends every task to `standard`.

The API calls a hook by running the framework workflow `fact.hook` on the project's workflow queue, so project code runs
in the project's worker and not in the API. Why: [Project code never runs in the
factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md).

Its result carries the build id of the version that answered. An unknown hook, one that raises, or a result that is not
a workflow of the version fails it at once, with an error naming the cause.

When a start routes, and what happens when routing fails, is in [run-start.md](run-start.md). Why a hook: [Workflow
routing is a project hook](../adr/2026-12-10-workflow-routing-is-a-project-hook.md).

## Checking a `.fact/` folder

`python -m fact.sdk.check .fact` (or `fact-check .fact`) prints one line per problem and exits 1 on any. It checks that:

- `project.yaml` loads and its `fact` range includes this version, and `repo.yaml` loads when there is one;
- workflow, hook and scorer files import only public names of `fact.sdk`, and never call `execute_activity` (read from
  the syntax tree, before anything runs);
- the workflows import and their manifests derive;
- every prompt, and every repository file a `Script` command names, exists;
- every step declaration is valid, a harness that must resume included;
- `workflows.chat`, the workflow files and the schedule files name things that exist;
- there is one `route` hook, and it returns a workflow for each of a set of sample tasks;
- the types of the workflow, scorer and hook files are right (`fact.sdk.check_types`, below).

A `.fact/` that extends a base is checked laid over it. Imports from outside fact are allowed, since a `Script` needs
pydantic models.

The same check runs in three places: a project's CI (`.github/actions/check`), a run whose change touches `.fact/`
(`fact_check`), and the worker's loader, which refuses a version that fails.

In fact's own repository a run checks with the workspace's SDK, so the SDK and its workflows change together. Any other
project runs it through `uvx` from fact's `main`. The role `factory` in `project.yaml` tells the two apart.

A person's own coding agent runs it with only `uv`, at the factory's commit: `GET /api/v1/version` gives the exact
command ([upgrades](upgrades.md#get-version)).

### Types

`fact.sdk.check_types` runs ty on a `.fact/`'s workflows, scorers and hooks, and each finding is a problem with its
file, line and rule. It takes a fraction of a second on fact's own `.fact/`.

- **ty comes with `fact-sdk`**, a dependency at an exact version, which `uv run ty check` uses on fact's own code too.
  Where it is missing or fails, `fact-check` fails saying so, and a worker refuses the version as its machine's failure,
  which is tried again, not the project's.
- **fact chooses the rules**, `RULES` there: every other rule of ty's is off. A project's or a person's own ty settings
  are not read.
- **An import ty cannot resolve is no finding**, since the check imports every file, except `fact.sdk` itself: without
  it every type would be unknown and pass.

It checks a copy of the files in a temporary folder. `.fact` is not a name a Python package can have, so ty could not
place a hook's `from ..workflows.standard import Standard` in the folder itself; the copy is a package named `project`.
The copy also leaves behind any `ty.toml` or `pyproject.toml` around the project.

## Checking a repository's Markdown

`python -m fact.sdk.markdown_check` (or `fact-markdown`) fails on Markdown over
[the limits](../spec/standard-workflow.md#markdown-limits), constants in `fact.sdk.markdown_lines`. It exits 1 on a
problem, and 2 when it cannot list the files (git fails, or `--changed-since` names a ref git cannot read). A project
runs it in its CI with `.github/actions/markdown`; fact runs it on no project. Its options and how a project adopts it
are in the docs for agents (`scripts/agent_docs_sources/check.md`).

fact's own repository runs it through `scripts/markdown_lengths.py`, which leaves out the generated docs for agents.
CI's `markdown` job checks only the files a pull request changes, and never runs on `main`: a page a planning push left
over a limit must neither fail every later pull request nor hold a deploy.

`--fix` (`fact.sdk.markdown_fix`) breaks only lines of paragraphs, a list item's and a quote's text included. It keeps
a break only when the top-level block around the line renders the same with it as without. Why the block and not the
file: it holds all a break can change, so a long file stays quick.

## SDK snapshot

`sdk/api-snapshot.json` holds what fact promises to projects at its version: the public `fact.sdk` names and signatures,
the schemas of `project.yaml` and of a schedule file, the step protocol, the harness protocol, and the sandbox contract
(`fact.core.sandbox_contract`: the build arguments a project's Dockerfile gets and each requirement of its image).

A change that does not move fact's version fails the tests, and so does a breaking change that moves only the patch.
Before 1.0 a breaking change needs the minor.

Signatures are compared as text, so any change to one is breaking, which errs toward the larger bump. Adding
keyword-only parameters with defaults is the exception: every existing call still works. So is a numeric bound relaxed
in the schema of `project.yaml` or of a schedule file (`fact.sdk.schema_bounds`, such as a variant's `probability` going
from over 0 to 0 or more): a project writes those files and fact reads them, so every file that loaded still loads. A
validation keyword added to a property those schemas already had (`added_constraints` in the same module) is breaking,
since a file that loaded may be refused. `fact.core.schema_diff` alone reports it as an addition, which is right for the
published API: a new bound on an answer breaks no client. The image's requirements are compared the other way round: one
added is breaking, since every image lacking it is refused, and one dropped is compatible.

fact has one version, in the root `pyproject.toml`, which every package takes. The API checks a project's range itself,
from the `project.yaml` it already reads, so refusing an incompatible project needs no state from the worker.

## The stock workflow

fact's own `.fact/workflows/standard.py` is the workflow a project extends: `implement`, the checks, `review`,
`address`, `learn`, then `ship`. It is described in [standard-workflow.md](standard-workflow.md).

Its `learn` step is not required: the change has passed its checks and review by then, and losing it over a
documentation pass would waste the run.
