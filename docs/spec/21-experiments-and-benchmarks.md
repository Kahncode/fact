# Experiments and benchmarks

How a project learns whether its workflows get better: cheaper, faster, or producing better work (designed 13 Dec 2026). Four pieces, each usable alone: **measures** of every run, **scorers** (project code that scores a run), **experiments** (a change tried on a share of live runs, at the same time as the default) and **benchmarks** (fixed tasks replayed over time). **Dry runs**, a run mode, make benchmarks possible. Everything a project varies is its workflow code: a harness, a model, a prompt or a whole different path are branches in `.fact/` code, never a feature of fact (`06-workflow-authoring.md`).

Experiments and benchmarks answer different questions:

| | Experiment | Benchmark |
| --- | --- | --- |
| Question | Is this change better than what we have? | How does the same work go today, and how did it go before? |
| Runs | Live runs of real tasks, a share taking the variant, at the same time as the default | Dry runs of fixed benchmark tasks, repeated |
| Measures | Everything, the PR, CI, review and merge included | Up to a change ready to open as a PR: cost, time, outcome, scores of the result |
| Ends | With a decision: ship the variant or stop it | Never: a timeline that grows as the config, fact and the harness change |

They combine: a benchmark can compare an experiment's variants on its tasks, a cheap and controlled first read before (or beside) the live experiment. Benchmarks come first: they give a reading from a few repeated runs, where an experiment needs enough live runs in both arms.

## The Improve tab

A project's **Improve** tab (`/projects/<project>/improve`, after Insights; built in `web/src/components/improve/`, its approved mockup of 13 Dec 2026 deleted once built, in git history) holds the three things a person acts on to improve the workflow, picked in its sidebar (`11-ui-and-notifications.md`, Sub-navigation), in this order: **Benchmarks** (`improve/benchmarks`, the tab's default, and a benchmark task at `improve/benchmarks/<key>`), **Experiments** (`improve/experiments`, `improve/experiments/<name>`) and **Scorers** (`improve/scorers`, `improve/scorers/<name>`). Insights keeps the passive views: its charts split by variant and mark where a harness version or a served model changed. Every change Improve makes to code goes through AI edit and a PR (New experiment, Ship, Stop, New scorer); only benchmark tasks (data) and Analyze write without one. On a public project the tab is public, read only (revised 16 Dec 2026; `11-ui-and-notifications.md`, Public view): a visitor, as a `viewer`, reads its three views and their pages, every action disabled.

Not designed here: lagging quality signals (a revert, a fix touching the same lines within days, a bug linking the PR) come later, and need nothing new, since a score can be written long after its run ended; budgets for scoring and benchmark runs are part of a budget design across every run fact starts by itself (scheduled tasks included), not this one.

## Measures

A *measure* is a number about a run. There are two sources, read the same way by Insights, the experiment analysis and the benchmark timeline:

- **Built-in measures**, from what fact already records for every run (`10-observability.md`): cost, machine time, wall time, human wait, turns, peak context, attempts and loops (checks fixes, CI fixes, review rounds), outcome, the change set's state and `merge_review`, human touches. Nothing new to compute.
- **Scores**, written by scorers (below): a named number about a run, table `run_scores`: the scored run, the score's name, its value (a float), the scorer and its version (the config version of the `.fact/` it ran from), the scoring run, an optional note (the judge's reason), and when it was recorded. A score can be written at any time after its run ended. A changed scorer starts a new series (its version), so scores from an old rubric never mix with a new one's. A score's name is whatever its scorer says: fact never knows the list, so a new metric needs no change to fact.

**Runtime versions.** What runs behind a harness name can change with no commit: the harness CLI the sandbox installed and the model a provider served for an alias. Every agent step records both as the harness reports them (`harness_version`, `served_model`), beside the harness and model the code asked for. They are not part of any key: when they change under a project, they change, and Insights and the benchmark timeline mark the change, so a cost or a time that moved with a new Claude Code release or model shows why.

## Scorers

A *scorer* is project code that scores finished runs, a batch at a time (decided 13 Dec 2026): a small workflow in `.fact/scorers/<name>.py`, marked `@fact.sdk.scorer(name, sample=0, batch=10)`, whose `steps()` returns the scores of each run it was given (`fact.sdk.Scores` per run id: names to floats, each with an optional note). It reads the runs it scores (`self.targets`, each with its task, workflow, outcome, outputs, steps and their measures, and its artifacts: diff, transcripts, logs) and uses the step types every workflow has: a `Script` for static analysis (a linter, complexity, the diff's size, tests run against the result), an `Agent` for a judge with a rubric in `.fact/prompts/`, both, or anything else. It has one workspace for the batch and puts it at each run's result in turn (`await self.checkout(target)`): a live run's last pushed head (its change set's merge commit once merged), a dry run's base SHA with its result bundle applied (Dry runs, below), so setup is paid once per batch; a scorer that needs no files declares `light_workspace`. A run it gives no scores for is left unscored and taken again by a later batch. It can score anything about a run, not only its code: how its review went, how many questions it asked, whether its PR text matches its diff.

A *scoring run* is one run of a scorer over a batch of runs: always dry, in the scored run's project, its cost counted as scoring and never in the scored run's own. Its task is the scorer's own *scorer task* (decided 13 Dec 2026), an internal task `fact:<project>/scorer-<name>` made when the worker first loads the scorer: like a benchmark task, never ready for the scheduler, never closed while the scorer exists (closed, kept as history, once it is deleted) and not in the Tasks tab; its runs are the scorer's history and its cost the scorer's. The runs it scores are its input (`RunInput.scores_runs`, kept on the run row), and each score names the scoring run that wrote it. Never the scored run's own task, whose run in progress, failure cap, handoff note and history it would disturb.

**Background runs and slots.** Scoring runs and benchmark runs are *background runs*: they take a slot of their pool like any run (fact never preempts one), but `start_next` starts one only when no ready task and no run asking for its slot back waits in the pool, so they never delay real work from starting. A scorer task or a benchmark task has one run at a time, as every task (fact reads a task's run in progress and latest run in many places): parallelism comes from several tasks, so a benchmark fill runs its tasks side by side and each task's repetitions in turn, and each scorer scores one run at a time while scorers run side by side. A batch keeps that fast: a backfill of hundreds of runs is a few dozen scoring runs. `fact.sdk.check` checks scorers like workflows. Scorers are workflow code, so a base gives them (`06-workflow-authoring.md`, Shared workflows: `extends`): fact's stock scorers are fact's own `.fact/scorers/`, which every project extending `stock` gets; a project overrides one by a file at the same path, or writes its own.

A scorer runs only when something asks for it:

- an active experiment that lists it scores every run exposed to the experiment, in both arms;
- the project's benchmark settings that list it score every benchmark run;
- **Score past runs** (on Improve's Scorers view) scores the runs of a date range not scored yet by this version;
- its own `sample` rate, declared with it, default 0.

These make the scorer's *waiting runs*: ended runs one of them asks for that its current version has not scored, read from state (only a Score past runs range is stored). Whenever a scorer has waiting runs and its task no run going, a scoring run starts on the oldest, up to its `batch`. Built-in measures need no scorer.

## Experiments

The base is unchanged (`06-workflow-authoring.md`, Experiments): declared in `.fact/project.yaml`, variants with probabilities, assigned once per run at its start by hashing. This design adds:

- **Only workflow code reads them, through `self.experiment(name)`**, called where the code branches. It returns the run's `Assignment` (variant and payload) or `None` for the default, and records the run's *exposure*: that the run reached the decision, in which arm, at which stage, the first time per experiment (durably, through a control activity, so a replay records nothing twice). The run's raw mapping is no longer handed to code, and nothing outside workflow code reads it: no step library, harness adapter or `Script` (a `Script` gets what the workflow passes in its input). Analysis counts only exposed runs, so a run that never reaches the branch (a docs task, a planning run) never dilutes the result.
- **Experiments are the project's own `.fact/`, never shared or inherited** (as its scheduled tasks), for fact's own project too. Declared in its `project.yaml` and branched in its own `.fact/` files: a base never declares or carries one, and `fact.sdk.check` refuses `self.experiment` in a base's files. To experiment on a workflow it takes from a base, a project overrides that file in its own `.fact/` (a project file replaces the base's whole); Ship keeps the variant as the project's own code, Stop removes the branch (and the override, when nothing else in it differs from the base). An experiment never changes the base's repository. A change to fact itself (the SDK, a harness adapter) is a task on fact.
- **Two more fields per experiment**: `description`, prose for the analysis agent (what is tried, what would count as a win, what to watch: no structured hypothesis or thresholds), and `scorers`, the scorers to run on its exposed runs. Optionally `analyze`, a cron (UTC) for scheduled analysis.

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

- **Created with AI edit.** **New experiment** on the Experiments view opens AI edit (`16-decisions.md`, AI edit) with an experiment's prompt: the agent writes the declaration and the branch in workflow code, and its PR is reviewed like any `.fact/` change.
- **Analysis is an agent.** **Analyze** on an experiment's page, or its `analyze` cron, starts a run of the factory's `analyze` workflow for the project (as AI edit's runs work for their project: its cost is the project's). It reads the experiment's description, every exposed run's measures and scores per arm, and samples the transcripts of both arms to explain differences, then writes a report: what changed, how sure it is (fact's volume is small, so it says *directional* until the counts allow more, compares medians with bootstrap intervals and splits by work type and complexity), and a recommendation, **continue**, **ship** or **stop**. The report is the run's `report` output; the experiment's page shows the latest.
- **Decided by a person.** **Ship** opens AI edit seeded with the report, to make the variant the code's only path and remove the experiment; **Stop** opens it to remove the branch and the experiment. Both end in a PR.

Improve's Experiments view lists the project's experiments, active and ended (an experiment's history stays in its runs), each with its arms, exposed runs per arm, the built-in measures and its scores per arm, and the latest report. Insights' charts can split by variant.

## Dry runs

A *dry run* is a run mode, not a workflow (`RunInput.dry`): any workflow runs dry, so a benchmark measures the workflow itself. A dry run never touches GitHub, the tracker or a person:

- **Workspace**: each repository a clone from the runner's repository cache cut at the base SHA the run names, with no later refs and no remote. Nothing newer than the base is reachable from git.
- **Credentials are the guarantee**: the API issues no GitHub token for a dry run and refuses its task writes, so even a step that ignores dry mode cannot push, comment, label or merge.
- **The framework skips what reaches outside**: every activity with an effect outside the run declares it in its `ActivitySpec` (`external`: push, checkpoint, open or update a PR, `report_status`, comments, notifications, `apply_proposal`, filing follow-ups, merge) and a dry run never calls one. `ChangeSet` ends at a change ready to open as a PR; a planning proposal and follow-ups are recorded on their steps, never written; no handoff note or notification. A gate or an agent's question ends the run `needs_human`, which is its result.
- **Project steps declare theirs**: a `Script` with an effect outside its sandbox (a deploy, a message) declares `external=True` and how it runs dry, `dry="self"` (it reads `dry: true` from `FACT_CONTEXT` and handles it) or `dry=<output>` (fact skips it and returns that output). `fact.sdk.check` refuses `external=True` without one. A `Script` that is not external runs as usual: its effects stay in the sandbox.
- **The result is kept**: a dry run pushes nothing, so at its end each repository's commits since the base are stored as a git bundle, `runs/<run>/result/<repo>.bundle`, which scorers start from.

## Benchmarks

A *benchmark task* is an internal task that is a copy (key `fact:<project>/bench-<n>`): the title and body at the moment it was copied, the base SHA, the work type, complexity and labels (so routing sends it where the original went), and `copied_from`, the original's key, shown for reference and readable by a scorer (one that runs the original PR's tests against the result, say), never followed by fact. Nothing of the original comes along: no comments, branch, handoff notes, instructions or conversation. **Add to benchmarks** copies a task (its base SHA: its first run's, else the default branch's head) from its page or a run's page; a benchmark task can also be written by hand on the Benchmarks view. Benchmark tasks live in the factory database, as the other tasks fact creates: they change nothing fact does by themselves, so there is no PR to review (a database reset loses them, with the runs that are their history anyway). They never close, are never ready for the scheduler and are not in the Tasks tab.

A *benchmark run* is a dry run of a benchmark task, routed like any task (trigger `benchmark`), fresh every time: a new workspace at the task's base SHA and none of the task's earlier runs' state. It goes into the project's pool behind every ready task, so benchmarks never delay real work.

**Points.** A benchmark task's results are *points*, each keyed by the task, the config version and the fact version the runs ran (plus the variant when one was forced, below), and filled to the project's `repetitions` runs, whose measures and scores it aggregates (medians, spread). A point once full is never run again: the same key gives the same setup. The runtime versions are recorded, not keyed (Measures, above): a point that saw several shows them.

**Triggers fill missing points**, for every benchmark task of the project, never more:

- a new config version made current (a merged `.fact/` change);
- a new fact version made current;
- the `drift` cron, which runs the current key again for what changed outside the code (a harness CLI, a served model): a point of the current key filled before the last drift run gets a new point;
- **Run** on the Benchmarks view (one task or all), and **Compare**: the tasks run with one experiment's variants forced, one point per variant (the only place a variant is forced).

At most one fill per project at a time; a trigger during one joins it. Settings in `.fact/project.yaml`:

```yaml
benchmarks:
  repetitions: 3
  scorers: [code_quality, tests_pass]
  on_change: true        # fill on a new config or fact version
  drift: "0 3 * * 0"     # UTC
```

Improve's Benchmarks view lists the benchmark tasks (each with what it was copied from, its points, its latest cost and time with the change since the point before, and a line of its cost over time), and a task's page shows each benchmark task's timeline: its points in order, cost, time, outcome and each score, marked where the config version, the fact version, the harness version or the served model changed, and a comparison's points side by side.
