# Benchmarks

How fact replays benchmark tasks and compares setups on them. Dry runs, scorers, and who may read and write these, are
in [Experiments and benchmarks](experiments-and-benchmarks.md); the design is in [benchmarks](../spec/benchmarks.md).

A benchmark task is a fixed copy of a task, replayed dry at each version of the project to see what a change did to
cost, time and scores.

It is an internal task, `fact:<project>/bench-<n>`: never ready, never in the Tasks list, closed only by its deletion,
which keeps its runs and points.

**Add task** copies a task once (title, body, work type, complexity and labels, but fact's own `fact:*`) and never reads
the original again. It also takes one written by hand, with a commit for every repository.

Only a past task is copied: a tracker's task that is done and that fact ran. A planning chat is no such run, and one of
the other runs must have recorded a change set or a dry run's result: without either, the commit the work started from
is not known, and the task is refused with a sentence asking to write it by hand. Done is the state the UI shows (closed
as completed, or closed with no reason and a merged change set). fact's own tasks, human tasks, and open, dropped or
otherwise closed ones are refused with a sentence saying which. Why: an open task has nothing to be judged against, and
a done one fact never ran has its work on the default branch already.

`fact.api.benchmark_eligibility` is that one rule, as SQL over the task mirror. The add route refuses by it, the task's
and the run's reads answer `can_benchmark` with it (a run's only once the run ended), and `GET
/search?benchmarkable=true`, Add task's picker, filters by it.

A copy starts where its task's first work run with a result did, repository by repository: a dry run's recorded base, or
the merge base of a live run's PR head with the default branch. A repository no run of the task left anything in starts
at the default branch's head. A commit given with the copy replaces it, repository by repository.

`benchmarks:` in `.fact/project.yaml` sets `repetitions` (3, at most 20), `scorers`, `on_change` (true) and `drift`, a
UTC cron. fact's own sets only `scorers`, to `rework` and `code_quality`.

A benchmark run is a dry run of a benchmark task (trigger `benchmark`), started as a background run after scoring runs,
one per task at a time. It starts fresh: no handoff note, no instructions, no conversation. It is never restarted:
`RunStart.restart_of` refuses a dry run, and a [lost](task-mirror.md#lost-and-orphan-runs) one is only recorded
`stopped`.

It takes the default of every experiment, whatever the probabilities, but for the variant its [comparison](#comparisons)
forces (`FoundTask.benchmark`, set by `fact.api.forced_starts`).

## Points

A point is a task's runs at one config version and one fact version. It is full when its runs, those still going
included, reach the `repetitions` it was made with, and a full point is never run again. A failed run counts: its
outcome is a measure. A [lost](task-mirror.md#lost-and-orphan-runs) one does not, as it measured nothing, nor does one a
person stopped, whose numbers are partial, so the fill starts another.

A run counts for a point only when the versions it recorded match the point's, or are not recorded yet. A run whose
version moved while it waited belongs to no point, and the fill starts another.

A point reports its ended runs, how many succeeded, and the median, lowest and highest cost, machine time, wall time and
each score. It also names the harness versions and served models it saw, which are not part of its key, and lists its
runs, the ones still going included, each with the pool it ran on last. The pool is not part of the key either, so a
project's number of pools never changes how many runs a point gets.

A scorer's main score, the one named as the scorer is, comes before its others (`score_names`).

The list reads each task's newest points in one query, and a task's page its 200 newest at most
(`fact.api.benchmark_points`).

## Fills

A fill runs the missing repetitions of the points it names. A project has at most one open, and a trigger during it
joins it. It ends once each of its points is full or no longer of the current key: a point left behind by a new version
is never filled (`still_fills`).

The current key is the config and fact version a runner last made current. The API learns it from `POST
.../route-holds/release`, the one call that already says "this version is now current" for a config change and a fact
upgrade alike.

A changed key asks for a fill while `on_change` is on. The `drift` cron, read at each of the foreman's passes, makes a
new point beside a full one, to measure what changed outside the code. A paused project gets no drift fill.

Each task says where it stands against the current key (`fact.api.benchmark_progress`): `never_run`, `waiting`,
`running`, `up_to_date` or `outdated`, and which comparisons going now use it (`comparisons`). `GET .../benchmarks/fill`
says how far the open fill is and what asked for it, and answers null once its runs ended.

**Run** fills one task or all of them. It answers 409 when no version was made current yet.

The fill's runs start in the order of its points, where those **Run** asked for come before the timeline's.

A fill runs the timeline's runs alone. The runs a comparison makes with a variant forced are in no fill, no progress and
no point the API shows.

## Comparisons

A comparison runs two or more setups on at most 50 benchmark tasks a person chose, `runs_each` times each, the project's
`repetitions` by default (tables `comparisons` and `comparison_tasks`, `fact.core.comparisons`).

A *setup* is a variant of the comparison's experiment, or the default, on one runner pool (`fact.core.setups`). One of
them is the `reference` the others are compared with: the one the person picked, else the first default, else the first
setup. The default need not be there. With no experiment every setup is the default, and the comparison is of the pools
alone. A setup is named by its variant alone when all are on one pool, else `<variant> on <pool>`, and that name is its
key in the results and the report.

Its runs are never listed on it. They are found through what they ran (`fact.api.comparison_runs`): the task's benchmark
runs on a setup's pool with its variant forced, or with none for the default, made while it went, or before it started
at the version current then. The oldest `runs_each` of each task and setup count, those still going included. So a
finished run is not paid for twice, and two comparisons of the same task and setup share theirs. A run with a step on
another pool than its last, as one no setup kept may have after a long wait, is of no setup. A run that ended `stopped`
counts nowhere, and another takes its place.

A run still needs a point (`benchmark_runs.point_id`). The default's is the task's ordinary one at the current key, so
the timeline shows it too. A variant's names the variant, and only holds its runs. `benchmark_runs.comparison_id` says
which comparison started a run.

`fact.api.comparison_steps` moves comparisons on, from the database alone, at each benchmark run's end, before each
background start and at each of the foreman's passes over the project:

- **Next run.** On each task with no work run going, the setup with the fewest runs is next, so they take turns. The run
  is
  [kept to the setup's pool](scheduler.md#a-run-kept-to-a-pool). While that pool takes no run, the task's other setups
  wait with it, so a version made current meanwhile falls on all alike; other tasks go on (`startable`). Comparisons go
  before the fill, the oldest first, each run at the version current when it starts.
- **A task is left out**, with the reason, when a run of it succeeded without an exposure to the experiment, if the
  comparison has one, or when the benchmark task was deleted. The others go on.
- **It ends** `finished` once every run ended, `stopped` by a person, or `ended_early` with the reason: a version made
  current, or the config read before a start, no longer declares its experiment, a variant or a pool, or every task was
  left out. It is never deleted but with its project.

**Stop** ends it first, then cancels its runs in progress, a left-out task's included, but for those another comparison
going counts, a fill started, or the open fill needs for a point (`fact.api.comparison_stop`). A run that was starting
meanwhile is cancelled as soon as it started. Asked again, it asks again for the runs still going.

| Route, under `/api/v1/projects/{project}` | What it does |
| --- | --- |
| `GET comparison-preview` | For what a start would take, each setup written `<variant>@<project>/<pool>`: how many runs, ended, going and left, and what those left would cost at each task's average, with how many ended on each task. Refused as a start is. |
| `POST comparisons` | Starts one. 404 for an experiment not declared, 422 for a variant, a pool or a task that cannot be compared, the same setup twice, fewer than two setups or no task, 409 with no version current yet. |
| `GET comparisons`, `GET comparisons/{id}` | A page of them, or of one `experiment`'s, newest first, counted in SQL; one with its results, what its runs cost, whether the project still declares what it compares (`declared`), and why a waiting one waits (`fact.api.comparison_waits`): the project paused, how many ready tasks wait too (`more_ready` when that count stopped at the 10 the scheduler would try, so the page says "10 or more"), background runs, with how many older comparisons go before it, or a setup's pool (`waits_for_pool`) that is paused or has no runner. |
| `GET comparisons/{id}/runs` | A page of its runs, newest first, each saying when it was made before the comparison, or why it counts in no result. |
| `POST comparisons/{id}/analyze` | Asks for the report of one that ended, written once its runs ended and were scored. 409 while it goes on, while a report is asked for or being written, or when none of its runs counts. |
| `POST comparisons/{id}/stop` | Stops it. One that ended by itself keeps its own end. 502 when Temporal refuses to stop a run: the comparison is stopped, and asking again retries its runs. |

The results (`fact.api.comparison_results`) give each setup's ended and succeeded runs, then the medians of cost,
machine time and scores over the succeeded ones alone. A run with a step of unknown cost has no cost there. A change
from the reference is read on each task, then combined over the tasks both have: a geometric mean for cost and time, a
mean difference for scores. An arm with fewer than 5 ended runs makes `too_few_runs` true. A change over every task is
`clear` when at most 5% of the ways to deal each task's runs to the two arms (every way, or 200 at random when there are
more) change as much on the same side, by means, as many ways share a median. Drawing again from each task's own runs
would not do: a task with one run per arm always draws the same, so chance would read as clear.

Two setups of one pool whose succeeded runs were mostly on different machines are named with them (`machines`,
`fact.api.comparison_machines`): the difference may then be the machine's. A run is on the machine its steps spent the
most time on, and a setup on the one that ran more than half of its runs.

**The report** (`fact.core.comparison_data.ComparisonReport`) names a next step (`ship`, `try_live`, `run_more` or
`drop`), the best setup, one line, the ranking with a reason per setup, and the whole text. The built-in `analyze`
workflow writes it, on the comparison's own analysis task, `fact:<project>/analyze-comparison.<id>`. Its agent reads
each setup's results over every task and per task, the tasks left out with why, each run's figures, how many runs each
scorer left without a score, and the end of a transcript from up to three runs per setup.

What was compared is not in the answer's schema, so the workflow checks it: a report that does not rank every setup
once, whose best setup is not the first ranked, or that says `ship` or `try_live` with a default as the best is asked
for once more, then the run fails. A comparison of pools alone has no variant to act on: its report's next step is
`run_more` or none.

A comparison that finishes asks for its report itself, in the transaction that ends it (`comparison_steps.settle`, a row
of `analysis_requests`), so one end never asks twice. The request waits as an experiment's does
([Analysis](experiments-and-benchmarks.md#analysis)),
for the comparison's runs still going and for those its scorers have left to score, a run done before it that no
benchmark setting had scored included. The foreman's pass over the project makes up for a run's end the API missed as it
restarted. The report's run is a start of fact's own: in a paused project it waits.

One that was stopped or ended early asks for none, nor does one that finished before fact wrote reports. **Analyze**
asks for it, on any comparison that ended.

A comparison's read gives the latest `report`, `runs_left_to_score` while one waits (null otherwise) and
`analysis_run_id` while one is being written. The list gives the latest report's next step and line alone (`verdict`).

A comparison forces a setup's variant on its runs, as [Run on a task](experiments-and-benchmarks.md#run-on-a-task) does
on a live run.
