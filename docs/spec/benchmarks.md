# Benchmarks

How the same work is replayed over time to see whether a project's workflows get better. This page covers dry runs, the run mode that makes it possible, and benchmarks. Measures, scorers and experiments are in [Experiments](experiments.md).

## Dry runs

A *dry run* is a run mode, not a workflow: any workflow runs dry, so a benchmark measures the workflow itself. A dry run never touches GitHub, the tracker or a person.

**Workspace.** Each repository is a clone from the runner's repository cache cut at the base SHA the run names, with no later refs and no remote. Nothing newer than the base is reachable from git.

**Credentials are the guarantee.** The API issues no GitHub token for a dry run and refuses its task writes. Even a step that ignores dry mode cannot push, comment, label or merge.

**The framework skips what reaches outside.** Every activity with an effect outside the run declares it as `external`: push, checkpoint, opening or updating a PR, reporting status, comments, notifications, writing a proposal, filing follow-ups, merging. A dry run never calls one.

- A change set ends at a change ready to open as a PR.
- A planning proposal and follow-ups are recorded on their steps, never written.
- There is no handoff note and no notification.
- A gate or an agent's question ends the run `needs_human`, which is its result.

**Project steps declare theirs.** A `Script` with an effect outside its sandbox, such as a deploy or a message, declares `external=True` and how it runs dry:

| `dry` | What happens |
| --- | --- |
| `"self"` | The script reads `dry: true` from `FACT_CONTEXT` and handles it |
| An output | fact skips the script and returns that output |

`fact.sdk.check` refuses `external=True` without one. A `Script` that is not external runs as usual, since its effects stay in the sandbox.

**The result is kept.** A dry run pushes nothing, so at its end each repository's commits since the base are stored as a git bundle, which scorers start from.

## Benchmarks

### Benchmark tasks

A *benchmark task* is an internal task, `fact:<project>/bench-<n>`, that is a copy of another. It keeps:

- the title and body at the moment it was copied;
- the base SHA;
- the work type, complexity and labels, so routing sends it where the original went;
- `copied_from`, the original's key.

`copied_from` is shown for reference and readable by a scorer, for example one that runs the original PR's tests against the result. fact never follows it.

Nothing else of the original comes along: no comments, branch, handoff notes, instructions or conversation.

**Add to benchmarks**, on a task's page or a run's page, copies a task. Its base SHA is its first run's, else the default branch's head. A benchmark task can also be written by hand in the Benchmarks view.

Benchmark tasks live in the factory database, as the other tasks fact creates. They change nothing fact does by themselves, so there is no PR to review. A database reset loses them with the runs that are their history.

They never close, are never ready for the scheduler and are not in the Tasks tab.

### Benchmark runs

A *benchmark run* is a dry run of a benchmark task, routed like any task, with the trigger `benchmark`. It is fresh every time: a new workspace at the task's base SHA and none of the task's earlier runs' state.

It is a [background run](experiments.md#background-runs-and-slots), behind every ready task of the project's pool.

It takes the default of every experiment, whatever its variants' probabilities, but for the one variant [Compare](#triggers) forces. Drawn at random as a live run's are, variants would move a timeline with the draw and not with a change of the project.

### Points

A benchmark task's results are *points*. Each is keyed by the task, the config version and the fact version its runs ran, plus the variant when one was forced.

A point is filled to the project's `repetitions` runs and aggregates their measures and scores as medians and spread.

A full point is never run again: the same key gives the same setup.

A comparison's point alone may hold runs of several versions ([Triggers](#triggers)).

The [runtime versions](experiments.md#runtime-versions) are recorded and not keyed. A point that saw several shows them.

### Triggers

Triggers fill the missing points of every benchmark task of the project, and never more:

- a new config version made current, that is a merged `.fact/` change;
- a new fact version made current;
- the `drift` cron, which runs the current key again to see what changed outside the code (a harness CLI, a served model): a point of the current key filled before the last drift run gets a new point;
- **Run** in the Benchmarks view, for one task or all;
- **Compare**, which runs the tasks with one experiment's variants forced, one point per variant. It forces variants dry; [Run on a task](experiments.md#run-on-a-task) forces one live.

At most one fill per project runs at a time. A trigger during one joins it.

A comparison runs to its end whatever version is made current meanwhile. Each of its runs takes the version current when it starts, and the page says which. Its variants run in turn, so a new version falls on all of them alike, and it goes before the other missing points. Compare asked again while it goes joins it. It ends early only when the project no longer declares its experiment or one of its variants.

Its runs take hours, one at a time, and versions change several times a day: starting again at each new version, for runs all on one, would never end.

The settings are in `.fact/project.yaml`:

```yaml
benchmarks:
  repetitions: 3
  scorers: [code_quality, tests_pass]
  on_change: true        # fill on a new config or fact version
  drift: "0 3 * * 0"     # UTC
```

### The Benchmarks view

The [Improve tab](experiments.md#the-improve-tab)'s Benchmarks view lists the benchmark tasks: what each was copied from, where it stands, its latest runs, and its latest cost, time and main score, each with the change since the version before and a line over time. While a fill goes, the view says how far it is and what asked for it.

A task *stands* in one of five states: never run, waiting, running, up to date or out of date. **Run** is disabled on a task that is up to date, and says why, since a full point is never run again.

A task's page has three tabs:

- **Results**: a chart per measure, the same for the runs that succeeded, cost, time and each score, then the history: what changed (the workflow, fact, the harness version, the served model), the runs that followed and what they measured. A comparison is shown in the history's place, picked by its experiment, each variant against the default, with the versions its runs ran on.
- **Runs**: every run of the task.
- **Task**: the copied text and where it starts from.

The UI never says "point". It says what changed and shows the runs that followed, so nobody has to learn a term to read a result.

A score's name is shown in words, "Code quality" for `code_quality`.
