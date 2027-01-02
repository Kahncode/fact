# Workflow SDK

How a project writes its workflows with `fact.sdk`: what the framework does, what the project decides, the step types
and their slots, and the protocol of a project's own steps.

A workflow is Python code in a project's `.fact/workflows/`, built from a small library of reusable steps. Prompts and
settings are data, so many changes need no code.

| What changes | Where | Takes effect |
| --- | --- | --- |
| Prompts and settings | `.fact/prompts/`, `.fact/project.yaml`, `.fact/workflows/<name>.yaml` | new runs of the next config version |
| Workflow code and hooks | `.fact/workflows/`, `.fact/hooks/` | new runs; a run in flight finishes on its pinned version |
| A project's own steps | declared in `.fact/workflows/`, their code in `.fact/steps/` or anywhere in the repository | new runs |
| The step library | fact itself | with fact's next version |

## Workflow design principles

- **No unnecessary work.** A step runs only when the current state calls for it, not in case it might be needed.
- **No artificial waiting.** Prefer events to polling. Where a run must poll, the interval is short, and every poll is a
  conditional request: GitHub answers an unchanged resource `304`, which costs no rate limit.
- **One source of truth.** Read state from the system that owns it (for a PR, GitHub: mergeability, checks, review) and
  never keep a copy or predict it.
- **A simple graph.** A workflow is a small graph of states that loop back over the same steps, with few edge cases and
  few side effects outside its steps. A new situation reuses a loop where it can.
- **Survives a restart.** A run stays correct when a worker restarts and a retry lands elsewhere ([runs](runs.md)).

Each extra step costs agent time, CI rounds and wall time. Each special path is one more edge case to test, and one more
state for the UI, stop and resume to handle.

Merging the base branch shows them at work. A run merges it only when GitHub says the PR conflicts or is out of date,
then goes through the CI loop it already has. It never merges because the base moved, since that adds commits, pushes
and CI rounds to answer a question GitHub already answers.

## Who owns what

The framework runs every workflow the same way, and the project writes only its development process. Why: [The framework
owns the lifecycle, the project owns the
graph](../adr/2026-11-27-framework-owns-the-lifecycle-project-owns-the-graph.md).

| Framework | Project |
| --- | --- |
| The run's lifecycle: recording its start and end, reporting to the task, stop and handoff, teardown, the notification of a run that failed or needs a person, filing follow-ups | The graph: which steps run, their order, branches, loops and conditions |
| Activity mechanics: queues, timeouts, heartbeats, retries, cancellation | Prompts, check commands, the schemas of agents' answers |
| Step records: stage ids, attempts, logs, transcripts, tokens, cost, wall and wait time | Fix and retry counts, `max_duration` per step |
| Payload limits and trimming text | Where gates go and what they ask |
| Gates: ids, notifications, task labels, delivering instructions | What a person is told when the run goes well ([below](#a-workflow-tells-a-person)) |
| The workspace: preparing it, branches, when it goes | Which repositories a step needs, which sandbox a workflow runs in |
| Pushes and merges, the check of the head commit, the PR's footer | How a change set merges and is classified, what its description says |
| Caps, turning failures into outcomes, outputs, versions | The harness and model of each step |

There is one workflow model. A workflow that changes no code (triage, tracker updates, a report) is as valid as one that
ships a change: a workspace is a resource a step asks for and the framework releases.

fact triggers external tools and watches them. It never reimplements them: a deploy stays a GitHub Action or a project's
script.

## Shape of a workflow

```python
from fact.sdk import Agent, ChangeSet, Checks, Review, Workflow, claude_code, review_context, workflow


@workflow("standard")
class Standard(Workflow):
    harness = claude_code(model="opus")

    implement = Agent("Implement", prompt="implement")
    checks = Checks(["lint", "test"], fix=implement, max_fixes=3)
    review = Agent("Review", prompt="review", answer=Review, writes=False, needs_change=True)
    address = Agent("Address review", prompt="address_review", then=checks, needs_change=True)
    learn = Agent(
        "Learn", prompt="learn", required=False, pr_text=False, paths=["docs/**", "**/*.md"], needs_change=True
    )
    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), max_ci_fixes=2, on_green="merge", rework=implement)

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
        review = (await self.review()).answer
        if review.needs_changes:
            await self.address(review_context(review))
        await self.learn()
        await self.ship(review=review)
```

- **Lifecycle.** The framework owns the run method and runs its lifecycle steps around the project's `steps()`.
- **Stages** are class attributes, and each one's id is the attribute's name. The stage manifest (ids, labels,
  descriptions, executors, and the edges between stages: the main path, alternative paths and failure loops) is derived
  from them, so an id is never written twice and a project writes no graph. The UI draws the graph from it
  ([ui-runs](ui-runs.md#run-graph)) and lays the run's real steps over it, since Temporal has no static graph of a
  workflow in code.
- **A stage's description** is one sentence, in the present, saying what the step does and, when it does not always run,
  when it does: `Agent("Learn", description="Updates the docs with what this change taught.")`. A project describes its
  own steps and fact describes the framework's; `Checks` and `ChangeSet` take `descriptions`, by stage id, to replace
  fact's. It is optional, and never makes a new [workflow version](workflow-versions.md#workflow-versions). Why: a label
  such as "Classify" does not tell a person what the step is for.
- **How a stage shows** is declared with it. `folded=True` keeps it out of every view, for a step that says nothing by
  itself: `Script("Warm the cache", run=[...], folded=True)`. `hidden_until_started=True` shows it only once it ran, off
  the main path, for one most runs never need. `Stage`, `Agent`, `Script`, `Interactive` and `Checks` take both. fact's
  own steps use the same two, so the UI knows no step by its id ([ui-runs](ui-runs.md#run-graph)).
- **State.** The run holds the framework's state, the default workspace and the change set, and steps find it
  themselves. The data a project decides with flows through its steps' return values.
- **A step that does not pass** ends the run with the matching outcome, unless it is `required=False` or the project
  handles its result.

A project never passes a workspace or a PR around, sets a Temporal option, or catches a Temporal exception.

A project workflow imports only `fact.sdk` and its own `.fact` modules. It never imports `temporalio`, `fact.core` or
the SDK's internals, and never calls `execute_activity`. The [check](workflow-versions.md) enforces it.

Steps reach a workspace through its handle, which names the queue its runner polls. No workflow code assumes one
machine, so moving a run to other compute only changes the queue its steps go to. A run could open several sandboxes the
same way, with no change to how a workflow is written.

## Step types

The step library gives `Agent`, `Interactive`, `Checks`, `ChangeSet`, gates and notifications. `Script` declares a step
of the project's own.

A composite step (`Checks`, `ChangeSet`) carries the framework's opinions and is built from named slots. A project can
replace any slot with a callable of the same shape, or with a step of its own:

| Step | Slots |
| --- | --- |
| `Checks` | `run`, `fix`, `on_exhausted` |
| `ChangeSet` | `describe` (the PR's title and body), `open`, `ci_fix`, `merge` |

`run` and `describe` also take a `Script`. `describe` gets the run's facts as its input and returns the description.

What each composite step does, and `ChangeSet`'s arguments, are in [change sets](change-sets.md).

### What an agent step declares

- **`harness`**: the program and model that run it, else the workflow's ([harnesses](harnesses.md)). A call may name
  another for its own sessions: `self.implement(harness=...)`. A harness value may list the only tools its sessions get,
  in the harness's own names. Nothing else runs then, whatever the permission mode.
- **`choices`** (`Interactive` only): the harnesses a person may pick from, by name, the first being the default
  ([harnesses](harnesses.md#a-person-picks-among-the-choices-a-chat-offers)).
- **`answer`**: the model its structured answer must fit.
- **`writes`** (on by default, on `Script` too): whether it changes the workspace. A step that writes ends with a
  [checkpoint](runs.md). One declared `writes=False` that moved a branch gets a warning and no checkpoint.
- **`paths`**: the only paths its sessions may change, as globs matched whole (`*` within a folder, `**` across
  folders). A session that touched another path, committed or not, is undone: every clone goes back to the head the step
  started from, nothing is pushed, and the step fails naming the paths. The framework enforces it before the checkpoint,
  and nothing already pushed is rewritten.
- **`needs_change`**: the step reads the run's change, so it is skipped in a run without one.
- **`pr_text`**: whether its title and summary may become the PR's.
- **`required`**: off, the run goes on when it does not pass.

### A run without a change

A run has a change when a repository of its workspace holds a commit ahead of the base its PR would use, or an
uncommitted or untracked file. A resumed branch's own commits count.

Without one, `Checks` and `ChangeSet` do nothing and an `Agent(needs_change=True)` is skipped.
`Checks(needs_change=False)` runs all the same. The framework decides it, so a project writes no condition.

A skipped step is not recorded: the run page shows its stage as skipped, never failed.

### What every agent answers

Every session ends with the shared answer, whose `status` is one of three:

- `done`: the work is finished and committed.
- `nothing_to_do`, with a required reason: nothing in the repositories needs changing, because the work is already
  there. The step passes with no change, and the run ends `nothing_to_do` ([runs](runs.md)).
- `blocked`, saying what it needs from a person ([asking a person](asking-a-person.md)).

## A workflow tells a person

A workflow sends a [notification](notifications.md) wherever its code decides to, and a `Script` sends the same through
its events. It gives:

- a title, and optionally a body and a link, the run's page by default;
- a severity, `info` unless it says `warning` or `error`, which the Inbox sorts, filters and tints by;
- an icon, by name, from a fixed list of the design system's. Left out, it is its severity's, the same as the Inbox's
  Info, Warnings and Errors filters, and fact's own workflows leave it out. Why a list: the Inbox stays consistent, and
  a name means the same in every project;
- optionally a chat to start from it: the button's name and the first message. The click starts a [planning
  chat](planning-sessions.md#starting) with that message, as every button that opens a chat does, and a second click
  opens the same chat.

It reads what the run knows to decide: whether a person started it, whether fact merged its change, and why there was
nothing to change.

Such a notification only informs. It sits in the Inbox until it is read, and no severity makes it alert a device. A
workflow that needs an answer opens a gate, which waits, has its buttons and alerts.

A dry run sends none. One that cannot be sent never fails the run.

## Project step types run outside the factory

A `Script` step is declared with a label, a command, typed input and output (Pydantic models), and optionally
`max_duration` and `workspace=False`:

```python
deploy = Script(
    "Deploy preview", run=["uv", "run", ".fact/steps/deploy.py"], input=DeployIn, output=DeployOut, max_duration="40m"
)
result = await self.deploy(DeployIn(env="dev"))  # a DeployOut
```

One generic activity runs the command in the run's runner, in the workspace unless the step says otherwise, and never in
a factory process. It uses the project's own environment, can be in any language, and gets no secret unless it names
one.

A script names the secrets it needs the way a harness does, by name in its `env`:

```python
check = Script(
    "Read usage",
    run=["uv", "run", ".fact/steps/supabase_usage.py"],
    output=Findings,
    workspace=False,
    env={"SUPABASE_READ_TOKEN": secret("SUPABASE_READ_TOKEN")},
)
```

The runner fills them when it starts that command, from the same places as a harness's and in the same order: the pool's
env file, the runner's `.env`, its environment. Only that command gets them: the workflow, Temporal and every other step
see the names alone, and the command's log and result pass the secret scrubber. A script never writes a secret to a file
in the workspace, which an agent of the same run could read.

A secret the machine lacks is a [runner configuration
error](runner-pools.md#a-runner-configuration-error-pauses-its-pool), as for a harness, and `fact runner status` lists
it with the harnesses' missing secrets.

Why secrets on a script: a step that reads a provider's API, such as a [sanity report](telemetry.md#sanity-reports),
needs a token the agent after it must never hold. A harness's secrets already reach one command alone; a script's take
the same path.

The run context comes from the framework, for every step type. A step's input holds only its own parameters, never the
run or the task copied in by the workflow.

### Step protocol

The command gets four environment variables:

- `FACT_INPUT`: a JSON file with the step's input.
- `FACT_CONTEXT`: a JSON file with the run context: the run id, the stage, the attempt, the project, and the task's key,
  title, labels, body and acceptance criteria.
- `FACT_RESULT`: where the script writes its JSON result, which the framework validates against the declared output.
- `FACT_EVENTS`: a JSON-lines file the script may append to, with outputs (`{"output": {"output_type": "deployment",
  "url": "..."}}`), notifications, progress, and what a model it called used (`{"usage": {"model": "...", "tokens_in":
  1200, "cost_usd": 0.0004}}`).

A script that calls a model reports one `usage` event per call. fact adds them up on the step, whatever its outcome, and
they count in the run's cost like an agent's. Why the script says it: fact does not see the calls a script makes, and a
run's cost is wrong without them.

stdout and stderr are the step's log. The exit code is its outcome: `0` passed, `2` needs a person, anything else
failed.

The script imports no library of fact's. The protocol is part of fact's version ([workflow
versions](workflow-versions.md)).
