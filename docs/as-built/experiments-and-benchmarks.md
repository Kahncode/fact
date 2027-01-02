# Experiments and benchmarks

How fact measures its own work: scores on runs, dry runs that touch nothing outside themselves, scorers, experiments on
live runs, and benchmark tasks replayed over time. The design is in [experiments](../spec/experiments.md) and
[benchmarks](../spec/benchmarks.md).

## Measures

A run's built-in measures come from what fact records of every run: cost, wall time, machine time, human wait, human
touches, turns, step attempts, and whether it succeeded.

A score is a named number about a run, written any time after the run ended, with the scorer that wrote it, that
scorer's version, the scoring run and an optional note (table `run_scores`).

`PUT /api/v1/runs/{id}/scores` takes a list of scores. Each replaces the run's score of the same name, scorer and scorer
version, so writing again is safe. A missing scorer or version matches only a missing one. The call returns every score
of the run.

The service writes scores, or a run token of any run of the scored run's project, whose run is then recorded as the
scoring run. A pool token never writes one.

`GET /api/v1/runs/{id}/scores` is a project read, open to anyone on a public project. The run page lists the scores
under Usage, only when there are any.

## Dry runs

A dry run is a run mode: any workflow runs, from a fixed commit, and touches nothing outside the run.

Only the factory's own callers start one: scoring runs and benchmark runs, through `start_task(..., dry=DryStart(...))`.
No route starts a dry run of a person's choice.

Each repository starts at a full commit SHA, never a ref. A start that names none for a repository is refused (422),
except a scoring run's, which falls back to the default branch's head.

Two layers enforce the mode. The framework skips everything that reaches outside, and the credentials are the guarantee:
a step that ignores dry mode still cannot push, comment, label or merge.

### What the framework skips

- An activity whose spec is `external` is never called. Its step gets a stub result instead: None, an empty value, or
  the result model's defaults.
- A checkpoint pushes nothing.
- `ChangeSet` ends once it described the change, which becomes the run's `result` output, state `ready`, with the PR's
  title and body. There is no push, PR, CI or review.
- A gate or an agent's question ends the run `needs_human`, asking no one: needing a person is the run's result.
- Follow-ups and a planning proposal stay recorded on their steps and are never filed.
- The run writes no handoff note, reports nothing to its task and notifies no one.
- Starting a dry run resolves none of the task's notifications.

A project `Script` with an outside effect declares `external=True` and, with `dry`, what a dry run does: the output to
return instead of running it, or `"self"` when the script reads `dry: true` from its run context. `fact-check` refuses
an external script without `dry`, since fact cannot know what a script does.

Dispatching and cancelling a GitHub runner job is not external: the job is the run's own runner, not its work. A dry run
on a `github` pool is not supported, because that job holds only a run token.

### The dry workspace

The runner refreshes its repository cache, then makes a new repository holding only what the base commit reaches, with
no remote and no shared objects. Nothing newer than the base can be read from it.

The task branch and the remote-tracking default branch both sit at the base, so the checks that compare a change with
its base work unchanged. LFS files stay pointers. A base the cache lacks fails the prepare step.

A dry run never merges the default branch into its workspace, which has no remote to fetch it from. A scoring run's
clone does hold a newer default branch, to find a live result's base.

On a `docker` pool the clone is made in the cache's container with the run's volume mounted beside it, so the run's own
container never mounts the cache.

A planning workflow run dry gets an ordinary workspace rather than the shared chat container, which mounts the cache.

### Credentials of a dry run

The API gives a dry run's run token no GitHub token and refuses its task writes.

A pool token keeps `read` for a dry run, and nothing else. The cache refresh needs it: full clones never fill the cache,
so without a refresh the base would usually be missing. Only fact's cache container gets that token; no command of the
run's workspace gets one.

### The result bundle

At the end, each repository's commits since its base are stored as a git bundle,
`runs/<run>/result/<owner>.<repo>.bundle`, named in the `result` output with the base it applies on. A repository with
no commit since its base gets none. Then the workspace goes, whatever the run's outcome.

`git fetch <bundle> refs/heads/<branch>` on the base commit gives the run's last commit.

Bundles are uploaded unscrubbed. A bundle is a compressed packfile, so a byte scrub would corrupt it without finding
anything, and it stays in the factory's artifact store.

Commits go through the push's secret check first ([pushes](pushes.md)). A repository whose commits hold a secret the
runner holds is never bundled: the output names what was found, never the value, and the run ends `needs_human` with its
workspace kept. A finding of a betterleaks rule alone is logged.

A bundle that could not be stored is logged and leaves the workspace for a person. It does not change the run's outcome.

## Scorers

A scorer is project code in `.fact/scorers/<name>.py` that scores ended runs a batch at a time: a `Scorer` marked
`@scorer(name, sample=0.0, batch=10)`. What the file may hold is in `.fact/scorers/README.md`.

Scorers are loaded and checked beside the workflows, may import only `fact.sdk`, and are served as the workflow
`scorer-<name>`. A base gives its scorers to the projects extending it.

`steps()` reads the runs it scores in `self.targets` (task with its body and acceptance criteria, workflow, outcome,
outputs, steps with their measures and an agent step's structured answer, artifact keys). It puts its one workspace at
each run's result with `self.checkout(target)`, and returns scores by run id: names to floats, or to a `Score` with a
note.

A target is read one run at a time (`GET /api/v1/runner/runs/{id}/score-targets?scored=`), because its texts are whole
and a batch's together could pass what one Temporal payload holds. The task's text is the one its mirror row holds when
the scoring run reads it, not the one the scored run started with, which no run keeps. A step whose worker died is
closed with its run, so its time stops at the start of its stage's next attempt.

fact ships three stock scorers, all with `sample` 0: `diff_shape`, a script measuring a change's size and the lint
errors it added, `code_quality`, an agent judging it from 0 to 1 against the whole task, and `rework`, which reads a
`standard` run's steps alone: its first review's findings and unmet criteria, its fix sessions and its coding time
(`.fact/scorers/README.md` names each score).

`code_quality`'s judge is never told which model wrote the code or which experiment the run was in, so that its scores
can compare the models.

The runner reports a version's scorers and config version when it reports the version's repositories. The API keeps each
scorer in table `scorers` with an internal scorer task, `fact:<project>/scorer-<name>` ([internal
tasks](internal-tasks.md)): never ready, never in the Tasks list, closed `deleted` when the scorer leaves `.fact/` and
reopened when it comes back.

A scorer's version is the config version of the build that ran it, so a new version starts a new series of scores. It
asks for none: a run already scored is not scored again because `.fact/` changed.

### Waiting runs

An ended run waits for a scorer when something asks for it, until that ask had it scored once, whatever the scorer's
version was (`fact.api.scorer_waits`). Four things ask:

- the scorer's `sample` rate, by a stable hash of scorer and run, for the runs that ended since the scorer first
  appeared, until the scorer has scored them;
- the project's `benchmarks.scorers`, for every benchmark run whose fill recorded them, as it ends, until the scorer has
  scored it;
- a **Score past runs** range (`POST /api/v1/projects/{project}/scorers/{name}/score`, a member's, audited), for the
  runs that ended in it and that the scorer's version had not scored when the person asked, until they are scored after
  that. The range is stored with that moment and version. The last 50 are kept per scorer, and the same range asked
  again replaces the first;
- an experiment's [analysis](#analysis) that waits for its scores, for the runs it covers that the scorer has never
  scored. An experiment that lists the scorer asks for nothing by itself. A comparison's [report](#comparisons) asks the
  same for the runs that count for it.

A scoring run is never scored, and a run that never started never waits.

Waiting runs are read from state at each call, oldest ended first. A `sample` is applied to at most 2,000 ended runs per
call, read apart from the runs a benchmark, a range or an analysis asked for, so the runs it leaves out never hide
those. Only the ranges and the analyses asked for are stored, and how far each scorer's sample got.

Before each scoring start, `advance_sample` moves that point (the end time and id of the last run passed,
`scorers.sample_read_*`) past up to 2,000 runs the sample left out, that were scored or that are out of tries, never
past a sampled run that still waits. Without it, the runs left out would pile up until they filled every read, and newer
runs would get no score. The point holds for the `sample` rate it was reached with: another rate starts again from the
scorer's creation.

A run's end can be recorded late, with a time before that point. So the sampled runs still open are stored by id beside
it, and each stays considered until it is scored or out of tries. The point also stays an hour behind the present, as
the clock of the machine that ended a run may be behind.

A run the scorer leaves out keeps waiting and a later batch takes it again, until two scoring runs that ended
`succeeded` or `nothing_to_do` were given it (`scoring_run_targets`), whatever their version. A range or an experiment's
analysis counts those started since it was asked, so asking again tries again. A comparison's report counts them all,
because its benchmark runs had their tries as they ended. Without that limit, a run the scorer always skips would keep
starting scoring runs and hold back the runs after it. A failed scoring run spends no try.

### Scoring runs

A scoring run is a dry run of the scorer task (trigger `score`) on the scorer's oldest waiting runs, up to its `batch`.
Being a run of its own task, its cost sits on its own row, and the scored task's run in progress, failure cap and
handoff note are left alone.

It is a background run: the scheduler starts one when a pool can take it and its project has no ready task, or on the
[start kept for one](scheduler.md#background-runs), and never while a run asks for its slot back. A scorer task has one
run at a time.

A scorer task is held as any task is, by the failure cap over its failed scoring runs and by `fact:needs-human` ([task
holds](task-holds.md)).

The workspace is prepared at the scorer's first `checkout`, so a scorer that calls none, such as `rework`, has none. It
is cut at the first scored run's result, and its clone holds every scored run's commits. Each checkout cleans what the
scorer left, but for the ignored files setup made, then puts the clone at the next result. It is detached, so the
scoring run's own result stays empty.

A live run's result is the head its PRs were last pushed at, compared with its fork point from the default branch. A dry
run's result is its bundles on their bases. A result that cannot be reached is named `missing`, and the clone goes back
to its branch.

`GET /api/v1/projects/{project}/scorers` lists the scorers with the score names each wrote, what its last run ran as,
what asks for it, how many runs it scored, its cost over 30 days, and whether its task is held (`held`, the
`fact:needs-human` label). `/scorers/{name}` gives one of them, or 404.

`file_url` links the scorer's file on GitHub only in a project that extends no base: with one, the file may be the
base's, and the scorer's row does not say which.

The scorer's page reads one of its scores at a time (`fact.api.scorer_scores`), and a run counts once, by its latest
value of that score, as in a benchmark:

- `/scorers/{name}/weeks?score=` gives each week of the last 90 days, the median, lowest and highest value and the
  count, over live runs only. A run counts in the week it ended, not the week it was scored: Score past runs would
  otherwise pile old runs on today. Weeks start on Monday, UTC, and one without a scored run has no spread.
- `/scorers/{name}/runs?score=&order=` gives a page of the runs it scored, dry ones included, `latest`, `lowest` or
  `highest` first, with the whole count.

SQL does the filters, the median, the order and the page.

## Experiments

An experiment sends a share of a project's live runs down an alternative path of its workflow code. `.fact/project.yaml`
declares it under `experiments`: its variants with their probabilities and payloads, a prose `description` for the
analysis, the `scorers` of its runs, and an optional `analyze` cron in UTC.

A live run gets its variants once, at its start, by hashing the experiment's name with the run's id. The assignment is
stable, and independent from one experiment to another.

Variants take their shares in config order and the remaining runs get the default. `default` is reserved and never a
variant's name, and the probabilities may not add up to more than 1. A variant at probability 0 is assigned to no run,
and a comparison can still force it. The run stores only the experiments that gave it a variant, and
`RunInput.declared_experiments` the names its project declares.

Workflow code reads an experiment only with `await self.experiment(name)`, where it branches: the variant and its
payload, or None for the default.

No activity, harness or helper reads a run's experiments; the workflow passes a step what it needs, such as a harness
for its call (`await self.implement(harness=codex())`).

A base's files may read an experiment. In a project that does not declare it, `self.experiment` returns None and records
no exposure, so it never shows in that project's Experiments view; one declared and then deleted still shows as ended
from its earlier exposures. fact's own `standard` reads `coder` (`.fact/project.yaml`): its `codex_sol`, `codex_astra`
and `pi` variants, at probability 0, run implement, the checks' fixes, address and every session of `ship` on Codex with
the model their payload names, or on Pi with OpenRouter's coding router, and review and learn stay on the workflow's
harness ([standard workflow](standard-workflow.md)).

A run without a `coder` variant then reads one experiment on its provider's other model writing the code, chosen by the
harness its machine has and by its complexity, so each counts only its own runs:

| Experiment | Read by | Variant's probability | Scorers |
| --- | --- | --- | --- |
| `sonnet_coder` (`sonnet`) | Trivial and standard runs on Claude Code | 0.5 | `rework`, `code_quality` |
| `sonnet_coder_complex` (`sonnet`) | Complex runs on Claude Code | 0, for comparisons | None: its live runs all ran on Opus, so an analysis would pay to judge one arm |
| `sol_coder` (`sol`) | Trivial and standard runs on Codex | 0.5 | `rework`, `code_quality` |
| `sol_coder_complex` (`sol`) | Complex runs on Codex | 0, for comparisons | None, likewise: they all ran on Astra |

Forcing one of these variants does not choose the provider: on a machine that takes the other one, the run never reads
the forced experiment, records no exposure to it, and codes on that provider's default (or, live, its assigned variant).
So a comparison of `sol` needs its setups on a pool with Codex alone, as Claude Code comes first on a machine with both.

### Exposure

A run's first `self.experiment(name)` of an experiment its project declares records its exposure: the experiment, the
arm and the stage the run had reached (table `run_exposures`, the first kept). The names already seen are workflow
state, so a replay records nothing twice. Recording is best effort.

An assignment says what a run could have done; an exposure says its code reached the branch. Analysis compares exposed
runs only, so it never counts a run that took neither path.

### Analysis

fact's built-in `analyze` workflow analyses an experiment ([built-in workflows](builtin-workflows.md)). It reads the
exposed live runs of each arm that ended. Dry, scoring and [forced](#run-on-a-task) runs are left out, though a dry run
records its exposures too. The arms of the experiment's page, its exposed runs and the sampled transcripts read the same
runs (`fact.api.experiments`).

Arms compare by medians, each with a 90% bootstrap interval, whole and split by work type and by complexity. Volumes are
small, so a mean would follow one outlier, and a variant may help one sort of task and hurt another. The bootstrap is
seeded: the same runs give the same intervals.

The agent also gets the last 12,000 bytes of a transcript from up to three runs per arm, marked as cut; one deleted
since is left out. They come as untrusted data in its context, not as files in its workspace.

Its answer is the run's `report` output: `continue`, `ship` or `drop`, a confidence of `directional`, `moderate` or
`strong`, a summary and the report.

**Its scorers run first** (`fact.api.analysis_requests`). Asking for an analysis stores the experiment, its scorers and
the moment (`analysis_requests`). It covers the experiment's live runs that had ended by then, exposed in either arm or
forced, that a scorer it lists has never scored: they are read from state, never stored run by run. They wait for their
scorers in the usual batches, and the analysis run starts by itself once every one is scored or out of tries. With no
scorer listed, or nothing left to score, it starts at once and nothing is stored.

That is checked whenever a run of the project ends and at each of the foreman's passes over the project, so a restart of
the API loses nothing. A start that is refused is tried again at the next check.

A scorer held by the failure cap or by `fact:needs-human`, or deleted, does not hold the analysis back. The analysis
reads how many of the exposed runs it compares each scorer left without a score (`ExperimentData.unscored`), those that
ended while others were scored included, and its prompt has the report say so. In a paused project no scoring run
starts, so an analysis with runs left to score waits until the project is resumed; with none left, one a person asked
for starts and the cron's waits.

The experiment's page reads how many runs are left (`runs_left_to_score`, null when no analysis waits) and turns Analyze
off meanwhile.

**Analyze**, a member's, asks for one. So does the `analyze` cron, read at each of the foreman's passes because nothing
ticks in the API: it fires when the cron came due since the last analysis, or since the first exposure when there was
none. The cron's is the scheduler's start (`scheduled: true`), refused and tried again at the next pass while its pools
are full. A paused project's is not tried until it is resumed. One analysis of an experiment is asked for at a time:
Analyze answers 409 while its scoring or its run is going, and a partial unique index keeps one of two asked at the same
moment.

**Ship** and **Drop** are a member's, as every ending, taken in the experiment's
[chat](gate-and-results-chats.md#a-chat-on-results). Ship makes a variant the only path and removes the experiment; Drop
removes the branch, the declaration, and a file that overrode the base's only for the experiment. The buttons on its
page open that chat with the request sent.

An experiment that left the config keeps its history in its runs' exposures and shows as ended.

### Run on a task

**Run on a task**, on an experiment's page, is `POST /projects/<project>/experiments/<name>/runs`
(`fact.api.routers.experiment_runs`): a member's, audited `experiment.run`. It takes a task's key and one of the
experiment's variants, and starts a live run through `start_task` as Run now does, with that variant forced. The
project's other experiments are assigned as usual. A `pool` of the project may be given too, one it does not declare
being 422: the run is then [kept to that pool](scheduler.md#a-run-kept-to-a-pool) for its whole life, and waits while
the pool is paused or has no runner.

It takes any open task of the project, marked ready or not, and a person's start's refusals stand: a run going, an
unfinished dependency, an ancestor not ready, text not trusted, a task for a person, a closed task. A held task and an
idea start too, unlike Run now, and a hold's label stays. An experiment the project does not declare is 404, a variant
it does not have 422. The UI's form shows the refusal; once started, the run opens.

The run records the forced variant (`runs.forced_experiment`, `runs.forced_variant`), as a comparison's runs do. Only
fact's own restarts force it again (`RunStart.restart_of`, `fact.api.forced_starts`): a lost run, a breaking upgrade and
the cloud upgrade's drain. A restart whose project no longer declares the variant is assigned as usual, never refused.
Every other start of the task, the scheduler's after a failure included, is assigned afresh.

Forced runs count in no arm and no analysis, but the experiment's scorers score them with the others, before an
analysis. The experiment's page lists its newest 50 live forced runs apart from the arms, running ones included
(`fact.api.forced_runs`): task, variant, status and outcome, cost, scores and whether the run reached the experiment's
code (an exposure to it).

## Benchmarks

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

### Points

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

### Fills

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

### Comparisons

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

- **Next run.** On each task with no run going, the setup with the fewest runs is next, so they take turns. The run is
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
of `analysis_requests`), so one end never asks twice. The request waits as an experiment's does ([Analysis](#analysis)),
for the comparison's runs still going and for those its scorers have left to score, a run done before it that no
benchmark setting had scored included. The foreman's pass over the project makes up for a run's end the API missed as it
restarted. The report's run is a start of fact's own: in a paused project it waits.

One that was stopped or ended early asks for none, nor does one that finished before fact wrote reports. **Analyze**
asks for it, on any comparison that ended.

A comparison's read gives the latest `report`, `runs_left_to_score` while one waits (null otherwise) and
`analysis_run_id` while one is being written. The list gives the latest report's next step and line alone (`verdict`).

A comparison forces a setup's variant on its runs, as [Run on a task](#run-on-a-task) does on a live run.

## Who reads and writes them

Every reader of a project reads its benchmarks, comparisons, experiments and scorers, an anonymous visitor of a public
project included. A comparison's preview needs a signed-in reader. Their other routes need write access, a comparison's
stop included, and so do the endings of a [chat on results](gate-and-results-chats.md#a-chat-on-results), Ship, Try on
live runs and Drop among them.

`GET /api/v1/projects/{project}/improve-counts` counts the project's benchmark tasks, comparisons, experiments and
scorers for the Improve sidebar. The sidebar does not read the lists, which work out every item's points, arms and
costs.
