# Insights

What the Insights tab measures and how it is read: the project's overview, one dashboard per workflow, and the links
from a number to the runs behind it. The colours and shapes of the charts are in [the design
system](../design/README.md).

## Insights

Insights answers four questions: what does the work cost, how long does it take, where does it fail, and what waits on a
person. It exists per project and per workflow, later per organization.

Usage windows of a model account are not shown, because the factory stores none ([runner-pools.md](runner-pools.md)).

The **overview** shows headline numbers: runs, the share that needed a human, the share of change sets auto merged,
tasks done, and the cost in total and per task done. Under them:

| Chart | Shows |
| --- | --- |
| Change sets merged per day | The headline chart: split by whether a person acted on the run before the merge |
| Runs per day | The runs created each day, by outcome |
| Cost per day | The known cost of the steps that ended that day, as an area under its 7-day average |
| Human actions per day | What waits on a person at each day's end, with what was opened and resolved |
| Tokens | A table per harness and served model |

A project's [Home](ui-home.md) shows the same charts over 7 days, without Tokens. Each workflow's dashboard shows the
first two and Tokens, scoped to it.

**Change sets merged per day** counts each change set once, on the day it merged, however many PRs it holds, so its
count matches the runs it links to. A person acted when they answered a question or gate, added an instruction, stopped
the run, or had to review, approve or merge.

**Cost per day** is headed by the window's total, the average per day and the peak day. A day with steps that reported
no cost is marked under the axis, as an unknown cost is never 0.

**Human actions per day** counts the notifications that ask a person to act, never the informational ones.

- It is headed by what waits now, opened and resolved.
- Its main chart is what is still open at each day's end, so whether it accumulates shows.
- A strip under it has opened above a zero line and resolved below, on its own scale.

**Tokens** has a row per harness and [served model](experiments.md#runtime-versions) over the window's finished steps:
steps, uncached input, cache read, cache write, output, total known cost, and the steps that reported no cost. Its last
row totals the window. A cost neither reported nor [estimated](harnesses.md#configured-per-step-in-project-code) is
unknown.

A step whose harness reported no served model counts under the model its code asked for.

Why the served model: code asks for an alias such as `opus`, and the model behind it changes with no commit. A row per
alias would add up two models and hide what each costs.

Charts have no table view. How an experiment's variants split them is in [experiments.md](experiments.md).

### Fresh enough

The numbers load when a person opens the page or changes the period, the workflow or the version. While the page stays
open they refresh at most once every 5 minutes, however many runs change, and only when one did. Coming back to the
browser tab does not refresh them sooner. The charts on a project's [Home](ui-home.md) follow the same rule.

Why: every load reads all the runs of the window and their steps, and trends over days do not move with one run.
Refreshing them on each run change made an open page a large part of the hosted database's egress. A run that just ended
can take 5 minutes to show in the charts; the Runs list shows it at once.

A load reads only the columns its numbers use, never a step's inputs, outputs or instructions.

## Workflow dashboard

A workflow's dashboard says how its runs behave and what each version changed. It uses plain words, for readers whose
first language is not English:

- **Machine time**: only while its steps run.
- **Total time**: a run's start to its end, every wait included.
- **Waiting for you**: while a question, a gate or a review waits on a person.

The UI never says "wall time" or "human wait".

From top to bottom:

1. **Headline numbers**, one row: runs, the share that succeeded, median machine time, median total time, average cost
   per run, and attempts per stage (averaged over each stage a run reached). Each shows its change against the previous
   window of the same length, or against the previous version when one is picked.
2. **How long a run takes**: one chart with a switch between Machine time, Total time and Waiting for you, never two
   axes. It opens on Machine time, the one to compare runs and versions by: how long a person took to answer says
   nothing of the workflow.
3. **What a run costs**, drawn the same way.
4. **Runs per day** and **change sets merged per day**.
5. **Stages**: the stage graph and its table.
6. **Versions**: one row per workflow version.
7. **Tokens**, as on the overview.

**How long a run takes** plots, for each day, the median of the runs that ended that day, with a band holding the middle
half of them (25th to 75th percentile). A day without a run leaves a gap. A dashed line marks the day each workflow
version first ran; a click on it picks that version.

**What a run costs** plots the finished runs whose cost is known. Runs with a step that reported no cost stay out of the
band, and each day with one is marked under the axis, its tooltip saying how many. A day opens its runs, the most
expensive first.

### Stages

The stage graph is the run graph's shape and layout ([ui-runs](ui-runs.md#run-graph)), with no run's status and no route
in the accent colour, which marks only what a person points at or selects. It shows, on each node, the stage's average
time per run and attempts per run, and on each way off the main path (an alternative step, a failed check, asking a
person) the share of the window's runs (7, 30 or 90 days, as the page's filter says) that reached the stage and went
that way. It shows every alternative step the workflow declares, whether or not a run took it yet, so a new version's
graph is whole from its first run. A failed check shows once a run of the version failed there (every declared one
before any run), and asking a person, which can follow any agent step, under each stage whose runs asked. A share shows
from the first run; the page says how many runs there are. A failed check always has its arrow back beside its label. An
alternative step's arrow back shows when a person points at the step or selects it, since its chip already names where
it goes back to. It is linked to the table: hovering or selecting a stage on one highlights it on the other.

The table's columns:

- the stage;
- the runs that reached it, with their share;
- attempts per run, with a small bar of how many runs needed it once, twice, three times, four or more;
- **Time per run** and **Cost per run**, each an average, with a sparkline of its daily median over the whole window and
  its change;
- the runs that failed there, with their share.

A stage's time is the machine time of its steps in a run, every attempt added. Averages are over the runs that reached
the stage.

A change with nothing to compare against reads `—`, with a tooltip saying why: no run reached the stage in the previous
window or version, or there is no version before.

### Stage panel

Picking a stage, by its node or its row, opens a panel as the run page's step panel opens ([ui-runs.md](ui-runs.md)),
with the same handle and remembered width. Escape, the close button or a second click closes it. Under the stage's name
it says what the stage does, when the workflow describes it. It shows:

1. the stage's time per run and its cost per run, day by day;
2. its runs by attempts, with how many ran it more than once;
3. its totals: **Cost** and **Machine time**, each with its average per run; **Attempts**, with how many were repeats;
   **Share of the workflow**, of its cost and of its machine time;
4. its four token types;
5. **Failed runs**: the 5 newest runs that failed at the stage within the window and version, in the Runs table's style
   without the Workflow, Duration and PRs columns, with "View all N in Runs".

### Versions

A workflow version is the shape of its stage graph ([workflow-versions.md](workflow-versions.md)). The table has one row
per version that ran in the window, newest first, the current one marked: its number, when it first ran, what changed
from the version before (stages added and removed), runs, the share that succeeded, median machine time and attempts per
stage.

A version is picked from its row, its line on a chart, or the version bar. Picking one filters every number on the page
to its runs: the headline numbers, the stages and the stage panel. The charts keep the whole window, the version's days
in full colour and the rest faded.

**The version bar** stays pinned to the top of the window while the page scrolls. With a version picked it is
highlighted, says which days and how many runs it covers and what changed, and has a close button that returns to every
version.

A version picked further down the page scrolls back to the top; one picked from the bar does not.

With every version shown, the graph and the table are the current version's:

- A stage that first appeared within the window is tagged "new in v&lt;n&gt;", and its trend starts where it appeared.
- Stages only older versions had are listed under "Not in the current version", with no node.

With a version picked, they are that version's alone.

## Insights navigation, drill-down and numbers

### Left sidebar

Insights picks its dashboard in its left sidebar: **Overview**, then a **Workflows** group with one item per workflow.
The pick is a search parameter (`?workflow=`, `?version=`, `?range=`). How sidebars work on every tab is in
[ui.md](ui.md).

The date range switch sits at the right of the bar pinned to the top of the window: a workflow's version bar, or the
overview's own. It opens on 7 days, the same as Home: every load reads the runs of its window, so a longer one is read
only when asked for.

### Drill-down

Every count with runs behind it is a link to [Runs](ui-runs.md), filtered to them. A click on a bar, a segment or its
legend entry goes there: a legend entry for the whole window, a bar for its day.

The total Runs shows is the number clicked. The count and the filter share one rule in code, so they cannot disagree.

| From | To |
| --- | --- |
| The tiles Runs, Needed a human, Auto merged | Those runs |
| Runs per day | A day's outcome; a legend entry's outcome |
| Change sets merged per day | The runs whose change set merged that day, with or without a human action |
| Cost per day | The day's runs, most expensive first |
| How long a run takes | The day's runs, slowest first |
| What a run costs | The day's runs, most expensive first |
| The stage panel's attempts | The runs with that many, or with more than one |

A link from the merged chart filters Runs by the day of the merge, not of the run's creation, since a day's merges hold
runs started on other days. In the same way, the links of How long a run takes and What a run costs filter by the run's
end, and those of Cost per day by the days its steps cost something, for a day and for a legend entry's whole window
alike: a run created before the window and ended in it is counted, so it is listed.

There is no link where a number does not count runs, or where a click already does something else: tasks done, the cost
tiles, human actions (notifications), tokens (steps), the stage graph's nodes (they open the panel), and a version's row
(it picks the version).

### How many runs a day counts

Every per-day tooltip says how many runs or change sets its figure counts, so a day computed from one or two runs is not
read as an outlier. Runs of unknown cost stay on a line of their own, No cost reported.

The current day is not over, so its tooltip is titled `<date>, so far`. Days are UTC. A day with few runs is never
faded, hidden or flagged.

### Compact numbers

Token counts, turns and aggregate figures shorten from 1,000 everywhere they show: `1.2K`, `3.4M`, `5.6B`, with at most
one decimal and no trailing `.0`. A cost shortens from $1,000 (`$1.2K`), and below that shows cents (`$12.34`).

The exact value is in a tooltip on hover and focus, so the figure to audit is one hover away.

### Names

How a merged change set merged reads **Auto merged** (fact merged it with no person's review) or **Human review** (a
person reviewed or merged it). It comes from what happened, never from how the change was classified nor from the PR's
label.

The merged change sets chart says "No human action" and "Human action" instead, because it asks whether a person acted
on the run.

Which words name a sum and an average is in the [design patterns](../design/patterns.md).

## Still open

- Whether the numbers are added up in SQL rather than in Python over the window's rows. A load still grows with the runs
  of its window. SQL would keep it flat, but the medians and the per-stage numbers would need writing for both SQLite
  and Postgres. Reconsider when a 30-day window holds thousands of runs.
