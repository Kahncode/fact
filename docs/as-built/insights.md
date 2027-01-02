# Insights

What each number on the Insights pages counts, how a workflow's versions are numbered, and how a count links to the runs
behind it. Scores, experiments and benchmarks have [their own page](experiments-and-benchmarks.md).

## Windows

`GET /projects/{project}/insights?from&to` counts a project's runs created in the window: the 7 days to now by default,
at most 366. Days are UTC, and empty ones are listed.

The numbers are computed in Python over the window's runs, steps and outputs. A window is a few hundred runs, so loading
them is cheap, and each definition stays one readable function. Python also keeps SQLite and Postgres identical, without
percentile functions of their own.

A load selects only the columns its numbers use: `RUN_COLUMNS` and `STEP_COLUMNS` in `api/src/fact/api/insights.py`,
never a step's inputs, outputs, instructions or file references. The project's and a workflow's numbers read steps
through one query (`read_steps`), and reading a column it did not load raises. A number that needs another column adds
it there.

Why: those unused columns are about 85% of a step row, which made Insights one of the largest reads of the hosted
database.

An open page, and a project's Home, refresh the numbers at most once every 5 minutes, and only when a run changed ([live
updates](web-app.md#live-updates)).

A project's numbers count all its runs, those of fact's [built-in workflows](builtin-workflows.md) (an analysis)
included, with their cost. One workflow's numbers count that workflow's runs alone.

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

**Task done**: one of its runs succeeded, and its change set, if it has one, merged.

## Cost and time

A cost neither reported by a harness or a script nor [estimated](harness-adapters.md#codexs-cost) is unknown, counted
apart and never as 0. Why: [a cost no harness reports is
estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

Cost per task done is the window's whole known cost over the tasks done. Cost per run averages only the finished runs
whose every step that ran a model has a known one.

Stages, tokens and the totals per harness and served model count finished steps only.

A step counts whole under the main model its harness or its script reported (`steps.served_model`), also when several
answered, else under the one its code asked for. When an alias such as `opus` moves to a new model, each model keeps a
row of its own.

Total time is from start to end, machine time the run's steps, waiting time the time spent waiting on a person. A
workflow's times and cost per day are the median with the 25th and 75th percentiles, interpolated between the two
nearest values.

A day's cost covers only the runs whose every step that ran a model has a known cost; the others are counted beside it
as unknown.

The share of a workflow's runs that succeeded is of the finished ones, and counts `nothing_to_do` as a success.

## Per day

Each chart counts a day by what it is about, so a run can count on different days in different charts.

| Chart | Counted on the day |
| --- | --- |
| Runs per day | the run was created |
| Change sets merged | the change set merged |
| Cost per day | each step ended |
| Human actions | a notification that asks for something was opened, or resolved |
| A workflow's time and cost per run | the run ended |

- **Merged**: a change set counts once, however many PRs it holds. Its merge time is its output row's last write: the
  row is written last when it is recorded merged, so no merge time has to be stored. It splits by whether someone acted
  on the run before the merge: a touch, an answered gate or a wait for review.
- **Cost**: a run can span days, so its own total would put it all on one. The chart can therefore differ from the
  window's total cost.
- **Human actions**: open gates, PRs ready for review, held tasks and errors, but no [project
  problem](project-problems.md#stored-as-notifications). Each day also counts those still open at its end. A task with
  several counts several times, though the Inbox shows one row.

## One workflow

`GET /projects/{project}/workflows/{workflow_type}/insights` gives the same for one workflow, with its headline numbers
beside the previous window's. Each stage adds its first version, its runs by attempts (1, 2, 3, 4 or more), its time and
cost day by day, and the previous window's.

The headline and the stages count the runs created in the window; the days count those that ended in it, whenever they
were created. The two can count different runs.

### Versions

A workflow version is the shape of a run's recorded stages: each stage's id, executor and the stage it loops to, in
order, labels left out. A worker build would not do: it changes with every commit, which says nothing about the
workflow.

Versions are numbered from 1 by each shape's first run over the workflow's whole history, so a version keeps its number
whatever the window. Runs created at the same time are ordered by id.

SQL groups the workflow's runs by `runs.manifest_shape`, the hash of the shape, on every request. `read_history`
(`api/src/fact/api/insight_versions.py`) gets one row per version: its first and last run's time and its newest run's
stages, for the labels. A window's run is matched to its version by its own `manifest_shape`. A long history therefore
sends no more than a short one with as many versions.

A run with no `manifest_shape` has no version: it recorded no stages, or it ran before the column existed (2026-12-25).
Those older runs are not backfilled, so a version's number and first run count only the runs since.

The versions with a run in the window are listed, the newest first, each with its first and last run, the stages it
added and removed, its success rate, its median time and its attempts per stage.

`version=<n>` limits the headline and the stages to that version's runs, compared with the previous version's in the
same window, not with the previous window. The days stay over every run. An unknown version is 404.

### Edge shares and moves

`fact.api.stage_moves` gives one workflow's answer two fields about the drawn version (`version`, else the newest
run's): `edges` (how many of its runs created in the window went along each edge) and `moves` (every move any run of the
version ever made). A move goes from one step's stage to the next one's, by start time. Folded stages are passed over,
and none leaves a stage any agent step can lead to for another stage.

`edges` counts each run once per stage, on its first move out of it, and is computed from the steps the page already
reads. The UI's share is that count over those of all the stage's moves, so a stage's shares add up to 100%. A run that
ended at the stage took no edge and is left out. A way out almost every run took reads ">99%", never "100%", which is
for the only way taken.

Why the first move: a run that loops takes several edges out of one stage (back to Implement, then on to Review), and
counting every one would not add up to 100%. The first one says what usually happens after the stage, a loop included.
The cost: an edge only ever taken on a later pass has no share.

`moves` is one query over all the version's runs that returns the pairs of stages alone. `runs.manifest_shape`, a hash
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
SQL expressions Insights counts with, so a number and the list it opens cannot drift apart. SQL also lets the server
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

A chart needs the filter of its own day. A day of merges holds runs created on other days, and a run's costed steps can
end on other days than the run, or before it ends at all.

Active runs come first, then the newest. `sort=cost` and `sort=duration` put the largest first, runs not ended last by
duration. A page holds 50 runs by default, at most 200.

In the UI the window and the filters are in the URL, so a view can be linked. The windows offered are fixed, which keeps
the charts' days readable without a date picker. Every figure a chart draws is also readable as text, in a legend, a
tooltip or a table: the palette alone does not have enough contrast.
