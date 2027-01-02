# Benchmarks

How the same work is replayed over time to see whether a project's workflows get better. This page covers dry runs, the
run mode that makes it possible, and benchmarks. Measures, scorers and experiments are in [Experiments](experiments.md).

## Dry runs

A *dry run* is a run mode, not a workflow: any workflow runs dry, so a benchmark measures the workflow itself. A dry run
never touches GitHub, the tracker or a person.

**Workspace.** Each repository is a clone from the runner's repository cache cut at the base SHA the run names, with no
later refs and no remote. Nothing newer than the base is reachable from git.

**Credentials are the guarantee.** The API issues no GitHub token for a dry run and refuses its task writes. Even a step
that ignores dry mode cannot push, comment, label or merge.

**The framework skips what reaches outside.** Every activity with an effect outside the run declares it as `external`:
push, checkpoint, opening or updating a PR, reporting status, comments, notifications, writing a proposal, filing
follow-ups, merging. A dry run never calls one.

- A change set ends at a change ready to open as a PR.
- A planning proposal and follow-ups are recorded on their steps, never written.
- There is no handoff note and no notification.
- A gate or an agent's question ends the run `needs_human`, which is its result.

**Project steps declare theirs.** A `Script` with an effect outside its sandbox, such as a deploy or a message, declares
`external=True` and how it runs dry:

| `dry` | What happens |
| --- | --- |
| `"self"` | The script reads `dry: true` from `FACT_CONTEXT` and handles it |
| An output | fact skips the script and returns that output |

`fact.sdk.check` refuses `external=True` without one. A `Script` that is not external runs as usual, since its effects
stay in the sandbox.

**The result is kept.** A dry run pushes nothing, so at its end each repository's commits since the base are stored as a
git bundle, which scorers start from.

## Benchmarks

### Benchmark tasks

A *benchmark task* is an internal task, `fact:<project>/bench-<n>`, that is a copy of another. It keeps:

- the title and body at the moment it was copied;
- the base SHA;
- the work type, complexity and labels, so routing sends it where the original went;
- `copied_from`, the original's key.

`copied_from` is shown for reference and readable by a scorer, for example one that runs the original PR's tests against
the result. fact never follows it.

Nothing else of the original comes along: no comments, branch, handoff notes, instructions or conversation.

**Add to benchmarks** copies a past task: one that is done and that fact ran. Its base SHA is its first run's. It is
behind `⋯` on such a task's page and on its runs' pages, and nowhere else; the API refuses any other task, with the
reason. A benchmark task can also be written by hand in the Benchmarks view, with the commit it starts at.

Why only those: a done task fact never ran has no known start, and at today's default branch its work is there already,
so every run would look instant and perfect. An open task's result has nothing to be judged against, and its text still
changes.

Benchmark tasks live in the factory database, as the other tasks fact creates. They change nothing fact does by
themselves, so there is no PR to review. A database reset loses them with the runs that are their history.

They never close, are never ready for the scheduler and are not in the Tasks tab.

### Benchmark runs

A *benchmark run* is a dry run of a benchmark task, routed like any task, with the trigger `benchmark`. It is fresh
every time: a new workspace at the task's base SHA and none of the task's earlier runs' state.

It is a [background run](scheduling.md#background-runs), which gets its turn even while ready tasks wait.

It takes the default of every experiment, whatever its variants' probabilities, but for the one variant a
[comparison](#comparisons) forces. Drawn at random as a live run's are, variants would move a timeline with the draw and
not with a change of the project.

### Points

A benchmark task's results are *points*. Each is keyed by the task, the config version and the fact version its runs
ran, plus the variant when one was forced.

A point is filled to the project's `repetitions` runs and aggregates their measures and scores as medians and spread.

A full point is never run again: the same key gives the same setup.

The [pool](runner-pools.md) is recorded and not keyed. A benchmark run goes to a pool by priority like any run, so a
point measures what live runs get, and more pools never mean more runs. The task's page shows each run's pool, so a
change that comes from a pool, its machine or its models is not taken for one of the project.

The [runtime versions](experiments.md#runtime-versions) are recorded and not keyed. A point that saw several shows them.

### Triggers

Triggers fill the missing points of every benchmark task of the project, and never more:

- a new config version made current, that is a merged `.fact/` change;
- a new fact version made current;
- the `drift` cron, which runs the current key again to see what changed outside the code (a harness CLI, a served
  model): a point of the current key filled before the last drift run gets a new point;
- **Run** in the Benchmarks view, for one task or all.

At most one fill per project runs at a time. A trigger during one joins it. It fills the current versions alone: a
version replaced before its runs were done keeps those it had, and is never filled. Versions may come faster than they
can be benchmarked, and that is accepted.

The settings are in `.fact/project.yaml`:

```yaml
benchmarks:
  repetitions: 3
  scorers: [code_quality, tests_pass]
  on_change: true        # fill on a new config or fact version
  drift: "0 3 * * 0"     # UTC
```

### Comparisons

A *comparison* runs the same benchmark tasks in several *setups*, to see what each changes against one of them, the
*reference*. A setup is a variant, or the default, on one [pool](runner-pools.md). It runs them dry; [Run on a
task](experiments.md#run-on-a-task) forces a variant live.

It answers three questions with the same tool:

- **Should this change be adopted?** It is tried on past tasks before it touches real work, then dropped, tried on a
  share of live runs, or shipped.
- **Which model or harness does this work best?** Each is a variant of one experiment at probability 0, which nobody has
  to ship. Its payload names the model and the workflow's code passes it to the steps that vary, so trying a new model
  is one line of config.
- **How do two pools compare?** The default on one against the default on the other compares their machines and accounts
  on the whole workflow. This needs no experiment.

Why setups and not a rule about models or providers: fact cannot tell what a variant changes, and it need not. Two
setups show exactly what differs between them, and the person decides what a fair pair is. Why a pool and not a machine:
the machines of a pool have [the same sign-ins](runner-pools.md#a-run-goes-to-a-pool-that-has-its-harnesses), so they
run the same models. To compare two machines, give each its pool.

It is a thing of its own, apart from the fills that keep the timeline: it has its own runs, progress, results and end.
Why: as points inside the project's one fill, a comparison had no name, no progress and no way to stop, and asking again
could silently resume an old one.

The person who starts it chooses:

- the setups, two or more: the variant or the default of each, and its pool. The variants are of one experiment, which
  the project must declare, so the change is on the default branch already. The default is a setup like any other and
  may be left out;
- which setup is the reference: the default when it is there, unless the person picks another;
- one or more benchmark tasks. The form lists them first, and a search finds any other past task that may be added to
  the benchmarks: choosing one adds it;
- how many runs each setup gets on each task, from the project's `repetitions` as a start.

Every setup starts on the same pool, the highest priority one, so mixing pools is deliberate. A project with one pool
shows no pool.

It starts from **New comparison** in the Comparisons view, or from **Compare** on an experiment's page, the same form
with the experiment, its default and its variants filled in. The form says how many runs that makes, how many are done
already and how many are left to run, before anything starts.

Several comparisons may go at once, on the same task too. fact refuses none for overlapping: what to pay for is the
person's choice. A task still has one run at a time, so theirs wait for each other.

#### Its runs

**A run already done is not paid for twice.** The runs a task already has of a setup at the current version count,
whichever comparison asked for them, and only the missing ones are run. They count only when the task, the variant, the
version and the pool are all the same. So going from 3 runs each to 6 runs 3 more, and starting over after a stop loses
nothing.

The default's runs are the task's ordinary benchmark runs, which take the default of every experiment. They count for
the task's timeline, and for a comparison whose setup has their pool.

**A run keeps to its setup's pool** for its whole life. While the pool is paused or has no runner, the comparison waits
and says so. It waits for a [paused harness](runner-pools.md#a-paused-harness-and-the-run) too, and never falls back to
another.

A comparison runs to its end whatever version is made current meanwhile. Each of its runs takes the version current when
it starts, and the page says which. On each task, its setups run in turn, so a new version falls on all of them alike.

Its runs take hours and versions change several times a day: starting again at each new version, for runs all on one,
would never end.

**A run that never reaches the experiment's code** measured nothing of the variant. Workflow code reads an experiment by
its name, and that read records the run's [exposure](experiments.md#read-by-workflow-code). When a run succeeds without
one, the comparison runs that task no more, says why and leaves it out of its results. Its other tasks go on.

It ends early when the project no longer declares its experiment, one of its variants or one of its pools.

#### Stopping

**Stop comparison** ends all of it: nothing more starts, and its runs in progress are stopped. The runs that ended and
their results stay. It asks first. It is never called just "Stop", which on a run's page stops that run alone.

Stopping one of its runs on the run's page leaves the comparison going, and it starts another in its place.

A run a person stopped counts in no result: its cost and time are partial, so it would make its variant look cheaper.

#### Results

The result opens with one line per setup against the reference: its cost, its time, its scores and how many of its runs
succeeded. Each task is compared with itself, then those changes are combined, so a large task does not hide a small
one. A table per task and the runs follow.

It says so when the runs are too few to conclude.

It also says so when two setups of one pool ran mostly on different machines: their times may then show the machines.
Scores and success do not depend on a machine's speed.

**How many of its runs succeeded comes first.** A run that failed or ended needing a person counts against its setup
there. Cost, time and scores are those of the runs that succeeded alone, and a setup with none shows none.

Why: nobody can answer a benchmark run, so one that asks a person ends early, and its low cost would make a variant that
gives up look cheap.

**The report.** An agent reports on a comparison, as [one does on an experiment](experiments.md#analysis-is-an-agent).
It is written by itself once every run has ended and been scored: one analysis costs little beside the runs. A stopped
comparison has **Analyze** instead.

It ranks the setups, names the best one, and recommends one next step. A comparison of pools alone has no variant to act
on, so its only step is **Run more**, when there are too few runs:

| Next step | Means |
| --- | --- |
| **Ship** | Make the best variant the code's only path |
| **Try on live runs** | Give it a share of the project's runs |
| **Run more** | Too few runs to tell |
| **Drop** | No variant beats the reference: remove the experiment |

Each has its button, which opens the comparison's [chat](experiments.md#a-chat-on-the-results) with that request sent.
Someone who only wants the ranking ignores the step.

#### The Comparisons view

It lists the project's comparisons, newest first: the experiment if it has one, its setups, how many tasks, whether it
is waiting, running, finished or stopped, how many of its runs ended out of the total, and its result in one line. One
that goes has Stop comparison.

A comparison's page shows its result, its report, a table per task, then its runs.

Comparisons are never removed. One that finished, was stopped or ended early stays in the list with its result, its
report and its runs, also once its experiment is no longer declared or one of its benchmark tasks was deleted. Only
starting it again is off then.

**Compare again** opens the form filled in as this one was, so a new comparison runs only what is missing at the current
version.

An experiment's page lists its own comparisons. A benchmark task's page links to those that use it.

Why a view of its own: a comparison takes several tasks and may rank models nobody ships, so it belongs neither to one
benchmark task nor to an experiment's decision.

### The Benchmarks view

The [Improve tab](experiments.md#the-improve-tab)'s Benchmarks view lists the benchmark tasks: what each was copied
from, where it stands, its latest runs, and its latest cost, time and main score, each with the change since the version
before and a line over time. While a fill goes, the view says how far it is and what asked for it.

A task *stands* in one of five states: never run, waiting, running, up to date or out of date. One a comparison uses
says so beside it, with a link. What a fill does and what a comparison does never show as one progress. **Run** is
disabled on a task that is up to date, and says why, since a full point is never run again.

A task's page has three tabs:

- **Results**: a chart per measure, the same for the runs that succeeded, cost, time and each score, then the history:
  what changed (the workflow, fact, the harness version, the served model), the runs that followed and what they
  measured.
- **Runs**: every run of the task.
- **Task**: the copied text and where it starts from.

The UI never says "point". It says what changed and shows the runs that followed, so nobody has to learn a term to read
a result.

A score's name is shown in words, "Code quality" for `code_quality`.
