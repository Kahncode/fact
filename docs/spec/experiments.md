# Experiments

How a project learns whether its workflows get better: cheaper, faster, or producing better work. This page covers
measures, scorers, experiments and the Improve tab. Dry runs and benchmarks are in [Benchmarks](benchmarks.md).

There are four pieces, each usable alone:

- **measures** of every run;
- **scorers**, project code that scores a run;
- **experiments**, a change tried on a share of live runs at the same time as the default;
- **benchmarks**, fixed tasks replayed over time.

Everything a project varies is its workflow code: a harness, a model, a prompt or a whole different path are branches in
`.fact/` code. fact therefore adds no machinery per thing tested.

## Experiments or benchmarks

| | Experiment | Benchmark |
| --- | --- | --- |
| Question | Is this change better than what we have? | How does the same work go now, and how did it go before? |
| Runs | Live runs of real tasks, a share taking the variant, at the same time as the default | Dry runs of fixed benchmark tasks, repeated |
| Measures | Everything, the PR, CI, review and merge included | Up to a change ready to open as a PR: cost, time, outcome, scores of the result |
| Ends | With a decision: ship the variant or drop it | Never: a timeline that grows as the config, fact and the harness change |

They combine. A benchmark can compare an experiment's variants on its tasks, a cheap and controlled first read before or
beside the live experiment.

There is no sandbox repository to open benchmark PRs on, because experiments measure the PR and CI on the real one.

## Measures

A *measure* is a number about a run. Insights, the experiment analysis and the benchmark timeline read them all the same
way. There are two sources.

**Built-in measures** come from what fact records for every run ([Observability](observability.md)): cost, machine time,
wall time, human wait, turns, peak context, attempts and loops (checks fixes, CI fixes, review rounds), outcome, the
change set's state and how it merged, and human touches.

**Scores** are written by scorers: a named number about a run, with the scorer and its version, the scoring run, an
optional note (the judge's reason) and when it was recorded.

A score can be written at any time after its run ended.

A scorer's version is the config version of the `.fact/` it ran from. A changed scorer starts a new series, so scores
from an old rubric never mix with a new one's.

A score's name is whatever its scorer says. fact never knows the list, so a new metric needs no change to fact.

### Runtime versions

What runs behind a harness name can change with no commit: the harness CLI the sandbox installed, and the model a
provider served for an alias.

Every agent step records both as the harness reports them, beside the harness and model the code asked for. They are not
part of any key.

The benchmark timeline marks where they change, so a cost or a time that moved with a new harness release or model shows
why. Insights has no such mark: its [Tokens table](ui-insights.md#insights) has a row per served model instead.

Why no mark on Insights: each runner takes a new harness release on its own day, so a project's runs move to a new model
over several days, with no one date to mark.

## Scorers

A *scorer* is project code that scores finished runs, a batch at a time. It is a small workflow in
`.fact/scorers/<name>.py`, marked `@fact.sdk.scorer(name, sample=0, batch=10)`, whose `steps()` returns the scores of
each run it was given.

Scores are code so that any metric is possible without changing fact.

A scorer reads the runs it scores: each with its task, workflow, outcome, outputs, steps, measures and artifacts (diff,
transcripts, logs). It can score anything about a run, not only its code: how its review went, how many questions it
asked, whether its PR text matches its diff.

It uses the step types every workflow has: a `Script` for static analysis, an `Agent` for a judge with a rubric in
`.fact/prompts/`, both, or anything else.

It has one workspace for the batch and puts it at each run's result in turn, so setup is paid once per batch:

- a live run's last pushed head, or its change set's merge commit once merged;
- a dry run's base SHA with its result bundle applied.

A scorer that needs no files declares a light workspace.

A run it gives no scores for is left unscored and taken again by a later batch.

Scorers are workflow code, so `fact.sdk.check` checks them and a [base](project-config.md) gives them. The stock scorers
are fact's own `.fact/scorers/`, which every project extending `stock` gets. A project overrides one by a file at the
same path, or writes its own.

### Scoring runs

A *scoring run* is one run of a scorer over a batch of runs. It is always dry, in the scored runs' project. Its cost
counts as scoring, never in the scored run's own.

Its task is the scorer's own *scorer task*, an internal task `fact:<project>/scorer-<name>` made when the worker first
loads the scorer. It is never ready for the scheduler, not in the Tasks tab, and never closed while the scorer exists.
Once the scorer is deleted it is closed and kept as history.

A scoring run never uses the scored run's own task: it would disturb that task's run in progress, failure cap, handoff
note and history.

The runs it scores are its input, and each score names the scoring run that wrote it.

### What asks for scores

A scorer runs only when something asks for it:

- **Analyze**, or the `analyze` cron, on an experiment that lists it: the experiment's exposed runs that ended, in both
  arms, and its forced runs, those it has never scored;
- the project's benchmark settings that list it: every benchmark run, as it ends;
- **Score past runs**, in the Scorers view: the runs that ended in a date range and that its current version has not
  scored when the person asks;
- its own `sample` rate, declared with it, default 0: that share of the runs, as they end.

**Each ask scores a run once.** A new version of a scorer never scores a run again by itself: its version moves with
every change of `.fact/`, most of which leave the scorer as it was, and a judge costs money on every run. A person who
wants older runs judged by the new version asks with Score past runs.

An experiment's runs are scored when a person wants the result, not as they end: one that is stopped early costs no
judging. Benchmark runs are scored as they end, because their timeline is read continuously.

These make the scorer's *waiting runs*: ended runs an ask covers and has not had scored yet.

Whenever a scorer has waiting runs and its task no run going, a scoring run starts on the oldest, up to its `batch`.

Built-in measures need no scorer.

### Background runs and slots

Scoring runs and benchmark runs are *background runs*. They take a slot of their pool like any run, and get [their
turn](scheduling.md#background-runs) even while ready tasks wait.

A scorer task or a benchmark task has one run at a time, as every task. Parallelism comes from several tasks: scorers
run side by side, and a benchmark fill runs its tasks side by side and each task's repetitions in turn.

Batches keep this fast: a backfill of hundreds of runs is a few dozen scoring runs.

## Experiments

An experiment tries an alternative path on a share of a project's runs, so its effect shows in those runs' measures
beside the runs that kept the default.

A project declares any number at once, under `experiments` in its `.fact/project.yaml`:

```yaml
experiments:
  verify_tool:
    description: >
      Give implement a verify tool with trimmed output instead of running checks by hand.
      Expect fewer turns and checks fixes at the same outcome; watch that review rounds do not rise.
    scorers: [code_quality]
    analyze: "0 6 * * 1"
    variants:
      tool: {probability: 0.5}
```

- `variants`: each has the probability a run gets it and an optional `payload`, any YAML mapping, handed to the code as
  is. The probabilities add up to at most 1, and the rest of the runs get the default. At 0, no run gets the variant
  unless a person [runs it on a task](#run-on-a-task). No variant is named `default`.
- `description`: prose for the analysis agent. It says what is tried, what would count as a win and what to watch. There
  is no structured hypothesis and no threshold.
- `scorers`: the scorers to run on its exposed runs, before each analysis.
- `analyze`: an optional cron (UTC) for scheduled analysis.

A change takes effect with the next config version. Deleting an experiment ends it. Renaming an experiment or a variant
is not supported: its later runs read as a new one.

### Assignment

A run is assigned once, when it starts, by hashing the experiment's name with the run's id into a number between 0 and 1
and taking the variant whose share of that range it falls in.

Assignment is therefore random across runs, independent between experiments, and the same when the start is retried.

Every live run of the project takes part, scheduled or manual. A benchmark run is assigned none: it takes [the default
of every experiment](benchmarks.md#benchmark-runs), but for a variant forced on it. A variant is forced only by a
[benchmark comparison](benchmarks.md#comparisons) and by [Run on a task](#run-on-a-task).

The assignments are fixed for the run's whole life, restarts and resumes included. A later run of the same task is
assigned afresh, unless fact restarts a [forced](#run-on-a-task) one.

The variants a run got are recorded on it, and an experiment that gave it the default is absent. Which experiments were
active follows from its pinned project config.

### Read by workflow code

Only workflow code reads an experiment, by calling `self.experiment(name)` where it branches. It returns the variant and
payload, or `None` for the default.

The call records the run's *exposure*: that the run reached the decision, in which arm and at which stage, the first
time per experiment. It is recorded durably, so a replay records nothing twice.

Analysis counts only exposed runs whose variant was assigned, never forced. A run that never reaches the branch, such as
a docs task or a planning run, never dilutes the result.

Nothing outside workflow code reads an experiment: no step library, harness adapter or `Script`. A `Script` gets what
the workflow passes in its input.

To vary a harness or a model, the code gives each step's call the one it picked
([harnesses](harnesses.md#chosen-during-a-run)):

```python
coder = CODEX if await self.experiment("codex") else OPUS
await self.implement(harness=coder)
await self.checks(harness=coder)
```

A variant does nothing by itself. One that no code reads changes nothing, so a project can declare an experiment before
the code that acts on it ships.

### Run on a task

**Run on a task**, on an experiment's page, runs one of its variants once, on a task the person picks. With the variant
at probability 0, it tries a change on real work while every other run keeps the default.

In a project with several pools the person also picks the [pool](runner-pools.md) it runs on, or leaves it to priority.
The run keeps to that pool for its whole life, and waits for it while it is paused. It then [never falls
back](runner-pools.md#a-paused-harness-and-the-run) to another harness.

It is a live run like any other: it opens a PR, waits for CI and merges as its workflow does. The button and its form
say so, and never "try" or "test", because the run changes the project. Like Run now, it needs write access. The way to
run a variant with no effect outside the run is a [comparison](benchmarks.md#comparisons), on benchmark tasks.

**Which tasks.** Any open task, marked ready or not. It refuses one with a run going, with an unfinished dependency or a
parent not ready, whose text is not trusted, or that is for a person. Why not only ready ones: the scheduler never picks
up a task that is not ready, so such a task is a place to experiment that the factory leaves alone before and after the
run.

**What comes after.** A run that fails leaves the task as it was. The scheduler starts a ready one again, its variant
assigned as for any run, so a bad variant cannot trap a real task. One that is not ready waits for a person. When fact
itself restarts the run, as for an upgrade or a lost run, the new run keeps the variant: otherwise it would silently
become a run of the default.

The run is marked as forced. The experiment's page lists forced runs apart from the arms, each with its outcome, cost
and scores, and no analysis counts them: a person picked the task, so they would bias a comparison of random arms. One
that never reached the experiment's code says so.

Why on the experiment and not a test mode of its own: the same variant then goes from one task, to a share of the runs,
to all of them, with nothing to rewrite.

A whole new workflow is not a variant. To run one on chosen tasks, the project's [`route`
hook](workflow-routing.md#the-route-hook) sends it the tasks that carry a label, and nothing else goes to it.

### Declared by the project alone

A project's experiments are those its own `.fact/project.yaml` declares, as its scheduled tasks are, for fact's own
project too. A base never declares one for the projects that extend it.

A base's code may read an experiment. In a project that does not declare it, `self.experiment` returns the default and
records nothing, so the branch does not exist for that project. One that does declare it takes part with its own
probabilities, payloads and runs.

Why a base may read one: fact's own `.fact/` is the `stock` base, so fact could not experiment on its own workflows
otherwise. A project can also take part in an experiment its base offers without copying the file, which would then stop
following the base.

To experiment on something its base's code does not offer, a project overrides that file in its own `.fact/`. An
experiment never changes the base's repository.

A change to fact itself (the SDK, a harness adapter) is a task on fact, not an experiment.

### Created with AI edit

**New experiment** opens [AI edit](ui-chats.md) with an experiment's prompt. The agent writes the declaration and the
branch in workflow code, and its PR is reviewed like any `.fact/` change. It runs [in fact or with your
agent](ui-chats.md#in-fact-or-with-your-agent), with the same prompt.

### Analysis is an agent

**Analyze** on an experiment's page, or its `analyze` cron, starts a run of the
[built-in](project-config.md#built-in-workflows) `analyze` workflow, on the project's runner. Its cost is the project's.

Every analysis that ends well, of an experiment or of a [comparison](benchmarks.md#comparisons), [tells a
person](workflow-sdk.md#a-workflow-tells-a-person), whoever or whatever started it, with what it recommends and why in a
line or two.

**Its scorers run first.** Analyze has the experiment's scorers score the runs they have never scored, and the analysis
starts by itself once they are done. The experiment's page says how many runs are left to score. An experiment that
lists no scorer is analysed at once.

The runs are those that had ended when Analyze was pressed. One that could not be scored does not hold the analysis
back: the report says how many runs have no score. Runs judged at two analyses may have been judged by two versions of a
scorer, in both arms alike.

It reads the experiment's description and every exposed run's measures and scores per arm, and samples the transcripts
of both arms to explain differences.

It then writes a report:

- what changed;
- how sure it is. fact's volume is small, so it says *directional* until the counts allow more, compares medians with
  bootstrap intervals, and splits by work type and complexity;
- a recommendation: **continue**, **ship** or **drop**.

The report is the run's `report` output. The experiment's page shows the latest.

### Decided by a person

**Ship** makes the variant the code's only path and removes the experiment. When the file overrides a base's, the
variant stays as the project's own code.

**Drop** removes the branch and the experiment, and the override when nothing else in it differs from the base.

Both change `.fact/`, so both are an [AI edit](ui-chats.md#ai-edit) and end in a PR. Each opens the
[chat](#a-chat-on-the-results) with its request sent, [in fact or with your
agent](ui-chats.md#in-fact-or-with-your-agent).

Why "Drop" and not "Stop": Stop always means that something running ends, a run or a comparison.

### A chat on the results

**Chat**, on an experiment's, a comparison's or a benchmark task's page, opens a chat with an agent that reads its
results, its report, its runs and their transcripts. A person asks what the page does not say, such as why a variant
failed on one task, and decides there.

It works as a [chat on a task](planning-sessions.md#how-a-chat-on-a-task-ends) does: it starts as a discussion, the
agent may propose an ending, and only the person's click does it. It may also end with none.

| Chat on | Its endings |
| --- | --- |
| A comparison | Ship, Try on live runs, Run more, Drop |
| An experiment | Ship, Drop, Compare |
| A benchmark task | Run, Compare |

- An ending that starts runs says how many on its button.
- Ship, Try on live runs and Drop go on in the same chat: the agent changes `.fact/`, the panel shows the diff and the
  main button becomes **Open PR**. The page's own buttons open this chat, so there is one way to do each.
- Anyone who can write to the project can chat, compare, run more, Ship, Try on live runs and Drop, as anyone who can
  write may [change `.fact/`](ui-chats.md#ai-edit).
- The report stays apart: it is written once, on the page, for everyone. The chat starts from it.

## The Improve tab

A project's **Improve** tab, at `/projects/<project>/improve` after Insights, holds the four things a person acts on to
improve the workflow. Its sidebar picks one:

| View | Path | Shows |
| --- | --- | --- |
| **Benchmarks**, the default | `improve/benchmarks`, `improve/benchmarks/<key>` | The [benchmark tasks](benchmarks.md#the-benchmarks-view) and each one's results |
| **Comparisons** | `improve/comparisons`, `improve/comparisons/<id>` | The [comparisons](benchmarks.md#comparisons) of variants on benchmark tasks, each with its result and report |
| **Experiments** | `improve/experiments`, `improve/experiments/<name>` | Active and ended experiments, each with its arms, the exposed runs, built-in measures and scores per arm, and the latest report |
| **Scorers** | `improve/scorers`, `improve/scorers/<name>` | The project's scorers, with Score past runs |

Benchmarks come first because a few repeated runs give a reading, where an experiment needs enough live runs in both
arms.

An experiment's history stays in its runs.

Why one tab: the four point at each other. They are not views of Insights, which stays passive: its charts split by
variant.

Every change Improve makes to code goes through AI edit, or the person's agent, and a PR: New experiment, Ship, Try on
live runs, Drop and New scorer. Only benchmark tasks and comparisons, which are data, and Analyze write without one.

On a public project the tab is public and read only: a visitor reads its four views and their pages, every action
disabled.

## Later

Two things are not designed:

- **Lagging quality signals**: a revert, a fix touching the same lines within days, a bug linking the PR. They need
  nothing new, since a score can be written long after its run ended.
- **Budgets for scoring and benchmark runs**, apart from the project's daily one, which they count toward ([Runner
  pools](runner-pools.md#budgets)).
