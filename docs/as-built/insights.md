# Insights

What each number on the Insights pages counts, how a workflow's versions are numbered, and how a count links to the runs
behind it. Scores, experiments and benchmarks have [their own page](experiments-and-benchmarks.md).

## Periods

`GET /projects/{project}/insights?days=` and its workflow sibling answer for the last 7, 30 or 90 full UTC days, ending
yesterday (7 by default; another value is 422). The answer gives `first_day` and `last_day`, and lists every day, empty
ones included. Every number about runs counts the runs created in those days, each on the day it was created.

`no_full_day_yet` says the project was added today, so its first numbers show tomorrow.

An open page, and a project's Home, refresh the numbers at most once every 5 minutes, and only when a run changed ([live
updates](web-app.md#live-updates)).

A project's numbers count all its runs, those of fact's [built-in workflows](builtin-workflows.md) (an analysis)
included, with their cost. One workflow's numbers count that workflow's runs alone.

## Day summaries

Insights adds up stored days and reads no run to count it. `fact.api.day_summaries.ensure_days` runs first on every
load: it computes the days of the period that need it, stores them and commits. A day needs it when:

- it was never computed;
- it was computed with another version of the definitions;
- it is not settled and was last computed before today (UTC).

A day is settled when all its runs have finished and none has a change set still `open`. Nothing else computes a day.

| Table | One row per | Holds |
| --- | --- | --- |
| `project_days` | project and day | That the day was computed, for every workflow at once, and its human actions. A day without a run has this row alone, so it is not read again. |
| `day_summaries` | project, day, workflow and `manifest_shape` (empty for runs with none) | `sums` (`DaySums`), `run_values` (`RunValues`: each finished run's times and cost, and those of its stages) and `moves`. |

Both say whether the day is settled, when it was computed and with which definitions. `DEFINITIONS`, in
`api/src/fact/api/day_figures.py`, moves by one with any change to what a summary holds or counts; a stored day of
another version is then computed again when it is next read.

Medians and percentiles need the values of the runs themselves, as a median of daily medians is another number.
`run_values` grows with the runs, so it is a deferred column: the project's numbers, which need only sums, never select
it.

A computation (`fact.api.day_compute`) takes at most 7 days in a row at once, so a first load of 90 days never holds
them all in memory. It selects only the columns its numbers use (`RUN_COLUMNS`, `STEP_COLUMNS`), never a step's inputs,
outputs, instructions or file references, and the recorded stages of the newest run of each summary alone. Reading a
column it did not load raises.

Two requests may compute one day at once. Each replaces the day whole in one transaction, which writes the day's
`project_days` row first: on Postgres the second waits there for the first, then stores the same. Both answer.

Percentiles and definitions stay in Python, which keeps SQLite and Postgres identical and each definition one readable
function.

## What a run counts as

The definitions are SQL expressions in `api/src/fact/api/run_predicates.py`.

| Bucket | The run |
| --- | --- |
| `auto_merged` | its change set merged with no person's review |
| `human_review` | its change set merged after a maintainer's approval, or a person merged it |
| `failed` | ended `failed` or `needs_human` |
| `other` | anything else, runs still going included |

How it merged is what the change set's output recorded, never a classify step's route or a PR label. A merged one that
records nothing counts as a human review: only what fact recorded merging alone is auto merged.

**Needed a person**: a finished run where a gate was answered (on the task or in fact), someone gave an instruction or
stopped it, it waited for a review, or its change set merged with a human review. Counting touches through the API alone
would miss the main way fact asks: a question answered on the issue.

**Failed at a stage**: the stage of the run's last step that did not pass, else of its last step.

**Attempts at a stage**: the run's step rows there. A run reached a stage when it has one.

**Task done**: one of its runs succeeded, and its change set, if it has one, merged. A summary keeps the keys of the
tasks its runs did, so a task two runs did counts once in a period.

## Cost and time

A cost neither reported by a harness or a script nor [estimated](harness-adapters.md#codexs-cost) is unknown, counted
apart and never as 0. Why: [a cost no harness reports is
estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

Cost per task done is the period's whole known cost over the tasks done. Cost per run averages only the finished runs
whose every step that ran a model has a known one.

Stages, tokens and the totals per harness and served model count finished steps only.

A step counts whole under the main model its harness or its script reported (`steps.served_model`), also when several
answered, else under the one its code asked for. When an alias such as `opus` moves to a new model, each model keeps a
row of its own.

Total time is from start to end, machine time the run's steps, waiting time the time spent waiting on a person. A
workflow's times and cost per day are the median with the 25th and 75th percentiles over the finished runs created that
day, interpolated between the two nearest values.

A day's cost covers only the runs whose every step that ran a model has a known cost; the others are counted beside it
as unknown.

The share of a workflow's runs that succeeded is of the finished ones, and counts `nothing_to_do` as a success.

## Per day

Every chart about runs counts a run on the day it was created, so a headline number is the sum of its chart.

- **Merged**: a run whose change set merged counts once, however many PRs it holds and whenever it merged. It splits by
  whether someone acted on the run before the merge: a touch, an answered gate or a wait for review.
- **Cost**: the known cost of the day's runs, whenever it was spent, with the steps of unknown cost counted beside it.
- **Human actions** are notifications, counted on the day they were opened or resolved: open gates, PRs ready for
  review, held tasks and errors, but no [project problem](project-problems.md#stored-as-notifications). Each day also
  counts those still open at its end. A task with several counts several times, though the Inbox shows one row.

## One workflow

`GET /projects/{project}/workflows/{workflow_type}/insights` gives the same for one workflow, with its headline numbers
beside the previous period's, whose days are computed too. Each stage adds its first version, its runs by attempts (1,
2, 3, 4 or more), its time and cost day by day, and the previous period's.

### Versions

A workflow version is the shape of a run's recorded stages: each stage's id, executor and the stage it loops to, in
order, labels left out. A worker build would not do: it changes with every commit, which says nothing about the
workflow.

Versions are numbered from 1 by each shape's first run over the workflow's whole history, so a version keeps its number
whatever the period. Runs created at the same time are ordered by id.

SQL groups the workflow's runs by `runs.manifest_shape`, the hash of the shape, on every request. `read_history`
(`api/src/fact/api/insight_versions.py`) gets one row per version: its first and last run's time and its newest run's
stages, for the labels. A day summary is matched to its version by its `manifest_shape`. A long history therefore sends
no more than a short one with as many versions. This is the one read of runs that settled days keep, as no period holds
a workflow's whole history. It leaves out the runs created today, as the numbers do.

A run with no `manifest_shape` has no version: it recorded no stages, or it ran before the column existed (2026-12-25).
Those older runs are not backfilled, so a version's number and first run count only the runs since.

The versions with a run in the period are listed, the newest first, each with its first and last run, the stages it
added and removed, its success rate, its median time and its attempts per stage.

`version=<n>` limits the headline and the stages to that version's runs, compared with the previous version's in the
same period, not with the previous period. The days stay over every run. An unknown version is 404.

### Edge shares and moves

`fact.api.stage_moves` gives one workflow's answer two fields about the drawn version (`version`, else the newest
run's): `edges` (how many of its runs created in the period went along each edge) and `moves` (every move any run of the
version ever made). A move goes from one step's stage to the next one's, by start time. Folded stages are passed over,
and none leaves a stage any agent step can lead to for another stage.

`edges` counts each run once per stage, on its first move out of it, and is summed from the
day summaries. The UI's share is that count over those of all the stage's moves, so a stage's shares add up to 100%. A
run that
ended at the stage took no edge and is left out. A way out almost every run took reads ">99%", never "100%", which is
for the only way taken.

Why the first move: a run that loops takes several edges out of one stage (back to Implement, then on to Review), and
counting every one would not add up to 100%. The first one says what usually happens after the stage, a loop included.
The cost: an edge only ever taken on a later pass has no share.

`moves` is one query over the steps of all the version's runs that returns the pairs of stages alone. It runs when a day
of the version is computed, and its answer is stored in that day's summary: Insights reads the one computed last, so a
move a run made since shows once a day of the version is computed again. `runs.manifest_shape`, a hash
of the version's shape set with the manifest, is what picks them in SQL. The run page reads them from `GET
/runs/{id}/moves`. Both pages keep the moves they first read, so a live refresh never changes a graph's layout, and the
run page draws its graph once they are read.

## Project activity

`GET /project-activity` answers, in one read, what Home's project cards, the Projects page and the open project switcher
show: runs going, those [paused](runner-pools.md#a-paused-run) counted apart, tasks next up (the
[scheduler's](scheduler.md#preview) own answer), change sets merged on each of the last 7 UTC days, the latest merge,
and the failed runs (which no page shows) and known cost of those days. A change set counts once however many PRs it
holds, as in Insights, so a project's card, the Projects table and the switcher say the same number as its dashboard.

## From a count to its runs

Every count links to the Runs list filtered the same way. `GET /runs` and `GET /projects/{project}/runs` filter with the
SQL expressions Insights counts with, so a number and the list it opens follow one definition. The list is live, so for
a day that is not settled it can be ahead of the stored number. SQL also lets the server
page and count the list, whatever its size.

The count of every match is in the `X-Total-Count` header, which leaves the answer a plain list.

| Filter | Matches |
| --- | --- |
| `bucket`, `merge`, `failed_stage` | as defined above |
| `needed_person` | finished runs a person acted on; `false` is finished runs no one did |
| `stage`, with `attempts`, `min_attempts`, `max_attempts` | runs that reached the stage; the counts need a stage (422) |
| `version` | one version, by its `manifest_shape`; needs one workflow and a project (422) |
| `since`, `until` | created in the window |
| `merged_since`, `merged_until`, `merged_by` | change set merged in the window, with a person or without |
| `ended_since`, `ended_until` | ended in the window |
| `cost_since`, `cost_until` | has a step whose cost counts in the window |

The filters by merge, end and cost day date from when those charts counted on such days. Insights now counts on the
day of creation, which `since` and `until` filter.

Active runs come first, then the newest. `sort=cost` and `sort=duration` put the largest first, runs not ended last by
duration. A page holds 50 runs by default, at most 200.

In the UI the window and the filters are in the URL, so a view can be linked. The windows offered are fixed, which keeps
the charts' days readable without a date picker. Every figure a chart draws is also readable as text, in a legend, a
tooltip or a table: the palette alone does not have enough contrast.
