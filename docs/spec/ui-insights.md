# Insights

What the Insights tab measures and how it is read: the project's overview, one dashboard per workflow, the comparison of
projects on Home, and the links from a number to the runs behind it. The colours and shapes of the charts are in [the
design system](../design/README.md).

## Insights

Insights answers four questions: what does the work cost, how long does it take, where does it fail, and what waits on a
person. It exists per project, per workflow and [across projects](#insights-across-projects), later per organization.

Usage windows of a model account are not shown, because the factory stores none ([runner-pools.md](runner-pools.md)).

The **overview** shows headline numbers: runs, the share that needed a human, the share of change sets auto merged,
tasks done, and the cost in total and per task done. Under them:

| Chart | Shows |
| --- | --- |
| Change sets merged per day | The headline chart: the runs created each day whose change set merged, split by whether a person acted on the run before the merge |
| Runs per day | The runs created each day, by outcome |
| Cost per day | The known cost of the runs created each day, as an area under its 7-day average |
| Human actions per day | What waits on a person at each day's end, with what was opened and resolved |
| Tokens | A table per harness and served model |

A project's [Home](ui-home.md) shows the same charts over 7 days, without Tokens. Each workflow's dashboard shows the
first two and Tokens, scoped to it.

**Change sets merged per day** counts each change set once, on the day its run was created, however many PRs it holds,
so its count matches the runs it links to. A person acted when they answered a question or gate, added an instruction,
stopped the run, or had to review, approve or merge.

**Cost per day** is headed by the window's total, the average per day and the peak day. A day with steps that reported
no cost is marked under the axis, as an unknown cost is never 0.

**Human actions per day** counts the notifications that ask a person to act, never the informational ones.

- It is headed by what waited at the end of the last day, opened and resolved.
- Its main chart is what is still open at each day's end, so whether it accumulates shows.
- A strip under it has opened above a zero line and resolved below, on its own scale.

**Tokens** has a row per harness and [served model](experiments.md#runtime-versions) over the finished steps of the
window's runs: steps, uncached input, cache read, cache write, output, total known cost, and the steps that reported no
cost. Its last row totals the window. A cost neither reported nor
[estimated](harnesses.md#configured-per-step-in-project-code) is unknown.

A step whose harness reported no served model counts under the model its code asked for.

Why the served model: code asks for an alias such as `opus`, and the model behind it changes with no commit. A row per
alias would add up two models and hide what each costs.

Charts have no table view. How an experiment's variants split them is in [experiments.md](experiments.md).

### One rule for the day

Every number about runs counts a run on the UTC day it was created: its cost, its outcome, its merge, its time, its
tokens. A period is the runs created in it, on every Insights page and in every chart, so a headline number is always
the sum of its chart.

The recent days therefore still change: a run created on Monday that merges on Wednesday adds its merge and its whole
cost to Monday.

Why one rule: cost counted by the day a step ended and runs by the day they were created made a total and the chart
under it disagree, and each chart needed its own filter in Runs. The price: a day's cost is what its runs cost, not what
was spent that day. The [daily budget](runner-pools.md#budgets) counts what was spent, and is read apart.

Human actions are not runs: they count on the day they were opened or resolved.

### Computed once, up to yesterday

Insights ends at yesterday, in UTC. The periods are the last 7, 30 or 90 full days, and the page names the first and the
last one. What goes on today is on Home, in the Inbox and in Runs, which are live.

**A day is computed the first time somebody opens a page that needs it, then stored** as a [day
summary](glossary.md#measuring). Nothing computes it ahead: there is no cron, and a project nobody looks at costs
nothing.

- **A settled day is never computed again.** A day is settled when it is over, all its runs have ended and none has a
  change set still open.
- **A day that is not settled** is computed again at most once per UTC day, when somebody opens it.
- A page open overnight does not refresh by itself. Opening it or changing what it shows loads the numbers.
- Two people who open a day at once store one summary.

**A day summary** is kept per project, day, workflow and workflow version. It holds counts and sums, tokens and cost per
harness and served model, each stage's figures, and the cost and times of each run, which medians and percentiles need.
A project's numbers add up its workflows', and the numbers across projects add up the projects'. Human actions have a
summary per project and day.

A summary is a copy, never the record: it can be deleted and computed again from the runs. It says which version of
fact's definitions it was computed with, and one of an older version is computed again when it is next read. Deleting a
project deletes its summaries.

A load reads summaries alone once they exist, and a computation reads only the columns its numbers use, never a step's
inputs, outputs or instructions.

Why: every load read all the runs of the period and their steps, which made Insights a large part of the hosted
database's egress, for days that no longer change. Why lazily: a cron would compute days nobody reads. Why not up to
now: a live day would be read from its runs on each load, and half a day beside full ones reads as a drop.

Until a project's first day is over, its Insights is an `Empty` that says the first numbers show tomorrow.

## Insights across projects

Home's **Insights** tab (`/insights`) compares projects: which one costs, runs, merges and waits on a person the most,
and when. It covers every project the person can read, as Home's cards do.

Every chart is split by project. How runs ended and whether a person acted stay on a project's own Insights, so the two
pages do not repeat each other.

From top to bottom:

1. **Headline numbers**: total cost, runs, change sets merged, tasks done, average cost per task, and the human actions
   opened.
2. **By project**: a sortable table, the highest cost first, with each project's cost and its share of the total, runs,
   change sets merged, average cost per task, the shares auto merged and needing a human, and the human actions opened.
   A row opens that project's Insights over the same period.
3. Four charts per day, stacked by project: **Cost**, **Runs**, **Change sets merged**, and **Waiting for you at each
   day's end**.
4. **Tokens**: the overview's table per harness and served model over every project picked, with each row's share of the
   cost.

Why Tokens here: several projects can share one model account, and no project's page shows what a model costs in all.

**The project filter** picks one or more projects, all of them at first, and filters the whole page. It sits beside the
period, and both are search parameters.

**Six projects have a colour**, those with the highest cost. The rest are one series, "N other projects", and the table
lists each. Why six: more hues cannot be told apart in a stack.

**A bar's segment or a legend entry opens that project's Runs**, filtered as from its own charts. A total across
projects, the other projects' series and what waits on a person are not links, since [no page lists runs across
projects](ui.md#pages-and-urls).

Merges are counted in change sets, never in PRs, here as on every page.

**A project keeps its colour** whatever the period and the filter: the six are the highest costs of the last 90 days
that have a summary.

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

**How long a run takes** plots, for each day, the median of the finished runs created that day, with a band holding the
middle half of them (25th to 75th percentile). A day without a run leaves a gap. A dashed line marks the day each
workflow version first ran; a click on it picks that version.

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
overview's own. It opens on 7 days on every Insights page, the same as Home: a longer period computes more days the
first time, so it is read only when asked for.

### Drill-down

Every count with runs behind it is a link to [Runs](ui-runs.md), filtered to them. A click on a bar, a segment or its
legend entry goes there: a legend entry for the whole window, a bar for its day.

The count and the filter share one rule in code, so for a settled day the total Runs shows is the number clicked. For a
day that is not settled, Runs is live and can be ahead of the summary.

| From | To |
| --- | --- |
| The tiles Runs, Needed a human, Auto merged | Those runs |
| Runs per day | A day's outcome; a legend entry's outcome |
| Change sets merged per day | The day's runs whose change set merged, with or without a human action |
| Cost per day | The day's runs, most expensive first |
| How long a run takes | The day's runs, slowest first |
| What a run costs | The day's runs, most expensive first |
| The stage panel's attempts | The runs with that many, or with more than one |

Every link filters Runs by the day the run was created, for a day and for a legend entry's whole window alike.

There is no link where a number does not count runs, or where a click already does something else: tasks done, the cost
tiles, human actions (notifications), tokens (steps), the stage graph's nodes (they open the panel), and a version's row
(it picks the version).

### How many runs a day counts

Every per-day tooltip says how many runs or change sets its figure counts, so a day computed from one or two runs is not
read as an outlier. Runs of unknown cost stay on a line of their own, No cost reported.

Days are UTC. A day with few runs is never faded, hidden or flagged.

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
